"""Render invoices to 1 page PDFs.

Clean documents are vector PDFs drawn with reportlab, so the text layer is
exact. Degraded documents are rasterised with pdfium, then rotated, blurred,
noised, downsampled and JPEG compressed with Pillow and numpy, and saved as an
image-only PDF, which is what a cheap office scan looks like.
"""

from __future__ import annotations

import io
import random
import time
from datetime import date
from decimal import Decimal
from pathlib import Path

import numpy as np
import pypdfium2 as pdfium
from PIL import Image, ImageFilter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from docagent.abn import format_abn
from docagent.generator.build import Doc
from docagent.generator.vendors import CUSTOMERS

W, H = A4
MARGIN = 50
SYMBOL = {"AUD": "$", "USD": "US$", "GBP": "£", "NZD": "NZ$"}
MONTHS = ["January", "February", "March", "April", "May", "June", "July",
          "August", "September", "October", "November", "December"]


def fmt_date(d: date, style: str) -> str:
    if style == "dmy_slash":
        return f"{d.day:02d}/{d.month:02d}/{d.year}"
    if style == "d_mon_y":
        return f"{d.day} {MONTHS[d.month - 1][:3]} {d.year}"
    if style == "d_month_y":
        return f"{d.day} {MONTHS[d.month - 1]} {d.year}"
    raise ValueError(style)


def fmt_money(x: Decimal, currency: str) -> str:
    sign = "-" if x < 0 else ""
    return f"{sign}{SYMBOL.get(currency, '')}{abs(x):,.2f}"


def _qty(q: Decimal | None) -> str:
    return "" if q is None else f"{q.normalize():f}"


class _View:
    """Everything a template prints, already formatted."""

    def __init__(self, doc: Doc, customer_idx: int) -> None:
        f = doc.fields
        self.f = f
        self.foreign = f.currency != "AUD"
        self.vendor = doc.printed_vendor_name
        self.address = doc.vendor_address
        self.abn = format_abn(f.abn) if f.abn else None
        self.customer, self.customer_addr = CUSTOMERS[customer_idx % len(CUSTOMERS)]
        self.number = f.invoice_number
        self.date = fmt_date(f.invoice_date, doc.date_format)
        self.due = fmt_date(f.due_date, doc.date_format) if f.due_date else None
        self.po = f.po_number
        self.cur = f.currency
        self.m = lambda x: fmt_money(x, f.currency)
        self.rows = [
            (li.description, _qty(li.quantity),
             self.m(li.unit_price) if li.unit_price is not None else "", self.m(li.amount))
            for li in f.line_items
        ]


def _table(c: canvas.Canvas, x: float, y: float, widths: list[float], header: list[str],
           rows: list[tuple[str, ...]], font: str, size: float, grid: bool, shade: bool = False) -> float:
    """Draw a simple table, numbers right aligned. Returns the y below it."""
    row_h = size + 9
    total_w = sum(widths)
    if shade:
        c.setFillColor(colors.HexColor("#e8e8e8"))
        c.rect(x, y - row_h + 3, total_w, row_h, fill=1, stroke=0)
        c.setFillColor(colors.black)
    c.setFont(_bold(font), size)
    _cells(c, x, y - row_h + 8, widths, header)
    if not grid:
        c.line(x, y - row_h + 2, x + total_w, y - row_h + 2)
    c.setFont(font, size)
    cy = y - row_h
    for r in rows:
        _cells(c, x, cy - row_h + 8, widths, list(r))
        cy -= row_h
    if grid:
        c.setLineWidth(0.5)
        c.rect(x, cy + 2, total_w, y - cy + 1, stroke=1, fill=0)
        xx = x
        for w in widths[:-1]:
            xx += w
            c.line(xx, cy + 2, xx, y + 3)
        c.line(x, y - row_h + 2, x + total_w, y - row_h + 2)
    return cy - 6


def _bold(font: str) -> str:
    return "Times-Bold" if font == "Times-Roman" else f"{font}-Bold"


