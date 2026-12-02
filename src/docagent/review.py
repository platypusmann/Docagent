"""Human review queue: append-only JSONL per run, folded into current state when read.

    python -m docagent.review list    --run <run_id or path> [--all] [--reason CODE]
    python -m docagent.review show    --run <run_id> <item_id>
    python -m docagent.review resolve --run <run_id> <item_id> --reviewer ID --action approve|reject --note TEXT
    python -m docagent.review stats   --run <run_id>
    python -m docagent.review verify  --run <run_id>

Two event types, one JSON object per line in logs/review/<run_id>.queue.jsonl:
- enqueued: a document needs a person. Carries the evidence and a pointer
  (file, seq, hash) to the audit log's decision entry for that document.
- resolved: a reviewer approved or rejected it. Carries a pointer to the
  human_review entry that records the resolution in the audit hash chain.

Writes to the queue only happen while holding the run's audit log writer
(the runner during a run, resolve afterwards), so the audit log's
single-writer lock also serialises queue writes. Resolve writes the audit
entry first and the queue event second. A crash in between leaves an audit
resolution with no queue event, which verify() reports.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from docagent.audit import DEFAULT_DIR as AUDIT_DIR
from docagent.audit import AuditError, AuditLogger, anchors_path, log_path, verify as verify_chain
from docagent.hashing import hash_obj, to_plain

DEFAULT_DIR = Path("logs/review")
ACTIONS = ("approve", "reject")
PAST = {"approve": "approved", "reject": "rejected"}
# INTERPRETATION: only human_review decisions are queued by default. A mismatch
# is a confident flag that goes to the run report, not a question for a person.
# Set enqueue_mismatch=True (run_sample.py --queue-mismatches) to queue them too.
ENQUEUE_MISMATCH_DEFAULT = False

REASON_TEXT = {
    "amount_mismatch": "The invoice total differs from the ledger amount.",
    "gst_mismatch": "The GST on the invoice differs from the ledger GST.",
    "abn_mismatch": "The ABN on the invoice is not the ABN the ledger holds for this vendor.",
    "currency_mismatch": "The invoice currency differs from the ledger currency.",
    "po_mismatch": "The purchase order number differs, or is present on only one side.",
    "date_drift": "The invoice date is some days away from the ledger date.",
    "date_swap": "The invoice date looks like the ledger date with day and month swapped.",
    "duplicate": "This invoice number and vendor were already seen in the ledger or earlier in the run.",
    "near_duplicate": "Another invoice from this vendor has the same total within 7 days.",
    "unknown_vendor": "The vendor is not in the ledger.",
    "vendor_borderline": "The vendor name is close to the ledger name but not close enough to be sure.",
    "not_in_ledger": "The vendor is known but this invoice number is not in the ledger.",
    "invoice_number_variant": "The invoice number only matches the ledger once separators are ignored.",
    "cancelled_in_ledger": "The matching ledger record is cancelled or void.",
    "internal_check_failed": "The invoice's own numbers do not add up.",
    "low_confidence": "The extraction could not produce a reading that passed validation.",
    "missing_required_field": "A required field could not be read from the invoice.",
    "budget_exhausted": "The per-document cost cap stopped the next extraction step, so nothing was validated.",
}


class ReviewError(Exception):
    pass


def queue_path(run_id: str, directory: Path = DEFAULT_DIR) -> Path:
    return Path(directory) / f"{run_id}.queue.jsonl"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def explain_escalation(reason: str) -> str:
    """Plain words for the extraction escalation reasons recorded by the pipeline."""
    kind, _, rest = reason.partition(":")
    if kind == "low_di_confidence":
        name, _, conf = rest.partition("=")
        return f"Document Intelligence read {name} with confidence {conf}, below the 0.90 threshold."
    if kind == "tier1_call_failed":
        return f"The first model call failed ({rest})."
    if kind == "parse_error":
        return f"The model returned a value that could not be parsed: {rest}."
    if kind == "missing":
        return f"The required field {rest} was missing."
    if kind.startswith("internal_check_"):
        return f"Internal check {kind.split('_')[2]} failed: {rest.replace('_', ' ')}."
    if kind == "tier2_failed":
        return f"The second model call did not pass validation: {rest}."
    if kind == "run_limit":
        return f"The run limit stopped processing: {rest}."
    return reason


# ------------------------------------------------------------------ state

@dataclass
class Item:
    enqueued: dict
    resolved: dict | None = None

    @property
    def item_id(self) -> str:
        return self.enqueued["item_id"]

    @property
    def pending(self) -> bool:
        return self.resolved is None


@dataclass
class QueueState:
    items: dict[str, Item] = field(default_factory=dict)

    @property
    def pending(self) -> list[Item]:
        return [i for i in self.items.values() if i.pending]

    @property
    def resolved(self) -> list[Item]:
        return [i for i in self.items.values() if not i.pending]


def read_events(path: Path) -> list[dict]:
    path = Path(path)
    if not path.exists():
        return []
    events = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        try:
            ev = json.loads(line)
        except json.JSONDecodeError as e:
            raise ReviewError(f"{path} line {n} is not valid JSON ({e.msg}). The queue is append-only, "
                              f"do not edit it. Copy it aside and investigate.") from None
        if ev.get("event") not in ("enqueued", "resolved"):
            raise ReviewError(f"{path} line {n}: unknown event {ev.get('event')!r}")
        events.append(ev)
    return events


def fold(events: list[dict]) -> QueueState:
    """Replay events in order into current state. Refuses histories the rules would never write."""
    state = QueueState()
    for n, ev in enumerate(events, start=1):
        item_id = ev["item_id"]
        if ev["event"] == "enqueued":
            if item_id in state.items:
                raise ReviewError(f"event {n}: {item_id} enqueued twice")
            state.items[item_id] = Item(ev)
        else:
            item = state.items.get(item_id)
            if item is None:
                raise ReviewError(f"event {n}: {item_id} resolved but never enqueued")
            if item.resolved is not None:
                raise ReviewError(f"event {n}: {item_id} resolved twice")
            item.resolved = ev
    return state


# ------------------------------------------------------------------ queue

class ReviewQueue:
    """One queue file per run. Appends only, fsync per event."""

    def __init__(self, path: Path | str, *, enqueue_mismatch: bool = ENQUEUE_MISMATCH_DEFAULT) -> None:
        self.path = Path(path)
        self.enqueue_mismatch = enqueue_mismatch

    @property
    def policy(self) -> list[str]:
        return ["human_review", "mismatch"] if self.enqueue_mismatch else ["human_review"]

    def should_enqueue(self, decision: str | None) -> bool:
        return decision in self.policy

    def state(self) -> QueueState:
        return fold(read_events(self.path))

    def _append(self, event: dict) -> dict:
        event = to_plain(event)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps(event, sort_keys=True, ensure_ascii=True) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
        return event

    def enqueue(self, decision: Any, decision_entry: dict, *, audit_file: Path, pdf_path: Path,
                fields: dict | None, ledger_row: dict | None, escalation_reasons: list[str] | None = None,
                unvalidated: dict | None = None) -> dict:
        if decision_entry is None or decision_entry.get("step") != "decision":
            raise ReviewError("enqueue needs the audit decision entry it points to")
        item_id = decision.doc_id
        if item_id in self.state().items:
            raise ReviewError(f"{item_id} is already in the queue")
        budget = decision.budget or {}
        return self._append({
            "event": "enqueued", "item_id": item_id, "run_id": decision_entry["run_id"], "ts": _now(),
            "decision": decision.decision, "reason_codes": list(decision.reason_codes), "source": decision.source,
            "tier_used": decision.tier_used, "fields": fields, "unvalidated": unvalidated,
            "escalation_reasons": list(escalation_reasons or []),
            "findings": [f for f in decision.findings if f.get("band") != "match"],
            "matched_ledger_index": decision.matched_ledger_index, "ledger_row": ledger_row,
            "cost": {"cap": budget.get("cap"), "spent": budget.get("spent"), "masked_actions": budget.get("masked_actions")},
            "pdf_path": str(pdf_path),
            "audit": {"file": str(audit_file), "seq": decision_entry["seq"], "hash": decision_entry["hash"]},
        })

    def resolve(self, item_id: str, *, reviewer: str, action: str, note: str, audit_log: AuditLogger) -> dict:
        """Record a resolution: audit human_review entry first, then the queue event.

        audit_log must be an open writer on this run's audit log, which also
        means this process holds the single-writer lock.
        """
        if action not in ACTIONS:
            raise ReviewError(f"action must be one of {ACTIONS}, got {action!r}")
        if not reviewer or not reviewer.strip():
            raise ReviewError("a reviewer id is required")
        if not note or not note.strip():
            raise ReviewError("a note is required: say why you approved or rejected the item")
        state = self.state()  # read under the audit lock, so nobody resolves in between
        item = state.items.get(item_id)
        if item is None:
            raise ReviewError(f"{item_id} is not in the queue (items: {sorted(state.items) or 'none'})")
        if not item.pending:
            r = item.resolved
            raise ReviewError(f"{item_id} was already resolved by {r['reviewer']} at {r['ts']} ({r['action']})")
        pointer = item.enqueued["audit"]
        if Path(pointer["file"]).resolve() != Path(audit_log.path).resolve():
            raise ReviewError(f"{item_id} points at {pointer['file']}, not the open audit log {audit_log.path}")

        entry = audit_log.log(
            "human_review", task_id=item_id, actor=f"reviewer:{reviewer}", input_hash=hash_obj(item.enqueued),
            output={"reviewer": reviewer, "action": action, "note": note, "queue_file": str(self.path),
                    "decision_entry": {"seq": pointer["seq"], "hash": pointer["hash"]}},
            decision=action, reason_codes=item.enqueued["reason_codes"])
        return self._append({
            "event": "resolved", "item_id": item_id, "run_id": entry["run_id"], "ts": entry["ts"],
            "reviewer": reviewer, "action": action, "note": note,
            "audit": {"file": str(audit_log.path), "seq": entry["seq"], "hash": entry["hash"]},
        })


# ------------------------------------------------------------- cross-check

@dataclass
class CheckResult:
    ok: bool
    message: str
    pending: int = 0
    resolved: int = 0


def verify(queue_file: Path | str, audit_file: Path | str) -> CheckResult:
    """Chain check, then every queue pointer against the audit log and back. First problem wins."""
    queue_file, audit_file = Path(queue_file), Path(audit_file)
    anchors = anchors_path(audit_file)
    chain = verify_chain(audit_file, anchors if anchors.exists() else None)
    if not chain.ok:
        return CheckResult(False, f"audit log: {chain.problem}")
    try:
        state = fold(read_events(queue_file))
    except ReviewError as e:
        return CheckResult(False, f"queue: {e}")
    entries = {e["seq"]: e for e in (json.loads(l) for l in audit_file.read_text(encoding="utf-8").splitlines())}

    start = next((e for e in entries.values() if e["step"] == "run_start"), None)
    policy = ["human_review"]
    if start and isinstance(start.get("output"), dict) and start["output"].get("review_policy"):
        policy = start["output"]["review_policy"]

    for item in state.items.values():
        ptr = item.enqueued["audit"]
        e = entries.get(ptr["seq"])
        if e is None or e["step"] != "decision" or e["task_id"] != item.item_id:
            return CheckResult(False, f"{item.item_id}: queue points at audit seq {ptr['seq']}, which is not the "
                                      f"decision entry for this item")
        if e["hash"] != ptr["hash"]:
            return CheckResult(False, f"{item.item_id}: queue pointer hash {ptr['hash'][:16]}... does not match "
                                      f"audit decision seq {ptr['seq']} hash {e['hash'][:16]}...")
        if item.resolved:
            rp = item.resolved["audit"]
            r = entries.get(rp["seq"])
            if r is None or r["step"] != "human_review" or r["task_id"] != item.item_id:
                return CheckResult(False, f"{item.item_id}: resolved in the queue but audit seq {rp['seq']} is not "
                                          f"its human_review entry (resolution missing from the audit log)")
            if r["hash"] != rp["hash"]:
                return CheckResult(False, f"{item.item_id}: resolution pointer hash does not match audit seq {rp['seq']}")
            out = r["output"] if isinstance(r["output"], dict) else {}
            if not out.get("redacted") and (out.get("action"), out.get("note"), out.get("reviewer")) != \
                    (item.resolved["action"], item.resolved["note"], item.resolved["reviewer"]):
                return CheckResult(False, f"{item.item_id}: queue resolution differs from audit seq {rp['seq']}")

    resolved_seqs = {i.resolved["audit"]["seq"] for i in state.items.values() if i.resolved}
    for e in entries.values():
        if e["step"] == "decision" and e["decision"] in policy and e["task_id"] not in state.items:
            return CheckResult(False, f"audit decision seq {e['seq']} for {e['task_id']} ({e['decision']}) "
                                      f"has no queue item")
        if e["step"] == "human_review" and e["seq"] not in resolved_seqs:
            return CheckResult(False, f"audit human_review seq {e['seq']} for {e['task_id']} has no matching "
                                      f"resolved event in the queue")
    return CheckResult(True, f"OK: {len(state.items)} items, every pointer matches the audit log, "
                             f"policy {policy}", len(state.pending), len(state.resolved))


# --------------------------------------------------------------------- cli

def _locate(run: str, review_dir: Path, audit_dir: Path) -> tuple[str, Path, Path]:
    """--run accepts a run_id, a queue file or an audit log file."""
    p = Path(run)
    name = p.name
    if name.endswith(".queue.jsonl"):
        run_id = name.removesuffix(".queue.jsonl")
    elif name.endswith(".jsonl"):
        run_id = name.removesuffix(".jsonl")
    else:
        run_id = run
    return run_id, queue_path(run_id, review_dir), log_path(run_id, audit_dir)


def _fmt(v: Any) -> str:
    return "-" if v in (None, "") else str(v)


def _cmd_list(q: ReviewQueue, args) -> int:
    items = list(q.state().items.values())
    if not args.all:
        items = [i for i in items if i.pending]
    if args.reason:
        items = [i for i in items if args.reason in i.enqueued["reason_codes"]]
    if not items:
        print("No items." if args.all else "No pending items.")
        return 0
    for i in items:
        status = "pending" if i.pending else f"{PAST[i.resolved['action']]} by {i.resolved['reviewer']}"
        print(f"{i.item_id:10} {status:22} {','.join(i.enqueued['reason_codes']) or '-':32} enqueued {i.enqueued['ts']}")
    return 0


FIELD_PAIRS = [("vendor_name", "vendor"), ("abn", "abn"), ("invoice_number", "invoice_number"),
               ("invoice_date", "invoice_date"), ("due_date", "due_date"), ("currency", "currency"),
               ("total", "amount"), ("gst", "gst"), ("po_number", "po_number"), (None, "status")]


def _cmd_show(q: ReviewQueue, args, audit_file: Path) -> int:
    item = q.state().items.get(args.item_id)
    if item is None:
        print(f"{args.item_id} is not in the queue")
        return 2
    ev = item.enqueued
    print(f"Item {item.item_id}  run {ev['run_id']}  "
          f"{'PENDING' if item.pending else 'RESOLVED: ' + item.resolved['action']}")
    print(f"Decision {ev['decision']} from {ev['source']}, tier used {ev['tier_used']}, enqueued {ev['ts']}")
    print(f"PDF: {ev['pdf_path']}")
    print(f"Cost: spent {_fmt(ev['cost']['spent'])} of cap {_fmt(ev['cost']['cap'])} USD, "
          f"masked {ev['cost']['masked_actions'] or '-'}\n")

    print("Why it is here")
    for code in ev["reason_codes"]:
        print(f"  {code}: {REASON_TEXT.get(code, code)}")
    for r in ev["escalation_reasons"]:
        print(f"  extraction: {explain_escalation(r)}")
    for f in ev["findings"]:
        print(f"  {f['band']}: {f['rule']} - invoice {_fmt(f['invoice_value'])} vs ledger {_fmt(f['ledger_value'])}"
              f" ({f['detail']})")
    print()

    fields, row = ev["fields"], ev["ledger_row"]
    source = "validated fields"
    if fields is None and ev.get("unvalidated"):
        un = ev["unvalidated"]
        key = next((k for k in ("tier2_lines", "tier2", "tier1", "docintel") if k in un), None)
        fields, source = un.get(key), f"UNVALIDATED {key} output (not accepted, shown for context)"
    print(f"{'field':16} {'invoice (' + source + ')':52} ledger" if row else
          f"{'field':16} invoice ({source})   no ledger row matched")
    for ours, theirs in FIELD_PAIRS:
        inv = fields.get(ours) if (fields and ours) else None
        led = row.get(theirs) if row else None
        if ours is None and not row:
            continue
        flag = "  <- differs" if row and ours and inv is not None and led is not None and str(inv) != str(led) else ""
        label = ours or theirs
        print(f"{label:16} {_fmt(inv):52} {_fmt(led) if row else ''}{flag}")
    print()

    if not item.pending:
        r = item.resolved
        print(f"Resolution: {r['action']} by {r['reviewer']} at {r['ts']}\n  note: {r['note']}\n")
    if audit_file.exists():
        print(f"Audit entries for {item.item_id} in {audit_file}")
        for line in audit_file.read_text(encoding="utf-8").splitlines():
            e = json.loads(line)
            if e["task_id"] == item.item_id:
                extra = f" decision={e['decision']}" if e["decision"] else ""
                print(f"  seq {e['seq']:>3}  {e['step']:12} {e['actor']:22} hash {e['hash'][:16]}...{extra}")
    return 0


def _cmd_resolve(q: ReviewQueue, args, run_id: str, audit_file: Path) -> int:
    # Fast checks before taking the audit lock, repeated under the lock inside resolve().
    state = q.state()
    if args.item_id not in state.items:
        print(f"Refused: {args.item_id} is not in the queue")
        return 1
    if not state.items[args.item_id].pending:
        r = state.items[args.item_id].resolved
        print(f"Refused: {args.item_id} was already resolved by {r['reviewer']} ({r['action']})")
        return 1
    if not args.note.strip():
        print("Refused: a note is required")
        return 1
    try:
        with AuditLogger(audit_file, run_id) as log:  # same lock and verify-on-open as a run
            ev = q.resolve(args.item_id, reviewer=args.reviewer, action=args.action, note=args.note, audit_log=log)
            from docagent import telemetry
            telemetry.anchor(log, "human_review", args.item_id)
    except (AuditError, ReviewError) as e:
        print(f"Refused: {e}")
        return 1
    print(f"Resolved {args.item_id}: {ev['action']} by {ev['reviewer']}, audit seq {ev['audit']['seq']} "
          f"hash {ev['audit']['hash'][:16]}...")
    return 0


def _cmd_stats(q: ReviewQueue) -> int:
    state = q.state()
    print(f"Items: {len(state.items)}   pending: {len(state.pending)}   resolved: {len(state.resolved)}")
    actions = Counter(i.resolved["action"] for i in state.resolved)
    print(f"Resolved: approve {actions['approve']}, reject {actions['reject']}")
    codes: dict[str, Counter] = {}
    for i in state.items.values():
        for c in i.enqueued["reason_codes"] or ["(none)"]:
            codes.setdefault(c, Counter())["pending" if i.pending else i.resolved["action"]] += 1
    if codes:
        print(f"{'reason code':26} {'pending':>8} {'approve':>8} {'reject':>8}")
        for c in sorted(codes):
            print(f"{c:26} {codes[c]['pending']:>8} {codes[c]['approve']:>8} {codes[c]['reject']:>8}")
    return 0


def _cli(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m docagent.review", description="Human review queue.")
    p.add_argument("--review-dir", type=Path, default=DEFAULT_DIR)
    p.add_argument("--audit-dir", type=Path, default=AUDIT_DIR)
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("list", "show", "resolve", "stats", "verify"):
        sp = sub.add_parser(name)
        sp.add_argument("--run", required=True, help="run_id, or a queue or audit log path")
        if name == "list":
            sp.add_argument("--all", action="store_true", help="include resolved items")
            sp.add_argument("--reason", help="only items with this reason code")
        if name in ("show", "resolve"):
            sp.add_argument("item_id")
        if name == "resolve":
            sp.add_argument("--reviewer", required=True)
            sp.add_argument("--action", required=True, choices=ACTIONS)
            sp.add_argument("--note", required=True)
    args = p.parse_args(argv)

    run_id, qfile, afile = _locate(args.run, args.review_dir, args.audit_dir)
    if not qfile.exists():
        print(f"No queue file {qfile}")
        return 2
    q = ReviewQueue(qfile)
    try:
        if args.cmd == "list":
            return _cmd_list(q, args)
        if args.cmd == "show":
            return _cmd_show(q, args, afile)
        if args.cmd == "resolve":
            return _cmd_resolve(q, args, run_id, afile)
        if args.cmd == "stats":
            return _cmd_stats(q)
        chain = verify_chain(afile, anchors_path(afile) if anchors_path(afile).exists() else None)
        print(f"Audit chain: {chain.summary()}")
        res = verify(qfile, afile)
        print(f"Queue cross-check: {res.message}")
        return 0 if (chain.ok and res.ok) else 1
    except ReviewError as e:
        print(f"Error: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(_cli())
