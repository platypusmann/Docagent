# Evaluation: collection hard, split test

Documents: 42 collected of 42 in the split. Main cap 0.05 USD. Cap sweep 0.012, 0.02, 0.036, 0.046. Collection commit 031e785778f1.
Rates show value [95 percent Wilson interval] k/n, marked small n when n is under 10.

## 1. Field accuracy
### tier1 (all documents)
| field | correct | precision | recall |
|---|---|---|---|
| vendor_name | 1.000 [0.92, 1.00] 42/42 | 1.000 [0.92, 1.00] 42/42 | 1.000 [0.92, 1.00] 42/42 |
| abn | 1.000 [0.92, 1.00] 42/42 | 1.000 [0.91, 1.00] 39/39 | 1.000 [0.91, 1.00] 39/39 |
| invoice_number | 0.929 [0.81, 0.98] 39/42 | 0.975 [0.87, 1.00] 39/40 | 0.929 [0.81, 0.98] 39/42 |
| invoice_date | 0.976 [0.88, 1.00] 41/42 | 0.976 [0.88, 1.00] 41/42 | 0.976 [0.88, 1.00] 41/42 |
| due_date | 1.000 [0.92, 1.00] 42/42 | 1.000 [0.92, 1.00] 42/42 | 1.000 [0.92, 1.00] 42/42 |
| currency | 1.000 [0.92, 1.00] 42/42 | 1.000 [0.92, 1.00] 42/42 | 1.000 [0.92, 1.00] 42/42 |
| subtotal | 0.952 [0.84, 0.99] 40/42 | 0.976 [0.87, 1.00] 40/41 | 0.952 [0.84, 0.99] 40/42 |
| gst | 1.000 [0.92, 1.00] 42/42 | 1.000 [0.92, 1.00] 42/42 | 1.000 [0.92, 1.00] 42/42 |
| total | 1.000 [0.92, 1.00] 42/42 | 1.000 [0.92, 1.00] 42/42 | 1.000 [0.92, 1.00] 42/42 |
| po_number | 0.952 [0.84, 0.99] 40/42 | 0.933 [0.79, 0.98] 28/30 | 0.933 [0.79, 0.98] 28/30 |
| overall | 0.981 [0.96, 0.99] 412/420 | 0.988 [0.97, 0.99] 397/402 | 0.980 [0.96, 0.99] 397/405 |
| line count, DI lines (Tier 1 does not extract lines) | 1.000 [0.92, 1.00] 42/42 | amounts 0.935 [0.89, 0.96] 172/184 | amounts 0.935 [0.89, 0.96] 172/184 |

### tier2 (all documents)
| field | correct | precision | recall |
|---|---|---|---|
| vendor_name | 1.000 [0.92, 1.00] 42/42 | 1.000 [0.92, 1.00] 42/42 | 1.000 [0.92, 1.00] 42/42 |
| abn | 1.000 [0.92, 1.00] 42/42 | 1.000 [0.91, 1.00] 39/39 | 1.000 [0.91, 1.00] 39/39 |
| invoice_number | 0.976 [0.88, 1.00] 41/42 | 0.976 [0.88, 1.00] 41/42 | 0.976 [0.88, 1.00] 41/42 |
| invoice_date | 1.000 [0.92, 1.00] 42/42 | 1.000 [0.92, 1.00] 42/42 | 1.000 [0.92, 1.00] 42/42 |
| due_date | 1.000 [0.92, 1.00] 42/42 | 1.000 [0.92, 1.00] 42/42 | 1.000 [0.92, 1.00] 42/42 |
| currency | 1.000 [0.92, 1.00] 42/42 | 1.000 [0.92, 1.00] 42/42 | 1.000 [0.92, 1.00] 42/42 |
| subtotal | 1.000 [0.92, 1.00] 42/42 | 1.000 [0.92, 1.00] 42/42 | 1.000 [0.92, 1.00] 42/42 |
| gst | 1.000 [0.92, 1.00] 42/42 | 1.000 [0.92, 1.00] 42/42 | 1.000 [0.92, 1.00] 42/42 |
| total | 1.000 [0.92, 1.00] 42/42 | 1.000 [0.92, 1.00] 42/42 | 1.000 [0.92, 1.00] 42/42 |
| po_number | 0.952 [0.84, 0.99] 40/42 | 0.933 [0.79, 0.98] 28/30 | 0.933 [0.79, 0.98] 28/30 |
| overall | 0.993 [0.98, 1.00] 417/420 | 0.993 [0.98, 1.00] 402/405 | 0.993 [0.98, 1.00] 402/405 |
| line count, Tier 2 lines when it returned them, else DI lines | 1.000 [0.92, 1.00] 42/42 | amounts 0.995 [0.97, 1.00] 183/184 | amounts 0.995 [0.97, 1.00] 183/184 |

### di (all documents)
| field | correct | precision | recall |
|---|---|---|---|
| vendor_name | 0.976 [0.88, 1.00] 41/42 | 0.976 [0.88, 1.00] 41/42 | 0.976 [0.88, 1.00] 41/42 |
| abn | 0.952 [0.84, 0.99] 40/42 | 1.000 [0.91, 1.00] 37/37 | 0.949 [0.83, 0.99] 37/39 |
| invoice_number | 0.929 [0.81, 0.98] 39/42 | 0.975 [0.87, 1.00] 39/40 | 0.929 [0.81, 0.98] 39/42 |
| invoice_date | 0.952 [0.84, 0.99] 40/42 | 1.000 [0.91, 1.00] 40/40 | 0.952 [0.84, 0.99] 40/42 |
| due_date | 1.000 [0.92, 1.00] 42/42 | 1.000 [0.92, 1.00] 42/42 | 1.000 [0.92, 1.00] 42/42 |
| currency | 1.000 [0.92, 1.00] 42/42 | 1.000 [0.92, 1.00] 42/42 | 1.000 [0.92, 1.00] 42/42 |
| subtotal | 0.929 [0.81, 0.98] 39/42 | 0.929 [0.81, 0.98] 39/42 | 0.929 [0.81, 0.98] 39/42 |
| gst | 1.000 [0.92, 1.00] 42/42 | 1.000 [0.92, 1.00] 42/42 | 1.000 [0.92, 1.00] 42/42 |
| total | 1.000 [0.92, 1.00] 42/42 | 1.000 [0.92, 1.00] 42/42 | 1.000 [0.92, 1.00] 42/42 |
| po_number | 0.905 [0.78, 0.96] 38/42 | 0.871 [0.71, 0.95] 27/31 | 0.900 [0.74, 0.97] 27/30 |
| overall | 0.964 [0.94, 0.98] 405/420 | 0.978 [0.96, 0.99] 391/400 | 0.965 [0.94, 0.98] 391/405 |
| line count, DI lines | 1.000 [0.92, 1.00] 42/42 | amounts 0.935 [0.89, 0.96] 172/184 | amounts 0.935 [0.89, 0.96] 172/184 |

