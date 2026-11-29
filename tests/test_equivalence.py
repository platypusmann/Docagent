"""The production matcher must agree with reference_rules on every document.

Compared per document: decision, sorted reason codes and matched ledger index.
"""

from __future__ import annotations

import json
import random
from datetime import timedelta
from decimal import Decimal

import pytest

from docagent.generator.build import generate_dataset
from docagent.generator.write import generate
from docagent.ledger import read_ledger
from docagent.matcher import Matcher
from docagent.reference_rules import expected_outcome, vendor_score
from docagent.schema import InvoiceFields, LedgerRow


def _outcome(fn):
    try:
        o = fn()
    except Exception as e:  # both sides must fail the same way, if at all
        return ("error", type(e).__name__)
    return (o.decision, o.reason_codes, getattr(o, "matched_ledger_index", None))


def _report(diffs: list[str]) -> str:
    return f"{len(diffs)} differences, first 10:\n" + "\n".join(diffs[:10])


# ----------------------------------------------------------- generated data

def test_matcher_equals_reference_on_generated_n300(tmp_path):
    generate(2026, 300, tmp_path, render=False)
    ledger = read_ledger(tmp_path / "ledger.csv")
    gt = [json.loads(l) for l in (tmp_path / "ground_truth.jsonl").read_text(encoding="utf-8").splitlines()]
    gt.sort(key=lambda r: r["doc_id"])

    matcher = Matcher(ledger)
    processed: list[InvoiceFields] = []
    diffs = []
    for rec in gt:
        inv = InvoiceFields(**rec["expected_fields"])
        ref = expected_outcome(inv, ledger, processed)
        processed.append(inv)
        got = matcher.decide(inv)
        want = (ref.decision, ref.reason_codes, ref.matched_ledger_index)
        have = (got.decision, got.reason_codes, got.matched_ledger_index)
        if want != have:
            diffs.append(f"{rec['doc_id']} {rec['planted']}: reference {want}, matcher {have}")
        if (got.decision, got.reason_codes) != (rec["expected_decision"], rec["expected_reason_codes"]):
            diffs.append(f"{rec['doc_id']} {rec['planted']}: ground truth "
                         f"{(rec['expected_decision'], rec['expected_reason_codes'])}, matcher {have}")
    assert not diffs, _report(diffs)
    assert len(gt) == 300


# -------------------------------------------------------------- mutations

CENT_SHIFTS = [0, 1, 2, 100, 101, 5000]
DAY_SHIFTS = [0, 1, 3, 4, 7, 8]
SEPARATORS = ["-", " ", "/", ".", "  "]
SUFFIXES = [" Pty Ltd", " Ltd", " Limited", " Proprietary Limited", " Inc", " LLC", " Co", ""]
STATUSES = ["open", "approved", "cancelled", "Cancelled", " CANCELED", "void", "Voided ", "voidable", "paid", ""]
CURRENCIES = ["AUD", "USD", "GBP", "NZD", " aud", "Usd ", "aud"]


def _signed(rng: random.Random, values: list[int]) -> int:
    return rng.choice(values) * rng.choice([-1, 1])


def _insert_sep(rng: random.Random, s: str) -> str:
    if not s:
        return rng.choice(SEPARATORS)
    i = rng.randrange(len(s) + 1)
    return s[:i] + rng.choice(SEPARATORS) + s[i:]


def _strip_seps(s: str) -> str:
    return "".join(ch for ch in s if ch not in " -/.")


def _typo(rng: random.Random, s: str) -> str:
    if not s:
        return "x"
    i = rng.randrange(len(s))
    return s[:i] + rng.choice("abcdefghijklmnopqrstuvwxyz ") + s[i + 1:]


def _truncate(rng: random.Random, s: str) -> str:
    words = s.split()
    if len(words) > 1 and rng.random() < 0.5:
        return " ".join(words[:-rng.randint(1, len(words) - 1)])
    return s[: max(1, len(s) - rng.randint(1, 8))]


def _swap_suffix(rng: random.Random, s: str) -> str:
    base = s
    for suf in sorted(SUFFIXES, key=len, reverse=True):
        if suf and base.endswith(suf):
            base = base[: -len(suf)]
            break
    return base + rng.choice(SUFFIXES)


def _digit_change(rng: random.Random, abn: str | None) -> str | None:
    if not abn:
        return abn
    i = rng.randrange(len(abn))
    return abn[:i] + str((int(abn[i]) + rng.randint(1, 9)) % 10) + abn[i + 1:]


def _swap_day_month(d):
    try:
        return d.replace(day=d.month, month=d.day)
    except ValueError:
        return d


class Case:
    def __init__(self, rng: random.Random, inv: InvoiceFields, ledger: list[LedgerRow], target: int | None,
                 abns: list[str], edge_names: list[str]) -> None:
        self.rng, self.inv, self.ledger, self.target = rng, inv, ledger, target
        self.abns, self.edge_names = abns, edge_names

    def row(self, **update) -> None:
        if self.target is not None:
            self.ledger[self.target] = self.ledger[self.target].model_copy(update=update)

    def cur_row(self) -> LedgerRow | None:
        return None if self.target is None else self.ledger[self.target]

    def inv_set(self, **update) -> None:
        self.inv = self.inv.model_copy(update=update)


