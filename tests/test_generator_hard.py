"""Hard profile (step 12b): mix, plants, labels, distractors, EUR, rendering. Fields-only except a few renders."""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from decimal import Decimal

import numpy as np
import pypdfium2 as pdfium
import pytest

from docagent.generator.build import generate_dataset, stratum
from docagent.generator.hard import (
    LABELS, REF_LABELS, format_abn_style, quotas, select_plants,
)
from docagent.generator.render import fmt_date, fmt_money
from docagent.generator.write import ground_truth_records, generate
from docagent.reference_rules import MATCH, internal_checks, normalise_invoice_number
from docagent.schema import InvoiceFields

SEED = 20261207
DEFAULT_KEYS = ["doc_id", "file", "split", "expected_fields", "expected_decision", "expected_reason_codes", "planted",
                "note", "template", "date_format", "degraded", "degrade_params", "duplicate_of"]
HARD_KEYS = ["profile", "severity", "labels", "abn_style", "distractors", "number_format", "annotation"]


@pytest.fixture(scope="module")
def ds():
    return generate_dataset(SEED, 100, "hard")


@pytest.fixture(scope="module")
def gt(ds):
    return ground_truth_records(ds)


# --------------------------------------------------------------------- mix

def test_severity_mix_is_exact_and_planted_documents_cover_every_level(gt):
    assert Counter(r["severity"] for r in gt) == {0: 20, 1: 30, 2: 30, 3: 20}
    assert {r["severity"] for r in gt if r["planted"] != "clean"} == {0, 1, 2, 3}
    for r in gt:
        assert r["degraded"] == (r["severity"] >= 1)
        assert (r["degrade_params"] is None) == (r["severity"] == 0)
        if r["severity"]:
            assert r["degrade_params"]["severity"] == r["severity"]


def test_template_mix_is_exact(gt):
    assert Counter(r["template"] for r in gt) == {"A": 15, "B": 15, "C": 15, "D": 15, "E": 20, "F": 20}


def test_quarter_planted_all_anomalies_each_in_dev_and_test(gt):
    planted = [r for r in gt if r["planted"] != "clean"]
    assert len(planted) == 25
    assert all(r["expected_decision"] != MATCH for r in planted)
    per = defaultdict(Counter)
    for r in planted:
        per[stratum(r["expected_decision"], r["expected_reason_codes"])][r["split"]] += 1
    for name, c in per.items():
        assert c["dev"] >= 1 and c["test"] >= 1, (name, dict(c))
    assert "ic4_lines_sum" in {r["planted"] for r in planted}


def test_plant_selection_is_deterministic_and_scales():
    assert [p.key for p in select_plants(SEED, 100)] == [p.key for p in select_plants(SEED, 100)]
    assert len(select_plants(SEED, 40)) == 10


def test_quotas_largest_remainder():
    assert quotas(25, {0: 0.2, 1: 0.3, 2: 0.3, 3: 0.2}) == {0: 5, 1: 8, 2: 7, 3: 5}
    assert sum(quotas(7, {"a": 0.5, "b": 0.5}).values()) == 7


def test_split_ratio_and_duplicates_follow_the_original_mechanism(gt):
    dev = sum(r["split"] == "dev" for r in gt)
    assert 55 <= dev <= 65
    split = {r["doc_id"]: r["split"] for r in gt}
    for r in gt:
        if r["duplicate_of"]:
            assert split[r["doc_id"]] == split[r["duplicate_of"]]


# --------------------------------------------------------------- consistency

def test_every_document_passes_its_own_internal_checks_unless_planted(gt):
    for r in gt:
        checks = internal_checks(InvoiceFields(**r["expected_fields"]))
        if r["expected_reason_codes"] == ["internal_check_failed"]:
            assert not all(c.passed for c in checks), r["doc_id"]
        else:
            assert all(c.passed for c in checks), (r["doc_id"], [c.name for c in checks if not c.passed])


