"""Plain data objects for extraction. Everything here is JSON serialisable via to_jsonable."""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any

from docagent.schema import LineItem

EXTRACTED = "extracted"  # fields passed validation, ready for ledger matching
HUMAN_REVIEW = "human_review"
ABORTED = "aborted"  # run limit hit, document not finished


def to_jsonable(obj: Any) -> Any:
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        return {f.name: to_jsonable(getattr(obj, f.name)) for f in dataclasses.fields(obj)}
    if hasattr(obj, "model_dump"):
        return obj.model_dump(mode="json")
    if isinstance(obj, dict):
        return {str(k): to_jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [to_jsonable(v) for v in obj]
    if isinstance(obj, Decimal):
        return str(obj)
    if isinstance(obj, date):
        return obj.isoformat()
    return obj


@dataclass
class PlannedCall:
    """What the next costed action will be. Passed to before_call (BudgetGuard in step 8)."""

    kind: str  # docintel, tier1, tier2, tier2_lines
    deployment: str
    est_input_tokens: int
    max_output_tokens: int
    pages: int = 0
    images: int = 0  # page images attached (sets the input safety factor)


@dataclass
class CallUsage:
    """What a costed action actually used. Passed to after_call, including for failed calls."""

    prompt_tokens: int = 0
    completion_tokens: int = 0  # includes reasoning tokens
    reasoning_tokens: int = 0
    pages: int = 0
    usage_known: bool = True  # False: the call started but usage never came back
    from_cache: bool = False
    outcome: str = "ok"
    # For the audit log: what went in (hash), what came out, and any confidence.
    input_hash: str | None = None
    output: dict | None = None
    confidence: dict | float | None = None


@dataclass
class TraceEntry:
    step: str
    model: str
    latency_s: float = 0.0
    est_input_tokens: int = 0
    actual_input_tokens: int = 0
    output_tokens: int = 0  # includes reasoning tokens
    reasoning_tokens: int = 0
    finish_reason: str | None = None
    cached: bool = False
    outcome: str = "ok"  # ok, length, empty, refusal, content_filter, parse, api_error, blocked
    detail: str = ""


@dataclass
class DIField:
    value: Any = None  # str, Decimal or date
    confidence: float = 0.0
    content: str | None = None


@dataclass
class DIExtraction:
    fields: dict[str, DIField]
    line_items: list[LineItem]
    content: str
    raw_field_names: list[str] = field(default_factory=list)
    dropped_lines: int = 0  # DI rows with no readable amount


@dataclass
class ExtractionResult:
    doc_id: str
    status: str = HUMAN_REVIEW
    fields: dict | None = None  # InvoiceFields in JSON form
    di_confidence: dict[str, float] = field(default_factory=dict)
    min_critical_confidence: float | None = None
    lowest_critical_field: str | None = None
    tier_used: int = 0  # 0 means no LLM output was accepted
    reason_codes: list[str] = field(default_factory=list)
    escalation_reasons: list[str] = field(default_factory=list)
    internal_checks: list[dict] = field(default_factory=list)
    trace: list[TraceEntry] = field(default_factory=list)
    # tier2_lines provenance outcome: kind, status, checked, unverified. None when no line repair was asked for.
    line_repair: dict | None = None
    # Best-attempt vendor, ABN, invoice number, total and date (Tier 1 if it parsed, else DI), as strings.
    # Used only to register an abstained document as pending in the matcher. Never an accepted output.
    best_attempt: dict | None = None

    def to_dict(self) -> dict:
        return to_jsonable(self)

    @property
    def total_tokens(self) -> int:
        return sum(t.actual_input_tokens + t.output_tokens for t in self.trace)


@dataclass
class RunLimits:
    """Interim run-level guard until BudgetGuard lands in step 8."""

    max_docs: int = 5
    max_total_tokens: int = 60_000


@dataclass
class RunState:
    limits: RunLimits = field(default_factory=RunLimits)
    docs_started: int = 0
    tokens_used: int = 0
    aborted: str | None = None

    def start_doc(self) -> bool:
        if self.aborted:
            return False
        if self.docs_started >= self.limits.max_docs:
            self.aborted = f"max_docs {self.limits.max_docs} reached"
            return False
        self.docs_started += 1
        return True

    def fits(self, planned: PlannedCall) -> bool:
        """Worst case: estimated input plus the full output cap."""
        worst = planned.est_input_tokens + planned.max_output_tokens
        if self.tokens_used + worst > self.limits.max_total_tokens:
            self.aborted = (
                f"max_total_tokens {self.limits.max_total_tokens}: used {self.tokens_used}, "
                f"next {planned.kind} worst case {worst}"
            )
            return False
        return True

    def charge(self, tokens: int) -> None:
        self.tokens_used += tokens
