"""Process one document end to end under its own cost cap, with an optional audit log.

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

Audit entries per document, in order: doc_received, then each costed call
(docintel, tier1, tier2, tier2_lines) or budget_mask written from the hooks the
moment it happens, then validation, match (only if the matcher ran) and
decision. Spend is on disk before the next action starts, so a crash mid
document still leaves every charge in the log.
"""

from __future__ import annotations

import platform
import subprocess
import sys
from decimal import Decimal
from importlib import metadata
from pathlib import Path
from typing import Any

from docagent import telemetry
from docagent.budget import CostModel, TaskBudget
from docagent.decision import SOURCE_MATCHER, DocumentDecision, decide_document
from docagent.extraction import config
from docagent.extraction.config import Settings
from docagent.extraction.models import CallUsage, PlannedCall
from docagent.extraction.pipeline import Extractor
from docagent.hashing import hash_obj, sha256_hex
from docagent.matcher import Matcher
from docagent.pricing import MODEL_PRICES, PAGE_PRICES, PRICES_EFFECTIVE, PRICES_RETRIEVED

ROOT = Path(__file__).resolve().parents[2]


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


class _NoAudit:
    def log(self, *args: Any, **kwargs: Any) -> None:
        return None


def _cost_block(entry) -> dict:
    return {"worst_case": entry.worst_case, "actual": entry.actual, "from_cache": entry.from_cache,
            "usage_known": entry.usage_known, "invariant_violated": entry.invariant_violated}


