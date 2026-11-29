"""Hand-built cases for the reference rules, independent of the generator.

Each case starts from one clean invoice and its matching ledger row, changes
one thing, and checks the decision and reason codes against the spec tables.
"""

from datetime import date, timedelta
from decimal import Decimal as D

import pytest

from docagent.reference_rules import (
    HUMAN_REVIEW, MATCH, MISMATCH, expected_outcome, internal_checks, normalise_vendor, vendor_score,
)
from docagent.schema import InvoiceFields, LedgerRow, LineItem

ABN = "51824753556"
OTHER_ABN = "53004085616"  # valid checksum, different number


def make_invoice(**kw) -> InvoiceFields:
    base = dict(
        vendor_name="Wattlebird Office Supplies Pty Ltd",
        abn=ABN,
        invoice_number="WOS-1001",
        invoice_date=date(2026, 3, 9),
        due_date=date(2026, 3, 23),
        currency="AUD",
        subtotal=D("300.00"),
        gst=D("30.00"),
        total=D("330.00"),
        po_number="PO-50001",
        line_items=[
            LineItem(description="Toner", quantity=D("2"), unit_price=D("100.00"), amount=D("200.00")),
            LineItem(description="Delivery", amount=D("100.00")),
        ],
    )
    base.update(kw)
    return InvoiceFields(**base)


def make_row(**kw) -> LedgerRow:
    base = dict(
        vendor="Wattlebird Office Supplies Pty Ltd", abn=ABN, invoice_number="WOS-1001",
        invoice_date=date(2026, 3, 9), due_date=date(2026, 3, 23), currency="AUD",
        amount=D("330.00"), gst=D("30.00"), po_number="PO-50001", status="open",
    )
    base.update(kw)
    return LedgerRow(**base)


def outcome(inv=None, rows=None, processed=()):
    o = expected_outcome(inv or make_invoice(), rows if rows is not None else [make_row()], processed)
    return o.decision, o.reason_codes


# ------------------------------------------------------------ internal checks

def test_clean_invoice_passes_all_six_checks():
    checks = internal_checks(make_invoice())
    assert [c.number for c in checks] == [1, 2, 3, 4, 5, 6]
    assert all(c.passed for c in checks)


@pytest.mark.parametrize("change, failed", [
    (dict(total=D("330.02")), 1),
    (dict(gst=D("37.50"), total=D("337.50")), 2),
    (dict(abn="51824753557"), 3),
    (dict(subtotal=D("310.00"), gst=D("31.00"), total=D("341.00")), 4),
    (dict(line_items=[LineItem(description="Toner", quantity=D("2"), unit_price=D("101.00"), amount=D("200.00")),
                      LineItem(description="Delivery", amount=D("100.00"))]), 5),
    (dict(due_date=date(2026, 3, 1)), 6),
])
def test_each_internal_check_fails_on_its_own(change, failed):
    checks = internal_checks(make_invoice(**change))
    assert [c.number for c in checks if not c.passed] == [failed]
    assert outcome(make_invoice(**change)) == (HUMAN_REVIEW, ["internal_check_failed"])


def test_total_one_cent_off_passes_check_1():
    assert all(c.passed for c in internal_checks(make_invoice(total=D("330.01"))))


def test_gst_free_aud_invoice_passes():
    inv = make_invoice(gst=D("0"), total=D("300.00"))
    assert all(c.passed for c in internal_checks(inv))


def test_foreign_skips_gst_and_abn_checks():
    inv = make_invoice(currency="USD", abn=None, gst=D("0"), total=D("300.00"))
    assert all(c.passed for c in internal_checks(inv))


# ------------------------------------------------------------------ matching

def test_clean_match():
    assert outcome() == (MATCH, [])


@pytest.mark.parametrize("delta, expected", [
    (D("0.01"), (MATCH, [])),
    (D("0.02"), (HUMAN_REVIEW, ["amount_mismatch"])),
    (D("1.00"), (HUMAN_REVIEW, ["amount_mismatch"])),
    (D("1.01"), (MISMATCH, ["amount_mismatch"])),
    (D("-1.01"), (MISMATCH, ["amount_mismatch"])),
])
def test_amount_bands(delta, expected):
    assert outcome(rows=[make_row(amount=D("330.00") + delta)]) == expected


@pytest.mark.parametrize("delta, expected", [
    (D("-0.01"), (MATCH, [])),
    (D("0.02"), (HUMAN_REVIEW, ["gst_mismatch"])),
    (D("1.00"), (HUMAN_REVIEW, ["gst_mismatch"])),
    (D("1.01"), (MISMATCH, ["gst_mismatch"])),
])
def test_gst_bands(delta, expected):
    assert outcome(rows=[make_row(gst=D("30.00") + delta)]) == expected


