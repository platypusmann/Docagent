"""Evaluation metrics on hand-computed examples, test split refusals and the cap sweep. Offline."""

from __future__ import annotations

import json
from pathlib import Path
from datetime import date
from decimal import Decimal as D

import pytest

from docagent import evaluate as ev
from docagent.evaluate import INVALID, DecisionRow, abstain_cause, decision_metrics, field_metrics, line_metrics, \
    norm_fields, norm_value, percentile, reason_code_metrics, rescue_counts, score_value, wilson
from docagent.replay import Collection
from test_collect_replay import Clients, collect, s, spec, write_dataset

# ------------------------------------------------------------------ scoring rules


def test_comparison_rules():
    assert norm_value("vendor_name", "Echidna Engineering Pty. Ltd.") == norm_value("vendor_name", "ECHIDNA ENGINEERING PTY LTD")
    assert norm_value("vendor_name", "Echidna") != norm_value("vendor_name", "Echidna Eng")
    assert norm_value("invoice_number", " wos-1001 ") == norm_value("invoice_number", "WOS-1001")
    assert norm_value("invoice_number", "WOS 1001") != norm_value("invoice_number", "WOS-1001")  # separators count
    assert norm_value("abn", "51 824 753 556") == "51824753556"
    assert norm_value("total", "1,234.50") == D("1234.5")
    assert norm_value("total", D("1234.50")) == norm_value("total", "1234.5")
    assert norm_value("invoice_date", "2026-03-09") == date(2026, 3, 9) == norm_value("invoice_date", date(2026, 3, 9))
    assert norm_value("invoice_date", "09/03/2026") is INVALID
    assert norm_value("total", "abc") is INVALID and norm_value("total", "") is None


def test_foreign_invoice_without_gst_scores_as_zero():
    f = norm_fields({"currency": "USD", "gst": None})
    assert f["gst"] == D("0")
    assert norm_fields({"currency": "AUD", "gst": None})["gst"] is None


def test_score_value_cases():
    assert score_value(None, None) == (0, 0, 0, 1)
    assert score_value(None, "x") == (0, 1, 0, 0)
    assert score_value("x", None) == (0, 0, 1, 0)
    assert score_value("x", "x") == (1, 0, 0, 0)
    assert score_value("x", "y") == (0, 1, 1, 0)  # wrong non-null: both a false positive and a false negative
    assert score_value(D("1"), INVALID) == (0, 1, 1, 0)


def _f(**kw):
    return norm_fields(kw)


def test_field_precision_and_recall():
    pairs = [
        (_f(vendor_name="Acme"), _f(vendor_name="ACME.")),  # tp
        (_f(vendor_name="Bolt"), _f(vendor_name="Colt")),  # fp and fn
        (_f(), _f()),  # tn
        (_f(vendor_name="Dart"), _f()),  # fn
    ]
    m = field_metrics(pairs)["vendor_name"]
    assert (m["tp"], m["fp"], m["fn"], m["tn"]) == (1, 1, 2, 1)
    assert m["correct"]["k"] == 2 and m["correct"]["n"] == 4
    assert m["precision"]["rate"] == 0.5 and m["recall"]["rate"] == pytest.approx(1 / 3)


def test_line_metrics_multiset():
    m = line_metrics([([D("200"), D("100")], [D("200"), D("50"), D("100")]),
                      ([D("100"), D("100")], [D("100")])])
    assert m["count_accuracy"]["k"] == 0
    assert (m["amount_precision"]["k"], m["amount_precision"]["n"]) == (3, 4)
    assert (m["amount_recall"]["k"], m["amount_recall"]["n"]) == (3, 4)


def test_rescue_and_harm_counts():
    c = rescue_counts([(False, True), (True, False), (True, True), (False, False), (False, True)])
    assert c == {"rescue": 2, "harm": 1, "both_right": 1, "both_wrong": 1, "n": 5}


ROWS = [
    DecisionRow("match", [], "match", [], None),
    DecisionRow("mismatch", ["po_mismatch"], "match", [], None),  # unsafe pass
    DecisionRow("human_review", ["near_duplicate"], "match", [], None),  # unsafe pass
    DecisionRow("match", [], "mismatch", ["date_drift"], None),  # false flag
    DecisionRow("match", [], "human_review", ["budget_exhausted"], "budget"),  # false review, abstained
    DecisionRow("match", [], "human_review", ["vendor_borderline"], None),  # false review
    DecisionRow("mismatch", ["po_mismatch"], "mismatch", ["po_mismatch"], None),
    DecisionRow("mismatch", ["duplicate"], "human_review", ["low_confidence"], "extraction"),
]


