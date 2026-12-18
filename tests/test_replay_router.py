"""Step 12d: replay length failure at the cap, router variants with the PO rule, guard split, slices. Mocked."""

from __future__ import annotations

from decimal import Decimal as D

import pytest

from docagent import evaluate as ev
from docagent.extraction.models import RunState
from docagent.extraction.pipeline import DEFAULT_POLICY, Extractor
from docagent.extraction.providers import RecordingProvider, ReplayProvider
from docagent.matcher import Matcher
from docagent.replay import POLICIES, REPLAY_IMAGE, ROUTER_VARIANTS, UNLIMITED, Collection
from docagent.runner import process_document
from test_collect_replay import CHECK4_LINES, LINES, ROW
from test_evaluate import dataset  # noqa: F401  (fixture)
from test_extraction import IMAGE, LINES_PAGE, PDF, SETTINGS, completion, di_raw, header, make, s


# ------------------------------------------------------------- replay length failure

def test_replayed_answer_longer_than_the_cap_is_a_live_style_length_failure(tmp_path):
    pdf = tmp_path / "invoice.pdf"
    pdf.write_bytes(PDF)
    # Live: check 4 fails, Tier 2 is asked for lines (cap 3000) and answers with 2500 output tokens.
    ex, _, _ = make(tmp_path, [di_raw(lines=CHECK4_LINES, content=LINES_PAGE)],
                    [completion(header()), completion({**header(), "line_items": LINES}, prompt=2300, out=2500,
                                                      reasoning=2300)])
    rec = RecordingProvider(ex.provider)
    ex.provider = rec
    live = process_document(pdf, "doc_t", Matcher([ROW]), ex, "0.05")
    assert live.tier_used == 2

    # Replay under tier2_only: DI has lines, so it asks for plain tier2, capped at 2000 output tokens.
    replay = ReplayProvider({"doc_t": rec.records["doc_t"]})
    rx = Extractor(None, None, SETTINGS, run=RunState(UNLIMITED), render_image=lambda _: REPLAY_IMAGE,
                   provider=replay, policy=POLICIES["tier2_only"])
    d = process_document(pdf, "doc_t", Matcher([ROW]), rx, "0.05")
    assert (d.decision, d.reason_codes, d.tier_used) == ("human_review", ["low_confidence"], 0)
    t2 = next(t for t in d.extraction_trace if t["step"] == "tier2")
    assert (t2["outcome"], t2["finish_reason"], t2["output_tokens"], t2["reasoning_tokens"]) == \
        ("length", "length", 2000, 2000)
    entry = next(e for e in d.budget["ledger"] if e["kind"] == "tier2")
    assert D(entry["actual"]) == D(2300) * D("1.25") / 10**6 + D(2000) * 10 / 10**6  # billed at the cap
    assert not entry["invariant_violated"] and not d.budget["invariant_violated"]
    f = replay.fidelity[-1]
    assert f["length_at_cap"] and not f["exact"] and "length failure" in f["note"]


def test_answers_within_the_cap_are_unchanged(tmp_path):
    pdf = tmp_path / "invoice.pdf"
    pdf.write_bytes(PDF)
    ex, _, _ = make(tmp_path, [di_raw(conf=0.5)], [completion(header()), completion(header(), out=1500)])
    rec = RecordingProvider(ex.provider)
    ex.provider = rec
    process_document(pdf, "doc_t", Matcher([ROW]), ex, "0.05")
    replay = ReplayProvider({"doc_t": rec.records["doc_t"]})
    rx = Extractor(None, None, SETTINGS, run=RunState(UNLIMITED), render_image=lambda _: IMAGE, provider=replay)
    d = process_document(pdf, "doc_t", Matcher([ROW]), rx, "0.05")
    assert d.tier_used == 2 and all(f["exact"] and not f["length_at_cap"] for f in replay.fidelity)


# ---------------------------------------------------------------- router variants

