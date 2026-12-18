"""Extraction routing, spec section 6.

DI -> Tier 1 -> validate -> (Tier 2 with page image -> validate) -> extracted or human_review.

Every network call goes through a provider (providers.py): live, recording or
replay. Routing variants for the evaluation are a RoutingPolicy, not a second
copy of this code.

The model never decides anything. It only normalises fields. Validation is
code: strict parsing, required fields, then internal_checks from
reference_rules, the same function the ground truth uses.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Callable

from pydantic import BaseModel, ValidationError

from docagent.extraction import config
from docagent.extraction.config import Settings, critical_fields
from docagent.extraction.docintel import DocIntel
from docagent.extraction.llm import (
    LLMCall, LLMClient, LLMHeader, LLMHeaderWithLines, build_messages, estimate_input_tokens, render_page_image,
    request_input_hash,
)
from docagent.extraction.providers import LiveProvider, LLMRequest, Provider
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


# -------------------------------------------------------- line repair provenance

# A maximal run of digits and separators that starts and ends with a digit.
_OCR_NUMBER = re.compile(r"\d(?:[\d.,']*\d)?")
# Money-like: ends in a separator and exactly two digits (163.60, 1,115.16, 1.115.16).
_MONEY_TAIL = re.compile(r"[.,]\d{2}$")
# OCR sometimes reads the decimal point as a colon ($7:61). A colon counts as the decimal
# separator only when a currency symbol or code sits directly before the number, so a
# time such as 14:30 is never money. Code before symbol in the alternation, so NZ$ and
# US$ are matched whole.
_CURRENCY_PREFIX = r"(?:AUD|USD|EUR|GBP|NZD|NZ\$|US\$|A\$|\$|\u20ac|\u00a3)"
_COLON_MONEY = re.compile(_CURRENCY_PREFIX + r"(\d(?:[\d.,']*\d)?):(\d{2})(?!\d)")
_CENTS = Decimal("0.01")

REPAIR_ACCEPTED = "accepted"  # every value found in the OCR text and the repaired output validated
REPAIR_REJECTED = "rejected"  # at least one value not in the OCR text, whole repair discarded
REPAIR_INVALID = "failed_validation"  # values found, but the repaired output still failed validation
REPAIR_NO_OUTPUT = "no_output"  # the tier2_lines call failed, nothing to check


def ocr_money_digits(text: str) -> set[str]:
    """Digit strings of the money-like tokens in the DI OCR text.

    Each token is reduced to its digits on its own, so a match can never
    straddle two numbers. 1.115.16 (an OCR misread of 1,115.16) becomes 111516.
    $7:61 (a colon read for the decimal point, right after a currency symbol)
    becomes 761. A bare 14:30 is not money.
    """
    text = text or ""
    tokens = {re.sub(r"\D", "", t) for t in _OCR_NUMBER.findall(text) if _MONEY_TAIL.search(t)}
    tokens |= {re.sub(r"\D", "", whole + cents) for whole, cents in _COLON_MONEY.findall(text)}
    return tokens


def _value_digits(raw: str) -> str | None:
    try:
        q = parse_money(raw).quantize(_CENTS, rounding=ROUND_HALF_UP)
    except (ValueError, InvalidOperation):
        return None
    return re.sub(r"\D", "", format(abs(q), "f"))


def unverified_line_values(parsed: LLMHeaderWithLines, ocr_text: str) -> tuple[list[str], int]:
    """Line amounts and unit prices that do not appear as a money token in the OCR text.

    Quantities are not checked. Returns (offending values, number of values checked).
    """
    tokens = ocr_money_digits(ocr_text)
    bad: list[str] = []
    checked = 0
    for i, li in enumerate(parsed.line_items):
        for name, raw in (("amount", li.amount), ("unit_price", li.unit_price)):
            if raw is None:
                continue
            checked += 1
            digits = _value_digits(raw)
            if digits is None or digits not in tokens:
                bad.append(f"line_items[{i}].{name}={raw}")
    return bad, checked


def _header_only(parsed: LLMHeaderWithLines) -> LLMHeader:
    return LLMHeader.model_validate({k: v for k, v in parsed.model_dump().items() if k != "line_items"})


# ------------------------------------------------------- best attempt (registry)

def _lenient(parse, raw) -> str | None:
    if raw is None:
        return None
    try:
        return parse(raw).isoformat() if parse is parse_date else str(parse(raw))
    except ValueError:
        return None


def best_attempt_from_tier1(h: LLMHeader) -> dict:
    """The fields the pending registry needs, from Tier 1's strings. Never an accepted output."""
    return {"source": "tier1", "vendor_name": h.vendor_name, "abn": re.sub(r"\s+", "", h.abn) if h.abn else None,
            "invoice_number": h.invoice_number, "total": _lenient(parse_money, h.total),
            "invoice_date": _lenient(parse_date, h.invoice_date), "currency": h.currency}


