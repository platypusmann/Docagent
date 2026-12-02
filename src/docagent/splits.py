"""Label-free split index: doc_id -> dev or test, and nothing else.

The collection script must never read ground truth, but it still needs to know
which documents are in a split. This module reads ground_truth.jsonl once and
writes data_dir/splits.json holding only doc ids and split names, plus the
SHA-256 of the ground truth file it came from. The collector reads only that.

    python -m docagent.splits --data-dir data/synthetic
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from docagent.hashing import sha256_hex

SPLIT_INDEX = "splits.json"
GROUND_TRUTH = "ground_truth.jsonl"
SPLITS = ("dev", "test")


def ground_truth_sha(data_dir: Path) -> str | None:
    """SHA-256 of the ground truth file bytes, or None if absent. Hashing only, the content is not parsed."""
    p = Path(data_dir) / GROUND_TRUTH
    return sha256_hex(p.read_bytes()) if p.exists() else None


def write_split_index(data_dir: Path) -> Path:
    data_dir = Path(data_dir)
    gt = data_dir / GROUND_TRUTH
    splits = {}
    for line in gt.read_text(encoding="utf-8").splitlines():
        r = json.loads(line)
        splits[r["doc_id"]] = r["split"]
    out = data_dir / SPLIT_INDEX
    out.write_text(json.dumps({"ground_truth_sha256": sha256_hex(gt.read_bytes()),
                               "splits": dict(sorted(splits.items()))}, indent=1) + "\n", encoding="utf-8")
    return out


def read_split_index(data_dir: Path) -> dict[str, str]:
    """doc_id -> split from splits.json. Refuses a missing or stale index."""
    data_dir = Path(data_dir)
    p = data_dir / SPLIT_INDEX
    if not p.exists():
        raise FileNotFoundError(f"{p} not found. Create it with: python -m docagent.splits --data-dir {data_dir}")
    idx = json.loads(p.read_text(encoding="utf-8"))
    current = ground_truth_sha(data_dir)
    if current is not None and current != idx["ground_truth_sha256"]:
        raise ValueError(f"{p} was built from a different ground_truth.jsonl. Rebuild it with: "
                         f"python -m docagent.splits --data-dir {data_dir}")
    return dict(idx["splits"])


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Write the label-free split index used by the collection script.")
    p.add_argument("--data-dir", type=Path, default=Path("data/synthetic"))
    args = p.parse_args(argv)
    out = write_split_index(args.data_dir)
    idx = json.loads(out.read_text(encoding="utf-8"))["splits"]
    counts = {s: sum(v == s for v in idx.values()) for s in SPLITS}
    print(f"Wrote {out}: {len(idx)} documents, {counts}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
