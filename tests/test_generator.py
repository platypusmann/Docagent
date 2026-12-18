"""Tests on a full generated dataset (seed 42, n 100, PDFs rendered once per session)."""

import hashlib
import json
import os
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path

import numpy as np
import pypdfium2 as pdfium
import pytest

from docagent.abn import is_valid_abn
from docagent.reference_rules import MATCH, internal_checks
from docagent.schema import InvoiceFields
from docagent.generator.build import generate_dataset, stratum
from docagent.generator.plants import PLANTS
from docagent.generator.render import fmt_money
from docagent.generator.__main__ import main
from docagent.generator.write import generate

PLANTABLE_CODES = {
    "amount_mismatch", "gst_mismatch", "abn_mismatch", "currency_mismatch", "po_mismatch",
    "date_drift", "date_swap", "duplicate", "near_duplicate", "unknown_vendor",
    "vendor_borderline", "not_in_ledger", "invoice_number_variant", "cancelled_in_ledger",
    "internal_check_failed",
}


@pytest.fixture(scope="session")
def out(tmp_path_factory):
    path = tmp_path_factory.mktemp("synthetic")
    ds = generate(42, 100, path)
    return path, ds


@pytest.fixture(scope="session")
def gt(out):
    path, _ = out
    return [json.loads(line) for line in (path / "ground_truth.jsonl").read_text(encoding="utf-8").splitlines()]


# ---------------------------------------------------------------- vendors and ABNs

def test_generated_abns_pass_checksum(out, gt):
    _, ds = out
    for v in ds.vendors + ds.unknown_vendors:
        assert (v.abn is None) == v.is_foreign
        if v.abn:
            assert is_valid_abn(v.abn)
    for rec in gt:
        f = rec["expected_fields"]
        if rec["planted"] == "ic3_abn_checksum":
            assert not is_valid_abn(f["abn"])
        elif f["currency"] == "AUD":
            assert is_valid_abn(f["abn"]), rec["doc_id"]
        else:
            assert f["abn"] is None and Decimal(f["gst"]) == 0


def test_about_ten_percent_foreign(gt):
    assert 8 <= sum(r["expected_fields"]["currency"] != "AUD" for r in gt) <= 12


# ------------------------------------------------------------------- internal checks

def test_clean_invoices_pass_all_six_internal_checks(gt):
    for rec in gt:
        if rec["planted"].startswith("ic") and rec["expected_decision"] != MATCH:
            continue
        checks = internal_checks(InvoiceFields(**rec["expected_fields"]))
        assert len(checks) == 6
        assert all(c.passed for c in checks), (rec["doc_id"], [c.name for c in checks if not c.passed])


# ------------------------------------------------------------------- planted outcomes

def test_every_planted_type_gets_its_intended_outcome(gt):
    by_key = {p.key: p for p in PLANTS}
    seen = set()
    for rec in gt:
        if rec["planted"] == "clean":
            assert (rec["expected_decision"], rec["expected_reason_codes"]) == (MATCH, [])
            continue
        p = by_key[rec["planted"]]
        assert rec["expected_decision"] == p.decision, rec["doc_id"]
        assert rec["expected_reason_codes"] == list(p.codes), rec["doc_id"]
        seen.add(p.key)
    assert seen == set(by_key), f"plants missing at n=100: {set(by_key) - seen}"


def test_every_plantable_reason_code_present(gt):
    codes = {c for rec in gt for c in rec["expected_reason_codes"]}
    assert codes == PLANTABLE_CODES


def test_review_and_mismatch_bands_both_present(gt):
    for code in ("amount_mismatch", "gst_mismatch", "date_drift", "po_mismatch"):
        decisions = {r["expected_decision"] for r in gt if code in r["expected_reason_codes"]}
        assert decisions == {"human_review", "mismatch"}, code


def test_band_edges_planted_on_both_sides(gt):
    decided = {r["planted"]: r["expected_decision"] for r in gt}
    assert decided["amount_plus_1c"] == "match"
    assert decided["amount_minus_2c"] == "human_review"
    assert decided["amount_plus_100c"] == "human_review"
    assert decided["amount_minus_101c"] == "mismatch"
    assert decided["gst_minus_1c"] == "match"
    assert decided["gst_plus_101c"] == "mismatch"
    assert decided["date_drift_minus_3"] == "human_review"
    assert decided["date_drift_plus_4"] == "mismatch"
    assert decided["near_dup_7_days"] == "human_review"
    assert decided["near_dup_8_days"] == "match"
    assert decided["ic1_total_off_1c"] == "match"
    assert decided["ic1_total_off_2c"] == "human_review"


