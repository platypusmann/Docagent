"""Process one document end to end under its own cost cap.

extraction (DI, Tier 1, Tier 2) guarded by a TaskBudget -> decide_document (matcher).

The guard is wired in as the extractor's before_call and after_call hooks:
before every costed action it checks the worst case against what is left,
after every action (failed ones too) it charges the actual cost. A masked
action ends extraction with human_review and budget_exhausted, and
decide_document then skips the matcher.

INTERPRETATION: BudgetGuard's _downgrade walks a masked action down a ladder
(cheaper tier, then clarify, then SKIP, or the best tier already paid for).
Here a masked action goes straight to human review. Falling back to the
cheaper tier is not an option, because a Tier 2 call only happens when Tier 1's
output already failed validation or confidence, and accepting it anyway would
be guessing. Human review is the spec's clarify step.
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

from docagent.budget import CostModel, TaskBudget
from docagent.decision import DocumentDecision, decide_document
from docagent.extraction import config
from docagent.extraction.config import Settings
from docagent.extraction.pipeline import Extractor
from docagent.matcher import Matcher
from docagent.pricing import MODEL_PRICES, PAGE_PRICES


def build_cost_model(settings: Settings) -> CostModel:
    """Prices keyed by this deployment's names. Fails at start-up, not mid-run, if a price is missing."""
    return CostModel(
        models={
            settings.tier1_deployment: MODEL_PRICES[config.TIER_MODELS["tier1"]],
            settings.tier2_deployment: MODEL_PRICES[config.TIER_MODELS["tier2"]],
        },
        page_prices={config.DOCINTEL_MODEL: PAGE_PRICES[config.DOCINTEL_MODEL]},
        safety_text=Decimal(config.SAFETY_TEXT),
        safety_image=Decimal(config.SAFETY_IMAGE),
    )


def process_document(
    pdf_path: str | Path,
    task_id: str,
    matcher: Matcher,
    extractor: Extractor,
    cap_usd: Decimal | float | str = config.DEFAULT_CAP_USD,
    *,
    cost_model: CostModel | None = None,
    enforce: bool = True,
) -> DocumentDecision:
    """One document, one TaskBudget. Returns the decision with a budget block attached."""
    budget = TaskBudget(cap_usd, cost_model or build_cost_model(extractor.settings), enforce=enforce)
    pdf_bytes = Path(pdf_path).read_bytes()
    extraction = extractor.extract(pdf_bytes, task_id, before_call=budget.can_afford, after_call=budget.charge_usage)
    decision = decide_document(extraction, matcher)
    decision.budget = budget.to_dict()
    return decision
