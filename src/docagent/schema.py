"""Field schema from spec section 1, plus the ledger row from section 4.

Money is Decimal, never float. Both model tiers must return exactly InvoiceFields.
"""

from datetime import date
from decimal import Decimal

from pydantic import BaseModel, field_validator


class LineItem(BaseModel):
    description: str
    quantity: Decimal | None = None
    unit_price: Decimal | None = None
    amount: Decimal  # line total excluding GST


class InvoiceFields(BaseModel):
    vendor_name: str
    abn: str | None = None  # required when currency is AUD, 11 digits
    invoice_number: str
    invoice_date: date
    due_date: date | None = None
    currency: str  # ISO 4217
    subtotal: Decimal | None = None
    gst: Decimal
    total: Decimal
    po_number: str | None = None
    line_items: list[LineItem]

    @field_validator("invoice_number")
    @classmethod
    def _trim_upper(cls, v: str) -> str:
        return v.strip().upper()

    @field_validator("currency")
    @classmethod
    def _upper_currency(cls, v: str) -> str:
        return v.strip().upper()


class LedgerRow(BaseModel):
    """One row of the ledger CSV. Columns are fixed by spec section 4."""

    vendor: str
    abn: str | None = None
    invoice_number: str
    invoice_date: date
    due_date: date | None = None
    currency: str
    amount: Decimal  # total including GST
    gst: Decimal
    po_number: str | None = None
    status: str


LEDGER_COLUMNS = list(LedgerRow.model_fields)
