"""Every extraction knob in one place.

Deployment names and endpoints come from .env. Everything else is a constant
here so the eval can tune it without touching code paths.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

# Spec 6: confidence routing on critical fields. Frozen at step 12e from routed_t70_po, chosen on the two
# dev sets by a selection rule fixed before evaluation (scripts/select_router.py). The previous default was
# 0.90 with no PO rule and no fallback, kept as the policy routed_old_default in docagent.replay.
CONFIDENCE_THRESHOLD = 0.70
# po_number counts as a critical field only when DI returned a PO value.
PO_CRITICAL_WHEN_PRESENT = True
# When the cap masks Tier 2 and the only escalation reasons are low DI confidence, accept Tier 1.
FALLBACK_TIER1_ON_MASK = True
VERY_LOW_CONFIDENCE = 0.70  # tracked in the eval only, does not change routing
CRITICAL_FIELDS = ("vendor_name", "abn", "invoice_number", "invoice_date", "gst", "total")
AUD_ONLY_CRITICAL = ("abn", "gst")  # dropped for non-AUD invoices

# Document Intelligence (F0: 20 calls per minute, first 2 pages only).
DOCINTEL_MODEL = "prebuilt-invoice"
DOCINTEL_PAGES = "1"
DOCINTEL_LOCALE = "en-AU"  # day-first dates
DOCINTEL_MIN_INTERVAL_S = 3.5
DOCINTEL_MAX_RETRY_AFTER_S = 60.0
DOCINTEL_DEFAULT_RETRY_AFTER_S = 10.0

# Tier 2 page image.
IMAGE_DPI = 150
IMAGE_JPEG_QUALITY = 85
IMAGE_DETAIL = "high"  # small print on invoices, low detail (512px) is not legible
# High detail tile formula: A4 at 150 DPI is 1240x1754, scaled to 768x1086,
# 2x3 tiles of 512px, 6 * 170 + 85 = 1105. Calibrate against the trace.
IMAGE_TOKENS_ESTIMATE = 1105

# Input token estimate: tiktoken (o200k_base) count of the request text, that
# is the system and user messages plus the response_format JSON as sent, plus
# REQUEST_OVERHEAD_TOKENS, plus IMAGE_TOKENS_ESTIMATE per image.
#
# Calibrated with scripts/calibrate_tokens.py on 2026-12-02 against 7 real calls
# (5 Tier 1, 2 Tier 2) from the 5 dev sample documents. Seven calls is a small
# sample. Recalibrate after any prompt or schema change and on more documents.
# The residual (actual minus tiktoken count) was the same on every call of a
# kind: -117 for Tier 1, -311 for Tier 2. The constant is negative because the
# raw JSON schema tokenises to more than the service actually bills for it,
# which outweighs the hidden per-message formatting tokens. Rule used: largest
# residual (-117) plus a 25 token margin. Tier 2 with line items has no
# calibration calls yet, its schema is counted the same way.
REQUEST_OVERHEAD_TOKENS = -92

CACHE_DIR = Path("data/cache")

# Cost cap (step 8). Prices live in docagent/pricing.py.
DEFAULT_CAP_USD = "0.05"  # per document
CAP_SWEEP_USD = ("0.012", "0.02", "0.036", "0.046")
# The worst case multiplies the input estimate by a margin. With the tokenizer
# estimate, every calibration call came in at or below its estimate (Tier 1 at
# 0.98 of it, Tier 2 at 0.90 to 0.91). Text-only lowered from 1.25 (needed for
# the old chars / 4 estimate, which ran up to 18 percent under) to 1.10.
SAFETY_TEXT = "1.10"
SAFETY_IMAGE = "1.10"
# Which priced model each tier's deployment runs. Deployment names come from .env.
TIER_MODELS = {"tier1": "gpt-5-mini", "tier2": "gpt-5"}


@dataclass(frozen=True)
class CallSettings:
    reasoning_effort: str
    max_completion_tokens: int  # reasoning tokens are billed inside this cap


CALL_SETTINGS = {
    "tier1": CallSettings("minimal", 800),
    "tier2": CallSettings("low", 2000),
    "tier2_lines": CallSettings("low", 3000),
}


@dataclass(frozen=True)
class Settings:
    tier1_deployment: str
    tier2_deployment: str
    openai_endpoint: str = ""
    docintel_endpoint: str = ""
    calls: dict[str, CallSettings] = field(default_factory=lambda: dict(CALL_SETTINGS))

    def deployment_for(self, kind: str) -> str:
        return self.tier1_deployment if kind == "tier1" else self.tier2_deployment

    @classmethod
    def from_env(cls) -> "Settings":
        from dotenv import load_dotenv

        load_dotenv()
        return cls(
            tier1_deployment=os.environ["TIER1_DEPLOYMENT"],
            tier2_deployment=os.environ["TIER2_DEPLOYMENT"],
            openai_endpoint=os.environ["AZURE_OPENAI_ENDPOINT"],
            docintel_endpoint=os.environ["DOCINTEL_ENDPOINT"],
        )


def critical_fields(currency: str | None) -> tuple[str, ...]:
    """Spec 6 critical fields, minus ABN and GST for non-AUD invoices."""
    if currency and currency.strip().upper() != "AUD":
        return tuple(f for f in CRITICAL_FIELDS if f not in AUD_ONLY_CRITICAL)
    return CRITICAL_FIELDS
