"""Worst-case cost per action, per path, and the cap each path needs. No Azure calls.

    python scripts/budget_table.py

Input estimates default to the current tokenizer estimate of the largest real
Tier 1 and Tier 2 requests in tests/fixtures/token_calibration.json, rebuilt
with the pipeline's prompt builder. The Tier 2 with line items estimate is the
Tier 2 one plus the extra prompt and schema, measured the same way.
"""

from __future__ import annotations

import argparse
import json
from decimal import Decimal
from pathlib import Path

from docagent.budget import CostModel
from docagent.extraction import config
from docagent.extraction.config import Settings
from docagent.extraction.llm import LLMHeader, LLMHeaderWithLines, build_messages, estimate_input_tokens
from docagent.extraction.models import DIExtraction, DIField, PlannedCall
from docagent.runner import build_cost_model


def lines_delta() -> int:
    """Extra estimated input tokens when Tier 2 also asks for line items."""
    di = DIExtraction(fields={}, line_items=[], content="")
    image = "data:image/jpeg;base64,"
    plain = estimate_input_tokens(build_messages(di, image_data_url=image), LLMHeader)
    lines = estimate_input_tokens(build_messages(di, image_data_url=image, want_lines=True), LLMHeaderWithLines)
    return lines - plain


FIXTURE = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "token_calibration.json"


def fixture_estimates() -> tuple[int, int]:
    """Largest current estimate among the recorded Tier 1 and Tier 2 requests."""
    calls = json.loads(FIXTURE.read_text(encoding="utf-8"))["calls"]
    best = {"tier1": 0, "tier2": 0}
    for c in calls:
        if c["step"] not in best:
            continue
        di = DIExtraction({k: DIField(v["value"], v["confidence"], v["content"]) for k, v in c["di"]["fields"].items()},
                          [], c["di"]["content"])
        if c["step"] == "tier1":
            est = estimate_input_tokens(build_messages(di), LLMHeader)
        else:
            est = estimate_input_tokens(build_messages(di, escalation_reasons=c["escalation_reasons"],
                                                       image_data_url="data:image/jpeg;base64,"), LLMHeader)
        best[c["step"]] = max(best[c["step"]], est)
    return best["tier1"], best["tier2"]


def usd(x: Decimal) -> str:
    return f"{x:.6f}"


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--tier1-est", type=int, default=None, help="default: from the calibration fixture")
    p.add_argument("--tier2-est", type=int, default=None, help="default: from the calibration fixture")
    # Observed in the last real run (largest Tier 1 call): used for the runtime column.
    p.add_argument("--tier1-actual-in", type=int, default=1271)
    p.add_argument("--tier1-actual-out", type=int, default=95)
    args = p.parse_args(argv)
    if args.tier1_est is None or args.tier2_est is None:
        t1, t2 = fixture_estimates()
        args.tier1_est = args.tier1_est if args.tier1_est is not None else t1
        args.tier2_est = args.tier2_est if args.tier2_est is not None else t2
        print(f"Estimates from {FIXTURE.name} via the tokenizer estimate: Tier 1 {t1}, Tier 2 {t2}\n")

    settings = Settings(tier1_deployment=config.TIER_MODELS["tier1"], tier2_deployment=config.TIER_MODELS["tier2"])
    cm: CostModel = build_cost_model(settings)
    calls = settings.calls
    delta = lines_delta()
    actions = {
        "docintel": PlannedCall("docintel", config.DOCINTEL_MODEL, 0, 0, pages=1),
        "tier1": PlannedCall("tier1", settings.tier1_deployment, args.tier1_est, calls["tier1"].max_completion_tokens),
        "tier2": PlannedCall("tier2", settings.tier2_deployment, args.tier2_est, calls["tier2"].max_completion_tokens,
                             images=1),
        "tier2_lines": PlannedCall("tier2_lines", settings.tier2_deployment, args.tier2_est + delta,
                                   calls["tier2_lines"].max_completion_tokens, images=1),
    }
    wc = {k: cm.worst_case(v) for k, v in actions.items()}

    print("Worst case per action (USD). Input = est x safety x input price, output = max tokens x output price.")
    print(f"{'action':12} {'deployment':17} {'est in':>7} {'safety':>6} {'input $':>10} {'max out':>8} "
          f"{'output $':>10} {'pages':>5} {'page $':>8} {'worst case':>11}")
    for k, a in actions.items():
        price = cm.models.get(a.deployment)
        safety = (cm.safety_image if a.images else cm.safety_text) if price else Decimal(0)
        in_cost = Decimal(a.est_input_tokens) * safety * price.input_per_million / 10**6 if price else Decimal(0)
        out_cost = Decimal(a.max_output_tokens) * price.output_per_million / 10**6 if price else Decimal(0)
        page_cost = Decimal(a.pages) * cm.page_prices.get(a.deployment, Decimal(0))
        print(f"{k:12} {a.deployment:17} {a.est_input_tokens:>7} {str(safety) if price else '-':>6} {usd(in_cost):>10} "
              f"{a.max_output_tokens:>8} {usd(out_cost):>10} {a.pages:>5} {usd(page_cost):>8} {usd(wc[k]):>11}")
    print(f"(Tier 2 with line items estimate = Tier 2 estimate + {delta} tokens of extra prompt and schema.)\n")

    t1_actual = cm.actual_cost(actions["tier1"], type("U", (), {
        "prompt_tokens": args.tier1_actual_in, "completion_tokens": args.tier1_actual_out, "pages": 0})())
    paths = {
        "Tier 1 only": ["docintel", "tier1"],
        "Tier 2": ["docintel", "tier1", "tier2"],
        "Tier 2 with line items": ["docintel", "tier1", "tier2_lines"],
    }
    print("Smallest feasible cap per path (USD)")
    print("  guaranteed: every action's worst case fits, whatever the earlier calls actually cost")
    print(f"  runtime: the last action's worst case fits after the earlier calls cost what they did in the last run "
          f"(DI {usd(wc['docintel'])}, Tier 1 {usd(t1_actual)})")
    print(f"{'path':24} {'cumulative worst case':>22} {'guaranteed cap':>15} {'runtime cap':>12}")
    thresholds = {}
    for name, steps in paths.items():
        guaranteed = sum((wc[s] for s in steps), Decimal(0))
        earlier_actual = wc["docintel"] + (t1_actual if len(steps) > 2 else Decimal(0))
        runtime = earlier_actual + wc[steps[-1]]
        thresholds[name] = (guaranteed, runtime)
        print(f"{name:24} {usd(guaranteed):>22} {usd(guaranteed):>15} {usd(runtime):>12}")

    print("\nCap sweep: which paths are feasible (guaranteed / runtime)")
    print(f"{'cap':>7}  " + "  ".join(f"{n:>24}" for n in paths))
    for cap in (*config.CAP_SWEEP_USD, config.DEFAULT_CAP_USD):
        c = Decimal(cap)
        cells = []
        for name in paths:
            g, r = thresholds[name]
            cells.append(f"{'yes' if c >= g else 'no':>3} / {'yes' if c >= r else 'no':>3}".rjust(24))
        print(f"{cap:>7}  " + "  ".join(cells))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
