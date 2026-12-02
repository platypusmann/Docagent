"""Tokenizer-based input estimate: calibration against real calls, and how the pipeline uses it."""

from __future__ import annotations

import ast
import json
from decimal import Decimal as D
from pathlib import Path

import pytest

from docagent.extraction import config, tokens
from docagent.extraction.llm import (
    LLMHeader, LLMHeaderWithLines, build_messages, estimate_input_tokens, prompt_fingerprint, request_text,
)
from docagent.extraction.models import DIExtraction, DIField
from docagent.runner import build_cost_model
from test_extraction import IMAGE, PDF, SETTINGS, completion, di_raw, header, make

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = json.loads((ROOT / "tests" / "fixtures" / "token_calibration.json").read_text(encoding="utf-8"))


def _di(entry: dict) -> DIExtraction:
    fields = {k: DIField(v["value"], v["confidence"], v["content"]) for k, v in entry["fields"].items()}
    return DIExtraction(fields=fields, line_items=[], content=entry["content"])


def _request(call: dict):
    di = _di(call["di"])
    if call["step"] == "tier1":
        return build_messages(di), LLMHeader
    want_lines = call["step"] == "tier2_lines"
    msgs = build_messages(di, escalation_reasons=call["escalation_reasons"],
                          image_data_url="data:image/jpeg;base64,", want_lines=want_lines)
    return msgs, LLMHeaderWithLines if want_lines else LLMHeader


# ------------------------------------------------------------ calibration

def test_fixture_matches_current_prompts():
    assert FIXTURE["prompt_fingerprint"] == prompt_fingerprint(), (
        "SYSTEM_PROMPT, LINES_INSTRUCTION or an LLM schema changed since calibration. The recorded actual "
        "token counts no longer describe these requests. Rerun the sample, then "
        "python scripts/calibrate_tokens.py --write-fixture")


def test_encoding_is_o200k_base():
    assert tokens.encoding_for("gpt-5").name == "o200k_base" == FIXTURE["encoding"]
    assert tokens.encoding_for("gpt-5-mini").name == "o200k_base"
    assert tokens.encoding_for("some-unknown-model").name == tokens.FALLBACK_ENCODING


@pytest.mark.parametrize("call", FIXTURE["calls"], ids=lambda c: f"{c['doc_id']}-{c['step']}")
def test_estimate_covers_every_calibration_call(call):
    est = estimate_input_tokens(*_request(call))
    assert est >= call["actual_input_tokens"]
    # Accurate first: within 15 percent above actual, not just an upper bound.
    assert est <= call["actual_input_tokens"] * 1.15


def test_calibration_has_both_tiers():
    steps = [c["step"] for c in FIXTURE["calls"]]
    assert steps.count("tier1") == 5 and steps.count("tier2") == 2


def test_tier1_estimate_is_exact_plus_margin():
    # Every Tier 1 call had the same residual, so each estimate sits exactly 25 tokens above actual.
    for call in FIXTURE["calls"]:
        if call["step"] == "tier1":
            assert estimate_input_tokens(*_request(call)) - call["actual_input_tokens"] == 25


# ------------------------------------------------- what the estimate counts

def test_estimate_is_tiktoken_count_of_request_text():
    msgs, schema = _request(FIXTURE["calls"][0])
    texts, images = request_text(msgs, schema)
    assert images == 0 and json.dumps(texts[0]).count("json_schema")  # schema JSON is counted
    expected = sum(tokens.count_tokens(t) for t in texts) + config.REQUEST_OVERHEAD_TOKENS
    assert estimate_input_tokens(msgs, schema) == expected


def test_image_parts_are_not_tokenised():
    di = _di(FIXTURE["calls"][0]["di"])
    huge = "data:image/jpeg;base64," + "A" * 200_000
    small = "data:image/jpeg;base64,"
    a = estimate_input_tokens(build_messages(di, image_data_url=huge), LLMHeader)
    b = estimate_input_tokens(build_messages(di, image_data_url=small), LLMHeader)
    assert a == b == estimate_input_tokens(build_messages(di), LLMHeader) + config.IMAGE_TOKENS_ESTIMATE


# ------------------------------------------- the pipeline uses it per call

def test_planned_estimate_is_computed_from_the_request_actually_sent(tmp_path):
    seen = []
    ex, _, oa = make(tmp_path, [di_raw(conf=0.5)], [completion(header()), completion(header())],
                     before_call=lambda p: seen.append(p) or True)
    ex.extract(PDF)
    planned = {p.kind: p for p in seen}
    sent = {r["model"]: r for r in oa.requests}
    assert planned["tier1"].est_input_tokens == estimate_input_tokens(sent["gpt-5-mini"]["messages"], LLMHeader)
    assert planned["tier2"].est_input_tokens == estimate_input_tokens(sent["gpt-5"]["messages"], LLMHeader)
    assert planned["tier2"].images == 1


def test_worst_case_moves_with_the_tokenizer_count(tmp_path, monkeypatch):
    def run():
        seen = []
        ex, _, _ = make(tmp_path / str(len(list(tmp_path.iterdir()))), [di_raw()], [completion(header())],
                        before_call=lambda p: seen.append(p) or True)
        ex.extract(PDF)
        return next(p for p in seen if p.kind == "tier1")

    real = run()
    monkeypatch.setattr(tokens, "count_tokens", lambda text, model="gpt-5": 5000)
    fake = run()
    n_texts = len(request_text(build_messages(_di(FIXTURE["calls"][0]["di"])), LLMHeader)[0])
    assert fake.est_input_tokens == n_texts * 5000 + config.REQUEST_OVERHEAD_TOKENS
    cm = build_cost_model(SETTINGS)
    assert cm.worst_case(fake) - cm.worst_case(real) == \
        D(fake.est_input_tokens - real.est_input_tokens) * D(config.SAFETY_TEXT) * D("0.25") / 10**6


# ------------------------------------------------------------- isolation

def test_tiktoken_is_only_imported_in_tokens_module():
    importers = []
    for path in (ROOT / "src" / "docagent").rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else \
                [node.module or ""] if isinstance(node, ast.ImportFrom) else []
            if any(n.split(".")[0] == "tiktoken" for n in names):
                importers.append(path.relative_to(ROOT).as_posix())
    assert importers == ["src/docagent/extraction/tokens.py"]


def test_config_values():
    assert config.REQUEST_OVERHEAD_TOKENS == -92
    assert config.SAFETY_TEXT == "1.10" and config.SAFETY_IMAGE == "1.10"
    assert config.IMAGE_TOKENS_ESTIMATE == 1105