def test_date_swap_only_with_day_12_or_under(gt):
    for rec in gt:
        if "date_swap" in rec["expected_reason_codes"]:
            d = rec["expected_fields"]["invoice_date"]
            day, month = int(d[8:10]), int(d[5:7])
            assert day <= 12 and day != month


def test_duplicates_follow_their_original(gt):
    order = {r["doc_id"]: i for i, r in enumerate(gt)}
    dups = [r for r in gt if r["planted"].startswith("duplicate")]
    assert dups
    for r in dups:
        orig = next(o for o in gt if o["doc_id"] == r["duplicate_of"])
        assert order[orig["doc_id"]] < order[r["doc_id"]]
        assert orig["expected_fields"] == r["expected_fields"]
        assert orig["expected_decision"] == MATCH


def test_about_half_clean_matches(gt):
    matches = sum(r["expected_decision"] == MATCH for r in gt)
    assert 45 <= matches <= 60


def test_ledger_has_noise_rows(out, gt):
    _, ds = out
    invoice_keys = {(r["expected_fields"]["invoice_number"]) for r in gt}
    orphan_rows = [r for r in ds.ledger if r.invoice_number not in invoice_keys]
    assert len(orphan_rows) >= 10


# ------------------------------------------------------------------------ determinism

def test_same_seed_identical_ledger_and_ground_truth(tmp_path):
    a, b, c = tmp_path / "a", tmp_path / "b", tmp_path / "c"
    generate(7, 100, a, render=False)
    generate(7, 100, b, render=False)
    generate(8, 100, c, render=False)
    for name in ("ledger.csv", "ground_truth.jsonl", "manifest.json"):
        assert (a / name).read_bytes() == (b / name).read_bytes(), name
    assert (a / "ledger.csv").read_bytes() != (c / "ledger.csv").read_bytes()


def test_same_seed_identical_pdfs(out, tmp_path):
    path, _ = out
    again = tmp_path / "again"
    generate(42, 100, again)
    for pdf in sorted((path / "invoices").glob("*.pdf")):
        assert pdf.read_bytes() == (again / "invoices" / pdf.name).read_bytes(), pdf.name


def test_fields_only_matches_full_run(out, tmp_path):
    full, _ = out
    lean = tmp_path / "lean"
    main(["--seed", "42", "--n", "100", "--out", str(lean), "--fields-only"])
    assert not (lean / "invoices").exists()
    for name in ("ledger.csv", "ground_truth.jsonl", "manifest.json"):
        assert (lean / name).read_bytes() == (full / name).read_bytes(), name


def test_n_1000_covers_every_plantable_code_20_times():
    ds = generate_dataset(42, 1000)
    counts = Counter(code for d in ds.docs for code in d.outcome.reason_codes)
    assert set(counts) == PLANTABLE_CODES
    short = {c: k for c, k in counts.items() if k < 20}
    assert not short, short
    for d in ds.docs:
        assert 1 <= len(d.fields.line_items) <= 8


def test_separator_variants_differ_only_in_separators(out, gt):
    from docagent.reference_rules import strip_separators
    _, ds = out
    for rec in gt:
        if rec["planted"].startswith("inv_no_variant"):
            number = rec["expected_fields"]["invoice_number"]
            hits = [r.invoice_number for r in ds.ledger
                    if strip_separators(r.invoice_number) == strip_separators(number)]
            assert len(hits) == 1 and hits[0] != number, (rec["doc_id"], hits)


@pytest.mark.parametrize("seed", [1, 2, 3, 99, 2026])
def test_other_seeds_build_and_verify(seed):
    # generate_dataset raises if any outcome disagrees with its plant.
    ds = generate_dataset(seed, 100)
    assert len(ds.docs) == 100


@pytest.mark.parametrize("n", [20, 50, 250])
def test_other_sizes_build(n):
    assert len(generate_dataset(42, n).docs) == n


# ------------------------------------------------------------------------------ PDFs

def test_every_pdf_is_one_page_with_at_most_8_lines(out, gt):
    path, _ = out
    assert len(list((path / "invoices").glob("*.pdf"))) == len(gt) == 100
    for rec in gt:
        assert 1 <= len(rec["expected_fields"]["line_items"]) <= 8
        pdf = pdfium.PdfDocument(str(path / rec["file"]))
        assert len(pdf) == 1, rec["doc_id"]
        pdf.close()


