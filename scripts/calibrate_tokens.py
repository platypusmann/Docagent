"""Calibrate the input token estimate against real calls. Offline, no Azure.

    python scripts/calibrate_tokens.py

For every Tier 1 and Tier 2 call recorded in data/cache/runs/*.jsonl, rebuild
the exact request with the pipeline's own prompt builder and the cached
Document Intelligence result, count the text with tiktoken, and compare with
the prompt tokens Azure reported for that call.

residual = actual - (tiktoken text count + images x IMAGE_TOKENS_ESTIMATE)

The suggested REQUEST_OVERHEAD_TOKENS is the largest residual plus a margin.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

from docagent.extraction import config
from docagent.extraction.docintel import map_result
from docagent.extraction.llm import (
    LLMHeader, LLMHeaderWithLines, build_messages, count_request_text_tokens, prompt_fingerprint,
)
from docagent.extraction.tokens import encoding_for

MARGIN = 25
PLACEHOLDER_IMAGE = "data:image/jpeg;base64,"  # image parts are counted, never tokenised
FIXTURE = Path("tests/fixtures/token_calibration.json")


def di_for_fixture(di) -> dict:
    """Only what build_messages reads: per field value, printed text and confidence, plus page text."""
    fields = {}
    for name, f in di.fields.items():
        value = f.value.isoformat() if hasattr(f.value, "isoformat") else (None if f.value is None else str(f.value))
        fields[name] = {"value": value, "content": f.content, "confidence": f.confidence}
    return {"fields": fields, "content": di.content}


def load_calls(runs_dir: Path) -> tuple[dict, dict]:
    """(doc_id, step) -> set of recorded actual prompt tokens, and doc_id -> escalation reasons."""
    actuals: dict[tuple[str, str], dict] = {}
    reasons: dict[str, list[str]] = {}
    for path in sorted(runs_dir.glob("*.jsonl")):
        for line in path.read_text(encoding="utf-8").splitlines():
            rec = json.loads(line)
            if "result" in rec:  # extract_sample.py
                trace, esc = rec["result"]["trace"], rec["result"]["escalation_reasons"]
                if esc:
                    reasons[rec["doc_id"]] = [r for r in esc if not r.startswith("tier2_failed")]
            else:  # run_sample.py
                trace = rec["decision"]["extraction_trace"]
            for t in trace:
                if t["step"] in ("tier1", "tier2", "tier2_lines") and t["outcome"] != "blocked":
                    entry = actuals.setdefault((rec["doc_id"], t["step"]), {"actual": set(), "old_est": set(), "runs": 0})
                    entry["actual"].add(t["actual_input_tokens"])
                    entry["old_est"].add(t["est_input_tokens"])
                    entry["runs"] += 1
    return actuals, reasons


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Calibrate REQUEST_OVERHEAD_TOKENS against recorded calls.")
    p.add_argument("--data-dir", type=Path, default=Path("data/synthetic"))
    p.add_argument("--runs-dir", type=Path, default=config.CACHE_DIR / "runs")
    p.add_argument("--docintel-cache", type=Path, default=config.CACHE_DIR / "docintel")
    p.add_argument("--write-fixture", action="store_true", help=f"write {FIXTURE} for tests/test_tokens.py")
    args = p.parse_args(argv)

    actuals, reasons = load_calls(args.runs_dir)
    if not actuals:
        print(f"No recorded calls in {args.runs_dir}")
        return 2
    print(f"Encoding: {encoding_for('gpt-5').name} (tiktoken.encoding_for_model('gpt-5'))")
    print(f"Current REQUEST_OVERHEAD_TOKENS={config.REQUEST_OVERHEAD_TOKENS}, "
          f"IMAGE_TOKENS_ESTIMATE={config.IMAGE_TOKENS_ESTIMATE}\n")

    rows = []
    fixture_calls = []
    for (doc_id, step), rec in sorted(actuals.items()):
        if len(rec["actual"]) != 1:
            print(f"WARNING {doc_id} {step}: different actuals across runs {sorted(rec['actual'])}")
        actual = max(rec["actual"])
        pdf = (args.data_dir / "invoices" / f"{doc_id}.pdf").read_bytes()
        raw = json.loads((args.docintel_cache / f"{hashlib.sha256(pdf).hexdigest()}.json").read_text(encoding="utf-8"))
        di = map_result(raw)
        if step == "tier1":
            messages, schema = build_messages(di), LLMHeader
        else:
            want_lines = step == "tier2_lines"
            messages = build_messages(di, escalation_reasons=reasons[doc_id], image_data_url=PLACEHOLDER_IMAGE,
                                      want_lines=want_lines)
            schema = LLMHeaderWithLines if want_lines else LLMHeader
        text_tokens, images = count_request_text_tokens(messages, schema)
        count = text_tokens + images * config.IMAGE_TOKENS_ESTIMATE
        rows.append((doc_id, step, rec["runs"], max(rec["old_est"]), text_tokens, images, count, actual))
        fixture_calls.append({"doc_id": doc_id, "step": step, "actual_input_tokens": actual,
                              "escalation_reasons": reasons.get(doc_id, []) if step != "tier1" else [],
                              "di": di_for_fixture(di)})

    print(f"{'doc':9} {'step':6} {'runs':>4} {'old est':>8} {'tiktoken':>8} {'+image':>7} {'count':>6} "
          f"{'actual':>6} {'residual':>8} {'ratio':>6}")
    for doc_id, step, runs, old, text, images, count, actual in rows:
        print(f"{doc_id:9} {step:6} {runs:>4} {old:>8} {text:>8} {images * config.IMAGE_TOKENS_ESTIMATE:>7} "
              f"{count:>6} {actual:>6} {actual - count:>8} {actual / count:>6.3f}")

    residuals = [actual - count for *_, count, actual in rows]
    overhead = max(residuals) + MARGIN
    print(f"\n{len(rows)} calls. Residuals min {min(residuals)}, max {max(residuals)}.")
    print(f"Suggested REQUEST_OVERHEAD_TOKENS = max residual {max(residuals)} + margin {MARGIN} = {overhead}")

    print(f"\nWith overhead {config.REQUEST_OVERHEAD_TOKENS} (current config):")
    print(f"{'doc':9} {'step':6} {'estimate':>8} {'actual':>6} {'est - actual':>12} {'actual/est':>10}")
    ok = True
    for doc_id, step, _, _, _, _, count, actual in rows:
        est = count + config.REQUEST_OVERHEAD_TOKENS
        ok &= est >= actual
        print(f"{doc_id:9} {step:6} {est:>8} {actual:>6} {est - actual:>12} {actual / est:>10.3f}")
    print(f"estimate >= actual on every call: {ok}")

    if args.write_fixture:
        FIXTURE.parent.mkdir(parents=True, exist_ok=True)
        FIXTURE.write_text(json.dumps({
            "note": "Real Azure prompt token counts for the 5 dev sample documents, with the DI data "
                    "build_messages needs to rebuild each request. Written by scripts/calibrate_tokens.py.",
            "encoding": encoding_for("gpt-5").name,
            "prompt_fingerprint": prompt_fingerprint(),
            "calls": fixture_calls,
        }, indent=1) + "\n", encoding="utf-8")
        print(f"wrote {FIXTURE} ({FIXTURE.stat().st_size} bytes, {len(fixture_calls)} calls)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
