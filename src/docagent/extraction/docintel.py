"""Document Intelligence prebuilt-invoice: call, cache, throttle and map to plain data.

Field names (VendorName, VendorTaxId, InvoiceId, ...) belong to the
prebuilt-invoice service model, not the SDK. The SDK only provides the typed
accessors (value_string, value_date, value_currency, value_array, ...).
"""

from __future__ import annotations

import hashlib
import json
import time
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Callable

from azure.ai.documentintelligence.models import AnalyzeDocumentRequest, AnalyzeResult, DocumentField
from azure.core.exceptions import HttpResponseError

from docagent.extraction import config
from docagent.extraction.models import DIExtraction, DIField, TraceEntry
from docagent.schema import LineItem

# our field name -> prebuilt-invoice field name
FIELD_MAP = {
    "vendor_name": "VendorName",
    "abn": "VendorTaxId",
    "invoice_number": "InvoiceId",
    "invoice_date": "InvoiceDate",
    "due_date": "DueDate",
    "subtotal": "SubTotal",
    "gst": "TotalTax",
    "total": "InvoiceTotal",
    "po_number": "PurchaseOrder",
}
# Currency has no field of its own. It comes from the amount fields.
CURRENCY_SOURCES = ("InvoiceTotal", "SubTotal", "TotalTax", "AmountDue")


def _decimal(x: Any) -> Decimal | None:
    if x is None:
        return None
    try:
        return Decimal(str(x))
    except InvalidOperation:
        return None


def field_value(f: DocumentField | None) -> Any:
    """Typed value of a DI field, or None if DI could not type it."""
    if f is None:
        return None
    t = (f.type or "").lower()
    if t == "currency":
        return _decimal(f.value_currency.amount) if f.value_currency else None
    if t == "date":
        return f.value_date
    if t == "number":
        return _decimal(f.value_number)
    if t == "integer":
        return _decimal(f.value_integer)
    if t == "string":
        return f.value_string
    return f.content


def map_result(raw: dict) -> DIExtraction:
    """Pure mapping from the raw analyze result (as cached) to DIExtraction."""
    result = AnalyzeResult(raw)
    docs = result.documents or []
    di_fields: dict[str, DocumentField] = dict(docs[0].fields or {}) if docs else {}

    fields: dict[str, DIField] = {}
    for ours, theirs in FIELD_MAP.items():
        f = di_fields.get(theirs)
        if f is None:
            fields[ours] = DIField(None, 0.0, None)
        else:
            fields[ours] = DIField(field_value(f), float(f.confidence or 0.0), f.content)

    fields["currency"] = DIField(None, 0.0, None)
    for name in CURRENCY_SOURCES:
        f = di_fields.get(name)
        if f is not None and f.value_currency is not None and f.value_currency.currency_code:
            fields["currency"] = DIField(f.value_currency.currency_code.upper(), float(f.confidence or 0.0),
                                         f.value_currency.currency_symbol)
            break

    lines: list[LineItem] = []
    dropped = 0
    items = di_fields.get("Items")
    for item in (items.value_array or []) if items is not None else []:
        obj = item.value_object or {}
        amount = field_value(obj.get("Amount"))
        if amount is None:
            dropped += 1
            continue
        desc = field_value(obj.get("Description")) or (obj["Description"].content if "Description" in obj else "")
        lines.append(LineItem(
            description=str(desc or ""),
            quantity=field_value(obj.get("Quantity")),
            unit_price=field_value(obj.get("UnitPrice")),
            amount=amount,
        ))

    return DIExtraction(
        fields=fields,
        line_items=lines,
        content=result.content or "",
        raw_field_names=sorted(di_fields),
        dropped_lines=dropped,
    )


class DocIntel:
    """Cached, throttled prebuilt-invoice calls. One retry on 429, no loops."""

    def __init__(
        self,
        client: Any,
        cache_dir: Path = config.CACHE_DIR / "docintel",
        min_interval_s: float = config.DOCINTEL_MIN_INTERVAL_S,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.client = client
        self.cache_dir = Path(cache_dir)
        self.min_interval_s = min_interval_s
        self.clock = clock
        self.sleep = sleep
        self._last_call_start: float | None = None
        self.live_calls = 0

    def cache_path(self, pdf_bytes: bytes) -> Path:
        return self.cache_dir / f"{hashlib.sha256(pdf_bytes).hexdigest()}.json"

    def analyze(self, pdf_bytes: bytes) -> tuple[DIExtraction, TraceEntry]:
        path = self.cache_path(pdf_bytes)
        start = self.clock()
        if path.exists():
            raw = json.loads(path.read_text(encoding="utf-8"))
            entry = TraceEntry("docintel", config.DOCINTEL_MODEL, round(self.clock() - start, 3),
                               cached=True, detail=path.name)
            return map_result(raw), entry

        raw = self._call_live(pdf_bytes)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(raw, default=str), encoding="utf-8")
        entry = TraceEntry("docintel", config.DOCINTEL_MODEL, round(self.clock() - start, 3), detail=path.name)
        return map_result(raw), entry

    def _throttle(self) -> None:
        if self._last_call_start is not None:
            wait = self._last_call_start + self.min_interval_s - self.clock()
            if wait > 0:
                self.sleep(wait)
        self._last_call_start = self.clock()

    def _once(self, pdf_bytes: bytes) -> dict:
        self._throttle()
        self.live_calls += 1
        poller = self.client.begin_analyze_document(
            config.DOCINTEL_MODEL,
            AnalyzeDocumentRequest(bytes_source=pdf_bytes),
            pages=config.DOCINTEL_PAGES,
            locale=config.DOCINTEL_LOCALE,
        )
        return poller.result().as_dict()

    def _call_live(self, pdf_bytes: bytes) -> dict:
        try:
            return self._once(pdf_bytes)
        except HttpResponseError as e:
            if e.status_code != 429:
                raise
            self.sleep(_retry_after(e))
            return self._once(pdf_bytes)  # second failure propagates


def _retry_after(e: HttpResponseError) -> float:
    headers = getattr(getattr(e, "response", None), "headers", None) or {}
    try:
        value = float(headers.get("Retry-After", config.DOCINTEL_DEFAULT_RETRY_AFTER_S))
    except (TypeError, ValueError):
        value = config.DOCINTEL_DEFAULT_RETRY_AFTER_S
    return min(max(value, 0.0), config.DOCINTEL_MAX_RETRY_AFTER_S)
