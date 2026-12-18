"""Human review queue: folding, rules, audit integration, cross-check, runner policy, CLI. All offline."""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal as D
from pathlib import Path

import pytest

from docagent import review
from docagent.audit import AuditError, AuditLogger, verify as verify_chain
from docagent.matcher import Matcher
from docagent.review import ReviewError, ReviewQueue, fold, queue_path
from docagent.runner import process_document
from docagent.schema import LedgerRow
from test_extraction import PDF, completion, di_raw, header, make

ABN = "51824753556"
RUN = "run_t"


def row(number, when, po="PO-50001"):
    return LedgerRow(vendor="Wattlebird Office Supplies Pty Ltd", abn=ABN, invoice_number=number,
                     invoice_date=when, due_date=None, currency="AUD", amount=D("330.00"), gst=D("30.00"),
                     po_number=po, status="open")


LEDGER = [
    row("WOS-1001", date(2026, 3, 9)),
    row("WOS-1002", date(2026, 3, 20), po="PO-99999"),  # PO differs: mismatch
    row("WOS-1003", date(2026, 4, 2), po=None),  # PO missing on ledger: human_review
]
# (task, cap, DI confidence, invoice number, invoice date) -> expected decision
DOCS = [
    ("doc_a", "0.05", 0.97, "WOS-1001", "2026-03-09"),  # match
    ("doc_b", "0.02", 0.50, "WOS-1001", "2026-03-09"),  # Tier 1 fails a check, Tier 2 masked: budget_exhausted
    ("doc_c", "0.05", 0.97, "WOS-1002", "2026-03-20"),  # mismatch, po_mismatch
    ("doc_d", "0.05", 0.97, "WOS-1003", "2026-04-02"),  # human_review, po_mismatch
]


def build_run(tmp_path: Path, enqueue_mismatch: bool = False):
    audit_file = tmp_path / "audit" / f"{RUN}.jsonl"
    q = ReviewQueue(queue_path(RUN, tmp_path / "review"), enqueue_mismatch=enqueue_mismatch)
    matcher = Matcher(LEDGER)
    decisions = {}
    with AuditLogger(audit_file, RUN) as log:
        log.log("run_start", actor="test", output={"review_policy": q.policy})
        for task, cap, conf, number, when in DOCS:
            due = {"2026-03-09": "2026-03-23", "2026-03-20": "2026-04-03", "2026-04-02": "2026-04-16"}[when]
            h = header(invoice_number=number, invoice_date=when, due_date=due)
            # doc_b: Tier 1 GST 35.00 fails a check, so its masked Tier 2 is not a confidence-only fallback.
            t1 = header(invoice_number=number, invoice_date=when, due_date=due, gst="35.00") if task == "doc_b" else h
            ex, _, _ = make(tmp_path / task, [di_raw(conf=conf)], [completion(t1), completion(h)])
            pdf = tmp_path / f"{task}.pdf"
            pdf.write_bytes(PDF + task.encode())
            decisions[task] = process_document(pdf, task, matcher, ex, cap, audit=log, queue=q)
        log.log("run_end", actor="test")
    return audit_file, q, decisions


@pytest.fixture
def run(tmp_path):
    return build_run(tmp_path)


def cli(tmp_path, *args):
    return review._cli(["--review-dir", str(tmp_path / "review"), "--audit-dir", str(tmp_path / "audit"), *args])


def resolve(q, audit_file, item, action="approve", note="checked against the PDF", reviewer="ranveer"):
    with AuditLogger(audit_file, RUN) as log:
        return q.resolve(item, reviewer=reviewer, action=action, note=note, audit_log=log)


# --------------------------------------------------------------- folding

def test_fold_gives_pending_and_resolved():
    events = [
        {"event": "enqueued", "item_id": "a"}, {"event": "enqueued", "item_id": "b"},
        {"event": "enqueued", "item_id": "c"},
        {"event": "resolved", "item_id": "b", "action": "approve"},
    ]
    state = fold(events)
    assert sorted(i.item_id for i in state.pending) == ["a", "c"]
    assert [i.item_id for i in state.resolved] == ["b"]


@pytest.mark.parametrize("events, msg", [
    ([{"event": "enqueued", "item_id": "a"}, {"event": "enqueued", "item_id": "a"}], "enqueued twice"),
    ([{"event": "resolved", "item_id": "a"}], "never enqueued"),
    ([{"event": "enqueued", "item_id": "a"}, {"event": "resolved", "item_id": "a"},
      {"event": "resolved", "item_id": "a"}], "resolved twice"),
])
def test_fold_refuses_impossible_histories(events, msg):
    with pytest.raises(ReviewError, match=msg):
        fold(events)


# ---------------------------------------------------------- runner policy

