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

from docagent import telemetry
from docagent.audit import AuditLogger, anchors_path, log_path, verify
from docagent.extraction import config
from docagent.extraction.models import RunLimits, RunState
from docagent.hashing import sha256_hex
from docagent.ledger import read_ledger
from docagent.matcher import Matcher
from docagent.review import ENQUEUE_MISMATCH_DEFAULT, ReviewQueue, queue_path
from docagent.runner import process_document, run_manifest


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--data-dir", type=Path, default=Path("data/synthetic"))
    p.add_argument("--split", default="dev", choices=["dev", "test"])
    p.add_argument("--limit", type=int, default=DEFAULT_LIMIT)
    p.add_argument("--allow-large", action="store_true", help=f"allow up to {HARD_MAX} documents")
    p.add_argument("--cap", default=config.DEFAULT_CAP_USD,
                   help=f"USD per document (sweep points: {', '.join(config.CAP_SWEEP_USD)})")
    p.add_argument("--audit", action="store_true", help="write a hash-chained audit log and verify it at the end")
    p.add_argument("--audit-dir", type=Path, default=Path("logs/audit"))
    p.add_argument("--redact-outputs", action="store_true", help="audit log stores hashes instead of step outputs")
    p.add_argument("--telemetry", action="store_true", help="send spans and anchors to Application Insights")
    p.add_argument("--queue", action="store_true", help="enqueue documents for human review (needs --audit)")
    p.add_argument("--queue-mismatches", action="store_true", help="also enqueue mismatch decisions")
    p.add_argument("--review-dir", type=Path, default=Path("logs/review"))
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
    extractor, docintel = build_extractor(run)  # also loads .env
    ledger_path = args.data_dir / "ledger.csv"
    matcher = Matcher(read_ledger(ledger_path))  # one run, processed list shared in doc_id order
    if args.telemetry:
        print(f"Telemetry: {'on' if telemetry.setup_telemetry() else 'off'}")

    run_id = f"run_{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}_{args.split}_cap{cap}"
    out_dir = config.CACHE_DIR / "runs"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{run_id}.jsonl"

    if args.queue and not args.audit:
        print("--queue needs --audit: queue items point at audit decision entries")
        return 2
    queue = None
    if args.queue:
        queue = ReviewQueue(queue_path(run_id, args.review_dir),
                            enqueue_mismatch=args.queue_mismatches or ENQUEUE_MISMATCH_DEFAULT)
    audit = None
    if args.audit:
        audit = AuditLogger(log_path(run_id, args.audit_dir), run_id, store_outputs=not args.redact_outputs)
        audit.log("run_start", actor="run_sample", output=run_manifest(extractor.settings, cap, {
            "run_id": run_id, "split": args.split, "limit": args.limit, "documents": [r["doc_id"] for r in docs],
            "data_dir": str(args.data_dir), "ledger_sha256": sha256_hex(ledger_path.read_bytes()),
            "ground_truth_sha256": sha256_hex((args.data_dir / "ground_truth.jsonl").read_bytes()),
            "telemetry": telemetry.enabled(), "store_outputs": audit.store_outputs,
            "review_policy": queue.policy if queue else None,
            "review_queue": str(queue.path) if queue else None,
        }))
        print(f"Audit log: {audit.path}")

    print(f"Processing {len(docs)} {args.split} documents at cap {cap} USD each: {', '.join(r['doc_id'] for r in docs)}")
    print(f"Run limits: max_docs {run.limits.max_docs}, max_total_tokens {run.limits.max_total_tokens}\n")

    try:
        return _run(args, docs, matcher, docintel, run, cap, out_path, audit, extractor, queue)
    finally:
        if audit is not None:
            audit.close()  # releases the lock even after an error
        if args.telemetry:
            telemetry.flush()


def _run(args, docs, matcher, docintel, run, cap, out_path, audit, extractor, queue=None) -> int:
    decisions = []
    with out_path.open("w", encoding="utf-8") as fh:
        for rec in docs:
            if not run.start_doc():
                print(f"Run stopped: {run.aborted}")
                break
            try:
                d = process_document(args.data_dir / rec["file"], rec["doc_id"], matcher, extractor, cap, audit=audit,
                                     queue=queue)
            except Exception as e:  # stop on the first error, never loop
                print(f"ERROR on {rec['doc_id']}: {type(e).__name__}: {e}")
                print(f"Partial results in {out_path}" + (f", audit log {audit.path} (no run_end)" if audit else ""))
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

    if audit is not None:
        audit.log("run_end", actor="run_sample", output={
            "documents": len(decisions), "decisions": dict(Counter(str(d.decision) for _, d in decisions)),
            "agree_with_ground_truth": agree, "spent_usd": f"{spent:.10f}", "masked_actions": dict(masked),
            "results_file": str(out_path)},
            cost={"spent": spent})
        telemetry.anchor(audit, "run_end")
        if queue is not None:
            from docagent.review import _cmd_stats
            print(f"  review queue: {queue.path} (policy {queue.policy})")
            _cmd_stats(queue)
        audit.close()
        res = verify(audit.path, anchors_path(audit.path))
        print(f"  audit: {res.summary()}")
        if not res.ok:
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
