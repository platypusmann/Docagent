"""Readable decision trail for one task from an audit log. Verifies the chain first.

    python scripts/explain_task.py logs/audit/<run_id>.jsonl doc_0002
"""

from __future__ import annotations

import argparse
import json
import sys
from decimal import Decimal
from pathlib import Path

from docagent.audit import anchors_path, verify


def _usd(x) -> str:
    return "-" if x in (None, "") else f"{Decimal(str(x)):.6f}"


def _redacted(out) -> bool:
    return isinstance(out, dict) and out.get("redacted") is True


def explain(entries: list[dict]) -> None:
    for e in entries:
        step, out, cost = e["step"], e["output"], e["cost"] or {}
        head = f"[seq {e['seq']:>3}] {e['ts'][11:23]}  {step:12} actor={e['actor']}"
        print(head)
        if _redacted(out):
            print(f"    output redacted (sha256 {out['sha256'][:16]}...)")
        if step == "doc_received":
            if not _redacted(out):
                print(f"    file {out['file']} ({out['bytes']} bytes)")
            print(f"    pdf sha256 {e['input_hash'][:16]}...   cap {_usd(cost.get('cap'))} USD")
        elif step == "docintel":
            conf = e["confidence"] or {}
            low = sorted(conf.items(), key=lambda kv: kv[1])[:4]
            if not _redacted(out):
                print(f"    {'cached result' if out.get('cached') else 'live call'}, {len(out.get('line_items', []))} line items, "
                      f"{out.get('text_chars')} chars of text")
            print(f"    lowest field confidences: {', '.join(f'{k} {v:.2f}' for k, v in low)}")
            print(f"    cost worst {_usd(cost.get('worst_case'))} actual {_usd(cost.get('actual'))} "
                  f"({cost.get('pages')} page{', from cache' if cost.get('from_cache') else ''})")
        elif step in ("tier1", "tier2", "tier2_lines"):
            if not _redacted(out):
                tok = out.get("tokens", {})
                print(f"    outcome {out.get('outcome')} finish={out.get('finish_reason')} latency {out.get('latency_s')}s")
                print(f"    tokens in {tok.get('input')} (estimated {cost.get('est_input_tokens')}), out {tok.get('output')} "
                      f"(reasoning {tok.get('reasoning')}, cap {cost.get('max_output_tokens')})")
                if out.get("detail"):
                    print(f"    detail: {out['detail']}")
            print(f"    cost worst {_usd(cost.get('worst_case'))} actual {_usd(cost.get('actual'))}"
                  f"{'' if cost.get('usage_known', True) else ' (usage unknown, charged worst case)'}"
                  f"   spent so far {_usd(cost.get('spent_after'))}")
            print(f"    request sha256 {(e['input_hash'] or '')[:16]}...")
        elif step == "budget_mask":
            if not _redacted(out):
                print(f"    masked {out['masked_kind']}: {out['note']}")
            print(f"    worst case {_usd(cost.get('worst_case'))} > remaining {_usd(cost.get('remaining'))} "
                  f"(spent {_usd(cost.get('spent'))} of {_usd(cost.get('cap'))})")
        elif step == "validation":
            if not _redacted(out):
                print(f"    status {out['status']}, tier used {out['tier_used']}, "
                      f"lowest critical confidence {e['confidence']} ({out.get('lowest_critical_field')})")
                for r in out.get("escalation_reasons") or []:
                    print(f"    escalated because: {r}")
                failed = [c["name"] for c in out.get("internal_checks") or [] if not c["passed"]]
                checks = out.get("internal_checks") or []
                if checks:
                    print(f"    internal checks: {len(checks) - len(failed)}/{len(checks)} passed"
                          + (f", failed {failed}" if failed else ""))
            if e["reason_codes"]:
                print(f"    reason codes: {e['reason_codes']}")
        elif step == "match":
            if not _redacted(out):
                findings = out.get("findings") or []
                flagged = [f for f in findings if f["band"] != "match"]
                print(f"    ledger row {out.get('matched_ledger_index')}, {len(findings)} rules evaluated, "
                      f"{len(findings) - len(flagged)} passed")
                for f in flagged:
                    print(f"    {f['band'].upper():12} {f['rule']}: invoice {f['invoice_value']!r} vs ledger "
                          f"{f['ledger_value']!r}  {f['detail']}")
            print(f"    matcher decision {e['decision']} {e['reason_codes'] or ''}")
        elif step == "decision":
            print(f"    FINAL: {e['decision']}  reason codes: {e['reason_codes'] or '-'}")
            if not _redacted(out):
                print(f"    source {out['source']}, tier used {out['tier_used']}, masked {out['masked_actions'] or '-'}")
            print(f"    spend {_usd(cost.get('spent'))} of cap {_usd(cost.get('cap'))} USD")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("log", type=Path)
    p.add_argument("task_id")
    args = p.parse_args(argv)

    anchors = anchors_path(args.log)
    res = verify(args.log, anchors if anchors.exists() else None)
    print(res.summary())
    if not res.ok:
        print("Refusing to explain a log that fails verification.")
        return 1
    entries = [json.loads(line) for line in args.log.read_text(encoding="utf-8").splitlines()]
    task = [e for e in entries if e["task_id"] == args.task_id]
    if not task:
        print(f"No entries for task {args.task_id!r}. Tasks in this log: "
              f"{sorted({e['task_id'] for e in entries if e['task_id']})}")
        return 2
    start = next((e for e in entries if e["step"] == "run_start"), None)
    if start and isinstance(start["output"], dict) and "git" in start["output"]:
        m = start["output"]
        print(f"Run {start['run_id']}: commit {str(m['git'].get('commit'))[:12]} (dirty={m['git'].get('dirty')}), "
              f"spec {m['spec_sha256'][:12]}, prompts {m['prompt_fingerprint'][:12]}, cap {m['cap_usd']} USD")
    print(f"\nDecision trail for {args.task_id} ({len(task)} entries)\n")
    explain(task)
    return 0


if __name__ == "__main__":
    sys.exit(main())