def best_attempt_from_di(di: DIExtraction) -> dict:
    f = di.fields

    def val(name: str):
        return f[name].value if name in f else None

    abn = val("abn")
    return {"source": "docintel", "vendor_name": val("vendor_name"),
            "abn": re.sub(r"\s+", "", str(abn)) if abn is not None else None,
            "invoice_number": val("invoice_number"), "total": _di_str(val("total")),
            "invoice_date": _di_str(val("invoice_date")), "currency": val("currency")}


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


# ------------------------------------------------------------------- policy

EVALUATION_SECOND_READ = "evaluation_second_read"


@dataclass(frozen=True)
class RoutingPolicy:
    """How a document is routed. Config, not code: every policy runs the same Extractor code.

    The default is the spec section 6 behaviour (routed): escalate on any
    internal check or parse failure, or when the lowest critical DI confidence
    is under 0.70, with po_number critical when DI returned one, and accept
    Tier 1 when Tier 2 is masked for confidence reasons only. The other values
    exist for the evaluation, see docagent.replay.POLICIES.
    """

    name: str = "routed"
    use_models: bool = True  # False: di_only, DI values go straight into the schema
    run_tier1: bool = True  # False: tier2_only
    escalate: bool = True  # False: tier1_only, never call Tier 2
    # INTERPRETATION (default since step 12e): when the cap masks Tier 2 and
    # Tier 1 passed validation with low DI confidence as the only escalation
    # reason, accept Tier 1 instead of sending the document to human review.
    fallback_tier1_on_mask: bool = config.FALLBACK_TIER1_ON_MASK
    # Collection only: make the Tier 2 call even when the policy would not
    # escalate, so it is on record for replay. The returned result stays the
    # routed one (Tier 1 accepted).
    always_tier2: bool = False
    confidence_threshold: float = config.CONFIDENCE_THRESHOLD
    critical_fields: tuple[str, ...] = config.CRITICAL_FIELDS
    # po_number counts as a critical field only when DI returned a PO value (default since step 12e).
    po_critical_when_present: bool = config.PO_CRITICAL_WHEN_PRESENT

    def critical_for(self, currency: str | None) -> tuple[str, ...]:
        """The policy's critical fields, minus ABN and GST for non-AUD invoices (spec 6)."""
        if currency and currency.strip().upper() != "AUD":
            return tuple(f for f in self.critical_fields if f not in config.AUD_ONLY_CRITICAL)
        return tuple(self.critical_fields)

    def to_dict(self) -> dict:
        return {"name": self.name, "use_models": self.use_models, "run_tier1": self.run_tier1,
                "escalate": self.escalate, "fallback_tier1_on_mask": self.fallback_tier1_on_mask,
                "always_tier2": self.always_tier2, "confidence_threshold": self.confidence_threshold,
                "critical_fields": list(self.critical_fields),
                "po_critical_when_present": self.po_critical_when_present}


DEFAULT_POLICY = RoutingPolicy()


def _di_str(value) -> str | None:
    if value is None:
        return None
    return value.isoformat() if hasattr(value, "isoformat") else str(value)


def di_header(di: DIExtraction) -> LLMHeader:
    """DI values in the LLM-facing string schema, so di_only runs the exact same validate()."""
    f = di.fields
    return LLMHeader(**{name: _di_str(f[name].value) if name in f else None for name in LLMHeader.model_fields})


def _confidence_only(reasons: list[str]) -> bool:
    return bool(reasons) and all(r.startswith("low_di_confidence:") for r in reasons)


# --------------------------------------------------------------------- routing

