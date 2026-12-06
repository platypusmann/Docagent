"""Production ledger matcher, spec sections 3, 5 and 7.

Gives exactly the same decision, reason codes and matched ledger index as
reference_rules.expected_outcome. tests/test_equivalence.py enforces that on
generated data and on about 2000 random mutations. Every helper (normalisers,
thresholds, bands, vendor_score, the vendor key and the row picker _find_row)
is imported from reference_rules. The new logic here is only:

1. Indexing. LedgerIndex hashes the ledger once by normalised invoice number,
   separator-stripped number, ABN and total in cents, and keeps the distinct
   normalised vendor names for one rapidfuzz extractOne call. One invoice then
   costs roughly constant work instead of scans over the ledger and the
   processed list. Index lists keep ledger order, so ties still go to the
   lowest ledger index, exactly as the reference does.
2. Findings. Every rule that is evaluated is recorded, including the ones that
   passed, for the reviewer and the audit log.

Processed invoices (duplicate rule 1 and near_duplicate rule 2). This mirrors
generator/build.py _compute_ground_truth: invoices are decided in doc_id order,
and every invoice the matcher decides is appended to the processed list right
after its own decision, whatever the outcome, including internal check
failures. One Matcher instance is one run. The ground truth runs each split on
its own and checks that the whole run gives the same labels, so a Matcher per
split or one for everything both reproduce it.
"""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Iterator, Sequence

from rapidfuzz import fuzz, process

from docagent.extraction.models import to_jsonable
from docagent.reference_rules import (
    CANCELLED_STATUSES,
    CENT,
    DATE_REVIEW_MAX_DAYS,
    HUMAN_REVIEW,
    MATCH,
    MISMATCH,
    NEAR_DUPLICATE_MAX_DAYS,
    VENDOR_REVIEW_MIN,
    _amount_band,
    _find_row,
    _is_aud,
    _same_vendor_key,
    _swapped,
    _vendor_band,
    internal_checks,
    normalise_abn,
    normalise_invoice_number,
    normalise_vendor,
    strip_separators,
    vendor_score,
)
from docagent.schema import InvoiceFields, LedgerRow

# vendor_score(a, b) is token_sort_ratio over normalise_vendor(a) and
# normalise_vendor(b). extractOne needs the raw scorer to stay in C.
# tests/test_matcher.py checks the two agree, so a scorer change in
# reference_rules cannot silently diverge here.
VENDOR_SCORER = fuzz.token_sort_ratio

_BAND_RANK = {MATCH: 0, HUMAN_REVIEW: 1, MISMATCH: 2}


def _cents(x: Decimal) -> int:
    # |a - b| <= 0.01 implies floor(100a) and floor(100b) differ by at most 1,
    # so checking the neighbouring buckets finds every candidate.
    return math.floor(x * 100)


def _text(v) -> str | None:
    return v.strip() if isinstance(v, str) and v.strip() else None


def _money(v) -> Decimal | None:
    try:
        return Decimal(str(v)) if v is not None else None
    except InvalidOperation:
        return None


def _day(v) -> date | None:
    if isinstance(v, date):
        return v
    try:
        return date.fromisoformat(v) if isinstance(v, str) else None
    except ValueError:
        return None


def _entry_key_matches(inv: InvoiceFields, e: "RunEntry", doc_id: str | None) -> bool:
    """Spec 5 vendor identity against a run entry. A document never matches its own pending entry."""
    if e.pending and doc_id is not None and e.doc_id == doc_id:
        return False
    if e.vendor_name is None and not (_is_aud(inv) and inv.abn):
        return False  # only a pending entry can lack a name, and then only an ABN comparison is possible
    return _same_vendor_key(inv, e.abn, e.vendor_name)


# ---------------------------------------------------------------------- results

@dataclass
class Finding:
    rule: str
    reason_code: str | None
    band: str  # match, human_review or mismatch
    invoice_value: object = None
    ledger_value: object = None
    detail: str = ""


@dataclass
class MatchResult:
    decision: str
    reason_codes: list[str]
    matched_ledger_index: int | None
    findings: list[Finding] = field(default_factory=list)

    def to_dict(self) -> dict:
        return to_jsonable(self)


# ---------------------------------------------------------------------- indexes

