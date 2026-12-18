"""Replay a collection offline under any routing policy and cap.

A collection (docagent.collect) recorded Document Intelligence, Tier 1 and
Tier 2 for every document. run_replay pushes each document through the real
runner.process_document: the real Extractor routing and validation, the real
TaskBudget charging the recorded usage against estimates recomputed by the
real pipeline code, and a fresh Matcher per split in doc_id order. Only the
provider is different, and it answers from the recording with no network.

Fidelity: Tier 2 was recorded under the default config's escalation reasons
(or evaluation_second_read when the default would not escalate). A policy that
escalates for different reasons would have sent different reason text to
Tier 2. Replay returns the recorded answer anyway and marks the call approx.
See docs/evaluation.md.
"""

from __future__ import annotations

import dataclasses
import json
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

from docagent.decision import DocumentDecision
from docagent.extraction import config
from docagent.extraction.config import Settings
from docagent.extraction.llm import prompt_fingerprint
from docagent.extraction.models import ExtractionResult, RunLimits, RunState
from docagent.extraction.pipeline import Extractor, RoutingPolicy
from docagent.extraction.providers import ReplayProvider
from docagent.ledger import read_ledger
from docagent.matcher import Matcher
from docagent.runner import build_cost_model, process_document

# Replay never renders pages. The image is counted, not tokenised, so the
# estimate does not depend on it, and fidelity compares the text-only hash.
REPLAY_IMAGE = "data:image/jpeg;base64,cmVwbGF5"
UNLIMITED = RunLimits(max_docs=10**9, max_total_tokens=10**15)

_NOT_VENDOR = tuple(f for f in config.CRITICAL_FIELDS if f != "vendor_name")
# The default before step 12e: threshold 0.90, no PO rule, no fallback. routed_fallback and
# routed_vendor_noncritical are variants of that old default and stay pinned to it.
_OLD = dict(confidence_threshold=0.90, po_critical_when_present=False, fallback_tier1_on_mask=False)
POLICIES: dict[str, RoutingPolicy] = {
    "routed": RoutingPolicy(name="routed"),  # the current default, equal to routed_t70_po
    "tier1_only": RoutingPolicy(name="tier1_only", escalate=False),
    "tier2_only": RoutingPolicy(name="tier2_only", run_tier1=False),
    "di_only": RoutingPolicy(name="di_only", use_models=False),
    "routed_fallback": RoutingPolicy(name="routed_fallback", **{**_OLD, "fallback_tier1_on_mask": True}),
    "routed_vendor_noncritical": RoutingPolicy(name="routed_vendor_noncritical", critical_fields=_NOT_VENDOR, **_OLD),
    "routed_old_default": RoutingPolicy(name="routed_old_default", **_OLD),
}

# Router variants (step 12d), evaluation only. Each keeps routed_fallback's behaviour and escalates on any
# internal check or parse failure, or when the lowest critical DI confidence is under T. The _po variants
# also count po_number as critical when DI returned a PO value. The default pipeline config is unchanged.
ROUTER_THRESHOLDS = (0.90, 0.80, 0.70, 0.60)
for _t in ROUTER_THRESHOLDS:
    for _po in (False, True):
        _name = f"routed_t{round(_t * 100)}" + ("_po" if _po else "")
        POLICIES[_name] = RoutingPolicy(name=_name, fallback_tier1_on_mask=True, confidence_threshold=_t,
                                        po_critical_when_present=_po)
ROUTER_VARIANTS = tuple(n for n in POLICIES if n.startswith("routed_t"))


def make_policy(name: str, *, threshold: float | None = None,
                critical_fields: tuple[str, ...] | None = None) -> RoutingPolicy:
    """A named policy with optional parameter overrides (any policy takes them)."""
    if name not in POLICIES:
        raise ValueError(f"unknown policy {name!r}, choose from {', '.join(POLICIES)}")
    p = POLICIES[name]
    changes: dict = {}
    if threshold is not None:
        changes["confidence_threshold"] = float(threshold)
    if critical_fields is not None:
        bad = set(critical_fields) - set(config.CRITICAL_FIELDS)
        if bad:
            raise ValueError(f"not critical field names: {sorted(bad)}")
        changes["critical_fields"] = tuple(critical_fields)
    return dataclasses.replace(p, **changes) if changes else p


# --------------------------------------------------------------- collection

class CollectionFileError(ValueError):
    pass


