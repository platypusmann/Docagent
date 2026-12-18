"""Extraction tests. Everything is mocked: no Azure calls, no network."""

from __future__ import annotations

import json
from decimal import Decimal
from types import SimpleNamespace

import openai
import pytest
from azure.core.exceptions import HttpResponseError

from docagent.extraction import config
from docagent.extraction.config import Settings, critical_fields
from docagent.extraction.docintel import DocIntel, map_result
from docagent.extraction.llm import LLMClient, LLMHeader, LLMHeaderWithLines, estimate_input_tokens, build_messages
from docagent.extraction.models import ABORTED, EXTRACTED, HUMAN_REVIEW, RunLimits, RunState
from docagent.extraction.pipeline import Extractor, parse_money, validate

ABN = "51824753556"
PDF = b"%PDF-1.4 fake invoice bytes"
IMAGE = "data:image/jpeg;base64,AAAA"


# ------------------------------------------------------------------ fixtures

def cur(amount, code="AUD", conf=0.97, content=None):
    return {"type": "currency", "valueCurrency": {"amount": amount, "currencyCode": code},
            "confidence": conf, "content": content or f"${amount:,.2f}"}


def s(value, conf=0.97):
    return {"type": "string", "valueString": value, "confidence": conf, "content": value}


def d(value, conf=0.97):
    return {"type": "date", "valueDate": value, "confidence": conf, "content": value}


def item(amount, desc="Toner", qty=None, price=None):
    obj = {"Description": s(desc), "Amount": cur(amount)}
    if qty is not None:
        obj["Quantity"] = {"type": "number", "valueNumber": qty, "confidence": 0.9, "content": str(qty)}
    if price is not None:
        obj["UnitPrice"] = cur(price)
    return {"type": "object", "valueObject": obj, "confidence": 0.9}


# Page text that prints the amounts a correct tier2_lines repair returns (LINES in the tests), so the
# provenance check can find them. The default page text has no amounts at all.
LINES_PAGE = ("TAX INVOICE\nDESCRIPTION QTY PRICE AMOUNT\nToner 2 $100.00 $200.00\nDelivery $100.00\n"
              "Sub Total $300.00\nGST $30.00\nTOTAL $330.00")


def di_raw(conf=0.97, currency="AUD", lines=None, drop=(), extra=None, content="TAX INVOICE ... page text"):
    fields = {
        "VendorName": s("Wattlebird Office Supplies Pty Ltd", conf),
        "VendorTaxId": s("51 824 753 556", conf),
        "InvoiceId": s("WOS-1001", conf),
        "InvoiceDate": d("2026-03-09", conf),
        "DueDate": d("2026-03-23", conf),
        "SubTotal": cur(300.0, currency, conf),
        "TotalTax": cur(30.0, currency, conf),
        "InvoiceTotal": cur(330.0, currency, conf),
        "PurchaseOrder": s("PO-50001", conf),
        "Items": {"type": "array", "valueArray": lines if lines is not None else
                  [item(200.0, "Toner", 2, 100.0), item(100.0, "Delivery")]},
    }
    for k in drop:
        fields.pop(k, None)
    fields.update(extra or {})
    return {"apiVersion": "2024-11-30", "modelId": "prebuilt-invoice", "content": content,
            "documents": [{"docType": "invoice", "fields": fields, "confidence": 1.0}]}


def header(**kw):
    base = dict(vendor_name="Wattlebird Office Supplies Pty Ltd", abn=ABN, invoice_number="WOS-1001",
                invoice_date="2026-03-09", due_date="2026-03-23", currency="AUD", subtotal="300.00",
                gst="30.00", total="330.00", po_number="PO-50001")
    base.update(kw)
    return base


def completion(content=None, finish="stop", refusal=None, prompt=500, out=120, reasoning=0):
    msg = SimpleNamespace(content=json.dumps(content) if isinstance(content, dict) else content, refusal=refusal)
    usage = SimpleNamespace(prompt_tokens=prompt, completion_tokens=out,
                            completion_tokens_details=SimpleNamespace(reasoning_tokens=reasoning))
    return SimpleNamespace(choices=[SimpleNamespace(finish_reason=finish, message=msg)], usage=usage)


