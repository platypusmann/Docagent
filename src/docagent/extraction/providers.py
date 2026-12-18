"""The only code in extraction that touches the network sits behind this interface.

    docintel(pdf_bytes, doc_id) -> (DIExtraction, TraceEntry)
    llm_call(kind, request)     -> LLMCall

LiveProvider talks to Azure through the existing DocIntel (cache and throttle)
and LLMClient. RecordingProvider wraps another provider and keeps everything it
saw, per document. ReplayProvider answers from a recording with no network.
Routing, validation, the cost guard hooks, escalation reasons and result
building all stay in pipeline.Extractor, the same code for every provider.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any, Protocol

from pydantic import BaseModel, ValidationError

from docagent.extraction.llm import LLMCall, LLMHeader, LLMHeaderWithLines, request_text
from docagent.extraction.models import DIExtraction, DIField, TraceEntry, to_jsonable
from docagent.hashing import hash_obj, sha256_hex
from docagent.schema import LineItem

SCHEMAS: dict[str, type[BaseModel]] = {"LLMHeader": LLMHeader, "LLMHeaderWithLines": LLMHeaderWithLines}


@dataclass
class LLMRequest:
    """One model request as the pipeline built it."""

    doc_id: str
    kind: str  # tier1, tier2, tier2_lines
    deployment: str
    messages: list[dict]
    schema: type[BaseModel]
    reasoning_effort: str
    max_completion_tokens: int
    est_input_tokens: int
    input_hash: str  # includes the image hash, for the audit log
    reasons: list[str] = field(default_factory=list)  # escalation reasons passed into the prompt


class Provider(Protocol):
    def docintel(self, pdf_bytes: bytes, doc_id: str) -> tuple[DIExtraction, TraceEntry]: ...

    def llm_call(self, kind: str, request: LLMRequest) -> LLMCall: ...


def request_text_hash(messages: list[dict], schema: type[BaseModel]) -> str:
    """SHA-256 of every text string in the request and the image count, not the image bytes.

    Replay compares this, so it does not need to render page images to know
    whether it is answering exactly the request that was recorded.
    """
    texts, images = request_text(messages, schema)
    return hash_obj({"text": texts, "images": images})


class LiveProvider:
    def __init__(self, docintel: Any, llm: Any) -> None:
        self.di = docintel
        self.llm = llm

    def docintel(self, pdf_bytes: bytes, doc_id: str) -> tuple[DIExtraction, TraceEntry]:
        return self.di.analyze(pdf_bytes)

    def llm_call(self, kind: str, request: LLMRequest) -> LLMCall:
        return self.llm.call(request.deployment, request.messages, request.schema, request.reasoning_effort,
                             request.max_completion_tokens)


# ------------------------------------------------------------ serialisation

def _typed(value: Any) -> dict:
    if value is None:
        return {"t": "null", "v": None}
    if isinstance(value, Decimal):
        return {"t": "decimal", "v": str(value)}
    if isinstance(value, date):
        return {"t": "date", "v": value.isoformat()}
    return {"t": "str", "v": str(value)}


def _untyped(d: dict) -> Any:
    t, v = d["t"], d["v"]
    if t == "null":
        return None
    if t == "decimal":
        return Decimal(v)
    if t == "date":
        return date.fromisoformat(v)
    return v


def di_to_record(di: DIExtraction, entry: TraceEntry) -> dict:
    """The mapped DI result in full, with value types kept so it restores exactly."""
    return {
        "fields": {k: {"value": _typed(f.value), "confidence": f.confidence, "content": f.content}
                   for k, f in di.fields.items()},
        "line_items": [li.model_dump(mode="json") for li in di.line_items],
        "content": di.content,
        "raw_field_names": di.raw_field_names,
        "dropped_lines": di.dropped_lines,
        "trace": to_jsonable(entry),
    }


def di_from_record(r: dict) -> tuple[DIExtraction, TraceEntry]:
    di = DIExtraction(
        fields={k: DIField(_untyped(f["value"]), f["confidence"], f["content"]) for k, f in r["fields"].items()},
        line_items=[LineItem.model_validate(li) for li in r["line_items"]],
        content=r["content"],
        raw_field_names=list(r["raw_field_names"]),
        dropped_lines=r["dropped_lines"],
    )
    return di, TraceEntry(**r["trace"])


def call_to_record(request: LLMRequest, call: LLMCall) -> dict:
    return {
        "kind": request.kind,
        "deployment": request.deployment,
        "schema": request.schema.__name__,
        "reasoning_effort": request.reasoning_effort,
        "max_completion_tokens": request.max_completion_tokens,
        "request_hash": request.input_hash,
        "text_hash": request_text_hash(request.messages, request.schema),
        "est_input_tokens": request.est_input_tokens,
        "reasons": list(request.reasons),
        "ok": call.ok,
        "failure": call.failure,
        "parsed": call.parsed.model_dump() if call.parsed is not None else None,
        "raw_content": call.raw_content,
        "finish_reason": call.finish_reason,
        "usage": {"input": call.input_tokens, "output": call.output_tokens, "reasoning": call.reasoning_tokens,
                  "usage_known": call.usage_known},
        "latency_s": call.latency_s,
        "detail": call.detail,
    }


def _parse_as(schema: type[BaseModel], rec: dict) -> tuple[BaseModel | None, str]:
    """Rebuild the parsed output under the schema the replayed request asked for."""
    if rec["parsed"] is None:
        return None, ""
    data = dict(rec["parsed"])
    note = ""
    if schema is LLMHeader and "line_items" in data:
        data.pop("line_items")  # a plain tier2 call would not have returned lines
        note = "lines dropped"
    try:
        return schema.model_validate(data), note
    except ValidationError:
        return None, "recorded output does not fit the requested schema"


def call_from_record(rec: dict, schema: type[BaseModel]) -> tuple[LLMCall, str]:
    u = rec["usage"]
    parsed, note = _parse_as(schema, rec)
    ok, failure, detail = rec["ok"], rec["failure"], rec["detail"]
    if ok and parsed is None:
        ok, failure, detail = False, "parse", note
    call = LLMCall(ok, failure, parsed if ok else None, rec["finish_reason"], u["input"], u["output"], u["reasoning"],
                   rec["latency_s"], rec["raw_content"], detail, u["usage_known"])
    return call, note


# ---------------------------------------------------------------- recording

class RecordingProvider:
    """Passes calls to an inner provider and keeps what it saw, keyed by doc_id."""

    def __init__(self, inner: Provider) -> None:
        self.inner = inner
        self.records: dict[str, dict] = {}

    def _rec(self, doc_id: str) -> dict:
        return self.records.setdefault(doc_id, {"doc_id": doc_id, "pdf_sha256": None, "di": None, "calls": []})

    def docintel(self, pdf_bytes: bytes, doc_id: str) -> tuple[DIExtraction, TraceEntry]:
        di, entry = self.inner.docintel(pdf_bytes, doc_id)
        r = self._rec(doc_id)
        r["pdf_sha256"] = sha256_hex(pdf_bytes)
        r["di"] = di_to_record(di, entry)
        return di, entry

    def llm_call(self, kind: str, request: LLMRequest) -> LLMCall:
        call = self.inner.llm_call(kind, request)
        self._rec(request.doc_id)["calls"].append(call_to_record(request, call))
        return call

    def pop(self, doc_id: str) -> dict | None:
        return self.records.pop(doc_id, None)


# ------------------------------------------------------------------ replay

class ReplayError(RuntimeError):
    pass


TIER2_KINDS = ("tier2", "tier2_lines")


class ReplayProvider:
    """Answers from recorded documents. No network.

    Tier 1 is looked up by kind. Tier 2 is the single Tier 2 call recorded for
    the document, whichever of tier2 or tier2_lines it was. Every answer is
    tagged in self.fidelity as exact (same request text as recorded) or approx
    (different reason text or kind, see docs/evaluation.md).
    """

    def __init__(self, records: dict[str, dict], check_pdf: bool = True) -> None:
        self.records = records
        self.check_pdf = check_pdf
        self.fidelity: list[dict] = []

    def _doc(self, doc_id: str) -> dict:
        try:
            return self.records[doc_id]
        except KeyError:
            raise ReplayError(f"{doc_id} is not in the recording") from None

    def docintel(self, pdf_bytes: bytes, doc_id: str) -> tuple[DIExtraction, TraceEntry]:
        rec = self._doc(doc_id)
        if self.check_pdf and rec["pdf_sha256"] != sha256_hex(pdf_bytes):
            raise ReplayError(f"{doc_id}: PDF bytes differ from the recorded PDF")
        if rec["di"] is None:
            raise ReplayError(f"{doc_id}: no Document Intelligence result recorded")
        return di_from_record(rec["di"])

    def llm_call(self, kind: str, request: LLMRequest) -> LLMCall:
        rec = self._doc(request.doc_id)
        want = TIER2_KINDS if kind in TIER2_KINDS else (kind,)
        found = [c for c in rec["calls"] if c["kind"] in want]
        if not found:
            raise ReplayError(f"{request.doc_id}: no recorded {kind} call")
        c = found[-1]
        call, note = call_from_record(c, request.schema)
        length_at_cap = call.usage_known and call.output_tokens > request.max_completion_tokens
        if length_at_cap:
            # The recorded answer came from a request with a higher output cap (a tier2_lines
            # answer served to a plain tier2 request). Live, the API would have stopped at this
            # request's cap: a length failure billed at the cap, with no usable output.
            cap = request.max_completion_tokens
            call = LLMCall(False, "length", None, "length", call.input_tokens, cap, min(call.reasoning_tokens, cap),
                           call.latency_s, None,
                           f"replay: recorded answer used {call.output_tokens} output tokens, this request stops at {cap}",
                           True)
            note = (note + "; " if note else "") + "length failure at the replayed cap"
        exact_text = c["text_hash"] == request_text_hash(request.messages, request.schema)
        self.fidelity.append({
            "doc_id": request.doc_id, "kind": kind, "recorded_kind": c["kind"],
            "exact": exact_text and c["kind"] == kind and not note,
            "same_text": exact_text, "note": note, "length_at_cap": length_at_cap,
            "est_input_tokens": request.est_input_tokens, "recorded_est_input_tokens": c["est_input_tokens"],
            "actual_input_tokens": call.input_tokens,
        })
        return call


def dumps_record(rec: dict) -> str:
    # Insertion order, never sort_keys: DI field order feeds the prompt text, so a
    # reordered record would rebuild a different request on replay.
    return json.dumps(rec, ensure_ascii=True, default=str)