def test_decision_metrics_by_hand():
    m = decision_metrics(ROWS)
    assert m["unsafe_passes"] == 2 and m["false_flags"] == 1
    assert m["false_reviews"] == 2 and m["false_reviews_abstained"] == 1
    assert m["abstentions"] == {"extraction": 1, "budget_exhausted": 1}
    assert (m["accuracy_non_abstained"]["k"], m["accuracy_non_abstained"]["n"]) == (2, 6)
    assert (m["human_review_rate"]["k"], m["human_review_rate"]["n"]) == (3, 8)
    assert m["confusion"]["match"] == {"match": 1, "mismatch": 1, "human_review": 2, "none": 0}
    assert m["confusion"]["mismatch"] == {"match": 1, "mismatch": 1, "human_review": 1, "none": 0}
    assert m["confusion"]["human_review"] == {"match": 1, "mismatch": 0, "human_review": 0, "none": 0}


def test_both_f1_definitions_by_hand():
    m = decision_metrics(ROWS)
    mm = m["f1_mismatch_positive"]  # expected mismatch rows 2,7,8, predicted 4,7
    assert (mm["tp"], mm["fp"], mm["fn"]) == (1, 1, 2) and mm["f1"] == pytest.approx(0.4)
    nm = m["f1_not_match_positive"]  # expected not match 2,3,7,8, predicted not match 4,5,6,7,8
    assert (nm["tp"], nm["fp"], nm["fn"]) == (2, 3, 2) and nm["f1"] == pytest.approx(4 / 9)


def test_reason_codes_keep_abstentions_out_of_misses():
    r = reason_code_metrics(ROWS)
    assert (r["po_mismatch"]["expected"], r["po_mismatch"]["detected"], r["po_mismatch"]["missed"]) == (2, 1, 1)
    assert r["duplicate"]["abstained"] == 1 and r["duplicate"]["missed"] == 0 and r["duplicate"]["detection"]["n"] == 0
    assert r["date_drift"]["false_positive"] == 1
    assert r["budget_exhausted"]["runtime_only"] is True


def test_abstention_causes():
    assert abstain_cause("extraction", "human_review", ["budget_exhausted"]) == "budget"
    assert abstain_cause("extraction", "human_review", ["low_confidence"]) == "extraction"
    assert abstain_cause("matcher", "human_review", ["near_duplicate"]) is None
    assert abstain_cause("matcher", "match", []) is None


def test_wilson_interval():
    assert wilson(0, 0) is None
    lo, hi = wilson(5, 10)
    assert lo == pytest.approx(0.2366, abs=1e-4) and hi == pytest.approx(0.7634, abs=1e-4)
    lo, hi = wilson(0, 10)
    assert lo == 0.0 and hi == pytest.approx(0.2775, abs=1e-4)
    lo, hi = wilson(10, 10)
    assert hi == 1.0 and lo == pytest.approx(0.7225, abs=1e-4)
    assert ev.rate(3, 9)["small"] is True and ev.rate(3, 10)["small"] is False


def test_percentile_nearest_rank():
    assert percentile([4, 1, 3, 2], 50) == 2 and percentile([4, 1, 3, 2], 95) == 4 and percentile([], 50) is None


# --------------------------------------------------------------- whole run


@pytest.fixture
def dataset(tmp_path):
    specs = [spec(1), spec(2, conf=0.5), spec(3, t1={"gst": "35.00"}, expected="match"),
             spec(4, di_extra={"VendorName": s("Wattlebird Office Supplies Pty Ltd", 0.6)})]
    data = write_dataset(tmp_path, specs, splits={"doc_0004": "test"})
    rc, out = collect(tmp_path, data, Clients(tmp_path, specs))
    assert rc == 0, out
    return tmp_path / "col", data


