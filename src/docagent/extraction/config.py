"""Every extraction knob in one place.

Deployment names and endpoints come from .env. Everything else is a constant
here so the eval can tune it without touching code paths.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

# Spec 6: confidence routing on critical fields.
CONFIDENCE_THRESHOLD = 0.90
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

# Input token estimate: characters / 4 for text, including the JSON schema.
CHARS_PER_TOKEN = 4

CACHE_DIR = Path("data/cache")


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
