"""Write a generated dataset to disk."""

from __future__ import annotations

import json
import random
from collections import Counter
from pathlib import Path

from docagent.ledger import write_ledger
from docagent.generator.build import Dataset, generate_dataset, stratum

LEDGER_FILE = "ledger.csv"
GROUND_TRUTH_FILE = "ground_truth.jsonl"
INVOICE_DIR = "invoices"
MANIFEST_FILE = "manifest.json"


def ground_truth_records(ds: Dataset) -> list[dict]:
    out = []
    for d in ds.docs:
        out.append({
            "doc_id": d.doc_id,
            "file": f"{INVOICE_DIR}/{d.doc_id}.pdf",
            "split": d.split,
            "expected_fields": d.fields.model_dump(mode="json"),
            "expected_decision": d.outcome.decision,
            "expected_reason_codes": d.outcome.reason_codes,
            "planted": d.plant.key if d.plant else "clean",
            "note": d.note,
            "template": d.template,
            "date_format": d.date_format,
            "degraded": d.degraded,
            "degrade_params": d.degrade_params,
            "duplicate_of": d.duplicate_of.doc_id if d.duplicate_of else None,
        })
        if d.hard is not None:
            # Hard profile tags, added after the existing keys. Default records never carry them.
            out[-1].update({
                "profile": "hard",
                "severity": d.severity,
                "labels": d.hard["labels"],
                "abn_style": d.hard["abn_style"],
                "distractors": d.hard["distractors"],
                "number_format": d.hard["number_format"],
                "annotation": d.hard["annotation"],
            })
    return out


def generate(seed: int, n: int, out: Path, render: bool = True, profile: str = "default") -> Dataset:
    """Write ledger, ground truth and manifest, plus PDFs when render is True.

    render=False (the --fields-only flag) writes byte-identical ledger, ground
    truth and manifest to a full run with the same seed and n, because nothing
    in those files depends on rendering.
    """
    ds = generate_dataset(seed, n, profile)
    out.mkdir(parents=True, exist_ok=True)

    if render:
        from docagent.generator.render import render_all  # heavy imports only when rendering

        inv_dir = out / INVOICE_DIR
        if inv_dir.exists():
            for old in sorted(inv_dir.glob("doc_*.pdf")):
                old.unlink()
        # Separate RNG so changing the renderer never changes the ledger or labels.
        render_all(ds.docs, inv_dir, random.Random(seed * 1_000_003 + 17))

    write_ledger(ds.ledger, out / LEDGER_FILE)
    with (out / GROUND_TRUTH_FILE).open("w", encoding="utf-8", newline="\n") as fh:
        for rec in ground_truth_records(ds):
            fh.write(json.dumps(rec, sort_keys=False) + "\n")

    manifest = {
        "seed": seed,
        "n_documents": n,
        "n_ledger_rows": len(ds.ledger),
        "processing_order": "doc_id ascending, per split or whole run",
        "splits": dict(sorted(Counter(d.split for d in ds.docs).items())),
        "strata": dict(sorted(Counter(stratum(d.outcome.decision, d.outcome.reason_codes) for d in ds.docs).items())),
    }
    if profile != "default":
        from docagent.generator.hard import manifest_extra

        manifest.update(manifest_extra(ds.docs))
    (out / MANIFEST_FILE).write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return ds
