"""Hard profile: scans and layouts where Document Intelligence makes real mistakes.

Everything here runs only for profile hard. The default profile never imports
this module, so data/synthetic and the other default datasets draw exactly the
same random numbers as before. Each hard feature draws from its own named RNG
stream, so changing one feature never moves another.

Every decision is made at build time and written to ground truth, so a
fields-only run writes the same labels as a full render. The only thing the
renderer decides is where an annotation goes, and that is a pure function of
the page content.

Ground truth still assumes perfectly read fields. Every required field stays
legible to a person at every severity, see docs/spec.md section 8.
"""

from __future__ import annotations

import random
from collections import Counter
from datetime import timedelta
from typing import TYPE_CHECKING

from docagent.abn import normalise_abn
from docagent.reference_rules import MATCH, VENDOR_REVIEW_MIN, normalise_invoice_number, vendor_score
from docagent.generator.plants import PLANTS, Plant
from docagent.generator.vendors import Vendor

if TYPE_CHECKING:
    from docagent.generator.build import Doc

PROFILE = "hard"
PLANTED_FRACTION = 0.25
SEVERITY_MIX = {0: 0.20, 1: 0.30, 2: 0.30, 3: 0.20}
TEMPLATE_MIX = {"A": 0.15, "B": 0.15, "C": 0.15, "D": 0.15, "E": 0.20, "F": 0.20}
IC_STRATUM = "human_review:internal_check_failed"

DATE_FORMATS = {
    "A": ["dmy_slash", "dmy_slash", "d_mon_y"],
    "B": ["d_mon_y", "d_mon_y", "dmy_slash"],
    "C": ["dmy_slash", "d_month_y"],
    "D": ["d_mon_y", "dmy_slash", "d_month_y"],
    "E": ["dmy_slash", "d_mon_y"],
    "F": ["d_month_y", "d_mon_y"],
}
EUR_DATE_FORMAT = "dmy_dot"

# Fictional EUR vendor, only in the hard profile: name, currency, category, prefix, address.
EUR_VENDOR = ("Lindenhof Messtechnik GmbH", "EUR", "it", "LMT", ["Industriestrasse 14", "70565 Stuttgart", "Germany"])

# Label variants. A person can always tell which field is which: the invoice
# number may be Ref, so the PO label never uses Ref and the non-PO reference
# is then called Customer reference.
LABELS = {
    "invoice_no": ["Invoice No.", "Invoice #", "Invoice Number", "Ref", "Ref No.", "Tax Invoice No."],
    "date": ["Date", "Issued", "Invoice Date", "Date of issue", "Issue date"],
    "due": ["Due date", "Payment due", "Due", "Pay by"],
    "po": ["PO number", "Purchase order", "Your order no.", "Order No.", "PO"],
    "subtotal_aud": ["Subtotal", "Sub Total", "Amount excl. GST", "Total ex GST", "Net amount"],
    "subtotal_foreign": ["Subtotal", "Sub Total", "Net amount"],
    "gst": ["GST", "Tax", "GST (10%)", "Total GST", "Tax (GST)"],
    "total_aud": ["Total", "Amount due", "Total inc GST", "Balance due", "Total due"],
    "total_foreign": ["Total", "Amount due", "Balance due"],
    "abn": ["ABN", "A.B.N.", "ABN:"],
}
ABN_STYLES = ["spaces", "dots", "plain"]
REF_LABELS = ("Ref", "Ref No.")

NEAR_NUMBER_KINDS = ("customer_account", "job_number", "quote_number", "delivery_docket")
DISTRACTOR_LABELS = {
    "customer_account": ["Customer account", "Account No.", "Cust. acct"],
    "job_number": ["Job No.", "Job", "Job number"],
    "quote_number": ["Quote No.", "Quote", "Quotation"],
    "delivery_docket": ["Delivery docket", "Docket No.", "Delivery note"],
    "reference": ["Customer reference", "Your reference"],
    "bank": ["Bank", "EFT", "Pay to"],
}
DISTRACTOR_P = 0.5  # documents with any distractor, the rest are a comparison group with none
# Within a document that has distractors:
NEAR_NUMBER_P = 0.8  # 1 to 3 numbers near the invoice number
BANK_P = 0.5  # AUD only: BSB and account near the ABN
REFERENCE_P = 0.4  # a printed reference that is not the PO