### policy routed (accepted output)
| field | correct | precision | recall |
|---|---|---|---|
| vendor_name | 0.762 [0.61, 0.87] 32/42 | 1.000 [0.89, 1.00] 32/32 | 0.762 [0.61, 0.87] 32/42 |
| abn | 0.762 [0.61, 0.87] 32/42 | 1.000 [0.88, 1.00] 29/29 | 0.744 [0.59, 0.85] 29/39 |
| invoice_number | 0.738 [0.59, 0.85] 31/42 | 0.969 [0.84, 0.99] 31/32 | 0.738 [0.59, 0.85] 31/42 |
| invoice_date | 0.762 [0.61, 0.87] 32/42 | 1.000 [0.89, 1.00] 32/32 | 0.762 [0.61, 0.87] 32/42 |
| due_date | 0.762 [0.61, 0.87] 32/42 | 1.000 [0.89, 1.00] 32/32 | 0.762 [0.61, 0.87] 32/42 |
| currency | 0.762 [0.61, 0.87] 32/42 | 1.000 [0.89, 1.00] 32/32 | 0.762 [0.61, 0.87] 32/42 |
| subtotal | 0.762 [0.61, 0.87] 32/42 | 1.000 [0.89, 1.00] 32/32 | 0.762 [0.61, 0.87] 32/42 |
| gst | 0.762 [0.61, 0.87] 32/42 | 1.000 [0.89, 1.00] 32/32 | 0.762 [0.61, 0.87] 32/42 |
| total | 0.762 [0.61, 0.87] 32/42 | 1.000 [0.89, 1.00] 32/32 | 0.762 [0.61, 0.87] 32/42 |
| po_number | 0.833 [0.69, 0.92] 35/42 | 1.000 [0.86, 1.00] 23/23 | 0.767 [0.59, 0.88] 23/30 |
| overall | 0.767 [0.72, 0.80] 322/420 | 0.997 [0.98, 1.00] 307/308 | 0.758 [0.71, 0.80] 307/405 |
| line count, accepted lines: DI lines unless a tier2_lines repair was accepted | 0.762 [0.61, 0.87] 32/42 | amounts 1.000 [0.97, 1.00] 140/140 | amounts 0.761 [0.69, 0.82] 140/184 |

### policy tier1_only (accepted output)
| field | correct | precision | recall |
|---|---|---|---|
| vendor_name | 0.690 [0.54, 0.81] 29/42 | 1.000 [0.88, 1.00] 29/29 | 0.690 [0.54, 0.81] 29/42 |
| abn | 0.714 [0.56, 0.83] 30/42 | 1.000 [0.88, 1.00] 27/27 | 0.692 [0.54, 0.81] 27/39 |
| invoice_number | 0.667 [0.52, 0.79] 28/42 | 0.966 [0.83, 0.99] 28/29 | 0.667 [0.52, 0.79] 28/42 |
| invoice_date | 0.690 [0.54, 0.81] 29/42 | 1.000 [0.88, 1.00] 29/29 | 0.690 [0.54, 0.81] 29/42 |
| due_date | 0.690 [0.54, 0.81] 29/42 | 1.000 [0.88, 1.00] 29/29 | 0.690 [0.54, 0.81] 29/42 |
| currency | 0.690 [0.54, 0.81] 29/42 | 1.000 [0.88, 1.00] 29/29 | 0.690 [0.54, 0.81] 29/42 |
| subtotal | 0.667 [0.52, 0.79] 28/42 | 1.000 [0.88, 1.00] 28/28 | 0.667 [0.52, 0.79] 28/42 |
| gst | 0.690 [0.54, 0.81] 29/42 | 1.000 [0.88, 1.00] 29/29 | 0.690 [0.54, 0.81] 29/42 |
| total | 0.690 [0.54, 0.81] 29/42 | 1.000 [0.88, 1.00] 29/29 | 0.690 [0.54, 0.81] 29/42 |
| po_number | 0.810 [0.67, 0.90] 34/42 | 1.000 [0.85, 1.00] 22/22 | 0.733 [0.56, 0.86] 22/30 |
| overall | 0.700 [0.65, 0.74] 294/420 | 0.996 [0.98, 1.00] 279/280 | 0.689 [0.64, 0.73] 279/405 |
| line count, accepted lines: DI lines unless a tier2_lines repair was accepted | 0.690 [0.54, 0.81] 29/42 | amounts 1.000 [0.97, 1.00] 124/124 | amounts 0.674 [0.60, 0.74] 124/184 |

