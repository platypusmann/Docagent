# docagent: locked spec (phase 1)

Locked 29/11/2026, updated the same day after the generator build. Confidence and vendor thresholds are provisional until eval tuning on a dev split.

## 1. Schema

```python
from datetime import date
from decimal import Decimal
from pydantic import BaseModel

class LineItem(BaseModel):
    description: str              # required
    quantity: Decimal | None      # optional, service lines often show only an amount
    unit_price: Decimal | None    # optional
    amount: Decimal               # required, line total excluding GST

class InvoiceFields(BaseModel):
    vendor_name: str              # required
    abn: str | None               # required when currency is AUD, 11 digits, checksum validated
    invoice_number: str           # required, trimmed and uppercased
    invoice_date: date            # required
    due_date: date | None         # optional
    currency: str                 # required, ISO 4217 code
    subtotal: Decimal | None      # optional, can be derived
    gst: Decimal                  # required, 0 allowed
    total: Decimal                # required
    po_number: str | None         # optional
    line_items: list[LineItem]    # required, at least one line
```

- Money is Decimal, never float. The LLM returns money as strings and Pydantic parses them.
- Per-field confidence lives in a wrapper next to the fields, not in this schema, so both tiers return exactly this shape.
- Phase 1 has no line-level description or quantity scoring. That moves to phase 2 with contracts.

## 2. Line items (control, not a reporting field)

- Extracted by Document Intelligence only. Sent to the LLM only when the line sum check fails.
- Generator caps invoices at 8 lines so they stay on one page.
- Scored on line count accuracy plus precision and recall over line amounts treated as a multiset.

## 3. Internal checks

Run after extraction and before the ledger lookup. Any failure goes to human review with reason internal_check_failed.

1. subtotal plus gst equals total, within 1 cent
2. gst is 10 percent of subtotal within 1 cent, or 0 (AUD only)
3. ABN checksum is valid (AUD only)
4. Line amounts add up to the subtotal, within 1 cent
5. quantity times unit_price equals amount on each line where both are present, within 1 cent
6. due_date is on or after invoice_date

## 4. Ledger

Columns: vendor, abn, invoice_number, invoice_date, due_date, currency, amount, gst, po_number, status.

- Due date is stored but not matched.
- Line items are not in the ledger.

## 5. Matching rules (deterministic code, no LLM)

Lookup key is invoice_number plus vendor. Vendor means ABN for AUD invoices and fuzzy vendor name for foreign ones. Invoice numbers are normalised for case and whitespace only.

If the exact normalised lookup misses, retry with separators (spaces, hyphens, slashes, dots) stripped. A hit on the retry goes to human review with reason invoice_number_variant. It is never merged silently.

Ledger amount includes GST. GST is also stored in its own column.

| Field | Match | Human review | Mismatch |
|---|---|---|---|
| ABN | Exact | | Different |
| Vendor name | rapidfuzz score 90+ | 75 to 89 | Under 75 (unknown vendor) |
| Currency | Exact | | Different |
| Total and GST | Within 1 cent | 1 cent to $1 | Over $1 |
| Invoice date | Same day | Day and month swapped, or 1 to 3 days off | Over 3 days |
| PO number | Exact, or missing on both | Missing on one side only | Different |
| Ledger status | Not cancelled | | Cancelled |
| Ledger record | Found | Found only on separator-stripped retry | Not found, vendor known (not_in_ledger) |

- Vendor names are compared with rapidfuzz token_sort_ratio after stripping Pty Ltd, Proprietary, Limited, Ltd, Inc, LLC, Co and punctuation. WRatio is not used because it scores truncated names too high.
- Same vendor name with a different ABN is abn_mismatch (vendor impersonation pattern).
- Review-band amount and GST differences reuse amount_mismatch and gst_mismatch with decision human_review.

Duplicate checks:

