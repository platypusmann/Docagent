"""LLM normalisation with strict structured outputs.

The LLM-facing schema is deliberately separate from InvoiceFields. Every money
value is a string and every date an ISO string, and conversion to Decimal and
date happens in code. Validation runs in Pydantic strict mode, so a number or a
nested object where a string belongs is a failed parse. That closes the smoke
test gap where gpt-5-mini returned the total as a string and gpt-5 nested it as
an object.
"""

from __future__ import annotations

import base64
import io
import json
import time
from dataclasses import dataclass
from typing import Any, Callable

import openai
from openai.lib._parsing._completions import type_to_response_format_param
from pydantic import BaseModel, ConfigDict, ValidationError

from docagent.extraction import config
from docagent.extraction.models import DIExtraction

# ------------------------------------------------------------ LLM-facing schema


class LLMHeader(BaseModel):
    """What the model returns. Strings only, null when not on the page."""

    model_config = ConfigDict(strict=True, extra="forbid")

    vendor_name: str | None
    abn: str | None
    invoice_number: str | None
    invoice_date: str | None
    due_date: str | None
    currency: str | None
    subtotal: str | None
    gst: str | None
    total: str | None
    po_number: str | None


class LLMLine(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    description: str
    quantity: str | None
    unit_price: str | None
    amount: str


class LLMHeaderWithLines(LLMHeader):
    line_items: list[LLMLine]


def response_format(schema: type[BaseModel]) -> dict:
    # Same strict json_schema that client.chat.completions.parse() would send.
    return type_to_response_format_param(schema)


# ----------------------------------------------------------------------- prompt

SYSTEM_PROMPT = """You normalise invoice fields that Document Intelligence (DI) has already read.

You receive DI's header fields with their confidence scores and the full DI text of the page. Return the fields in the given JSON schema.

Rules:
- Never guess. If a value is not on the page, return null. Do not compute a missing value from other values.
- Use the DI value when it agrees with the page text. When DI is wrong or low confidence, use what the page text (or image, if given) actually shows.
- Dates: the invoices are Australian style, day first. 03/04/2026 is 3 April 2026. Return dates as YYYY-MM-DD.
- Money: digits and a decimal point only, no currency symbols, no thousands separators, for example 1234.50. Keep the sign if negative.
- abn: the supplier's ABN, digits only, no spaces. Not the customer's. Null if the supplier has no ABN.
- invoice_number: exactly as printed, keep hyphens, slashes, dots and spaces.
- currency: ISO 4217 code. Use a code printed on the page or the code DI detected. A bare $ on an invoice with an Australian ABN is AUD.
- gst: the GST or tax amount as printed. Null if no tax line is printed.
- po_number: the purchase order or order reference as printed, null if none.
- vendor_name: the supplier's name as printed, not the customer's.
"""

LINES_INSTRUCTION = (
    "Also return every line item in the table: description, quantity and unit price as printed "
    "(null if blank), and the line amount excluding GST. Money and quantities as plain digit strings."
)


def _di_header_payload(di: DIExtraction) -> dict:
    out = {}
    for name, f in di.fields.items():
        value = f.value.isoformat() if hasattr(f.value, "isoformat") else (None if f.value is None else str(f.value))
        out[name] = {"value": value, "as_printed": f.content, "confidence": round(f.confidence, 3)}
    return out


def build_messages(
    di: DIExtraction,
    *,
    escalation_reasons: list[str] | None = None,
    image_data_url: str | None = None,
    want_lines: bool = False,
) -> list[dict]:
    parts = [
        "DI header fields (value, as printed, confidence):",
        json.dumps(_di_header_payload(di), indent=1),
        "",
        "DI text of the page:",
        di.content,
    ]
    if escalation_reasons:
        parts += ["", "An earlier attempt failed validation for these reasons. Check these fields carefully against the page:",
                  *[f"- {r}" for r in escalation_reasons]]
    if want_lines:
        parts += ["", LINES_INSTRUCTION]
    text = "\n".join(parts)

    if image_data_url:
        content: Any = [
            {"type": "text", "text": text},
            {"type": "image_url", "image_url": {"url": image_data_url, "detail": config.IMAGE_DETAIL}},
        ]
    else:
        content = text
    return [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": content}]


def prompt_fingerprint() -> str:
    """Hash of every fixed part of a request (prompts and schemas). If it changes, recalibrate the token estimate."""
    import hashlib

    parts = [SYSTEM_PROMPT, LINES_INSTRUCTION, json.dumps(response_format(LLMHeader)),
             json.dumps(response_format(LLMHeaderWithLines))]
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()


def request_text(messages: list[dict], schema: type[BaseModel]) -> tuple[list[str], int]:
    """Every text string the request carries, and the number of images.

    The text is the system and user message text plus the response_format JSON
    exactly as it is sent. Image parts are counted, not tokenised: their tokens
    come from IMAGE_TOKENS_ESTIMATE.
    """
    texts = [json.dumps(response_format(schema))]
    images = 0
    for m in messages:
        c = m["content"]
        if isinstance(c, str):
            texts.append(c)
        else:
            for part in c:
                if part["type"] == "text":
                    texts.append(part["text"])
                else:
                    images += 1
    return texts, images


def request_input_hash(messages: list[dict], schema: type[BaseModel]) -> str:
    """SHA-256 of the exact request: every text string plus the SHA-256 of each image."""
    from docagent.hashing import hash_obj, sha256_hex

    texts, _ = request_text(messages, schema)
    images = [sha256_hex(part["image_url"]["url"]) for m in messages if not isinstance(m["content"], str)
              for part in m["content"] if part["type"] == "image_url"]
    return hash_obj({"text": texts, "images": images})


def count_request_text_tokens(messages: list[dict], schema: type[BaseModel]) -> tuple[int, int]:
    """(tiktoken count of the request text, number of images)."""
    from docagent.extraction.tokens import count_tokens

    texts, images = request_text(messages, schema)
    return sum(count_tokens(t) for t in texts), images


def estimate_input_tokens(messages: list[dict], schema: type[BaseModel]) -> int:
    """Tokenizer count of the real request text, plus fixed request overhead, plus a constant per image.

    Computed from the messages about to be sent, immediately before each call.
    """
    text_tokens, images = count_request_text_tokens(messages, schema)
    return max(0, text_tokens + config.REQUEST_OVERHEAD_TOKENS) + images * config.IMAGE_TOKENS_ESTIMATE


def render_page_image(pdf_bytes: bytes) -> str:
    """First page as a JPEG data URL at config.IMAGE_DPI."""
    import pypdfium2 as pdfium

    pdf = pdfium.PdfDocument(pdf_bytes)
    try:
        page = pdf[0]
        img = page.render(scale=config.IMAGE_DPI / 72).to_pil().convert("RGB")
        page.close()
    finally:
        pdf.close()
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=config.IMAGE_JPEG_QUALITY)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


# ------------------------------------------------------------------------ calls


@dataclass
class LLMCall:
    ok: bool
    failure: str | None  # length, empty, refusal, content_filter, parse, api_error
    parsed: BaseModel | None
    finish_reason: str | None
    input_tokens: int
    output_tokens: int
    reasoning_tokens: int
    latency_s: float
    raw_content: str | None
    detail: str = ""
    usage_known: bool = True  # False when the request may have been billed but no usage came back


class LLMClient:
    """Thin wrapper over an OpenAI client pointed at the Azure v1 endpoint."""

    def __init__(self, client: Any, clock: Callable[[], float] = time.monotonic) -> None:
        self.client = client
        self.clock = clock

    def call(self, deployment: str, messages: list[dict], schema: type[BaseModel],
             reasoning_effort: str, max_completion_tokens: int) -> LLMCall:
        start = self.clock()
        try:
            completion = self.client.chat.completions.create(
                model=deployment,
                messages=messages,
                response_format=response_format(schema),
                reasoning_effort=reasoning_effort,
                max_completion_tokens=max_completion_tokens,
            )
        except openai.APIError as e:
            # No usage came back. The request may still have been billed, so
            # the cost guard charges this call at its worst case.
            return LLMCall(False, "api_error", None, None, 0, 0, 0, round(self.clock() - start, 3), None,
                           detail=f"{type(e).__name__}: {str(e)[:300]}", usage_known=False)
        latency = round(self.clock() - start, 3)

        usage = getattr(completion, "usage", None)
        details = getattr(usage, "completion_tokens_details", None)
        in_tok = getattr(usage, "prompt_tokens", 0) or 0
        out_tok = getattr(usage, "completion_tokens", 0) or 0
        reasoning = getattr(details, "reasoning_tokens", 0) or 0

        choice = completion.choices[0]
        finish = choice.finish_reason
        msg = choice.message
        content = getattr(msg, "content", None)
        refusal = getattr(msg, "refusal", None)

        usage_known = usage is not None

        def fail(kind: str, detail: str = "") -> LLMCall:
            return LLMCall(False, kind, None, finish, in_tok, out_tok, reasoning, latency, content, detail,
                           usage_known)

        if finish == "length":
            return fail("length", f"hit max_completion_tokens with {reasoning} reasoning tokens")
        if refusal:
            return fail("refusal", str(refusal)[:300])
        if finish == "content_filter":
            return fail("content_filter")
        if not content or not content.strip():
            return fail("empty")
        try:
            parsed = schema.model_validate_json(content)
        except ValidationError as e:
            return fail("parse", "; ".join(f"{'.'.join(map(str, err['loc']))}: {err['type']}" for err in e.errors())[:300])
        return LLMCall(True, None, parsed, finish, in_tok, out_tok, reasoning, latency, content,
                       usage_known=usage_known)
