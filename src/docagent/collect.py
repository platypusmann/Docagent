"""Collection run: record Document Intelligence, Tier 1 and Tier 2 for every document, once.

    python scripts/collect.py --data-dir data/synthetic --split all --dry-run

Each document goes through the real Extractor with a RecordingProvider around
the live provider, under RoutingPolicy(always_tier2=True): Tier 1 exactly as
the live pipeline builds it, then Tier 2 with the page image on every
document. When the default config would escalate, Tier 2 gets the real
escalation reasons and kind (tier2_lines when Tier 1 failed check 4 or DI found
no lines). When it would not, Tier 2 gets the reason evaluation_second_read
through the unchanged prompt builder. Every call goes through the cost guard
hooks and the real budget cost model.

This module never reads ground truth. Documents come from the invoices folder,
the split filter from the label-free splits.json (docagent.splits), and the
ground truth file is only hashed for the manifest. It prints run-level counts,
tokens, spend and failures, never per-document correctness.

Files in the collection folder:
- manifest.json: written once, see collection_manifest
- records.jsonl: one line per completed document, appended and fsynced
- spend.jsonl: one line per charged model call, so partial documents count too
- sessions.jsonl: start and end of every session
- .lock: pid of the running collector
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Callable

from docagent.budget import CostModel, TaskBudget
from docagent.extraction import config
from docagent.extraction.config import Settings
from docagent.extraction.docintel import DocIntel, map_result
from docagent.extraction.llm import LLMHeader, LLMHeaderWithLines, build_messages, estimate_input_tokens
from docagent.extraction.models import CallUsage, PlannedCall, RunState, to_jsonable
from docagent.extraction.pipeline import EVALUATION_SECOND_READ, Extractor, RoutingPolicy
from docagent.extraction.providers import LiveProvider, RecordingProvider, dumps_record
from docagent.hashing import sha256_hex
from docagent.replay import UNLIMITED, read_records
from docagent.runner import _git_state, build_cost_model, run_manifest
from docagent.splits import ground_truth_sha, read_split_index

DEFAULT_MAX_USD = "2.00"
DEFAULT_MAX_NEW_DI_PAGES = 100
DEFAULT_OUT = Path("data/cache/collections/main")
COLLECT_POLICY = RoutingPolicy(name="collect", always_tier2=True)
MODEL_KINDS = ("tier1", "tier2", "tier2_lines")
# Time plan, mean latencies seen in the step 8 to 10 sample runs (tier1 3.1 s over
# 25 calls, tier2 7.3 s over 6, live DI 8.6 s over 5), rounded up.
PLAN_LATENCY_S = {"docintel_live": 9.0, "tier1": 3.5, "tier2": 8.0}
# Dry run: room for escalation reason text in the Tier 2 estimate, which is
# unknown before Tier 1 has run.
PLAN_REASON_TOKENS = 100
_RESUME_KEYS = ("prompt_fingerprint", "deployments", "ledger_sha256", "ground_truth_sha256")
_RESUME_ROUTING_KEYS = ("calls", "image_dpi", "image_detail", "docintel_pages", "docintel_locale")


class Refused(Exception):
    """A safety check refused the run. Nothing was called."""


# --------------------------------------------------------------- documents

def list_documents(data_dir: Path, split: str, limit: int | None) -> list[tuple[str, str]]:
    """(doc_id, file relative to data_dir) in doc_id order, from the invoices folder."""
    pdfs = sorted((Path(data_dir) / "invoices").glob("*.pdf"), key=lambda p: p.stem)
    docs = [(p.stem, f"invoices/{p.name}") for p in pdfs]
    if split != "all":
        idx = read_split_index(data_dir)
        docs = [d for d in docs if idx.get(d[0]) == split]
    return docs[:limit] if limit else docs


# ---------------------------------------------------------------- manifest

def collection_manifest(settings: Settings, data_dir: Path, collection_id: str, git: dict, extra: dict) -> dict:
    m = run_manifest(settings, "none (run-level --max-usd only)", {
        "kind": "collection",
        "collection_id": collection_id,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "data_dir": str(data_dir),
        "ledger_sha256": sha256_hex((Path(data_dir) / "ledger.csv").read_bytes()),
        "ground_truth_sha256": ground_truth_sha(data_dir),
        "collect_policy": COLLECT_POLICY.to_dict(),
        "second_read_reason": EVALUATION_SECOND_READ,
        **extra,
    })
    m["git"] = git
    return m


def check_resume(old: dict, new: dict) -> None:
    diffs = [k for k in _RESUME_KEYS if old.get(k) != new.get(k)
             and not (k == "ground_truth_sha256" and None in (old.get(k), new.get(k)))]
    diffs += [f"routing.{k}" for k in _RESUME_ROUTING_KEYS
              if old.get("routing", {}).get(k) != new.get("routing", {}).get(k)]
    if diffs:
        raise Refused(f"refusing to resume: {', '.join(diffs)} differ from the existing collection. "
                      f"Start a new collection with a different --out.")


# -------------------------------------------------------------------- lock

class CollectionLock:
    def __init__(self, folder: Path) -> None:
        self.path = Path(folder) / ".lock"

    def __enter__(self) -> "CollectionLock":
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            holder = self.path.read_text(encoding="utf-8", errors="replace").strip() or "unknown"
            raise Refused(f"{self.path.parent} is locked by another collector ({holder}). If no collector is "
                          f"running (a crash), delete {self.path} by hand.") from None
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(f"pid {os.getpid()} since {datetime.now(timezone.utc).isoformat()}\n")
        return self

    def __exit__(self, *exc: Any) -> None:
        try:
            self.path.unlink()
        except FileNotFoundError:
            pass


def _append(path: Path, obj: dict) -> None:
    with path.open("a", encoding="utf-8", newline="\n") as fh:
        fh.write(dumps_record(obj) + "\n")
        fh.flush()
        os.fsync(fh.fileno())


def _read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def billed_model_spend(folder: Path) -> Decimal:
    """Every charged model call so far, including documents that never completed."""
    return sum((Decimal(r["actual_usd"]) for r in _read_jsonl(Path(folder) / "spend.jsonl") if r["model"]),
               Decimal(0))


# -------------------------------------------------------------------- plan

@dataclass
class Plan:
    in_scope: list[tuple[str, str]]
    recorded: list[str]
    pending: list[tuple[str, str]]
    di_cached: int
    new_di_pages: int
    worst: dict[str, Decimal] = field(default_factory=dict)
    worst_from_cache: int = 0
    spent_so_far: Decimal = Decimal(0)

    @property
    def worst_total(self) -> Decimal:
        return sum(self.worst.values(), Decimal(0))

    def seconds(self) -> float:
        n = len(self.pending)
        return (self.new_di_pages * max(PLAN_LATENCY_S["docintel_live"], config.DOCINTEL_MIN_INTERVAL_S)
                + n * (PLAN_LATENCY_S["tier1"] + PLAN_LATENCY_S["tier2"]))


def _worst_for(di_raw: dict, settings: Settings, cost_model: CostModel) -> tuple[Decimal, Decimal]:
    di = map_result(di_raw)
    est1 = estimate_input_tokens(build_messages(di), LLMHeader)
    msgs2 = build_messages(di, escalation_reasons=[EVALUATION_SECOND_READ], image_data_url="data:image/jpeg;base64,",
                           want_lines=True)
    est2 = estimate_input_tokens(msgs2, LLMHeaderWithLines) + PLAN_REASON_TOKENS
    w1 = cost_model.worst_case(PlannedCall("tier1", settings.tier1_deployment, est1,
                                           settings.calls["tier1"].max_completion_tokens))
    w2 = cost_model.worst_case(PlannedCall("tier2_lines", settings.tier2_deployment, est2,
                                           settings.calls["tier2_lines"].max_completion_tokens, images=1))
    return w1, w2


def make_plan(data_dir: Path, folder: Path, docs: list[tuple[str, str]], di_cache: DocIntel, settings: Settings,
              cost_model: CostModel) -> Plan:
    recorded = read_records(folder / "records.jsonl")
    pending = [d for d in docs if d[0] not in recorded]
    cached_raw: dict[str, dict] = {}
    for doc_id, rel in pending:
        p = di_cache.cache_path((Path(data_dir) / rel).read_bytes())
        if p.exists():
            cached_raw[doc_id] = json.loads(p.read_text(encoding="utf-8"))
    plan = Plan(docs, [d for d, _ in docs if d in recorded], pending, len(cached_raw),
                len(pending) - len(cached_raw), spent_so_far=billed_model_spend(folder))
    # Worst case: exact for documents whose DI result is cached. For the rest,
    # INTERPRETATION: the largest cached worst case, or a 3000 token request if none is cached.
    per_doc = [_worst_for(raw, settings, cost_model) for raw in cached_raw.values()]
    if per_doc:
        w1max, w2max = max(w[0] for w in per_doc), max(w[1] for w in per_doc)
    else:
        w1max = cost_model.worst_case(PlannedCall("tier1", settings.tier1_deployment, 3000,
                                                  settings.calls["tier1"].max_completion_tokens))
        w2max = cost_model.worst_case(PlannedCall("tier2_lines", settings.tier2_deployment, 3000 + 1105,
                                                  settings.calls["tier2_lines"].max_completion_tokens, images=1))
    uncached = len(pending) - len(per_doc)
    plan.worst = {"tier1": sum((w[0] for w in per_doc), Decimal(0)) + w1max * uncached,
                  "tier2": sum((w[1] for w in per_doc), Decimal(0)) + w2max * uncached}
    plan.worst_from_cache = len(per_doc)
    return plan


def print_plan(plan: Plan, folder: Path, split: str, limit: int | None, max_usd: Decimal, max_new: int,
               git: dict, say: Callable[[str], None]) -> None:
    ids = [d for d, _ in plan.in_scope]
    shown = ", ".join(ids) if len(ids) <= 6 else f"{', '.join(ids[:3])} ... {', '.join(ids[-2:])}"
    say(f"Collection folder: {folder} ({'resuming, ' + str(len(plan.recorded)) + ' recorded' if plan.recorded else 'new'})")
    say(f"  documents in scope: {len(ids)} (split {split}, limit {limit or 'none'}): {shown}")
    say(f"  to collect now: {len(plan.pending)}   already recorded: {len(plan.recorded)}")
    say(f"  Document Intelligence: {plan.di_cached} cached, {plan.new_di_pages} new live pages "
        f"(--max-new-di-pages {max_new}), throttle {config.DOCINTEL_MIN_INTERVAL_S} s between live calls")
    n = len(plan.pending)
    say(f"  expected calls: docintel live {plan.new_di_pages}, tier1 {n}, tier2 or tier2_lines {n}")
    say(f"  worst-case model spend (budget module, every Tier 2 priced as tier2_lines, exact for "
        f"{plan.worst_from_cache} cached documents): tier1 {plan.worst['tier1']:.4f}, tier2 {plan.worst['tier2']:.4f}, "
        f"total {plan.worst_total:.4f} USD")
    say(f"  billed model spend already in this collection: {plan.spent_so_far:.6f} USD   --max-usd {max_usd}")
    if plan.spent_so_far + plan.worst_total > max_usd:
        say(f"  note: the worst case is above --max-usd. The collector checks every call's worst case against "
            f"what is left and stops cleanly before passing it, so the run may end early and resumable.")
    mins = plan.seconds() / 60
    say(f"  time estimate: about {mins:.0f} min ({plan.new_di_pages} live DI at "
        f"{max(PLAN_LATENCY_S['docintel_live'], config.DOCINTEL_MIN_INTERVAL_S):.0f} s, then "
        f"{PLAN_LATENCY_S['tier1']:.1f} s Tier 1 and {PLAN_LATENCY_S['tier2']:.1f} s Tier 2 per document)")
    dirty = git.get("dirty")
    say(f"  git: commit {(git.get('commit') or 'unknown')[:12]}, tree {'dirty' if dirty else 'clean' if dirty is False else 'unknown'}")


# --------------------------------------------------------------------- run

@dataclass
class SessionStats:
    recorded: int = 0
    calls: Counter = field(default_factory=Counter)  # (kind, outcome)
    tokens: dict = field(default_factory=lambda: defaultdict(Counter))  # kind -> input/output/reasoning
    model_usd: Decimal = Decimal(0)
    modelled_usd: Decimal = Decimal(0)
    live_di: int = 0
    escalated_by_default: int = 0
    status: str = "running"


def run_collection(
    data_dir: Path,
    out: Path,
    *,
    settings: Settings,
    split: str = "all",
    limit: int | None = None,
    max_usd: Decimal | str = DEFAULT_MAX_USD,
    max_new_di_pages: int = DEFAULT_MAX_NEW_DI_PAGES,
    allow_dirty: bool = False,
    dry_run: bool = False,
    make_clients: Callable[[], tuple[DocIntel, Any]] | None = None,
    di_cache_dir: Path = config.CACHE_DIR / "docintel",
    git_state: Callable[[], dict] = _git_state,
    render_image: Callable[[bytes], str] | None = None,
    say: Callable[[str], None] = print,
) -> int:
    """0 done, 2 refused, 3 stopped by --max-usd (resumable), 1 error (resumable)."""
    data_dir, out = Path(data_dir), Path(out)
    max_usd = Decimal(str(max_usd))
    cost_model = build_cost_model(settings)
    try:
        docs = list_documents(data_dir, split, limit)
    except (FileNotFoundError, ValueError) as e:
        say(f"Refused: {e}")
        return 2
    if not docs:
        say("Refused: no documents in scope")
        return 2

    git = git_state()
    manifest_path = out / "manifest.json"
    new_manifest = collection_manifest(settings, data_dir, out.name, git, {"split": split, "limit": limit})
    old_manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else None
    try:
        if old_manifest is not None:
            check_resume(old_manifest, new_manifest)
        plan = make_plan(data_dir, out, docs, DocIntel(None, di_cache_dir), settings, cost_model)
    except (Refused, ValueError) as e:
        say(f"Refused: {e}")
        return 2

    print_plan(plan, out, split, limit, max_usd, max_new_di_pages, git, say)
    if dry_run:
        say("Dry run: no Azure calls made.")
        return 0
    if git.get("dirty") is not False and not allow_dirty:
        say("Refused: the git tree is dirty (or its state is unknown). Commit first, or pass --allow-dirty "
            "for a throwaway collection.")
        return 2
    if plan.new_di_pages > max_new_di_pages:
        say(f"Refused: {plan.new_di_pages} new Document Intelligence pages needed, over --max-new-di-pages "
            f"{max_new_di_pages}. The F0 tier has 500 free pages a month.")
        return 2
    if not plan.pending:
        say("Nothing to collect: every document in scope is already recorded.")
        return 0
    if plan.spent_so_far >= max_usd:
        say(f"Refused: this collection has already billed {plan.spent_so_far:.6f} USD, at or over --max-usd {max_usd}.")
        return 2
    if make_clients is None:
        raise ValueError("make_clients is required for a live run")

    try:
        with CollectionLock(out):
            return _collect(data_dir, out, plan, settings, cost_model, max_usd, old_manifest, new_manifest,
                            make_clients, render_image, say)
    except Refused as e:
        say(f"Refused: {e}")
        return 2


def _collect(data_dir: Path, out: Path, plan: Plan, settings: Settings, cost_model: CostModel, max_usd: Decimal,
             old_manifest: dict | None, new_manifest: dict, make_clients, render_image, say) -> int:
    recorded_now = read_records(out / "records.jsonl")  # re-read under the lock
    plan.pending = [d for d in plan.pending if d[0] not in recorded_now]
    if old_manifest is None:
        (out / "manifest.json").write_text(json.dumps(to_jsonable(new_manifest), indent=1, default=str) + "\n",
                                           encoding="utf-8")
    session = {"event": "start", "ts": datetime.now(timezone.utc).isoformat(), "pid": os.getpid(),
               "pending": len(plan.pending), "max_usd": str(max_usd), "git": new_manifest["git"]}
    _append(out / "sessions.jsonl", session)

    docintel, llm = make_clients()
    recording = RecordingProvider(LiveProvider(docintel, llm))
    kwargs = {"render_image": render_image} if render_image is not None else {}
    extractor = Extractor(None, None, settings, run=RunState(UNLIMITED), provider=recording, policy=COLLECT_POLICY,
                          **kwargs)
    stats = SessionStats()
    spent_before = plan.spent_so_far
    total = len(plan.in_scope)
    done = len(plan.recorded)
    error: str | None = None

    for doc_id, rel in plan.pending:
        pdf = (data_dir / rel).read_bytes()
        budget = TaskBudget(Decimal("1000000"), cost_model)  # accounting only, no per-document cap
        stop: dict[str, Any] = {}

        def before_call(planned: PlannedCall) -> bool:
            if planned.kind in MODEL_KINDS:
                wc = cost_model.worst_case(planned)
                billed = spent_before + stats.model_usd
                if wc is None or billed + wc > max_usd:
                    stop["reason"] = (f"next {planned.kind} worst case {wc} on top of {billed:.6f} billed "
                                      f"would pass --max-usd {max_usd}")
                    return False
            return budget.can_afford(planned)

        def after_call(planned: PlannedCall, usage: CallUsage) -> None:
            entry = budget.charge_usage(planned, usage)
            is_model = planned.kind in MODEL_KINDS
            if is_model:
                stats.model_usd += entry.actual
                stats.calls[(planned.kind, usage.outcome)] += 1
                t = stats.tokens[planned.kind]
                t["input"] += usage.prompt_tokens
                t["output"] += usage.completion_tokens
                t["reasoning"] += usage.reasoning_tokens
            elif not usage.from_cache:
                stats.live_di += 1
            stats.modelled_usd += entry.actual
            _append(out / "spend.jsonl", {"doc_id": doc_id, "kind": planned.kind, "model": is_model,
                                          "actual_usd": str(entry.actual), "worst_case_usd": str(entry.worst_case),
                                          "usage_known": entry.usage_known, "from_cache": entry.from_cache,
                                          "ts": datetime.now(timezone.utc).isoformat()})

        try:
            res = extractor.extract(pdf, doc_id, before_call=before_call, after_call=after_call)
        except Exception as e:  # stop on the first error, never loop
            recording.pop(doc_id)
            error = f"{doc_id}: {type(e).__name__}: {str(e)[:300]}"
            break
        rec = recording.pop(doc_id)
        if stop:
            stats.status = "stopped_max_usd"
            say(f"Stopped before {doc_id}: {stop['reason']}. {doc_id} is not recorded. Resumable.")
            break
        tier2 = [c for c in rec["calls"] if c["kind"] in ("tier2", "tier2_lines")]
        escalated = bool(tier2) and tier2[0]["reasons"] != [EVALUATION_SECOND_READ]
        stats.escalated_by_default += escalated
        rec.update({
            "file": rel,
            "collected_at": datetime.now(timezone.utc).isoformat(),
            "default_escalates": escalated,
            "default_escalation_reasons": tier2[0]["reasons"] if escalated else [],
            "lowest_critical": {"field": res.lowest_critical_field, "confidence": res.min_critical_confidence},
            "spend": {"model_usd": str(sum((e.actual for e in budget.entries if e.kind in MODEL_KINDS), Decimal(0))),
                      "modelled_usd": str(budget.spent), "ledger": [e.to_dict() for e in budget.entries]},
        })
        _append(out / "records.jsonl", rec)
        stats.recorded += 1
        done += 1
        say(f"  [{done}/{total}] {doc_id} recorded   billed model spend {spent_before + stats.model_usd:.6f} USD")

    if error:
        stats.status = "error"
    elif stats.status == "running":
        stats.status = "complete"
    _append(out / "sessions.jsonl", {"event": "end", "ts": datetime.now(timezone.utc).isoformat(),
                                     "status": stats.status, "error": error, "recorded": stats.recorded,
                                     "model_usd": str(stats.model_usd), "modelled_usd": str(stats.modelled_usd)})
    _summary(out, stats, spent_before, max_usd, total, docintel, error, say)
    return {"complete": 0, "stopped_max_usd": 3}.get(stats.status, 1)


def _summary(out: Path, stats: SessionStats, spent_before: Decimal, max_usd: Decimal, total: int, docintel: DocIntel,
             error: str | None, say) -> None:
    recorded = read_records(out / "records.jsonl")
    say("=== Collection summary")
    say(f"  status: {stats.status}" + (f"   error: {error}" if error else ""))
    say(f"  recorded this session: {stats.recorded}   recorded in collection: {len(recorded)}   in scope: {total}")
    by_kind: dict[str, Counter] = defaultdict(Counter)
    for (kind, outcome), n in stats.calls.items():
        by_kind[kind][outcome] += n
    say(f"  model calls: {', '.join(f'{k} {dict(v)}' for k, v in sorted(by_kind.items())) or 'none'}   "
        f"live DI calls: {getattr(docintel, 'live_calls', stats.live_di)}")
    failures = {f"{k}:{o}": n for (k, o), n in stats.calls.items() if o != "ok"}
    say(f"  failures: {failures or 'none'}")
    for kind, t in sorted(stats.tokens.items()):
        say(f"  tokens {kind:11} input {t['input']}, output {t['output']} (reasoning {t['reasoning']})")
    say(f"  default config would escalate: {stats.escalated_by_default} of {stats.recorded} documents this session")
    say(f"  billed model spend: {stats.model_usd:.6f} USD this session, "
        f"{spent_before + stats.model_usd:.6f} USD in this collection (--max-usd {max_usd})")
    say(f"  modelled spend including DI pages at 0.01: {stats.modelled_usd:.6f} USD this session")
    if stats.status != "complete":
        say("  resumable: re-run the same command to continue from the next unrecorded document")


# --------------------------------------------------------------------- CLI

def main(argv: list[str] | None = None, *, make_clients=None, settings: Settings | None = None,
         **kwargs: Any) -> int:
    p = argparse.ArgumentParser(description="Record DI, Tier 1 and Tier 2 outputs for offline replay.")
    p.add_argument("--data-dir", type=Path, default=Path("data/synthetic"))
    p.add_argument("--split", choices=["dev", "test", "all"], default="all")
    p.add_argument("--limit", type=int, default=None, help="first N documents of the split, in doc_id order")
    p.add_argument("--out", type=Path, default=DEFAULT_OUT, help="collection folder, re-use it to resume")
    p.add_argument("--max-usd", default=DEFAULT_MAX_USD, help="ceiling on billed model spend for the collection")
    p.add_argument("--max-new-di-pages", type=int, default=DEFAULT_MAX_NEW_DI_PAGES)
    p.add_argument("--allow-dirty", action="store_true", help="allow a dirty git tree (throwaway collections)")
    p.add_argument("--dry-run", action="store_true", help="print the plan, make no Azure calls")
    args = p.parse_args(argv)
    if args.limit is not None and args.limit < 1:
        print("--limit must be at least 1")
        return 2
    try:
        max_usd = Decimal(args.max_usd)
    except Exception:
        print(f"--max-usd must be a number, got {args.max_usd!r}")
        return 2
    settings = settings or Settings.from_env()
    t0 = time.monotonic()
    rc = run_collection(args.data_dir, args.out, settings=settings, split=args.split, limit=args.limit,
                        max_usd=max_usd, max_new_di_pages=args.max_new_di_pages, allow_dirty=args.allow_dirty,
                        dry_run=args.dry_run, make_clients=make_clients, **kwargs)
    if not args.dry_run:
        print(f"  wall time: {time.monotonic() - t0:.0f} s")
    return rc


if __name__ == "__main__":
    sys.exit(main())
