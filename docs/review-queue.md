# Human review queue

When the agent is not confident, it does not guess. It sends the document to a person. This page describes how those documents are queued, what a reviewer sees, how a resolution is recorded, and the gaps that remain.

## Files

One queue per run, at `logs/review/<run_id>.queue.jsonl`, next to the run's audit log `logs/audit/<run_id>.jsonl`. The queue is append-only: one JSON event per line, flushed and fsynced. Nothing in it is ever edited or deleted. The current state (what is pending, what is resolved) is computed by replaying the events in order.

## Events

### enqueued

Written by the runner right after the document's `decision` entry is written to the audit log.

| Field | Meaning |
|---|---|
| `item_id` | The task id (one item per document per run) |
| `run_id`, `ts` | Run and UTC time |
| `decision`, `reason_codes` | The final decision and its spec section 7 reason codes |
| `source` | `extraction` (extraction could not produce validated fields) or `matcher` (the ledger check was unsure) |
| `tier_used` | Extraction tier whose output was accepted, 0 if none |
| `fields` | The validated extracted fields, or null if extraction never produced any |
| `unvalidated` | When `fields` is null: the last raw Document Intelligence and model outputs, for context only |
| `escalation_reasons` | Why extraction escalated, for example a low confidence field |
| `findings` | The matcher findings that were not a pass |
| `matched_ledger_index`, `ledger_row` | The ledger row the matcher used, if any |
| `cost` | Cap, spend and any masked actions |
| `pdf_path` | Where the invoice is |
| `audit` | Pointer to the audit `decision` entry: `file`, `seq`, `hash` |

### resolved

Written by `python -m docagent.review resolve`.

| Field | Meaning |
|---|---|
| `item_id`, `run_id`, `ts` | The item, run and time of resolution |
| `reviewer` | Free text reviewer id |
| `action` | `approve` or `reject` |
| `note` | Required. Why the reviewer decided this way |
| `audit` | Pointer to the `human_review` entry that records the resolution in the audit hash chain |

## Enqueue policy

Every document whose final decision is `human_review` is queued, whatever the reason. That includes `budget_exhausted`, extraction failures (`low_confidence`, `missing_required_field`, `internal_check_failed`) and matcher review bands such as `near_duplicate` or `vendor_borderline`.

`mismatch` decisions are not queued by default. A mismatch is the system being confident that something is wrong, so it belongs in the run report as a flag, not in a queue of open questions. To queue mismatches as well, set `ENQUEUE_MISMATCH_DEFAULT` in `src/docagent/review.py`, or pass `--queue-mismatches` to `scripts/run_sample.py`. The policy used is recorded in the run's `run_start` audit entry, so the cross-check knows which decisions must have a queue item.

## Reviewing

```bash
python -m docagent.review list    --run <run_id>                 # pending items
python -m docagent.review list    --run <run_id> --all --reason budget_exhausted
python -m docagent.review show    --run <run_id> doc_0002        # the evidence
python -m docagent.review resolve --run <run_id> doc_0002 --reviewer ranveer --action approve --note "..."
python -m docagent.review stats   --run <run_id>
python -m docagent.review verify  --run <run_id>
```

`--run` takes a run id, a queue file or an audit log file.

`show` prints the reason codes and escalation reasons in plain words, the non-passing matcher findings, the extracted fields next to the matched ledger row with differences marked, cost and tier used, the PDF path, and every audit entry for that task. When extraction produced no validated fields, it shows the last raw model or Document Intelligence output, clearly labelled as unvalidated.

## Resolution rules

- An item can be resolved once. Resolving an unknown item, or one already resolved, is refused.
- A reviewer id and a note are required. The action is `approve` or `reject`.
- Resolving opens the run's audit log with the same single-writer lock and verify-on-open as a run. If a running process holds the log, or the log fails verification, the resolution is refused and nothing is written.
- The resolution is written to the audit chain first, as a `human_review` entry with the reviewer, action, note and a pointer back to the original `decision` entry. The queue event is written second and points at that audit entry. If the process died between the two writes, the cross-check would report an audit resolution with no queue event. Nothing would be silently lost.
- All queue writes happen while holding the audit log writer, so the audit lock also serialises the queue.

## Cross-check

`python -m docagent.review verify --run <run_id>` first verifies the audit hash chain (with anchors if present), then checks that:

- every enqueued item points at the audit `decision` entry for that task, and the hashes match
- every resolved item points at a `human_review` audit entry for that task, with matching hash, action, note and reviewer
- every audit `decision` covered by the enqueue policy has a queue item
- every audit `human_review` entry has a matching resolved event

It reports the first problem found.

## Known gaps

- **Pending items don't block re-sent copies.** A document that goes to human review during extraction (for example `budget_exhausted`) never reaches the matcher, so it is not added to the matcher's list of invoices processed in this run. If the same invoice is sent again before the first copy is resolved, the second copy can match cleanly and be approved automatically while the first is still waiting for a person. A production system would treat pending review items as processed for duplicate checks, using whatever fields are available.
- **A resolution doesn't feed back into the matcher.** Approving an item does not add it to the ledger or to the processed list of later runs. That would belong in the system of record, not here.
- **The queue has no hash chain of its own.** Its integrity comes from the cross-check against the audit log. An edited `note` in the queue is caught only because the audit entry holds the same note, and only while the audit output is stored, not redacted.
- **One reviewer per item, no second approval.** There is no four-eyes rule, assignment, or escalation timer.
- **Reviewer ids are free text.** There is no authentication. Anyone who can run the command can record a resolution under any name. The audit log proves what was recorded, not who typed it.
