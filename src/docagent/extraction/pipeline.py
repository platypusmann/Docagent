"""Extraction routing, spec section 6.

DI -> Tier 1 -> validate -> (Tier 2 with page image -> validate) -> extracted or human_review.

The model never decides anything. It only normalises fields. Validation is
code: strict parsing, required fields, then internal_checks from
reference_rules, the same function the ground truth uses.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Callable

from pydantic import BaseModel, ValidationError

from docagent.extraction import config
from docagent.extraction.config import Settings, critical_fields
from docagent.extraction.docintel import DocIntel
from docagent.extraction.llm import (
    LLMCall, LLMClient, LLMHeader, LLMHeaderWithLines, build_messages, estimate_input_tokens, render_page_image,
    request_input_hash,
)
from docagent.hashing import sha256_hex
from docagent.extraction.models import (
    ABORTED, EXTRACTED, HUMAN_REVIEW, CallUsage, DIExtraction, ExtractionResult, PlannedCall, RunState,
    TraceEntry,
)
from docagent.reference_rules import CheckResult, internal_checks
from docagent.schema import InvoiceFields, LineItem

BeforeCall = Callable[[PlannedCall], bool]
AfterCall = Callable[[PlannedCall, CallUsage], object]

_MONEY = re.compile(r"^-?\d+(\.\d+)?$")
_ISO_CURRENCY = re.compile(r"^[A-Z]{3}$")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def allow_all(_: PlannedCall) -> bool:
    return True


def ignore_usage(_: PlannedCall, __: CallUsage) -> None:
    return None


# ------------------------------------------------------------------ validation

def parse_money(s: str) -> Decimal:
    t = s.strip().replace(",", "")
    if not _MONEY.match(t):
        raise ValueError(f"not a plain amount: {s!r}")
    return Decimal(t)


def parse_date(s: str) -> date:
    t = s.strip()
    if not _DATE.match(t):
        raise ValueError(f"not YYYY-MM-DD: {s!r}")
    return date.fromisoformat(t)


@dataclass
class Validation:
    fields: InvoiceFields | None = None
    currency: str | None = None
    parse_errors: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    checks: list[CheckResult] = field(default_factory=list)

    @property
    def failed_checks(self) -> list[int]:
        return [c.number for c in self.checks if not c.passed]

    @property
    def ok(self) -> bool:
        return self.fields is not None and not self.failed_checks

    def problems(self) -> list[str]:
        out = [f"parse_error:{e}" for e in self.parse_errors]
        out += [f"missing:{m}" for m in self.missing]
        out += [f"internal_check_{c.number}_failed:{c.name}" for c in self.checks if not c.passed]
        return out


def validate(parsed: BaseModel | None, line_items: list[LineItem] | None) -> Validation:
    """Strict conversion of LLM strings into InvoiceFields, then the 6 internal checks."""
    v = Validation()
    if parsed is None:
        v.parse_errors.append("no usable output")
        return v
    h: LLMHeader = parsed  # type: ignore[assignment]

    def money(name: str) -> Decimal | None:
        raw = getattr(h, name)
        if raw is None:
            return None
        try:
            return parse_money(raw)
        except ValueError as e:
            v.parse_errors.append(f"{name}: {e}")
            return None

    def day(name: str) -> date | None:
        raw = getattr(h, name)
        if raw is None:
            return None
        try:
            return parse_date(raw)
        except ValueError as e:
            v.parse_errors.append(f"{name}: {e}")
            return None

    currency = h.currency.strip().upper() if h.currency else None
    if currency is not None and not _ISO_CURRENCY.match(currency):
        v.parse_errors.append(f"currency: not an ISO code: {h.currency!r}")
        currency = None
    v.currency = currency
    aud = currency == "AUD"

    subtotal, gst, total = money("subtotal"), money("gst"), money("total")
    invoice_date, due_date = day("invoice_date"), day("due_date")
    abn = re.sub(r"\s+", "", h.abn) if h.abn else None
    if gst is None and currency is not None and not aud:
        # INTERPRETATION: foreign invoices carry no GST line, so GST is 0 (spec 8).
        gst = Decimal("0")

    if isinstance(parsed, LLMHeaderWithLines):
        lines = []
        for i, li in enumerate(parsed.line_items):
            try:
                lines.append(LineItem(
                    description=li.description,
                    quantity=parse_money(li.quantity) if li.quantity is not None else None,
                    unit_price=parse_money(li.unit_price) if li.unit_price is not None else None,
                    amount=parse_money(li.amount),
                ))
            except ValueError as e:
                v.parse_errors.append(f"line_items[{i}]: {e}")
        line_items = lines

    required = {
        "vendor_name": h.vendor_name, "invoice_number": h.invoice_number, "invoice_date": invoice_date,
        "currency": currency, "gst": gst, "total": total,
    }
    if aud:
        required["abn"] = abn  # spec 1: required when currency is AUD
    v.missing = [k for k, val in required.items() if val is None or (isinstance(val, str) and not val.strip())]
    if not line_items:
        v.missing.append("line_items")  # spec 1: at least one line

    if v.parse_errors or v.missing:
        return v
    try:
        v.fields = InvoiceFields(
            vendor_name=h.vendor_name, abn=abn, invoice_number=h.invoice_number, invoice_date=invoice_date,
            due_date=due_date, currency=currency, subtotal=subtotal, gst=gst, total=total,
            po_number=h.po_number or None, line_items=line_items,
        )
    except ValidationError as e:
        v.parse_errors.append(f"schema: {e.errors()[0]['msg']}")
        return v
    v.checks = internal_checks(v.fields)
    return v


def _call_output(call: LLMCall) -> dict:
    """What a model call produced, for the audit log."""
    content = call.parsed.model_dump() if call.parsed is not None else call.raw_content
    return {"outcome": call.failure or "ok", "finish_reason": call.finish_reason, "content": content,
            "detail": call.detail, "latency_s": call.latency_s,
            "tokens": {"input": call.input_tokens, "output": call.output_tokens, "reasoning": call.reasoning_tokens}}


def _di_output(di: DIExtraction, entry: TraceEntry) -> dict:
    """What Document Intelligence produced, for the audit log. The raw result stays in the cache file."""
    return {
        "cached": entry.cached,
        "cache_file": entry.detail,
        "latency_s": entry.latency_s,
        "fields": {k: (f.value.isoformat() if hasattr(f.value, "isoformat") else
                       (None if f.value is None else str(f.value))) for k, f in di.fields.items()},
        "line_items": [li.model_dump(mode="json") for li in di.line_items],
        "dropped_lines": di.dropped_lines,
        "text_chars": len(di.content),
        "raw_field_names": di.raw_field_names,
    }


# --------------------------------------------------------------------- routing

class Extractor:
    def __init__(
        self,
        docintel: DocIntel,
        llm: LLMClient,
        settings: Settings,
        before_call: BeforeCall | None = None,
        run: RunState | None = None,
        render_image: Callable[[bytes], str] = render_page_image,
        after_call: AfterCall | None = None,
    ) -> None:
        self.docintel = docintel
        self.llm = llm
        self.settings = settings
        self.before_call = before_call or allow_all
        self.after_call = after_call or ignore_usage
        self.run = run or RunState()
        self.render_image = render_image
        # Hooks for the extract() call in progress. A per-document guard passes
        # its own, while the clients, DI cache and throttle live for the whole run.
        self._before: BeforeCall = self.before_call
        self._after: AfterCall = self.after_call

    # Returns a finished result if the call may not go ahead, else None.
    def _gate(self, planned: PlannedCall, res: ExtractionResult) -> ExtractionResult | None:
        if not self.run.fits(planned):
            res.status = ABORTED
            res.reason_codes = []
            res.escalation_reasons.append(f"run_limit: {self.run.aborted}")
            res.trace.append(TraceEntry(planned.kind, planned.deployment, est_input_tokens=planned.est_input_tokens,
                                        outcome="blocked", detail="run limit"))
            return res
        if not self._before(planned):
            res.status = HUMAN_REVIEW
            res.reason_codes = ["budget_exhausted"]
            res.trace.append(TraceEntry(planned.kind, planned.deployment, est_input_tokens=planned.est_input_tokens,
                                        outcome="blocked", detail="before_call returned False"))
            return res
        return None

    def _llm(self, kind: str, messages: list[dict], schema: type[BaseModel],
             res: ExtractionResult, images: int = 0) -> LLMCall | ExtractionResult:
        cs = self.settings.calls[kind]
        deployment = self.settings.deployment_for(kind)
        est = estimate_input_tokens(messages, schema)
        planned = PlannedCall(kind, deployment, est, cs.max_completion_tokens, images=images)
        stop = self._gate(planned, res)
        if stop is not None:
            return stop
        input_hash = request_input_hash(messages, schema)
        try:
            call = self.llm.call(deployment, messages, schema, cs.reasoning_effort, cs.max_completion_tokens)
        except Exception as e:
            # Not an API error the client could report: the request may still have been billed.
            self._after(planned, CallUsage(usage_known=False, outcome="exception", input_hash=input_hash,
                                           output={"error": type(e).__name__}))
            raise
        self.run.charge(call.input_tokens + call.output_tokens)
        # Every call that went out is reported, failed or not, so the guard charges it.
        self._after(planned, CallUsage(call.input_tokens, call.output_tokens, call.reasoning_tokens,
                                       usage_known=call.usage_known, outcome=call.failure or "ok",
                                       input_hash=input_hash, output=_call_output(call)))
        res.trace.append(TraceEntry(
            kind, deployment, call.latency_s, est, call.input_tokens, call.output_tokens, call.reasoning_tokens,
            call.finish_reason, outcome=call.failure or "ok", detail=call.detail,
        ))
        return call

    @staticmethod
    def _accept(res: ExtractionResult, v: Validation, tier: int) -> ExtractionResult:
        res.status = EXTRACTED
        res.tier_used = tier
        res.fields = v.fields.model_dump(mode="json")
        res.internal_checks = [c.__dict__ for c in v.checks]
        res.reason_codes = []
        return res

    def extract(self, pdf_bytes: bytes, doc_id: str = "", *, before_call: BeforeCall | None = None,
                after_call: AfterCall | None = None) -> ExtractionResult:
        """Run one document. before_call and after_call override the instance hooks for this call only."""
        self._before = before_call or self.before_call
        self._after = after_call or self.after_call
        try:
            return self._extract(pdf_bytes, doc_id)
        finally:
            self._before, self._after = self.before_call, self.after_call

    def _extract(self, pdf_bytes: bytes, doc_id: str) -> ExtractionResult:
        res = ExtractionResult(doc_id=doc_id)

        # 1. Document Intelligence. A cached result is charged like a live one, so
        # cost and cap behaviour do not depend on what happens to be cached.
        planned = PlannedCall("docintel", config.DOCINTEL_MODEL, 0, 0, pages=1)
        stop = self._gate(planned, res)
        if stop is not None:
            return stop
        pdf_hash = sha256_hex(pdf_bytes)
        try:
            di, entry = self.docintel.analyze(pdf_bytes)
        except Exception as e:
            # The request may have been billed. Charge it before the error propagates.
            self._after(planned, CallUsage(pages=1, usage_known=False, outcome="api_error", input_hash=pdf_hash,
                                           output={"error": type(e).__name__}))
            raise
        self._after(planned, CallUsage(pages=1, from_cache=entry.cached, input_hash=pdf_hash,
                                       output=_di_output(di, entry),
                                       confidence={k: round(f.confidence, 3) for k, f in di.fields.items()}))
        res.trace.append(entry)
        res.di_confidence = {k: round(f.confidence, 3) for k, f in di.fields.items()}

        # 2. Tier 1 always runs.
        t1 = self._llm("tier1", build_messages(di), LLMHeader, res)
        if isinstance(t1, ExtractionResult):
            return t1
        v1 = validate(t1.parsed if t1.ok else None, di.line_items)

        # 3 and 4. Decide whether to escalate.
        currency = v1.currency or di.fields["currency"].value or "AUD"
        lowest_field, lowest = self._lowest_critical(di, currency)
        res.min_critical_confidence, res.lowest_critical_field = lowest, lowest_field

        reasons: list[str] = []
        if not t1.ok:
            reasons.append(f"tier1_call_failed:{t1.failure}")
        else:
            reasons += v1.problems()
        if lowest < config.CONFIDENCE_THRESHOLD:
            reasons.append(f"low_di_confidence:{lowest_field}={lowest:.2f}")
        if not reasons:
            return self._accept(res, v1, tier=1)
        res.escalation_reasons = reasons

        # 5. Tier 2 with the page image. Ask for lines only when check 4 failed or DI found none.
        want_lines = 4 in v1.failed_checks or "line_items" in v1.missing or not di.line_items
        kind = "tier2_lines" if want_lines else "tier2"
        schema = LLMHeaderWithLines if want_lines else LLMHeader
        messages = build_messages(di, escalation_reasons=reasons, image_data_url=self.render_image(pdf_bytes),
                                  want_lines=want_lines)
        t2 = self._llm(kind, messages, schema, res, images=1)
        if isinstance(t2, ExtractionResult):
            return t2
        # 7. Tier 2 replaces Tier 1, no merge.
        v2 = validate(t2.parsed if t2.ok else None, None if want_lines else di.line_items)

        # 6. Accept if Tier 2 validates, even when DI confidence was low.
        if t2.ok and v2.ok:
            return self._accept(res, v2, tier=2)

        res.status = HUMAN_REVIEW
        res.tier_used = 0
        if v2.fields is not None:
            res.fields = v2.fields.model_dump(mode="json")  # best attempt, for the reviewer
            res.internal_checks = [c.__dict__ for c in v2.checks]
        res.reason_codes = self._failure_codes(t2, v2)
        res.escalation_reasons.append(f"tier2_failed:{';'.join(v2.problems()) if t2.ok else t2.failure}")
        return res

    @staticmethod
    def _failure_codes(call: LLMCall, v: Validation) -> list[str]:
        codes = set()
        if not call.ok or v.parse_errors:
            # INTERPRETATION: no usable or parseable Tier 2 output means the read
            # itself is not trustworthy, which is low_confidence in spec 7.
            codes.add("low_confidence")
        if v.missing:
            codes.add("missing_required_field")
        if v.failed_checks:
            codes.add("internal_check_failed")
        return sorted(codes)

    @staticmethod
    def _lowest_critical(di: DIExtraction, currency: str) -> tuple[str, float]:
        """Lowest DI confidence across critical fields. A field DI did not return counts as 0.0."""
        scores = [(di.fields[f].confidence if di.fields[f].value is not None else 0.0, f)
                  for f in critical_fields(currency)]
        conf, name = min(scores)
        return name, conf