### policy tier2_only (accepted output)
| field | correct | precision | recall |
|---|---|---|---|
| vendor_name | 0.738 [0.59, 0.85] 31/42 | 1.000 [0.89, 1.00] 31/31 | 0.738 [0.59, 0.85] 31/42 |
| abn | 0.762 [0.61, 0.87] 32/42 | 1.000 [0.88, 1.00] 29/29 | 0.744 [0.59, 0.85] 29/39 |
| invoice_number | 0.714 [0.56, 0.83] 30/42 | 0.968 [0.84, 0.99] 30/31 | 0.714 [0.56, 0.83] 30/42 |
| invoice_date | 0.738 [0.59, 0.85] 31/42 | 1.000 [0.89, 1.00] 31/31 | 0.738 [0.59, 0.85] 31/42 |
| due_date | 0.738 [0.59, 0.85] 31/42 | 1.000 [0.89, 1.00] 31/31 | 0.738 [0.59, 0.85] 31/42 |
| currency | 0.738 [0.59, 0.85] 31/42 | 1.000 [0.89, 1.00] 31/31 | 0.738 [0.59, 0.85] 31/42 |
| subtotal | 0.738 [0.59, 0.85] 31/42 | 1.000 [0.89, 1.00] 31/31 | 0.738 [0.59, 0.85] 31/42 |
| gst | 0.738 [0.59, 0.85] 31/42 | 1.000 [0.89, 1.00] 31/31 | 0.738 [0.59, 0.85] 31/42 |
| total | 0.738 [0.59, 0.85] 31/42 | 1.000 [0.89, 1.00] 31/31 | 0.738 [0.59, 0.85] 31/42 |
| po_number | 0.833 [0.69, 0.92] 35/42 | 1.000 [0.86, 1.00] 23/23 | 0.767 [0.59, 0.88] 23/30 |
| overall | 0.748 [0.70, 0.79] 314/420 | 0.997 [0.98, 1.00] 299/300 | 0.738 [0.69, 0.78] 299/405 |
| line count, accepted lines: DI lines unless a tier2_lines repair was accepted | 0.738 [0.59, 0.85] 31/42 | amounts 1.000 [0.97, 1.00] 132/132 | amounts 0.717 [0.65, 0.78] 132/184 |

### policy di_only (accepted output)
| field | correct | precision | recall |
|---|---|---|---|
| vendor_name | 0.452 [0.31, 0.60] 19/42 | 0.950 [0.76, 0.99] 19/20 | 0.452 [0.31, 0.60] 19/42 |
| abn | 0.500 [0.36, 0.64] 21/42 | 1.000 [0.82, 1.00] 18/18 | 0.462 [0.32, 0.61] 18/39 |
| invoice_number | 0.452 [0.31, 0.60] 19/42 | 0.950 [0.76, 0.99] 19/20 | 0.452 [0.31, 0.60] 19/42 |
| invoice_date | 0.476 [0.33, 0.62] 20/42 | 1.000 [0.84, 1.00] 20/20 | 0.476 [0.33, 0.62] 20/42 |
| due_date | 0.476 [0.33, 0.62] 20/42 | 1.000 [0.84, 1.00] 20/20 | 0.476 [0.33, 0.62] 20/42 |
| currency | 0.476 [0.33, 0.62] 20/42 | 1.000 [0.84, 1.00] 20/20 | 0.476 [0.33, 0.62] 20/42 |
| subtotal | 0.476 [0.33, 0.62] 20/42 | 1.000 [0.84, 1.00] 20/20 | 0.476 [0.33, 0.62] 20/42 |
| gst | 0.476 [0.33, 0.62] 20/42 | 1.000 [0.84, 1.00] 20/20 | 0.476 [0.33, 0.62] 20/42 |
| total | 0.476 [0.33, 0.62] 20/42 | 1.000 [0.84, 1.00] 20/20 | 0.476 [0.33, 0.62] 20/42 |
| po_number | 0.619 [0.47, 0.75] 26/42 | 1.000 [0.78, 1.00] 14/14 | 0.467 [0.30, 0.64] 14/30 |
| overall | 0.488 [0.44, 0.54] 205/420 | 0.990 [0.96, 1.00] 190/192 | 0.469 [0.42, 0.52] 190/405 |
| line count, accepted lines: DI lines unless a tier2_lines repair was accepted | 0.476 [0.33, 0.62] 20/42 | amounts 1.000 [0.96, 1.00] 83/83 | amounts 0.451 [0.38, 0.52] 83/184 |

### policy routed_t90 (accepted output)
| field | correct | precision | recall |
|---|---|---|---|
| vendor_name | 0.762 [0.61, 0.87] 32/42 | 1.000 [0.89, 1.00] 32/32 | 0.762 [0.61, 0.87] 32/42 |
| abn | 0.762 [0.61, 0.87] 32/42 | 1.000 [0.88, 1.00] 29/29 | 0.744 [0.59, 0.85] 29/39 |
| invoice_number | 0.738 [0.59, 0.85] 31/42 | 0.969 [0.84, 0.99] 31/32 | 0.738 [0.59, 0.85] 31/42 |
| invoice_date | 0.762 [0.61, 0.87] 32/42 | 1.000 [0.89, 1.00] 32/32 | 0.762 [0.61, 0.87] 32/42 |
| due_date | 0.762 [0.61, 0.87] 32/42 | 1.000 [0.89, 1.00] 32/32 | 0.762 [0.61, 0.87] 32/42 |
| currency | 0.762 [0.61, 0.87] 32/42 | 1.000 [0.89, 1.00] 32/32 | 0.762 [0.61, 0.87] 32/42 |
| subtotal | 0.762 [0.61, 0.87] 32/42 | 1.000 [0.89, 1.00] 32/32 | 0.762 [0.61, 0.87] 32/42 |
| gst | 0.762 [0.61, 0.87] 32/42 | 1.000 [0.89, 1.00] 32/32 | 0.762 [0.61, 0.87] 32/42 |
| total | 0.762 [0.61, 0.87] 32/42 | 1.000 [0.89, 1.00] 32/32 | 0.762 [0.61, 0.87] 32/42 |
| po_number | 0.833 [0.69, 0.92] 35/42 | 1.000 [0.86, 1.00] 23/23 | 0.767 [0.59, 0.88] 23/30 |
| overall | 0.767 [0.72, 0.80] 322/420 | 0.997 [0.98, 1.00] 307/308 | 0.758 [0.71, 0.80] 307/405 |
| line count, accepted lines: DI lines unless a tier2_lines repair was accepted | 0.762 [0.61, 0.87] 32/42 | amounts 1.000 [0.97, 1.00] 140/140 | amounts 0.761 [0.69, 0.82] 140/184 |

