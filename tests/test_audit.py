"""Audit log core: chain, tamper detection, anchors, append-only writer."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D
from pathlib import Path

import pytest

from docagent import audit as audit_mod
from docagent.audit import AuditError, AuditLogger, _cli, anchors_path, verify
from docagent.hashing import ZERO_HASH, canonical_json, hash_obj, sha256_hex
from docagent.extraction.llm import LLMHeader, request_input_hash


class Clock:
    def __init__(self):
        self.t = datetime(2026, 12, 2, 1, 0, tzinfo=timezone.utc)

    def __call__(self):
        self.t += timedelta(milliseconds=10)
        return self.t


STEPS = ["run_start", "doc_received", "docintel", "tier1", "validation", "match", "decision", "run_end"]


def write_log(path: Path, n: int = len(STEPS), **kw) -> list[dict]:
    with AuditLogger(path, "run_test", clock=Clock(), **kw) as log:
        return [log.log(STEPS[i % len(STEPS)], task_id=None if i == 0 else "doc_1", actor="test",
                        input_hash=sha256_hex(str(i)), output={"i": i, "total": D("330.00")},
                        cost={"actual": D("0.01")}) for i in range(n)]


def lines(path: Path) -> list[str]:
    return path.read_text(encoding="utf-8").splitlines()


def rewrite(path: Path, entries: list[str]) -> None:
    path.write_text("\n".join(entries) + "\n", encoding="utf-8")


def rehash(obj: dict) -> str:
    """What a forger with write access does: recompute the entry hash."""
    body = {k: v for k, v in obj.items() if k != "hash"}
    obj["hash"] = hash_obj(body)
    return canonical_json(obj)


# ---------------------------------------------------------------- chain

def test_fresh_chain_verifies(tmp_path):
    p = tmp_path / "a.jsonl"
    entries = write_log(p)
    res = verify(p)
    assert res.ok and res.entries == len(STEPS) and res.head_seq == len(STEPS) - 1
    assert entries[0]["prev_hash"] == ZERO_HASH and entries[0]["seq"] == 0
    assert all(e["prev_hash"] == prev["hash"] for prev, e in zip(entries, entries[1:]))
    assert all(set(e) == set(audit_mod.FIELDS) for e in entries)
    assert lines(p)[0] == canonical_json(entries[0])  # stored lines are canonical


def test_reopened_log_continues_the_chain(tmp_path):
    p = tmp_path / "a.jsonl"
    first = write_log(p, 3)
    with AuditLogger(p, "run_test", clock=Clock()) as log:
        nxt = log.log("decision", task_id="doc_1", actor="test", decision="match", reason_codes=[])
    assert nxt["seq"] == 3 and nxt["prev_hash"] == first[-1]["hash"]
    assert verify(p).ok and verify(p).entries == 4


def test_timestamps_never_go_backwards(tmp_path):
    p = tmp_path / "a.jsonl"
    times = iter([datetime(2026, 12, 2, 2, tzinfo=timezone.utc), datetime(2026, 12, 2, 1, tzinfo=timezone.utc)])
    with AuditLogger(p, "r", clock=lambda: next(times)) as log:
        a = log.log("run_start", actor="t")
        b = log.log("run_end", actor="t")
    assert b["ts"] == a["ts"] and verify(p).ok


def test_unknown_step_is_refused_at_write(tmp_path):
    with AuditLogger(tmp_path / "a.jsonl", "r") as log, pytest.raises(AuditError):
        log.log("made_up", actor="t")


# ------------------------------------------------------------ tampering

def test_edited_field_is_detected(tmp_path):
    p = tmp_path / "a.jsonl"
    write_log(p)
    ls = lines(p)
    obj = json.loads(ls[3])
    obj["output"]["total"] = "3300.00"  # hash left as it was
    ls[3] = json.dumps(obj)
    rewrite(p, ls)
    r = verify(p)
    assert (r.problem.reason, r.problem.seq) == ("hash_mismatch", 3)


def test_deleted_middle_entry_is_detected(tmp_path):
    p = tmp_path / "a.jsonl"
    write_log(p)
    ls = lines(p)
    del ls[3]
    rewrite(p, ls)
    r = verify(p)
    assert (r.problem.reason, r.problem.seq) == ("prev_hash_mismatch", 4)


def test_reordered_entries_are_detected(tmp_path):
    p = tmp_path / "a.jsonl"
    write_log(p)
    ls = lines(p)
    ls[3], ls[4] = ls[4], ls[3]
    rewrite(p, ls)
    r = verify(p)
    assert (r.problem.reason, r.problem.seq, r.problem.line) == ("prev_hash_mismatch", 4, 4)


def test_inserted_forged_entry_is_detected(tmp_path):
    p = tmp_path / "a.jsonl"
    entries = write_log(p)
    ls = lines(p)
    # A careful forger: right seq, chained to the previous entry, hash recomputed.
    forged = dict(entries[3], seq=3, prev_hash=entries[2]["hash"], output={"i": 3, "total": "1.00"})
    ls.insert(3, rehash(forged))
    del ls[4]  # replaces the real seq 3, so the next real entry no longer chains
    rewrite(p, ls)
    r = verify(p)
    assert (r.problem.reason, r.problem.seq) == ("prev_hash_mismatch", 4)


def test_inserted_extra_entry_is_detected(tmp_path):
    p = tmp_path / "a.jsonl"
    entries = write_log(p)
    ls = lines(p)
    forged = dict(entries[3], output={"forged": True}, prev_hash=entries[2]["hash"])
    ls.insert(3, rehash(forged))  # an extra line, the real seq 3 still follows
    rewrite(p, ls)
    r = verify(p)
    assert (r.problem.reason, r.problem.seq, r.problem.line) == ("prev_hash_mismatch", 3, 5)


def test_edited_hash_is_detected(tmp_path):
    p = tmp_path / "a.jsonl"
    write_log(p)
    ls = lines(p)
    obj = json.loads(ls[2])
    obj["hash"] = "f" * 64
    ls[2] = json.dumps(obj)
    rewrite(p, ls)
    r = verify(p)
    assert (r.problem.reason, r.problem.seq) == ("hash_mismatch", 2)


def test_changed_first_entry_is_detected(tmp_path):
    p = tmp_path / "a.jsonl"
    write_log(p)
    ls = lines(p)
    obj = json.loads(ls[0])
    obj["output"] = {"i": 0, "total": "0.00"}
    ls[0] = json.dumps(obj)
    rewrite(p, ls)
    assert (verify(p).problem.reason, verify(p).problem.seq) == ("hash_mismatch", 0)
    # Even with the first hash recomputed, the second entry no longer chains.
    ls[0] = rehash(obj)
    rewrite(p, ls)
    assert (verify(p).problem.reason, verify(p).problem.seq) == ("prev_hash_mismatch", 1)


def test_first_entry_must_chain_from_zeros(tmp_path):
    p = tmp_path / "a.jsonl"
    write_log(p, 2)
    ls = lines(p)
    obj = json.loads(ls[0])
    obj["prev_hash"] = "1" * 64
    ls[0] = rehash(obj)
    rewrite(p, ls)
    assert (verify(p).problem.reason, verify(p).problem.seq) == ("prev_hash_mismatch", 0)


@pytest.mark.parametrize("field, value, reason", [
    ("seq", 9, "seq_gap"),
    ("step", "made_up", "unknown_step"),
    ("ts", "2020-01-01T00:00:00.000000+00:00", "ts_backwards"),
])
def test_rehashed_structural_edits_are_detected(tmp_path, field, value, reason):
    p = tmp_path / "a.jsonl"
    write_log(p, 4)
    ls = lines(p)
    obj = json.loads(ls[3])  # the last entry, so no later entry exposes it through prev_hash
    obj[field] = value
    ls[3] = rehash(obj)
    rewrite(p, ls)
    r = verify(p)
    assert r.problem.reason == reason and r.problem.line == 4


def test_bad_json_line_is_detected(tmp_path):
    p = tmp_path / "a.jsonl"
    write_log(p)
    ls = lines(p)
    ls[2] = ls[2][:-10]
    rewrite(p, ls)
    r = verify(p)
    assert (r.problem.reason, r.problem.line) == ("bad_json", 3)


# -------------------------------------------------------- tail and anchors

def test_tail_truncation_needs_anchors(tmp_path):
    p = tmp_path / "a.jsonl"
    entries = write_log(p)
    anchors = [(entries[-1]["seq"], entries[-1]["hash"]), (3, entries[3]["hash"])]
    rewrite(p, lines(p)[:-2])  # drop the last two entries cleanly
    assert verify(p).ok  # the chain alone cannot see it
    r = verify(p, anchors)
    assert (r.problem.reason, r.problem.seq) == ("anchor_missing", entries[-1]["seq"])


def test_full_rewrite_needs_anchors(tmp_path):
    p = tmp_path / "a.jsonl"
    entries = write_log(p)
    anchors = [(e["seq"], e["hash"]) for e in entries[2:3]]
    # Rewrite everything from scratch with one value changed: a valid chain.
    p.unlink()
    with AuditLogger(p, "run_test", clock=Clock()) as log:
        for i in range(len(STEPS)):
            log.log(STEPS[i], task_id=None if i == 0 else "doc_1", actor="test", input_hash=sha256_hex(str(i)),
                    output={"i": i, "total": D("1.00") if i == 2 else D("330.00")}, cost={"actual": D("0.01")})
    assert verify(p).ok
    r = verify(p, anchors)
    assert (r.problem.reason, r.problem.seq) == ("anchor_mismatch", 2)


def test_anchors_from_file(tmp_path):
    from docagent.telemetry import anchor
    p = tmp_path / "run_x.jsonl"
    with AuditLogger(p, "run_x", clock=Clock()) as log:
        log.log("run_start", actor="t")
        anchor(log, "document_end", "doc_1")
        log.log("run_end", actor="t")
        rec = anchor(log, "run_end")
    assert rec["seq"] == 1 and anchors_path(p).name == "run_x.anchors.jsonl"
    assert verify(p, anchors_path(p)).anchors_checked == 2 and verify(p, anchors_path(p)).ok
    rewrite(p, lines(p)[:-1])
    assert verify(p, anchors_path(p)).problem.reason == "anchor_missing"


# ---------------------------------------------------------------- writer

def test_truncated_last_line_refuses_append(tmp_path):
    p = tmp_path / "a.jsonl"
    write_log(p)
    data = p.read_bytes()
    p.write_bytes(data[:-25])  # crash mid-write
    before = p.read_bytes()
    with pytest.raises(AuditError) as err:
        AuditLogger(p, "run_test")
    assert "Refusing to append" in str(err.value) and "truncated_line" in str(err.value)
    assert "new run_id" in str(err.value)
    assert p.read_bytes() == before  # nothing written, nothing repaired
    assert not p.with_name(p.name + ".lock").exists()  # lock released


def test_complete_last_line_without_newline_refuses_append(tmp_path):
    p = tmp_path / "a.jsonl"
    write_log(p)
    p.write_bytes(p.read_bytes()[:-1])
    with pytest.raises(AuditError):
        AuditLogger(p, "run_test")


def test_fsync_after_every_entry(tmp_path, monkeypatch):
    calls = []
    real = audit_mod.os.fsync
    monkeypatch.setattr(audit_mod.os, "fsync", lambda fd: (calls.append(fd), real(fd))[1])
    p = tmp_path / "a.jsonl"
    with AuditLogger(p, "r") as log:
        for i in range(5):
            log.log("tier1", task_id="d", actor="t", output={"i": i})
            assert len(calls) == i + 1  # synced before log() returns
            assert len(lines(p)) == i + 1


def test_second_writer_is_refused(tmp_path):
    p = tmp_path / "a.jsonl"
    first = AuditLogger(p, "r")
    first.log("run_start", actor="t")
    with pytest.raises(AuditError) as err:
        AuditLogger(p, "r")
    assert "locked by another writer" in str(err.value) and "pid" in str(err.value)
    first.close()
    with AuditLogger(p, "r") as second:  # free again after close
        second.log("run_end", actor="t")
    assert verify(p).entries == 2


def test_store_outputs_false_replaces_outputs_with_hashes(tmp_path):
    p = tmp_path / "a.jsonl"
    with AuditLogger(p, "r", store_outputs=False) as log:
        start = log.log("run_start", actor="t", output={"cap_usd": "0.05"})
        e = log.log("tier1", task_id="d", actor="t", output={"vendor_name": "Wattlebird Office Supplies Pty Ltd"})
    assert start["output"] == {"cap_usd": "0.05"}  # run manifest is kept
    assert e["output"] == {"redacted": True, "sha256": hash_obj({"vendor_name": "Wattlebird Office Supplies Pty Ltd"})}
    assert "Wattlebird" not in p.read_text(encoding="utf-8")
    assert verify(p).ok


# --------------------------------------------------------------- hashing

def test_canonical_hash_ignores_key_order_and_decimal_notation():
    a = {"b": 1, "a": {"y": D("0E-10"), "x": D("1E+2")}, "c": [D("330.00")]}
    b = {"c": [D("330.00")], "a": {"x": D("100"), "y": D("0.0000000000")}, "b": 1}
    assert canonical_json(a) == canonical_json(b) == '{"a":{"x":"100","y":"0.0000000000"},"b":1,"c":["330.00"]}'
    assert hash_obj(a) == hash_obj(b)
    assert hash_obj({"t": D("330.00")}) != hash_obj({"t": D("330.0")})  # printed precision is part of the record


def test_canonical_json_is_ascii_and_refuses_nan():
    assert canonical_json({"name": "Café"}) == '{"name":"Caf\\u00e9"}'
    with pytest.raises(ValueError):
        canonical_json({"x": float("nan")})


def test_same_input_gives_same_input_hash():
    msgs = [{"role": "system", "content": "s"},
            {"role": "user", "content": [{"type": "text", "text": "fields"},
                                         {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,AAA", "detail": "high"}}]}]
    assert request_input_hash(msgs, LLMHeader) == request_input_hash(json.loads(json.dumps(msgs)), LLMHeader)
    other_image = json.loads(json.dumps(msgs))
    other_image[1]["content"][1]["image_url"]["url"] = "data:image/jpeg;base64,AAB"
    assert request_input_hash(msgs, LLMHeader) != request_input_hash(other_image, LLMHeader)
    assert sha256_hex(b"%PDF") == sha256_hex(b"%PDF")


# ------------------------------------------------------------------- cli

def test_cli_verify(tmp_path, capsys):
    p = tmp_path / "a.jsonl"
    write_log(p)
    assert _cli(["verify", str(p)]) == 0
    assert "OK" in capsys.readouterr().out
    ls = lines(p)
    del ls[1]
    rewrite(p, ls)
    assert _cli(["verify", str(p)]) == 1
    assert "prev_hash_mismatch at seq 2" in capsys.readouterr().out