def process_document(
    pdf_path: str | Path,
    task_id: str,
    matcher: Matcher,
    extractor: Extractor,
    cap_usd: Decimal | float | str = config.DEFAULT_CAP_USD,
    *,
    cost_model: CostModel | None = None,
    enforce: bool = True,
    audit: Any = None,
    queue: Any = None,
) -> DocumentDecision:
    """One document, one TaskBudget. Returns the decision with a budget block attached.

    With a review queue, a document whose decision the queue's policy covers is
    enqueued right after its decision entry is written, pointing at that entry.
    """
    if queue is not None and audit is None:
        raise ValueError("a review queue needs an audit log: queue items point at audit decision entries")
    budget = TaskBudget(cap_usd, cost_model or build_cost_model(extractor.settings), enforce=enforce)
    unvalidated: dict[str, Any] = {}  # last raw outputs, shown to a reviewer when nothing was accepted
    log = audit if audit is not None else _NoAudit()
    pdf_path = Path(pdf_path)
    pdf_bytes = pdf_path.read_bytes()

    with telemetry.document_span(task_id) as span:
        log.log("doc_received", task_id=task_id, actor="runner", input_hash=sha256_hex(pdf_bytes),
                output={"file": pdf_path.name, "bytes": len(pdf_bytes)},
                cost={"cap": budget.cap, "enforce": enforce})

        def before_call(planned: PlannedCall) -> bool:
            allowed = budget.can_afford(planned)
            if not allowed:
                masked = budget.masked[-1]
                log.log("budget_mask", task_id=task_id, actor=planned.deployment,
                        output={"masked_kind": planned.kind, "est_input_tokens": planned.est_input_tokens,
                                "max_output_tokens": planned.max_output_tokens, "pages": planned.pages,
                                "images": planned.images, "note": masked.note},
                        cost={"worst_case": masked.worst_case, "remaining": budget.remaining,
                              "spent": budget.spent, "cap": budget.cap},
                        decision="human_review", reason_codes=["budget_exhausted"])
            return allowed

        def after_call(planned: PlannedCall, usage: CallUsage) -> None:
            entry = budget.charge_usage(planned, usage)
            cost = _cost_block(entry)
            cost.update({"pages": usage.pages, "spent_after": budget.spent, "est_input_tokens": planned.est_input_tokens,
                         "max_output_tokens": planned.max_output_tokens})
            log.log(planned.kind, task_id=task_id, actor=planned.deployment, input_hash=usage.input_hash,
                    output=usage.output, confidence=usage.confidence, cost=cost)
            if usage.output:
                if planned.kind == "docintel" and "fields" in usage.output:
                    unvalidated["docintel"] = usage.output["fields"]
                elif isinstance(usage.output.get("content"), dict):
                    unvalidated[planned.kind] = usage.output["content"]

        extraction = extractor.extract(pdf_bytes, task_id, before_call=before_call, after_call=after_call)

        fields_hash = hash_obj(extraction.fields) if extraction.fields is not None else None
        validation_out = {"status": extraction.status, "tier_used": extraction.tier_used, "fields": extraction.fields,
                          "escalation_reasons": extraction.escalation_reasons,
                          "internal_checks": extraction.internal_checks,
                          "lowest_critical_field": extraction.lowest_critical_field}
        if extraction.line_repair is not None:
            # tier2_lines provenance check, with the offending values when the repair was rejected.
            validation_out["line_repair"] = extraction.line_repair
        log.log("validation", task_id=task_id, actor="validator", input_hash=fields_hash,
                output=validation_out,
                confidence=extraction.min_critical_confidence,
                decision="human_review" if extraction.status == "human_review" else None,
                reason_codes=extraction.reason_codes or None)

        decision = decide_document(extraction, matcher)
        decision.budget = budget.to_dict()

        if decision.source == SOURCE_MATCHER:
            log.log("match", task_id=task_id, actor="matcher", input_hash=fields_hash,
                    output={"matched_ledger_index": decision.matched_ledger_index, "findings": decision.findings},
                    decision=decision.decision, reason_codes=decision.reason_codes)

        b = decision.budget
        decision_out = {"source": decision.source, "tier_used": decision.tier_used,
                        "extraction_status": decision.extraction_status,
                        "matched_ledger_index": decision.matched_ledger_index,
                        "masked_actions": b["masked_actions"], "over_cap": b["over_cap"],
                        "invariant_violated": b["invariant_violated"]}
        if decision.pending is not None:
            # Pending registry for an abstention: what was registered, or why nothing was.
            decision_out["pending_registry"] = decision.pending
        decision_entry = log.log("decision", task_id=task_id, actor="runner", input_hash=fields_hash,
                output=decision_out,
                cost={"cap": b["cap"], "spent": b["spent"], "remaining": b["remaining"]},
                decision=decision.decision, reason_codes=decision.reason_codes)

        if queue is not None and queue.should_enqueue(decision.decision):
            row = matcher.index.rows[decision.matched_ledger_index] if decision.matched_ledger_index is not None else None
            queue.enqueue(decision, decision_entry, audit_file=audit.path, pdf_path=pdf_path,
                          fields=extraction.fields, unvalidated=unvalidated or None,
                          escalation_reasons=extraction.escalation_reasons,
                          ledger_row=row.model_dump(mode="json") if row is not None else None)

        telemetry.set_document_result(span, decision)
        if audit is not None:
            telemetry.anchor(audit, "document_end", task_id)
    return decision


# --------------------------------------------------------------- manifest

def _git_state() -> dict:
    """Commit hash read from .git files, and whether the tree is dirty, without changing any git state."""
    git = ROOT / ".git"
    state: dict[str, Any] = {"commit": None, "branch": None, "dirty": None}
    try:
        head = (git / "HEAD").read_text(encoding="utf-8").strip()
        if head.startswith("ref: "):
            ref = head[5:]
            state["branch"] = ref.removeprefix("refs/heads/")
            ref_file = git / ref
            if ref_file.exists():
                state["commit"] = ref_file.read_text(encoding="utf-8").strip()
            elif (git / "packed-refs").exists():
                for line in (git / "packed-refs").read_text(encoding="utf-8").splitlines():
                    if line.endswith(" " + ref):
                        state["commit"] = line.split()[0]
        else:
            state["commit"] = head
    except OSError:
        return state
    try:
        # --no-optional-locks: git status must not refresh or lock the index.
        out = subprocess.run(["git", "--no-optional-locks", "status", "--porcelain"], cwd=ROOT,
                             capture_output=True, text=True, timeout=10)
        if out.returncode == 0:
            state["dirty"] = bool(out.stdout.strip())
            state["changed_paths"] = len(out.stdout.splitlines())
    except (OSError, subprocess.SubprocessError):
        pass
    return state


