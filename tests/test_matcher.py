"""Hand-written matcher cases, independent of the generator."""

from __future__ import annotations

import json
import random
from datetime import date, timedelta
from decimal import Decimal as D

import pytest

from docagent.matcher import VENDOR_SCORER, LedgerIndex, Matcher
from docagent.reference_rules import (
    HUMAN_REVIEW, MATCH, MISMATCH, expected_outcome, normalise_vendor, vendor_score,
)
from docagent.schema import InvoiceFields, LedgerRow, LineItem

ABN = "51824753556"
OTHER_ABN = "53004085616"


def inv(**kw) -> InvoiceFields:
    base = dict(
        vendor_name="Wattlebird Office Supplies Pty Ltd", abn=ABN, invoice_number="WOS-1001",
        invoice_date=date(2026, 3, 9), due_date=date(2026, 3, 23), currency="AUD",
        subtotal=D("300.00"), gst=D("30.00"), total=D("330.00"), po_number="PO-50001",
        line_items=[LineItem(description="Toner", quantity=D("2"), unit_price=D("100.00"), amount=D("200.00")),
                    LineItem(description="Delivery", amount=D("100.00"))],
    )
    base.update(kw)
    return InvoiceFields(**base)


def usd(**kw) -> InvoiceFields:
    base = dict(vendor_name="Larkspur Cloud, LLC", abn=None, invoice_number="LKC-291", currency="USD",
                gst=D("0"), total=D("300.00"))
    base.update(kw)
    return inv(**base)


def row(**kw) -> LedgerRow:
    base = dict(vendor="Wattlebird Office Supplies Pty Ltd", abn=ABN, invoice_number="WOS-1001",
                invoice_date=date(2026, 3, 9), due_date=date(2026, 3, 23), currency="AUD",
                amount=D("330.00"), gst=D("30.00"), po_number="PO-50001", status="open")
    base.update(kw)
    return LedgerRow(**base)


def decide(invoice, ledger, processed=()):
    """Matcher result, after checking the reference agrees."""
    m = Matcher(ledger)
    for p in processed:
        m.record_processed(p)
    got = m.decide(invoice)
    ref = expected_outcome(invoice, ledger, list(processed))
    assert (got.decision, got.reason_codes, got.matched_ledger_index) == \
        (ref.decision, ref.reason_codes, ref.matched_ledger_index)
    return got


# ------------------------------------------------------------------ spec cases

def test_clean_match_and_findings_cover_every_rule():
    r = decide(inv(), [row()])
    assert (r.decision, r.reason_codes, r.matched_ledger_index) == (MATCH, [], 0)
    rules = [f.rule for f in r.findings]
    for rule in ("internal_check_1", "internal_check_6", "ledger_lookup", "duplicate_in_ledger",
                 "duplicate_in_run", "vendor_name", "abn", "currency", "total", "gst", "invoice_date",
                 "po_number", "ledger_status", "near_duplicate"):
        assert rule in rules, rule
    assert all(f.band == MATCH for f in r.findings)
    json.dumps(r.to_dict())  # serialisable


def test_fuzzy_score_tie_goes_to_lowest_ledger_index():
    # Two rows share the number, neither shares the vendor key, both names score the same.
    a = row(vendor="Larkspur Cloud Services Inc", abn=None, currency="USD", invoice_number="LKC-291",
            amount=D("300.00"), gst=D("0"), po_number="PO-50001")
    b = a.model_copy(update={"amount": D("999.00")})
    invoice = usd(vendor_name="Larkspur Cloud")
    s = vendor_score(invoice.vendor_name, a.vendor)
    assert 75 <= s < 90 and s == vendor_score(invoice.vendor_name, b.vendor)

    first = decide(invoice, [a, b])
    assert first.matched_ledger_index == 0 and "amount_mismatch" not in first.reason_codes
    swapped = decide(invoice, [b, a])
    assert swapped.matched_ledger_index == 0 and "amount_mismatch" in swapped.reason_codes


def test_empty_ledger():
    assert decide(inv(), []).reason_codes == ["unknown_vendor"]
    r = decide(usd(), [])
    assert (r.decision, r.reason_codes, r.matched_ledger_index) == (MISMATCH, ["unknown_vendor"], None)


def test_ledger_with_duplicate_rows():
    r = decide(inv(), [row(), row(status="approved")])
    assert (r.decision, r.reason_codes, r.matched_ledger_index) == (MISMATCH, ["duplicate"], 0)
    dup = next(f for f in r.findings if f.rule == "duplicate_in_ledger")
    assert dup.band == MISMATCH and dup.ledger_value == [0, 1]


