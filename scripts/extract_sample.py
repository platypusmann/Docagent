"""Run extraction on a few synthetic invoices and compare against ground truth.

    python scripts/extract_sample.py --limit 5

This makes real Document Intelligence and model calls (cached DI results are
reused). Limits are deliberately small: default 3, max 5 without --allow-large,
never more than 20.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from docagent.extraction import config
from docagent.extraction.config import Settings
from docagent.extraction.models import RunLimits, RunState

DEFAULT_LIMIT = 3
SOFT_MAX = 5
HARD_MAX = 20
MONEY = {"subtotal", "gst", "total"}
HEADER_FIELDS = ["vendor_name", "abn", "invoice_number", "invoice_date", "due_date", "currency",
                 "subtotal", "gst", "total", "po_number"]


def pick_documents(gt: list[dict], split: str, limit: int) -> list[dict]:
    """Deterministic: first degraded scan, first foreign invoice, then doc_id order."""
    pool = sorted((r for r in gt if r["split"] == split), key=lambda r: r["doc_id"])
    chosen: list[dict] = []

    def add(r: dict | None) -> None:
        if r is not None and r not in chosen and len(chosen) < limit:
            chosen.append(r)

    add(next((r for r in pool if r["degraded"]), None))
    add(next((r for r in pool if r["expected_fields"]["currency"] != "AUD"), None))
    for r in pool:
        add(r)
    return sorted(chosen, key=lambda r: r["doc_id"])


def _same(name: str, expected, got) -> bool:
    if expected is None or got is None:
        return expected is None and got is None
    if name in MONEY:
        return Decimal(str(expected)) == Decimal(str(got))
    if name == "invoice_number":
        return str(expected).strip().upper() == str(got).strip().upper()
    return str(expected) == str(got)


def compare(expected: dict, got: dict | None) -> tuple[list[tuple[str, object, object, bool]], str, bool]:
    got = got or {}
    rows = [(f, expected.get(f), got.get(f), _same(f, expected.get(f), got.get(f))) for f in HEADER_FIELDS]
    exp_amounts = sorted(Decimal(li["amount"]) for li in expected["line_items"])
    got_amounts = sorted(Decimal(li["amount"]) for li in got.get("line_items", []))
    lines_ok = exp_amounts == got_amounts
    note = f"expected {len(exp_amounts)}, got {len(got_amounts)}, amounts {'match' if lines_ok else 'differ'}"
    return rows, note, lines_ok


def _short(v: object, width: int = 34) -> str:
    s = "-" if v is None else str(v)
    return s if len(s) <= width else s[: width - 3] + "..."


def build_extractor(run: RunState):
    from azure.ai.documentintelligence import DocumentIntelligenceClient
    from azure.identity import DefaultAzureCredential, get_bearer_token_provider
    from openai import OpenAI

    from docagent.extraction.docintel import DocIntel
    from docagent.extraction.llm import LLMClient
    from docagent.extraction.pipeline import Extractor

    settings = Settings.from_env()
    credential = DefaultAzureCredential(exclude_interactive_browser_credential=True)
    # retry_total=0 and max_retries=0: no hidden SDK retry loops. DocIntel retries a 429 once itself.
    di_client = DocumentIntelligenceClient(settings.docintel_endpoint, credential, retry_total=0)
    token_provider = get_bearer_token_provider(credential, "https://cognitiveservices.azure.com/.default")
    oa = OpenAI(base_url=settings.openai_endpoint.rstrip("/") + "/", api_key=token_provider, max_retries=0)
    docintel = DocIntel(di_client, config.CACHE_DIR / "docintel")
    return Extractor(docintel, LLMClient(oa), settings, run=run), docintel


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--data-dir", type=Path, default=Path("data/synthetic"))
    p.add_argument("--split", default="dev", choices=["dev", "test"])
    p.add_argument("--limit", type=int, default=DEFAULT_LIMIT)
    p.add_argument("--allow-large", action="store_true", help=f"allow up to {HARD_MAX} documents")
    args = p.parse_args(argv)

    if args.limit < 1:
        print("--limit must be at least 1")
        return 2
    if args.limit > HARD_MAX:
        print(f"Refusing --limit {args.limit}: hard maximum is {HARD_MAX}.")
        return 2
    if args.limit > SOFT_MAX and not args.allow_large:
        print(f"Refusing --limit {args.limit}: over {SOFT_MAX} needs --allow-large.")
        return 2

    gt = [json.loads(line) for line in (args.data_dir / "ground_truth.jsonl").read_text(encoding="utf-8").splitlines()]
    docs = pick_documents(gt, args.split, args.limit)
    missing = [r["file"] for r in docs if not (args.data_dir / r["file"]).exists()]
    if missing:
        print(f"Missing PDFs (run the generator without --fields-only): {missing}")
        return 2

    run = RunState(RunLimits(max_docs=args.limit))
    extractor, docintel = build_extractor(run)

    out_dir = config.CACHE_DIR / "runs"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"extract_{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}_{args.split}.jsonl"

    print(f"Extracting {len(docs)} {args.split} documents: {', '.join(r['doc_id'] for r in docs)}")
    print(f"Run limits: max_docs {run.limits.max_docs}, max_total_tokens {run.limits.max_total_tokens}\n")

    results = []
    field_hits = field_total = 0
    with out_path.open("w", encoding="utf-8") as fh:
        for rec in docs:
            if not run.start_doc():
                print(f"Run stopped: {run.aborted}")
                break
            pdf = (args.data_dir / rec["file"]).read_bytes()
            try:
                res = extractor.extract(pdf, rec["doc_id"])
            except Exception as e:  # stop on the first error, never loop
                print(f"ERROR on {rec['doc_id']}: {type(e).__name__}: {e}")
                print(f"Partial results in {out_path}")
                return 1

            rows, line_note, lines_ok = compare(rec["expected_fields"], res.fields)
            hits = sum(ok for *_, ok in rows)
            field_hits += hits
            field_total += len(rows)
            results.append(res)

            lowest = "n/a" if res.min_critical_confidence is None else f"{res.min_critical_confidence:.2f} ({res.lowest_critical_field})"
            print(f"=== {rec['doc_id']}  planted={rec['planted']}  degraded={rec['degraded']}  "
                  f"currency={rec['expected_fields']['currency']}  template={rec['template']}")
            print(f"  lowest critical DI confidence: {lowest}   tier used: {res.tier_used}   "
                  f"status: {res.status}   reason codes: {res.reason_codes or '-'}")
            if res.escalation_reasons:
                print(f"  escalation: {'; '.join(res.escalation_reasons)}")
            print(f"  {'field':15} {'expected':34} {'got':34} ok")
            for name, exp, got, ok in rows:
                print(f"  {name:15} {_short(exp):34} {_short(got):34} {'yes' if ok else 'NO'}")
            print(f"  line items: {line_note}")
            for t in res.trace:
                if t.step == "docintel":
                    print(f"  call docintel {'cached' if t.cached else 'live'} {t.latency_s:.1f}s")
                else:
                    print(f"  call {t.step:11} {t.model:10} in {t.actual_input_tokens:5} (est {t.est_input_tokens:5})  "
                          f"out {t.output_tokens:5} (reasoning {t.reasoning_tokens:4})  {t.latency_s:5.1f}s  "
                          f"finish={t.finish_reason} outcome={t.outcome}")
            print(f"  header fields correct: {hits}/{len(rows)}, lines {'ok' if lines_ok else 'differ'}\n")

            fh.write(json.dumps({"doc_id": rec["doc_id"], "planted": rec["planted"], "degraded": rec["degraded"],
                                 "field_hits": hits, "field_total": len(rows), "lines_ok": lines_ok,
                                 "result": res.to_dict()}) + "\n")

    steps = Counter(t.step for r in results for t in r.trace if t.outcome != "blocked")
    llm = [t for r in results for t in r.trace if t.step != "docintel" and t.outcome != "blocked"]
    print("=== Summary")
    print(f"  documents: {len(results)}   status: {dict(Counter(r.status for r in results))}   "
          f"tiers: {dict(Counter(r.tier_used for r in results))}")
    print(f"  header fields correct: {field_hits}/{field_total}")
    print(f"  calls: {dict(steps)}   live DI calls: {docintel.live_calls}")
    print(f"  tokens: input {sum(t.actual_input_tokens for t in llm)} (estimated {sum(t.est_input_tokens for t in llm)}), "
          f"output {sum(t.output_tokens for t in llm)} (reasoning {sum(t.reasoning_tokens for t in llm)}), "
          f"run total {run.tokens_used} of {run.limits.max_total_tokens}")
    print(f"  results: {out_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