def test_vector_pdfs_print_the_ground_truth_values(out, gt):
    path, _ = out
    for rec in gt:
        if rec["degraded"]:
            continue
        f = rec["expected_fields"]
        pdf = pdfium.PdfDocument(str(path / rec["file"]))
        text = pdf[0].get_textpage().get_text_range()
        pdf.close()
        assert f["invoice_number"] in text, rec["doc_id"]
        assert fmt_money(Decimal(f["total"]), f["currency"]) in text, rec["doc_id"]
        for li in f["line_items"]:
            assert fmt_money(Decimal(li["amount"]), f["currency"]) in text, rec["doc_id"]


def test_degraded_pdfs_are_image_only(out, gt):
    path, _ = out
    degraded = [r for r in gt if r["degraded"]]
    assert len(degraded) == 15
    for rec in degraded:
        assert rec["degrade_params"]["rotation_deg"] != 0
        pdf = pdfium.PdfDocument(str(path / rec["file"]))
        assert pdf[0].get_textpage().get_text_range().strip() == ""
        pdf.close()


def test_templates_and_date_formats_vary(gt):
    assert {r["template"] for r in gt} == {"A", "B", "C", "D"}
    assert {r["date_format"] for r in gt} == {"dmy_slash", "d_mon_y", "d_month_y"}


# ----------------------------------------------------------------------------- split

def test_split_roughly_60_40_without_overlap(gt):
    dev = {r["doc_id"] for r in gt if r["split"] == "dev"}
    test = {r["doc_id"] for r in gt if r["split"] == "test"}
    assert not dev & test
    assert len(dev) + len(test) == len(gt) == len({r["doc_id"] for r in gt})
    assert 55 <= len(dev) <= 65


def test_split_is_stratified(gt):
    per = defaultdict(Counter)
    for r in gt:
        per[stratum(r["expected_decision"], r["expected_reason_codes"])][r["split"]] += 1
    for name, c in per.items():
        if sum(c.values()) >= 2:
            assert c["dev"] >= 1 and c["test"] >= 1, (name, dict(c))
        assert c["dev"] >= c["test"], (name, dict(c))


def test_duplicate_pairs_share_a_split(gt):
    split = {r["doc_id"]: r["split"] for r in gt}
    for r in gt:
        if r["duplicate_of"]:
            assert split[r["doc_id"]] == split[r["duplicate_of"]]


# -------------------------------------------------- regression against the recorded datasets
# tests/fixtures/generator_regression.json holds SHA-256 hashes of data/synthetic (seed 42, n 100),
# data/synthetic_n1000 and data/synthetic_n5000 as generated before the hard profile existed, plus a
# hash of every rendered page's pixels. Pixels, not PDF bytes, so the check is about what is printed.

REGRESSION = json.loads((Path(__file__).parent / "fixtures" / "generator_regression.json").read_text(encoding="utf-8"))


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def page_pixel_hash(pdf_path: Path) -> str:
    pdf = pdfium.PdfDocument(pdf_path.read_bytes())
    page = pdf[0]
    img = page.render(scale=1.0).to_pil().convert("L")
    page.close()
    pdf.close()
    return hashlib.sha256(np.asarray(img).tobytes() + repr(img.size).encode()).hexdigest()


def test_default_profile_reproduces_the_recorded_seed_42_dataset(out):
    path, _ = out
    rec = REGRESSION["synthetic"]
    assert (rec["seed"], rec["n"]) == (42, 100)
    for name, digest in rec["files"].items():
        assert _sha(path / name) == digest, name


def test_default_profile_reproduces_every_recorded_page_pixel(out):
    path, _ = out
    pages = REGRESSION["synthetic"]["page_pixels"]
    assert len(pages) == 100
    bad = [doc for doc, digest in pages.items() if page_pixel_hash(path / "invoices" / f"{doc}.pdf") != digest]
    assert bad == []


@pytest.mark.skipif(os.environ.get("DOCAGENT_SLOW_TESTS") != "1",
                    reason="n=1000 and n=5000 take about 6 minutes, set DOCAGENT_SLOW_TESTS=1")
@pytest.mark.parametrize("name", ["synthetic_n1000", "synthetic_n5000"])
def test_default_profile_reproduces_the_large_fields_only_datasets(name, tmp_path):
    rec = REGRESSION[name]
    generate(rec["seed"], rec["n"], tmp_path, render=False)
    for f, digest in rec["files"].items():
        assert _sha(tmp_path / f) == digest, f
