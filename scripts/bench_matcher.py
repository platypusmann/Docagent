"""Time reference_rules against the production matcher on a large fields-only set.

    python scripts/bench_matcher.py

Generates n=5000 fields-only into data/synthetic_n5000 if it is not there yet
(the generator itself runs the reference twice, so that step is slow). Both
implementations then run once over every document in doc_id order, and every
result is compared. Timing is reported, never asserted.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from docagent.generator.write import generate
from docagent.ledger import read_ledger
from docagent.matcher import Matcher
from docagent.reference_rules import expected_outcome
from docagent.schema import InvoiceFields


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Benchmark reference against matcher.")
    p.add_argument("--n", type=int, default=5000)
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--out", type=Path, default=Path("data/synthetic_n5000"))
    args = p.parse_args(argv)

    manifest = args.out / "manifest.json"
    current = json.loads(manifest.read_text()) if manifest.exists() else {}
    if current.get("n_documents") != args.n or current.get("seed") != args.seed:
        print(f"Generating n={args.n} seed={args.seed} fields-only into {args.out} ...", flush=True)
        t0 = time.perf_counter()
        generate(args.seed, args.n, args.out, render=False)
        print(f"  generated in {time.perf_counter() - t0:.1f} s (includes two reference passes)", flush=True)

    ledger = read_ledger(args.out / "ledger.csv")
    gt = [json.loads(l) for l in (args.out / "ground_truth.jsonl").read_text(encoding="utf-8").splitlines()]
    gt.sort(key=lambda r: r["doc_id"])
    invoices = [InvoiceFields(**r["expected_fields"]) for r in gt]
    print(f"{len(invoices)} documents, {len(ledger)} ledger rows, one run in doc_id order", flush=True)

    t0 = time.perf_counter()
    processed: list[InvoiceFields] = []
    ref = []
    for inv in invoices:
        ref.append(expected_outcome(inv, ledger, processed))
        processed.append(inv)
    t_ref = time.perf_counter() - t0
    print(f"reference: {t_ref:8.2f} s  ({t_ref / len(invoices) * 1000:.2f} ms per doc)", flush=True)

    t0 = time.perf_counter()
    matcher = Matcher(ledger)
    t_index = time.perf_counter() - t0
    got = [matcher.decide(inv) for inv in invoices]
    t_match = time.perf_counter() - t0
    print(f"matcher:   {t_match:8.2f} s  ({t_match / len(invoices) * 1000:.3f} ms per doc, "
          f"index build {t_index * 1000:.0f} ms)")
    print(f"speedup:   {t_ref / t_match:.0f}x")

    diffs = [
        (r["doc_id"], (a.decision, a.reason_codes, a.matched_ledger_index), (b.decision, b.reason_codes, b.matched_ledger_index))
        for r, a, b in zip(gt, ref, got)
        if (a.decision, a.reason_codes, a.matched_ledger_index) != (b.decision, b.reason_codes, b.matched_ledger_index)
    ]
    labels = sum((b.decision, b.reason_codes) == (r["expected_decision"], r["expected_reason_codes"])
                 for r, b in zip(gt, got))
    print(f"equivalence: {len(invoices) - len(diffs)}/{len(invoices)} identical (decision, reason codes, "
          f"matched ledger index), matcher agrees with ground truth labels on {labels}/{len(invoices)}")
    for d in diffs[:10]:
        print(f"  DIFF {d}")
    return 0 if not diffs and labels == len(invoices) else 1


if __name__ == "__main__":
    sys.exit(main())