### policy routed_old_default (accepted output)
| field | correct | precision | recall |
|---|---|---|---|
| vendor_name | 0.762 [0.61, 0.87] 32/42 | 1.000 [0.89, 1.00] 32/32 | 0.762 [0.61, 0.87] 32/42 |
| abn | 0.762 [0.61, 0.87] 32/42 | 1.000 [0.88, 1.00] 29/29 | 0.744 [0.59, 0.85] 29/39 |
| invoice_number | 0.738 [0.59, 0.85] 31/42 | 0.969 [0.84, 0.99] 31/32 | 0.738 [0.59, 0.85] 31/42 |
| invoice_date | 0.762 [0.61, 0.87] 32/42 | 1.000 [0.89, 1.00] 32/32 | 0.762 [0.61, 0.87] 32/42 |
| due_date | 0.762 [0.61, 0.87] 32/42 | 1.000 [0.89, 1.00] 32/32 | 0.762 [0.61, 0.87] 32/42 |
| currency | 0.762 [0.61, 0.87] 32/42 | 1.000 [0.89, 1.00] 32/32 | 0.762 [0.61, 0.87] 32/42 |
| subtotal | 0.762 [0.61, 0.87] 32/42 | 1.000 [0.89, 1.00] 32/32 | 0.762 [0.61, 0.87] 32/42 |
| gst | 0.762 [0.61, 0.87] 32/42 | 1.000 [0.89, 1.00] 32/32 | 0.762 [0.61, 0.87] 32/42 |
| total | 0.762 [0.61, 0.87] 32/42 | 1.000 [0.89, 1.00] 32/32 | 0.762 [0.61, 0.87] 32/42 |
| po_number | 0.833 [0.69, 0.92] 35/42 | 1.000 [0.86, 1.00] 23/23 | 0.767 [0.59, 0.88] 23/30 |
| overall | 0.767 [0.72, 0.80] 322/420 | 0.997 [0.98, 1.00] 307/308 | 0.758 [0.71, 0.80] 307/405 |
| line count, accepted lines: DI lines unless a tier2_lines repair was accepted | 0.762 [0.61, 0.87] 32/42 | amounts 1.000 [0.97, 1.00] 140/140 | amounts 0.761 [0.69, 0.82] 140/184 |

## 2. Tier 2 rescue
Definition: a tier is right on a document when all 10 header fields are correct.

| documents | rescue | harm | both right | both wrong | n |
|---|---|---|---|---|---|
| all with both tiers | 4 | 0 | 35 | 3 | 42 |
| default config escalated | 4 | 0 | 31 | 3 | 38 |

Tier 1 wrong with lowest critical DI confidence at or above 0.7: 0 documents, 0 field errors. Tier 1 wrong and not escalated by the default config (errors the router misses): 0.

## 3. Decisions at cap 0.05
| policy | agreement | accuracy non-abstained | human review rate | unsafe passes | false flags | false reviews (abstained) | abstained extraction | abstained budget | F1 mismatch | F1 not match |
|---|---|---|---|---|---|---|---|---|---|---|
| routed | 0.810 [0.67, 0.90] 34/42 | 0.969 [0.84, 0.99] 31/32 | 0.333 [0.21, 0.48] 14/42 | 0 | 0 | 7 (7) | 10 | 0 | 0.889 | 0.774 |
| tier1_only | 0.738 [0.59, 0.85] 31/42 | 0.966 [0.83, 0.99] 28/29 | 0.405 [0.27, 0.56] 17/42 | 0 | 0 | 9 (9) | 13 | 0 | 0.750 | 0.727 |
| tier2_only | 0.786 [0.64, 0.88] 33/42 | 0.968 [0.84, 0.99] 30/31 | 0.357 [0.23, 0.51] 15/42 | 0 | 0 | 8 (8) | 11 | 0 | 0.889 | 0.750 |
| di_only | 0.548 [0.40, 0.69] 23/42 | 0.950 [0.76, 0.99] 19/20 | 0.595 [0.44, 0.73] 25/42 | 0 | 0 | 16 (16) | 22 | 0 | 0.571 | 0.600 |
| routed_t90 | 0.810 [0.67, 0.90] 34/42 | 0.969 [0.84, 0.99] 31/32 | 0.333 [0.21, 0.48] 14/42 | 0 | 0 | 7 (7) | 10 | 0 | 0.889 | 0.774 |
| routed_old_default | 0.810 [0.67, 0.90] 34/42 | 0.969 [0.84, 0.99] 31/32 | 0.333 [0.21, 0.48] 14/42 | 0 | 0 | 7 (7) | 10 | 0 | 0.889 | 0.774 |

- Confusion routed, rows expected, columns got: match: match 23, mismatch 0, human_review 7, none 0; mismatch: match 0, mismatch 4, human_review 0, none 0; human_review: match 0, mismatch 1, human_review 7, none 0
- Confusion tier1_only, rows expected, columns got: match: match 21, mismatch 0, human_review 9, none 0; mismatch: match 0, mismatch 3, human_review 1, none 0; human_review: match 0, mismatch 1, human_review 7, none 0
- Confusion tier2_only, rows expected, columns got: match: match 22, mismatch 0, human_review 8, none 0; mismatch: match 0, mismatch 4, human_review 0, none 0; human_review: match 0, mismatch 1, human_review 7, none 0
- Confusion di_only, rows expected, columns got: match: match 14, mismatch 0, human_review 16, none 0; mismatch: match 0, mismatch 2, human_review 2, none 0; human_review: match 0, mismatch 1, human_review 7, none 0
- Confusion routed_t90, rows expected, columns got: match: match 23, mismatch 0, human_review 7, none 0; mismatch: match 0, mismatch 4, human_review 0, none 0; human_review: match 0, mismatch 1, human_review 7, none 0
- Confusion routed_old_default, rows expected, columns got: match: match 23, mismatch 0, human_review 7, none 0; mismatch: match 0, mismatch 4, human_review 0, none 0; human_review: match 0, mismatch 1, human_review 7, none 0

