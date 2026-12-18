# Evaluation

The end-to-end evaluation (spec section 9, mode 2) is built as collect once, replay offline. A collection run calls Document Intelligence, Tier 1 and Tier 2 on every document and records everything they returned. A replay engine then runs the real routing, validation, cost cap and matcher over those recordings with no network. Every policy, cap and threshold tried after that is free and deterministic.

## Why collect then replay

- Cost. The 100 documents are paid for once. A cap sweep over 6 policies and 4 caps replays the same recordings 30 or more times at no cost.
- Determinism. Model outputs vary between calls. With one recording, two configs are compared on exactly the same model answers, so a difference in the results comes from the config, not from sampling noise.
- One code path. Replay is not a simulation of the pipeline. It is the pipeline. Only the provider behind the network calls changes.

## Design

```mermaid
flowchart LR
    P[Extractor routing, validation, budget hooks] -->|docintel, llm_call| V{Provider}
    V --> L[LiveProvider: Azure DI with cache and throttle, Azure OpenAI]
    V --> R[RecordingProvider: wraps live, keeps what it saw]
    V --> Y[ReplayProvider: answers from records.jsonl, no network]
```

`src/docagent/extraction/providers.py` holds the provider interface, `docintel(pdf, doc_id)` and `llm_call(kind, request)`. `Extractor` in `pipeline.py` is the only routing code. Policies are a `RoutingPolicy` dataclass read by that one routing function. They are config, not code forks.

## Commands

```bash
# once per generated dataset: label-free split index (doc_id to split, nothing else)
python -m docagent.splits --data-dir data/synthetic

# plan only, no Azure calls
python scripts/collect.py --data-dir data/synthetic --split all --dry-run

# collect, re-run the same command to resume
python scripts/collect.py --data-dir data/synthetic --split all --out data/cache/collections/main

# evaluate dev, every policy, default cap 0.05 and the cap sweep
python -m docagent.evaluate --collection data/cache/collections/main --data-dir data/synthetic --split dev
```

Outputs go to `data/cache/eval/<name>/`: `summary.md`, `summary.json` and `per_doc.jsonl`.

## Collection

For each document in the invoices folder, in doc_id order:

1. Document Intelligence through the existing cache and the 3.5 second throttle.
2. Tier 1, exactly as the live pipeline builds it.
3. The default config's escalation reasons, computed by the real routing code. Tier 2 is then always called with the page image. The kind is `tier2_lines` when Tier 1 failed check 4 or DI found no lines, otherwise `tier2`, as the live pipeline would choose. When the default config would not escalate, Tier 2 gets the reason `evaluation_second_read` through the unchanged prompt builder.
4. Failures (length, refusal, bad parse, API error) are recorded with their usage.

Every call goes through the cost guard hooks and is charged by the real budget cost model. There is no per-document cap. The run-level `--max-usd` is the safety net.

### Files

| File | Holds |
|---|---|
| `manifest.json` | Collection id, start time, git commit and dirty flag, prompt and schema fingerprint, deployments, prices, routing and matching thresholds, Python and package versions, SHA-256 of ledger.csv and ground_truth.jsonl. Written once |
| `records.jsonl` | One line per completed document: the mapped DI result in full (typed field values, confidences, line items, text), and for each model call the request hash, text hash, parsed output or failure, raw content, usage, finish reason, estimated input tokens, latency and the reasons passed. Appended and fsynced per document |
| `spend.jsonl` | One line per charged call, so a document that never completed still counts towards `--max-usd` |
| `sessions.jsonl` | Start and end of each session, with status |
| `.lock` | The running collector's pid |

Records keep key insertion order. DI field order feeds the prompt text, so sorting keys would rebuild a different request on replay. The fidelity check caught this during the build.

### Safety

| Check | Behaviour |
|---|---|
| Resume | Re-running skips doc_ids already in records.jsonl. A completed document is never called again |
| Changed code | Refuses to resume when the prompt fingerprint, deployments, call settings, image settings or the ledger and ground truth hashes differ |
| One run at a time | A `.lock` file. A second collector is refused. After a crash, delete the lock by hand |
| Dirty tree | Refused without `--allow-dirty`. The flag comes from `git --no-optional-locks status`, which changes no git state |
| `--max-usd` (default 2.00) | Before every model call, billed spend so far plus that call's worst case must fit. Otherwise the run stops cleanly before the call, the unfinished document is not recorded, and the collection is resumable |
| `--max-new-di-pages` (default 100) | Refuses to start when more new live DI pages would be needed |
| `--dry-run` | Prints documents in scope, cached DI results, new DI pages, expected calls, worst-case model spend from the real budget module, and a time estimate. No Azure calls |
| Ground truth | Never read. Documents come from the invoices folder, the split filter from `splits.json`, and ground_truth.jsonl is only hashed. A test runs the collector with the ground truth file absent |
| Output | Run-level counts, tokens, spend and failures only. No per-document correctness |

## Replay