def test_cap_sweep_moves_the_right_way(dataset):
    col_path, data = dataset
    summary, per_doc = ev.evaluate(Collection.load(col_path), data, "dev", [ev.make_policy("routed")], "0.05",
                                   ["0.012", "0.02", "0.036", "0.046"])
    rows = [r for r in summary["cap_sweep"] if r["policy"] == "routed"]
    exhausted = [r["budget_exhausted"] for r in rows]
    review = [r["human_review_rate"]["k"] for r in rows]
    cost = [r["mean_cost_usd"] for r in rows]
    # doc_0002 and doc_0003 need Tier 2. At the low caps doc_0002 (confidence only) falls back to Tier 1,
    # doc_0003 (GST check failure) is budget_exhausted.
    assert exhausted == [1, 1, 0, 0]
    assert review == sorted(review, reverse=True) and cost == sorted(cost)
    assert summary["documents_collected"] == 3  # doc_0004 is in test and never scored on dev
    assert [p["doc_id"] for p in per_doc] == ["doc_0001", "doc_0002", "doc_0003"]
    assert summary["guard"]["invariant_violations"] == {"exact": 0, "approx": 0}
    assert summary["guard"]["documents_over_cap"] == 0


def test_evaluate_scores_tiers_and_rescue(dataset):
    col_path, data = dataset
    summary, _ = ev.evaluate(Collection.load(col_path), data, "dev", [ev.make_policy(n) for n in ev.POLICIES],
                             "0.05", ["0.02"])
    t1 = summary["fields"]["tier1 (all documents)"]["gst"]
    assert (t1["correct"]["k"], t1["correct"]["n"]) == (2, 3)  # doc_0003 Tier 1 read GST wrong
    assert summary["rescue"]["all"] == {"rescue": 1, "harm": 0, "both_right": 2, "both_wrong": 0, "n": 3}
    assert summary["rescue"]["routed_escalated"]["n"] == 2
    assert summary["decisions"]["routed"]["agreement"]["k"] == 3
    assert summary["decisions"]["tier1_only"]["abstentions"]["extraction"] == 1
    md = ev.render(summary)
    assert "Small sample" in md and "## 9. Guard checks" in md and "small n" in md


# ------------------------------------------------------------- test discipline


@pytest.fixture
def final_paths(tmp_path, monkeypatch):
    monkeypatch.setattr(ev, "FINAL_ROOT", tmp_path / "results" / "test_final")
    monkeypatch.setattr(ev, "FINAL_CONFIG", tmp_path / "configs" / "final_eval.json")
    monkeypatch.setattr(ev, "EVAL_ROOT", tmp_path / "eval")
    return tmp_path


@pytest.fixture
def fake_collection(tmp_path):
    """A collection folder with just a manifest, enough for the refusal checks."""
    col = tmp_path / "fake_col"
    col.mkdir()
    (col / "manifest.json").write_text(json.dumps({"collection_id": "unit"}))
    return col


def run_main(capsys, *args, collection="nowhere"):
    rc = ev.main(["--collection", str(collection), *args])
    return rc, capsys.readouterr().out


def test_test_split_needs_final(final_paths, capsys):
    rc, out = run_main(capsys, "--split", "test")
    assert rc == 2 and "needs --final" in out


def test_split_all_is_refused(final_paths, capsys):
    rc, out = run_main(capsys, "--split", "all")
    assert rc == 2 and "--split all is not allowed" in out


def test_final_is_only_for_test(final_paths, capsys):
    rc, out = run_main(capsys, "--split", "dev", "--final")
    assert rc == 2 and "only for --split test" in out


def test_final_needs_a_real_collection(final_paths, capsys):
    rc, out = run_main(capsys, "--split", "test", "--final")
    assert rc == 2 and "keyed by collection" in out


def test_final_folder_and_marker_are_per_collection(final_paths):
    assert ev.final_dir("hard") == ev.FINAL_ROOT / "hard"
    assert ev.final_marker("main") == ev.FINAL_ROOT / "main" / ev.MARKER_NAME
    assert ev.final_dir("a/../b") == ev.FINAL_ROOT / "a_.._b"
    with pytest.raises(ValueError):
        ev.final_dir("..")


def test_final_needs_an_empty_folder(final_paths, fake_collection, capsys):
    ev.final_dir("unit").mkdir(parents=True)
    (ev.final_dir("unit") / "old.md").write_text("x")
    rc, out = run_main(capsys, "--split", "test", "--final", collection=fake_collection)
    assert rc == 2 and "not empty" in out