class FakeOpenAI:
    """Returns queued completions and records every request."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.requests = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kw):
        self.requests.append(kw)
        if not self.responses:
            raise AssertionError("unexpected extra LLM call")
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


class FakeDIClient:
    def __init__(self, *results):
        self.results = list(results)
        self.calls = 0

    def begin_analyze_document(self, model_id, body, **kw):
        self.calls += 1
        assert model_id == "prebuilt-invoice" and kw["pages"] == "1"
        r = self.results.pop(0)
        if isinstance(r, Exception):
            raise r
        from azure.ai.documentintelligence.models import AnalyzeResult
        return SimpleNamespace(result=lambda: AnalyzeResult(r))


class FakeClock:
    def __init__(self):
        self.t = 1000.0
        self.sleeps = []

    def __call__(self):
        return self.t

    def sleep(self, secs):
        self.sleeps.append(secs)
        self.t += secs


SETTINGS = Settings(tier1_deployment="gpt-5-mini", tier2_deployment="gpt-5")


def make(tmp_path, di_results, llm_responses, before_call=None, run=None):
    clock = FakeClock()
    di_client = FakeDIClient(*di_results)
    oa = FakeOpenAI(*llm_responses)
    ex = Extractor(DocIntel(di_client, tmp_path / "di", clock=clock, sleep=clock.sleep),
                   LLMClient(oa, clock=clock), SETTINGS, before_call=before_call, run=run,
                   render_image=lambda _: IMAGE)
    return ex, di_client, oa


def has_image(request) -> bool:
    user = request["messages"][1]["content"]
    return isinstance(user, list) and any(p["type"] == "image_url" for p in user)


# --------------------------------------------------------------- DI mapping

def test_di_mapping_header_fields_and_lines():
    di = map_result(di_raw())
    f = di.fields
    assert f["vendor_name"].value == "Wattlebird Office Supplies Pty Ltd"
    assert f["abn"].value == "51 824 753 556"  # raw from VendorTaxId, LLM normalises to digits
    assert str(f["invoice_date"].value) == "2026-03-09"
    assert f["total"].value == Decimal("330.0") and f["total"].confidence == 0.97
    assert f["currency"].value == "AUD"
    assert [li.amount for li in di.line_items] == [Decimal("200.0"), Decimal("100.0")]
    assert di.line_items[0].quantity == Decimal("2") and di.line_items[0].unit_price == Decimal("100.0")
    assert di.line_items[1].quantity is None
    assert di.content.startswith("TAX INVOICE")


def test_di_mapping_missing_fields_are_none_with_zero_confidence():
    di = map_result(di_raw(drop=("VendorTaxId", "PurchaseOrder", "DueDate", "Items")))
    for name in ("abn", "po_number", "due_date"):
        assert di.fields[name].value is None and di.fields[name].confidence == 0.0
    assert di.line_items == []


def test_di_mapping_line_without_amount_is_dropped():
    di = map_result(di_raw(lines=[item(50.0), {"type": "object", "valueObject": {"Description": s("Note")}}]))
    assert len(di.line_items) == 1 and di.dropped_lines == 1


def test_di_mapping_no_documents():
    di = map_result({"apiVersion": "x", "modelId": "prebuilt-invoice", "content": "", "documents": []})
    assert all(f.value is None and f.confidence == 0.0 for f in di.fields.values())


# ------------------------------------------------------------------- routing

def test_clean_high_confidence_is_tier1_only(tmp_path):
    ex, di_client, oa = make(tmp_path, [di_raw()], [completion(header())])
    res = ex.extract(PDF, "doc_x")
    assert res.status == EXTRACTED and res.tier_used == 1 and res.reason_codes == []
    assert di_client.calls == 1 and len(oa.requests) == 1
    assert not has_image(oa.requests[0])
    req = oa.requests[0]
    assert req["model"] == "gpt-5-mini" and req["reasoning_effort"] == "minimal" and req["max_completion_tokens"] == 800
    assert req["response_format"]["json_schema"]["strict"] is True
    assert res.fields["total"] == "330.00" and res.fields["abn"] == ABN
    assert [c["passed"] for c in res.internal_checks] == [True] * 6


def test_low_confidence_goes_to_tier2_with_image(tmp_path):
    ex, _, oa = make(tmp_path, [di_raw(conf=0.62)], [completion(header()), completion(header())])
    res = ex.extract(PDF)
    assert res.status == EXTRACTED and res.tier_used == 2
    assert res.min_critical_confidence == pytest.approx(0.62)
    assert any(r.startswith("low_di_confidence") for r in res.escalation_reasons)
    t2 = oa.requests[1]
    assert t2["model"] == "gpt-5" and t2["reasoning_effort"] == "low" and t2["max_completion_tokens"] == 2000
    assert has_image(t2)
    img = [p for p in t2["messages"][1]["content"] if p["type"] == "image_url"][0]["image_url"]
    assert img["url"].startswith("data:image/jpeg;base64,") and img["detail"] == "high"
    assert "low_di_confidence" in t2["messages"][1]["content"][0]["text"]


def test_check_4_failure_asks_tier2_for_lines(tmp_path):
    # DI reads lines summing to 250, header says subtotal 300.
    raw = di_raw(lines=[item(200.0, "Toner", 2, 100.0), item(50.0, "Delivery")], content=LINES_PAGE)
    lines = [{"description": "Toner", "quantity": "2", "unit_price": "100.00", "amount": "200.00"},
             {"description": "Delivery", "quantity": None, "unit_price": None, "amount": "100.00"}]
    ex, _, oa = make(tmp_path, [raw], [completion(header()), completion({**header(), "line_items": lines})])
    res = ex.extract(PDF)
    assert any("internal_check_4_failed" in r for r in res.escalation_reasons)
    t2 = oa.requests[1]
    assert t2["max_completion_tokens"] == 3000
    assert t2["response_format"]["json_schema"]["name"] == "LLMHeaderWithLines"
    assert res.status == EXTRACTED and res.tier_used == 2
    assert [li["amount"] for li in res.fields["line_items"]] == ["200.00", "100.00"]


def test_line_items_not_sent_to_llm_when_check_4_passes(tmp_path):
    ex, _, oa = make(tmp_path, [di_raw()], [completion(header())])
    ex.extract(PDF)
    assert oa.requests[0]["response_format"]["json_schema"]["name"] == "LLMHeader"


def test_tier1_length_escalates_without_retry(tmp_path):
    ex, _, oa = make(tmp_path, [di_raw()], [completion(None, finish="length", out=800, reasoning=800),
                                            completion(header())])
    res = ex.extract(PDF)
    assert [r["model"] for r in oa.requests] == ["gpt-5-mini", "gpt-5"]  # no second Tier 1 call
    assert res.trace[1].outcome == "length" and res.trace[1].reasoning_tokens == 800
    assert "tier1_call_failed:length" in res.escalation_reasons
    assert res.status == EXTRACTED and res.tier_used == 2


@pytest.mark.parametrize("bad", [
    completion(None, refusal="I can't help with that"),
    completion(""),
    completion("   "),
])
def test_tier1_refusal_or_empty_escalates(tmp_path, bad):
    ex, _, oa = make(tmp_path, [di_raw()], [bad, completion(header())])
    res = ex.extract(PDF)
    assert len(oa.requests) == 2 and res.tier_used == 2


def test_tier1_api_error_escalates(tmp_path):
    err = openai.APIConnectionError(request=SimpleNamespace(method="POST", url="https://x", headers={}))
    ex, _, oa = make(tmp_path, [di_raw()], [err, completion(header())])
    res = ex.extract(PDF)
    assert res.trace[1].outcome == "api_error" and res.tier_used == 2


def test_tier2_failing_validation_gives_human_review_with_codes(tmp_path):
    # Tier 2 returns a total that does not add up and no ABN.
    bad = header(total="345.00", abn=None)
    ex, _, oa = make(tmp_path, [di_raw(conf=0.5)], [completion(header()), completion(bad)])
    res = ex.extract(PDF)
    assert res.status == HUMAN_REVIEW and res.tier_used == 0
    assert res.reason_codes == ["missing_required_field"]
    assert len(oa.requests) == 2


def test_tier2_internal_check_failure_code(tmp_path):
    ex, _, _ = make(tmp_path, [di_raw(conf=0.5)], [completion(header()), completion(header(total="345.00"))])
    res = ex.extract(PDF)
    assert res.status == HUMAN_REVIEW and res.reason_codes == ["internal_check_failed"]
    assert res.fields["total"] == "345.00"  # best attempt kept for the reviewer


def test_tier2_unusable_output_is_low_confidence(tmp_path):
    ex, _, _ = make(tmp_path, [di_raw(conf=0.5)], [completion(header()), completion(None, finish="length")])
    res = ex.extract(PDF)
    assert res.status == HUMAN_REVIEW and res.reason_codes == ["low_confidence"] and res.fields is None


def test_tier2_output_replaces_tier1(tmp_path):
    ex, _, _ = make(tmp_path, [di_raw(conf=0.5)],
                    [completion(header(po_number="PO-1")), completion(header(po_number=None))])
    res = ex.extract(PDF)
    assert res.tier_used == 2 and res.fields["po_number"] is None


def test_before_call_false_stops_with_budget_exhausted(tmp_path):
    seen = []

    def hook(planned):
        seen.append(planned)
        return planned.kind != "tier1"

    ex, di_client, oa = make(tmp_path, [di_raw()], [], before_call=hook)
    res = ex.extract(PDF)
    assert res.status == HUMAN_REVIEW and res.reason_codes == ["budget_exhausted"]
    assert di_client.calls == 1 and oa.requests == []
    assert [p.kind for p in seen] == ["docintel", "tier1"]
    assert seen[0].pages == 1 and seen[1].max_output_tokens == 800 and seen[1].est_input_tokens > 0


def test_before_call_blocking_docintel_makes_no_calls(tmp_path):
    ex, di_client, oa = make(tmp_path, [di_raw()], [], before_call=lambda p: False)
    res = ex.extract(PDF)
    assert res.reason_codes == ["budget_exhausted"] and di_client.calls == 0 and oa.requests == []


def test_before_call_sees_tier2_with_image_tokens(tmp_path):
    seen = []
    # GST 35.00 fails a check, so the blocked Tier 2 is not a confidence-only fallback.
    ex, _, oa = make(tmp_path, [di_raw(conf=0.5)], [completion(header(gst="35.00"))],
                     before_call=lambda p: seen.append(p) or p.kind != "tier2")
    res = ex.extract(PDF)
    assert res.reason_codes == ["budget_exhausted"] and len(oa.requests) == 1
    assert seen[-1].kind == "tier2" and seen[-1].est_input_tokens >= config.IMAGE_TOKENS_ESTIMATE


# ------------------------------------------------------------ strict parsing

def test_nested_total_is_a_failed_parse(tmp_path):
    nested = header(total={"amount": "330.00", "currency": "AUD"})
    ex, _, oa = make(tmp_path, [di_raw()], [completion(nested), completion(header())])
    res = ex.extract(PDF)
    assert res.trace[1].outcome == "parse" and "total" in res.trace[1].detail
    assert res.tier_used == 2


def test_numeric_total_is_a_failed_parse():
    with pytest.raises(Exception):
        LLMHeader.model_validate_json(json.dumps(header(total=330.0)))


def test_string_total_converts_to_decimal():
    v = validate(LLMHeader.model_validate_json(json.dumps(header(total="330.00"))), map_result(di_raw()).line_items)
    assert v.ok and v.fields.total == Decimal("330.00") and isinstance(v.fields.total, Decimal)


@pytest.mark.parametrize("raw, ok", [("1234.50", True), ("1,234.50", True), ("-5", True),
                                     ("$1234.50", False), ("1234.50 AUD", False), ("12e3", False), ("", False)])
def test_parse_money(raw, ok):
    if ok:
        assert isinstance(parse_money(raw), Decimal)
    else:
        with pytest.raises(ValueError):
            parse_money(raw)


def test_bad_date_format_is_a_parse_error():
    v = validate(LLMHeader(**header(invoice_date="09/03/2026")), map_result(di_raw()).line_items)
    assert not v.ok and any("invoice_date" in e for e in v.parse_errors)


# ------------------------------------------------------------------- foreign

def test_foreign_drops_abn_and_gst_from_critical_and_required(tmp_path):
    assert critical_fields("USD") == ("vendor_name", "invoice_number", "invoice_date", "total")
    assert critical_fields("AUD") == config.CRITICAL_FIELDS
    raw = di_raw(currency="USD", drop=("VendorTaxId", "TotalTax"), extra={
        "SubTotal": cur(300.0, "USD"), "InvoiceTotal": cur(300.0, "USD")})
    usd = header(abn=None, gst=None, currency="USD", subtotal="300.00", total="300.00")
    ex, _, oa = make(tmp_path, [raw], [completion(usd)])
    res = ex.extract(PDF)
    # ABN and TotalTax missing from DI would be 0.0 confidence for AUD, but not for USD.
    assert res.status == EXTRACTED and res.tier_used == 1 and len(oa.requests) == 1
    assert res.fields["gst"] == "0" and res.fields["abn"] is None


def test_aud_missing_abn_is_required():
    v = validate(LLMHeader(**header(abn=None)), map_result(di_raw()).line_items)
    assert "abn" in v.missing


# ------------------------------------------------------------ cache, throttle

def test_cache_hit_makes_no_di_call(tmp_path):
    ex, di_client, _ = make(tmp_path, [di_raw()], [completion(header()), completion(header())])
    ex.extract(PDF)
    assert di_client.calls == 1
    res = ex.extract(PDF)
    assert di_client.calls == 1 and res.trace[0].cached is True
    assert ex.docintel.cache_path(PDF).exists()


def test_throttle_sleeps_between_live_calls(tmp_path):
    clock = FakeClock()
    client = FakeDIClient(di_raw(), di_raw(), di_raw())
    di = DocIntel(client, tmp_path, min_interval_s=3.5, clock=clock, sleep=clock.sleep)
    di.analyze(b"a")
    clock.t += 1.0  # only 1 second passes before the next call
    di.analyze(b"b")
    assert clock.sleeps == [pytest.approx(2.5)]
    clock.t += 10.0
    di.analyze(b"c")
    assert len(clock.sleeps) == 1  # enough time passed, no sleep


def _http_error(status, headers=None):
    resp = SimpleNamespace(status_code=status, headers=headers or {}, reason="Too Many Requests",
                           text=lambda: "", content_type="application/json")
    err = HttpResponseError(message="rate limited", response=resp)
    err.status_code = status
    return err


def test_429_retries_once_after_retry_after(tmp_path):
    clock = FakeClock()
    client = FakeDIClient(_http_error(429, {"Retry-After": "7"}), di_raw())
    di = DocIntel(client, tmp_path, clock=clock, sleep=clock.sleep)
    extraction, _ = di.analyze(PDF)
    assert client.calls == 2 and 7.0 in clock.sleeps and extraction.fields["total"].value == Decimal("330.0")


def test_second_429_fails_without_looping(tmp_path):
    clock = FakeClock()
    client = FakeDIClient(_http_error(429), _http_error(429), di_raw())
    di = DocIntel(client, tmp_path, clock=clock, sleep=clock.sleep)
    with pytest.raises(HttpResponseError):
        di.analyze(PDF)
    assert client.calls == 2


def test_other_http_errors_are_not_retried(tmp_path):
    clock = FakeClock()
    client = FakeDIClient(_http_error(500), di_raw())
    with pytest.raises(HttpResponseError):
        DocIntel(client, tmp_path, clock=clock, sleep=clock.sleep).analyze(PDF)
    assert client.calls == 1


# ------------------------------------------------------------------ run limits

def test_run_limits_abort_cleanly(tmp_path):
    run = RunState(RunLimits(max_docs=5, max_total_tokens=2000))
    ex, _, oa = make(tmp_path, [di_raw(), di_raw()], [completion(header(), prompt=900, out=300)], run=run)
    assert run.start_doc()
    first = ex.extract(PDF, "a")
    assert first.status == EXTRACTED and run.tokens_used == 1200
    assert run.start_doc()
    second = ex.extract(PDF + b"2", "b")
    assert second.status == ABORTED and second.reason_codes == []
    assert len(oa.requests) == 1 and run.aborted and "max_total_tokens" in run.aborted
    assert not run.start_doc()


def test_run_limits_max_docs():
    run = RunState(RunLimits(max_docs=2))
    assert run.start_doc() and run.start_doc() and not run.start_doc()
    assert "max_docs" in run.aborted


# ------------------------------------------------------------------ trace

def test_result_is_json_serialisable_with_estimates(tmp_path):
    ex, _, _ = make(tmp_path, [di_raw(conf=0.5)], [completion(header(), prompt=700, out=150, reasoning=40),
                                                   completion(header(), prompt=1900, out=400, reasoning=200)])
    res = ex.extract(PDF, "doc_x")
    data = json.loads(json.dumps(res.to_dict()))
    steps = [t["step"] for t in data["trace"]]
    assert steps == ["docintel", "tier1", "tier2"]
    t2 = data["trace"][2]
    assert t2["est_input_tokens"] > config.IMAGE_TOKENS_ESTIMATE and t2["actual_input_tokens"] == 1900
    assert t2["reasoning_tokens"] == 200 and t2["finish_reason"] == "stop"


def test_estimate_counts_schema_text_and_image():
    di = map_result(di_raw())
    text_only = estimate_input_tokens(build_messages(di), LLMHeader)
    with_image = estimate_input_tokens(build_messages(di, image_data_url=IMAGE), LLMHeader)
    assert with_image - text_only == config.IMAGE_TOKENS_ESTIMATE
    assert estimate_input_tokens(build_messages(di), LLMHeaderWithLines) > text_only
