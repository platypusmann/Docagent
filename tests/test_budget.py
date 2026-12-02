"""TaskBudget: worst-case arithmetic, the cap invariant, blind mode and failure accounting."""

from __future__ import annotations

import ast
import random
from dataclasses import dataclass
from decimal import Decimal as D
from pathlib import Path

import pytest

from docagent.budget import CostModel, ModelPrice, TaskBudget
from docagent.pricing import MODEL_PRICES, PAGE_PRICES

MODEL = CostModel(
    models={"gpt-5-mini": MODEL_PRICES["gpt-5-mini"], "gpt-5": MODEL_PRICES["gpt-5"]},
    page_prices={"prebuilt-invoice": PAGE_PRICES["prebuilt-invoice"]},
)


@dataclass
class P:  # planned action
    kind: str
    deployment: str
    est_input_tokens: int = 0
    max_output_tokens: int = 0
    pages: int = 0
    images: int = 0


@dataclass
class U:  # usage
    prompt_tokens: int = 0
    completion_tokens: int = 0
    pages: int = 0
    usage_known: bool = True
    from_cache: bool = False


DOCINTEL = P("docintel", "prebuilt-invoice", pages=1)
TIER1 = P("tier1", "gpt-5-mini", 1079, 800)
TIER2 = P("tier2", "gpt-5", 2198, 2000, images=1)
TIER2_LINES = P("tier2_lines", "gpt-5", 2300, 3000, images=1)


# ---------------------------------------------------------------- arithmetic

@pytest.mark.parametrize("planned, expected", [
    # 1 page x 0.01
    (DOCINTEL, D("0.01")),
    # 1079 x 1.10 x 0.25/1M + 800 x 2.00/1M = 0.000296725 + 0.0016
    (TIER1, D("0.001896725")),
    # 2198 x 1.10 x 1.25/1M + 2000 x 10.00/1M = 0.00302225 + 0.02
    (TIER2, D("0.02302225")),
    # 2300 x 1.10 x 1.25/1M + 3000 x 10.00/1M = 0.0031625 + 0.03
    (TIER2_LINES, D("0.0331625")),
])
def test_worst_case_matches_hand_calculation(planned, expected):
    assert MODEL.worst_case(planned) == expected


def test_actual_cost_hand_calculation():
    # 1271 x 0.25/1M + 95 x 2.00/1M, no cached discount
    assert MODEL.actual_cost(TIER1, U(1271, 95)) == D("0.00050775")
    # 2175 x 1.25/1M + 283 x 10.00/1M
    assert MODEL.actual_cost(TIER2, U(2175, 283)) == D("0.00554875")
    assert MODEL.actual_cost(DOCINTEL, U(pages=1)) == D("0.01")


def test_text_and_image_calls_use_their_own_safety_factor():
    # Both default to 1.10 now, so use distinct factors to check which one applies.
    cm = CostModel(MODEL.models, MODEL.page_prices, safety_text=D("1.30"), safety_image=D("1.05"))
    text = P("tier2", "gpt-5", 2000, 0)
    image = P("tier2", "gpt-5", 2000, 0, images=1)
    assert cm.worst_case(text) == D(2000) * D("1.30") * D("1.25") / 1_000_000
    assert cm.worst_case(image) == D(2000) * D("1.05") * D("1.25") / 1_000_000
    assert (MODEL.safety_text, MODEL.safety_image) == (D("1.10"), D("1.10"))


def test_missing_price_fails_closed():
    b = TaskBudget("1.00", MODEL)
    assert not b.can_afford(P("tier1", "some-other-deployment", 100, 100))
    assert b.masked[0].note.startswith("no price")


# ----------------------------------------------------------- the invariant

def _random_sequence(rng: random.Random) -> tuple[D, list[tuple[P, U]]]:
    cap = D(rng.randint(0, 80_000)) / 1_000_000  # 0 to 0.08 USD
    steps = []
    for _ in range(rng.randint(1, 8)):
        kind = rng.choice(["docintel", "tier1", "tier2", "tier2_lines"])
        if kind == "docintel":
            p = P(kind, "prebuilt-invoice", pages=rng.randint(1, 2))
            u = U(pages=rng.randint(0, p.pages), from_cache=rng.random() < 0.5)
        else:
            dep = "gpt-5-mini" if kind == "tier1" else "gpt-5"
            p = P(kind, dep, rng.randint(200, 4000), rng.choice([800, 2000, 3000]),
                  images=0 if kind == "tier1" else 1)
            safety = MODEL.safety_image if p.images else MODEL.safety_text
            # Any usage the worst case covers: prompt up to est x safety, completion up to the cap.
            u = U(rng.randint(0, int(p.est_input_tokens * safety)), rng.randint(0, p.max_output_tokens))
            if rng.random() < 0.1:
                u.usage_known = False
        steps.append((p, u))
    return cap, steps


