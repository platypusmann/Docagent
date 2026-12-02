"""Per-task cost cap: the BudgetGuard invariant as a scalar guard for one document.

Standalone on purpose: standard library only, no azure, openai or other
docagent imports, so it can be lifted into another project.

The invariant (ported from BudgetGuard episodes.py, true_wc / actual_cost /
_downgrade and its "actual never exceeds worst case" assertion):

1. Before a costed action, compute its worst-case cost.
2. If worst case is more than the remaining budget, mask the action.
3. After the action, charge its actual cost.
4. Actual never exceeds worst case. So every allowed action fits in what was
   left, and spend can never pass the cap.

Step 4 is exact for output tokens and pages (the caller sets the caps), and
estimated for input tokens, which are only known after the call. The input
estimate is multiplied by a safety factor. If a call still comes in above its
worst case, the guard charges the real amount, records invariant_violated and
blocks every further action for that task. It never raises mid-run and never
hides the breach.

All money is Decimal. Prices times integer token counts are exact, so the
spend <= cap check has no float rounding in it.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol

PER_MILLION = Decimal(1_000_000)
_PLACES = Decimal("1e-10")


# ------------------------------------------------------------------ inputs

class Planned(Protocol):
    """What the guard needs to know about the next action. Duck typed."""

    kind: str
    deployment: str
    est_input_tokens: int
    max_output_tokens: int
    pages: int
    images: int


class Usage(Protocol):
    prompt_tokens: int
    completion_tokens: int
    pages: int
    usage_known: bool
    from_cache: bool


@dataclass(frozen=True)
class ModelPrice:
    input_per_million: Decimal
    output_per_million: Decimal


@dataclass(frozen=True)
class CostModel:
    """Prices per deployment plus per-page prices, and the input safety factors."""

    models: dict[str, ModelPrice]  # deployment name -> price
    page_prices: dict[str, Decimal]  # page-priced service (for example prebuilt-invoice) -> USD per page
    safety_text: Decimal = Decimal("1.10")
    safety_image: Decimal = Decimal("1.10")

    def worst_case(self, p: Planned) -> Decimal | None:
        """est_in x safety x in_price + max_out x out_price + pages x page_price.

        Reasoning tokens are billed inside max_output_tokens, so the output term
        already covers them. Returns None if a price is missing (the guard then
        masks: fail closed).
        """
        cost = Decimal(0)
        if p.est_input_tokens or p.max_output_tokens:
            price = self.models.get(p.deployment)
            if price is None:
                return None
            safety = self.safety_image if p.images else self.safety_text
            cost += Decimal(p.est_input_tokens) * safety * price.input_per_million / PER_MILLION
            cost += Decimal(p.max_output_tokens) * price.output_per_million / PER_MILLION
        if p.pages:
            page = self.page_prices.get(p.deployment)
            if page is None:
                return None
            cost += Decimal(p.pages) * page
        return cost

    def actual_cost(self, p: Planned, u: Usage) -> Decimal | None:
        """Prompt x in_price + completion x out_price, no cached discount, plus pages."""
        cost = Decimal(0)
        if u.prompt_tokens or u.completion_tokens:
            price = self.models.get(p.deployment)
            if price is None:
                return None
            cost += Decimal(u.prompt_tokens) * price.input_per_million / PER_MILLION
            cost += Decimal(u.completion_tokens) * price.output_per_million / PER_MILLION
        if u.pages:
            page = self.page_prices.get(p.deployment)
            if page is None:
                return None
            cost += Decimal(u.pages) * page
        return cost


# ------------------------------------------------------------------- ledger

@dataclass
class BudgetEntry:
    kind: str
    deployment: str
    worst_case: Decimal | None
    actual: Decimal | None = None  # None for a masked action
    allowed: bool = True
    from_cache: bool = False
    usage_known: bool = True
    would_violate: bool = False  # worst case exceeded remaining (blind mode lets it run)
    invariant_violated: bool = False  # actual came in above worst case
    note: str = ""

    def to_dict(self) -> dict:
        return {
            "kind": self.kind,
            "deployment": self.deployment,
            "worst_case": _fmt(self.worst_case),
            "actual": _fmt(self.actual),
            "allowed": self.allowed,
            "from_cache": self.from_cache,
            "usage_known": self.usage_known,
            "would_violate": self.would_violate,
            "invariant_violated": self.invariant_violated,
            "note": self.note,
        }


def _fmt(x: Decimal | None) -> str | None:
    return None if x is None else format(x.quantize(_PLACES), "f")  # fixed point, never 0E-10


class TaskBudget:
    """One cap for one task. Use can_afford() before an action and charge() after it.

    enforce=False is budget-blind: nothing is masked, but every point where the
    guard would have masked is recorded as would_violate, and over_cap says
    whether the task ended above its cap.
    """

    def __init__(self, cap_usd: Decimal | float | str, cost_model: CostModel, enforce: bool = True) -> None:
        self.cap = Decimal(str(cap_usd))
        if self.cap < 0:
            raise ValueError("cap must be non-negative")
        self.cost_model = cost_model
        self.enforce = enforce
        self.spent = Decimal(0)
        self.entries: list[BudgetEntry] = []
        self.blocked: str | None = None
        self._pending: tuple[int, BudgetEntry] | None = None

    # -------------------------------------------------------------- state

    @property
    def remaining(self) -> Decimal:
        return self.cap - self.spent

    @property
    def over_cap(self) -> bool:
        return self.spent > self.cap

    @property
    def masked(self) -> list[BudgetEntry]:
        return [e for e in self.entries if not e.allowed]

    @property
    def would_violate(self) -> bool:
        return any(e.would_violate for e in self.entries) or self.over_cap

    @property
    def invariant_violated(self) -> bool:
        return any(e.invariant_violated for e in self.entries)

    # ------------------------------------------------------------- guard

    def can_afford(self, planned: Planned) -> bool:
        wc = self.cost_model.worst_case(planned)
        entry = BudgetEntry(planned.kind, planned.deployment, wc)

        if self.blocked and self.enforce:
            entry.allowed, entry.note = False, f"blocked: {self.blocked}"
        elif wc is None:
            entry.would_violate = True
            entry.note = f"no price for {planned.deployment!r}"
            entry.allowed = not self.enforce
        elif wc > self.remaining:
            entry.would_violate = True
            entry.note = f"worst case {_fmt(wc)} > remaining {_fmt(self.remaining)}"
            entry.allowed = not self.enforce

        if entry.allowed:
            self._pending = (id(planned), entry)  # completed by charge()
        else:
            self.entries.append(entry)
        return entry.allowed

    def charge(self, planned: Planned, actual_usd: Decimal | float | str | None, *,
               usage_known: bool = True, from_cache: bool = False) -> BudgetEntry:
        """Record what an allowed action really cost.

        usage_known=False means the call started but its usage never came back
        (timeout, API error). It may still have been billed, so the worst case
        is charged.
        """
        if self._pending is not None and self._pending[0] == id(planned):
            entry = self._pending[1]
        else:  # charge without a matching can_afford: still account for it
            entry = BudgetEntry(planned.kind, planned.deployment, self.cost_model.worst_case(planned),
                                note="charged without a can_afford check")
        self._pending = None
        entry.from_cache = from_cache
        entry.usage_known = usage_known

        actual = None if actual_usd is None else Decimal(str(actual_usd))
        if not usage_known or actual is None:
            entry.usage_known = False
            actual = entry.worst_case
            entry.note = (entry.note + "; " if entry.note else "") + "usage unknown, charged worst case"
        if actual is None:  # no worst case either (missing price): nothing safe to charge
            entry.invariant_violated = True
            entry.note += "; no price, cannot charge"
            actual = Decimal(0)

        entry.actual = actual
        if entry.worst_case is not None and actual > entry.worst_case:
            entry.invariant_violated = True
            entry.note = (entry.note + "; " if entry.note else "") + \
                f"actual {_fmt(actual)} above worst case {_fmt(entry.worst_case)}"
        if entry.invariant_violated and self.enforce and self.blocked is None:
            self.blocked = f"invariant violated on {entry.kind}"
        self.spent += actual
        self.entries.append(entry)
        return entry

    def charge_usage(self, planned: Planned, usage: Usage) -> BudgetEntry:
        actual = self.cost_model.actual_cost(planned, usage) if usage.usage_known else None
        return self.charge(planned, actual, usage_known=usage.usage_known, from_cache=usage.from_cache)

    # ------------------------------------------------------------- output

    def to_dict(self) -> dict:
        return {
            "cap": _fmt(self.cap),
            "spent": _fmt(self.spent),
            "remaining": _fmt(self.remaining),
            "enforce": self.enforce,
            "masked_actions": [e.kind for e in self.masked],
            "over_cap": self.over_cap,
            "would_violate": self.would_violate,
            "invariant_violated": self.invariant_violated,
            "blocked": self.blocked,
            "ledger": [e.to_dict() for e in self.entries],
        }