class Extractor:
    """Routing for one document at a time.

    Network access goes through self.provider only (docintel and llm_call).
    Pass docintel and llm for the live provider, or provider= for a recording
    or replay provider.
    """

    def __init__(
        self,
        docintel: DocIntel | None,
        llm: LLMClient | None,
        settings: Settings,
        before_call: BeforeCall | None = None,
        run: RunState | None = None,
        render_image: Callable[[bytes], str] = render_page_image,
        after_call: AfterCall | None = None,
        *,
        provider: Provider | None = None,
        policy: RoutingPolicy = DEFAULT_POLICY,
    ) -> None:
        if provider is None:
            if docintel is None or llm is None:
                raise ValueError("pass docintel and llm, or a provider")
            provider = LiveProvider(docintel, llm)
        self.provider = provider
        self.docintel = docintel
        self.llm = llm
        self.settings = settings
        self.policy = policy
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
             res: ExtractionResult, images: int = 0, reasons: list[str] | None = None) -> LLMCall | ExtractionResult:
        cs = self.settings.calls[kind]
        deployment = self.settings.deployment_for(kind)
        est = estimate_input_tokens(messages, schema)
        planned = PlannedCall(kind, deployment, est, cs.max_completion_tokens, images=images)
        stop = self._gate(planned, res)
        if stop is not None:
            return stop
        input_hash = request_input_hash(messages, schema)
        request = LLMRequest(res.doc_id, kind, deployment, messages, schema, cs.reasoning_effort,
                             cs.max_completion_tokens, est, input_hash, list(reasons or []))
        try:
            call = self.provider.llm_call(kind, request)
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

    @staticmethod
    def _review(res: ExtractionResult, ok: bool, v: Validation, note: str) -> ExtractionResult:
        res.status = HUMAN_REVIEW
        res.tier_used = 0
        if v.fields is not None:
            res.fields = v.fields.model_dump(mode="json")  # best attempt, for the reviewer
            res.internal_checks = [c.__dict__ for c in v.checks]
        res.reason_codes = Extractor._failure_codes(ok, v)
        res.escalation_reasons.append(note)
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
        p = self.policy

        # 1. Document Intelligence. A cached result is charged like a live one, so
        # cost and cap behaviour do not depend on what happens to be cached.
        planned = PlannedCall("docintel", config.DOCINTEL_MODEL, 0, 0, pages=1)
        stop = self._gate(planned, res)
        if stop is not None:
            return stop
        pdf_hash = sha256_hex(pdf_bytes)
        try:
            di, entry = self.provider.docintel(pdf_bytes, doc_id)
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
        res.best_attempt = best_attempt_from_di(di)  # replaced by Tier 1's fields once Tier 1 parses

        # di_only: no model calls. DI values go through the same validation.
        if not p.use_models:
            v0 = validate(di_header(di), di.line_items)
            self._set_lowest(res, di, v0.currency or di.fields["currency"].value)
            if v0.ok:
                return self._accept(res, v0, tier=0)
            return self._review(res, True, v0, f"di_only_failed:{';'.join(v0.problems())}")

        # tier2_only: no Tier 1, so no earlier attempt to report, and only DI decides on lines.
        if not p.run_tier1:
            self._set_lowest(res, di, di.fields["currency"].value)
            return self._tier2(res, di, pdf_bytes, reasons=[], want_lines=not di.line_items)

        # 2. Tier 1 always runs.
        t1 = self._llm("tier1", build_messages(di), LLMHeader, res)
        if isinstance(t1, ExtractionResult):
            return t1
        v1 = validate(t1.parsed if t1.ok else None, di.line_items)
        if t1.ok and t1.parsed is not None:
            res.best_attempt = best_attempt_from_tier1(t1.parsed)

        # 3 and 4. Decide whether to escalate.
        self._set_lowest(res, di, v1.currency or di.fields["currency"].value)
        lowest, lowest_field = res.min_critical_confidence, res.lowest_critical_field

        reasons: list[str] = []
        if not t1.ok:
            reasons.append(f"tier1_call_failed:{t1.failure}")
        else:
            reasons += v1.problems()
        if lowest < p.confidence_threshold:
            reasons.append(f"low_di_confidence:{lowest_field}={lowest:.2f}")

        if not p.escalate:  # tier1_only: low confidence alone is accepted, failures go to a person
            if t1.ok and v1.ok:
                return self._accept(res, v1, tier=1)
            res.escalation_reasons = reasons
            return self._review(res, t1.ok, v1, "tier1_only:no_escalation")

        want_lines = 4 in v1.failed_checks or "line_items" in v1.missing or not di.line_items
        if not reasons:
            if p.always_tier2:
                # Collection: a second read through the unchanged prompt builder. Tier 1 is still accepted.
                kind = "tier2_lines" if want_lines else "tier2"
                messages = build_messages(di, escalation_reasons=[EVALUATION_SECOND_READ],
                                          image_data_url=self.render_image(pdf_bytes), want_lines=want_lines)
                t2 = self._llm(kind, messages, LLMHeaderWithLines if want_lines else LLMHeader, res, images=1,
                               reasons=[EVALUATION_SECOND_READ])
                if isinstance(t2, ExtractionResult):
                    return t2  # the collection's run-level ceiling stopped the call
            return self._accept(res, v1, tier=1)
        res.escalation_reasons = reasons

        # 5. Tier 2 with the page image.
        fallback = v1 if (p.fallback_tier1_on_mask and t1.ok and v1.ok and _confidence_only(reasons)) else None
        return self._tier2(res, di, pdf_bytes, reasons, want_lines, fallback=fallback,
                           keep=v1 if t1.ok else None)

    def _tier2(self, res: ExtractionResult, di: DIExtraction, pdf_bytes: bytes, reasons: list[str],
               want_lines: bool, fallback: Validation | None = None,
               keep: Validation | None = None) -> ExtractionResult:
        """Tier 2 with the page image. Ask for lines only when check 4 failed or DI found none.

        keep is Tier 1's validation (Tier 1 header, DI lines). It is what the
        document falls back to when a tier2_lines repair is rejected.
        """
        kind = "tier2_lines" if want_lines else "tier2"
        schema = LLMHeaderWithLines if want_lines else LLMHeader
        messages = build_messages(di, escalation_reasons=reasons or None, image_data_url=self.render_image(pdf_bytes),
                                  want_lines=want_lines)
        t2 = self._llm(kind, messages, schema, res, images=1, reasons=reasons)
        if isinstance(t2, ExtractionResult):
            if fallback is not None and t2.reason_codes == ["budget_exhausted"]:
                res.escalation_reasons.append("tier2_masked:accepted_tier1")
                return self._accept(res, fallback, tier=1)
            return t2
        if want_lines and not (t2.ok and t2.parsed is not None):
            res.line_repair = {"kind": kind, "status": REPAIR_NO_OUTPUT, "checked": 0, "unverified": []}

        # Provenance: a line repair is only taken if every amount and unit price
        # it returned is printed on the page (a money token in the DI OCR text).
        # Otherwise the whole repair is discarded and the document keeps its DI
        # lines (and Tier 1 header), so check 4 still fails and a person decides.
        if want_lines and t2.ok and t2.parsed is not None:
            bad, checked = unverified_line_values(t2.parsed, di.content)
            res.line_repair = {"kind": kind, "status": REPAIR_REJECTED if bad else REPAIR_ACCEPTED,
                               "checked": checked, "unverified": bad}
            if bad:
                kept = keep if keep is not None else validate(_header_only(t2.parsed), di.line_items)
                return self._review(res, True, kept,
                                    f"tier2_lines_rejected:not in the OCR text: {', '.join(bad)}")

        # 7. Tier 2 replaces Tier 1, no merge.
        v2 = validate(t2.parsed if t2.ok else None, None if want_lines else di.line_items)

        # 6. Accept if Tier 2 validates, even when DI confidence was low.
        if t2.ok and v2.ok:
            return self._accept(res, v2, tier=2)
        if res.line_repair is not None and res.line_repair["status"] == REPAIR_ACCEPTED:
            res.line_repair["status"] = REPAIR_INVALID
        return self._review(res, t2.ok, v2, f"tier2_failed:{';'.join(v2.problems()) if t2.ok else t2.failure}")

    def _set_lowest(self, res: ExtractionResult, di: DIExtraction, currency: str | None) -> None:
        cur = currency or "AUD"
        fields = self.policy.critical_for(cur)
        po = di.fields.get("po_number")
        if self.policy.po_critical_when_present and po is not None and po.value is not None:
            fields = (*fields, "po_number")
        res.lowest_critical_field, res.min_critical_confidence = self._lowest_critical(di, cur, fields)

    @staticmethod
    def _failure_codes(ok: bool, v: Validation) -> list[str]:
        codes = set()
        if not ok or v.parse_errors:
            # INTERPRETATION: no usable or parseable model output means the read
            # itself is not trustworthy, which is low_confidence in spec 7.
            codes.add("low_confidence")
        if v.missing:
            codes.add("missing_required_field")
        if v.failed_checks:
            codes.add("internal_check_failed")
        return sorted(codes)

    @staticmethod
    def _lowest_critical(di: DIExtraction, currency: str,
                         fields: tuple[str, ...] | None = None) -> tuple[str, float]:
        """Lowest DI confidence across critical fields. A field DI did not return counts as 0.0."""
        names = fields if fields is not None else critical_fields(currency)
        scores = [(di.fields[f].confidence if di.fields[f].value is not None else 0.0, f) for f in names]
        if not scores:
            return "", 1.0
        conf, name = min(scores)
        return name, conf