1. Two or more ledger rows with the same invoice number and vendor, or an invoice already processed in this run, is a mismatch (duplicate). A single ledger row is the record the invoice is meant to match.
2. Same vendor, same total, invoice dates within 7 days, different invoice number goes to human review (near_duplicate).
3. Pending documents. A document that goes to human review before matching (budget_exhausted, low_confidence, missing_required_field, or internal_check_failed found during extraction) is registered as pending for the rest of the run, from its best attempt at vendor name, ABN, invoice number, total and invoice date. The best attempt is the Tier 1 output if Tier 1 parsed, including when Tier 2 was then masked, otherwise the Document Intelligence values. If the best attempt has no vendor name or ABN, or has neither an invoice number nor a total with a date, nothing is registered and the reason is logged. Best-attempt fields are only used for this registry and are never an accepted output. Rules 1 and 2 also check pending documents. A hit on a pending document goes to human review with reason duplicate or near_duplicate, and the finding names the pending document. A hit on a processed invoice stays a mismatch, and wins when both hit. A document never matches its own pending entry. Pending entries stay pending for the whole run, because reviewer resolutions happen after the run. Ground truth has no pending documents, so a run with no abstentions gives exactly the reference result.

Final decision: mismatch if any rule mismatches, else human review if any rule is in the review band, else match.

Note: A separator variant is never treated as a duplicate mismatch. It goes to human review with invoice_number_variant, plus near_duplicate when another row has the same total and vendor within 7 days.

## 6. Routing

1. Document Intelligence runs prebuilt-invoice.
2. Tier 1 (gpt-5-mini, reasoning minimal) normalises header fields into the schema.
3. Code validates: Pydantic parsing, required fields, internal checks.
4. On failure or low confidence, escalate to Tier 2 (gpt-5) with Document Intelligence text, the page image and the failed check as context.
5. If Tier 2 still fails, go to human review.
6. Clean fields go to ledger matching.
7. Before every costed action, BudgetGuard computes worst-case cost (page image tokens and max_completion_tokens included). If the next action is unaffordable, go to human review with budget_exhausted, except for the Tier 1 fallback below.

Line item repair provenance. When Tier 2 is asked for line items (check 4 failed, or Document Intelligence found no lines), every line amount and every unit price it returns must be printed on the page. Code takes the money-like tokens from the Document Intelligence OCR text, meaning runs of digits and separators that end in a separator and two digits (for example 163.60, 1,115.16, or the misread 1.115.16). Each token is reduced to its own digits, so a match can never straddle two numbers. OCR sometimes reads the decimal point as a colon. A colon followed by exactly two digits counts as the decimal separator only when a currency symbol or code (for example $, A$, NZ$, US$, AUD or EUR) is printed directly before the number with no space, so $7:61 reads as 7.61. A colon token with no currency symbol directly before it, such as a time like 14:30, is not money. No other OCR confusion is accepted. Each returned value is rounded to cents, reduced to digits, and must equal one of those token digit strings. Quantities are not checked. If any single value fails, the whole repair is rejected. The document keeps the Document Intelligence lines and the Tier 1 header, check 4 still fails, and it goes to human review with internal_check_failed. The rejection and the offending values are recorded in the run record and the audit log.

Escalation to Tier 2 happens on any internal check or parse failure, or on low confidence. Confidence routing uses the lowest Document Intelligence confidence across the critical fields (vendor_name, abn, invoice_number, invoice_date, gst, total, without abn and gst for non-AUD invoices):

| Lowest critical confidence | Route |
|---|---|
| 0.70 or above | Tier 1 only |
| Below 0.70 | Tier 2 with page image, subject to BudgetGuard |

PO rule. po_number also counts as a critical field, but only when Document Intelligence returned a PO value. A PO that Document Intelligence did not find never triggers escalation.

Tier 1 fallback. When BudgetGuard masks Tier 2 and the only escalation reasons are low confidence, Tier 1 is accepted if it passed validation, and the escalation reasons record tier2_masked:accepted_tier1. If any reason is a check or parse failure, a masked Tier 2 still goes to human review with budget_exhausted.