def _cells(c: canvas.Canvas, x: float, y: float, widths: list[float], values: list[str]) -> None:
    xx = x
    for i, (w, v) in enumerate(zip(widths, values)):
        if i == 0:
            c.drawString(xx + 4, y, v)
        else:
            c.drawRightString(xx + w - 4, y, v)
        xx += w


def _totals(c: canvas.Canvas, x_label: float, x_val: float, y: float, items: list[tuple[str, str]],
            font: str, size: float, bold_last: bool = True) -> float:
    for i, (label, val) in enumerate(items):
        last = i == len(items) - 1
        c.setFont(_bold(font) if last and bold_last else font, size + (1 if last else 0))
        c.drawRightString(x_label, y, label)
        c.drawRightString(x_val, y, val)
        y -= size + 8
    return y


def _total_items(v: _View, sub: str, gst: str, total: str) -> list[tuple[str, str]]:
    f = v.f
    items = [(sub, v.m(f.subtotal))]
    if not v.foreign:
        items.append((gst, v.m(f.gst)))
    items.append((total, v.m(f.total)))
    return items


# ---------------------------------------------------------------- templates

def _template_a(c: canvas.Canvas, v: _View) -> None:
    """Classic: vendor top left, meta box top right, table middle, totals bottom right."""
    c.setFont("Helvetica-Bold", 20)
    c.drawString(MARGIN, H - 70, "INVOICE" if v.foreign else "TAX INVOICE")
    c.setFont("Helvetica-Bold", 12)
    c.drawString(MARGIN, H - 100, v.vendor)
    c.setFont("Helvetica", 9)
    y = H - 114
    for line in v.address:
        c.drawString(MARGIN, y, line)
        y -= 12
    if v.abn:
        c.drawString(MARGIN, y, f"ABN {v.abn}")
    bx, by = W - MARGIN - 200, H - 160
    c.rect(bx, by, 200, 90)
    meta = [("Invoice No.", v.number), ("Date", v.date)]
    if v.due:
        meta.append(("Due date", v.due))
    if v.po:
        meta.append(("PO number", v.po))
    yy = by + 74
    for label, val in meta:
        c.setFont("Helvetica-Bold", 9)
        c.drawString(bx + 8, yy, label)
        c.setFont("Helvetica", 9)
        c.drawRightString(bx + 192, yy, val)
        yy -= 16
    c.setFont("Helvetica-Bold", 9)
    c.drawString(MARGIN, H - 200, "Bill to")
    c.setFont("Helvetica", 9)
    c.drawString(MARGIN, H - 213, v.customer)
    for i, line in enumerate(v.customer_addr):
        c.drawString(MARGIN, H - 226 - 12 * i, line)
    y = _table(c, MARGIN, H - 280, [255, 50, 90, 100], ["Description", "Qty", "Unit price", "Amount"],
               v.rows, "Helvetica", 9, grid=False)
    total_label = f"Total ({v.cur})" if v.foreign else "Total inc GST"
    _totals(c, W - MARGIN - 110, W - MARGIN - 4, y - 20,
            _total_items(v, "Subtotal", "GST", total_label), "Helvetica", 10)
    c.setFont("Helvetica-Oblique", 8)
    c.drawString(MARGIN, 60, f"All amounts in {v.cur}. Payment by EFT within terms. Thank you for your business.")