def _package_versions() -> dict:
    names = [line.strip() for line in (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()
             if line.strip() and not line.startswith("#")]
    versions = {}
    for name in names:
        try:
            versions[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            versions[name] = None
    return versions


def run_manifest(settings: Settings, cap_usd: Decimal | str, extra: dict | None = None) -> dict:
    """Everything needed to reproduce a run, for the run_start entry."""
    import json

    from docagent import reference_rules as rr
    from docagent.extraction.llm import prompt_fingerprint
    from docagent.extraction.tokens import encoding_for

    fixture = ROOT / "tests" / "fixtures" / "token_calibration.json"
    calibrated = json.loads(fixture.read_text(encoding="utf-8"))["prompt_fingerprint"] if fixture.exists() else None
    current = prompt_fingerprint()
    manifest = {
        "spec_sha256": sha256_hex((ROOT / "docs" / "spec.md").read_bytes()),
        "prompt_fingerprint": current,
        "calibration_fingerprint": calibrated,
        "calibration_matches": calibrated == current,
        "token_encoding": encoding_for("gpt-5").name,
        "cap_usd": str(cap_usd),
        "pricing": {
            "models": {k: {"input_per_million": v.input_per_million, "output_per_million": v.output_per_million}
                       for k, v in MODEL_PRICES.items()},
            "pages": PAGE_PRICES, "retrieved": PRICES_RETRIEVED, "effective": PRICES_EFFECTIVE,
        },
        "deployments": {"tier1": settings.tier1_deployment, "tier2": settings.tier2_deployment,
                        "docintel": config.DOCINTEL_MODEL},
        "routing": {
            "confidence_threshold": config.CONFIDENCE_THRESHOLD,
            "po_critical_when_present": config.PO_CRITICAL_WHEN_PRESENT,
            "fallback_tier1_on_mask": config.FALLBACK_TIER1_ON_MASK,
            "very_low_confidence": config.VERY_LOW_CONFIDENCE,
            "critical_fields": list(config.CRITICAL_FIELDS),
            "aud_only_critical": list(config.AUD_ONLY_CRITICAL),
            "calls": {k: {"reasoning_effort": v.reasoning_effort, "max_completion_tokens": v.max_completion_tokens}
                      for k, v in settings.calls.items()},
            "safety_text": config.SAFETY_TEXT, "safety_image": config.SAFETY_IMAGE,
            "request_overhead_tokens": config.REQUEST_OVERHEAD_TOKENS,
            "image_tokens_estimate": config.IMAGE_TOKENS_ESTIMATE,
            "image_dpi": config.IMAGE_DPI, "image_detail": config.IMAGE_DETAIL,
            "docintel_pages": config.DOCINTEL_PAGES, "docintel_locale": config.DOCINTEL_LOCALE,
        },
        "matching": {
            "cent": rr.CENT, "amount_review_max": rr.AMOUNT_REVIEW_MAX, "gst_rate": rr.GST_RATE,
            "vendor_match_min": rr.VENDOR_MATCH_MIN, "vendor_review_min": rr.VENDOR_REVIEW_MIN,
            "date_review_max_days": rr.DATE_REVIEW_MAX_DAYS, "near_duplicate_max_days": rr.NEAR_DUPLICATE_MAX_DAYS,
            "cancelled_statuses": sorted(rr.CANCELLED_STATUSES),
        },
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "packages": _package_versions(),
        "git": _git_state(),
    }
    manifest.update(extra or {})
    return manifest