@pytest.mark.parametrize("days, expected", [
    (1, (HUMAN_REVIEW, ["date_drift"])),
    (-3, (HUMAN_REVIEW, ["date_drift"])),
    (4, (MISMATCH, ["date_drift"])),
    (-4, (MISMATCH, ["date_drift"])),
])
def test_date_drift_bands(days, expected):
    assert outcome(rows=[make_row(invoice_date=date(2026, 3, 9) + timedelta(days=days))]) == expected


def test_date_swap():
    # 9 March on the invoice, 3 September in the ledger.
    assert outcome(rows=[make_row(invoice_date=date(2026, 9, 3))]) == (HUMAN_REVIEW, ["date_swap"])


def test_no_swap_when_day_over_12():
    inv = make_invoice(invoice_date=date(2026, 3, 15), due_date=date(2026, 3, 30))
    rows = [make_row(invoice_date=date(2026, 3, 15) + timedelta(days=30))]
    assert outcome(inv, rows) == (MISMATCH, ["date_drift"])


def test_abn_mismatch():
    assert outcome(make_invoice(abn=OTHER_ABN)) == (MISMATCH, ["abn_mismatch"])


def test_currency_mismatch():
    assert outcome(rows=[make_row(currency="NZD")]) == (MISMATCH, ["currency_mismatch"])


@pytest.mark.parametrize("inv_po, led_po, expected", [
    (None, None, (MATCH, [])),
    ("PO-1", "po-1", (MATCH, [])),
    (None, "PO-1", (HUMAN_REVIEW, ["po_mismatch"])),  # missing on invoice
    ("PO-1", None, (HUMAN_REVIEW, ["po_mismatch"])),  # missing on ledger
    ("PO-1", "", (HUMAN_REVIEW, ["po_mismatch"])),  # blank ledger cell counts as missing
    ("PO-1", "PO-2", (MISMATCH, ["po_mismatch"])),
])
def test_po_rules(inv_po, led_po, expected):
    assert outcome(make_invoice(po_number=inv_po), [make_row(po_number=led_po)]) == expected


@pytest.mark.parametrize("status", ["cancelled", "Canceled", " VOID ", "voided", "Cancelled"])
def test_cancelled_statuses(status):
    assert outcome(rows=[make_row(status=status)]) == (MISMATCH, ["cancelled_in_ledger"])


@pytest.mark.parametrize("status", ["open", "approved", "paid", "voidable", "cancel pending"])
def test_other_statuses_are_not_cancelled(status):
    assert outcome(rows=[make_row(status=status)]) == (MATCH, [])


def test_currency_compared_uppercased_and_stripped_on_both_sides():
    # Pydantic already uppercases InvoiceFields.currency, so build one that skips validation.
    inv = make_invoice().model_copy(update={"currency": " aud "})
    assert outcome(inv, [make_row(currency="Aud ")]) == (MATCH, [])
    assert outcome(rows=[make_row(currency=" nzd")]) == (MISMATCH, ["currency_mismatch"])


def test_invoice_number_normalised_for_case_and_whitespace():
    assert outcome(make_invoice(invoice_number=" wos-1001 ")) == (MATCH, [])
    assert outcome(rows=[make_row(invoice_number="wos - 1001")]) == (MATCH, [])


# -------------------------------------------------------- invoice number variant

@pytest.mark.parametrize("ledger_number", ["WOS1001", "WOS 1001", "WOS/1001", "WOS.1001", "wos-10-01"])
def test_separator_variant_is_review_only(ledger_number):
    # Spec 5: exact lookup misses, separator-stripped retry hits. Review, and the
    # variant row must not also raise not_in_ledger or near_duplicate.
    assert outcome(rows=[make_row(invoice_number=ledger_number)]) == (HUMAN_REVIEW, ["invoice_number_variant"])


def test_variant_on_invoice_side_too():
    inv = make_invoice(invoice_number="WOS/1001")
    assert outcome(inv) == (HUMAN_REVIEW, ["invoice_number_variant"])


def test_exact_hit_wins_over_variant():
    rows = [make_row(invoice_number="WOS1001", amount=D("999.00")), make_row()]
    assert outcome(rows=rows) == (MATCH, [])


def test_variant_still_compares_other_fields():
    rows = [make_row(invoice_number="WOS1001", amount=D("345.00"))]
    assert outcome(rows=rows) == (MISMATCH, ["amount_mismatch", "invoice_number_variant"])


def test_variant_still_raises_near_duplicate_from_a_different_row():
    variant = make_row(invoice_number="WOS1001")
    sibling = make_row(invoice_number="WOS-1077", invoice_date=date(2026, 3, 12), po_number=None)
    assert outcome(rows=[variant, sibling]) == (HUMAN_REVIEW, ["invoice_number_variant", "near_duplicate"])