## 4. Reason codes, routed at cap 0.05
| code | expected | detected | missed | abstained | false positive | detection |
|---|---|---|---|---|---|---|
| amount_mismatch | 2 | 2 | 0 | 0 | 0 | 1.000 [0.34, 1.00] 2/2 small n |
| gst_mismatch | 1 | 1 | 0 | 0 | 0 | 1.000 [0.21, 1.00] 1/1 small n |
| abn_mismatch | 1 | 1 | 0 | 0 | 0 | 1.000 [0.21, 1.00] 1/1 small n |
| po_mismatch | 1 | 1 | 0 | 0 | 0 | 1.000 [0.21, 1.00] 1/1 small n |
| date_drift | 2 | 1 | 0 | 1 | 0 | 1.000 [0.21, 1.00] 1/1 small n |
| date_swap | 1 | 1 | 0 | 0 | 0 | 1.000 [0.21, 1.00] 1/1 small n |
| near_duplicate | 1 | 1 | 0 | 0 | 0 | 1.000 [0.21, 1.00] 1/1 small n |
| not_in_ledger | 1 | 1 | 0 | 0 | 1 | 1.000 [0.21, 1.00] 1/1 small n |
| invoice_number_variant | 1 | 0 | 0 | 1 | 0 | n/a (0) |
| internal_check_failed | 1 | 1 | 0 | 0 | 9 | 1.000 [0.21, 1.00] 1/1 small n |
| low_confidence (runtime only) | 0 | 0 | 0 | 0 | 0 | n/a (0) |
| missing_required_field (runtime only) | 0 | 0 | 0 | 0 | 0 | n/a (0) |
| budget_exhausted (runtime only) | 0 | 0 | 0 | 0 | 0 | n/a (0) |

Abstained means the document went to human review before the matcher ran. It is not counted as a miss. Every policy is in summary.json.

## 5. Cost and speed at cap 0.05
| policy | mean cost USD | without DI page | mean tokens | latency p50 s | latency p95 s | approx replay calls |
|---|---|---|---|---|---|---|
| routed | 0.017268 | 0.007268 | 3419 | 21.4 | 40.9 | 8 of 74 |
| tier1_only | 0.010489 | 0.000489 | 1291 | 9.6 | 10.8 | 0 of 42 |
| tier2_only | 0.017901 | 0.007901 | 2684 | 19.2 | 38.7 | 42 of 42 |
| di_only | 0.010000 | 0.000000 | 0 | 7.2 | 7.4 | 0 of 0 |
| routed_t90 | 0.018010 | 0.008010 | 3761 | 21.5 | 40.9 | 0 of 80 |
| routed_old_default | 0.018010 | 0.008010 | 3761 | 21.5 | 40.9 | 0 of 80 |

Latency sums the recorded call latencies along each document's path. Cached DI results count near 0 s.

## 6. DI confidence calibration
| field | bin | n | DI value correct | Tier 1 correct |
|---|---|---|---|---|
| vendor_name | under 0.70 | 14 | 0.929 [0.69, 0.99] 13/14 | 1.000 [0.78, 1.00] 14/14 |
| vendor_name | 0.70 to 0.80 | 7 | 1.000 [0.65, 1.00] 7/7 small n | 1.000 [0.65, 1.00] 7/7 small n |
| vendor_name | 0.80 to 0.90 | 2 | 1.000 [0.34, 1.00] 2/2 small n | 1.000 [0.34, 1.00] 2/2 small n |
| vendor_name | 0.90 to 0.95 | 19 | 1.000 [0.83, 1.00] 19/19 | 1.000 [0.83, 1.00] 19/19 |
| abn | under 0.70 | 9 | 0.778 [0.45, 0.94] 7/9 small n | 1.000 [0.70, 1.00] 9/9 small n |
| abn | 0.80 to 0.90 | 3 | 1.000 [0.44, 1.00] 3/3 small n | 1.000 [0.44, 1.00] 3/3 small n |
| abn | 0.90 to 0.95 | 13 | 1.000 [0.77, 1.00] 13/13 | 1.000 [0.77, 1.00] 13/13 |
| abn | 0.95 and above | 17 | 1.000 [0.82, 1.00] 17/17 | 1.000 [0.82, 1.00] 17/17 |
| invoice_number | under 0.70 | 10 | 0.700 [0.40, 0.89] 7/10 | 0.700 [0.40, 0.89] 7/10 |
| invoice_number | 0.70 to 0.80 | 3 | 1.000 [0.44, 1.00] 3/3 small n | 1.000 [0.44, 1.00] 3/3 small n |
| invoice_number | 0.80 to 0.90 | 7 | 1.000 [0.65, 1.00] 7/7 small n | 1.000 [0.65, 1.00] 7/7 small n |
| invoice_number | 0.95 and above | 22 | 1.000 [0.85, 1.00] 22/22 | 1.000 [0.85, 1.00] 22/22 |
| invoice_date | under 0.70 | 2 | 0.000 [0.00, 0.66] 0/2 small n | 0.500 [0.09, 0.91] 1/2 small n |
| invoice_date | 0.90 to 0.95 | 25 | 1.000 [0.87, 1.00] 25/25 | 1.000 [0.87, 1.00] 25/25 |
| invoice_date | 0.95 and above | 15 | 1.000 [0.80, 1.00] 15/15 | 1.000 [0.80, 1.00] 15/15 |
| gst | under 0.70 | 3 | 1.000 [0.44, 1.00] 3/3 small n | 1.000 [0.44, 1.00] 3/3 small n |
| gst | 0.95 and above | 39 | 1.000 [0.91, 1.00] 39/39 | 1.000 [0.91, 1.00] 39/39 |
| total | under 0.70 | 6 | 1.000 [0.61, 1.00] 6/6 small n | 1.000 [0.61, 1.00] 6/6 small n |
| total | 0.95 and above | 36 | 1.000 [0.90, 1.00] 36/36 | 1.000 [0.90, 1.00] 36/36 |