def test_second_final_run_is_refused(final_paths, fake_collection, capsys):
    marker = ev.final_marker("unit")
    marker.parent.mkdir(parents=True)
    marker.write_text(json.dumps({"time": "2027-02-01T00:00:00", "git_commit": "abc", "config_hash": "def"}))
    rc, out = run_main(capsys, "--split", "test", "--final", collection=fake_collection)
    assert rc == 2 and "already evaluated" in out and "second final run is not allowed" in out
    assert "collection unit" in out


def test_another_collections_marker_does_not_block(final_paths, fake_collection, capsys):
    other = ev.final_marker("some_other_collection")
    other.parent.mkdir(parents=True)
    other.write_text(json.dumps({"time": "2027-02-01T00:00:00"}))
    rc, out = run_main(capsys, "--split", "test", "--final", collection=fake_collection)
    assert rc == 2 and "already evaluated" not in out and "final_eval.json not found" in out


def test_final_takes_policies_from_the_config_file_only(final_paths, fake_collection, capsys):
    rc, out = run_main(capsys, "--split", "test", "--final", "--policies", "routed", collection=fake_collection)
    assert rc == 2 and "--policies cannot be set" in out
    rc, out = run_main(capsys, "--split", "test", "--final", collection=fake_collection)
    assert rc == 2 and "final_eval.json not found" in out


CLEAN_GIT = {"commit": "f" * 40, "dirty": [], "config_committed": True}


def freeze(col_path, data, **over):
    """A frozen final config for the tmp collection, as configs/final_eval.json would hold it."""
    m = json.loads((col_path / "manifest.json").read_text())
    entry = {"collection_id": m["collection_id"], "collection": str(col_path), "data_dir": str(data),
             "collection_git_commit": m["git"]["commit"], "ground_truth_sha256": m["ground_truth_sha256"]}
    entry.update(over.pop("entry", {}))
    cfg = {"policy": "routed", "policy_equals": "routed_t70_po", "policies": ["routed", "tier1_only"],
           "cap": "0.05", "caps": ["0.02"], "collections": [entry], "git_commit": None, **over}
    ev.FINAL_CONFIG.parent.mkdir(parents=True, exist_ok=True)
    ev.FINAL_CONFIG.write_text(json.dumps(cfg))
    return m["collection_id"], ["--collection", str(col_path), "--data-dir", str(data), "--split", "test", "--final"]


@pytest.fixture
def clean_git(monkeypatch):
    monkeypatch.setattr(ev, "final_git_state", lambda path: dict(CLEAN_GIT))


def test_one_final_run_per_collection_writes_its_marker_then_refuses(final_paths, dataset, clean_git, capsys):
    col_path, data = dataset  # synthetic tmp data, not the project's test split
    cid, args = freeze(col_path, data)
    assert ev.main(args) == 0
    marker = json.loads(ev.final_marker(cid).read_text())
    assert marker["collection"] == cid and marker["git_commit"] == "f" * 40 and marker["git_dirty"] is False
    assert marker["config_hash"] == ev.sha256_hex(ev.FINAL_CONFIG.read_bytes()) and marker["time"]
    summary = json.loads((ev.final_dir(cid) / "summary.json").read_text())
    assert summary["final_run"]["git_commit"] == "f" * 40 and summary["final_run"]["config_hash"] == marker["config_hash"]
    assert [p["name"] for p in summary["policies"]] == ["routed", "tier1_only"]
    assert not (ev.FINAL_ROOT / ev.MARKER_NAME).exists()  # no global marker
    capsys.readouterr()
    assert ev.main(args) == 2 and "already evaluated" in capsys.readouterr().out


@pytest.mark.parametrize("git, msg", [
    ({**CLEAN_GIT, "dirty": ["src/docagent/matcher.py"]}, "working tree is not clean"),
    ({**CLEAN_GIT, "config_committed": False}, "differs from its committed version"),
])
def test_final_run_refuses_a_dirty_tree_or_an_uncommitted_config(final_paths, dataset, monkeypatch, capsys, git, msg):
    col_path, data = dataset
    cid, args = freeze(col_path, data)
    monkeypatch.setattr(ev, "final_git_state", lambda path: git)
    assert ev.main(args) == 2 and msg in capsys.readouterr().out
    assert not ev.final_marker(cid).exists()


