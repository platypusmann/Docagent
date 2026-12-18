"""Step 12a: tier2_lines provenance check and the pending registry for abstained documents. All mocked."""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal as D

import pytest

from docagent.audit import AuditLogger, anchors_path, verify
from docagent.decision import SOURCE_EXTRACTION, decide_document
from docagent.extraction.llm import LLMHeaderWithLines
from docagent.extraction.models import EXTRACTED, HUMAN_REVIEW, ExtractionResult
from docagent.extraction.pipeline import (
    REPAIR_ACCEPTED, REPAIR_REJECTED, ocr_money_digits, unverified_line_values,
)
from docagent.matcher import PENDING_DETAIL, Matcher
from docagent.runner import process_document
from docagent.schema import InvoiceFields, LedgerRow, LineItem
from test_extraction import ABN, PDF, completion, di_raw, header, item, make

# OCR text around the two dev cases, as Document Intelligence returned it.
DOC_0030_TEXT = ("DESCRIPTION\nQTY\nPRICE\nAMOUNT\nWarehouse storage, per pallet week\n10\n$16.36\n$163.60\n"
                 "Fuel levy\n$36.41\nNet amount\n$185.01\nGST\n$18.50\nTOTAL (AUD)\n$203.51")
DOC_0066_TEXT = "A1 poster print\n2\n$38.96\n$77.92\nDesign arid artwork\n$1.115.16\nPull-up banner (additional)"


def lines_header(lines: list[dict]) -> LLMHeaderWithLines:
    return LLMHeaderWithLines.model_validate({**header(), "line_items": lines})


def line(amount: str, desc: str = "Item", qty: str | None = None, price: str | None = None) -> dict:
    return {"description": desc, "quantity": qty, "unit_price": price, "amount": amount}


# ------------------------------------------------------------ provenance unit

def test_invented_amount_21_41_is_rejected():
    parsed = lines_header([line("163.60", "Warehouse storage", "10", "16.36"), line("21.41", "Fuel levy")])
    bad, checked = unverified_line_values(parsed, DOC_0030_TEXT)
    assert bad == ["line_items[1].amount=21.41"]
    assert checked == 3  # two amounts and one unit price, no quantities


def test_1115_16_is_found_in_the_ocr_token_1_115_16():
    assert "111516" in ocr_money_digits(DOC_0066_TEXT)
    bad, _ = unverified_line_values(lines_header([line("1115.16", "Design and artwork"), line("77.92", "Poster",
                                                                                              "2", "38.96")]),
                                    DOC_0066_TEXT)
    assert bad == []


def test_tokens_are_whole_numbers_never_a_concatenated_stream():
    # 10 then $16.36 must not combine into 1016.36. ABNs, quantities and dates are not money tokens.
    toks = ocr_money_digits("10\n$16.36\nABN 34 358 617 682\nQTY 12\n05.07.2026\n$1,234.50")
    assert toks == {"1636", "123450"}
    bad, _ = unverified_line_values(lines_header([line("1016.36")]), "10\n$16.36")
    assert bad == ["line_items[0].amount=1016.36"]


def test_values_are_quantized_to_cents_before_comparing():
    bad, _ = unverified_line_values(lines_header([line("16.4", qty="2", price="8.2")]), "$16.40\n$8.20")
    assert bad == []


def test_quantity_is_not_checked_but_unit_price_is():
    bad, _ = unverified_line_values(lines_header([line("150.00", qty="999", price="75.00")]), "$150.00")
    assert bad == ["line_items[0].unit_price=75.00"]


# ------------------------------------------------------- provenance in routing

CHECK4_DI = [item(150.0, "A"), item(50.0, "B"), item(50.0, "C")]  # sum 250, subtotal 300


def run_repair(tmp_path, page: str, repaired: list[dict]):
    ex, _, oa = make(tmp_path, [di_raw(lines=CHECK4_DI, content=page)],
                     [completion(header()), completion({**header(), "line_items": repaired})])
    return ex.extract(PDF, "doc_r"), oa