def read_records(path: Path) -> dict[str, dict]:
    """records.jsonl by doc_id. Refuses a damaged line instead of skipping it."""
    out: dict[str, dict] = {}
    if not path.exists():
        return out
    lines = path.read_text(encoding="utf-8").split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    for i, line in enumerate(lines, 1):
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            raise CollectionFileError(f"{path} line {i} is not valid JSON (an interrupted write?). Move the file "
                                      f"aside or remove that line by hand, then re-run.") from None
        if rec["doc_id"] in out:
            raise CollectionFileError(f"{path} line {i}: {rec['doc_id']} recorded twice")
        out[rec["doc_id"]] = rec
    return out


@dataclass
class Collection:
    path: Path
    manifest: dict
    records: dict[str, dict]

    @property
    def collection_id(self) -> str:
        return self.manifest["collection_id"]

    def settings(self) -> Settings:
        d = self.manifest["deployments"]
        return Settings(tier1_deployment=d["tier1"], tier2_deployment=d["tier2"])

    @classmethod
    def load(cls, path: Path | str, check_fingerprint: bool = True) -> "Collection":
        path = Path(path)
        mf = path / "manifest.json"
        if not mf.exists():
            raise CollectionFileError(f"{mf} not found")
        manifest = json.loads(mf.read_text(encoding="utf-8"))
        if check_fingerprint and manifest["prompt_fingerprint"] != prompt_fingerprint():
            raise CollectionFileError(
                f"{path} was recorded with prompt fingerprint {manifest['prompt_fingerprint'][:12]}, the code now has "
                f"{prompt_fingerprint()[:12]}. Replaying it would answer different requests. Collect again.")
        return cls(path, manifest, read_records(path / "records.jsonl"))


# ------------------------------------------------------------------- replay

@dataclass
class ReplayDoc:
    doc_id: str
    decision: DocumentDecision
    extraction: ExtractionResult
    fidelity: list[dict]


@dataclass
class ReplayRun:
    policy: RoutingPolicy
    cap: str
    enforce: bool
    split: str
    docs: list[ReplayDoc] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)  # split documents not in the collection

    @property
    def approx_calls(self) -> int:
        return sum(not f["exact"] for d in self.docs for f in d.fidelity)

    @property
    def calls(self) -> int:
        return sum(len(d.fidelity) for d in self.docs)


class _CapturingExtractor(Extractor):
    """The real Extractor, keeping the last ExtractionResult so the eval can score accepted fields."""

    last: ExtractionResult | None = None

    def extract(self, *args, **kwargs) -> ExtractionResult:
        self.last = super().extract(*args, **kwargs)
        return self.last


def split_doc_ids(data_dir: Path, split: str) -> list[str]:
    """Doc ids of a split from ground_truth.jsonl, in doc_id order. Eval side only."""
    gt = Path(data_dir) / "ground_truth.jsonl"
    ids = [r["doc_id"] for r in map(json.loads, gt.read_text(encoding="utf-8").splitlines()) if r["split"] == split]
    return sorted(ids)


def run_replay(collection: Collection, data_dir: Path | str, split: str, policy: RoutingPolicy | str = "routed",
               cap: Decimal | str = config.DEFAULT_CAP_USD, *, enforce: bool = True,
               doc_ids: list[str] | None = None) -> ReplayRun:
    """One decision per collected document of the split, under policy and cap. No network."""
    data_dir = Path(data_dir)
    if isinstance(policy, str):
        policy = make_policy(policy)
    wanted = doc_ids if doc_ids is not None else split_doc_ids(data_dir, split)
    present = [d for d in sorted(wanted) if d in collection.records]
    out = ReplayRun(policy, str(cap), enforce, split, missing=[d for d in sorted(wanted) if d not in collection.records])

    settings = collection.settings()
    provider = ReplayProvider(collection.records)
    extractor = _CapturingExtractor(None, None, settings, run=RunState(UNLIMITED), render_image=lambda _: REPLAY_IMAGE,
                                    provider=provider, policy=policy)
    cost_model = build_cost_model(settings)
    matcher = Matcher(read_ledger(data_dir / "ledger.csv"))  # fresh per split, doc_id order
    for doc_id in present:
        rec = collection.records[doc_id]
        before = len(provider.fidelity)
        d = process_document(data_dir / rec["file"], doc_id, matcher, extractor, cap, cost_model=cost_model,
                             enforce=enforce)
        out.docs.append(ReplayDoc(doc_id, d, extractor.last, provider.fidelity[before:]))
    return out