def test_one_page_up_to_8_lines_and_about_ten_percent_foreign(gt):
    assert all(1 <= len(r["expected_fields"]["line_items"]) <= 8 for r in gt)
    assert 8 <= sum(r["expected_fields"]["currency"] != "AUD" for r in gt) <= 12


def test_eur_invoices_print_comma_decimals_and_dotted_dates(gt):
    eur = [r for r in gt if r["expected_fields"]["currency"] == "EUR"]
    assert 2 <= len(eur) <= 4
    for r in eur:
        assert r["number_format"] == "comma_decimal" and r["date_format"] == "dmy_dot"
        assert r["expected_fields"]["abn"] is None and Decimal(r["expected_fields"]["gst"]) == 0
    assert all(r["number_format"] == "standard" for r in gt if r["expected_fields"]["currency"] != "EUR")
    assert fmt_money(Decimal("1234.56"), "EUR", comma_decimal=True) == "1.234,56 €"
    assert fmt_money(Decimal("-0.50"), "EUR", comma_decimal=True) == "-0,50 €"


def test_ground_truth_keeps_every_default_key_and_adds_hard_tags(gt, tmp_path):
    for r in gt:
        assert list(r)[: len(DEFAULT_KEYS)] == DEFAULT_KEYS
        assert list(r)[len(DEFAULT_KEYS):] == HARD_KEYS and r["profile"] == "hard"
    plain = ground_truth_records(generate_dataset(42, 20))
    assert all(list(r) == DEFAULT_KEYS for r in plain)


# -------------------------------------------------------------- labels, distractors

def test_labels_vary_and_never_make_fields_ambiguous(gt):
    seen = defaultdict(set)
    for r in gt:
        lab = r["labels"]
        for k, v in lab.items():
            seen[k].add(v)
        assert not lab["po"].lower().startswith("ref")
        if lab["invoice_no"] in REF_LABELS and "reference" in r["distractors"]:
            assert r["distractors"]["reference"]["label"] == "Customer reference"
        if r["expected_fields"]["currency"] != "AUD":
            assert lab["total"].endswith(f"({r['expected_fields']['currency']})")
    assert len(seen["invoice_no"]) >= 4 and len(seen["gst"]) >= 3 and len(seen["total"]) >= 4
    assert {"Ref", "Ref No."} & seen["invoice_no"] and "Tax" in seen["gst"]


def test_abn_styles(gt):
    assert format_abn_style("51824753556", "dots") == "51.824.753.556"
    assert format_abn_style("51824753556", "spaces") == "51 824 753 556"
    assert format_abn_style("51 824 753 556", "plain") == "51824753556"
    assert {r["abn_style"] for r in gt if r["expected_fields"]["abn"]} == {"dots", "spaces", "plain"}


def test_distractors_never_equal_an_invoice_or_po_number(ds, gt):
    real = {normalise_invoice_number(x) for d in ds.docs for x in (d.fields.invoice_number, d.fields.po_number) if x}
    real |= {normalise_invoice_number(x) for row in ds.ledger for x in (row.invoice_number, row.po_number) if x}
    values = [v["value"] for r in gt for k, v in r["distractors"].items() if k != "bank"]
    assert values and not ({normalise_invoice_number(v) for v in values} & real)
    assert len(values) == len(set(values))
    kinds = Counter(k for r in gt for k in r["distractors"])
    assert set(kinds) == {"customer_account", "job_number", "quote_number", "delivery_docket", "bank", "reference"}
    assert all(r["expected_fields"]["currency"] == "AUD" for r in gt if "bank" in r["distractors"])
    assert 25 <= sum(bool(r["distractors"]) for r in gt) <= 75


def test_annotations_only_on_severity_3(gt):
    for r in gt:
        assert (r["annotation"] is not None) == (r["severity"] == 3)
    assert {r["annotation"]["kind"] for r in gt if r["annotation"]} == {"stamp", "handwriting"}


# --------------------------------------------------------------- determinism and CLI