class LedgerIndex:
    """Built once per ledger. Every index list is in ascending ledger order."""

    def __init__(self, rows: Sequence[LedgerRow]) -> None:
        self.rows = list(rows)
        self.norm_number: list[str] = []
        self.by_number: dict[str, list[int]] = defaultdict(list)
        self.by_loose: dict[str, list[int]] = defaultdict(list)
        self.by_abn: dict[str, list[int]] = defaultdict(list)
        self.by_cents: dict[int, list[int]] = defaultdict(list)
        names: set[str] = set()
        for i, r in enumerate(self.rows):
            n = normalise_invoice_number(r.invoice_number)
            self.norm_number.append(n)
            self.by_number[n].append(i)
            self.by_loose[strip_separators(r.invoice_number)].append(i)
            if r.abn:  # same truthiness test as the reference's known_by_abn
                self.by_abn[normalise_abn(r.abn)].append(i)
            self.by_cents[_cents(r.amount)].append(i)
            names.add(normalise_vendor(r.vendor))
        self.vendor_names = sorted(names)  # distinct names only, sorted for determinism

    def exact(self, inv_no: str) -> list[tuple[int, LedgerRow]]:
        return [(i, self.rows[i]) for i in self.by_number.get(inv_no, ())]

    def variants(self, inv_no: str, loose: str) -> list[tuple[int, LedgerRow]]:
        return [(i, self.rows[i]) for i in self.by_loose.get(loose, ()) if self.norm_number[i] != inv_no]

    def knows_abn(self, abn: str) -> bool:
        return normalise_abn(abn) in self.by_abn

    def best_vendor_score(self, name: str) -> float:
        """Max vendor_score against every ledger vendor, 0.0 for an empty ledger."""
        best = process.extractOne(normalise_vendor(name), self.vendor_names, scorer=VENDOR_SCORER)
        return best[1] if best is not None else 0.0

    def near_total(self, total: Decimal) -> Iterator[int]:
        k = _cents(total)
        for bucket in (k - 1, k, k + 1):
            yield from self.by_cents.get(bucket, ())


@dataclass
class RunEntry:
    """One invoice seen earlier in this run.

    processed (pending False): decided by the matcher, a hit is a mismatch.
    pending (pending True): abstained before the matcher, registered from its
    best-attempt fields. A hit goes to human review. Any field may be None.
    """

    vendor_name: str | None
    abn: str | None
    invoice_number: str | None
    total: Decimal | None
    invoice_date: date | None
    doc_id: str | None = None
    pending: bool = False


PENDING_DETAIL = "pending document"  # every pending hit's finding detail starts with this, then the doc_id


class _ProcessedIndex:
    """Processed and pending invoices of this run, indexed by number and by total."""

    def __init__(self) -> None:
        self.items: list[RunEntry] = []
        self.by_number: dict[str, list[int]] = defaultdict(list)
        self.by_cents: dict[int, list[int]] = defaultdict(list)

    def add(self, inv: InvoiceFields, doc_id: str | None = None) -> None:
        self.add_entry(RunEntry(inv.vendor_name, inv.abn, inv.invoice_number, inv.total, inv.invoice_date, doc_id))

    def add_entry(self, e: RunEntry) -> None:
        j = len(self.items)
        self.items.append(e)
        if e.invoice_number is not None:
            self.by_number[normalise_invoice_number(e.invoice_number)].append(j)
        if e.total is not None:
            self.by_cents[_cents(e.total)].append(j)

    def near_total(self, total: Decimal) -> Iterator[int]:
        k = _cents(total)
        for bucket in (k - 1, k, k + 1):
            yield from self.by_cents.get(bucket, ())


# ---------------------------------------------------------------------- matcher

