"""Hard profile rendering: templates E and F, stamps and notes, severity 2 and 3 scans.

Imported only when a hard profile document is rendered. Severity 0 is the
vector PDF, severity 1 is the default scan (render.degrade, unchanged), and
severities 2 and 3 are colour scans made here. Severity 3 adds a stamp or a
handwriting style note, placed by locating every printed character on the
vector page so it never covers any text, as close as possible to its anchor
field.
"""

from __future__ import annotations

import io
import math
import time
import zlib
from decimal import ROUND_HALF_UP, Decimal

import numpy as np
import pypdfium2 as pdfium
from PIL import Image, ImageFilter
from reportlab.lib import colors
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas

from docagent.generator import render as R
from docagent.generator.build import Doc
from docagent.generator.render import H, MARGIN, W, _bold, _View, degrade, render_vector

PAPER = np.array([250, 247, 240], dtype=np.float32)  # warm paper tone for colour scans
SCAN_BED = (232, 232, 228)  # what the scanner sees outside the rotated page
EDGE_DARK = (70, 70, 72)  # outside the page after perspective skew
CLEARANCE = 5.0  # points between an annotation and any printed character
# Filled areas an annotation must also stay off, in points (left, bottom, right, top), per template.
KEEP_OUT = {"D": [(0.0, H - 90.0, W, H)]}  # template D's colour band


# ------------------------------------------------------------------ tables

def _fit(c: canvas.Canvas, text: str, font: str, size: float, width: float) -> float:
    """Font size that fits text in width, shrinking at most to 75 percent."""
    w = stringWidth(text, font, size)
    return size if w <= width else max(size * 0.75, size * width / w)


def _grid_free_table(c: canvas.Canvas, x: float, y: float, widths: list[float], left: int, header: list[str],
                     rows: list[list[str]], font: str, size: float, row_h: float, rule: bool) -> float:
    """Columns before index left are left aligned, the rest right aligned. No ruling lines unless rule."""
    def draw(values: list[str], f: str) -> None:
        xx = x
        for i, (w, val) in enumerate(zip(widths, values)):
            c.setFont(f, _fit(c, val, f, size, w - 6))
            if i < left:
                c.drawString(xx + 3, y_row, val)
            else:
                c.drawRightString(xx + w - 3, y_row, val)
            xx += w

    y_row = y
    draw(header, _bold(font))
    if rule:
        c.setLineWidth(0.6)
        c.line(x, y_row - 4, x + sum(widths), y_row - 4)
    for r in rows:
        y_row -= row_h
        draw(r, font)
    return y_row - row_h


def _money(x: Decimal) -> Decimal:
    return x.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


# ------------------------------------------------------------- template E

