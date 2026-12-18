"""Build the synthetic dataset: invoices, ledger and ground truth.

Everything random comes from one random.Random(seed), so the same seed gives
identical output. No set iteration or hash ordering is used anywhere.
"""

from __future__ import annotations

import random
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from docagent.abn import is_valid_abn, random_valid_abn
from docagent.reference_rules import MATCH, Outcome, expected_outcome
from docagent.schema import InvoiceFields, LedgerRow, LineItem
from docagent.generator.plants import Plant, ordered_plants
from docagent.generator.split import stratified_split
from docagent.generator.vendors import ITEMS, Vendor, build_vendors

CENTS = Decimal("0.01")
GST_RATE = Decimal("0.10")
PLANT_FRACTION = 0.60  # all 60 plants at n=100 (7 are band edges that should match), cycled above that
FOREIGN_FRACTION = 0.10
DEGRADED_FRACTION = 0.15
NOISE_FRACTION = 0.10  # ledger rows with no invoice
PO_PROBABILITY = 0.6
GST_FREE_PROBABILITY = 0.06
DATE_START = date(2026, 1, 5)
DATE_END = date(2026, 10, 30)
TEMPLATES = ("A", "B", "C", "D")


@dataclass(eq=False)
class Doc:
    plant: Plant | None
    vendor: Vendor
    fields: InvoiceFields
    printed_vendor_name: str
    vendor_address: list[str]
    template: str = "A"
    date_format: str = "dmy_slash"
    degraded: bool = False
    degrade_params: dict | None = None
    duplicate_of: "Doc | None" = None
    doc_id: str = ""
    split: str = ""
    outcome: Outcome | None = None
    note: str = ""
    severity: int | None = None  # hard profile only: 0 clean render to 3 severe scan
    hard: dict | None = None  # hard profile only: labels, distractors, number format, annotation


@dataclass
class Dataset:
    seed: int
    docs: list[Doc]
    ledger: list[LedgerRow]
    vendors: list[Vendor]
    unknown_vendors: list[Vendor] = field(default_factory=list)


# ------------------------------------------------------------- primitives

def _money(x: float | Decimal) -> Decimal:
    return Decimal(str(x)).quantize(CENTS, rounding=ROUND_HALF_UP)


def _random_date(rng: random.Random, swappable: bool = False) -> date:
    span = (DATE_END - DATE_START).days
    while True:
        d = DATE_START + timedelta(days=rng.randint(0, span))
        if not swappable or (d.day <= 12 and d.day != d.month):
            return d


def _line_items(rng: random.Random, category: str) -> list[LineItem]:
    pool = rng.sample(ITEMS[category], len(ITEMS[category]))
    n = rng.randint(1, 8)  # spec section 2: cap at 8 lines so the invoice fits one page
    lines: list[LineItem] = []
    for i in range(n):
        desc, lo, hi, per_unit = pool[i % len(pool)]
        if i >= len(pool):
            desc = f"{desc} (additional)"
        if per_unit:
            qty = Decimal(rng.randint(1, 12))
            price = _money(rng.uniform(lo, hi))
            lines.append(LineItem(description=desc, quantity=qty, unit_price=price, amount=_money(qty * price)))
        else:
            lines.append(LineItem(description=desc, quantity=None, unit_price=None, amount=_money(rng.uniform(lo, hi))))
    return lines


class _Numbers:
    """Unique invoice and PO numbers, deterministic per seed."""

    def __init__(self, rng: random.Random) -> None:
        self.rng = rng
        self.styles: dict[str, str] = {}
        self.po_next = rng.randint(40000, 60000)

    def invoice(self, v: Vendor) -> str:
        style = self.styles.setdefault(v.name, self.rng.choice(["prefix_dash", "inv_zero", "prefix_plain"]))
        v.next_number += self.rng.randint(1, 37)
        n = v.next_number
        if style == "prefix_dash":
            return f"{v.prefix}-{n}"
        if style == "inv_zero":
            return f"INV-{n:06d}"
        return f"{v.prefix}{n}"

    def po(self) -> str:
        self.po_next += self.rng.randint(1, 90)
        return f"PO-{self.po_next}"


