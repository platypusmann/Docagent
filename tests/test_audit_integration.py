"""Audit log wired through runner.process_document, plus telemetry safety. All mocked, no network."""

from __future__ import annotations

import importlib.util
import json
import socket
import sys
from datetime import date
from decimal import Decimal as D
from pathlib import Path

import pytest

from docagent import telemetry
from docagent.audit import AuditLogger, anchors_path, verify
from docagent.matcher import Matcher
from docagent.runner import process_document, run_manifest
from docagent.schema import LedgerRow
from test_extraction import PDF, SETTINGS, completion, di_raw, header, make

ABN = "51824753556"
ROW = LedgerRow(vendor="Wattlebird Office Supplies Pty Ltd", abn=ABN, invoice_number="WOS-1001",
                invoice_date=date(2026, 3, 9), due_date=date(2026, 3, 23), currency="AUD", amount=D("330.00"),
                gst=D("30.00"), po_number="PO-50001", status="open")
ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def pdf(tmp_path):
    p = tmp_path / "invoice.pdf"
    p.write_bytes(PDF)
    return p


def entries(path: Path) -> list[dict]:
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines()]


def run_doc(tmp_path, pdf, cap="0.05", conf=0.5, llm=None, store_outputs=True, prepare=None):
    ex, _, oa = make(tmp_path, [di_raw(conf=conf)], llm if llm is not None else [completion(header()), completion(header())])
    if prepare:
        prepare(ex)
    log_file = tmp_path / "logs" / "run_t.jsonl"
    with AuditLogger(log_file, "run_t", store_outputs=store_outputs) as log:
        try:
            d = process_document(pdf, "doc_t", Matcher([ROW]), ex, cap, audit=log)
        except Exception as e:
            d = e
    return d, log_file


# ------------------------------------------------------------ one document

def test_document_produces_every_step_and_costs_add_up(tmp_path, pdf):
    d, path = run_doc(tmp_path, pdf)
    es = entries(path)
    assert [e["step"] for e in es] == ["doc_received", "docintel", "tier1", "tier2", "validation", "match", "decision"]
    assert verify(path, anchors_path(path)).ok
    assert all(e["task_id"] == "doc_t" for e in es)

    logged = sum(D(e["cost"]["actual"]) for e in es if e["step"] in ("docintel", "tier1", "tier2"))
    assert logged == D(d.budget["spent"]) == D(es[-1]["cost"]["spent"])

    by = {e["step"]: e for e in es}
    assert by["doc_received"]["input_hash"] == by["docintel"]["input_hash"]  # both hash the PDF bytes
    assert by["docintel"]["confidence"]["total"] == 0.5 and by["docintel"]["actor"] == "prebuilt-invoice"
    assert by["tier1"]["actor"] == "gpt-5-mini" and by["tier2"]["actor"] == "gpt-5"
    assert by["tier1"]["input_hash"] != by["tier2"]["input_hash"]
    assert by["tier2"]["output"]["content"]["total"] == "330.00"
    assert by["validation"]["output"]["tier_used"] == 2
    assert any(r.startswith("low_di_confidence") for r in by["validation"]["output"]["escalation_reasons"])
    assert len(by["match"]["output"]["findings"]) >= 10
    assert (by["decision"]["decision"], by["decision"]["reason_codes"]) == (d.decision, d.reason_codes) == ("match", [])

    anchor = json.loads(anchors_path(path).read_text(encoding="utf-8").splitlines()[-1])
    assert (anchor["seq"], anchor["hash"], anchor["reason"]) == (es[-1]["seq"], es[-1]["hash"], "document_end")


def test_masked_tier2_is_logged_when_it_happens(tmp_path, pdf):
    # GST 35.00 fails a check, so the masked Tier 2 is not a confidence-only fallback.
    d, path = run_doc(tmp_path, pdf, cap="0.02", llm=[completion(header(gst="35.00"))])
    es = entries(path)
    assert [e["step"] for e in es] == ["doc_received", "docintel", "tier1", "budget_mask", "validation", "decision"]
    mask = es[3]
    assert mask["reason_codes"] == ["budget_exhausted"] and mask["output"]["masked_kind"] == "tier2"
    assert D(mask["cost"]["worst_case"]) > D(mask["cost"]["remaining"])
    assert es[-1]["decision"] == "human_review" and es[-1]["reason_codes"] == ["budget_exhausted"]


def test_spend_survives_a_crash_after_tier1(tmp_path, pdf):
    def boom(_):
        raise RuntimeError("renderer crashed")

    err, path = run_doc(tmp_path, pdf, prepare=lambda ex: setattr(ex, "render_image", boom))
    assert isinstance(err, RuntimeError)
    es = entries(path)
    assert [e["step"] for e in es] == ["doc_received", "docintel", "tier1"]  # no decision, but the spend is there
    tier1 = es[2]
    assert D(tier1["cost"]["actual"]) == D(500) * D("0.25") / 10**6 + D(120) * 2 / 10**6
    assert sum(D(e["cost"]["actual"]) for e in es[1:]) == D("0.01") + D(tier1["cost"]["actual"])
    assert verify(path).ok