def test_runner_enqueues_exactly_the_human_review_decisions(run):
    audit_file, q, decisions = run
    assert {t: d.decision for t, d in decisions.items()} == \
        {"doc_a": "match", "doc_b": "human_review", "doc_c": "mismatch", "doc_d": "human_review"}
    items = q.state().items
    assert sorted(items) == ["doc_b", "doc_d"]
    assert items["doc_b"].enqueued["reason_codes"] == ["budget_exhausted"]
    assert items["doc_b"].enqueued["source"] == "extraction" and items["doc_b"].enqueued["ledger_row"] is None
    assert items["doc_d"].enqueued["reason_codes"] == ["po_mismatch"] and items["doc_d"].enqueued["source"] == "matcher"
    assert items["doc_d"].enqueued["ledger_row"]["invoice_number"] == "WOS-1003"
    assert [f["rule"] for f in items["doc_d"].enqueued["findings"]] == ["po_number"]  # only the non-passes


def test_pointer_is_the_decision_entry(run):
    audit_file, q, _ = run
    entries = {e["seq"]: e for e in map(json.loads, audit_file.read_text(encoding="utf-8").splitlines())}
    for item in q.state().items.values():
        ptr = item.enqueued["audit"]
        e = entries[ptr["seq"]]
        assert (e["step"], e["task_id"], e["hash"]) == ("decision", item.item_id, ptr["hash"])
        # Enqueued after the decision was written: the decision is the last entry for that task.
        assert max(s for s, x in entries.items() if x["task_id"] == item.item_id) == ptr["seq"]


def test_mismatches_are_enqueued_when_the_option_is_on(tmp_path):
    _, q, _ = build_run(tmp_path, enqueue_mismatch=True)
    assert sorted(q.state().items) == ["doc_b", "doc_c", "doc_d"] and q.policy == ["human_review", "mismatch"]


def test_queue_needs_an_audit_log(tmp_path):
    ex, _, _ = make(tmp_path, [di_raw()], [completion(header())])
    pdf = tmp_path / "x.pdf"
    pdf.write_bytes(PDF)
    with pytest.raises(ValueError, match="needs an audit log"):
        process_document(pdf, "x", Matcher(LEDGER), ex, "0.05", queue=ReviewQueue(tmp_path / "q.jsonl"))


# ---------------------------------------------------------------- resolve

def test_resolution_lands_in_the_audit_chain(run):
    audit_file, q, _ = run
    ev = resolve(q, audit_file, "doc_b", "approve", "Cap too low for Tier 2. Read the PDF, fields match the ledger.")
    last = json.loads(audit_file.read_text(encoding="utf-8").splitlines()[-1])
    assert (last["step"], last["task_id"], last["actor"], last["decision"]) == \
        ("human_review", "doc_b", "reviewer:ranveer", "approve")
    assert last["output"]["note"].startswith("Cap too low")
    assert last["output"]["decision_entry"] == {k: q.state().items["doc_b"].enqueued["audit"][k] for k in ("seq", "hash")}
    assert (ev["audit"]["seq"], ev["audit"]["hash"]) == (last["seq"], last["hash"])
    assert verify_chain(audit_file).ok
    assert review.verify(q.path, audit_file).ok


def test_resolve_rules(run):
    audit_file, q, _ = run
    resolve(q, audit_file, "doc_d", "reject", "PO not on the ledger, sent back to AP.")
    before = (q.path.read_bytes(), audit_file.read_bytes())
    with pytest.raises(ReviewError, match="already resolved by ranveer"):
        resolve(q, audit_file, "doc_d", "approve", "second try")
    with pytest.raises(ReviewError, match="not in the queue"):
        resolve(q, audit_file, "doc_zzz")
    with pytest.raises(ReviewError, match="note is required"):
        resolve(q, audit_file, "doc_b", note="   ")
    with pytest.raises(ReviewError, match="action must be"):
        resolve(q, audit_file, "doc_b", action="maybe")
    assert (q.path.read_bytes(), audit_file.read_bytes()) == before  # refusals write nothing


def test_queue_file_is_only_appended(run):
    audit_file, q, _ = run
    before = q.path.read_bytes()
    resolve(q, audit_file, "doc_b")
    assert q.path.read_bytes().startswith(before)


# -------------------------------------------------------------- cross-check

def test_cross_check_passes_on_a_clean_run(run):
    audit_file, q, _ = run
    assert review.verify(q.path, audit_file).ok
    resolve(q, audit_file, "doc_b", "approve")
    resolve(q, audit_file, "doc_d", "reject", "PO missing on ledger")
    res = review.verify(q.path, audit_file)
    assert res.ok and (res.pending, res.resolved) == (0, 2)


def _rewrite(path: Path, lines: list[str]) -> None:
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_cross_check_catches_an_edited_audit_decision(run):
    audit_file, q, _ = run
    lines = audit_file.read_text(encoding="utf-8").splitlines()
    seq = q.state().items["doc_d"].enqueued["audit"]["seq"]
    e = json.loads(lines[seq])
    e["decision"] = "match"
    lines[seq] = json.dumps(e)
    _rewrite(audit_file, lines)
    res = review.verify(q.path, audit_file)
    assert not res.ok and res.message.startswith(f"audit log: hash_mismatch at seq {seq}")