## 7. Slices, routed at cap 0.05
| slice | value | n | Tier 1 all fields right | routed agreement | human review rate | unsafe passes |
|---|---|---|---|---|---|---|
| currency | AUD | 39 | 0.821 [0.67, 0.91] 32/39 | 0.795 [0.64, 0.89] 31/39 | 0.359 [0.23, 0.52] 14/39 | 0 |
| currency | foreign | 3 (under 10) | 1.000 [0.44, 1.00] 3/3 small n | 1.000 [0.44, 1.00] 3/3 small n | 0.000 [0.00, 0.56] 0/3 small n | 0 |
| degraded | clean | 7 (under 10) | 1.000 [0.65, 1.00] 7/7 small n | 1.000 [0.65, 1.00] 7/7 small n | 0.429 [0.16, 0.75] 3/7 small n | 0 |
| degraded | degraded scan | 35 | 0.800 [0.64, 0.90] 28/35 | 0.771 [0.61, 0.88] 27/35 | 0.314 [0.19, 0.48] 11/35 | 0 |
| distractor | distractor | 16 | 0.625 [0.39, 0.82] 10/16 | 0.688 [0.44, 0.86] 11/16 | 0.562 [0.33, 0.77] 9/16 | 0 |
| distractor | no distractor | 26 | 0.962 [0.81, 0.99] 25/26 | 0.885 [0.71, 0.96] 23/26 | 0.192 [0.09, 0.38] 5/26 | 0 |
| planted | abn_other | 1 (under 10) | 1.000 [0.21, 1.00] 1/1 small n | 1.000 [0.21, 1.00] 1/1 small n | 0.000 [0.00, 0.79] 0/1 small n | 0 |
| planted | amount_minus_101c | 1 (under 10) | 1.000 [0.21, 1.00] 1/1 small n | 1.000 [0.21, 1.00] 1/1 small n | 0.000 [0.00, 0.79] 0/1 small n | 0 |
| planted | amount_plus_100c | 1 (under 10) | 1.000 [0.21, 1.00] 1/1 small n | 1.000 [0.21, 1.00] 1/1 small n | 1.000 [0.21, 1.00] 1/1 small n | 0 |
| planted | clean | 30 | 0.900 [0.74, 0.97] 27/30 | 0.767 [0.59, 0.88] 23/30 | 0.233 [0.12, 0.41] 7/30 | 0 |
| planted | date_drift_minus | 1 (under 10) | 1.000 [0.21, 1.00] 1/1 small n | 1.000 [0.21, 1.00] 1/1 small n | 0.000 [0.00, 0.79] 0/1 small n | 0 |
| planted | date_drift_plus | 1 (under 10) | 1.000 [0.21, 1.00] 1/1 small n | 1.000 [0.21, 1.00] 1/1 small n | 1.000 [0.21, 1.00] 1/1 small n | 0 |
| planted | date_swap | 1 (under 10) | 1.000 [0.21, 1.00] 1/1 small n | 1.000 [0.21, 1.00] 1/1 small n | 1.000 [0.21, 1.00] 1/1 small n | 0 |
| planted | gst_minus_100c | 1 (under 10) | 1.000 [0.21, 1.00] 1/1 small n | 1.000 [0.21, 1.00] 1/1 small n | 1.000 [0.21, 1.00] 1/1 small n | 0 |
| planted | ic1_total_off | 1 (under 10) | 1.000 [0.21, 1.00] 1/1 small n | 1.000 [0.21, 1.00] 1/1 small n | 1.000 [0.21, 1.00] 1/1 small n | 0 |
| planted | inv_no_variant_drop | 1 (under 10) | 0.000 [0.00, 0.79] 0/1 small n | 1.000 [0.21, 1.00] 1/1 small n | 1.000 [0.21, 1.00] 1/1 small n | 0 |
| planted | near_dup_3_days | 1 (under 10) | 0.000 [0.00, 0.79] 0/1 small n | 0.000 [0.00, 0.79] 0/1 small n | 0.000 [0.00, 0.79] 0/1 small n | 0 |
| planted | not_in_ledger | 1 (under 10) | 0.000 [0.00, 0.79] 0/1 small n | 1.000 [0.21, 1.00] 1/1 small n | 0.000 [0.00, 0.79] 0/1 small n | 0 |
| planted | po_missing_on_ledger | 1 (under 10) | 0.000 [0.00, 0.79] 0/1 small n | 1.000 [0.21, 1.00] 1/1 small n | 1.000 [0.21, 1.00] 1/1 small n | 0 |
| severity | severity 0 | 7 (under 10) | 1.000 [0.65, 1.00] 7/7 small n | 1.000 [0.65, 1.00] 7/7 small n | 0.429 [0.16, 0.75] 3/7 small n | 0 |
| severity | severity 1 | 11 | 0.636 [0.35, 0.85] 7/11 | 0.818 [0.52, 0.95] 9/11 | 0.364 [0.15, 0.65] 4/11 | 0 |
| severity | severity 2 | 14 | 1.000 [0.78, 1.00] 14/14 | 0.714 [0.45, 0.88] 10/14 | 0.286 [0.12, 0.55] 4/14 | 0 |
| severity | severity 3 | 10 | 0.700 [0.40, 0.89] 7/10 | 0.800 [0.49, 0.94] 8/10 | 0.300 [0.11, 0.60] 3/10 | 0 |
| template | template A | 7 (under 10) | 0.857 [0.49, 0.97] 6/7 small n | 1.000 [0.65, 1.00] 7/7 small n | 0.143 [0.03, 0.51] 1/7 small n | 0 |
| template | template B | 6 (under 10) | 0.833 [0.44, 0.97] 5/6 small n | 0.833 [0.44, 0.97] 5/6 small n | 0.500 [0.19, 0.81] 3/6 small n | 0 |
| template | template C | 7 (under 10) | 0.571 [0.25, 0.84] 4/7 small n | 0.429 [0.16, 0.75] 3/7 small n | 0.571 [0.25, 0.84] 4/7 small n | 0 |
| template | template D | 4 (under 10) | 1.000 [0.51, 1.00] 4/4 small n | 1.000 [0.51, 1.00] 4/4 small n | 0.000 [0.00, 0.49] 0/4 small n | 0 |
| template | template E | 7 (under 10) | 0.857 [0.49, 0.97] 6/7 small n | 0.714 [0.36, 0.92] 5/7 small n | 0.571 [0.25, 0.84] 4/7 small n | 0 |
| template | template F | 11 | 0.909 [0.62, 0.98] 10/11 | 0.909 [0.62, 0.98] 10/11 | 0.182 [0.05, 0.48] 2/11 | 0 |