def test_variant_of_another_vendor_is_not_a_hit():
    other = make_row(vendor="Zircon Peak Fabrication Pty Ltd", abn=OTHER_ABN, invoice_number="WOS1001")
    known = make_row(invoice_number="WOS-0999", amount=D("55.00"), gst=D("5.00"))
    assert outcome(rows=[other, known]) == (MISMATCH, ["not_in_ledger"])


def test_different_digits_are_not_a_variant():
    rows = [make_row(invoice_number="WOS-1002", amount=D("55.00"), gst=D("5.00"))]
    assert outcome(rows=rows) == (MISMATCH, ["not_in_ledger"])


def test_not_in_ledger_known_vendor():
    rows = [make_row(invoice_number="WOS-0999", amount=D("55.00"), gst=D("5.00"))]
    assert outcome(rows=rows) == (MISMATCH, ["not_in_ledger"])


def test_unknown_vendor():
    inv = make_invoice(vendor_name="Zircon Peak Fabrication Pty Ltd", abn=OTHER_ABN, invoice_number="ZPF-1")
    assert outcome(inv) == (MISMATCH, ["unknown_vendor"])


def test_vendor_name_bands():
    assert vendor_score("Wattlebird Office Supplies Ltd", "Wattlebird Office Supplies Pty Ltd") == 100
    assert outcome(make_invoice(vendor_name="Wattlebird Office Supplies Ltd")) == (MATCH, [])
    border = "Wattlebird Office Supplies & Stationery"
    assert 75 <= vendor_score(border, "Wattlebird Office Supplies Pty Ltd") < 90
    assert outcome(make_invoice(vendor_name=border)) == (HUMAN_REVIEW, ["vendor_borderline"])


@pytest.mark.parametrize("printed, ledger", [
    ("Wattlebird Office Supplies Proprietary Limited", "Wattlebird Office Supplies Pty Ltd"),
    ("Wattlebird Office Supplies Limited", "Wattlebird Office Supplies Pty. Ltd."),
    ("Larkspur Cloud, LLC", "Larkspur Cloud Inc"),
    ("Larkspur Cloud Inc.", "Larkspur Cloud"),
    ("Kookaburra Catering Co", "Kookaburra Catering Pty Ltd"),
])
def test_new_suffixes_are_stripped(printed, ledger):
    assert vendor_score(printed, ledger) == 100


def test_suffix_words_inside_a_name_are_kept():
    # Only whole tokens are stripped: Coastal keeps its co, Incline keeps its inc.
    assert normalise_vendor("Coastal Incline Co Pty Ltd") == "coastal incline"


def test_foreign_vendor_keyed_by_name():
    inv = make_invoice(vendor_name="Larkspur Cloud Inc", abn=None, currency="USD", gst=D("0"), total=D("300.00"),
                       invoice_number="LKC-1")
    row = make_row(vendor="Larkspur Cloud Inc", abn=None, currency="USD", amount=D("300.00"), gst=D("0"),
                   invoice_number="LKC-1")
    assert outcome(inv, [row]) == (MATCH, [])
    assert outcome(inv, [row.model_copy(update={"currency": "AUD"})]) == (MISMATCH, ["currency_mismatch"])


def test_duplicate_in_run():
    first = make_invoice()
    assert outcome(processed=[first]) == (MISMATCH, ["duplicate"])


def test_duplicate_in_ledger():
    assert outcome(rows=[make_row(), make_row(status="approved")]) == (MISMATCH, ["duplicate"])


@pytest.mark.parametrize("days, expected", [
    (3, (HUMAN_REVIEW, ["near_duplicate"])),
    (-7, (HUMAN_REVIEW, ["near_duplicate"])),
    (8, (MATCH, [])),
])
def test_near_duplicate_window(days, expected):
    sibling = make_row(invoice_number="WOS-1002", invoice_date=date(2026, 3, 9) + timedelta(days=days), po_number=None)
    assert outcome(rows=[make_row(), sibling]) == expected


def test_near_duplicate_needs_same_total():
    sibling = make_row(invoice_number="WOS-1002", amount=D("330.02"))
    assert outcome(rows=[make_row(), sibling]) == (MATCH, [])


def test_mismatch_beats_review_and_codes_are_sorted():
    rows = [make_row(amount=D("330.50"), status="cancelled")]
    assert outcome(rows=rows) == (MISMATCH, ["amount_mismatch", "cancelled_in_ledger"])


def test_internal_check_failure_stops_before_ledger():
    assert outcome(make_invoice(total=D("340.00")), rows=[]) == (HUMAN_REVIEW, ["internal_check_failed"])