def test_cross_check_catches_a_wrong_pointer_hash(run):
    audit_file, q, _ = run
    lines = q.path.read_text(encoding="utf-8").splitlines()
    ev = json.loads(lines[0])
    ev["audit"]["hash"] = "0" * 64
    lines[0] = json.dumps(ev)
    _rewrite(q.path, lines)
    res = review.verify(q.path, audit_file)
    assert not res.ok and "queue pointer hash" in res.message and ev["item_id"] in res.message


def test_cross_check_catches_a_resolution_missing_from_the_audit_log(run):
    audit_file, q, _ = run
    item = q.state().items["doc_b"]
    forged = {"event": "resolved", "item_id": "doc_b", "run_id": RUN, "ts": "2026-12-02T00:00:00+00:00",
              "reviewer": "someone", "action": "approve", "note": "trust me", "audit": dict(item.enqueued["audit"])}
    with q.path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(forged) + "\n")
    res = review.verify(q.path, audit_file)
    assert not res.ok and "resolution missing from the audit log" in res.message


def test_cross_check_catches_an_audit_decision_with_no_queue_item(run):
    audit_file, q, _ = run
    lines = [l for l in q.path.read_text(encoding="utf-8").splitlines() if json.loads(l)["item_id"] != "doc_d"]
    _rewrite(q.path, lines)
    res = review.verify(q.path, audit_file)
    assert not res.ok and "for doc_d (human_review) has no queue item" in res.message


def test_cross_check_catches_an_audit_resolution_with_no_queue_event(run):
    audit_file, q, _ = run
    resolve(q, audit_file, "doc_b")
    lines = q.path.read_text(encoding="utf-8").splitlines()[:-1]  # drop the resolved event
    _rewrite(q.path, lines)
    res = review.verify(q.path, audit_file)
    assert not res.ok and "human_review seq" in res.message and "no matching resolved event" in res.message


# --------------------------------------------------------------------- cli

def test_show_has_extracted_and_ledger_values(tmp_path, capsys):
    build_run(tmp_path, enqueue_mismatch=True)
    assert cli(tmp_path, "show", "--run", RUN, "doc_c") == 0
    out = capsys.readouterr().out
    assert "PO-50001" in out and "PO-99999" in out and "<- differs" in out  # invoice vs ledger
    assert "po_mismatch: The purchase order number differs" in out
    assert "Audit entries for doc_c" in out and "decision" in out


def test_show_budget_item_explains_and_shows_unvalidated_fields(tmp_path, capsys):
    build_run(tmp_path)
    assert cli(tmp_path, "show", "--run", RUN, "doc_b") == 0
    out = capsys.readouterr().out
    assert "budget_exhausted: The per-document cost cap" in out
    assert "below the 0.90 threshold" in out and "UNVALIDATED tier1 output" in out and "no ledger row" in out


def test_cli_list_resolve_stats_verify(tmp_path, capsys):
    build_run(tmp_path)
    assert cli(tmp_path, "list", "--run", RUN) == 0
    out = capsys.readouterr().out
    assert "doc_b" in out and "doc_d" in out and "doc_a" not in out
    assert cli(tmp_path, "resolve", "--run", RUN, "doc_b", "--reviewer", "ranveer", "--action", "approve",
               "--note", "ok") == 0
    assert cli(tmp_path, "list", "--run", RUN, "--reason", "budget_exhausted") == 0
    assert "No pending items." in capsys.readouterr().out
    assert cli(tmp_path, "list", "--run", RUN, "--all") == 0
    assert "approved by ranveer" in capsys.readouterr().out
    assert cli(tmp_path, "resolve", "--run", RUN, "doc_d", "--reviewer", "ranveer", "--action", "reject",
               "--note", "no") == 0
    capsys.readouterr()
    assert cli(tmp_path, "list", "--run", RUN, "--all") == 0
    assert "rejected by ranveer" in capsys.readouterr().out
    assert cli(tmp_path, "stats", "--run", RUN) == 0
    out = capsys.readouterr().out
    assert "pending: 0" in out and "approve 1, reject 1" in out
    assert cli(tmp_path, "verify", "--run", RUN) == 0
    out = capsys.readouterr().out
    assert "Audit chain: OK" in out and "Queue cross-check: OK" in out


def test_locked_audit_log_makes_resolve_refuse(tmp_path, capsys):
    audit_file, q, _ = build_run(tmp_path)
    before = (q.path.read_bytes(), audit_file.read_bytes())
    with AuditLogger(audit_file, RUN):  # a running process holds the log
        rc = cli(tmp_path, "resolve", "--run", RUN, "doc_b", "--reviewer", "ranveer", "--action", "approve",
                 "--note", "ok")
    assert rc == 1
    out = capsys.readouterr().out
    assert "Refused" in out and "locked by another writer" in out
    assert (q.path.read_bytes(), audit_file.read_bytes()) == before
    assert q.state().items["doc_b"].pending