def _template_b(c: canvas.Canvas, v: _View) -> None:
    """Banner: centred vendor header, meta in one row, gridded table."""
    c.setFont("Times-Bold", 18)
    c.drawCentredString(W / 2, H - 60, v.vendor)
    c.setFont("Times-Roman", 9)
    c.drawCentredString(W / 2, H - 75, ", ".join(v.address))
    if v.abn:
        c.drawCentredString(W / 2, H - 88, f"A.B.N. {v.abn}")
    c.line(MARGIN, H - 98, W - MARGIN, H - 98)
    c.setFont("Times-Bold", 15)
    c.drawCentredString(W / 2, H - 122, "Invoice" if v.foreign else "Tax Invoice")
    cols = [("Invoice #", v.number), ("Issue date", v.date)]
    if v.due:
        cols.append(("Payment due", v.due))
    cols.append(("Purchase order", v.po or "-"))
    colw = (W - 2 * MARGIN) / len(cols)
    for i, (label, val) in enumerate(cols):
        cx = MARGIN + colw * i + colw / 2
        c.setFont("Times-Bold", 9)
        c.drawCentredString(cx, H - 150, label)
        c.setFont("Times-Roman", 10)
        c.drawCentredString(cx, H - 164, val)
    c.setFont("Times-Bold", 9)
    c.drawString(MARGIN, H - 195, "Customer:")
    c.setFont("Times-Roman", 9)
    c.drawString(MARGIN + 50, H - 195, f"{v.customer}, {', '.join(v.customer_addr)}")
    y = _table(c, MARGIN, H - 215, [245, 55, 95, 100], ["Item", "Quantity", "Rate", "Line total"],
               v.rows, "Times-Roman", 9.5, grid=True)
    total_label = f"Amount Due ({v.cur})" if v.foreign else "Total Amount Due"
    _totals(c, W - MARGIN - 110, W - MARGIN - 4, y - 18,
            _total_items(v, "Amount excl. GST" if not v.foreign else "Subtotal", "GST (10%)", total_label),
            "Times-Roman", 10)


def _template_c(c: canvas.Canvas, v: _View) -> None:
    """Typewriter: monospace, key value meta on the left, table low on the page."""
    c.setFont("Courier-Bold", 16)
    c.drawRightString(W - MARGIN, H - 60, "INVOICE")
    c.setFont("Courier-Bold", 11)
    c.drawString(MARGIN, H - 60, v.vendor.upper())
    c.setFont("Courier", 8.5)
    y = H - 74
    for line in v.address:
        c.drawString(MARGIN, y, line)
        y -= 11
    if v.abn:
        c.drawString(MARGIN, y, f"ABN: {v.abn.replace(' ', '')}")
    meta = [("Invoice Number", v.number), ("Invoice Date", v.date)]
    if v.due:
        meta.append(("Terms / Due", v.due))
    if v.po:
        meta.append(("Your Ref (PO)", v.po))
    meta.append(("Currency", v.cur))
    c.setFont("Courier", 9)
    y = H - 160
    for label, val in meta:
        c.drawString(MARGIN, y, f"{label:<16}: {val}")
        y -= 13
    c.drawString(W / 2 + 20, H - 160, "INVOICE TO:")
    c.drawString(W / 2 + 20, H - 173, v.customer)
    for i, line in enumerate(v.customer_addr):
        c.drawString(W / 2 + 20, H - 186 - 13 * i, line)
    y = _table(c, MARGIN, H - 330, [240, 45, 100, 110], ["DESCRIPTION", "QTY", "PRICE", "AMOUNT"],
               v.rows, "Courier", 8.5, grid=False)
    _totals(c, W - MARGIN - 120, W - MARGIN - 4, y - 16,
            _total_items(v, "Net amount", "GST", f"TOTAL ({v.cur})"), "Courier", 9)