These thresholds were chosen on the two dev sets (data/synthetic and data/synthetic_hard) with a selection rule fixed before evaluation (scripts/select_router.py), and frozen in configs/final_eval.json before the test splits were run.

## 7. Decisions and reason codes

Decisions: match (auto-approve), mismatch (confident something is wrong, flagged), human_review (not confident either way).

Every mismatch and human_review decision carries one or more reason codes. A match carries none.

amount_mismatch, gst_mismatch, abn_mismatch, currency_mismatch, po_mismatch, date_drift, date_swap, duplicate, near_duplicate, unknown_vendor, vendor_borderline, not_in_ledger, invoice_number_variant, cancelled_in_ledger, internal_check_failed, low_confidence, missing_required_field, budget_exhausted

low_confidence, missing_required_field and budget_exhausted only arise at runtime, so ground truth never contains them. Ground truth assumes perfectly read fields.

Eval reports detection rate per reason code, not just overall F1.

## 8. Synthetic data

- Foreign currency invoices are about 10 percent of the set. No ABN, no GST.
- Planted problems: wrong amounts, GST errors, duplicates, near-duplicates, unknown vendors, date drift, day and month swaps, PO mismatches, cancelled ledger records, currency mismatches.
- Every invoice prints line items, up to 8, on one page.
- Ground truth has the expected fields, the expected decision and the expected reason codes per document.
- Planted problems include invoice number separator variants (for example WOS 1001 against WOS-1001).

Hard profile (data/synthetic_hard, seed 20261207, generated with --profile hard). A second set of 100 documents where Document Intelligence makes real reading mistakes, so routing and Tier 2 can be tested. The default profile is unchanged and draws exactly the same random numbers as before. Every hard feature uses its own random stream.

- About 25 percent planted anomalies, drawn from the existing planted types in pairs, so each one appears in both dev and test. Plants that are meant to match are not used. Foreign currency stays at about 10 percent, with one page and up to 8 lines per invoice.
- A severity tag per document. Severity 0 is a clean render (20 percent). Severity 1 is a mild scan, the same as the default degraded setting (30 percent). Severity 2 is a heavy colour scan at 100 to 130 dpi with blur, rotation up to 3 degrees, strong JPEG compression, sensor noise and uneven lighting (30 percent). Severity 3 adds perspective skew, a shadow gradient, a crease line, a band of faded ink, and a rubber stamp or handwriting style note placed near a required field but never over any printed text (20 percent).
- Templates A to D plus two new layouts, each about 20 percent of the set. Template E is a dense table with small type, narrow columns and no ruling lines. Template F is letter style, with the totals in a side box.
- Label variants in every template, for example Tax or GST, Amount due or Total, Ref or Invoice No, Issued or Date, and the ABN printed with spaces, dots or neither. When the invoice number is labelled Ref, the PO label never uses Ref and any other reference is labelled Customer reference.
- Distractor numbers on about 40 percent of documents, tagged in ground truth: a customer account, job, quote or delivery docket number near the invoice number, BSB and account details near the ABN, and a printed reference that is not the PO number. No distractor equals any invoice or PO number in the set.
- EUR invoices from a fictional vendor print comma decimals (1.234,56) and dates as dd.mm.yyyy.
- Every document is consistent with its own internal checks unless it is a planted internal check case. Ground truth still assumes perfectly read fields, so every required field stays legible to a person at every severity.

## 9. Eval modes

1. Matcher eval: ground truth fields go straight into the matcher, with no Document Intelligence or LLM calls. Free, so it runs on 1000 or more generated documents. Per-reason detection rates in the brief come from this mode.
2. End-to-end eval: the 100 PDFs through the full pipeline. Measures field extraction accuracy, line item scoring, routing, Tier 2 rescue rate, human review rate, cost per document and latency. Costs one Document Intelligence page per document, against 500 free pages a month.