def test_same_seed_same_labels_and_fields_only_matches_hard_manifest(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    generate(SEED, 100, a, render=False, profile="hard")
    generate(SEED, 100, b, render=False, profile="hard")
    for name in ("ledger.csv", "ground_truth.jsonl", "manifest.json"):
        assert (a / name).read_bytes() == (b / name).read_bytes(), name
    m = json.loads((a / "manifest.json").read_text())
    assert m["seed"] == SEED and m["profile"] == "hard" and m["severity"] == {"0": 20, "1": 30, "2": 30, "3": 20}


def test_unknown_profile_is_refused():
    with pytest.raises(ValueError):
        generate_dataset(SEED, 10, "nightmare")


# ------------------------------------------------------------------------ rendering

def _render(ds, doc_id):
    from docagent.generator.render_hard import render_hard_doc

    d = next(x for x in ds.docs if x.doc_id == doc_id)
    return d, render_hard_doc(d, customer_idx=0)


def _first(gt, **want):
    return next(r["doc_id"] for r in gt if all(r[k] == v for k, v in want.items()))


@pytest.mark.parametrize("template", ["E", "F"])
def test_new_templates_print_every_ground_truth_value_on_a_clean_render(ds, gt, template):
    d, pdf = _render(ds, _first(gt, severity=0, template=template))
    doc = pdfium.PdfDocument(pdf)
    assert len(doc) == 1
    text = doc[0].get_textpage().get_text_range()
    doc.close()
    f, comma = d.fields, d.hard["number_format"] == "comma_decimal"
    assert f.invoice_number in text and fmt_date(f.invoice_date, d.date_format) in text
    assert fmt_money(f.total, f.currency, comma) in text and fmt_money(f.subtotal, f.currency, comma) in text
    for li in f.line_items:
        assert fmt_money(li.amount, f.currency, comma) in text
    for v in d.hard["distractors"].values():
        if "value" in v:
            assert v["value"] in text


@pytest.mark.parametrize("severity", [1, 2, 3])
def test_scans_are_one_image_only_page_at_the_chosen_resolution(ds, gt, severity):
    d, pdf = _render(ds, _first(gt, severity=severity))
    doc = pdfium.PdfDocument(pdf)
    assert len(doc) == 1 and doc[0].get_textpage().get_text_range().strip() == ""
    w_pt = doc[0].get_width()
    img = doc[0].render(scale=d.degrade_params["dpi"] / 72).to_pil()
    doc.close()
    assert abs(w_pt - 595.3) < 2 and img.width == pytest.approx(595.3 * d.degrade_params["dpi"] / 72, abs=3)


def test_annotation_is_placed_clear_of_every_printed_character(ds, gt):
    from docagent.generator.render import render_vector
    from docagent.generator.render_hard import CLEARANCE, KEEP_OUT, _anchor_text, _View, annotation_size, \
        char_boxes, place_annotation

    for doc_id in [r["doc_id"] for r in gt if r["annotation"]][:6]:
        d = next(x for x in ds.docs if x.doc_id == doc_id)
        pdf = render_vector(d, 0)
        ann = d.hard["annotation"]
        cx, cy = place_annotation(pdf, ann, _anchor_text(d, _View(d, 0)), KEEP_OUT.get(d.template, []))
        w, h = annotation_size(ann)
        t = np.radians(ann["rotation_deg"])
        bw = abs(w * np.cos(t)) + abs(h * np.sin(t))
        bh = abs(w * np.sin(t)) + abs(h * np.cos(t))
        l, b, r, top = cx - bw / 2, cy - bh / 2, cx + bw / 2, cy + bh / 2
        for x0, y0, x1, y1 in char_boxes(pdf):
            assert r + CLEARANCE <= x0 + 1e-6 or l - CLEARANCE >= x1 - 1e-6 or \
                top + CLEARANCE <= y0 + 1e-6 or b - CLEARANCE >= y1 - 1e-6, doc_id