def _template_d(c: canvas.Canvas, v: _View) -> None:
    """Modern: colour band, table near the top, totals in a shaded box, vendor details at the foot."""
    c.setFillColor(colors.HexColor("#1f3a5f"))
    c.rect(0, H - 90, W, 90, fill=1, stroke=0)
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 16)
    c.drawString(MARGIN, H - 45, v.vendor)
    c.setFont("Helvetica", 11)
    c.drawRightString(W - MARGIN, H - 45, "Invoice" if v.foreign else "Tax Invoice")
    c.setFont("Helvetica", 9)
    c.drawRightString(W - MARGIN, H - 62, f"Inv No: {v.number}")
    c.drawRightString(W - MARGIN, H - 75, f"Dated: {v.date}")
    c.setFillColor(colors.black)
    c.setFont("Helvetica", 9)
    line = f"Billed to {v.customer}"
    if v.po:
        line += f"   |   Order ref {v.po}"
    if v.due:
        line += f"   |   Due {v.due}"
    c.drawString(MARGIN, H - 112, line)
    y = _table(c, MARGIN, H - 130, [250, 50, 95, 100], ["Description", "Qty", "Unit", "Amount"],
               v.rows, "Helvetica", 9, grid=False, shade=True)
    items = _total_items(v, "Sub Total", "Total GST", f"Invoice Total {v.cur}")
    box_h = 18 * len(items) + 12
    c.setFillColor(colors.HexColor("#eef2f7"))
    c.rect(W - MARGIN - 230, y - box_h - 10, 230, box_h, fill=1, stroke=0)
    c.setFillColor(colors.black)
    _totals(c, W - MARGIN - 110, W - MARGIN - 6, y - 26, items, "Helvetica", 10)
    c.setFont("Helvetica", 8)
    foot = f"{v.vendor}  |  {', '.join(v.address)}"
    if v.abn:
        foot += f"  |  ABN {v.abn}"
    c.drawString(MARGIN, 50, foot)


TEMPLATE_FUNCS = {"A": _template_a, "B": _template_b, "C": _template_c, "D": _template_d}


def render_vector(doc: Doc, customer_idx: int) -> bytes:
    buf = io.BytesIO()
    # invariant=1 drops timestamps and random IDs so the same input gives the same bytes.
    c = canvas.Canvas(buf, pagesize=A4, invariant=1)
    c.setTitle(doc.doc_id)
    TEMPLATE_FUNCS[doc.template](c, _View(doc, customer_idx))
    c.showPage()
    c.save()
    return buf.getvalue()


def degrade(pdf_bytes: bytes, params: dict) -> bytes:
    """Make a scan-like image PDF from the parameters chosen at build time."""
    pdf = pdfium.PdfDocument(pdf_bytes)
    page = pdf[0]
    img = page.render(scale=200 / 72).to_pil().convert("L")
    page.close()
    pdf.close()

    img = img.rotate(params["rotation_deg"], resample=Image.BICUBIC, expand=False, fillcolor=255)
    img = img.filter(ImageFilter.GaussianBlur(params["blur_radius"]))
    scale = params["dpi"] / 200
    img = img.resize((round(img.width * scale), round(img.height * scale)), Image.BILINEAR)

    np_rng = np.random.default_rng(params["noise_seed"])
    arr = np.asarray(img, dtype=np.float32)
    arr = arr + np_rng.normal(0, params["noise_sigma"], arr.shape)
    # Light grey paper tone and a few dark specks.
    arr = arr * 0.93 + 8
    specks = np_rng.random(arr.shape) < 0.0015
    arr[specks] = np_rng.uniform(0, 90, specks.sum())
    img = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))

    jpg = io.BytesIO()
    img.save(jpg, "JPEG", quality=params["jpeg_quality"])
    jpg.seek(0)
    out = io.BytesIO()
    # Fixed dates, otherwise Pillow stamps the current time and the bytes change every run.
    fixed = time.gmtime(1767225600)  # 2026-01-01 UTC, Pillow expects struct_time
    Image.open(jpg).save(out, "PDF", resolution=params["dpi"], creationDate=fixed, modDate=fixed)
    return out.getvalue()


def render_all(docs: list[Doc], out_dir: Path, rng: random.Random) -> None:
    """Write one PDF per doc. rng only picks presentation details (bill-to customer)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    for d in docs:
        data = render_vector(d, customer_idx=rng.randrange(len(CUSTOMERS)))
        if d.degraded:
            data = degrade(data, d.degrade_params)
        (out_dir / f"{d.doc_id}.pdf").write_bytes(data)