PROFILES = ("default", "hard")


class Builder:
    def __init__(self, seed: int, n: int, profile: str = "default") -> None:
        if profile not in PROFILES:
            raise ValueError(f"unknown profile {profile!r}, choose from {', '.join(PROFILES)}")
        self.seed = seed
        self.n = n
        self.hard = profile == "hard"
        self.rng = random.Random(seed)
        self.vendors, self.unknown = build_vendors(self.rng)
        self.au = [v for v in self.vendors if not v.is_foreign]
        self.foreign = [v for v in self.vendors if v.is_foreign]
        if self.hard:
            # The EUR vendor exists only in the hard profile and draws from its own stream.
            from docagent.generator import hard

            eur = hard.eur_vendor(seed, self.vendors, self.unknown)
            self.vendors.append(eur)
            self.foreign = [eur, *self.foreign]
        self.numbers = _Numbers(self.rng)
        self.used_totals: dict[str, list[Decimal]] = {}
        self.used_abns = [v.abn for v in self.vendors + self.unknown if v.abn]
        self.ledger: list[LedgerRow] = []
        self.docs: list[Doc] = []
        self.variant_idx: dict[str, int] = {}

    # --------------------------------------------------------- base pieces

    def _fresh_abn(self) -> str:
        while True:
            abn = random_valid_abn(self.rng)
            if abn not in self.used_abns:
                self.used_abns.append(abn)
                return abn

    def _unique_lines(self, v: Vendor, gst_free: bool,
                      min_total: Decimal) -> tuple[list[LineItem], Decimal, Decimal, Decimal]:
        """Lines and totals, with a total no other invoice or row of this vendor uses."""
        used = self.used_totals.setdefault(v.name, [])
        while True:
            lines = _line_items(self.rng, v.category)
            subtotal = sum((li.amount for li in lines), Decimal("0"))
            gst = Decimal("0.00") if (v.is_foreign or gst_free) else _money(subtotal * GST_RATE)
            total = subtotal + gst
            if total < min_total:
                continue
            # Keep a $2 gap so small planted ledger shifts can never collide.
            if all(abs(total - t) > Decimal("2.00") for t in used):
                used.append(total)
                return lines, subtotal, gst, total

    def _base_invoice(self, v: Vendor, *, swappable: bool = False, gst_free: bool = False,
                      force_po: bool | None = None, force_qty_line: bool = False,
                      min_total: Decimal = Decimal("0")) -> InvoiceFields:
        lines, subtotal, gst, total = self._unique_lines(v, gst_free, min_total)
        if force_qty_line and not any(li.quantity is not None for li in lines):
            li = lines[0]
            lines[0] = LineItem(description=li.description, quantity=Decimal(1), unit_price=li.amount, amount=li.amount)
        inv_date = _random_date(self.rng, swappable)
        due = inv_date + timedelta(days=self.rng.choice([7, 14, 14, 30, 30]))
        has_po = self.rng.random() < PO_PROBABILITY if force_po is None else force_po
        return InvoiceFields(
            vendor_name=v.name,
            abn=v.abn,
            invoice_number=self.numbers.invoice(v),
            invoice_date=inv_date,
            due_date=due,
            currency=v.currency,
            subtotal=subtotal,
            gst=gst,
            total=total,
            po_number=self.numbers.po() if has_po else None,
            line_items=lines,
        )

    def _ledger_row(self, v: Vendor, inv: InvoiceFields) -> LedgerRow:
        return LedgerRow(
            vendor=v.name,
            abn=v.abn,
            invoice_number=inv.invoice_number,
            invoice_date=inv.invoice_date,
            due_date=inv.due_date,
            currency=v.currency,
            amount=inv.total,
            gst=inv.gst,
            po_number=inv.po_number,
            status=self.rng.choice(["open", "approved"]),
        )

    # ---------------------------------------------------------- doc types

    def _clean(self, v: Vendor) -> Doc:
        gst_free = not v.is_foreign and self.rng.random() < GST_FREE_PROBABILITY
        inv = self._base_invoice(v, gst_free=gst_free)
        self.ledger.append(self._ledger_row(v, inv))
        return Doc(None, v, inv, v.name, v.address, note="clean, ledger row matches exactly")

    def _next_variant(self, v: Vendor, variants: list[str]) -> str:
        i = self.variant_idx.get(v.name, 0)
        self.variant_idx[v.name] = i + 1
        return variants[i % len(variants)]

    def _pick(self, pool: list[Vendor], counter: dict[str, int], key: str) -> Vendor:
        i = counter.get(key, 0)
        counter[key] = i + 1
        return pool[i % len(pool)]

    def _planted(self, p: Plant, counter: dict[str, int]) -> Doc | None:
        """Build one planted doc. Duplicates are handled later and return None."""
        rng = self.rng
        if p.kind == "duplicate":
            return None

        if p.currency != "AUD":
            v = next(x for x in self.foreign if x.currency == p.currency)
        elif p.kind == "vendor_borderline":
            v = self._pick([x for x in self.au if x.borderline_variants], counter, p.kind)
        elif p.kind == "vendor_variant_ok":
            v = self._pick([x for x in self.au if x.ok_variants], counter, p.kind)
        elif p.kind == "unknown_vendor":
            v = self._pick(self.unknown, counter, p.kind)
        else:
            v = rng.choice(self.au)

        inv = self._base_invoice(
            v,
            swappable=p.kind == "date_swap",
            force_po=True if p.kind in ("po_different", "po_missing_invoice", "po_missing_ledger") else None,
            force_qty_line=p.kind == "ic_qty",
            # Amount and GST shifts need room so the ledger value stays positive.
            min_total=Decimal("150") if p.kind in ("ledger_amount", "ledger_gst") else Decimal("0"),
        )
        row = self._ledger_row(v, inv)
        printed = v.name
        add_row = True

        k = p.kind
        if k == "ledger_amount":
            row.amount = inv.total + p.param
        elif k == "ledger_gst":
            row.gst = inv.gst + p.param
        elif k == "invoice_abn":
            inv.abn = self._fresh_abn()
        elif k == "ledger_currency":
            row.currency = p.param
        elif k == "po_different":
            row.po_number = self.numbers.po()
        elif k == "po_missing_invoice":
            inv.po_number = None
        elif k == "po_missing_ledger":
            row.po_number = None
        elif k == "invoice_number_variant":
            row.invoice_number = _separator_variant(inv.invoice_number, p.param)
        elif k == "ledger_date":
            row.invoice_date = inv.invoice_date + timedelta(days=p.param)
        elif k == "date_swap":
            d = inv.invoice_date
            row.invoice_date = date(d.year, d.day, d.month)
        elif k == "near_duplicate":
            sibling = row.model_copy()
            sibling.invoice_number = self.numbers.invoice(v)
            sibling.invoice_date = inv.invoice_date + timedelta(days=p.param)
            sibling.po_number = None
            self.ledger.append(sibling)
        elif k == "unknown_vendor":
            add_row = False
        elif k == "vendor_borderline":
            printed = self._next_variant(v, v.borderline_variants)
        elif k == "vendor_variant_ok":
            printed = self._next_variant(v, v.ok_variants)
        elif k == "not_in_ledger":
            # The vendor must be known, so give it one other ledger row with no invoice.
            add_row = False
            other = self._base_invoice(v)
            self.ledger.append(self._ledger_row(v, other))
        elif k == "cancelled":
            row.status = "cancelled"
        elif k == "ic_total":
            inv.total = inv.total + p.param
        elif k == "ic_gst_rate":
            inv.gst = _money(inv.subtotal * Decimal("0.125"))
            inv.total = inv.subtotal + inv.gst
            row.amount, row.gst = inv.total, inv.gst
        elif k == "ic_abn":
            bad = list(v.abn)
            while is_valid_abn("".join(bad)):
                bad[-1] = str((int(bad[-1]) + 1) % 10)
            inv.abn = "".join(bad)
        elif k == "ic_lines":
            li = inv.line_items[-1]
            inv.line_items[-1] = LineItem(description=li.description, quantity=None, unit_price=None,
                                          amount=li.amount + Decimal("15.00"))
        elif k == "ic_qty":
            i = next(j for j, li in enumerate(inv.line_items) if li.quantity is not None)
            li = inv.line_items[i]
            inv.line_items[i] = LineItem(description=li.description, quantity=li.quantity,
                                         unit_price=li.unit_price + Decimal("1.00"), amount=li.amount)
        elif k == "ic_due":
            inv.due_date = inv.invoice_date - timedelta(days=5)
        else:
            raise ValueError(f"unknown plant kind {k}")

        inv.vendor_name = printed
        if add_row:
            self.ledger.append(row)
        return Doc(p, v, inv, printed, v.address, note=p.note)

    def _noise_rows(self, count: int) -> None:
        for _ in range(count):
            v = self.rng.choice(self.vendors)
            inv = self._base_invoice(v)
            self.ledger.append(self._ledger_row(v, inv))

    # --------------------------------------------------------------- build

    def build(self) -> Dataset:
        rng = self.rng
        n = self.n
        if self.hard:
            from docagent.generator import hard

            plants = hard.select_plants(self.seed, n)
            k = len(plants)
        else:
            all_plants = ordered_plants()
            k = min(round(n * PLANT_FRACTION), n)
            plants = [all_plants[i % len(all_plants)] for i in range(k)]
        dup_plants = [p for p in plants if p.kind == "duplicate"]
        n_clean = n - k
        if dup_plants and n_clean < 1:
            raise ValueError("n too small: duplicates need at least one clean original")

        foreign_target = round(n * FOREIGN_FRACTION)
        foreign_planted = sum(1 for p in plants if p.currency != "AUD")
        foreign_clean = max(0, min(n_clean - len(dup_plants), foreign_target - foreign_planted))

        counter: dict[str, int] = {}
        clean_docs = [self._clean(self.foreign[i % len(self.foreign)]) for i in range(foreign_clean)]
        clean_docs += [self._clean(rng.choice(self.au)) for _ in range(n_clean - foreign_clean)]
        planted_docs = [d for p in plants if (d := self._planted(p, counter)) is not None]

        # Duplicates: a second PDF of an AUD clean original.
        originals = [d for d in clean_docs if not d.vendor.is_foreign]
        rng.shuffle(originals)
        for i, p in enumerate(dup_plants):
            orig = originals[i % len(originals)]
            planted_docs.append(Doc(p, orig.vendor, orig.fields.model_copy(deep=True),
                                    orig.printed_vendor_name, orig.vendor_address,
                                    duplicate_of=orig, note=p.note))

        self._noise_rows(max(1, round(n * NOISE_FRACTION)))

        docs = clean_docs + planted_docs
        rng.shuffle(docs)
        # A duplicate must come after its original in processing order.
        for d in docs:
            if d.duplicate_of is not None:
                i, j = docs.index(d.duplicate_of), docs.index(d)
                if j < i:
                    docs[i], docs[j] = docs[j], docs[i]

        degraded = set(rng.sample(range(n), round(n * DEGRADED_FRACTION)))
        for i, d in enumerate(docs):
            d.doc_id = f"doc_{i + 1:04d}"
            d.template = rng.choice(TEMPLATES)
            d.date_format = rng.choice(_DATE_FORMATS[d.template])
            d.degraded = i in degraded
            if d.duplicate_of is not None:
                d.note = f"{d.note} ({d.duplicate_of.doc_id})"

        # Scan parameters come from their own RNG and live in ground truth, so a
        # fields-only run writes exactly the same labels as a full render.
        deg_rng = random.Random(self.seed * 1_000_003 + 29)
        for d in docs:
            if d.degraded:
                d.degrade_params = degrade_params(deg_rng)
        if self.hard:
            # Severity, template, labels, distractors and annotations, each from its own stream.
            from docagent.generator import hard

            taken = {x for d in docs for x in (d.fields.invoice_number, d.fields.po_number) if x}
            taken |= {x for r in self.ledger for x in (r.invoice_number, r.po_number) if x}
            hard.decorate(docs, self.seed, taken)

        rng.shuffle(self.ledger)
        ds = Dataset(self.seed, docs, self.ledger, self.vendors, self.unknown)
        stratified_split(ds.docs, rng)
        _compute_ground_truth(ds)
        return ds


