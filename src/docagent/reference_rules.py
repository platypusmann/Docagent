"""Reference implementation of spec sections 3, 5 and 7 (docs/spec.md).

Pure functions only: no I/O, no randomness, no LLM. The synthetic data
generator uses this to compute expected decisions, and the real matcher can be
compared against it later. Each non-obvious rule cites the spec line it follows.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Sequence

from rapidfuzz import fuzz

from docagent.abn import is_valid_abn, normalise_abn
from docagent.schema import InvoiceFields, LedgerRow

# Thresholds from the spec. Vendor thresholds are provisional until eval tuning.
CENT = Decimal("0.01")
AMOUNT_REVIEW_MAX = Decimal("1.00")  # 1 cent to $1 is review, over $1 is mismatch
GST_RATE = Decimal("0.10")
VENDOR_MATCH_MIN = 90.0
VENDOR_REVIEW_MIN = 75.0
DATE_REVIEW_MAX_DAYS = 3
NEAR_DUPLICATE_MAX_DAYS = 7

MATCH = "match"
MISMATCH = "mismatch"
HUMAN_REVIEW = "human_review"

REASON_CODES = (
    "amount_mismatch", "gst_mismatch", "abn_mismatch", "currency_mismatch",
    "po_mismatch", "date_drift", "date_swap", "duplicate", "near_duplicate",
    "unknown_vendor", "vendor_borderline", "not_in_ledger", "invoice_number_variant",
    "cancelled_in_ledger", "internal_check_failed", "low_confidence",
    "missing_required_field", "budget_exhausted",
)
# Ledger statuses that count as cancelled (spec 5, ledger status row), compared lowercased.
CANCELLED_STATUSES = frozenset({"cancelled", "canceled", "void", "voided"})
RUNTIME_ONLY_CODES = ("low_confidence", "missing_required_field", "budget_exhausted")

# Spec 5: strip Pty Ltd, Proprietary, Limited, Ltd, Inc, LLC, Co and punctuation.
_STRIP_TOKENS = {"pty", "proprietary", "limited", "ltd", "inc", "llc", "co"}
_SEPARATORS = re.compile(r"[\s\-/.]+")


# ---------------------------------------------------------------- helpers

def normalise_invoice_number(s: str) -> str:
    """Spec 5: case and whitespace only."""
    return re.sub(r"\s+", "", s).upper()


def strip_separators(s: str) -> str:
    """Spec 5 retry key: spaces, hyphens, slashes and dots removed."""
    return _SEPARATORS.sub("", s).upper()


def normalise_vendor(name: str) -> str:
    s = re.sub(r"[^\w\s]", " ", name.lower())
    return " ".join(t for t in s.split() if t not in _STRIP_TOKENS)


def vendor_score(a: str, b: str) -> float:
    # Spec 5: token_sort_ratio. WRatio is not used because it scores truncated
    # names too high (it gives "Ironbark Elec" 90).
    return fuzz.token_sort_ratio(normalise_vendor(a), normalise_vendor(b))


def _amount_band(diff: Decimal) -> str:
    diff = abs(diff)
    if diff <= CENT:
        return MATCH
    if diff <= AMOUNT_REVIEW_MAX:
        return HUMAN_REVIEW
    return MISMATCH


def _vendor_band(score: float) -> str:
    if score >= VENDOR_MATCH_MIN:
        return MATCH
    if score >= VENDOR_REVIEW_MIN:
        return HUMAN_REVIEW
    return MISMATCH


def _swapped(d: date) -> date | None:
    if d.day > 12 or d.day == d.month:
        return None
    try:
        return date(d.year, d.day, d.month)
    except ValueError:
        return None


def _is_aud(inv: InvoiceFields) -> bool:
    return inv.currency.strip().upper() == "AUD"


# ---------------------------------------------------------- internal checks

@dataclass(frozen=True)
class CheckResult:
    number: int
    name: str
    passed: bool
    applicable: bool = True


def internal_checks(inv: InvoiceFields) -> list[CheckResult]:
    """The 6 checks in spec section 3. Non-applicable checks count as passed."""
    subtotal = inv.subtotal
    if subtotal is None:
        # Spec 1: subtotal can be derived. Derive it from the line items.
        subtotal = sum((li.amount for li in inv.line_items), Decimal("0"))
    aud = _is_aud(inv)

    c1 = abs(subtotal + inv.gst - inv.total) <= CENT
    c2 = (abs(inv.gst - subtotal * GST_RATE) <= CENT or inv.gst == 0) if aud else True
    c3 = is_valid_abn(inv.abn) if aud else True
    c4 = abs(sum((li.amount for li in inv.line_items), Decimal("0")) - subtotal) <= CENT
    c5 = all(
        abs(li.quantity * li.unit_price - li.amount) <= CENT
        for li in inv.line_items
        if li.quantity is not None and li.unit_price is not None
    )
    c6 = inv.due_date is None or inv.due_date >= inv.invoice_date

    return [
        CheckResult(1, "subtotal_plus_gst_equals_total", c1),
        CheckResult(2, "gst_is_ten_percent_or_zero", c2, applicable=aud),
        CheckResult(3, "abn_checksum", c3, applicable=aud),
        CheckResult(4, "lines_sum_to_subtotal", c4),
        CheckResult(5, "quantity_times_price_equals_amount", c5),
        CheckResult(6, "due_date_on_or_after_invoice_date", c6, applicable=inv.due_date is not None),
    ]


# ------------------------------------------------------------- matching

@dataclass
class Outcome:
    decision: str
    reason_codes: list[str] = field(default_factory=list)
    matched_ledger_index: int | None = None


def _same_vendor_key(inv: InvoiceFields, abn: str | None, name: str) -> bool:
    """Spec 5 vendor identity: ABN for AUD, fuzzy name 90+ for foreign."""
    if _is_aud(inv) and inv.abn:
        return abn is not None and normalise_abn(abn) == normalise_abn(inv.abn)
    return vendor_score(inv.vendor_name, name) >= VENDOR_MATCH_MIN


def _find_row(
    inv: InvoiceFields, candidates: list[tuple[int, LedgerRow]]
) -> tuple[tuple[int, LedgerRow] | None, list[tuple[int, LedgerRow]]]:
    """Pick the ledger row among rows sharing the invoice number.

    Returns (matched row, rows whose vendor key matches exactly).
    """
    key_rows = [(i, r) for i, r in candidates if _same_vendor_key(inv, r.abn, r.vendor)]
    if key_rows:
        return key_rows[0], key_rows
    # Spec 5: same vendor name with a different ABN is abn_mismatch, so a row
    # with the same number and a name scoring 75+ is still this invoice's record.
    scored = sorted(
        ((vendor_score(inv.vendor_name, r.vendor), i, r) for i, r in candidates),
        key=lambda t: (-t[0], t[1]),
    )
    if scored and scored[0][0] >= VENDOR_REVIEW_MIN:
        return (scored[0][1], scored[0][2]), []
    return None, []


def expected_outcome(
    inv: InvoiceFields,
    ledger: Sequence[LedgerRow],
    processed: Sequence[InvoiceFields] = (),
) -> Outcome:
    """Expected decision and reason codes for one invoice.

    processed holds invoices already handled earlier in the same run, in order.
    Reason codes come back sorted so outputs are comparable.
    """
    # Spec 3: any internal check failure goes to human review, before lookup.
    if not all(c.passed for c in internal_checks(inv)):
        return Outcome(HUMAN_REVIEW, ["internal_check_failed"])

    flags: dict[str, str] = {}  # reason code -> worst band seen

    def flag(code: str, band: str) -> None:
        if band == MATCH or flags.get(code) == MISMATCH:
            return
        flags[code] = band

    inv_no = normalise_invoice_number(inv.invoice_number)
    exact = [(i, r) for i, r in enumerate(ledger) if normalise_invoice_number(r.invoice_number) == inv_no]
    matched, key_rows = _find_row(inv, exact)

    # Spec 5: if the exact lookup misses, retry with separators stripped. A hit
    # is review with invoice_number_variant, never a silent merge.
    variant_hit = False
    if matched is None:
        loose = strip_separators(inv.invoice_number)
        retry = [
            (i, r) for i, r in enumerate(ledger)
            if normalise_invoice_number(r.invoice_number) != inv_no
            and strip_separators(r.invoice_number) == loose
        ]
        matched, _ = _find_row(inv, retry)
        if matched is not None:
            variant_hit = True
            flag("invoice_number_variant", HUMAN_REVIEW)

    # Duplicate rule 1 (spec 5): two or more ledger rows with this key, or an
    # invoice already processed in this run.
    if len(key_rows) > 1:
        flag("duplicate", MISMATCH)
    for prev in processed:
        if normalise_invoice_number(prev.invoice_number) == inv_no and _same_vendor_key(
            inv, prev.abn, prev.vendor_name
        ):
            flag("duplicate", MISMATCH)
            break

    if matched is None:
        known_by_abn = _is_aud(inv) and inv.abn is not None and any(
            r.abn and normalise_abn(r.abn) == normalise_abn(inv.abn) for r in ledger
        )
        best_name = max((vendor_score(inv.vendor_name, r.vendor) for r in ledger), default=0.0)
        if not known_by_abn and best_name < VENDOR_REVIEW_MIN:
            flag("unknown_vendor", MISMATCH)
        else:
            # Spec 5 table, ledger record row: not found, vendor known.
            flag("not_in_ledger", MISMATCH)
    else:
        _, row = matched
        score = vendor_score(inv.vendor_name, row.vendor)
        band = _vendor_band(score)
        flag("vendor_borderline" if band == HUMAN_REVIEW else "unknown_vendor", band)

        if _is_aud(inv):
            if not (row.abn and inv.abn and normalise_abn(row.abn) == normalise_abn(inv.abn)):
                flag("abn_mismatch", MISMATCH)

        if inv.currency.strip().upper() != row.currency.strip().upper():
            flag("currency_mismatch", MISMATCH)

        # Spec 5: ledger amount includes GST. Review-band differences reuse
        # amount_mismatch and gst_mismatch with decision human_review.
        flag("amount_mismatch", _amount_band(inv.total - row.amount))
        flag("gst_mismatch", _amount_band(inv.gst - row.gst))

        if inv.invoice_date != row.invoice_date:
            if _swapped(inv.invoice_date) == row.invoice_date:
                flag("date_swap", HUMAN_REVIEW)
            else:
                days = abs((inv.invoice_date - row.invoice_date).days)
                flag("date_drift", HUMAN_REVIEW if days <= DATE_REVIEW_MAX_DAYS else MISMATCH)

        inv_po = (inv.po_number or "").strip().upper()
        led_po = (row.po_number or "").strip().upper()
        if inv_po != led_po:
            # Spec 5: missing on one side only is review, both present and different is mismatch.
            flag("po_mismatch", MISMATCH if inv_po and led_po else HUMAN_REVIEW)

        if row.status.strip().lower() in CANCELLED_STATUSES:
            flag("cancelled_in_ledger", MISMATCH)

    # Duplicate rule 2 (spec 5): same vendor, same total, dates within 7 days,
    # different invoice number, against the ledger and earlier invoices.
    # A separator-variant hit does not also raise near_duplicate on its own row.
    skip = matched[0] if variant_hit else None
    others = [(r.abn, r.vendor, r.invoice_number, r.amount, r.invoice_date)
              for i, r in enumerate(ledger) if i != skip]
    others += [(p.abn, p.vendor_name, p.invoice_number, p.total, p.invoice_date) for p in processed]
    for abn, name, number, total, d in others:
        if (
            abs(total - inv.total) <= CENT  # cheapest test first
            and abs((d - inv.invoice_date).days) <= NEAR_DUPLICATE_MAX_DAYS
            and normalise_invoice_number(number) != inv_no
            and _same_vendor_key(inv, abn, name)
        ):
            flag("near_duplicate", HUMAN_REVIEW)
            break

    codes = sorted(flags)
    if any(b == MISMATCH for b in flags.values()):
        decision = MISMATCH
    elif flags:
        decision = HUMAN_REVIEW
    else:
        decision = MATCH
    # Spec 7: a match carries no reason codes.
    return Outcome(decision, codes, matched[0] if matched else None)