def test_router_variants_are_named_and_configured():
    assert ROUTER_VARIANTS == ("routed_t90", "routed_t90_po", "routed_t80", "routed_t80_po",
                               "routed_t70", "routed_t70_po", "routed_t60", "routed_t60_po")
    for name in ROUTER_VARIANTS:
        p = POLICIES[name]
        assert p.fallback_tier1_on_mask and p.escalate and p.run_tier1 and p.use_models
        assert p.confidence_threshold == int(name[8:10]) / 100
        assert p.po_critical_when_present == name.endswith("_po")
    # Since step 12e the default is routed_t70_po. The old default stays available, exactly.
    assert DEFAULT_POLICY.confidence_threshold == 0.70 and DEFAULT_POLICY.po_critical_when_present
    assert DEFAULT_POLICY.fallback_tier1_on_mask
    a, b = POLICIES["routed"].to_dict(), POLICIES["routed_t70_po"].to_dict()
    assert {**a, "name": ""} == {**b, "name": ""}
    old = POLICIES["routed_old_default"]
    assert (old.confidence_threshold, old.po_critical_when_present, old.fallback_tier1_on_mask) == (0.90, False, False)
    for legacy in ("routed_fallback", "routed_vendor_noncritical"):
        assert POLICIES[legacy].confidence_threshold == 0.90 and not POLICIES[legacy].po_critical_when_present


def _extract(tmp_path, raw, policy):
    ex, _, oa = make(tmp_path, [raw], [completion(header()), completion(header())])
    ex.policy = POLICIES[policy]
    return ex.extract(PDF, "doc_t"), oa


def test_po_rule_escalates_a_low_confidence_po_that_di_returned(tmp_path):
    raw = di_raw(extra={"PurchaseOrder": s("PO-50001", 0.4)})
    plain, oa1 = _extract(tmp_path / "a", raw, "routed_t90")
    with_po, oa2 = _extract(tmp_path / "b", raw, "routed_t90_po")
    assert len(oa1.requests) == 1 and plain.tier_used == 1  # po_number is not critical
    assert len(oa2.requests) == 2 and with_po.tier_used == 2
    assert "low_di_confidence:po_number=0.40" in with_po.escalation_reasons


def test_po_rule_ignores_a_po_that_di_did_not_return(tmp_path):
    res, oa = _extract(tmp_path, di_raw(drop=("PurchaseOrder",)), "routed_t90_po")
    assert len(oa.requests) == 1 and res.tier_used == 1


@pytest.mark.parametrize("policy, escalates", [("routed_t90", True), ("routed_t80", True),
                                               ("routed_t70", False), ("routed_t60", False)])
def test_threshold_decides_escalation(tmp_path, policy, escalates):
    res, oa = _extract(tmp_path, di_raw(conf=0.75), policy)
    assert (len(oa.requests) == 2) == escalates


# ------------------------------------------------------------- guard split and slices

def test_guard_report_splits_exact_and_approx_calls(dataset):  # noqa: F811
    col_path, data = dataset
    summary, per_doc = ev.evaluate(Collection.load(col_path), data, "dev",
                                   [ev.make_policy("routed"), ev.make_policy("tier2_only")], "0.05", ["0.02"])
    g = summary["guard"]
    assert set(g["invariant_violations"]) == {"exact", "approx"}
    modes = {k.rsplit(" ", 1)[1] for k in g["actual_over_estimated_input"]}
    assert modes == {"exact", "approx"}  # tier2_only answers with reasons recorded under routed: approx
    assert "replay_length_failures" in g
    assert all("tier2_attempted" in p["policies"]["routed@0.05"] for p in per_doc)
    md = ev.render(summary)
    assert "| tier2 | approx |" in md and "Invariant violations: exact calls 0, approx calls 0" in md


def test_slices_use_hard_tags_only_when_present():
    base = {"degraded": True, "expected_fields": {"currency": "AUD"}, "template": "E", "planted": "clean"}
    assert set(ev.slices_of(base)) == {"degraded", "currency", "template", "planted"}
    hard = {**base, "severity": 2, "distractors": {}}
    assert ev.slices_of(hard)["severity"] == "severity 2" and ev.slices_of(hard)["distractor"] == "no distractor"
    assert ev.slices_of({**hard, "distractors": {"bank": {}}})["distractor"] == "distractor"


def test_tier_slices_skip_missing_tags_gracefully(dataset):  # noqa: F811
    col_path, data = dataset
    summary, _ = ev.evaluate(Collection.load(col_path), data, "dev", [ev.make_policy("routed")], "0.05", ["0.02"])
    ts = summary["tier_slices"]
    assert ts["skipped"] == ["severity", "distractor"] and list(ts["dims"]) == ["template"]
    row = ts["dims"]["template"]["template A"]
    assert {"tier1_all_fields_right", "tier2_all_fields_right", "di_all_fields_right", "routed_agreement"} <= set(row)
    md = ev.render(summary)
    assert "## 11. Tier and routed slices" in md and "Skipped: severity, distractor." in md