def test_one_bad_value_out_of_several_rejects_the_whole_repair(tmp_path):
    page = "A $150.00\nB $50.00\nC $50.00\nSub Total $300.00\nGST $30.00\nTotal $330.00"
    res, oa = run_repair(tmp_path, page, [line("150.00", "A"), line("100.00", "B"), line("50.00", "C")])
    assert len(oa.requests) == 2  # Tier 2 was called once, no retry
    assert res.status == HUMAN_REVIEW and res.reason_codes == ["internal_check_failed"]
    assert res.line_repair == {"kind": "tier2_lines", "status": REPAIR_REJECTED, "checked": 3,
                               "unverified": ["line_items[1].amount=100.00"]}
    # The document keeps DI's lines (and Tier 1's header): none of Tier 2's lines survive.
    assert [li["amount"] for li in res.fields["line_items"]] == ["150.0", "50.0", "50.0"]
    assert any(r.startswith("tier2_lines_rejected:") and "100.00" in r for r in res.escalation_reasons)


def test_a_repair_printed_on_the_page_is_accepted(tmp_path):
    page = "A $150.00\nB $100.00\nC $50.00\nSub Total $300.00\nGST $30.00\nTotal $330.00"
    res, _ = run_repair(tmp_path, page, [line("150.00", "A"), line("100.00", "B"), line("50.00", "C")])
    assert res.status == EXTRACTED and res.tier_used == 2
    assert res.line_repair["status"] == REPAIR_ACCEPTED and res.line_repair["unverified"] == []


def test_rejection_is_in_the_audit_log_and_the_chain_verifies(tmp_path):
    pdf = tmp_path / "invoice.pdf"
    pdf.write_bytes(PDF)
    page = "A $150.00\nB $50.00\nC $50.00\nSub Total $300.00"
    ex, _, _ = make(tmp_path, [di_raw(lines=CHECK4_DI, content=page)],
                    [completion(header()), completion({**header(), "line_items": [line("150.00"), line("100.00"),
                                                                                  line("50.00")]})])
    log_file = tmp_path / "logs" / "run_t.jsonl"
    with AuditLogger(log_file, "run_t") as log:
        d = process_document(pdf, "doc_t", Matcher([]), ex, "0.05", audit=log)
    es = [json.loads(x) for x in log_file.read_text(encoding="utf-8").splitlines()]
    v = next(e for e in es if e["step"] == "validation")
    assert v["output"]["line_repair"]["unverified"] == ["line_items[1].amount=100.00"]
    assert v["decision"] == "human_review" and v["reason_codes"] == ["internal_check_failed"]
    dec = next(e for e in es if e["step"] == "decision")
    assert dec["output"]["pending_registry"]["registered"] is True
    assert d.line_repair["status"] == REPAIR_REJECTED
    assert verify(log_file, anchors_path(log_file)).ok


# ------------------------------------------------------------ pending registry

FIELDS = InvoiceFields(
    vendor_name="Wattlebird Office Supplies Pty Ltd", abn=ABN, invoice_number="WOS-1001",
    invoice_date=date(2026, 3, 9), due_date=date(2026, 3, 23), currency="AUD", subtotal=D("300.00"),
    gst=D("30.00"), total=D("330.00"), po_number=None,
    line_items=[LineItem(description="Toner", amount=D("300.00"))],
)
ROW = LedgerRow(vendor="Wattlebird Office Supplies Pty Ltd", abn=ABN, invoice_number="WOS-1001",
                invoice_date=date(2026, 3, 9), due_date=None, currency="AUD", amount=D("330.00"),
                gst=D("30.00"), po_number=None, status="open")
BEST = {"source": "tier1", "vendor_name": "Wattlebird Office Supplies Pty Ltd", "abn": ABN,
        "invoice_number": "WOS-1001", "total": "330.00", "invoice_date": "2026-03-09", "currency": "AUD"}