def test_unexpected_exception_in_model_call_is_charged_worst_case(tmp_path, pdf):
    _, path = run_doc(tmp_path, pdf, conf=0.97, llm=[ValueError("client bug")])
    tier1 = entries(path)[-1]
    assert tier1["step"] == "tier1" and tier1["cost"]["usage_known"] is False
    assert tier1["cost"]["actual"] == tier1["cost"]["worst_case"] and tier1["output"] == {"error": "ValueError"}


def test_store_outputs_false_leaves_no_invoice_values(tmp_path, pdf):
    _, path = run_doc(tmp_path, pdf, store_outputs=False)
    text = path.read_text(encoding="utf-8")
    for value in ("Wattlebird", "WOS-1001", "330.00", ABN, "PO-50001", "2026-03-09", "Toner", "page text"):
        assert value not in text, value
    es = entries(path)
    assert all(e["output"]["redacted"] for e in es)
    assert verify(path).ok


# -------------------------------------------------------------- manifest

def test_run_manifest_has_what_is_needed_to_reproduce():
    m = run_manifest(SETTINGS, "0.05")
    for key in ("spec_sha256", "prompt_fingerprint", "calibration_matches", "pricing", "cap_usd", "routing",
                "matching", "deployments", "python", "packages", "git"):
        assert key in m, key
    assert m["calibration_matches"] is True and m["routing"]["confidence_threshold"] == 0.7
    assert m["routing"]["po_critical_when_present"] is True and m["routing"]["fallback_tier1_on_mask"] is True
    assert m["packages"]["tiktoken"] and len(m["git"]["commit"] or "x" * 40) == 40
    json.dumps(m, default=str)


# ---------------------------------------------------------------- telemetry

def test_telemetry_failure_does_not_change_the_decision(tmp_path, pdf, monkeypatch, capsys):
    baseline, _ = run_doc(tmp_path / "a", pdf)
    from opentelemetry import trace

    def broken(*a, **k):
        raise RuntimeError("exporter down")

    monkeypatch.setattr(trace, "get_tracer", broken)
    monkeypatch.setattr(trace, "get_current_span", broken)
    broken_run, path = run_doc(tmp_path / "b", pdf)
    assert (broken_run.decision, broken_run.reason_codes, broken_run.budget["spent"]) == \
        (baseline.decision, baseline.reason_codes, baseline.budget["spent"])
    assert verify(path, anchors_path(path)).ok  # the local anchor still written
    err = capsys.readouterr().err
    assert err.count("could not start document span") == 1 and err.count("could not emit anchor event") == 1


def test_setup_telemetry_is_off_without_connection_string(monkeypatch):
    called = []
    import azure.monitor.opentelemetry as azmon
    monkeypatch.setattr(azmon, "configure_azure_monitor", lambda **k: called.append(k))
    assert telemetry.setup_telemetry() is False and called == [] and not telemetry.enabled()


def test_setup_failure_is_caught_and_never_prints_the_secret(monkeypatch, capsys):
    secret = "InstrumentationKey=00000000-0000-0000-0000-000000000000;IngestionEndpoint=https://example"
    monkeypatch.setenv("APPLICATIONINSIGHTS_CONNECTION_STRING", secret)
    assert telemetry.setup_telemetry() is False  # conftest makes configure_azure_monitor raise
    err = capsys.readouterr().err
    assert "setup failed" in err and "InstrumentationKey" not in err and "00000000" not in err


def test_importing_telemetry_configures_nothing():
    import importlib
    importlib.reload(telemetry)
    assert telemetry.enabled() is False


def test_suite_cannot_open_network_connections():
    from conftest import NetworkBlocked
    with pytest.raises(NetworkBlocked):
        socket.create_connection(("example.com", 443), timeout=1)


# --------------------------------------------------------------- explain

def test_explain_task_prints_the_trail(tmp_path, pdf, capsys):
    _, path = run_doc(tmp_path, pdf)
    spec = importlib.util.spec_from_file_location("explain_task", ROOT / "scripts" / "explain_task.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.main([str(path), "doc_t"]) == 0
    out = capsys.readouterr().out
    assert "OK" in out and "FINAL: match" in out and "escalated because: low_di_confidence" in out
    lines = path.read_text(encoding="utf-8").splitlines()
    obj = json.loads(lines[2])
    obj["cost"]["actual"] = "0.0000000000"
    lines[2] = json.dumps(obj)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    assert mod.main([str(path), "doc_t"]) == 1
    assert "Refusing to explain" in capsys.readouterr().out
