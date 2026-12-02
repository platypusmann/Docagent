"""Guard rails of scripts/run_sample.py. Every case returns before any client is built."""

import importlib.util
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))  # run_sample imports extract_sample as a sibling, as it does when run as a script
spec = importlib.util.spec_from_file_location("run_sample", SCRIPTS / "run_sample.py")
run_sample = importlib.util.module_from_spec(spec)
spec.loader.exec_module(run_sample)


@pytest.fixture(autouse=True)
def no_clients(monkeypatch):
    def boom(*_):
        raise AssertionError("clients must not be built")
    monkeypatch.setattr(run_sample, "build_extractor", boom)


@pytest.mark.parametrize("argv", [
    ["--limit", "6"], ["--limit", "21", "--allow-large"], ["--limit", "0"],
    ["--cap", "abc"], ["--cap", "-0.01"],
])
def test_refused_before_any_client(argv, capsys):
    assert run_sample.main(argv) == 2
    assert capsys.readouterr().out.strip()