def abstained(doc_id: str, best: dict | None) -> ExtractionResult:
    return ExtractionResult(doc_id, status=HUMAN_REVIEW, reason_codes=["budget_exhausted"], best_attempt=best)


def test_pending_hit_gives_human_review_duplicate_naming_the_pending_document():
    m = Matcher([ROW])
    first = decide_document(abstained("doc_a", BEST), m)
    assert first.source == SOURCE_EXTRACTION and first.pending["registered"] is True
    r = m.decide(FIELDS, "doc_b")
    assert (r.decision, r.reason_codes) == ("human_review", ["duplicate"])
    dup = next(f for f in r.findings if f.rule == "duplicate_in_run")
    assert dup.band == "human_review" and dup.detail.startswith(f"{PENDING_DETAIL} doc_a")


def test_processed_hit_is_still_a_mismatch_even_with_a_pending_entry_too():
    m = Matcher([ROW])
    m.register_pending("doc_p", BEST)
    assert m.decide(FIELDS, "doc_a").decision == "human_review"  # the pending hit
    r = m.decide(FIELDS, "doc_b")  # doc_a is now processed
    assert (r.decision, r.reason_codes) == ("mismatch", ["duplicate"])
    assert "processed invoice" in next(f for f in r.findings if f.rule == "duplicate_in_run").detail


def test_processed_hit_without_pending_entries_is_unchanged():
    m = Matcher([ROW])
    assert m.decide(FIELDS, "doc_a").decision == "match"
    assert m.decide(FIELDS, "doc_b").reason_codes == ["duplicate"]


def test_a_document_never_matches_its_own_pending_entry():
    m = Matcher([ROW])
    m.register_pending("doc_a", BEST)
    r = m.decide(FIELDS, "doc_a")
    assert (r.decision, r.reason_codes) == ("match", [])


def test_pending_near_duplicate_goes_to_human_review_naming_the_document():
    m = Matcher([ROW])
    m.register_pending("doc_a", {**BEST, "invoice_number": "WOS-0999", "invoice_date": "2026-03-06"})
    r = m.decide(FIELDS, "doc_b")
    assert (r.decision, r.reason_codes) == ("human_review", ["near_duplicate"])
    assert f"{PENDING_DETAIL} doc_a" in next(f for f in r.findings if f.rule == "near_duplicate").detail


def test_abstained_document_with_no_fields_registers_nothing():
    m = Matcher([ROW])
    d = decide_document(abstained("doc_a", None), m)
    assert d.pending == {"registered": False, "doc_id": "doc_a", "reason": "no best-attempt fields"}
    assert m.processed.items == []
    assert m.decide(FIELDS, "doc_b").decision == "match"


@pytest.mark.parametrize("best, reason", [
    ({**BEST, "vendor_name": None, "abn": None}, "no vendor name or ABN"),
    ({**BEST, "invoice_number": None, "total": None}, "no invoice number, and no total with a date"),
])
def test_unusable_best_attempt_registers_nothing_and_says_why(best, reason):
    m = Matcher([ROW])
    out = m.register_pending("doc_a", best)
    assert out["registered"] is False and out["reason"] == reason and m.processed.items == []


def test_masked_docintel_registers_nothing(tmp_path):
    pdf = tmp_path / "invoice.pdf"
    pdf.write_bytes(PDF)
    ex, _, _ = make(tmp_path, [di_raw()], [])
    m = Matcher([ROW])
    d = process_document(pdf, "doc_a", m, ex, "0.005")
    assert d.reason_codes == ["budget_exhausted"] and d.pending["registered"] is False
    assert m.processed.items == []


