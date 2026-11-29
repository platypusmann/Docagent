"""Guard rails of scripts/extract_sample.py. No Azure: every case returns before clients are built."""

import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("extract_sample", ROOT / "scripts" / "extract_sample.py")
extract_sample = importlib.util.module_from_spec(spec)
spec.loader.exec_module(extract_sample)


@pytest.fixture
def no_clients(monkeypatch):
    def boom(*_):
        raise AssertionError("clients must not be built")
    monkeypatch.setattr(extract_sample, "build_extractor", boom)


@pytest.mark.parametrize("argv", [["--limit", "6"], ["--limit", "21", "--allow-large"], ["--limit", "0"]])
def test_limits_refused_before_any_client(argv, no_clients, capsys):
    assert extract_sample.main(argv) == 2
    assert "limit" in capsys.readouterr().out.lower()


def _rec(i, degraded=False, currency="AUD", split="dev"):
    return {"doc_id": f"doc_{i:04d}", "split": split, "degraded": degraded,
            "expected_fields": {"currency": currency}}


def test_pick_includes_degraded_and_foreign_deterministically():
    gt = [_rec(1), _rec(2), _rec(3, split="test", degraded=True), _rec(7, currency="USD"),
          _rec(9, degraded=True), _rec(4), _rec(5)]
    picked = [r["doc_id"] for r in extract_sample.pick_documents(gt, "dev", 3)]
    assert picked == ["doc_0001", "doc_0007", "doc_0009"]
    assert picked == [r["doc_id"] for r in extract_sample.pick_documents(list(reversed(gt)), "dev", 3)]


def test_pick_on_generated_ground_truth(tmp_path):
    from docagent.generator.write import generate
    generate(42, 100, tmp_path, render=False)
    gt = [json.loads(l) for l in (tmp_path / "ground_truth.jsonl").read_text().splitlines()]
    picked = extract_sample.pick_documents(gt, "dev", 5)
    assert len(picked) == 5 and all(r["split"] == "dev" for r in picked)
    assert any(r["degraded"] for r in picked)
    assert any(r["expected_fields"]["currency"] != "AUD" for r in picked)
