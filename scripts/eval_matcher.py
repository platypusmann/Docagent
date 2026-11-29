"""Matcher eval on a fields-only ground truth directory (spec section 9, mode 1).

    python scripts/eval_matcher.py --data-dir data/synthetic_n1000 --split all

Ground truth fields go straight into the matcher in doc_id order, with no
Document Intelligence or LLM calls. Because the labels come from the
reference rules, this measures agreement between the production matcher and
the reference on the planted problems. It says nothing about extraction.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

from docagent.ledger import read_ledger
from docagent.matcher import LedgerIndex, Matcher
from docagent.reference_rules import HUMAN_REVIEW, MATCH, MISMATCH, REASON_CODES, RUNTIME_ONLY_CODES
from docagent.schema import InvoiceFields

DECISIONS = (MATCH, HUMAN_REVIEW, MISMATCH)


def f1(pairs: list[tuple[bool, bool]]) -> tuple[float, float, float]:
    tp = sum(e and p for e, p in pairs)
    fp = sum(p and not e for e, p in pairs)
    fn = sum(e and not p for e, p in pairs)
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    score = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return precision, recall, score


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Evaluate the matcher against ground truth labels.")
    p.add_argument("--data-dir", type=Path, default=Path("data/synthetic_n1000"))
    p.add_argument("--split", choices=["dev", "test", "all"], default="all")
    args = p.parse_args(argv)

    gt = [json.loads(line) for line in (args.data_dir / "ground_truth.jsonl").read_text(encoding="utf-8").splitlines()]
    gt.sort(key=lambda r: r["doc_id"])
    splits = ["dev", "test"] if args.split == "all" else [args.split]
    docs = [r for r in gt if r["split"] in splits]

    t0 = time.perf_counter()
    ledger = read_ledger(args.data_dir / "ledger.csv")
    t_load = time.perf_counter() - t0
    t0 = time.perf_counter()
    index = LedgerIndex(ledger)
    t_index = time.perf_counter() - t0

    # --split all is one run over every document. The generator checks that
    # this gives the same labels as running each split on its own.
    matcher = Matcher(index)
    preds = []
    t0 = time.perf_counter()
    for rec in docs:
        preds.append(matcher.decide(InvoiceFields(**rec["expected_fields"])))
    t_decide = time.perf_counter() - t0

    print(f"Matcher eval: {args.data_dir}, split {args.split}, {len(docs)} documents, {len(ledger)} ledger rows")
    print("Labels come from reference_rules, so this measures matcher against reference, not extraction.\n")

    # Confusion matrix, rows expected, columns predicted.
    cm = Counter((r["expected_decision"], p.decision) for r, p in zip(docs, preds))
    width = 14
    print("Decision confusion matrix (rows expected, columns predicted)")
    print(f"{'':{width}}" + "".join(f"{d:>{width}}" for d in DECISIONS) + f"{'total':>{width}}")
    for e in DECISIONS:
        row = [cm[(e, d)] for d in DECISIONS]
        print(f"{e:{width}}" + "".join(f"{n:>{width}}" for n in row) + f"{sum(row):>{width}}")
    agree = sum(cm[(d, d)] for d in DECISIONS)
    exact_codes = sum(r["expected_reason_codes"] == p.reason_codes and r["expected_decision"] == p.decision
                      for r, p in zip(docs, preds))
    print(f"decision agreement {agree}/{len(docs)}, decision and reason codes agreement {exact_codes}/{len(docs)}\n")

    # Per reason code, by split.
    stats: dict[tuple[str, str], Counter] = defaultdict(Counter)
    for r, pr in zip(docs, preds):
        exp, got = set(r["expected_reason_codes"]), set(pr.reason_codes)
        for code in exp | got:
            c = stats[(code, r["split"])]
            c["expected"] += code in exp
            c["predicted"] += code in got
            c["tp"] += code in exp and code in got
            c["fp"] += code in got and code not in exp
            c["fn"] += code in exp and code not in got
    head = "".join(f"{s + ' ' + k:>11}" for s in splits for k in ("exp", "pred", "tp", "fp", "fn"))
    print("Per reason code (document counts)")
    print(f"{'reason code':26}{head}")
    for code in REASON_CODES:
        cells = "".join(f"{stats[(code, s)][k]:>11}" for s in splits for k in ("expected", "predicted", "tp", "fp", "fn"))
        tag = "  (runtime only)" if code in RUNTIME_ONLY_CODES else ""
        print(f"{code:26}{cells}{tag}")
    print()

    pairs_mm = [(r["expected_decision"] == MISMATCH, p.decision == MISMATCH) for r, p in zip(docs, preds)]
    pairs_nm = [(r["expected_decision"] != MATCH, p.decision != MATCH) for r, p in zip(docs, preds)]
    for label, pairs in (("INTERPRETATION mismatch as positive", pairs_mm),
                         ("INTERPRETATION not match (mismatch or human_review) as positive", pairs_nm)):
        prec, rec, score = f1(pairs)
        print(f"{label}: precision {prec:.4f} recall {rec:.4f} F1 {score:.4f}")

    total = t_index + t_decide
    print(f"\nTiming: ledger load {t_load * 1000:.0f} ms, index build {t_index * 1000:.0f} ms, "
          f"decide {t_decide * 1000:.0f} ms for {len(docs)} docs "
          f"({len(docs) / t_decide:.0f} docs/s, {t_decide / len(docs) * 1e6:.0f} us per doc)")
    return 0 if exact_codes == len(docs) else 1


if __name__ == "__main__":
    sys.exit(main())
