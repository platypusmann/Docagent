"""process_document: extraction under a TaskBudget, then the matcher. All mocked."""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal as D

import openai
import pytest
from types import SimpleNamespace

from docagent.extraction.config import CAP_SWEEP_USD, DEFAULT_CAP_USD
from docagent.matcher import Matcher
from docagent.runner import build_cost_model, process_document
from docagent.schema import LedgerRow
from test_extraction import LINES_PAGE, PDF, SETTINGS, completion, di_raw, header, item, make

ABN = "51824753556"
ROW = LedgerRow(vendor="Wattlebird Office Supplies Pty Ltd", abn=ABN, invoice_number="WOS-1001",
                invoice_date=date(2026, 3, 9), due_date=date(2026, 3, 23), currency="AUD", amount=D("330.00"),
                gst=D("30.00"), po_number="PO-50001", status="open")
LINES = [{"description": "Toner", "quantity": "2", "unit_price": "100.00", "amount": "200.00"},
         {"description": "Delivery", "quantity": None, "unit_price": None, "amount": "100.00"}]
# lines sum to 250, subtotal 300. The page prints the true 100.00, so a tier2_lines repair can be verified.
CHECK4_RAW = dict(lines=[item(200.0, "Toner", 2, 100.0), item(50.0, "Delivery")], content=LINES_PAGE)


class ExplodingMatcher:
    """The matcher must never decide an abstained document. Registering it as pending is allowed."""

    def __init__(self):
        self.pending = []

    def decide(self, *_):
        raise AssertionError("matcher must not be called")

    def register_pending(self, doc_id, best):
        self.pending.append(doc_id)
        return {"registered": best is not None, "doc_id": doc_id}


@pytest.fixture
def pdf(tmp_path):
    path = tmp_path / "invoice.pdf"
    path.write_bytes(PDF)
    return path


def run(tmp_path, pdf, cap, di_kwargs=None, llm=(), matcher=None):
    ex, di_client, oa = make(tmp_path, [di_raw(**(di_kwargs or {}))], list(llm))
    d = process_document(pdf, "doc_t", matcher or Matcher([ROW]), ex, cap)
    json.dumps(d.to_dict())  # always serialisable
    return d, oa


def kinds(d, allowed=True):
    return [e["kind"] for e in d.budget["ledger"] if e["allowed"] is allowed]


# ------------------------------------------------------------------ routing

def test_default_cap_clean_document_matches():
    assert DEFAULT_CAP_USD == "0.05"


def test_clean_document_goes_through_matcher(tmp_path, pdf):
    d, oa = run(tmp_path, pdf, DEFAULT_CAP_USD, llm=[completion(header())])
    assert (d.decision, d.reason_codes, d.tier_used, d.source) == ("match", [], 1, "matcher")
    assert kinds(d) == ["docintel", "tier1"] and d.budget["masked_actions"] == []
    assert D(d.budget["spent"]) == D("0.01") + D(500) * D("0.25") / 10**6 + D(120) * 2 / 10**6


@pytest.mark.parametrize("cap, tier2_allowed", [("0.012", False), ("0.02", False), ("0.036", True), ("0.046", True)])
def test_cap_sweep_for_a_document_that_needs_tier2(tmp_path, pdf, cap, tier2_allowed):
    d, oa = run(tmp_path, pdf, cap, {"conf": 0.5}, [completion(header()), completion(header())])
    if tier2_allowed:
        assert (d.decision, d.tier_used) == ("match", 2) and len(oa.requests) == 2
    else:  # confidence only: the default falls back to Tier 1 when Tier 2 is masked
        assert (d.decision, d.tier_used, d.source) == ("match", 1, "matcher")
        assert len(oa.requests) == 1 and d.budget["masked_actions"] == ["tier2"]
    assert D(d.budget["spent"]) <= D(cap)


@pytest.mark.parametrize("cap, tier2_allowed", [("0.012", False), ("0.02", False), ("0.036", True)])
def test_cap_sweep_for_a_document_that_fails_a_check(tmp_path, pdf, cap, tier2_allowed):
    # GST 35.00 fails checks 1 and 2: not confidence only, so a masked Tier 2 goes to human review.
    d, oa = run(tmp_path, pdf, cap, {"conf": 0.5}, [completion(header(gst="35.00")), completion(header())])
    if tier2_allowed:
        assert (d.decision, d.tier_used) == ("match", 2) and len(oa.requests) == 2
    else:
        assert (d.decision, d.reason_codes, d.source) == ("human_review", ["budget_exhausted"], "extraction")
        assert len(oa.requests) == 1 and d.budget["masked_actions"] == ["tier2"]
    assert D(d.budget["spent"]) <= D(cap)


@pytest.mark.parametrize("cap, allowed", [("0.036", False), ("0.046", True)])
def test_cap_sweep_for_a_document_that_needs_tier2_lines(tmp_path, pdf, cap, allowed):
    d, oa = run(tmp_path, pdf, cap, CHECK4_RAW, [completion(header()), completion({**header(), "line_items": LINES})])
    if allowed:
        assert d.tier_used == 2 and kinds(d) == ["docintel", "tier1", "tier2_lines"]
    else:
        assert d.reason_codes == ["budget_exhausted"] and d.budget["masked_actions"] == ["tier2_lines"]