## 8. Cap sweep
| cap | policy | human review rate | budget_exhausted | unsafe passes | accuracy non-abstained | mean cost USD |
|---|---|---|---|---|---|---|
| 0.012 | routed | 0.405 [0.27, 0.56] 17/42 | 13 | 0 | 0.966 [0.83, 0.99] 28/29 | 0.010489 |
| 0.012 | tier1_only | 0.405 [0.27, 0.56] 17/42 | 0 | 0 | 0.966 [0.83, 0.99] 28/29 | 0.010489 |
| 0.012 | tier2_only | 1.000 [0.92, 1.00] 42/42 | 42 | 0 | n/a (0) | 0.010000 |
| 0.012 | di_only | 0.595 [0.44, 0.73] 25/42 | 0 | 0 | 0.950 [0.76, 0.99] 19/20 | 0.010000 |
| 0.012 | routed_t90 | 0.405 [0.27, 0.56] 17/42 | 13 | 0 | 0.966 [0.83, 0.99] 28/29 | 0.010489 |
| 0.012 | routed_old_default | 0.905 [0.78, 0.96] 38/42 | 38 | 0 | 1.000 [0.51, 1.00] 4/4 small n | 0.010489 |
| 0.02 | routed | 0.405 [0.27, 0.56] 17/42 | 13 | 0 | 0.966 [0.83, 0.99] 28/29 | 0.010489 |
| 0.02 | tier1_only | 0.405 [0.27, 0.56] 17/42 | 0 | 0 | 0.966 [0.83, 0.99] 28/29 | 0.010489 |
| 0.02 | tier2_only | 1.000 [0.92, 1.00] 42/42 | 42 | 0 | n/a (0) | 0.010000 |
| 0.02 | di_only | 0.595 [0.44, 0.73] 25/42 | 0 | 0 | 0.950 [0.76, 0.99] 19/20 | 0.010000 |
| 0.02 | routed_t90 | 0.405 [0.27, 0.56] 17/42 | 13 | 0 | 0.966 [0.83, 0.99] 28/29 | 0.010489 |
| 0.02 | routed_old_default | 0.905 [0.78, 0.96] 38/42 | 38 | 0 | 1.000 [0.51, 1.00] 4/4 small n | 0.010489 |
| 0.036 | routed | 0.357 [0.23, 0.51] 15/42 | 7 | 0 | 0.968 [0.84, 0.99] 30/31 | 0.014488 |
| 0.036 | tier1_only | 0.405 [0.27, 0.56] 17/42 | 0 | 0 | 0.966 [0.83, 0.99] 28/29 | 0.010489 |
| 0.036 | tier2_only | 0.357 [0.23, 0.51] 15/42 | 0 | 0 | 0.968 [0.84, 0.99] 30/31 | 0.017901 |
| 0.036 | di_only | 0.595 [0.44, 0.73] 25/42 | 0 | 0 | 0.950 [0.76, 0.99] 19/20 | 0.010000 |
| 0.036 | routed_t90 | 0.357 [0.23, 0.51] 15/42 | 7 | 0 | 0.968 [0.84, 0.99] 30/31 | 0.015229 |
| 0.036 | routed_old_default | 0.357 [0.23, 0.51] 15/42 | 7 | 0 | 0.968 [0.84, 0.99] 30/31 | 0.015229 |
| 0.046 | routed | 0.333 [0.21, 0.48] 14/42 | 0 | 0 | 0.969 [0.84, 0.99] 31/32 | 0.017268 |
| 0.046 | tier1_only | 0.405 [0.27, 0.56] 17/42 | 0 | 0 | 0.966 [0.83, 0.99] 28/29 | 0.010489 |
| 0.046 | tier2_only | 0.357 [0.23, 0.51] 15/42 | 0 | 0 | 0.968 [0.84, 0.99] 30/31 | 0.017901 |
| 0.046 | di_only | 0.595 [0.44, 0.73] 25/42 | 0 | 0 | 0.950 [0.76, 0.99] 19/20 | 0.010000 |
| 0.046 | routed_t90 | 0.333 [0.21, 0.48] 14/42 | 0 | 0 | 0.969 [0.84, 0.99] 31/32 | 0.018010 |
| 0.046 | routed_old_default | 0.333 [0.21, 0.48] 14/42 | 0 | 0 | 0.969 [0.84, 0.99] 31/32 | 0.018010 |

## 9. Guard checks
Exact calls answer the very request that was recorded. Approx calls answer a different request, so they say less about live behaviour.

| call kind | replay | calls | min actual/est | mean | max |
|---|---|---|---|---|---|
| tier1 | exact | 840 | 0.978 | 0.979 | 0.982 |
| tier2 | approx | 144 | 0.905 | 0.927 | 0.994 |
| tier2 | exact | 243 | 0.903 | 0.907 | 0.912 |
| tier2_lines | approx | 4 | 0.894 | 0.896 | 0.899 |
| tier2_lines | exact | 38 | 0.889 | 0.894 | 0.898 |

Invariant violations: exact calls 0, approx calls 0. Replayed answers longer than the replayed request's output cap, turned into length failures: 6. Documents over cap with the guard on: 0. Routed with the guard off (blind), documents over cap: cap 0.012: 32, cap 0.02: 7, cap 0.036: 1, cap 0.046: 0.

## 10. tier2_lines repairs and pending duplicates
A repair is accepted only when every line amount and unit price it returned is a money token in the DI OCR text. Pending entries are documents that went to human review before the matcher, registered from their best-attempt fields. A hit on one sends the later document to human review.