@pytest.mark.parametrize("over, msg", [
    ({"entry": {"collection_id": "someone_else"}}, "is not one of the collections frozen"),
    ({"entry": {"data_dir": "elsewhere"}}, "differs from elsewhere frozen"),
    ({"entry": {"collection_git_commit": "0" * 40}}, "not recorded at the commit frozen"),
    ({"entry": {"ground_truth_sha256": "0" * 64}}, "ground truth for collection"),
    ({"policy_equals": "routed_t90"}, "no longer equals routed_t90"),
    ({"policy": "routed_t90"}, "is not in policies"),
])
def test_final_run_refuses_anything_that_drifted_from_the_frozen_config(final_paths, dataset, clean_git, capsys,
                                                                        over, msg):
    col_path, data = dataset
    cid, args = freeze(col_path, data, **over)
    assert ev.main(args) == 2 and msg in capsys.readouterr().out
    assert not ev.final_marker(cid).exists()


def test_final_run_reads_the_data_dir_from_the_frozen_config(final_paths, dataset, clean_git):
    col_path, data = dataset
    cid, args = freeze(col_path, data)
    assert ev.main([a for a in args if a not in ("--data-dir", str(data))]) == 0
    assert json.loads((ev.final_dir(cid) / "summary.json").read_text())["final_run"]["data_dir"] == str(data)


def test_dirty_paths_ignore_only_the_final_outputs():
    porcelain = ("?? results/test_final/main/summary.md\n?? results/test_final/main/.test_evaluated.json\n"
                 " M src/docagent/evaluate.py\n?? notes.txt\nR  old.py -> new.py\n?? results/other.md\n")
    assert ev.dirty_paths(porcelain) == ["src/docagent/evaluate.py", "notes.txt", "new.py", "results/other.md"]


def test_the_committed_final_config_freezes_both_collections():
    cfg = ev.load_final_config(Path(__file__).parents[1] / "configs" / "final_eval.json")
    assert cfg["policy"] == "routed" and cfg["policy_equals"] == "routed_t70_po"
    assert cfg["policies"] == ["routed", "tier1_only", "tier2_only", "di_only", "routed_t90", "routed_old_default"]
    assert (cfg["cap"], cfg["caps"]) == ("0.05", ["0.012", "0.02", "0.036", "0.046"])
    assert [c["collection_id"] for c in cfg["collections"]] == ["main", "hard"]
    assert cfg["git_commit"] is None  # filled at run time


def test_dev_run_writes_the_three_outputs(final_paths, dataset, capsys):
    col_path, data = dataset
    rc = ev.main(["--collection", str(col_path), "--data-dir", str(data), "--policies", "routed,di_only",
                  "--caps", "0.02,0.046", "--out", "unit"])
    assert rc == 0
    out = final_paths / "eval" / "unit"
    assert {p.name for p in out.iterdir()} == {"summary.md", "summary.json", "per_doc.jsonl"}
    assert len((out / "per_doc.jsonl").read_text().splitlines()) == 3
    assert not ev.FINAL_ROOT.exists()
    md = (out / "summary.md").read_text()
    assert "| line count, DI lines (Tier 1 does not extract lines) |" in md
    assert "## 10. tier2_lines repairs and pending duplicates" in md
    summary = json.loads((out / "summary.json").read_text())
    assert {(r["cap"], r["policy"]) for r in summary["repairs_and_pending"]} == {
        (c, p) for c in ("0.05", "0.02", "0.046") for p in ("routed", "di_only")}


def test_pending_hits_are_read_from_findings():
    findings = [{"rule": "duplicate_in_run", "band": "human_review",
                 "detail": "pending document doc_0009: same number and vendor as a document in this run"},
                {"rule": "near_duplicate", "band": "human_review",
                 "detail": "pending document doc_0004 (WOS-1, 2026-01-01), which went to human review"},
                {"rule": "duplicate_in_run", "band": "mismatch", "detail": "same as processed invoice 3 in this run"},
                {"rule": "near_duplicate", "band": "match", "detail": "no same-vendor invoice with this total"}]
    assert ev.pending_hits(findings) == [("duplicate_in_run", "doc_0009"), ("near_duplicate", "doc_0004")]
