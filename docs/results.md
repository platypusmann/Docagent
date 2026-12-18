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
- Line repair provenance: 7 tier2_lines calls, 1 accepted (doc_0048), 6 rejected (doc_0004, doc_0006, doc_0025, doc_0068, doc_0077, doc_0088). See the post-hoc section below.
- 6 replayed answers exceeded the replayed request's output cap and became length failures (approximate calls). routed had 8 of 74 approximate calls.
- Distractors: routed agreement 11/16 with distractors, 23/26 without.

## Tuning effect (tuned routed vs old default)
- Same decisions on both test splits.
- Model spend down about 51 percent on the clean set and 9 percent on the hard set.
- At tight caps, review rate drops from 73 to 29 percent (clean) and 90 to 40 percent (hard), because of the Tier 1 fallback.
- The PO rule changed no test decision.

## Post-hoc analysis of hard test (step 12f, read-only, changed nothing, labelled post-hoc in the brief)

Routed errors at cap 0.05: 8 documents. 7 are expected match that got human_review, and 1 is expected human_review (near_duplicate) that got mismatch (doc_0015). There is no mismatch sent to review.

- Provenance rule caused 6 of the 7 false reviews. All six rejected repairs (doc_0004, 0006, 0025, 0068, 0077, 0088) were correct Tier 2 reads. Every rejection came from DI misreading the page text: 11 failing values, 6 dollar read as 5, 1 dollar read as 3, 4 single digit misreads. No comma or colon cases.
- The seventh false review is doc_0099: check 5 only (DI unit price 564.97 for 64.97), so lines were never requested. Needs both a check 5 trigger and a looser provenance rule.
- doc_0004 also has a PO misread (PQ-54984 for PO-54984) that DI made and both tiers copied. Accepting its repair would give a false po_mismatch.
- doc_0015: DI misread BFM-7057 as BFM-1057 and both tiers copied it even with the page image. Safe outcome, the document is flagged either way.
- doc_0048 (the one accepted repair): Tier 2 swapped two amounts between adjacent lines. Both values were printed on the page and the lines still summed to the subtotal, so provenance and check 4 both passed. The rule proves a value is on the page, not which line it belongs to. The line metric ignores order too. Decision was still correct because the header was right. Limit and phase 2 fix: match each repaired value to its DI line position.
- Across hard dev and test the rule saw 14 Tier 2 line repairs. It caught the only invented value (doc_0049 dev, 8.35 for 23.35) and let no invented value through. It rejected 8, 7 of them correct.
- Counterfactual (not implemented): accepting the six wrongly rejected repairs gives routed agreement 39/42, review 8/42, false reviews 1, false flags 1 (doc_0004), unsafe passes 0. doc_0068 and doc_0088 rest on approximate replays, so the gain could be 3 to 5 documents, unsafe passes stay 0 in every case.
- Candidate general OCR rule R1 (accept an unprefixed token starting with 5 without the 5) would rescue 3 of the 6 with no false accepts in the stress test. It was chosen after seeing these failures, so it is a phase 2 proposal that needs fresh data, not a result.
- No confidence threshold would change any of the 8 errors.

## Limits to state in the brief
- Synthetic data, one collection per set, so model run-to-run variance is not measured.
- Per reason code results are 1 to 3 cases each, anecdotes only.
- Review rates depend on the planted anomaly rate, not a forecast.
- Pending registry lives in memory for one run.
- Check 5 failures do not request line repair (phase 2).
- Provenance rule is too strict on degraded scans, costs reviews not safety, and does not check line position.
- When DI misreads a header field all readers copy it, even Tier 2 with the page image (doc_0004 PO, doc_0015 invoice number, doc_0035 invoice number).
- Hard test is n=42, treat every rate as indicative.
