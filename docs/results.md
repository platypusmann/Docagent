# docagent: final test results (one-shot, 18/12/2026)

Frozen config: configs/final_eval.json, routing routed_t70_po (escalate on any check or parse failure or lowest critical DI confidence under 0.70, PO critical when DI returned one, Tier 1 fallback when Tier 2 is masked for confidence reasons only). Comparison policies: tier1_only, tier2_only, di_only, routed_t90, routed_old_default. Main cap 0.05 USD per document. Outputs in results/test_final/main and results/test_final/hard. Costs include a modelled 0.01 USD DI page.

## Safety (both test splits, 83 documents, every policy, every cap)
- 0 unsafe passes (nothing that should be flagged or reviewed was auto-approved).
- 0 documents over the cost cap with the guard on. 0 guard invariant violations, exact and approximate replay calls.
- Hard test: 0 false flags for every policy.

## Original test split (41 docs, clean renders)
- Every policy except di_only agrees with ground truth on 41 of 41 decisions. di_only 40 of 41.
- Extraction at ceiling: DI, Tier 1 and Tier 2 all 410 of 410 header fields right. Tier 2 rescued nothing.
- Cost per doc at cap 0.05: routed 0.01223 (model 0.00223), old default 0.01454 (model 0.00454), tier2_only 0.01602, tier1_only 0.01048.
- Tight caps (0.012, 0.02): routed sends 12 of 41 to review, old default 30 of 41 (27 budget_exhausted).

## Hard test split (42 docs, degraded scans, new layouts, distractors)
| Policy | Decision agreement | Review rate | Unsafe | False flags | Cost per doc (model only) |
|---|---|---|---|---|---|
| routed (final) | 34/42 (0.81) | 14/42 (0.33) | 0 | 0 | 0.01727 (0.00727) |
| routed_old_default | 34/42 | 14/42 | 0 | 0 | 0.01801 (0.00801) |
| tier2_only | 33/42 | 15/42 | 0 | 0 | 0.01790 (0.00790) |
| tier1_only | 31/42 | 17/42 | 0 | 0 | 0.01049 (0.00049) |
| di_only | 23/42 (0.55) | 25/42 (0.60) | 0 | 0 | 0.01000 |

- Field accuracy all documents: DI 0.964, Tier 1 0.981, Tier 2 0.993.
- Tier 2 rescued 4 documents, harmed 0. The router missed 0 Tier 1 errors.
- Tight caps: routed sends 17 of 42 to review, old default 38 of 42.
- Line repair provenance: 7 tier2_lines calls, 1 accepted, 6 rejected (doc_0004, doc_0006, doc_0025, doc_0068, doc_0077, doc_0088). Tier 2 line amounts were 183 of 184 correct, so most rejections were probably correct repairs. internal_check_failed is the main source of false reviews (7). Post-hoc trace pending, labelled as not used to change any number.
- 6 replayed answers exceeded the replayed request's output cap and became length failures (approximate calls). routed had 8 of 74 approximate calls.
- Distractors: routed agreement 11/16 with distractors, 23/26 without.

## Tuning effect (tuned routed vs old default)
- Same decisions on both test splits.
- Model spend down about 51 percent on the clean set and 9 percent on the hard set.
- At tight caps, review rate drops from 73 to 29 percent (clean) and 90 to 40 percent (hard), because of the Tier 1 fallback.
- The PO rule changed no test decision.

## Limits to state in the brief
- Synthetic data, one collection per set, so model run-to-run variance is not measured.
- Per reason code results are 1 to 3 cases each, anecdotes only.
- Review rates depend on the planted anomaly rate, not a forecast.
- Pending registry lives in memory for one run.
- Check 5 failures do not request line repair (phase 2).
- doc_0035 type errors (all readers agree on a wrong character) end as false flags.
