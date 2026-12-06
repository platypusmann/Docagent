"""decide_document: extraction status first, matcher only for extracted fields."""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal as D

import pytest

from docagent.decision import SOURCE_EXTRACTION, SOURCE_MATCHER, SOURCE_NONE, decide_document
from docagent.extraction.models import ABORTED, EXTRACTED, HUMAN_REVIEW, ExtractionResult, TraceEntry
from docagent.matcher import Matcher
from docagent.schema import InvoiceFields, LedgerRow, LineItem

ABN = "51824753556"
FIELDS = InvoiceFields(
    vendor_name="Wattlebird Office Supplies Pty Ltd", abn=ABN, invoice_number="WOS-1001",
    invoice_date=date(2026, 3, 9), due_date=date(2026, 3, 23), currency="AUD", subtotal=D("300.00"),
    gst=D("30.00"), total=D("330.00"), po_number=None,
    line_items=[LineItem(description="Toner", amount=D("300.00"))],
)
ROW = LedgerRow(vendor="Wattlebird Office Supplies Pty Ltd", abn=ABN, invoice_number="WOS-1001",
                invoice_date=date(2026, 3, 9), due_date=None, currency="AUD", amount=D("330.00"),
                gst=D("30.00"), po_number=None, status="open")
TRACE = [TraceEntry("docintel", "prebuilt-invoice", cached=True), TraceEntry("tier1", "gpt-5-mini", 1.2, 900, 1000, 90)]


class ExplodingMatcher:
    """The matcher must never decide an abstained document. Registering it as pending is allowed."""

    def __init__(self):
        self.pending = []

    def decide(self, *_):
        raise AssertionError("matcher must not be called")

    def register_pending(self, doc_id, best):
        self.pending.append(doc_id)
        return {"registered": best is not None, "doc_id": doc_id}


def test_extraction_human_review_passes_through_without_matcher():
    res = ExtractionResult("doc_1", status=HUMAN_REVIEW, reason_codes=["missing_required_field", "low_confidence"],
                           trace=TRACE)
    d = decide_document(res, ExplodingMatcher())
    assert (d.decision, d.reason_codes, d.source) == (HUMAN_REVIEW, ["low_confidence", "missing_required_field"],
                                                       SOURCE_EXTRACTION)
    assert d.matched_ledger_index is None and d.findings == []
    assert d.extraction_trace[1]["model"] == "gpt-5-mini"
    json.dumps(d.to_dict())


def test_extraction_human_review_is_not_added_to_processed():
    m = Matcher([ROW])
    decide_document(ExtractionResult("a", status=HUMAN_REVIEW, reason_codes=["budget_exhausted"],
                                     fields=FIELDS.model_dump(mode="json")), m)
    assert m.processed.items == []


def test_aborted_run_returns_no_decision():
    d = decide_document(ExtractionResult("doc_2", status=ABORTED, trace=TRACE), ExplodingMatcher())
    assert d.decision is None and d.reason_codes == [] and d.source == SOURCE_NONE
    json.dumps(d.to_dict())


def test_extracted_invoice_goes_through_matcher():
    m = Matcher([ROW])
    res = ExtractionResult("doc_3", status=EXTRACTED, fields=FIELDS.model_dump(mode="json"), tier_used=1, trace=TRACE)
    d = decide_document(res, m)
    assert (d.decision, d.reason_codes, d.matched_ledger_index, d.source) == ("match", [], 0, SOURCE_MATCHER)
    assert any(f["rule"] == "total" and f["invoice_value"] == "330.00" for f in d.findings)
    assert len(m.processed.items) == 1
    again = decide_document(res, m)  # same invoice twice in one run
    assert again.reason_codes == ["duplicate"]
    json.dumps(again.to_dict())


def test_unknown_status_is_an_error():
    with pytest.raises(ValueError):
        decide_document(ExtractionResult("x", status="weird"), Matcher([ROW]))