class Matcher:
    """One instance per run. decide() appends each invoice to the processed list."""

    def __init__(self, ledger: Sequence[LedgerRow] | LedgerIndex) -> None:
        self.index = ledger if isinstance(ledger, LedgerIndex) else LedgerIndex(ledger)
        self.processed = _ProcessedIndex()

    def record_processed(self, inv: InvoiceFields, doc_id: str | None = None) -> None:
        """Add an invoice to this run's processed list without deciding it."""
        self.processed.add(inv, doc_id)

    def decide(self, inv: InvoiceFields, doc_id: str | None = None) -> MatchResult:
        result = self._decide(inv, doc_id)
        self.processed.add(inv, doc_id)
        return result

    def register_pending(self, doc_id: str, best: dict | None) -> dict:
        """Register an abstained document's best-attempt fields as pending. Returns what happened.

        Registered only when there is a vendor key (name or ABN) and either an
        invoice number (duplicate rule 1) or a total and a date (rule 2).
        Otherwise nothing is registered and the reason is returned for the log.
        """
        if not best:
            return {"registered": False, "doc_id": doc_id, "reason": "no best-attempt fields"}
        e = RunEntry(_text(best.get("vendor_name")), _text(best.get("abn")), _text(best.get("invoice_number")),
                     _money(best.get("total")), _day(best.get("invoice_date")), doc_id, pending=True)
        has_key = e.vendor_name is not None or e.abn is not None
        usable = e.invoice_number is not None or (e.total is not None and e.invoice_date is not None)
        out = {"doc_id": doc_id, "source": best.get("source"),
               "fields": {"vendor_name": e.vendor_name, "abn": e.abn, "invoice_number": e.invoice_number,
                          "total": to_jsonable(e.total), "invoice_date": to_jsonable(e.invoice_date)}}
        if not (has_key and usable):
            return {"registered": False, **out,
                    "reason": "no vendor name or ABN" if not has_key else "no invoice number, and no total with a date"}
        self.processed.add_entry(e)
        return {"registered": True, **out}

    # The rule order below follows reference_rules.expected_outcome step by step.
    # Pending entries never exist in the reference, so without them the result is identical.
    def _decide(self, inv: InvoiceFields, doc_id: str | None = None) -> MatchResult:
        idx = self.index
        findings: list[Finding] = []
        flags: dict[str, str] = {}

        def note(rule: str, code: str | None, band: str, inv_val: object = None,
                 led_val: object = None, detail: str = "") -> None:
            findings.append(Finding(rule, code, band, to_jsonable(inv_val), to_jsonable(led_val), detail))
            if code is None or band == MATCH or flags.get(code) == MISMATCH:
                return
            flags[code] = band

        # Spec 3: internal checks first. Any failure is human review, no lookup.
        checks = internal_checks(inv)
        for c in checks:
            band = MATCH if c.passed else HUMAN_REVIEW
            findings.append(Finding(f"internal_check_{c.number}", "internal_check_failed", band,
                                    detail=c.name + ("" if c.applicable else " (not applicable)")))
        if not all(c.passed for c in checks):
            return MatchResult(HUMAN_REVIEW, ["internal_check_failed"], None, findings)

        # Lookup: exact normalised number, then separator-stripped retry.
        inv_no = normalise_invoice_number(inv.invoice_number)
        matched, key_rows = _find_row(inv, idx.exact(inv_no))
        variant_hit = False
        if matched is not None:
            note("ledger_lookup", "invoice_number_variant", MATCH, inv.invoice_number,
                 matched[1].invoice_number, f"exact number match, ledger row {matched[0]}")
        else:
            matched, _ = _find_row(inv, idx.variants(inv_no, strip_separators(inv.invoice_number)))
            if matched is not None:
                variant_hit = True
                note("ledger_lookup", "invoice_number_variant", HUMAN_REVIEW, inv.invoice_number,
                     matched[1].invoice_number, f"found only with separators stripped, ledger row {matched[0]}")

        # Duplicate rule 1.
        note("duplicate_in_ledger", "duplicate", MISMATCH if len(key_rows) > 1 else MATCH, inv.invoice_number,
             [i for i, _ in key_rows], f"{len(key_rows)} ledger rows with this number and vendor")
        band, detail = self._duplicate_in_run(inv, inv_no, doc_id)
        note("duplicate_in_run", "duplicate", band, inv.invoice_number, None, detail)

        if matched is None:
            known_by_abn = _is_aud(inv) and inv.abn is not None and idx.knows_abn(inv.abn)
            best = idx.best_vendor_score(inv.vendor_name)
            if not known_by_abn and best < VENDOR_REVIEW_MIN:
                note("ledger_lookup", "unknown_vendor", MISMATCH, inv.vendor_name, None,
                     f"vendor not in ledger: ABN unknown, best name score {best:.1f}")
            else:
                note("ledger_lookup", "not_in_ledger", MISMATCH, inv.invoice_number, None,
                     f"vendor known ({'ABN' if known_by_abn else f'name score {best:.1f}'}), invoice number not in ledger")
        else:
            self._compare(inv, matched[1], note)

        # Duplicate rule 2: near duplicates in the ledger and earlier in the run.
        skip = matched[0] if variant_hit else None
        hit: str | None = None
        for i in idx.near_total(inv.total):
            r = idx.rows[i]
            if i != skip and self._near(inv, inv_no, r.abn, r.vendor, r.invoice_number, r.amount, r.invoice_date):
                hit = f"ledger row {i} ({r.invoice_number}, {r.invoice_date})"
                break
        if hit is None:
            hit = self._near_in_run(inv, inv_no, doc_id)
        note("near_duplicate", "near_duplicate", HUMAN_REVIEW if hit else MATCH, inv.total, None,
             hit or "no same-vendor invoice with this total within 7 days")

        codes = sorted(flags)
        worst = max((_BAND_RANK[b] for b in flags.values()), default=0)
        decision = {0: MATCH, 1: HUMAN_REVIEW, 2: MISMATCH}[worst]
        return MatchResult(decision, codes, matched[0] if matched else None, findings)

    def _duplicate_in_run(self, inv: InvoiceFields, inv_no: str, doc_id: str | None) -> tuple[str, str]:
        """Duplicate rule 1 against this run. A processed hit is a mismatch and wins over a pending hit."""
        items = self.processed.items
        same = [j for j in self.processed.by_number.get(inv_no, ()) if _entry_key_matches(inv, items[j], doc_id)]
        prev = next((j for j in same if not items[j].pending), None)
        if prev is not None:
            return MISMATCH, f"same as processed invoice {prev} in this run"
        pend = next((items[j] for j in same if items[j].pending), None)
        if pend is not None:
            return HUMAN_REVIEW, (f"{PENDING_DETAIL} {pend.doc_id}: same number and vendor as a document in this run "
                                  f"that went to human review before matching, so it is not decided yet")
        return MATCH, "no earlier invoice in this run"

    def _near_in_run(self, inv: InvoiceFields, inv_no: str, doc_id: str | None) -> str | None:
        """Duplicate rule 2 against this run. Processed entries first, then pending, each in index order."""
        items = self.processed.items
        near = [j for j in self.processed.near_total(inv.total) if self._near_entry(inv, inv_no, items[j], doc_id)]
        p_j = next((j for j in near if not items[j].pending), None)
        if p_j is not None:
            return f"processed invoice {p_j} ({items[p_j].invoice_number}, {items[p_j].invoice_date})"
        q = next((items[j] for j in near if items[j].pending), None)
        if q is not None:
            return (f"{PENDING_DETAIL} {q.doc_id} ({q.invoice_number}, {q.invoice_date}), which went to human "
                    f"review before matching")
        return None

    def _near_entry(self, inv: InvoiceFields, inv_no: str, e: RunEntry, doc_id: str | None) -> bool:
        if e.total is None or e.invoice_date is None or e.invoice_number is None:
            # INTERPRETATION: a pending entry with no invoice number cannot show that the number differs,
            # so it only takes part in duplicate rule 1, never in rule 2.
            return False
        if not _entry_key_matches(inv, e, doc_id):
            return False
        return self._near(inv, inv_no, e.abn, e.vendor_name, e.invoice_number, e.total, e.invoice_date)

    @staticmethod
    def _near(inv: InvoiceFields, inv_no: str, abn, name, number, total, d) -> bool:
        return (
            abs(total - inv.total) <= CENT
            and abs((d - inv.invoice_date).days) <= NEAR_DUPLICATE_MAX_DAYS
            and normalise_invoice_number(number) != inv_no
            and _same_vendor_key(inv, abn, name)
        )

    @staticmethod
    def _compare(inv: InvoiceFields, row: LedgerRow, note) -> None:
        score = vendor_score(inv.vendor_name, row.vendor)
        band = _vendor_band(score)
        note("vendor_name", "vendor_borderline" if band == HUMAN_REVIEW else "unknown_vendor", band,
             inv.vendor_name, row.vendor, f"score {score:.1f}")

        if _is_aud(inv):
            same = bool(row.abn and inv.abn and normalise_abn(row.abn) == normalise_abn(inv.abn))
            note("abn", "abn_mismatch", MATCH if same else MISMATCH, inv.abn, row.abn)

        same_cur = inv.currency.strip().upper() == row.currency.strip().upper()
        note("currency", "currency_mismatch", MATCH if same_cur else MISMATCH, inv.currency, row.currency)

        note("total", "amount_mismatch", _amount_band(inv.total - row.amount), inv.total, row.amount,
             f"difference {inv.total - row.amount}")
        note("gst", "gst_mismatch", _amount_band(inv.gst - row.gst), inv.gst, row.gst,
             f"difference {inv.gst - row.gst}")

        if inv.invoice_date == row.invoice_date:
            note("invoice_date", "date_drift", MATCH, inv.invoice_date, row.invoice_date, "same day")
        elif _swapped(inv.invoice_date) == row.invoice_date:
            note("invoice_date", "date_swap", HUMAN_REVIEW, inv.invoice_date, row.invoice_date, "day and month swapped")
        else:
            days = abs((inv.invoice_date - row.invoice_date).days)
            note("invoice_date", "date_drift", HUMAN_REVIEW if days <= DATE_REVIEW_MAX_DAYS else MISMATCH,
                 inv.invoice_date, row.invoice_date, f"{days} days apart")

        inv_po = (inv.po_number or "").strip().upper()
        led_po = (row.po_number or "").strip().upper()
        if inv_po == led_po:
            po_band = MATCH
        else:
            po_band = MISMATCH if inv_po and led_po else HUMAN_REVIEW
        note("po_number", "po_mismatch", po_band, inv.po_number, row.po_number)

        cancelled = row.status.strip().lower() in CANCELLED_STATUSES
        note("ledger_status", "cancelled_in_ledger", MISMATCH if cancelled else MATCH, None, row.status)