`run_replay(collection, data_dir, split, policy, cap)` sends every collected document of the split through the real `runner.process_document`. That means the real Extractor and validation, the real TaskBudget charging the recorded usage against estimates recomputed by the real pipeline code, and a fresh Matcher per split in doc_id order. The ReplayProvider refuses a PDF whose bytes differ from the recorded one, and a collection whose prompt fingerprint differs from the code.

### Policies

| Policy | Behaviour |
|---|---|
| `routed` | The spec behaviour, and the default. Since step 12e equal to `routed_t70_po` |
| `routed_old_default` | The default before step 12e, exactly: threshold 0.90, no PO rule, no fallback. `routed_fallback` and `routed_vendor_noncritical` stay variants of it. `routed_t90` differs from it at caps where the fallback applies (0.012 and 0.02 on both dev sets) |
| `tier1_only` | Tier 1 always runs, never escalates. Low DI confidence alone is accepted, a validation failure goes to human review |
| `tier2_only` | Skips Tier 1 and runs Tier 2 with the page image on every document, with no escalation reasons. Lines are requested only when DI found none |
| `di_only` | No model calls. DI values are mapped straight into the LLM string schema and go through the same `validate()` and the matcher. INTERPRETATION: DI confidence is ignored, as in tier1_only |
| `routed_fallback` | INTERPRETATION: like routed, but when the cap masks Tier 2 and Tier 1 passed validation with low DI confidence as the only escalation reason, Tier 1 is accepted instead of going to human review. The escalation reasons record `tier2_masked:accepted_tier1` |
| `routed_vendor_noncritical` | Like routed, with vendor_name removed from the critical field list |
| `routed_t90`, `routed_t80`, `routed_t70`, `routed_t60` | Router variants (step 12d). routed_fallback behaviour, escalating on any internal check or parse failure or when the lowest critical DI confidence is under 0.90, 0.80, 0.70 or 0.60 |
| `routed_t90_po` to `routed_t60_po` | The same, with po_number counted as a critical field only when DI returned a PO value |

`scripts/select_router.py` applies the selection rule fixed before any variant was evaluated: 0 unsafe passes at every cap on both dev sets, then the fewest documents disagreeing with the expected decision at cap 0.05 summed over both sets, then the lower summed mean cost, then the higher threshold. The default pipeline config does not change.

Any policy also takes a confidence threshold, a critical field list and a per-document cap (`--threshold`, `--critical-fields`, `--cap` and `--caps`).

### Fidelity

Tier 2 outputs were recorded under the default config's escalation reasons, or `evaluation_second_read` when the default would not escalate. Under another config the real Tier 2 prompt could have carried different reason text, for example a lower threshold that escalates for a different field, or tier2_only with no earlier attempt at all. Replay returns the recorded Tier 2 answer anyway. This is an approximation: it assumes Tier 2 would have answered the same with different reason text. Every replayed call is compared with the recording by a text-only request hash. The report shows `approx replay calls` per policy so it is clear how much of each result rests on the approximation. Under the default config the count is 0.

When a policy asks for plain `tier2` but the recording is `tier2_lines`, the recorded line items are dropped and the call counts as approximate. If that recorded answer used more output tokens than the replayed request allows, the replay returns what the live API would at the cap: a length failure, billed at the cap, with no usable output. The pipeline handles it exactly like a live length failure, and the call counts as approximate.

### Equivalence test

`tests/test_collect_replay.py` runs the live pipeline with a RecordingProvider over mocked Azure responses, replays the recording with the same config, and requires the two `DocumentDecision.to_dict()` results to be identical: decision, reason codes, tier used, spend, masked actions, the budget ledger and the extraction trace. Scenarios: clean Tier 1, low confidence to Tier 2, a masked Tier 2, a failed Tier 1, a refusal then a Tier 2 parse failure, a check 4 failure to tier2_lines, and an API error.

## Metrics

All rates come with a 95 percent Wilson interval and their counts. Any rate over fewer than 10 documents is marked small n, and a run on fewer than 10 documents says so at the top.