STAMP_P = 0.6  # severity 3: rubber stamp, otherwise a handwriting style note
STAMP_WORDS = ["PAID", "RECEIVED", "ENTERED", "APPROVED"]
NOTE_WORDS = ["OK to pay", "Checked", "Approved", "Entered", "Query qty?"]
ANCHORS = ["invoice_number", "total", "invoice_date", "vendor_name"]
MONTHS3 = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]


def stream(seed: int, name: str) -> random.Random:
    """A named RNG stream. String seeds hash with SHA-512, so this is stable across runs and machines."""
    return random.Random(f"docagent-hard:{seed}:{name}")


def quotas(n: int, mix: dict) -> dict:
    """Exact counts for a mix by largest remainder. Ties go to the earlier key."""
    raw = {k: n * p for k, p in mix.items()}
    out = {k: int(v) for k, v in raw.items()}
    rest = n - sum(out.values())
    for k in sorted(mix, key=lambda k: (-(raw[k] - out[k]), list(mix).index(k)))[:rest]:
        out[k] += 1
    return out


def _stratum(p: Plant) -> str:
    return p.decision if not p.codes else f"{p.decision}:{'+'.join(p.codes)}"


# ---------------------------------------------------------------- build hooks

def eur_vendor(seed: int, known: list[Vendor], unknown: list[Vendor]) -> Vendor:
    name, cur, cat, prefix, addr = EUR_VENDOR
    rng = stream(seed, "vendor")
    v = Vendor(name, cur, None, list(addr), cat, prefix, next_number=rng.randint(100, 900))
    for o in known + unknown:
        s = vendor_score(v.name, o.name)
        assert s < VENDOR_REVIEW_MIN, f"{v.name!r} collides with {o.name!r} at {s:.1f}"
    return v


def select_plants(seed: int, n: int) -> list[Plant]:
    """About 25 percent planted anomalies, two per chosen stratum so each lands in dev and test.

    Plants meant to match (band edges) are not anomalies and are left out.
    internal_check_failed always takes part, with ic4_lines_sum first.
    """
    rng = stream(seed, "plants")
    k = round(n * PLANTED_FRACTION)
    by_stratum: dict[str, list[Plant]] = {}
    for p in PLANTS:
        if p.decision != MATCH:
            by_stratum.setdefault(_stratum(p), []).append(p)
    others = sorted(s for s in by_stratum if s != IC_STRATUM)
    order = [IC_STRATUM] + rng.sample(others, len(others))
    counts: Counter = Counter()
    left, i = k, 0
    while left >= 2:
        counts[order[i % len(order)]] += 2
        left -= 2
        i += 1
    if left:
        counts[IC_STRATUM] += 1
    plants: list[Plant] = []
    for s in order:
        if not counts[s]:
            continue
        members = rng.sample(by_stratum[s], len(by_stratum[s]))
        if s == IC_STRATUM:
            members.sort(key=lambda p: p.key != "ic4_lines_sum")
        plants += [members[j % len(members)] for j in range(counts[s])]
    return plants


def _assign(rng: random.Random, items: list, counts: dict) -> list:
    """Spread exact counts of values over items in random order."""
    values = [v for v, c in counts.items() for _ in range(c)]
    rng.shuffle(values)
    return values[: len(items)]


def _id(rng: random.Random, kind: str, d: "Doc") -> str:
    year = d.fields.invoice_date.year
    if kind == "customer_account":
        return rng.choice([f"ACC-{rng.randint(100000, 999999)}", f"C{rng.randint(10000, 99999)}",
                           f"{d.vendor.prefix}-CUST-{rng.randint(1000, 9999)}"])
    if kind == "job_number":
        return rng.choice([f"JOB-{rng.randint(1000, 99999)}", f"J{rng.randint(10000, 99999)}",
                           f"WO-{rng.randint(10000, 99999)}"])
    if kind == "quote_number":
        return rng.choice([f"Q-{year}-{rng.randint(100, 9999)}", f"QU{rng.randint(10000, 99999)}"])
    if kind == "delivery_docket":
        return rng.choice([f"DD{rng.randint(100000, 999999)}", f"DKT-{rng.randint(10000, 99999)}"])
    if kind == "reference":
        return rng.choice([f"PRJ-{rng.randint(10000, 99999)}", f"{rng.randint(4500000000, 4599999999)}",
                           f"REF {rng.randint(1000, 9999)}-{rng.randint(100, 999)}"])
    raise ValueError(kind)