def _template_e(c: canvas.Canvas, v: _View) -> None:
    """Dense: small type, meta in a grid, narrow columns, no ruling lines anywhere."""
    f = v.f
    c.setFont("Helvetica-Bold", 11)
    c.drawString(MARGIN, H - 55, v.vendor)
    c.setFont("Helvetica-Bold", 12)
    c.drawRightString(W - MARGIN, H - 55, "INVOICE" if v.foreign else "TAX INVOICE")
    c.setFont("Helvetica", 7.5)
    c.drawString(MARGIN, H - 67, "   ".join(v.address))
    if v.abn:
        c.drawString(MARGIN, H - 78, f"{v.lab('abn', 'ABN')} {v.abn}" + (f"      {v.bank}" if v.bank else ""))

    meta = [(v.lab("invoice_no", "Invoice No."), v.number), *v.near_number, (v.lab("date", "Date"), v.date)]
    if v.due:
        meta.append((v.lab("due", "Due date"), v.due))
    if v.po:
        meta.append((v.lab("po", "PO number"), v.po))
    if v.reference:
        meta.append(v.reference)
    meta.append(("Currency", v.cur))
    per_row = 5
    col_w = (W - 2 * MARGIN) / per_row
    top = H - 100
    for i, (label, val) in enumerate(meta):
        x = MARGIN + (i % per_row) * col_w
        yl = top - (i // per_row) * 24
        c.setFont("Helvetica", 6.5)
        c.drawString(x, yl, label)
        c.setFont("Helvetica-Bold", 8)
        c.drawString(x, yl - 10, val)
    y = top - math.ceil(len(meta) / per_row) * 24 - 6
    c.setFont("Helvetica", 7.5)
    c.drawString(MARGIN, y, f"Bill to: {v.customer}, {', '.join(v.customer_addr)}")

    header = ["Code", "Description", "Qty", "UOM", "Unit price", "Amount"]
    widths = [50, 200, 30, 30, 75, 90]
    if not v.foreign:
        header.insert(5, "GST")
        widths = [50, 190, 28, 28, 68, 56, 75]
    rows = []
    for li, (desc, qty, price, amount) in zip(f.line_items, v.rows):
        code = f"SKU{zlib.crc32(li.description.encode()) % 90000 + 10000}"
        uom = "hr" if "(hr)" in li.description else ("ea" if li.quantity is not None else "-")
        r = [code, desc, qty, uom, price, amount]  # blanks where ground truth has no quantity or price
        if not v.foreign:  # per-line GST at 10 percent, or 0 on a GST-free invoice
            r.insert(5, v.m(_money(li.amount * Decimal("0.10")) if f.gst != 0 else Decimal("0.00")))
        rows.append(r)
    y = _grid_free_table(c, MARGIN, y - 22, widths, 2, header, rows, "Helvetica", 7.5, 11, rule=False)

    items = R._total_items(v, v.lab("subtotal", "Subtotal"), v.lab("gst", "GST"),
                           v.lab("total", f"Total ({v.cur})" if v.foreign else "Total"))
    yy = y - 6
    for i, (label, val) in enumerate(items):
        last = i == len(items) - 1
        c.setFont("Helvetica-Bold" if last else "Helvetica", 8.5 if last else 7.5)
        c.drawRightString(W - MARGIN - 90, yy, label)
        c.drawRightString(W - MARGIN - 3, yy, val)
        yy -= 12
    c.setFont("Helvetica", 6.5)
    c.drawString(MARGIN, 52, "Goods remain the property of the supplier until paid in full. Errors and omissions excepted.")


# ------------------------------------------------------------- template F

def _template_f(c: canvas.Canvas, v: _View) -> None:
    """Letter: letterhead, addressee, Re line, a short letter, items on the left, totals in a side box."""
    c.setFont("Times-Bold", 17)
    c.drawCentredString(W / 2, H - 58, v.vendor)
    c.setFont("Times-Roman", 9)
    c.drawCentredString(W / 2, H - 72, ", ".join(v.address))
    if v.abn:
        c.drawCentredString(W / 2, H - 84, f"{v.lab('abn', 'ABN')} {v.abn}" + (f"     {v.bank}" if v.bank else ""))
    c.setLineWidth(0.8)
    c.line(MARGIN, H - 92, W - MARGIN, H - 92)

    c.setFont("Times-Roman", 10)
    c.drawRightString(W - MARGIN, H - 115, f"{v.lab('date', 'Date')}: {v.date}")
    c.drawString(MARGIN, H - 115, "Accounts Payable")
    c.drawString(MARGIN, H - 128, v.customer)
    for i, line in enumerate(v.customer_addr):
        c.drawString(MARGIN, H - 141 - 13 * i, line)

    y = H - 190
    c.setFont("Times-Bold", 11)
    c.drawString(MARGIN, y, f"Re: {'Invoice' if v.foreign else 'Tax invoice'}, {v.lab('invoice_no', 'Invoice No.')} "
                            f"{v.number}")
    extra = v.near_number + ([v.reference] if v.reference else [])
    c.setFont("Times-Roman", 9.5)
    if extra:
        y -= 14
        c.drawString(MARGIN, y, "      ".join(f"{label}: {val}" for label, val in extra))
    y -= 24
    c.setFont("Times-Roman", 10)
    for line in ("Dear Accounts Payable team,",
                 "Please find below our invoice for the goods and services supplied. We appreciate your business."):
        c.drawString(MARGIN, y, line)
        y -= 14
    if v.po:
        c.drawString(MARGIN, y, f"{v.lab('po', 'Purchase order')}: {v.po}")
        y -= 14
    if v.due:
        c.drawString(MARGIN, y, f"{v.lab('due', 'Payment due')}: {v.due}")
        y -= 14

    top = y - 16
    widths = [172, 26, 52, 60]
    end = _grid_free_table(c, MARGIN, top, widths, 1, ["Description", "Qty", "Rate", "Amount"],
                           [list(r) for r in v.rows], "Times-Roman", 9, 16, rule=True)

    items = R._total_items(v, v.lab("subtotal", "Subtotal"), v.lab("gst", "GST"),
                           v.lab("total", f"Total ({v.cur})" if v.foreign else "Total"))
    bw = 165
    bx = W - MARGIN - bw
    bh = 26 + 17 * len(items)
    c.setFillColor(colors.HexColor("#f3f3f3"))
    c.rect(bx, top - bh + 10, bw, bh, fill=1, stroke=1)
    c.setFillColor(colors.black)
    c.setFont("Times-Bold", 9.5)
    c.drawString(bx + 8, top - 2, "Invoice summary")
    yy = top - 20
    for i, (label, val) in enumerate(items):
        last = i == len(items) - 1
        c.setFont("Times-Bold" if last else "Times-Roman", 10)
        c.drawString(bx + 8, yy, label)
        c.drawRightString(bx + bw - 8, yy, val)
        yy -= 17

    y = min(end, top - bh) - 20
    c.setFont("Times-Roman", 10)
    c.drawString(MARGIN, y, "Yours sincerely,")
    c.drawString(MARGIN, y - 28, f"{v.vendor}, Accounts")


R.TEMPLATE_FUNCS.update({"E": _template_e, "F": _template_f})


# ----------------------------------------------------------- annotations

def char_boxes(pdf_bytes: bytes) -> np.ndarray:
    """Every printed character's box (left, bottom, right, top) in points."""
    pdf = pdfium.PdfDocument(pdf_bytes)
    page = pdf[0]
    tp = page.get_textpage()
    text = tp.get_text_range()
    boxes = [tp.get_charbox(i) for i in range(tp.count_chars()) if i < len(text) and not text[i].isspace()]
    tp.close()
    page.close()
    pdf.close()
    return np.array(boxes, dtype=np.float64).reshape(-1, 4)


def find_box(pdf_bytes: bytes, needle: str) -> tuple[float, float, float, float] | None:
    """Box around the first occurrence of needle on the page, case insensitive."""
    pdf = pdfium.PdfDocument(pdf_bytes)
    page = pdf[0]
    tp = page.get_textpage()
    hit = tp.search(needle, match_case=False).get_next()
    box = None
    if hit is not None:
        i, n = hit
        cb = np.array([tp.get_charbox(j) for j in range(i, i + n)])
        box = (cb[:, 0].min(), cb[:, 1].min(), cb[:, 2].max(), cb[:, 3].max())
    tp.close()
    page.close()
    pdf.close()
    return box


def annotation_size(ann: dict) -> tuple[float, float]:
    if ann["kind"] == "stamp":
        w = max(stringWidth(ann["text"], "Helvetica-Bold", 18), stringWidth(ann["date"], "Helvetica-Bold", 8.5)) + 24
        return w, 44.0
    return stringWidth(ann["text"], "Times-Italic", 15) + 12, 26.0


def place_annotation(pdf_bytes: bytes, ann: dict, anchor_text: str,
                     keep_out: list[tuple[float, float, float, float]] = ()) -> tuple[float, float]:
    """Centre for the annotation: clear of every printed character, as close as possible to the anchor."""
    w, h = annotation_size(ann)
    t = math.radians(ann["rotation_deg"])
    bw = abs(w * math.cos(t)) + abs(h * math.sin(t)) + 2 * CLEARANCE
    bh = abs(w * math.sin(t)) + abs(h * math.cos(t)) + 2 * CLEARANCE
    boxes = char_boxes(pdf_bytes)
    if keep_out:
        boxes = np.vstack([boxes, np.array(keep_out, dtype=np.float64)])
    anchor = find_box(pdf_bytes, anchor_text) or (W / 2, H / 2, W / 2, H / 2)
    xs = np.arange(25 + bw / 2, W - 25 - bw / 2, 4.0)
    ys = np.arange(25 + bh / 2, H - 25 - bh / 2, 4.0)
    cx, cy = np.meshgrid(xs, ys)
    cx, cy = cx.ravel(), cy.ravel()
    l, b, r, tt = cx - bw / 2, cy - bh / 2, cx + bw / 2, cy + bh / 2
    free = np.ones(cx.shape, dtype=bool)
    for x0, y0, x1, y1 in boxes:
        free &= (r <= x0) | (l >= x1) | (tt <= y0) | (b >= y1)
    if not free.any():
        raise RuntimeError("no free space for the annotation")
    ax0, ay0, ax1, ay1 = anchor
    dx = np.maximum(0, np.maximum(ax0 - r, l - ax1))
    dy = np.maximum(0, np.maximum(ay0 - tt, b - ay1))
    dist = np.where(free, np.hypot(dx, dy), np.inf)
    k = int(np.argmin(dist))
    return float(cx[k]), float(cy[k])


def annotation_overlay(ann: dict, at: tuple[float, float]):
    w, h = annotation_size(ann)
    col = colors.HexColor(ann["color"])

    def draw(c: canvas.Canvas) -> None:
        c.saveState()
        c.translate(*at)
        c.rotate(ann["rotation_deg"])
        c.setStrokeColor(col)
        c.setFillColor(col)
        if ann["kind"] == "stamp":
            c.setStrokeAlpha(0.8)
            c.setFillAlpha(0.8)
            c.setLineWidth(2.2)
            c.roundRect(-w / 2, -h / 2, w, h, 6, stroke=1, fill=0)
            c.setLineWidth(0.8)
            c.roundRect(-w / 2 + 4, -h / 2 + 4, w - 8, h - 8, 4, stroke=1, fill=0)
            c.setFont("Helvetica-Bold", 18)
            c.drawCentredString(0, 1, ann["text"])
            c.setFont("Helvetica-Bold", 8.5)
            c.drawCentredString(0, -h / 2 + 9, ann["date"])
        else:
            c.setFont("Times-Italic", 15)
            c.drawString(-w / 2 + 6, -2, ann["text"])
            c.setLineWidth(1.1)
            c.bezier(-w / 2 + 4, -7, -w / 6, -11, w / 6, -4, w / 2 - 4, -9)
        c.restoreState()

    return draw


def _anchor_text(doc: Doc, v: _View) -> str:
    f = doc.fields
    return {"invoice_number": v.number, "total": v.m(f.total), "invoice_date": v.date,
            "vendor_name": doc.printed_vendor_name}[doc.hard["annotation"]["anchor"]]


# ------------------------------------------------------------------- scans

def _perspective_coeffs(src: list[tuple[float, float]], dst: list[tuple[float, float]]) -> list[float]:
    """PIL PERSPECTIVE coefficients mapping output points dst to input points src."""
    a = []
    for (x, y), (u, v) in zip(dst, src):
        a.append([x, y, 1, 0, 0, 0, -u * x, -u * y])
        a.append([0, 0, 0, x, y, 1, -v * x, -v * y])
    rhs = np.array([c for pt in src for c in pt], dtype=np.float64)
    return list(np.linalg.solve(np.array(a, dtype=np.float64), rhs))


def degrade_hard(pdf_bytes: bytes, p: dict) -> bytes:
    """Severity 2 and 3 colour scan, from the parameters chosen at build time."""
    pdf = pdfium.PdfDocument(pdf_bytes)
    page = pdf[0]
    img = page.render(scale=200 / 72).to_pil().convert("RGB")
    page.close()
    pdf.close()
    arr = np.asarray(img, dtype=np.float32) * (PAPER / 255.0)
    h, w = arr.shape[:2]
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)

    if "fade" in p:  # faded ink on a band of the page
        fd = p["fade"]
        y0, y1 = int(fd["y0"] * h), int(fd["y1"] * h)
        arr[y0:y1] = PAPER - (PAPER - arr[y0:y1]) * fd["keep"]  # keep is the share of ink contrast left
    if "crease" in p:
        cr = p["crease"]
        if cr["orientation"] == "horizontal":
            dist = yy - (cr["pos"] * h + cr["tilt_px"] * (xx / w - 0.5))
        else:
            dist = xx - (cr["pos"] * w + cr["tilt_px"] * (yy / h - 0.5))
        field = 1 - cr["depth"] * np.exp(-(dist / 2.5) ** 2) + 0.05 * np.exp(-((dist - 5) / 3) ** 2)
        arr *= field[..., None]

    lt = p["lighting"]
    if lt["kind"] == "linear":
        a = math.radians(lt["angle_deg"])
        g = (xx / w - 0.5) * math.cos(a) + (yy / h - 0.5) * math.sin(a)
        light = 1 - lt["strength"] * (g - g.min()) / (g.max() - g.min())
    else:
        d = np.hypot(xx / w - lt["cx"], yy / h - lt["cy"])
        light = 1 - lt["strength"] * d / d.max()
    arr *= light[..., None]
    if "shadow" in p:
        sh = p["shadow"]
        frac = {"left": xx / w, "right": 1 - xx / w, "top": yy / h, "bottom": 1 - yy / h}[sh["edge"]]
        shade = 1 - sh["depth"] * np.clip(1 - frac / sh["width"], 0, 1) ** 2
        arr *= shade[..., None]

    img = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))
    img = img.rotate(p["rotation_deg"], resample=Image.BICUBIC, expand=False, fillcolor=SCAN_BED)
    if "perspective" in p:
        o = p["perspective"]
        dst = [(0, 0), (w, 0), (w, h), (0, h)]
        src = [(0 + o[0] * w, 0 + o[1] * h), (w + o[2] * w, 0 + o[3] * h),
               (w + o[4] * w, h + o[5] * h), (0 + o[6] * w, h + o[7] * h)]
        img = img.transform((w, h), Image.PERSPECTIVE, _perspective_coeffs(src, dst), Image.BICUBIC,
                            fillcolor=EDGE_DARK)
    img = img.filter(ImageFilter.GaussianBlur(p["blur_radius"]))
    scale = p["dpi"] / 200
    img = img.resize((round(w * scale), round(h * scale)), Image.BILINEAR)

    rng = np.random.default_rng(p["noise_seed"])
    a2 = np.asarray(img, dtype=np.float32)
    mono = rng.normal(0, p["noise_sigma"], a2.shape[:2])[..., None]
    chroma = rng.normal(0, p["noise_sigma"] * 0.3, a2.shape)
    a2 = a2 + mono + chroma
    img = Image.fromarray(np.clip(a2, 0, 255).astype(np.uint8))

    jpg = io.BytesIO()
    img.save(jpg, "JPEG", quality=p["jpeg_quality"])
    jpg.seek(0)
    out = io.BytesIO()
    fixed = time.gmtime(1767225600)  # fixed dates so the bytes do not change between runs
    Image.open(jpg).save(out, "PDF", resolution=p["dpi"], creationDate=fixed, modDate=fixed)
    return out.getvalue()


def render_hard_doc(doc: Doc, customer_idx: int) -> bytes:
    """One hard profile PDF: vector, then the stamp or note for severity 3, then the scan for its severity."""
    ann = doc.hard.get("annotation")
    data = render_vector(doc, customer_idx)
    if ann is not None:
        at = place_annotation(data, ann, _anchor_text(doc, _View(doc, customer_idx)), KEEP_OUT.get(doc.template, []))
        data = render_vector(doc, customer_idx, overlay=annotation_overlay(ann, at))
    if doc.severity == 0:
        return data
    if doc.severity == 1:
        return degrade(data, doc.degrade_params)
    return degrade_hard(data, doc.degrade_params)