| cap | policy | tier2_lines calls | accepted | rejected | failed validation | pending registered | not registered | pending duplicate hits | pending near duplicate hits |
|---|---|---|---|---|---|---|---|---|---|
| 0.012 | di_only | 0 | 0 | 0 | 0 | 22 | 0 | 0 | 0 |
| 0.012 | routed | 0 | 0 | 0 | 0 | 13 | 0 | 0 | 0 |
| 0.012 | routed_old_default | 0 | 0 | 0 | 0 | 38 | 0 | 0 | 0 |
| 0.012 | routed_t90 | 0 | 0 | 0 | 0 | 13 | 0 | 0 | 0 |
| 0.012 | tier1_only | 0 | 0 | 0 | 0 | 13 | 0 | 0 | 0 |
| 0.012 | tier2_only | 0 | 0 | 0 | 0 | 42 | 0 | 0 | 0 |
| 0.02 | di_only | 0 | 0 | 0 | 0 | 22 | 0 | 0 | 0 |
| 0.02 | routed | 0 | 0 | 0 | 0 | 13 | 0 | 0 | 0 |
| 0.02 | routed_old_default | 0 | 0 | 0 | 0 | 38 | 0 | 0 | 0 |
| 0.02 | routed_t90 | 0 | 0 | 0 | 0 | 13 | 0 | 0 | 0 |
| 0.02 | tier1_only | 0 | 0 | 0 | 0 | 13 | 0 | 0 | 0 |
| 0.02 | tier2_only | 0 | 0 | 0 | 0 | 42 | 0 | 0 | 0 |
| 0.036 | di_only | 0 | 0 | 0 | 0 | 22 | 0 | 0 | 0 |
| 0.036 | routed | 0 | 0 | 0 | 0 | 11 | 0 | 0 | 0 |
| 0.036 | routed_old_default | 0 | 0 | 0 | 0 | 11 | 0 | 0 | 0 |
| 0.036 | routed_t90 | 0 | 0 | 0 | 0 | 11 | 0 | 0 | 0 |
| 0.036 | tier1_only | 0 | 0 | 0 | 0 | 13 | 0 | 0 | 0 |
| 0.036 | tier2_only | 0 | 0 | 0 | 0 | 11 | 0 | 0 | 0 |
| 0.046 | di_only | 0 | 0 | 0 | 0 | 22 | 0 | 0 | 0 |
| 0.046 | routed | 7 | 1 (doc_0048) | 6 (doc_0004, doc_0006, doc_0025, doc_0068, doc_0077, doc_0088) | 0 | 10 | 0 | 0 | 0 |
| 0.046 | routed_old_default | 7 | 1 (doc_0048) | 6 (doc_0004, doc_0006, doc_0025, doc_0068, doc_0077, doc_0088) | 0 | 10 | 0 | 0 | 0 |
| 0.046 | routed_t90 | 7 | 1 (doc_0048) | 6 (doc_0004, doc_0006, doc_0025, doc_0068, doc_0077, doc_0088) | 0 | 10 | 0 | 0 | 0 |
| 0.046 | tier1_only | 0 | 0 | 0 | 0 | 13 | 0 | 0 | 0 |
| 0.046 | tier2_only | 0 | 0 | 0 | 0 | 11 | 0 | 0 | 0 |
| 0.05 | di_only | 0 | 0 | 0 | 0 | 22 | 0 | 0 | 0 |
| 0.05 | routed | 7 | 1 (doc_0048) | 6 (doc_0004, doc_0006, doc_0025, doc_0068, doc_0077, doc_0088) | 0 | 10 | 0 | 0 | 0 |
| 0.05 | routed_old_default | 7 | 1 (doc_0048) | 6 (doc_0004, doc_0006, doc_0025, doc_0068, doc_0077, doc_0088) | 0 | 10 | 0 | 0 | 0 |
| 0.05 | routed_t90 | 7 | 1 (doc_0048) | 6 (doc_0004, doc_0006, doc_0025, doc_0068, doc_0077, doc_0088) | 0 | 10 | 0 | 0 | 0 |
| 0.05 | tier1_only | 0 | 0 | 0 | 0 | 13 | 0 | 0 | 0 |
| 0.05 | tier2_only | 0 | 0 | 0 | 0 | 11 | 0 | 0 | 0 |

## 11. Tier and routed slices
All-fields-right rates for Tier 1, Tier 2 and DI on every document, and routed agreement at cap 0.05.

| slice | value | n | Tier 1 all fields right | Tier 2 all fields right | DI all fields right | routed agreement |
|---|---|---|---|---|---|---|
| severity | severity 0 | 7 (under 10) | 1.000 [0.65, 1.00] 7/7 small n | 1.000 [0.65, 1.00] 7/7 small n | 0.857 [0.49, 0.97] 6/7 small n | 1.000 [0.65, 1.00] 7/7 small n |
| severity | severity 1 | 11 | 0.636 [0.35, 0.85] 7/11 | 0.909 [0.62, 0.98] 10/11 | 0.455 [0.21, 0.72] 5/11 | 0.818 [0.52, 0.95] 9/11 |
| severity | severity 2 | 14 | 1.000 [0.78, 1.00] 14/14 | 1.000 [0.78, 1.00] 14/14 | 0.929 [0.69, 0.99] 13/14 | 0.714 [0.45, 0.88] 10/14 |
| severity | severity 3 | 10 | 0.700 [0.40, 0.89] 7/10 | 0.800 [0.49, 0.94] 8/10 | 0.500 [0.24, 0.76] 5/10 | 0.800 [0.49, 0.94] 8/10 |
| distractor | distractor | 16 | 0.625 [0.39, 0.82] 10/16 | 0.875 [0.64, 0.97] 14/16 | 0.500 [0.28, 0.72] 8/16 | 0.688 [0.44, 0.86] 11/16 |
| distractor | no distractor | 26 | 0.962 [0.81, 0.99] 25/26 | 0.962 [0.81, 0.99] 25/26 | 0.808 [0.62, 0.91] 21/26 | 0.885 [0.71, 0.96] 23/26 |
| template | template A | 7 (under 10) | 0.857 [0.49, 0.97] 6/7 small n | 1.000 [0.65, 1.00] 7/7 small n | 0.857 [0.49, 0.97] 6/7 small n | 1.000 [0.65, 1.00] 7/7 small n |
| template | template B | 6 (under 10) | 0.833 [0.44, 0.97] 5/6 small n | 1.000 [0.61, 1.00] 6/6 small n | 0.667 [0.30, 0.90] 4/6 small n | 0.833 [0.44, 0.97] 5/6 small n |
| template | template C | 7 (under 10) | 0.571 [0.25, 0.84] 4/7 small n | 0.571 [0.25, 0.84] 4/7 small n | 0.286 [0.08, 0.64] 2/7 small n | 0.429 [0.16, 0.75] 3/7 small n |
| template | template D | 4 (under 10) | 1.000 [0.51, 1.00] 4/4 small n | 1.000 [0.51, 1.00] 4/4 small n | 0.750 [0.30, 0.95] 3/4 small n | 1.000 [0.51, 1.00] 4/4 small n |
| template | template E | 7 (under 10) | 0.857 [0.49, 0.97] 6/7 small n | 1.000 [0.65, 1.00] 7/7 small n | 0.857 [0.49, 0.97] 6/7 small n | 0.714 [0.36, 0.92] 5/7 small n |
| template | template F | 11 | 0.909 [0.62, 0.98] 10/11 | 1.000 [0.74, 1.00] 11/11 | 0.727 [0.43, 0.90] 8/11 | 0.909 [0.62, 0.98] 10/11 |