def test_foreign_vendor_matched_by_fuzzy_name():
    led = [row(vendor="Larkspur Cloud Inc", abn=None, currency="USD", invoice_number="LKC-291",
               amount=D("300.00"), gst=D("0"))]
    r = decide(usd(), led)
    assert (r.decision, r.matched_ledger_index) == (MATCH, 0)
    assert decide(usd(vendor_name="Larkspur Cloud Services"), led).reason_codes == ["vendor_borderline"]


def test_processed_duplicate_via_decide():
    m = Matcher([row()])
    assert m.decide(inv()).decision == MATCH
    second = m.decide(inv(invoice_number="wos-1001"))  # case differs, normalised number does not
    assert (second.decision, second.reason_codes) == (MISMATCH, ["duplicate"])


def test_every_decided_invoice_joins_processed_even_internal_check_failures():
    m = Matcher([row()])
    bad = inv(total=D("340.00"))
    assert m.decide(bad).reason_codes == ["internal_check_failed"]
    assert m.decide(inv()).reason_codes == ["duplicate"]  # the failed one still counts as processed


def test_separator_variant_that_is_also_near_duplicate_of_another_row():
    variant = row(invoice_number="WOS1001")
    sibling = row(invoice_number="WOS-1077", invoice_date=date(2026, 3, 12), po_number=None)
    r = decide(inv(), [sibling, variant])
    assert (r.decision, r.reason_codes, r.matched_ledger_index) == \
        (HUMAN_REVIEW, ["invoice_number_variant", "near_duplicate"], 1)
    near = next(f for f in r.findings if f.rule == "near_duplicate")
    assert "ledger row 0" in near.detail


def test_variant_row_itself_never_counts_as_near_duplicate():
    r = decide(inv(), [row(invoice_number="WOS/1001")])
    assert r.reason_codes == ["invoice_number_variant"]


@pytest.mark.parametrize("status", ["cancelled", " Canceled", "VOID", "voided "])
def test_cancelled_row(status):
    r = decide(inv(), [row(status=status)])
    assert (r.decision, r.reason_codes) == (MISMATCH, ["cancelled_in_ledger"])


def test_near_duplicate_cent_buckets():
    base = [row()]
    for cents, expect in [(1, True), (-1, True), (2, False), (-2, False)]:
        sib = row(invoice_number="WOS-2000", amount=D("330.00") + D(cents) / 100, po_number=None)
        r = decide(inv(), base + [sib])
        assert ("near_duplicate" in r.reason_codes) is expect, cents


def test_sub_cent_totals_use_neighbouring_buckets():
    sib = row(invoice_number="WOS-2000", amount=D("329.995"), po_number=None)
    assert "near_duplicate" in decide(inv(), [row(), sib]).reason_codes


# ---------------------------------------------------------------- the index

def test_vendor_scorer_matches_reference_vendor_score():
    rng = random.Random(3)
    names = ["Wattlebird Office Supplies Pty Ltd", "Larkspur Cloud, LLC", "Kookaburra Catering Co",
             "Pty Ltd", "", "Zircon Peak Fabrication", "BLUEGUM DATA SVCS", "Coastal Incline Co"]
    for _ in range(300):
        a, b = rng.choice(names), rng.choice(names)
        assert vendor_score(a, b) == VENDOR_SCORER(normalise_vendor(a), normalise_vendor(b))


def test_best_vendor_score_equals_max_over_rows():
    from docagent.generator.build import generate_dataset
    ledger = generate_dataset(5, 120).ledger
    idx = LedgerIndex(ledger)
    assert len(idx.vendor_names) < len(ledger)  # distinct names only
    rng = random.Random(11)
    for _ in range(300):
        name = rng.choice(ledger).vendor
        for _ in range(rng.randint(0, 6)):
            i = rng.randrange(len(name)) if name else 0
            name = name[:i] + rng.choice("aeiou xyz") + name[i + 1:]
        assert idx.best_vendor_score(name) == max(vendor_score(name, r.vendor) for r in ledger)
    assert LedgerIndex([]).best_vendor_score("anything") == 0.0


def test_index_lists_keep_ledger_order():
    rows = [row(invoice_number=n) for n in ("A-1", "B-2", "a 1", "A1", "A-1")]
    idx = LedgerIndex(rows)
    assert idx.by_number["A-1"] == [0, 4]
    assert idx.by_loose["A1"] == [0, 2, 3, 4]
    assert [i for i, _ in idx.variants("A-1", "A1")] == [2, 3]
