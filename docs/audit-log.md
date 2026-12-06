# Audit log

Every run with `--audit` writes `logs/audit/<run_id>.jsonl`: one JSON object per line, one line per step, chained by hashes so that later edits are detectable. This page describes the format, how the hashes are computed, how to check a log, and what the log can and cannot prove.

## Entry format

| Field | Meaning |
|---|---|
| `seq` | Position in the log, starting at 0, no gaps |
| `ts` | UTC time in ISO 8601 with microseconds. Never earlier than the previous entry |
| `run_id` | The run this entry belongs to |
| `task_id` | The document, or null for `run_start` and `run_end` |
| `step` | One of the steps below |
| `actor` | The deployment or component that did the step, for example `gpt-5-mini`, `prebuilt-invoice`, `matcher` |
| `input_hash` | SHA-256 of the exact input to the step (see below), or null |
| `output` | The structured result of the step, or `{"redacted": true, "sha256": ...}` when outputs are not stored |
| `confidence` | Document Intelligence per-field confidence for `docintel`, lowest critical-field confidence for `validation`, otherwise null |
| `cost` | Worst case, actual, `from_cache` and `usage_known` for costed steps. Cap, spent and remaining for budget and decision steps |
| `decision` | `match`, `mismatch` or `human_review` where the step decides something. `approve` or `reject` on a `human_review` step |
| `reason_codes` | Spec section 7 reason codes, sorted, where relevant |
| `prev_hash` | `hash` of the previous entry, 64 zeros for the first entry |
| `hash` | SHA-256 of this entry, see Hashing |

### Steps

| Step | Written | Holds |
|---|---|---|
| `run_start` | Once, before any document | Run manifest: SHA-256 of docs/spec.md, prompt and schema fingerprint (and whether it matches the token calibration), prices, cap, routing and matching thresholds, deployment names, Python and package versions, git commit and whether the tree had uncommitted changes, SHA-256 of the ledger and ground truth files |
| `doc_received` | Start of each document | File name and size. `input_hash` is the SHA-256 of the PDF bytes |
| `docintel` | Right after the Document Intelligence call is charged | Mapped header fields, line items, per-field confidence, cached or live, cost |
| `tier1`, `tier2`, `tier2_lines` | Right after the model call is charged, failed calls included | Parsed output or raw text, outcome, finish reason, tokens including reasoning, latency, worst-case and actual cost |
| `budget_mask` | The moment the cost cap masks an action | The masked action, its worst case against the remaining budget, `budget_exhausted` |
| `validation` | After extraction | Accepted fields, tier used, why Tier 1 was escalated, the 6 internal check results, lowest critical confidence. When Tier 2 was asked for line items, `output.line_repair` holds the provenance check: status (accepted, rejected, failed_validation or no_output), values checked, and the values not found in the OCR text |
| `match` | Only if the matcher ran | Every matcher finding (rule, band, invoice value, ledger value, detail) and the matched ledger row |
| `decision` | End of each document | Final decision, reason codes, which stage decided, spend against cap. For a document that went to human review before matching, `output.pending_registry` says whether it was registered as pending, with the best-attempt fields, or why nothing was registered |
| `run_end` | Once, after the last document | Summary of decisions and total spend |
| `human_review` | When a reviewer resolves a queued item, usually after `run_end` | Reviewer, action (approve or reject), note, and a pointer (seq and hash) to the original `decision` entry. `actor` is `reviewer:<id>`, `input_hash` is the SHA-256 of the queue item the reviewer saw. See docs/review-queue.md |

Costed steps are written from the cost guard's hooks as they happen, not at the end of the document, and every line is flushed and fsynced before the next action starts. If the process dies halfway through a document, every charge made so far is already in the log.

### Input hashes

- `doc_received`, `docintel`: SHA-256 of the PDF bytes.
- Model calls: SHA-256 of the canonical JSON of `{"text": [...], "images": [...]}`, where `text` is every string in the request (the response_format JSON schema, the system message, the user text) and `images` holds the SHA-256 of each image data URL.
- `validation`, `match`, `decision`: SHA-256 of the canonical JSON of the extracted fields.

## Hashing