def test_tier2_masked_registers_tier1_fields_and_catches_the_later_copy(tmp_path):
    # The doc_0009 and doc_0037 case: the original abstains on a masked Tier 2, its copy is clean.
    pdf = tmp_path / "invoice.pdf"
    pdf.write_bytes(PDF)
    m = Matcher([ROW.model_copy(update={"po_number": "PO-50001"})])  # the fake invoice prints PO-50001
    # Tier 1 GST 35.00 fails a check, so the masked Tier 2 sends doc_a to review (no confidence-only fallback).
    ex, _, _ = make(tmp_path / "a", [di_raw(conf=0.5)], [completion(header(gst="35.00"))])
    first = process_document(pdf, "doc_a", m, ex, "0.02")
    assert first.reason_codes == ["budget_exhausted"] and first.budget["masked_actions"] == ["tier2"]
    assert first.pending["registered"] is True and first.pending["source"] == "tier1"
    ex2, _, _ = make(tmp_path / "b", [di_raw()], [completion(header())])
    second = process_document(pdf, "doc_b", m, ex2, "0.02")
    assert (second.decision, second.reason_codes) == ("human_review", ["duplicate"])


def test_best_attempt_falls_back_to_di_when_tier1_does_not_parse(tmp_path):
    ex, _, _ = make(tmp_path, [di_raw()], [completion(None, finish="length", out=800, reasoning=800)])
    res = ex.extract(PDF, "doc_a", before_call=lambda p: p.kind != "tier2")
    assert res.reason_codes == ["budget_exhausted"]
    assert res.best_attempt["source"] == "docintel" and res.best_attempt["invoice_number"] == "WOS-1001"
    assert res.best_attempt["total"] == "330.0" and res.best_attempt["abn"] == ABN


# ------------------------------------------------- step 12d: colon decimal after a currency symbol

def test_colon_read_for_the_decimal_point_counts_after_a_currency_symbol():
    # doc_0011's OCR text prints the unit price as $7:61.
    page = "Cat6 patch lead 2m\n8\n$7:61\n$60.88"
    assert "761" in ocr_money_digits(page)
    bad, checked = unverified_line_values(lines_header([line("60.88", "Cat6 patch lead 2m", "8", "7.61")]), page)
    assert bad == [] and checked == 2


@pytest.mark.parametrize("page", ["Delivered 14:30", "V8#129:10", "ABN 90 602 628:333", "AUD 7:61"])
def test_colon_without_a_currency_symbol_directly_before_is_not_money(page):
    assert not any(t in ocr_money_digits(page) for t in ("1430", "12910", "761"))
    bad, _ = unverified_line_values(lines_header([line("14.30"), line("7.61")]), page)
    assert bad == ["line_items[0].amount=14.30", "line_items[1].amount=7.61"]


def test_currency_codes_and_prefixed_symbols_also_count():
    assert {"5618", "123450", "1200"} <= ocr_money_digits("NZ$56:18 US$1,234:50 EUR12:00")


def test_invented_8_35_is_still_rejected_next_to_23_35_and_2_34():
    bad, _ = unverified_line_values(lines_header([line("8.35", "Delivery")]), "Delivery\n$23.35\n$2.34")
    assert bad == ["line_items[0].amount=8.35"]


def test_940_08_is_still_rejected_when_the_only_token_is_5940_comma_08():
    # The $ misread as a 5 is not an accepted OCR confusion.
    bad, _ = unverified_line_values(lines_header([line("940.08", "Sanitary service (additional)")]),
                                    "Sanitary service (additional)\n5940,08")
    assert bad == ["line_items[0].amount=940.08"]


def test_a_back_solved_value_is_rejected_even_with_colon_tokens_on_the_page():
    # Subtotal 185.01, first line 163.60, the model back-solves 21.41. The page prints 36.41, with a colon.
    page = "Warehouse storage\n10\n$16.36\n$163.60\nFuel levy\n$36:41\nNet amount\n$185.01"
    bad, _ = unverified_line_values(lines_header([line("163.60", "Warehouse storage", "10", "16.36"),
                                                  line("21.41", "Fuel levy")]), page)
    assert bad == ["line_items[1].amount=21.41"]
