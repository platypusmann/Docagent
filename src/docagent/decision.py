"""Final per-document decision: extraction result plus ledger matcher.

- Extraction human_review: final decision is human_review with the extraction
  reason codes. The matcher does not decide it, so the invoice is not added to
  the run's processed list (its fields are not trusted). Its best-attempt
  fields are registered as pending instead, so a later copy of the same
  invoice in this run goes to human review as a possible duplicate rather
  than passing as a match.
- Extraction aborted by a run limit: no decision, nothing registered.
- Extracted: the matcher decides on the extracted fields.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from docagent.extraction.models import ABORTED, EXTRACTED, HUMAN_REVIEW, ExtractionResult, to_jsonable
from docagent.matcher import Matcher
from docagent.schema import InvoiceFields

SOURCE_EXTRACTION = "extraction"
SOURCE_MATCHER = "matcher"
SOURCE_NONE = "none"


@dataclass
class DocumentDecision:
    doc_id: str
    decision: str | None  # match, mismatch, human_review, or None when aborted
    reason_codes: list[str]
    matched_ledger_index: int | None
    source: str  # which stage produced the decision
    extraction_status: str
    findings: list[dict] = field(default_factory=list)
    extraction_trace: list[dict] = field(default_factory=list)
    tier_used: int = 0  # extraction tier whose output was accepted, 0 if none
    budget: dict | None = None  # per-task cost cap block, added by the runner
    line_repair: dict | None = None  # tier2_lines provenance outcome, see pipeline.unverified_line_values
    pending: dict | None = None  # pending registry outcome for an extraction abstention

    def to_dict(self) -> dict:
        return to_jsonable(self)


def decide_document(extraction: ExtractionResult, matcher: Matcher) -> DocumentDecision:
    trace = to_jsonable(extraction.trace)
    repair = to_jsonable(extraction.line_repair)
    if extraction.status == HUMAN_REVIEW:
        pending = matcher.register_pending(extraction.doc_id, extraction.best_attempt)
        return DocumentDecision(extraction.doc_id, HUMAN_REVIEW, sorted(extraction.reason_codes), None,
                                SOURCE_EXTRACTION, extraction.status, [], trace, extraction.tier_used,
                                line_repair=repair, pending=pending)
    if extraction.status == ABORTED:
        return DocumentDecision(extraction.doc_id, None, [], None, SOURCE_NONE, extraction.status, [], trace,
                                extraction.tier_used, line_repair=repair)
    if extraction.status != EXTRACTED or extraction.fields is None:
        raise ValueError(f"cannot decide extraction status {extraction.status!r} with fields={extraction.fields!r}")

    result = matcher.decide(InvoiceFields.model_validate(extraction.fields), extraction.doc_id or None)
    return DocumentDecision(extraction.doc_id, result.decision, result.reason_codes, result.matched_ledger_index,
                            SOURCE_MATCHER, extraction.status, to_jsonable(result.findings), trace,
                            extraction.tier_used, line_repair=repair)