Canonical JSON means sorted keys, no whitespace, ASCII only (`ensure_ascii`), NaN refused. Decimals are written in fixed point (never `1E+2` or `0E-10`), dates as ISO strings.

```
hash = SHA-256( canonical_json(entry without its "hash" field) )
```

The entry without `hash` still contains `prev_hash`, so each hash covers the previous one. Each line in the file is the canonical JSON of the full entry, so re-reading a line and re-hashing it gives the same bytes. The implementation is in `src/docagent/hashing.py` and `src/docagent/audit.py`.

## Writing rules

- Append mode only, one line per entry, flush and fsync after every line.
- One writer per log. A `<log>.lock` file holds the writer's pid. A second writer is refused. After a crash the lock stays behind: verify the log, then delete the lock by hand.
- Opening an existing log verifies the whole chain first and continues from its last hash. If any line fails, including a last line cut off by a crash, the logger refuses to append and changes nothing. Nothing is ever repaired automatically. Copy the file aside and start a new run.
- `store_outputs=False` (`run_sample.py --redact-outputs`) replaces every document step's output with its SHA-256, so a log can be shared without invoice contents. `run_start` and `run_end` hold no invoice data and stay readable. Anyone holding the original data can still check that an output matches its hash.

## Anchors

An anchor is a copy of the log head (`seq`, `hash`, `run_id`) kept outside the log. One is written at the end of every document and at `run_end`:

1. Appended to `logs/audit/<run_id>.anchors.jsonl`, so verification works offline.
2. Sent as an `audit_anchor` span event through OpenTelemetry when telemetry is on, which puts it in the Application Insights `traces` table.

To find the anchors for a run in the Application Insights Logs blade:

```kusto
traces
| where message == "audit_anchor"
| extend run_id = tostring(customDimensions["audit.run_id"]),
         seq = toint(customDimensions["audit.seq"]),
         hash = tostring(customDimensions["audit.hash"]),
         reason = tostring(customDimensions["audit.reason"]),
         task_id = tostring(customDimensions["audit.task_id"])
| where run_id == "<run_id>"
| project timestamp, run_id, seq, task_id, reason, hash
| order by seq asc
```

## Verifying

```bash
python -m docagent.audit verify logs/audit/<run_id>.jsonl
```

This recomputes every hash and the chain and reports the first problem with its seq and line. It uses `<run_id>.anchors.jsonl` beside the log if present. Problems it reports:

| Reason | Usually means |
|---|---|
| `bad_json`, `missing_field` | A line was damaged or hand edited |
| `truncated_line` | The last write did not finish (crash) |
| `hash_mismatch` | An entry was edited after it was written |
| `prev_hash_mismatch` | An entry before this one was deleted, inserted, reordered or rewritten |
| `seq_gap` | Entries renumbered |
| `unknown_step`, `ts_backwards` | A forged entry |
| `anchor_missing` | The log is shorter than an anchor says: the tail was cut off |
| `anchor_mismatch` | The entry at an anchored seq has a different hash: the log was rewritten |

`python scripts/explain_task.py logs/audit/<run_id>.jsonl <task_id>` verifies first and then prints one document's decision trail.

## Limitations

- **The chain on its own detects edits, deletions, insertions and reordering inside the log.** It does not detect the end of the log being cut off, or a complete rewrite by someone who can write the file, because a shorter or rebuilt chain is still a valid chain. Only anchors kept somewhere else catch those.
- **The local anchors file sits next to the log.** It protects against accidents, such as a crash or a bad copy, not against someone who can edit both files. The Application Insights copy is the one that matters against deliberate tampering, and only as long as that person cannot also write to Application Insights.
- **Anchors are written at the end of each document.** Damage after the last anchor, for example to an unfinished document, is only visible through the chain.
- **The log proves the record was not changed after it was written.** It does not prove the record was true when written. In particular, it says nothing about whether a model's extraction was correct, and a compromised process could write a false entry with a valid hash.
- **Timestamps come from the local clock.** The logger never writes one earlier than the previous entry, but they are not independently attested.
- **A hash is not a signature.** Anyone who can run the code can produce valid hashes. Signing entries with a key held outside the writer would be the next step.