def _mutations():
    def ledger_amount(c):
        if (r := c.cur_row()):
            c.row(amount=r.amount + Decimal(_signed(c.rng, CENT_SHIFTS)) / 100)

    def ledger_gst(c):
        if (r := c.cur_row()):
            c.row(gst=r.gst + Decimal(_signed(c.rng, CENT_SHIFTS)) / 100)

    def invoice_total(c):  # usually breaks internal check 1
        c.inv_set(total=c.inv.total + Decimal(_signed(c.rng, CENT_SHIFTS)) / 100)

    def invoice_total_consistent(c):  # header stays consistent, lines usually do not
        shift = Decimal(_signed(c.rng, CENT_SHIFTS)) / 100
        c.inv_set(total=c.inv.total + shift, subtotal=(c.inv.subtotal or Decimal(0)) + shift)

    def ledger_date(c):
        if (r := c.cur_row()):
            c.row(invoice_date=r.invoice_date + timedelta(days=_signed(c.rng, DAY_SHIFTS)))

    def invoice_date(c):
        c.inv_set(invoice_date=c.inv.invoice_date + timedelta(days=_signed(c.rng, DAY_SHIFTS)))

    def ledger_swap(c):
        if (r := c.cur_row()):
            c.row(invoice_date=_swap_day_month(r.invoice_date))

    def invoice_swap(c):
        c.inv_set(invoice_date=_swap_day_month(c.inv.invoice_date))

    def number_case(c):
        if c.rng.random() < 0.5:
            c.inv_set(invoice_number=c.inv.invoice_number.lower())
        elif (r := c.cur_row()):
            c.row(invoice_number=r.invoice_number.lower())

    def number_insert_sep(c):
        if c.rng.random() < 0.5:
            c.inv_set(invoice_number=_insert_sep(c.rng, c.inv.invoice_number))
        elif (r := c.cur_row()):
            c.row(invoice_number=_insert_sep(c.rng, r.invoice_number))

    def number_remove_sep(c):
        if c.rng.random() < 0.5:
            c.inv_set(invoice_number=_strip_seps(c.inv.invoice_number))
        elif (r := c.cur_row()):
            c.row(invoice_number=_strip_seps(r.invoice_number))

    def vendor_case(c):
        c.inv_set(vendor_name=c.rng.choice([str.lower, str.upper, str.title])(c.inv.vendor_name))

    def vendor_suffix(c):
        if c.rng.random() < 0.7:
            c.inv_set(vendor_name=_swap_suffix(c.rng, c.inv.vendor_name))
        elif (r := c.cur_row()):
            c.row(vendor=_swap_suffix(c.rng, r.vendor))

    def vendor_truncate(c):
        c.inv_set(vendor_name=_truncate(c.rng, c.inv.vendor_name))

    def vendor_typo(c):
        name = c.inv.vendor_name
        for _ in range(c.rng.randint(1, 4)):
            name = _typo(c.rng, name)
        c.inv_set(vendor_name=name)

    def currency(c):
        if c.rng.random() < 0.5:
            c.inv_set(currency=c.rng.choice(CURRENCIES))
        elif c.cur_row():
            c.row(currency=c.rng.choice(CURRENCIES))

    def abn(c):
        roll = c.rng.random()
        if roll < 0.4 and (r := c.cur_row()):
            c.row(abn=_digit_change(c.rng, r.abn))
        elif roll < 0.6:
            c.inv_set(abn=_digit_change(c.rng, c.inv.abn))  # fails checksum
        elif roll < 0.9:
            c.inv_set(abn=c.rng.choice(c.abns))  # another vendor's valid ABN
        elif c.cur_row():
            c.row(abn=None)

    def po(c):
        roll = c.rng.random()
        new = f"PO-{c.rng.randint(10000, 99999)}"
        if roll < 0.25:
            c.inv_set(po_number=None)
        elif roll < 0.5:
            c.row(po_number=None)
        elif roll < 0.75:
            c.inv_set(po_number=new)
        else:
            c.row(po_number=new.lower() if c.rng.random() < 0.3 else new)

    def status(c):
        c.row(status=c.rng.choice(STATUSES))

    def duplicate_row(c):
        if (r := c.cur_row()):
            c.ledger.insert(c.rng.randrange(len(c.ledger) + 1), r.model_copy())

    def drop_row(c):
        if c.target is not None:
            del c.ledger[c.target]
            c.target = None

    def shuffle_rows(c):
        c.rng.shuffle(c.ledger)
        c.target = None

    def ledger_near_duplicate(c):
        # Another row for the same vendor at the cent and day edges of rule 2.
        if (r := c.cur_row()):
            sib = r.model_copy(update={
                "invoice_number": r.invoice_number + c.rng.choice(["X", "-7", "0"]),
                "invoice_date": r.invoice_date + timedelta(days=_signed(c.rng, DAY_SHIFTS)),
                "amount": r.amount + Decimal(_signed(c.rng, [0, 1, 2])) / 100,
            })
            c.ledger.insert(c.rng.randrange(len(c.ledger) + 1), sib)

    def vendor_near_threshold(c):
        # Names chosen to score within about 2 points of the 75 and 90 thresholds.
        c.inv_set(vendor_name=c.rng.choice(c.edge_names))
        if c.rng.random() < 0.5:  # and often not in the ledger, to reach the unknown_vendor test
            c.inv_set(invoice_number=c.inv.invoice_number + "Z")

    return [ledger_amount, ledger_gst, invoice_total, invoice_total_consistent, ledger_date, invoice_date,
            ledger_swap, invoice_swap, number_case, number_insert_sep, number_remove_sep, vendor_case,
            vendor_suffix, vendor_truncate, vendor_typo, currency, abn, po, status, duplicate_row, drop_row,
            shuffle_rows, ledger_near_duplicate, vendor_near_threshold]