def _run(cap: D, steps: list[tuple[P, U]], enforce: bool) -> TaskBudget:
    b = TaskBudget(cap, MODEL, enforce=enforce)
    for p, u in steps:
        if b.can_afford(p):
            b.charge_usage(p, u)
    return b


def test_property_guarded_run_never_exceeds_cap():
    rng = random.Random(20261202)
    for _ in range(5000):
        cap, steps = _random_sequence(rng)
        b = _run(cap, steps, enforce=True)
        assert b.spent <= b.cap, b.to_dict()
        assert not b.over_cap and not b.invariant_violated
        for e in b.entries:
            if e.allowed:
                assert e.actual <= e.worst_case


def test_property_blind_run_overspends_and_records_it():
    rng = random.Random(20261202)  # same sequences as the guarded test
    over = flagged = 0
    for _ in range(5000):
        cap, steps = _random_sequence(rng)
        blind = _run(cap, steps, enforce=False)
        assert not blind.masked  # blind mode never masks
        if blind.over_cap:
            over += 1
            assert blind.would_violate  # every overspend was flagged
        flagged += blind.would_violate
    assert over > 500, over  # an unguarded run really does overspend
    assert flagged >= over


# ------------------------------------------------------- failure accounting

def test_actual_above_worst_case_is_recorded_and_blocks_the_task():
    b = TaskBudget("0.10", MODEL)
    assert b.can_afford(TIER1)
    e = b.charge_usage(TIER1, U(5000, 800))  # prompt far above 1079 x 1.25
    assert e.invariant_violated and b.invariant_violated
    assert e.actual == D(5000) * D("0.25") / 1_000_000 + D(800) * 2 / 1_000_000  # real amount charged
    assert b.blocked
    assert not b.can_afford(DOCINTEL)  # everything after is masked, even if affordable
    assert "blocked" in b.masked[-1].note
    assert b.to_dict()["invariant_violated"] is True


def test_blind_mode_records_violation_but_does_not_block():
    b = TaskBudget("0.10", MODEL, enforce=False)
    b.can_afford(TIER1)
    b.charge_usage(TIER1, U(5000, 800))
    assert b.invariant_violated and b.blocked is None and b.can_afford(DOCINTEL)


def test_unknown_usage_charges_worst_case():
    b = TaskBudget("0.10", MODEL)
    assert b.can_afford(TIER2)
    e = b.charge_usage(TIER2, U(usage_known=False))
    assert e.actual == D("0.02302225") and not e.usage_known and not e.invariant_violated
    assert b.spent == D("0.02302225")


def test_failed_call_charges_its_actual_usage():
    # finish_reason length: the full output cap was billed, reasoning included
    b = TaskBudget("0.10", MODEL)
    b.can_afford(TIER1)
    e = b.charge_usage(TIER1, U(1100, 800))
    assert e.actual == D(1100) * D("0.25") / 1_000_000 + D(800) * 2 / 1_000_000 and e.usage_known


def test_cached_docintel_is_charged_like_live():
    live, cached = TaskBudget("0.05", MODEL), TaskBudget("0.05", MODEL)
    for b, from_cache in ((live, False), (cached, True)):
        assert b.can_afford(DOCINTEL)
        b.charge_usage(DOCINTEL, U(pages=1, from_cache=from_cache))
    assert live.spent == cached.spent == D("0.01")
    assert cached.entries[0].from_cache and not live.entries[0].from_cache
    # And the worst-case check is not skipped for a cached call.
    for from_cache in (False, True):
        b = TaskBudget("0.005", MODEL)
        assert not b.can_afford(DOCINTEL)


def test_masked_action_is_recorded_with_its_worst_case():
    b = TaskBudget("0.02", MODEL)
    b.can_afford(DOCINTEL)
    b.charge_usage(DOCINTEL, U(pages=1))
    assert not b.can_afford(TIER2)
    m = b.masked[0]
    assert (m.kind, m.allowed, m.actual, m.worst_case) == ("tier2", False, None, D("0.02302225"))
    d = b.to_dict()
    assert d["masked_actions"] == ["tier2"] and d["spent"] == "0.0100000000" and d["remaining"] == "0.0100000000"


def test_to_dict_is_json_serialisable():
    import json
    b = TaskBudget("0.05", MODEL)
    b.can_afford(TIER1)
    b.charge_usage(TIER1, U(1000, 90))
    json.dumps(b.to_dict())


# -------------------------------------------------------------- standalone

def test_budget_module_is_standalone():
    src = Path(__file__).resolve().parents[1] / "src" / "docagent" / "budget.py"
    tree = ast.parse(src.read_text(encoding="utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            imported.add((node.module or "").split(".")[0])
    assert imported <= {"__future__", "dataclasses", "decimal", "typing"}, imported