def _scan_params(rng: random.Random, severity: int) -> dict | None:
    from docagent.generator.build import degrade_params  # the default scan, unchanged, for severity 1

    if severity == 0:
        return None
    if severity == 1:
        return {"severity": 1, **degrade_params(rng)}
    p = {
        "severity": severity,
        "rotation_deg": round(rng.uniform(1.0, 3.0) * rng.choice([-1, 1]), 2),
        "dpi": rng.choice([100, 110, 120, 130]),
        "blur_radius": round(rng.uniform(0.5, 1.0), 2),
        "jpeg_quality": rng.randint(14, 24),
        "noise_sigma": round(rng.uniform(8, 16), 1),
        "lighting": {"kind": rng.choice(["linear", "radial"]), "strength": round(rng.uniform(0.10, 0.22), 2),
                     "angle_deg": rng.randint(0, 359), "cx": round(rng.uniform(0.2, 0.8), 2),
                     "cy": round(rng.uniform(0.2, 0.8), 2)},
        "noise_seed": rng.getrandbits(32),
    }
    if severity == 3:
        p["perspective"] = [round(rng.uniform(0.004, 0.022), 4) * rng.choice([-1, 1]) for _ in range(8)]
        p["shadow"] = {"edge": rng.choice(["left", "right", "top", "bottom"]),
                       "depth": round(rng.uniform(0.30, 0.45), 2), "width": round(rng.uniform(0.12, 0.25), 2)}
        p["crease"] = {"orientation": rng.choice(["horizontal", "vertical"]), "pos": round(rng.uniform(0.3, 0.7), 3),
                       "tilt_px": rng.randint(-25, 25), "depth": round(rng.uniform(0.18, 0.30), 2)}
        y0 = round(rng.uniform(0.15, 0.70), 3)
        p["fade"] = {"y0": y0, "y1": round(y0 + rng.uniform(0.10, 0.22), 3),
                     "keep": round(rng.uniform(0.78, 0.88), 2)}
    return p


def _annotation(rng: random.Random, d: "Doc") -> dict:
    when = d.fields.invoice_date + timedelta(days=rng.randint(1, 20))
    if rng.random() < STAMP_P:
        word = rng.choice(STAMP_WORDS)
        return {"kind": "stamp", "text": word, "date": f"{when.day:02d} {MONTHS3[when.month - 1]} {when.year}",
                "anchor": rng.choice(ANCHORS), "rotation_deg": rng.randint(-15, 15),
                "color": rng.choice(["#b3261e", "#1d3f91", "#6a2c8c"])}
    initials = "".join(rng.choice("ABCDEFGHJKLMNPRSTW") for _ in range(2))
    return {"kind": "handwriting", "text": f"{rng.choice(NOTE_WORDS)} {initials} {when.day}/{when.month}",
            "date": None, "anchor": rng.choice(ANCHORS), "rotation_deg": rng.randint(-6, 6),
            "color": rng.choice(["#1a3a9c", "#222222"])}