def _separator_variant(number: str, style: str) -> str:
    """Same characters, different separators, so only the spec 5 retry finds it."""
    m = re.match(r"^([A-Za-z]+)[\s\-/.]*(\d+)$", number)
    if not m:
        raise ValueError(f"cannot make a separator variant of {number!r}")
    prefix, digits = m.groups()
    sep = {"drop": "", "slash": "/", "dot": "."}[style]
    variant = f"{prefix}{sep}{digits}"
    if variant == number:  # already in that style, use a hyphen instead
        variant = f"{prefix}-{digits}"
    return variant


def degrade_params(rng: random.Random) -> dict:
    """Scan damage settings for one degraded document."""
    return {
        "rotation_deg": round(rng.uniform(0.4, 2.0) * rng.choice([-1, 1]), 2),
        "dpi": rng.choice([96, 110, 120, 130]),
        "noise_sigma": round(rng.uniform(8, 22), 1),
        "blur_radius": round(rng.uniform(0.3, 0.9), 2),
        "jpeg_quality": rng.randint(25, 55),
        "noise_seed": rng.getrandbits(32),
    }


_DATE_FORMATS = {
    "A": ["dmy_slash", "dmy_slash", "d_mon_y"],
    "B": ["d_mon_y", "d_mon_y", "dmy_slash"],
    "C": ["dmy_slash", "d_month_y"],
    "D": ["d_mon_y", "dmy_slash", "d_month_y"],
}


