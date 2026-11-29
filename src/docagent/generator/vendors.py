"""Fictional vendors. None of these are meant to be real companies.

ABNs are random digits that pass the checksum, drawn from the seeded RNG.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field

from docagent.abn import random_valid_abn
from docagent.reference_rules import VENDOR_MATCH_MIN, VENDOR_REVIEW_MIN, vendor_score


@dataclass
class Vendor:
    name: str  # canonical name, as stored in the ledger
    currency: str
    abn: str | None
    address: list[str]
    category: str
    prefix: str  # invoice number prefix
    ok_variants: list[str] = field(default_factory=list)  # score 90+, should still match
    borderline_variants: list[str] = field(default_factory=list)  # score 75 to 89
    next_number: int = 0

    @property
    def is_foreign(self) -> bool:
        return self.currency != "AUD"


# name, category, prefix, ok variants, borderline variants
_AU = [
    ("Southern Cross Plumbing Pty Ltd", "trades", "SCP", ["Southern Cross Plumbing Ltd"], []),
    ("Wattlebird Office Supplies Pty Ltd", "office", "WOS", ["Wattlebird Ofc Supplies"], []),
    ("Bluegum Data Services Pty Ltd", "it", "BGD", [], ["Bluegum Data Svcs", "Blue Gum Data Services"]),
    ("Kookaburra Catering Co Pty Ltd", "catering", "KCC", ["Kookaburra Catering"], []),
    ("Ironbark Electrical & Data Pty Ltd", "trades", "IED", ["Ironbark Electrical and Data"], []),
    ("Platypus Print Works Pty Ltd", "print", "PPW", ["Platypus Printworks"], []),
    ("Harbourline Logistics Pty Ltd", "logistics", "HLL", [], ["Harbourline Logistics Services"]),
    ("Riverbend Consulting Group Pty Ltd", "consulting", "RCG", [], ["Riverbend Consulting"]),
    ("Tallowwood Joinery Pty Ltd", "trades", "TWJ", [], ["Tallowwood Joinery & Fitout"]),
    ("Saltbush Cleaning Services Pty Ltd", "cleaning", "SBC", [], []),
    ("Coolabah Couriers Pty Ltd", "logistics", "CCR", [], []),
    ("Mallee Analytics Pty Ltd", "consulting", "MAN", [], []),
    ("Lyrebird Security Systems Pty Ltd", "it", "LSS", [], []),
    ("Banksia Facilities Management Pty Ltd", "cleaning", "BFM", [], []),
    ("Quokka Stationery Ltd", "office", "QST", [], []),
    ("Waratah Fleet Services Pty Ltd", "logistics", "WFS", [], []),
    ("Emu Plains Hardware Pty Ltd", "trades", "EPH", [], []),
    ("Jacaranda Event Hire Pty Ltd", "catering", "JEH", [], []),
    ("Currawong Software Pty Ltd", "it", "CWS", [], []),
    ("Spinifex Legal Pty Ltd", "consulting", "SPL", [], []),
    ("Bottlebrush Marketing Pty Ltd", "print", "BBM", [], []),
    ("Numbat Network Solutions Pty Ltd", "it", "NNS", [], []),
    ("Grevillea Garden Care Pty Ltd", "cleaning", "GGC", [], []),
    ("Possum Valley Water Co Pty Ltd", "catering", "PVW", [], []),
    ("Echidna Engineering Pty Ltd", "trades", "EEN", [], []),
    ("Cassowary Training Pty Ltd", "consulting", "CTR", [], []),
    ("Brolga Freight Pty Ltd", "logistics", "BFR", [], []),
]

# name, currency, category, prefix, address, ok variants (suffix changes only)
_FOREIGN = [
    ("Larkspur Cloud Inc", "USD", "it", "LKC", ["410 Larkspur Avenue", "Portland OR 97205", "United States"],
     ["Larkspur Cloud, LLC"]),
    ("Hollowmere Research Ltd", "GBP", "consulting", "HMR", ["12 Fenwick Row", "Leeds LS1 4AB", "United Kingdom"],
     ["Hollowmere Research Limited"]),
    ("Kowhai Digital Ltd", "NZD", "it", "KWD", ["88 Tui Street", "Wellington 6011", "New Zealand"],
     ["Kowhai Digital Limited"]),
]

# Vendors that never appear in the ledger, for unknown_vendor plants.
_UNKNOWN = [
    ("Zircon Peak Fabrication Pty Ltd", "trades", "ZPF"),
    ("Obsidian Gate Media Pty Ltd", "print", "OGM"),
    ("Velvet Comet Imports Pty Ltd", "office", "VCI"),
    ("Marigold Axis Labs Pty Ltd", "it", "MAL"),
]

_STREETS = ["Collins St", "Swanston St", "Chapel St", "Sydney Rd", "Smith St", "High St",
            "Burke Rd", "Glenferrie Rd", "Lygon St", "Bridge Rd", "Victoria St", "Church St"]
_SUBURBS = [("Melbourne", "VIC", "3000"), ("Richmond", "VIC", "3121"), ("Brunswick", "VIC", "3056"),
            ("Geelong", "VIC", "3220"), ("Parramatta", "NSW", "2150"), ("Fortitude Valley", "QLD", "4006"),
            ("Fremantle", "WA", "6160"), ("Glenelg", "SA", "5045"), ("Hobart", "TAS", "7000"),
            ("Braddon", "ACT", "2612"), ("Footscray", "VIC", "3011"), ("Ballarat", "VIC", "3350")]


def _au_address(rng: random.Random) -> list[str]:
    suburb, state, pc = rng.choice(_SUBURBS)
    return [f"{rng.randint(1, 480)} {rng.choice(_STREETS)}", f"{suburb} {state} {pc}", "Australia"]


def build_vendors(rng: random.Random) -> tuple[list[Vendor], list[Vendor]]:
    """Return (ledger vendors, unknown vendors). ABNs are unique across both."""
    used: set[str] = set()

    def fresh_abn() -> str:
        while True:
            abn = random_valid_abn(rng)
            if abn not in used:
                used.add(abn)
                return abn

    known: list[Vendor] = []
    for name, cat, prefix, ok, border in _AU:
        known.append(Vendor(name, "AUD", fresh_abn(), _au_address(rng), cat, prefix,
                            list(ok), list(border), next_number=rng.randint(1000, 8000)))
    for name, cur, cat, prefix, addr, ok in _FOREIGN:
        known.append(Vendor(name, cur, None, list(addr), cat, prefix, list(ok), next_number=rng.randint(100, 900)))

    unknown = [Vendor(name, "AUD", fresh_abn(), _au_address(rng), cat, prefix,
                      next_number=rng.randint(1000, 8000)) for name, cat, prefix in _UNKNOWN]
    _check_variant_bands(known, unknown)
    return known, unknown


def _check_variant_bands(known: list[Vendor], unknown: list[Vendor]) -> None:
    """Fail loudly if a variant does not land in the band it is meant to test."""
    for v in known:
        for var in v.ok_variants:
            s = vendor_score(var, v.name)
            assert s >= VENDOR_MATCH_MIN, f"{var!r} scores {s:.1f}, expected 90+"
        for var in v.borderline_variants:
            s = vendor_score(var, v.name)
            assert VENDOR_REVIEW_MIN <= s < VENDOR_MATCH_MIN, f"{var!r} scores {s:.1f}, expected 75 to 89"
        others = [o for o in known if o is not v]
        for var in [v.name, *v.ok_variants, *v.borderline_variants]:
            for o in others:
                s = vendor_score(var, o.name)
                assert s < VENDOR_REVIEW_MIN, f"{var!r} collides with {o.name!r} at {s:.1f}"
    for u in unknown:
        best = max(vendor_score(u.name, k.name) for k in known)
        assert best < VENDOR_REVIEW_MIN, f"unknown vendor {u.name!r} scores {best:.1f} against the ledger"


CUSTOMERS = [
    ("Acacia Ridge Holdings Pty Ltd", ["Level 9, 120 Spencer St", "Melbourne VIC 3000"]),
    ("Tuart Bay Retail Group Pty Ltd", ["3/45 Albert Rd", "South Melbourne VIC 3205"]),
    ("Pelican Point Health Pty Ltd", ["210 Flinders Ln", "Melbourne VIC 3000"]),
]

ITEMS = {
    "trades": [("Labour, qualified tradesperson (hr)", 95, 145, True), ("Call out fee", 85, 160, False),
               ("Copper fittings kit", 18, 65, True), ("Materials and consumables", 40, 380, False),
               ("Site safety inspection", 150, 320, False), ("PVC conduit 4m", 9, 22, True)],
    "office": [("A4 copy paper, carton of 5 reams", 38, 52, True), ("Toner cartridge, black", 85, 140, True),
               ("Ergonomic chair", 290, 540, True), ("Desk organiser set", 18, 35, True),
               ("Delivery", 15, 45, False), ("Whiteboard markers, box of 12", 14, 24, True)],
    "it": [("Monthly managed services fee", 900, 2600, False), ("Laptop docking station", 210, 360, True),
           ("Cloud backup storage, 1 TB", 25, 60, True), ("Remote support (hr)", 120, 185, True),
           ("Firewall licence renewal", 450, 1400, False), ("Cat6 patch lead 2m", 6, 14, True)],
    "catering": [("Working lunch, per head", 22, 38, True), ("Barista coffee cart, half day", 380, 690, False),
                 ("Morning tea platter", 65, 120, True), ("Bottled water 600ml, case of 24", 18, 32, True),
                 ("Staffing, event attendant (hr)", 48, 70, True), ("Equipment hire", 120, 450, False)],
    "print": [("Business cards, 500 pack", 45, 95, True), ("A1 poster print", 28, 60, True),
              ("Design and artwork", 300, 1200, False), ("Brochure tri-fold, 1000 units", 380, 720, True),
              ("Courier delivery", 20, 55, False), ("Pull-up banner", 160, 290, True)],
    "logistics": [("Pallet freight, metro", 85, 180, True), ("Fuel levy", 12, 75, False),
                  ("Same day courier", 35, 95, True), ("Warehouse storage, per pallet week", 9, 18, True),
                  ("Tail lift surcharge", 45, 90, False), ("Interstate linehaul", 420, 1300, False)],
    "consulting": [("Professional services (hr)", 180, 420, True), ("Workshop facilitation, full day", 2200, 4800, False),
                   ("Report preparation", 900, 3600, False), ("Travel and disbursements", 80, 650, False),
                   ("Advisory retainer, monthly", 1500, 5500, False), ("Data review (hr)", 150, 260, True)],
    "cleaning": [("Office clean, weekly service", 260, 640, False), ("Window cleaning", 180, 520, False),
                 ("Sanitary service", 45, 120, True), ("Carpet steam clean (room)", 75, 140, True),
                 ("Consumables restock", 60, 240, False), ("Garden maintenance (hr)", 55, 85, True)],
}
