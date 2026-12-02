"""Run a few synthetic invoices end to end through runner.process_document under a per-document cap.

    python scripts/run_sample.py --limit 5 --cap 0.05

Real Document Intelligence and model calls (DI results are reused from the
local cache). Same limits as extract_sample.py: default 3, max 5 without
--allow-large, never more than 20.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

from extract_sample import DEFAULT_LIMIT, HARD_MAX, SOFT_MAX, build_extractor, pick_documents

from docagent.extraction import config
from docagent.extraction.models import RunLimits, RunState
from docagent.ledger import read_ledger
from docagent.matcher import Matcher
from docagent.runner import process_document


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--data-dir", type=Path, default=Path("data/synthetic"))
    p.add_argument("--split", default="dev", choices=["dev", "test"])
    p.add_argument("--limit", type=int, default=DEFAULT_LIMIT)
    p.add_argument("--allow-large", action="store_true", help=f"allow up to {HARD_MAX} documents")
    p.add_argument("--cap", default=config.DEFAULT_CAP_USD,
                   help=f"USD per document (sweep points: {', '.join(config.CAP_SWEEP_USD)})")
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
    try:
        cap = Decimal(args.cap)
    except InvalidOperation:
        print(f"--cap must be a number, got {args.cap!r}")
        return 2
    if cap < 0:
        print("--cap must not be negative")
        return 2

    gt = [json.loads(line) for line in (args.data_dir / "ground_truth.jsonl").read_text(encoding="utf-8").splitlines()]
    docs = pick_documents(gt, args.split, args.limit)
    missing = [r["file"] for r in docs if not (args.data_dir / r["file"]).exists()]
    if missing:
        print(f"Missing PDFs (run the generator without --fields-only): {missing}")
        return 2

    run = RunState(RunLimits(max_docs=args.limit))
    extractor, docintel = build_extractor(run)
    matcher = Matcher(read_ledger(args.data_dir / "ledger.csv"))  # one run, processed list shared in doc_id order

    out_dir = config.CACHE_DIR / "runs"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"run_{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}_{args.split}_cap{cap}.jsonl"

    print(f"Processing {len(docs)} {args.split} documents at cap {cap} USD each: {', '.join(r['doc_id'] for r in docs)}")
    print(f"Run limits: max_docs {run.limits.max_docs}, max_total_tokens {run.limits.max_total_tokens}\n")

    decisions = []
    with out_path.open("w", encoding="utf-8") as fh:
        for rec in docs:
            if not run.start_doc():
                print(f"Run stopped: {run.aborted}")
                break
            try:
                d = process_document(args.data_dir / rec["file"], rec["doc_id"], matcher, extractor, cap)
            except Exception as e:  # stop on the first error, never loop
                print(f"ERROR on {rec['doc_id']}: {type(e).__name__}: {e}")
                print(f"Partial results in {out_path}")
                return 1
            decisions.append((rec, d))
            b = d.budget
            expected = (rec["expected_decision"], rec["expected_reason_codes"])
            agrees = (d.decision, d.reason_codes) == expected
            print(f"=== {rec['doc_id']}  planted={rec['planted']}  degraded={rec['degraded']}  "
                  f"currency={rec['expected_fields']['currency']}")
            print(f"  decision: {d.decision}  reason codes: {d.reason_codes or '-'}  tier used: {d.tier_used}  "
                  f"source: {d.source}")
            print(f"  expected: {expected[0]}  {expected[1] or '-'}  ({'agrees' if agrees else 'DIFFERS'})")
            print(f"  spend: {b['spent']} of {b['cap']} (remaining {b['remaining']})  "
                  f"masked: {b['masked_actions'] or '-'}")
            for e in b["ledger"]:
                status = "allowed" if e["allowed"] else "MASKED"
                extra = " cache" if e["from_cache"] else ""
                extra += " usage-unknown" if not e["usage_known"] else ""
                extra += " INVARIANT-VIOLATED" if e["invariant_violated"] else ""
                print(f"    {e['kind']:11} {status:7} worst {e['worst_case']}  actual {e['actual']}{extra}")
            for t in d.extraction_trace:
                if t["step"] != "docintel" and t["outcome"] != "blocked":
                    print(f"    tokens {t['step']:11} in {t['actual_input_tokens']:5} (est {t['est_input_tokens']:5})  "
                          f"out {t['output_tokens']:5} (reasoning {t['reasoning_tokens']:4})  {t['latency_s']:.1f}s  "
                          f"finish={t['finish_reason']}")
            print()
            fh.write(json.dumps({"doc_id": rec["doc_id"], "planted": rec["planted"], "cap": str(cap),
                                 "expected_decision": expected[0], "expected_reason_codes": expected[1],
                                 "decision": d.to_dict()}) + "\n")

    llm = [t for _, d in decisions for t in d.extraction_trace if t["step"] != "docintel" and t["outcome"] != "blocked"]
    spent = sum((Decimal(d.budget["spent"]) for _, d in decisions), Decimal(0))
    masked = Counter(k for _, d in decisions for k in d.budget["masked_actions"])
    agree = sum((d.decision, d.reason_codes) == (r["expected_decision"], r["expected_reason_codes"]) for r, d in decisions)
    print("=== Summary")
    print(f"  documents: {len(decisions)}   decisions: {dict(Counter(d.decision for _, d in decisions))}   "
          f"tiers: {dict(Counter(d.tier_used for _, d in decisions))}")
    print(f"  agree with ground truth: {agree}/{len(decisions)}")
    print(f"  masked actions: {dict(masked) or '-'}   over cap: {sum(d.budget['over_cap'] for _, d in decisions)}   "
          f"invariant violations: {sum(d.budget['invariant_violated'] for _, d in decisions)}")
    print(f"  model calls: {dict(Counter(t['step'] for t in llm))}   live DI calls: {docintel.live_calls}")
    print(f"  tokens: input {sum(t['actual_input_tokens'] for t in llm)} (estimated {sum(t['est_input_tokens'] for t in llm)}), "
          f"output {sum(t['output_tokens'] for t in llm)} (reasoning {sum(t['reasoning_tokens'] for t in llm)})")
    print(f"  modelled spend: {spent:.6f} USD total, {spent / max(len(decisions), 1):.6f} per document "
          f"(includes {sum(1 for _, d in decisions for e in d.budget['ledger'] if e['kind'] == 'docintel' and e['allowed'])} "
          f"DI pages at 0.01 even when cached)")
    print(f"  results: {out_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
