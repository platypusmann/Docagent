"""Append-only, hash-chained audit log. One JSON object per line.

Every entry carries prev_hash (the previous entry's hash, 64 zeros for the
first) and hash = SHA-256 of the canonical JSON of the entry without its hash
field. Changing, deleting, inserting or reordering any entry breaks the chain
from that point on. Truncating the tail or rewriting the whole file is only
caught against anchors, (seq, hash) pairs recorded somewhere else (see
docagent.telemetry.anchor and docs/audit-log.md).

    python -m docagent.audit verify logs/audit/<run_id>.jsonl
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable

from docagent.hashing import ZERO_HASH, canonical_json, hash_obj, to_plain

STEPS = (
    "run_start", "doc_received", "docintel", "tier1", "tier2", "tier2_lines",
    "validation", "budget_mask", "match", "decision", "run_end",
    "human_review",  # a reviewer resolving a queued item, written after the run by docagent.review
)
FIELDS = (
    "seq", "ts", "run_id", "task_id", "step", "actor", "input_hash", "output", "confidence",
    "cost", "decision", "reason_codes", "prev_hash", "hash",
)
DEFAULT_DIR = Path("logs/audit")
# run_start and run_end hold the run manifest and summary, never invoice data,
# so they stay readable when store_outputs is False.
_NEVER_REDACTED = ("run_start", "run_end")


class AuditError(Exception):
    pass


def log_path(run_id: str, directory: Path = DEFAULT_DIR) -> Path:
    return Path(directory) / f"{run_id}.jsonl"


def anchors_path(log: Path) -> Path:
    log = Path(log)
    return log.with_name(log.name.removesuffix(".jsonl") + ".anchors.jsonl")


# ------------------------------------------------------------------ verify

@dataclass
class Problem:
    reason: str  # bad_json, missing_field, hash_mismatch, prev_hash_mismatch, seq_gap, unknown_step,
    #              ts_backwards, truncated_line, anchor_missing, anchor_mismatch
    seq: int | None
    line: int | None
    detail: str

    def __str__(self) -> str:
        where = f"seq {self.seq}" if self.seq is not None else "unknown seq"
        if self.line is not None:
            where += f", line {self.line}"
        return f"{self.reason} at {where}: {self.detail}"


@dataclass
class VerifyResult:
    path: str
    entries: int = 0
    head_seq: int | None = None
    head_hash: str = ZERO_HASH
    last_ts: str | None = None
    anchors_checked: int = 0
    problem: Problem | None = None
    hashes: dict[int, str] = field(default_factory=dict, repr=False)

    @property
    def ok(self) -> bool:
        return self.problem is None

    def summary(self) -> str:
        if self.ok:
            tail = f", {self.anchors_checked} anchors checked" if self.anchors_checked else ", no anchors checked"
            return (f"OK {self.path}: {self.entries} entries, chain intact, head seq {self.head_seq} "
                    f"hash {self.head_hash[:16]}...{tail}")
        return f"FAILED {self.path}: {self.problem}"


def _parse_ts(ts: str) -> datetime:
    return datetime.fromisoformat(ts)


def load_anchors(source: Path | str | Iterable) -> list[tuple[int, str]]:
    """Anchors as (seq, hash) pairs, from an anchors file or an iterable of pairs or dicts."""
    if isinstance(source, (str, Path)):
        path = Path(source)
        if not path.exists():
            return []
        source = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    pairs = []
    for a in source:
        pairs.append((int(a["seq"]), a["hash"]) if isinstance(a, dict) else (int(a[0]), a[1]))
    return pairs


def verify(path: Path | str, anchors: Path | str | Iterable | None = None) -> VerifyResult:
    """Recompute every hash and the chain. Stops at the first problem."""
    path = Path(path)
    res = VerifyResult(str(path))
    if not path.exists():
        res.problem = Problem("missing_file", None, None, "log file does not exist")
        return res
    raw = path.read_bytes()
    text = raw.decode("utf-8", errors="replace")
    lines = text.split("\n")
    ends_with_newline = text.endswith("\n")
    if ends_with_newline:
        lines = lines[:-1]

    expected_seq, prev_hash, last_ts = 0, ZERO_HASH, None
    for i, line in enumerate(lines, start=1):
        last = i == len(lines)
        try:
            obj = json.loads(line)
        except json.JSONDecodeError as e:
            reason = "truncated_line" if last and not ends_with_newline else "bad_json"
            res.problem = Problem(reason, None, i, f"not valid JSON ({e.msg})")
            return res
        if not isinstance(obj, dict) or any(k not in obj for k in FIELDS):
            missing = [k for k in FIELDS if not isinstance(obj, dict) or k not in obj]
            res.problem = Problem("missing_field", obj.get("seq") if isinstance(obj, dict) else None, i,
                                  f"missing {missing}")
            return res
        seq = obj["seq"]
        stored = obj.pop("hash")
        recomputed = hash_obj(obj)
        if recomputed != stored:
            res.problem = Problem("hash_mismatch", seq, i, f"stored {stored[:16]}..., recomputed {recomputed[:16]}...")
            return res
        if obj["prev_hash"] != prev_hash:
            res.problem = Problem("prev_hash_mismatch", seq, i,
                                  f"prev_hash {obj['prev_hash'][:16]}... but previous entry hash is {prev_hash[:16]}...")
            return res
        if seq != expected_seq:
            res.problem = Problem("seq_gap", seq, i, f"expected seq {expected_seq}, found {seq}")
            return res
        if obj["step"] not in STEPS:
            res.problem = Problem("unknown_step", seq, i, f"step {obj['step']!r}")
            return res
        try:
            ts = _parse_ts(obj["ts"])
        except (TypeError, ValueError):
            res.problem = Problem("bad_json", seq, i, f"unparseable ts {obj['ts']!r}")
            return res
        if last_ts is not None and ts < last_ts:
            res.problem = Problem("ts_backwards", seq, i, f"{obj['ts']} is before the previous entry")
            return res
        if last and not ends_with_newline:
            res.problem = Problem("truncated_line", seq, i, "last line has no newline, the write may not have finished")
            return res
        res.hashes[seq] = stored
        prev_hash, last_ts, expected_seq = stored, ts, expected_seq + 1
        res.last_ts = obj["ts"]

    res.entries = expected_seq
    res.head_seq = expected_seq - 1 if expected_seq else None
    res.head_hash = prev_hash

    if anchors is not None:
        for seq, h in load_anchors(anchors):
            res.anchors_checked += 1
            if seq not in res.hashes:
                res.problem = Problem("anchor_missing", seq, None,
                                      f"anchored seq {seq} is not in the log (head is {res.head_seq}): tail truncated")
                return res
            if res.hashes[seq] != h:
                res.problem = Problem("anchor_mismatch", seq, None,
                                      f"anchored hash {h[:16]}... differs from log {res.hashes[seq][:16]}...: rewritten")
                return res
    return res


# ------------------------------------------------------------------ writer

def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class AuditLogger:
    """Single writer for one log file. Use as a context manager or call close()."""

    def __init__(self, path: Path | str, run_id: str, *, store_outputs: bool = True,
                 clock: Callable[[], datetime] = _utc_now) -> None:
        self.path = Path(path)
        self.run_id = run_id
        self.store_outputs = store_outputs
        self.clock = clock
        self.lock_path = self.path.with_name(self.path.name + ".lock")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._acquire_lock()
        try:
            self.seq, self.prev_hash, self.last_ts = 0, ZERO_HASH, None
            if self.path.exists() and self.path.stat().st_size > 0:
                res = verify(self.path)
                if not res.ok:
                    raise AuditError(
                        f"Refusing to append to {self.path}: {res.problem}. Nothing was written and the file is "
                        f"unchanged. Do not edit or repair it. Copy it aside for investigation and start a new run "
                        f"with a new run_id.")
                self.seq, self.prev_hash = res.entries, res.head_hash
                self.last_ts = _parse_ts(res.last_ts) if res.last_ts else None
            self._fh = self.path.open("a", encoding="utf-8", newline="\n")
        except BaseException:
            self._release_lock()
            raise

    # --------------------------------------------------------------- lock

    def _acquire_lock(self) -> None:
        try:
            fd = os.open(self.lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            holder = self.lock_path.read_text(encoding="utf-8", errors="replace").strip() or "unknown"
            raise AuditError(
                f"{self.path} is locked by another writer ({holder}). Only one writer per log is allowed. If no "
                f"other process is writing (for example after a crash), check the log with "
                f"'python -m docagent.audit verify {self.path}' and then delete {self.lock_path}.") from None
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(f"pid {os.getpid()} since {_utc_now().isoformat()}")

    def _release_lock(self) -> None:
        try:
            self.lock_path.unlink()
        except FileNotFoundError:
            pass

    # -------------------------------------------------------------- write

    @property
    def head(self) -> tuple[int | None, str]:
        return (self.seq - 1 if self.seq else None), self.prev_hash

    def log(self, step: str, *, task_id: str | None = None, actor: str, input_hash: str | None = None,
            output: Any = None, confidence: Any = None, cost: Any = None, decision: str | None = None,
            reason_codes: list[str] | None = None) -> dict:
        if step not in STEPS:
            raise AuditError(f"unknown step {step!r}")
        if self._fh is None:
            raise AuditError("logger is closed")
        now = self.clock()
        if self.last_ts is not None and now < self.last_ts:
            now = self.last_ts  # INTERPRETATION: never write a timestamp earlier than the last one
        out = to_plain(output)
        if not self.store_outputs and step not in _NEVER_REDACTED and out is not None:
            out = {"redacted": True, "sha256": hash_obj(out)}
        entry = to_plain({
            "seq": self.seq, "ts": now.isoformat(timespec="microseconds"), "run_id": self.run_id,
            "task_id": task_id, "step": step, "actor": actor, "input_hash": input_hash, "output": out,
            "confidence": confidence, "cost": cost, "decision": decision,
            "reason_codes": sorted(reason_codes) if reason_codes is not None else None,
            "prev_hash": self.prev_hash,
        })
        entry["hash"] = hash_obj(entry)
        self._fh.write(canonical_json(entry) + "\n")
        self._fh.flush()
        os.fsync(self._fh.fileno())  # on disk before the next action runs
        self.seq += 1
        self.prev_hash = entry["hash"]
        self.last_ts = now
        return entry

    def close(self) -> None:
        if getattr(self, "_fh", None) is not None:
            self._fh.close()
            self._fh = None
            self._release_lock()

    def __enter__(self) -> "AuditLogger":
        return self

    def __exit__(self, *exc) -> None:
        self.close()


# --------------------------------------------------------------------- cli

def _cli(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m docagent.audit", description="Audit log tools.")
    sub = p.add_subparsers(dest="cmd", required=True)
    v = sub.add_parser("verify", help="recompute every hash and the chain")
    v.add_argument("path", type=Path)
    v.add_argument("--anchors", type=Path, default=None, help="anchors file (default: <run_id>.anchors.jsonl beside the log)")
    v.add_argument("--no-anchors", action="store_true", help="check the chain only")
    args = p.parse_args(argv)

    anchors = None
    if not args.no_anchors:
        candidate = args.anchors or anchors_path(args.path)
        if candidate.exists():
            anchors = candidate
            print(f"Using anchors from {candidate}")
        else:
            print("No anchors file found: tail truncation and full rewrites cannot be detected")
    res = verify(args.path, anchors)
    print(res.summary())
    return 0 if res.ok else 1


if __name__ == "__main__":
    sys.exit(_cli())