def stratum(decision: str, codes: list[str] | tuple[str, ...]) -> str:
    return decision if not codes else f"{decision}:{'+'.join(codes)}"


def _compute_ground_truth(ds: Dataset) -> None:
    """Expected outcomes from reference_rules, checked against plant intent.

    Each split is processed on its own, in doc_id order, which is how the eval
    will run it. The whole-run result must agree, so running dev, test or both
    gives the same labels.
    """
    full: list[Outcome] = []
    processed: list[InvoiceFields] = []
    for d in ds.docs:
        full.append(expected_outcome(d.fields, ds.ledger, processed))
        processed.append(d.fields)

    for split in ("dev", "test"):
        processed = []
        for d, whole in zip(ds.docs, full):
            if d.split != split:
                continue
            out = expected_outcome(d.fields, ds.ledger, processed)
            processed.append(d.fields)
            if (out.decision, out.reason_codes) != (whole.decision, whole.reason_codes):
                raise AssertionError(f"{d.doc_id}: split-only outcome {out} differs from full run {whole}")
            d.outcome = out

    for d in ds.docs:
        want = (d.plant.decision, list(d.plant.codes)) if d.plant else (MATCH, [])
        got = (d.outcome.decision, d.outcome.reason_codes)
        if got != want:
            name = d.plant.key if d.plant else "clean"
            raise AssertionError(f"{d.doc_id} ({name}): rules gave {got}, plant intended {want}")


def generate_dataset(seed: int, n: int, profile: str = "default") -> Dataset:
    return Builder(seed, n, profile).build()