MUTATIONS = _mutations()
N_CASES = 2000


@pytest.fixture(scope="module")
def base():
    return generate_dataset(99, 150)


def _edge_names(ledger: list[LedgerRow]) -> list[str]:
    """Typo and truncation variants whose best score lands near 75 or 90."""
    rng = random.Random(7)
    vendors = sorted({r.vendor for r in ledger})
    out: list[str] = []
    for _ in range(4000):
        name = rng.choice(vendors)
        for _ in range(rng.randint(1, 6)):
            name = _typo(rng, name) if rng.random() < 0.7 else _truncate(rng, name)
        best = max(vendor_score(name, v) for v in vendors)
        if 73 <= best < 77 or 88 <= best < 92:
            out.append(name)
    return sorted(set(out))


def test_matcher_equals_reference_on_mutations(base):
    rng = random.Random(20261129)
    docs = [d.fields for d in base.docs]
    abns = sorted({r.abn for r in base.ledger if r.abn})
    edge_names = _edge_names(base.ledger)
    assert len(edge_names) >= 50
    used = {m.__name__: 0 for m in MUTATIONS}
    outcomes: dict[str, int] = {}
    diffs = []

    for case_no in range(N_CASES):
        inv = rng.choice(docs)
        ledger = list(base.ledger)
        roll = rng.random()
        if roll < 0.02:
            ledger = []
        elif roll < 0.12:
            ledger = rng.sample(ledger, rng.randint(1, len(ledger)))
        targets = [i for i, r in enumerate(ledger) if r.invoice_number == inv.invoice_number]
        target = targets[0] if targets else (rng.randrange(len(ledger)) if ledger else None)

        case = Case(rng, inv, ledger, target, abns, edge_names)
        applied = []
        for m in rng.sample(MUTATIONS, rng.randint(1, 3)):
            if m.__name__ in ("drop_row", "shuffle_rows") and rng.random() < 0.7:
                continue  # keep the matched row most of the time
            m(case)
            used[m.__name__] += 1
            applied.append(m.__name__)

        processed = rng.sample(docs, rng.randint(0, 8))
        if rng.random() < 0.25:  # same invoice seen earlier in the run
            processed.insert(rng.randrange(len(processed) + 1), case.inv)
        if rng.random() < 0.25:  # near duplicate earlier in the run
            near = case.inv.model_copy(update={
                "invoice_number": case.inv.invoice_number + rng.choice(["A", "-2", "9"]),
                "invoice_date": case.inv.invoice_date + timedelta(days=_signed(rng, DAY_SHIFTS)),
                "total": case.inv.total + Decimal(rng.choice([0, 0, 1, 2])) / 100,
            })
            processed.insert(rng.randrange(len(processed) + 1), near)

        want = _outcome(lambda: expected_outcome(case.inv, case.ledger, processed))

        def run_matcher():
            m = Matcher(case.ledger)
            for p in processed:
                m.record_processed(p)
            return m.decide(case.inv)

        have = _outcome(run_matcher)
        outcomes[str(want[:2])] = outcomes.get(str(want[:2]), 0) + 1
        if want != have:
            diffs.append(f"case {case_no} {applied}: reference {want}, matcher {have}, "
                         f"invoice {case.inv.invoice_number!r} {case.inv.vendor_name!r}")

    assert not diffs, _report(diffs)
    # The mutations must actually reach the interesting paths, not just one outcome.
    assert all(n > 0 for n in used.values()), used
    reached = " ".join(outcomes)
    for code in ("amount_mismatch", "gst_mismatch", "abn_mismatch", "currency_mismatch", "po_mismatch",
                 "date_drift", "date_swap", "duplicate", "near_duplicate", "unknown_vendor",
                 "vendor_borderline", "not_in_ledger", "invoice_number_variant", "cancelled_in_ledger",
                 "internal_check_failed"):
        assert code in reached, f"no mutated case reached {code}"
    assert "'match'" in reached
