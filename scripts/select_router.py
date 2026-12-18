"""Pick a router variant from two dev evaluations with the selection rule fixed before seeing results (step 12d).

    python scripts/select_router.py --eval data/cache/eval/main_dev_v3 --eval data/cache/eval/hard_dev_v2

Rule:
1. Only variants with 0 unsafe passes at every cap on every dev set qualify.
2. Fewest documents that disagree with the expected decision at the main cap, summed over the sets.
3. Tie: lower mean cost at the main cap, summed over the sets.
4. Tie: higher threshold.

Reads per_doc.jsonl and summary.json only. Dev evaluations only: a test split folder is refused.
"""

from __future__ import annotations

import argparse
import json
import statistics
from pathlib import Path

from docagent.replay import POLICIES, ROUTER_VARIANTS

MATCH, MISMATCH, REVIEW = "match", "mismatch", "human_review"


def load(path: Path) -> tuple[dict, list[dict]]:
    summary = json.loads((path / "summary.json").read_text(encoding="utf-8"))
    if summary["split"] != "dev":
        raise SystemExit(f"{path} is a {summary['split']} evaluation. This script only reads dev evaluations.")
    rows = [json.loads(x) for x in (path / "per_doc.jsonl").read_text(encoding="utf-8").splitlines()]
    return summary, rows


def stats(summary: dict, rows: list[dict], name: str) -> dict:
    cap = summary["cap"]
    unsafe = {}
    for c in [cap, *summary["caps"]]:
        unsafe[c] = sum(r["expected_decision"] != MATCH and r["policies"][f"{name}@{c}"]["decision"] == MATCH
                        for r in rows)
    at = [(r, r["policies"][f"{name}@{cap}"]) for r in rows]
    kinds = {"false_review": 0, "false_flag": 0, "mismatch_to_review": 0, "other": 0}
    for r, p in at:
        exp, got = r["expected_decision"], p["decision"]
        if exp == got:
            continue
        if exp == MATCH:
            kinds["false_review" if got == REVIEW else "false_flag" if got == MISMATCH else "other"] += 1
        elif exp == MISMATCH and got == REVIEW:
            kinds["mismatch_to_review"] += 1
        else:
            kinds["other"] += 1
    return {
        "unsafe": unsafe, "disagree": sum(kinds.values()), **kinds,
        "escalated": sum(p["tier2_attempted"] for _, p in at),
        "mean_cost": statistics.fmean(float(p["spent"]) for _, p in at),
        "tier1_wrong_not_escalated": [r["doc_id"] for r, p in at if not r["right"]["tier1"] and not p["tier2_attempted"]],
    }


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Apply the fixed router selection rule to dev evaluations.")
    p.add_argument("--eval", type=Path, action="append", required=True, help="an evaluation folder, give it twice")
    args = p.parse_args(argv)
    sets = {path.name: load(path) for path in args.eval}
    table = {v: {name: stats(s, rows, v) for name, (s, rows) in sets.items()} for v in ROUTER_VARIANTS}

    names = list(sets)
    print("| variant | set | unsafe per cap | disagree | false reviews | false flags | mismatch to review | other "
          "| escalated | mean cost USD | Tier 1 wrong not escalated |")
    print("|---|---|---|---|---|---|---|---|---|---|---|")
    for v, per in table.items():
        for name in names:
            x = per[name]
            caps = ", ".join(f"{c} {n}" for c, n in x["unsafe"].items())
            print(f"| {v} | {name} | {caps} | {x['disagree']} | {x['false_review']} | {x['false_flag']} | "
                  f"{x['mismatch_to_review']} | {x['other']} | {x['escalated']} | {x['mean_cost']:.6f} | "
                  f"{', '.join(x['tier1_wrong_not_escalated']) or 'none'} |")

    eligible = [v for v, per in table.items() if all(n == 0 for x in per.values() for n in x["unsafe"].values())]
    print()
    print(f"Eligible (0 unsafe passes at every cap on {', '.join(names)}): {', '.join(eligible) or 'none'}")
    if not eligible:
        return 1

    def key(v: str) -> tuple:
        per = table[v]
        return (sum(x["disagree"] for x in per.values()), round(sum(x["mean_cost"] for x in per.values()), 10),
                -POLICIES[v].confidence_threshold)

    ranked = sorted(eligible, key=key)
    for v in ranked:
        d, cost, neg_t = key(v)
        print(f"  {v}: disagreements {d}, summed mean cost {cost:.6f}, threshold {-neg_t:.2f}")
    print(f"Selected: {ranked[0]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