def decorate(docs: list["Doc"], seed: int, taken_numbers: set[str]) -> None:
    """Severity, template, labels, distractors, number format and annotation for every document."""
    planted = [d for d in docs if d.plant is not None]
    clean = [d for d in docs if d.plant is None]
    sev_rng = stream(seed, "severity")
    total = quotas(len(docs), SEVERITY_MIX)
    in_planted = quotas(len(planted), SEVERITY_MIX)  # planted documents spread over every level
    in_clean = {s: total[s] - in_planted[s] for s in total}  # so the whole set hits the mix exactly
    for group, q in ((planted, in_planted), (clean, in_clean)):
        for d, s in zip(group, _assign(sev_rng, group, q)):
            d.severity = s

    tpl_rng = stream(seed, "template")
    for d, t in zip(docs, _assign(tpl_rng, docs, quotas(len(docs), TEMPLATE_MIX))):
        d.template = t
        d.date_format = EUR_DATE_FORMAT if d.fields.currency == "EUR" else tpl_rng.choice(DATE_FORMATS[t])

    lab_rng, dis_rng = stream(seed, "labels"), stream(seed, "distractors")
    ann_rng, scan_rng = stream(seed, "annotation"), stream(seed, "scan")
    taken = {normalise_invoice_number(x) for x in taken_numbers}
    for d in docs:
        aud = d.fields.currency == "AUD"
        labels = {
            "invoice_no": lab_rng.choice(LABELS["invoice_no"]),
            "date": lab_rng.choice(LABELS["date"]),
            "due": lab_rng.choice(LABELS["due"]),
            "po": lab_rng.choice(LABELS["po"]),
            "subtotal": lab_rng.choice(LABELS["subtotal_aud" if aud else "subtotal_foreign"]),
            "gst": lab_rng.choice(LABELS["gst"]),
            "total": lab_rng.choice(LABELS["total_aud" if aud else "total_foreign"]),
            "abn": lab_rng.choice(LABELS["abn"]),
        }
        if not aud:
            labels["total"] = f"{labels['total']} ({d.fields.currency})"
        abn_style = lab_rng.choice(ABN_STYLES)

        distractors: dict[str, dict] = {}

        def fresh(kind: str) -> str:
            while True:
                value = _id(dis_rng, kind, d)
                key = normalise_invoice_number(value)
                if key not in taken:
                    taken.add(key)
                    return value

        has = dis_rng.random() < DISTRACTOR_P
        if has and dis_rng.random() < NEAR_NUMBER_P:
            for kind in sorted(dis_rng.sample(NEAR_NUMBER_KINDS, dis_rng.randint(1, 3)), key=NEAR_NUMBER_KINDS.index):
                distractors[kind] = {"label": dis_rng.choice(DISTRACTOR_LABELS[kind]), "value": fresh(kind)}
        if has and aud and dis_rng.random() < BANK_P:
            bsb = f"{dis_rng.randint(10, 99):03d}-{dis_rng.randint(0, 999):03d}"
            acct = f"{dis_rng.randint(1000, 9999)} {dis_rng.randint(1000, 9999)}"
            distractors["bank"] = {"label": dis_rng.choice(DISTRACTOR_LABELS["bank"]), "bsb": bsb, "account": acct}
        if has and dis_rng.random() < REFERENCE_P:
            ref_label = ("Customer reference" if labels["invoice_no"] in REF_LABELS
                         else dis_rng.choice(DISTRACTOR_LABELS["reference"]))
            distractors["reference"] = {"label": ref_label, "value": fresh("reference")}

        d.degraded = d.severity >= 1
        d.degrade_params = _scan_params(scan_rng, d.severity)
        d.hard = {
            "labels": labels,
            "abn_style": abn_style,
            "distractors": distractors,
            "number_format": "comma_decimal" if d.fields.currency == "EUR" else "standard",
            "annotation": _annotation(ann_rng, d) if d.severity == 3 else None,
        }


def format_abn_style(abn: str, style: str) -> str:
    x = normalise_abn(abn)
    if style == "plain":
        return x
    sep = "." if style == "dots" else " "
    return sep.join([x[:2], x[2:5], x[5:8], x[8:]])


def manifest_extra(docs: list["Doc"]) -> dict:
    def count(f) -> dict:
        return dict(sorted(Counter(f(d) for d in docs).items()))

    return {
        "profile": PROFILE,
        "severity": count(lambda d: d.severity),
        "templates": count(lambda d: d.template),
        "currencies": count(lambda d: d.fields.currency),
        "planted": sum(d.plant is not None for d in docs),
        "with_distractors": sum(bool(d.hard["distractors"]) for d in docs),
        "comma_decimal": sum(d.hard["number_format"] == "comma_decimal" for d in docs),
        "annotations": count(lambda d: d.hard["annotation"]["kind"] if d.hard["annotation"] else "none"),
        "note": "hard profile, see docs/spec.md section 8. Ground truth assumes perfectly read fields.",
    }