1. Field level, per field and overall: correct rate, precision and recall. A wrong non-null value counts as both a false positive and a false negative. null against null counts as correct. Reported for Tier 1 on all documents, Tier 2 on all documents, DI values only, and the final accepted output of each policy. A document a policy sends to human review has no accepted output, so it lowers recall, not precision. Line items: line count accuracy, and precision and recall over line amounts as a multiset. Tier 1 does not extract lines, so its line row is labelled DI lines and is the same data as the DI row, not independent agreement. Tier 2 is scored with its own lines when it returned them, including a repair the provenance check rejected, since that row measures the model.
2. Tier 2 rescue: over documents with both tiers recorded, rescue (Tier 1 wrong, Tier 2 right), harm (Tier 1 right, Tier 2 wrong), both right and both wrong. INTERPRETATION: a tier is right on a document when all 10 header fields are correct. Also restricted to the documents the default config escalated, and the count of Tier 1 errors on documents whose lowest critical DI confidence was 0.90 or above, which are the errors the router cannot see.
3. Decisions against expected_decision: the 3 by 3 confusion matrix, unsafe passes (expected mismatch or human_review, got match), false flags (expected match, got mismatch), false reviews (expected match, got human_review, with how many were abstentions), abstentions by cause, accuracy among non-abstained documents, human review rate, and the two mismatch F1 definitions from scripts/eval_matcher.py. An abstention is a human_review decided during extraction, before the matcher ran. Its cause is budget_exhausted or extraction.
4. Per reason code: expected, detected, missed, abstained and false positives. Abstentions sit in their own column and are not counted as misses. Detection is detected over detected plus missed.
5. Cost and speed: modelled cost per document with and without the DI page, tokens per document, and latency p50 and p95 summed along each document's path from the recorded latencies. Cached DI results count near 0 seconds.
6. DI confidence calibration: for each critical field, bins of DI confidence (under 0.70, 0.70 to 0.80, 0.80 to 0.90, 0.90 to 0.95, 0.95 and above) against the correctness of the DI value and of Tier 1.
7. Slices for routed at the main cap: degraded scan or clean, foreign or AUD, template, and planted type (the planted label without its trailing number).
8. Cap sweep: for each cap and policy, human review rate, budget_exhausted count, unsafe passes, accuracy among non-abstained documents and mean cost.
9. Guard checks across every enforced replay: min, mean and max of actual over estimated input tokens per call kind, shown separately for exact and approximate calls, invariant violations counted separately for each, replayed answers turned into length failures, documents over cap, and the number of documents over cap with the guard off (blind mode, routed) at each cap.
10. tier2_lines repairs and pending duplicates, for each cap and policy: tier2_lines calls, repairs accepted, rejected by the provenance check (spec section 6) and failing validation, documents registered as pending and not registered, and duplicate and near_duplicate hits on pending documents (spec section 5, duplicate check 3), each with document ids.
11. Tier and routed slices: Tier 1, Tier 2 and DI all-fields-right rates and routed agreement at the main cap, by severity (0 to 3), distractor present or not, and template. Severity and distractor need the hard profile tags and are skipped, with a note, for ground truth without them.

### Scoring rules (INTERPRETATION)

| Field | Compared as |
|---|---|
| vendor_name | Lowercase with all punctuation and whitespace removed |
| invoice_number, po_number | The matcher's normalisation (trim and uppercase) |
| abn | Digits only |
| subtotal, gst, total | Decimal |
| invoice_date, due_date | Dates. A model string must be YYYY-MM-DD |
| currency | Trimmed uppercase |

A value that is present but cannot be parsed counts as wrong. A missing GST on a non-AUD invoice is 0, the same rule validation applies.

## Test split discipline

- Each collection gets its own single final run. The folder and marker are keyed by the collection id from its manifest: `results/test_final/<collection_id>/` and `results/test_final/<collection_id>/.test_evaluated.json`.
- `--split test` is refused unless `--final` is passed, the collection has a manifest with a collection id, that collection's folder is new or empty, and its marker does not exist.
- A successful final run writes the marker with the time, git commit, config hash and collection id. A second final run on the same collection is refused. A marker for another collection does not block it.
- The final run takes its policies and caps from `configs/final_eval.json` only. Setting `--policies`, `--caps`, `--cap`, `--threshold`, `--critical-fields` or `--out` with `--final` is refused. The file holds `policy` (the policy under test), `policy_equals` (the variant it must still equal), `policies`, `cap`, `caps`, and `collections`: for each, its collection id, folder, data dir, the commit it was recorded at and its ground truth hash. `--data-dir` may be left out and is then taken from the config, and a different one is refused.
- A final run is refused when the working tree is dirty (the final outputs under `results/test_final/` excepted), when `configs/final_eval.json` differs from its committed version, when the collection is not one the config freezes, when its recorded commit or ground truth hash differs, or when the policy no longer equals `policy_equals`.
- The config's `git_commit` is left empty on purpose. The run fills it in: summary.json (`final_run`) and the marker record the HEAD commit, the config hash, the time and the data dir.
- `--split all` is refused. `--final` with dev is refused.
- The collector never compares anything with ground truth.

## Known limitations

- Small sample. 59 dev and 41 test documents. Rates on slices and on rare reason codes have wide intervals, and many slices have fewer than 10 documents.
- One collection run. Each model was called once per document, so sampling noise between calls is not measured. A second collection would show how stable Tier 1 and Tier 2 answers are.
- Tier 2 under other configs is an approximation (see Fidelity).
- Synthetic data. Templates, vendors and planted problems come from the generator, and degraded scans are simulated. Real invoices will be messier, so these numbers are an upper bound on what to expect.
- A partial collection changes duplicate detection, because the matcher only sees collected documents. The report says when a collection is partial.
- Latency from cached DI results is near zero, so latency mostly reflects model calls.