def test_cap_sweep_points_are_configured():
    assert CAP_SWEEP_USD == ("0.012", "0.02", "0.036", "0.046")


def test_tier1_only_document_fits_at_the_lowest_sweep_point(tmp_path, pdf):
    d, _ = run(tmp_path, pdf, "0.012", llm=[completion(header())])
    assert d.decision == "match" and d.budget["masked_actions"] == []


def test_masked_docintel_means_no_calls_at_all(tmp_path, pdf):
    ex, di_client, oa = make(tmp_path, [di_raw()], [])
    d = process_document(pdf, "doc_t", ExplodingMatcher(), ex, "0.005")
    assert (d.decision, d.reason_codes) == ("human_review", ["budget_exhausted"])
    assert di_client.calls == 0 and oa.requests == [] and d.budget["masked_actions"] == ["docintel"]
    assert d.budget["spent"] == "0.0000000000"


def test_masked_tier2_never_calls_the_matcher(tmp_path, pdf):
    d, _ = run(tmp_path, pdf, "0.02", {"conf": 0.5}, [completion(header(gst="35.00"))], matcher=ExplodingMatcher())
    assert (d.decision, d.reason_codes, d.matched_ledger_index) == ("human_review", ["budget_exhausted"], None)
    assert d.findings == []


# -------------------------------------------------------- charging failures

def test_failed_tier1_call_is_charged_its_actual_usage(tmp_path, pdf):
    d, _ = run(tmp_path, pdf, "0.05", llm=[completion(None, finish="length", prompt=1100, out=800, reasoning=800),
                                           completion(header())])
    t1 = d.budget["ledger"][1]
    assert t1["kind"] == "tier1" and t1["usage_known"] is True
    assert D(t1["actual"]) == D(1100) * D("0.25") / 10**6 + D(800) * 2 / 10**6
    assert d.tier_used == 2


def test_refusal_is_charged_its_actual_usage(tmp_path, pdf):
    d, _ = run(tmp_path, pdf, "0.05", llm=[completion(None, refusal="no", prompt=900, out=12), completion(header())])
    assert D(d.budget["ledger"][1]["actual"]) == D(900) * D("0.25") / 10**6 + D(12) * 2 / 10**6


def test_api_error_without_usage_is_charged_worst_case(tmp_path, pdf):
    err = openai.APIConnectionError(request=SimpleNamespace(method="POST", url="https://x", headers={}))
    d, _ = run(tmp_path, pdf, "0.05", llm=[err, completion(header())])
    t1 = d.budget["ledger"][1]
    assert t1["usage_known"] is False and t1["actual"] == t1["worst_case"]


def test_docintel_error_is_charged_before_it_propagates(tmp_path, pdf):
    from azure.core.exceptions import HttpResponseError
    ex, _, _ = make(tmp_path, [HttpResponseError(message="boom")], [])
    seen = []
    with pytest.raises(HttpResponseError):
        ex.extract(PDF, "x", after_call=lambda p, u: seen.append((p.kind, u)))
    assert len(seen) == 1 and seen[0][0] == "docintel"
    u = seen[0][1]
    assert (u.pages, u.usage_known, u.outcome) == (1, False, "api_error")
    assert u.output == {"error": "HttpResponseError"} and len(u.input_hash) == 64


# ------------------------------------------------------------------ cache

def test_cached_docintel_is_charged_and_capped_like_live(tmp_path, pdf):
    ex, di_client, oa = make(tmp_path, [di_raw()], [completion(header()), completion(header())])
    m = Matcher([ROW])
    live = process_document(pdf, "a", m, ex, "0.05")
    cached = process_document(pdf, "b", Matcher([ROW]), ex, "0.05")
    assert di_client.calls == 1
    assert [e["from_cache"] for e in live.budget["ledger"]][0] is False
    assert [e["from_cache"] for e in cached.budget["ledger"]][0] is True
    assert live.budget["spent"] == cached.budget["spent"]
    # Below the page price, a cached document is masked exactly like a live one.
    blocked = process_document(pdf, "c", Matcher([ROW]), ex, "0.009")
    assert blocked.reason_codes == ["budget_exhausted"] and blocked.budget["masked_actions"] == ["docintel"]


def test_budget_block_shape(tmp_path, pdf):
    d, _ = run(tmp_path, pdf, "0.05", llm=[completion(header())])
    assert set(d.budget) >= {"cap", "spent", "remaining", "masked_actions", "ledger"}
    assert D(d.budget["cap"]) == D("0.05")
    assert D(d.budget["remaining"]) == D("0.05") - D(d.budget["spent"])


def test_cost_model_built_from_settings():
    cm = build_cost_model(SETTINGS)
    assert set(cm.models) == {"gpt-5-mini", "gpt-5"} and cm.page_prices == {"prebuilt-invoice": D("0.01")}
    assert (cm.safety_text, cm.safety_image) == (D("1.10"), D("1.10"))
