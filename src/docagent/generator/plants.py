"""Planted problem variants and the outcome each one is meant to produce.

The intended outcome here is written by hand from the spec. The generator
computes the real expected outcome with reference_rules and fails if the two
disagree, so a bug in either one shows up at generation time.

Band edges are planted on both sides: 1 cent vs 2 cents, $1.00 vs $1.01,
3 vs 4 days of date drift, 7 vs 8 days for near duplicates, and a total that is
off by 1 vs 2 cents for internal check 1.

Cycled round robin, every plant appears once per 60 planted documents, so at
n=1000 each plant appears 10 times and every reason code has 20 or more.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from docagent.reference_rules import HUMAN_REVIEW, MATCH, MISMATCH


@dataclass(frozen=True)
class Plant:
    key: str  # unique variant name, written to ground truth
    group: str  # reason code family, used for round robin ordering
    kind: str  # what the builder does
    decision: str
    codes: tuple[str, ...]
    param: object = None
    currency: str = "AUD"  # AUD, or a foreign code for foreign plants
    note: str = ""


D = Decimal

PLANTS: list[Plant] = [
    # amount_mismatch: ledger amount moved, invoice stays consistent
    Plant("amount_plus_1c", "amount_mismatch", "ledger_amount", MATCH, (), D("0.01"), note="ledger total 1 cent above invoice, inside match band"),
    Plant("amount_minus_2c", "amount_mismatch", "ledger_amount", HUMAN_REVIEW, ("amount_mismatch",), D("-0.02"), note="ledger total 2 cents below invoice, review band"),
    Plant("amount_plus_100c", "amount_mismatch", "ledger_amount", HUMAN_REVIEW, ("amount_mismatch",), D("1.00"), note="ledger total $1.00 above invoice, top of review band"),
    Plant("amount_minus_101c", "amount_mismatch", "ledger_amount", MISMATCH, ("amount_mismatch",), D("-1.01"), note="ledger total $1.01 below invoice, just into mismatch"),
    Plant("amount_large", "amount_mismatch", "ledger_amount", MISMATCH, ("amount_mismatch",), D("37.40"), note="ledger total $37.40 above invoice"),
    # gst_mismatch: ledger GST moved, ledger amount unchanged
    Plant("gst_minus_1c", "gst_mismatch", "ledger_gst", MATCH, (), D("-0.01"), note="ledger GST 1 cent below invoice, inside match band"),
    Plant("gst_plus_2c", "gst_mismatch", "ledger_gst", HUMAN_REVIEW, ("gst_mismatch",), D("0.02"), note="ledger GST 2 cents above invoice, review band"),
    Plant("gst_minus_100c", "gst_mismatch", "ledger_gst", HUMAN_REVIEW, ("gst_mismatch",), D("-1.00"), note="ledger GST $1.00 below invoice, top of review band"),
    Plant("gst_plus_101c", "gst_mismatch", "ledger_gst", MISMATCH, ("gst_mismatch",), D("1.01"), note="ledger GST $1.01 above invoice, just into mismatch"),
    Plant("gst_large", "gst_mismatch", "ledger_gst", MISMATCH, ("gst_mismatch",), D("12.30"), note="ledger GST $12.30 above invoice"),
    # abn_mismatch: invoice prints a different but checksum-valid ABN
    Plant("abn_other_1", "abn_mismatch", "invoice_abn", MISMATCH, ("abn_mismatch",), note="invoice ABN is valid but not the ledger ABN"),
    Plant("abn_other_2", "abn_mismatch", "invoice_abn", MISMATCH, ("abn_mismatch",), note="invoice ABN is valid but not the ledger ABN"),
    Plant("abn_other_3", "abn_mismatch", "invoice_abn", MISMATCH, ("abn_mismatch",), note="invoice ABN is valid but not the ledger ABN"),
    # currency_mismatch
    Plant("currency_aud_vs_nzd", "currency_mismatch", "ledger_currency", MISMATCH, ("currency_mismatch",), "NZD", note="AUD invoice, ledger says NZD"),
    Plant("currency_usd_vs_aud", "currency_mismatch", "ledger_currency", MISMATCH, ("currency_mismatch",), "AUD", currency="USD", note="USD invoice, ledger says AUD"),
    Plant("currency_gbp_vs_aud", "currency_mismatch", "ledger_currency", MISMATCH, ("currency_mismatch",), "AUD", currency="GBP", note="GBP invoice, ledger says AUD"),
    # po_mismatch
    Plant("po_different_1", "po_mismatch", "po_different", MISMATCH, ("po_mismatch",), note="invoice and ledger PO numbers differ"),
    Plant("po_different_2", "po_mismatch", "po_different", MISMATCH, ("po_mismatch",), note="invoice and ledger PO numbers differ"),
    Plant("po_missing_on_invoice_1", "po_mismatch", "po_missing_invoice", HUMAN_REVIEW, ("po_mismatch",), note="PO on ledger, missing on invoice"),
    Plant("po_missing_on_invoice_2", "po_mismatch", "po_missing_invoice", HUMAN_REVIEW, ("po_mismatch",), note="PO on ledger, missing on invoice"),
    Plant("po_missing_on_ledger_1", "po_mismatch", "po_missing_ledger", HUMAN_REVIEW, ("po_mismatch",), note="PO on invoice, missing on ledger"),
    Plant("po_missing_on_ledger_2", "po_mismatch", "po_missing_ledger", HUMAN_REVIEW, ("po_mismatch",), note="PO on invoice, missing on ledger"),
    # date_drift: ledger date moved
    Plant("date_drift_plus_1", "date_drift", "ledger_date", HUMAN_REVIEW, ("date_drift",), 1, note="ledger date 1 day after invoice date"),
    Plant("date_drift_minus_3", "date_drift", "ledger_date", HUMAN_REVIEW, ("date_drift",), -3, note="ledger date 3 days before, top of review band"),
    Plant("date_drift_plus_4", "date_drift", "ledger_date", MISMATCH, ("date_drift",), 4, note="ledger date 4 days after, just into mismatch"),
    Plant("date_drift_minus_10", "date_drift", "ledger_date", MISMATCH, ("date_drift",), -10, note="ledger date 10 days before"),
    # date_swap: day 12 or under, day different from month
    Plant("date_swap_1", "date_swap", "date_swap", HUMAN_REVIEW, ("date_swap",), note="ledger date has day and month swapped"),
    Plant("date_swap_2", "date_swap", "date_swap", HUMAN_REVIEW, ("date_swap",), note="ledger date has day and month swapped"),
    # duplicate: second PDF of an earlier invoice in the same run
    Plant("duplicate_1", "duplicate", "duplicate", MISMATCH, ("duplicate",), note="same invoice number and vendor as an earlier document in this run"),
    Plant("duplicate_2", "duplicate", "duplicate", MISMATCH, ("duplicate",), note="same invoice number and vendor as an earlier document in this run"),
    Plant("duplicate_3", "duplicate", "duplicate", MISMATCH, ("duplicate",), note="same invoice number and vendor as an earlier document in this run"),
    # near_duplicate: extra ledger row, same vendor and total, different number
    Plant("near_dup_3_days", "near_duplicate", "near_duplicate", HUMAN_REVIEW, ("near_duplicate",), 3, note="another ledger row, same vendor and total, 3 days apart"),
    Plant("near_dup_7_days", "near_duplicate", "near_duplicate", HUMAN_REVIEW, ("near_duplicate",), -7, note="another ledger row, same vendor and total, 7 days apart, edge of window"),
    Plant("near_dup_8_days", "near_duplicate", "near_duplicate", MATCH, (), 8, note="another ledger row, same vendor and total, 8 days apart, just outside window"),
    # unknown_vendor
    Plant("unknown_vendor_1", "unknown_vendor", "unknown_vendor", MISMATCH, ("unknown_vendor",), note="vendor and ABN not in ledger"),
    Plant("unknown_vendor_2", "unknown_vendor", "unknown_vendor", MISMATCH, ("unknown_vendor",), note="vendor and ABN not in ledger"),
    Plant("unknown_vendor_3", "unknown_vendor", "unknown_vendor", MISMATCH, ("unknown_vendor",), note="vendor and ABN not in ledger"),
    # vendor names
    Plant("vendor_borderline_1", "vendor_borderline", "vendor_borderline", HUMAN_REVIEW, ("vendor_borderline",), note="printed vendor name scores 75 to 89 against ledger"),
    Plant("vendor_borderline_2", "vendor_borderline", "vendor_borderline", HUMAN_REVIEW, ("vendor_borderline",), note="printed vendor name scores 75 to 89 against ledger"),
    Plant("vendor_borderline_3", "vendor_borderline", "vendor_borderline", HUMAN_REVIEW, ("vendor_borderline",), note="printed vendor name scores 75 to 89 against ledger"),
    Plant("vendor_variant_ok_1", "vendor_borderline", "vendor_variant_ok", MATCH, (), note="printed vendor name variant scores 90+, should still match"),
    Plant("vendor_variant_ok_2", "vendor_borderline", "vendor_variant_ok", MATCH, (), note="printed vendor name variant scores 90+, should still match"),
    Plant("vendor_variant_ok_usd", "vendor_borderline", "vendor_variant_ok", MATCH, (), currency="USD", note="foreign vendor printed with a different company suffix, should still match"),
    # not_in_ledger
    Plant("not_in_ledger_1", "not_in_ledger", "not_in_ledger", MISMATCH, ("not_in_ledger",), note="known vendor, invoice number not in ledger"),
    Plant("not_in_ledger_2", "not_in_ledger", "not_in_ledger", MISMATCH, ("not_in_ledger",), note="known vendor, invoice number not in ledger"),
    Plant("not_in_ledger_3", "not_in_ledger", "not_in_ledger", MISMATCH, ("not_in_ledger",), note="known vendor, invoice number not in ledger"),
    # invoice_number_variant: ledger keyed the number with different separators
    Plant("inv_no_variant_drop", "invoice_number_variant", "invoice_number_variant", HUMAN_REVIEW, ("invoice_number_variant",), "drop", note="ledger invoice number has its separators removed"),
    Plant("inv_no_variant_slash", "invoice_number_variant", "invoice_number_variant", HUMAN_REVIEW, ("invoice_number_variant",), "slash", note="ledger invoice number uses a slash for the separator"),
    Plant("inv_no_variant_dot", "invoice_number_variant", "invoice_number_variant", HUMAN_REVIEW, ("invoice_number_variant",), "dot", note="ledger invoice number uses a dot for the separator"),
    # cancelled_in_ledger
    Plant("cancelled_1", "cancelled_in_ledger", "cancelled", MISMATCH, ("cancelled_in_ledger",), note="ledger record is cancelled"),
    Plant("cancelled_2", "cancelled_in_ledger", "cancelled", MISMATCH, ("cancelled_in_ledger",), note="ledger record is cancelled"),
    Plant("cancelled_3", "cancelled_in_ledger", "cancelled", MISMATCH, ("cancelled_in_ledger",), note="ledger record is cancelled"),
    # internal_check_failed: the invoice's own numbers do not add up
    Plant("ic1_total_off", "internal_check_failed", "ic_total", HUMAN_REVIEW, ("internal_check_failed",), D("10.00"), note="check 1: printed total is subtotal plus GST plus $10"),
    Plant("ic1_total_off_2c", "internal_check_failed", "ic_total", HUMAN_REVIEW, ("internal_check_failed",), D("0.02"), note="check 1: printed total off by 2 cents, just outside tolerance"),
    Plant("ic1_total_off_1c", "internal_check_failed", "ic_total", MATCH, (), D("0.01"), note="check 1: printed total off by 1 cent, inside tolerance, ledger matches within 1 cent"),
    Plant("ic2_gst_rate", "internal_check_failed", "ic_gst_rate", HUMAN_REVIEW, ("internal_check_failed",), note="check 2: GST is 12.5 percent of subtotal"),
    Plant("ic3_abn_checksum", "internal_check_failed", "ic_abn", HUMAN_REVIEW, ("internal_check_failed",), note="check 3: printed ABN fails the checksum"),
    Plant("ic4_lines_sum", "internal_check_failed", "ic_lines", HUMAN_REVIEW, ("internal_check_failed",), note="check 4: line amounts do not add up to the subtotal"),
    Plant("ic5_qty_price", "internal_check_failed", "ic_qty", HUMAN_REVIEW, ("internal_check_failed",), note="check 5: quantity times unit price differs from line amount"),
    Plant("ic6_due_before", "internal_check_failed", "ic_due", HUMAN_REVIEW, ("internal_check_failed",), note="check 6: due date is before invoice date"),
]


def ordered_plants() -> list[Plant]:
    """Round robin across groups, so taking the first k keeps coverage wide."""
    groups: dict[str, list[Plant]] = {}
    for p in PLANTS:
        groups.setdefault(p.group, []).append(p)
    out: list[Plant] = []
    while any(groups.values()):
        for g in list(groups):
            if groups[g]:
                out.append(groups[g].pop(0))
    return out
