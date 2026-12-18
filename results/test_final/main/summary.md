# Evaluation: collection main, split test

Documents: 41 collected of 41 in the split. Main cap 0.05 USD. Cap sweep 0.012, 0.02, 0.036, 0.046. Collection commit 80414f3a23d6.
Rates show value [95 percent Wilson interval] k/n, marked small n when n is under 10.

## 1. Field accuracy
### tier1 (all documents)
| field | correct | precision | recall |
|---|---|---|---|
| vendor_name | 1.000 [0.91, 1.00] 41/41 | 1.000 [0.91, 1.00] 41/41 | 1.000 [0.91, 1.00] 41/41 |
| abn | 1.000 [0.91, 1.00] 41/41 | 1.000 [0.91, 1.00] 38/38 | 1.000 [0.91, 1.00] 38/38 |
| invoice_number | 1.000 [0.91, 1.00] 41/41 | 1.000 [0.91, 1.00] 41/41 | 1.000 [0.91, 1.00] 41/41 |
| invoice_date | 1.000 [0.91, 1.00] 41/41 | 1.000 [0.91, 1.00] 41/41 | 1.000 [0.91, 1.00] 41/41 |
| due_date | 1.000 [0.91, 1.00] 41/41 | 1.000 [0.91, 1.00] 41/41 | 1.000 [0.91, 1.00] 41/41 |
| currency | 1.000 [0.91, 1.00] 41/41 | 1.000 [0.91, 1.00] 41/41 | 1.000 [0.91, 1.00] 41/41 |
| subtotal | 1.000 [0.91, 1.00] 41/41 | 1.000 [0.91, 1.00] 41/41 | 1.000 [0.91, 1.00] 41/41 |
| gst | 1.000 [0.91, 1.00] 41/41 | 1.000 [0.91, 1.00] 41/41 | 1.000 [0.91, 1.00] 41/41 |
| total | 1.000 [0.91, 1.00] 41/41 | 1.000 [0.91, 1.00] 41/41 | 1.000 [0.91, 1.00] 41/41 |
| po_number | 1.000 [0.91, 1.00] 41/41 | 1.000 [0.86, 1.00] 24/24 | 1.000 [0.86, 1.00] 24/24 |
| overall | 1.000 [0.99, 1.00] 410/410 | 1.000 [0.99, 1.00] 390/390 | 1.000 [0.99, 1.00] 390/390 |
| line count, DI lines (Tier 1 does not extract lines) | 1.000 [0.91, 1.00] 41/41 | amounts 1.000 [0.98, 1.00] 192/192 | amounts 1.000 [0.98, 1.00] 192/192 |

### tier2 (all documents)
| field | correct | precision | recall |
|---|---|---|---|
| vendor_name | 1.000 [0.91, 1.00] 41/41 | 1.000 [0.91, 1.00] 41/41 | 1.000 [0.91, 1.00] 41/41 |
| abn | 1.000 [0.91, 1.00] 41/41 | 1.000 [0.91, 1.00] 38/38 | 1.000 [0.91, 1.00] 38/38 |
| invoice_number | 1.000 [0.91, 1.00] 41/41 | 1.000 [0.91, 1.00] 41/41 | 1.000 [0.91, 1.00] 41/41 |
| invoice_date | 1.000 [0.91, 1.00] 41/41 | 1.000 [0.91, 1.00] 41/41 | 1.000 [0.91, 1.00] 41/41 |
| due_date | 1.000 [0.91, 1.00] 41/41 | 1.000 [0.91, 1.00] 41/41 | 1.000 [0.91, 1.00] 41/41 |
| currency | 1.000 [0.91, 1.00] 41/41 | 1.000 [0.91, 1.00] 41/41 | 1.000 [0.91, 1.00] 41/41 |
| subtotal | 1.000 [0.91, 1.00] 41/41 | 1.000 [0.91, 1.00] 41/41 | 1.000 [0.91, 1.00] 41/41 |
| gst | 1.000 [0.91, 1.00] 41/41 | 1.000 [0.91, 1.00] 41/41 | 1.000 [0.91, 1.00] 41/41 |
| total | 1.000 [0.91, 1.00] 41/41 | 1.000 [0.91, 1.00] 41/41 | 1.000 [0.91, 1.00] 41/41 |
| po_number | 1.000 [0.91, 1.00] 41/41 | 1.000 [0.86, 1.00] 24/24 | 1.000 [0.86, 1.00] 24/24 |
| overall | 1.000 [0.99, 1.00] 410/410 | 1.000 [0.99, 1.00] 390/390 | 1.000 [0.99, 1.00] 390/390 |
| line count, Tier 2 lines when it returned them, else DI lines | 1.000 [0.91, 1.00] 41/41 | amounts 1.000 [0.98, 1.00] 192/192 | amounts 1.000 [0.98, 1.00] 192/192 |

### di (all documents)
| field | correct | precision | recall |
|---|---|---|---|
| vendor_name | 1.000 [0.91, 1.00] 41/41 | 1.000 [0.91, 1.00] 41/41 | 1.000 [0.91, 1.00] 41/41 |
| abn | 1.000 [0.91, 1.00] 41/41 | 1.000 [0.91, 1.00] 38/38 | 1.000 [0.91, 1.00] 38/38 |
| invoice_number | 1.000 [0.91, 1.00] 41/41 | 1.000 [0.91, 1.00] 41/41 | 1.000 [0.91, 1.00] 41/41 |
| invoice_date | 1.000 [0.91, 1.00] 41/41 | 1.000 [0.91, 1.00] 41/41 | 1.000 [0.91, 1.00] 41/41 |
| due_date | 1.000 [0.91, 1.00] 41/41 | 1.000 [0.91, 1.00] 41/41 | 1.000 [0.91, 1.00] 41/41 |
| currency | 1.000 [0.91, 1.00] 41/41 | 1.000 [0.91, 1.00] 41/41 | 1.000 [0.91, 1.00] 41/41 |
| subtotal | 1.000 [0.91, 1.00] 41/41 | 1.000 [0.91, 1.00] 41/41 | 1.000 [0.91, 1.00] 41/41 |
| gst | 1.000 [0.91, 1.00] 41/41 | 1.000 [0.91, 1.00] 41/41 | 1.000 [0.91, 1.00] 41/41 |
| total | 1.000 [0.91, 1.00] 41/41 | 1.000 [0.91, 1.00] 41/41 | 1.000 [0.91, 1.00] 41/41 |
| po_number | 1.000 [0.91, 1.00] 41/41 | 1.000 [0.86, 1.00] 24/24 | 1.000 [0.86, 1.00] 24/24 |
| overall | 1.000 [0.99, 1.00] 410/410 | 1.000 [0.99, 1.00] 390/390 | 1.000 [0.99, 1.00] 390/390 |
| line count, DI lines | 1.000 [0.91, 1.00] 41/41 | amounts 1.000 [0.98, 1.00] 192/192 | amounts 1.000 [0.98, 1.00] 192/192 |

### policy routed (accepted output)
| field | correct | precision | recall |
|---|---|---|---|
| vendor_name | 0.927 [0.81, 0.97] 38/41 | 1.000 [0.91, 1.00] 38/38 | 0.927 [0.81, 0.97] 38/41 |
| abn | 0.927 [0.81, 0.97] 38/41 | 1.000 [0.90, 1.00] 35/35 | 0.921 [0.79, 0.97] 35/38 |
| invoice_number | 0.927 [0.81, 0.97] 38/41 | 1.000 [0.91, 1.00] 38/38 | 0.927 [0.81, 0.97] 38/41 |
| invoice_date | 0.927 [0.81, 0.97] 38/41 | 1.000 [0.91, 1.00] 38/38 | 0.927 [0.81, 0.97] 38/41 |
| due_date | 0.927 [0.81, 0.97] 38/41 | 1.000 [0.91, 1.00] 38/38 | 0.927 [0.81, 0.97] 38/41 |
| currency | 0.927 [0.81, 0.97] 38/41 | 1.000 [0.91, 1.00] 38/38 | 0.927 [0.81, 0.97] 38/41 |
| subtotal | 0.927 [0.81, 0.97] 38/41 | 1.000 [0.91, 1.00] 38/38 | 0.927 [0.81, 0.97] 38/41 |
| gst | 0.927 [0.81, 0.97] 38/41 | 1.000 [0.91, 1.00] 38/38 | 0.927 [0.81, 0.97] 38/41 |
| total | 0.927 [0.81, 0.97] 38/41 | 1.000 [0.91, 1.00] 38/38 | 0.927 [0.81, 0.97] 38/41 |
| po_number | 0.951 [0.84, 0.99] 39/41 | 1.000 [0.85, 1.00] 22/22 | 0.917 [0.74, 0.98] 22/24 |
| overall | 0.929 [0.90, 0.95] 381/410 | 1.000 [0.99, 1.00] 361/361 | 0.926 [0.90, 0.95] 361/390 |
| line count, accepted lines: DI lines unless a tier2_lines repair was accepted | 0.927 [0.81, 0.97] 38/41 | amounts 1.000 [0.98, 1.00] 178/178 | amounts 0.927 [0.88, 0.96] 178/192 |

### policy tier1_only (accepted output)
| field | correct | precision | recall |
|---|---|---|---|
| vendor_name | 0.927 [0.81, 0.97] 38/41 | 1.000 [0.91, 1.00] 38/38 | 0.927 [0.81, 0.97] 38/41 |
| abn | 0.927 [0.81, 0.97] 38/41 | 1.000 [0.90, 1.00] 35/35 | 0.921 [0.79, 0.97] 35/38 |
| invoice_number | 0.927 [0.81, 0.97] 38/41 | 1.000 [0.91, 1.00] 38/38 | 0.927 [0.81, 0.97] 38/41 |
| invoice_date | 0.927 [0.81, 0.97] 38/41 | 1.000 [0.91, 1.00] 38/38 | 0.927 [0.81, 0.97] 38/41 |
| due_date | 0.927 [0.81, 0.97] 38/41 | 1.000 [0.91, 1.00] 38/38 | 0.927 [0.81, 0.97] 38/41 |
| currency | 0.927 [0.81, 0.97] 38/41 | 1.000 [0.91, 1.00] 38/38 | 0.927 [0.81, 0.97] 38/41 |
| subtotal | 0.927 [0.81, 0.97] 38/41 | 1.000 [0.91, 1.00] 38/38 | 0.927 [0.81, 0.97] 38/41 |
| gst | 0.927 [0.81, 0.97] 38/41 | 1.000 [0.91, 1.00] 38/38 | 0.927 [0.81, 0.97] 38/41 |
| total | 0.927 [0.81, 0.97] 38/41 | 1.000 [0.91, 1.00] 38/38 | 0.927 [0.81, 0.97] 38/41 |
| po_number | 0.951 [0.84, 0.99] 39/41 | 1.000 [0.85, 1.00] 22/22 | 0.917 [0.74, 0.98] 22/24 |
| overall | 0.929 [0.90, 0.95] 381/410 | 1.000 [0.99, 1.00] 361/361 | 0.926 [0.90, 0.95] 361/390 |
| line count, accepted lines: DI lines unless a tier2_lines repair was accepted | 0.927 [0.81, 0.97] 38/41 | amounts 1.000 [0.98, 1.00] 178/178 | amounts 0.927 [0.88, 0.96] 178/192 |

### policy tier2_only (accepted output)
| field | correct | precision | recall |
|---|---|---|---|
| vendor_name | 0.927 [0.81, 0.97] 38/41 | 1.000 [0.91, 1.00] 38/38 | 0.927 [0.81, 0.97] 38/41 |
| abn | 0.927 [0.81, 0.97] 38/41 | 1.000 [0.90, 1.00] 35/35 | 0.921 [0.79, 0.97] 35/38 |
| invoice_number | 0.927 [0.81, 0.97] 38/41 | 1.000 [0.91, 1.00] 38/38 | 0.927 [0.81, 0.97] 38/41 |
| invoice_date | 0.927 [0.81, 0.97] 38/41 | 1.000 [0.91, 1.00] 38/38 | 0.927 [0.81, 0.97] 38/41 |
| due_date | 0.927 [0.81, 0.97] 38/41 | 1.000 [0.91, 1.00] 38/38 | 0.927 [0.81, 0.97] 38/41 |
| currency | 0.927 [0.81, 0.97] 38/41 | 1.000 [0.91, 1.00] 38/38 | 0.927 [0.81, 0.97] 38/41 |
| subtotal | 0.927 [0.81, 0.97] 38/41 | 1.000 [0.91, 1.00] 38/38 | 0.927 [0.81, 0.97] 38/41 |
| gst | 0.927 [0.81, 0.97] 38/41 | 1.000 [0.91, 1.00] 38/38 | 0.927 [0.81, 0.97] 38/41 |
| total | 0.927 [0.81, 0.97] 38/41 | 1.000 [0.91, 1.00] 38/38 | 0.927 [0.81, 0.97] 38/41 |
| po_number | 0.951 [0.84, 0.99] 39/41 | 1.000 [0.85, 1.00] 22/22 | 0.917 [0.74, 0.98] 22/24 |
| overall | 0.929 [0.90, 0.95] 381/410 | 1.000 [0.99, 1.00] 361/361 | 0.926 [0.90, 0.95] 361/390 |
| line count, accepted lines: DI lines unless a tier2_lines repair was accepted | 0.927 [0.81, 0.97] 38/41 | amounts 1.000 [0.98, 1.00] 178/178 | amounts 0.927 [0.88, 0.96] 178/192 |

### policy di_only (accepted output)
| field | correct | precision | recall |
|---|---|---|---|
| vendor_name | 0.878 [0.74, 0.95] 36/41 | 1.000 [0.90, 1.00] 36/36 | 0.878 [0.74, 0.95] 36/41 |
| abn | 0.878 [0.74, 0.95] 36/41 | 1.000 [0.90, 1.00] 33/33 | 0.868 [0.73, 0.94] 33/38 |
| invoice_number | 0.878 [0.74, 0.95] 36/41 | 1.000 [0.90, 1.00] 36/36 | 0.878 [0.74, 0.95] 36/41 |
| invoice_date | 0.878 [0.74, 0.95] 36/41 | 1.000 [0.90, 1.00] 36/36 | 0.878 [0.74, 0.95] 36/41 |
| due_date | 0.878 [0.74, 0.95] 36/41 | 1.000 [0.90, 1.00] 36/36 | 0.878 [0.74, 0.95] 36/41 |
| currency | 0.878 [0.74, 0.95] 36/41 | 1.000 [0.90, 1.00] 36/36 | 0.878 [0.74, 0.95] 36/41 |
| subtotal | 0.878 [0.74, 0.95] 36/41 | 1.000 [0.90, 1.00] 36/36 | 0.878 [0.74, 0.95] 36/41 |
| gst | 0.878 [0.74, 0.95] 36/41 | 1.000 [0.90, 1.00] 36/36 | 0.878 [0.74, 0.95] 36/41 |
| total | 0.878 [0.74, 0.95] 36/41 | 1.000 [0.90, 1.00] 36/36 | 0.878 [0.74, 0.95] 36/41 |
| po_number | 0.951 [0.84, 0.99] 39/41 | 1.000 [0.85, 1.00] 22/22 | 0.917 [0.74, 0.98] 22/24 |
| overall | 0.885 [0.85, 0.91] 363/410 | 1.000 [0.99, 1.00] 343/343 | 0.879 [0.84, 0.91] 343/390 |
| line count, accepted lines: DI lines unless a tier2_lines repair was accepted | 0.878 [0.74, 0.95] 36/41 | amounts 1.000 [0.98, 1.00] 169/169 | amounts 0.880 [0.83, 0.92] 169/192 |

### policy routed_t90 (accepted output)
| field | correct | precision | recall |
|---|---|---|---|
| vendor_name | 0.927 [0.81, 0.97] 38/41 | 1.000 [0.91, 1.00] 38/38 | 0.927 [0.81, 0.97] 38/41 |
| abn | 0.927 [0.81, 0.97] 38/41 | 1.000 [0.90, 1.00] 35/35 | 0.921 [0.79, 0.97] 35/38 |
| invoice_number | 0.927 [0.81, 0.97] 38/41 | 1.000 [0.91, 1.00] 38/38 | 0.927 [0.81, 0.97] 38/41 |
| invoice_date | 0.927 [0.81, 0.97] 38/41 | 1.000 [0.91, 1.00] 38/38 | 0.927 [0.81, 0.97] 38/41 |
| due_date | 0.927 [0.81, 0.97] 38/41 | 1.000 [0.91, 1.00] 38/38 | 0.927 [0.81, 0.97] 38/41 |
| currency | 0.927 [0.81, 0.97] 38/41 | 1.000 [0.91, 1.00] 38/38 | 0.927 [0.81, 0.97] 38/41 |
| subtotal | 0.927 [0.81, 0.97] 38/41 | 1.000 [0.91, 1.00] 38/38 | 0.927 [0.81, 0.97] 38/41 |
| gst | 0.927 [0.81, 0.97] 38/41 | 1.000 [0.91, 1.00] 38/38 | 0.927 [0.81, 0.97] 38/41 |
| total | 0.927 [0.81, 0.97] 38/41 | 1.000 [0.91, 1.00] 38/38 | 0.927 [0.81, 0.97] 38/41 |
| po_number | 0.951 [0.84, 0.99] 39/41 | 1.000 [0.85, 1.00] 22/22 | 0.917 [0.74, 0.98] 22/24 |
| overall | 0.929 [0.90, 0.95] 381/410 | 1.000 [0.99, 1.00] 361/361 | 0.926 [0.90, 0.95] 361/390 |
| line count, accepted lines: DI lines unless a tier2_lines repair was accepted | 0.927 [0.81, 0.97] 38/41 | amounts 1.000 [0.98, 1.00] 178/178 | amounts 0.927 [0.88, 0.96] 178/192 |

### policy routed_old_default (accepted output)
| field | correct | precision | recall |
|---|---|---|---|
| vendor_name | 0.927 [0.81, 0.97] 38/41 | 1.000 [0.91, 1.00] 38/38 | 0.927 [0.81, 0.97] 38/41 |
| abn | 0.927 [0.81, 0.97] 38/41 | 1.000 [0.90, 1.00] 35/35 | 0.921 [0.79, 0.97] 35/38 |
| invoice_number | 0.927 [0.81, 0.97] 38/41 | 1.000 [0.91, 1.00] 38/38 | 0.927 [0.81, 0.97] 38/41 |
| invoice_date | 0.927 [0.81, 0.97] 38/41 | 1.000 [0.91, 1.00] 38/38 | 0.927 [0.81, 0.97] 38/41 |
| due_date | 0.927 [0.81, 0.97] 38/41 | 1.000 [0.91, 1.00] 38/38 | 0.927 [0.81, 0.97] 38/41 |
| currency | 0.927 [0.81, 0.97] 38/41 | 1.000 [0.91, 1.00] 38/38 | 0.927 [0.81, 0.97] 38/41 |
| subtotal | 0.927 [0.81, 0.97] 38/41 | 1.000 [0.91, 1.00] 38/38 | 0.927 [0.81, 0.97] 38/41 |
| gst | 0.927 [0.81, 0.97] 38/41 | 1.000 [0.91, 1.00] 38/38 | 0.927 [0.81, 0.97] 38/41 |
| total | 0.927 [0.81, 0.97] 38/41 | 1.000 [0.91, 1.00] 38/38 | 0.927 [0.81, 0.97] 38/41 |
| po_number | 0.951 [0.84, 0.99] 39/41 | 1.000 [0.85, 1.00] 22/22 | 0.917 [0.74, 0.98] 22/24 |
| overall | 0.929 [0.90, 0.95] 381/410 | 1.000 [0.99, 1.00] 361/361 | 0.926 [0.90, 0.95] 361/390 |
| line count, accepted lines: DI lines unless a tier2_lines repair was accepted | 0.927 [0.81, 0.97] 38/41 | amounts 1.000 [0.98, 1.00] 178/178 | amounts 0.927 [0.88, 0.96] 178/192 |

## 2. Tier 2 rescue
Definition: a tier is right on a document when all 10 header fields are correct.

| documents | rescue | harm | both right | both wrong | n |
|---|---|---|---|---|---|
| all with both tiers | 0 | 0 | 41 | 0 | 41 |
| default config escalated | 0 | 0 | 27 | 0 | 27 |

Tier 1 wrong with lowest critical DI confidence at or above 0.7: 0 documents, 0 field errors. Tier 1 wrong and not escalated by the default config (errors the router misses): 0.

## 3. Decisions at cap 0.05
| policy | agreement | accuracy non-abstained | human review rate | unsafe passes | false flags | false reviews (abstained) | abstained extraction | abstained budget | F1 mismatch | F1 not match |
|---|---|---|---|---|---|---|---|---|---|---|
| routed | 1.000 [0.91, 1.00] 41/41 | 1.000 [0.91, 1.00] 38/38 | 0.293 [0.18, 0.44] 12/41 | 0 | 0 | 0 (0) | 3 | 0 | 1.000 | 1.000 |
| tier1_only | 1.000 [0.91, 1.00] 41/41 | 1.000 [0.91, 1.00] 38/38 | 0.293 [0.18, 0.44] 12/41 | 0 | 0 | 0 (0) | 3 | 0 | 1.000 | 1.000 |
| tier2_only | 1.000 [0.91, 1.00] 41/41 | 1.000 [0.91, 1.00] 38/38 | 0.293 [0.18, 0.44] 12/41 | 0 | 0 | 0 (0) | 3 | 0 | 1.000 | 1.000 |
| di_only | 0.976 [0.87, 1.00] 40/41 | 1.000 [0.90, 1.00] 36/36 | 0.317 [0.20, 0.47] 13/41 | 0 | 0 | 1 (1) | 5 | 0 | 1.000 | 0.978 |
| routed_t90 | 1.000 [0.91, 1.00] 41/41 | 1.000 [0.91, 1.00] 38/38 | 0.293 [0.18, 0.44] 12/41 | 0 | 0 | 0 (0) | 3 | 0 | 1.000 | 1.000 |
| routed_old_default | 1.000 [0.91, 1.00] 41/41 | 1.000 [0.91, 1.00] 38/38 | 0.293 [0.18, 0.44] 12/41 | 0 | 0 | 0 (0) | 3 | 0 | 1.000 | 1.000 |

- Confusion routed, rows expected, columns got: match: match 19, mismatch 0, human_review 0, none 0; mismatch: match 0, mismatch 10, human_review 0, none 0; human_review: match 0, mismatch 0, human_review 12, none 0
- Confusion tier1_only, rows expected, columns got: match: match 19, mismatch 0, human_review 0, none 0; mismatch: match 0, mismatch 10, human_review 0, none 0; human_review: match 0, mismatch 0, human_review 12, none 0
- Confusion tier2_only, rows expected, columns got: match: match 19, mismatch 0, human_review 0, none 0; mismatch: match 0, mismatch 10, human_review 0, none 0; human_review: match 0, mismatch 0, human_review 12, none 0
- Confusion di_only, rows expected, columns got: match: match 18, mismatch 0, human_review 1, none 0; mismatch: match 0, mismatch 10, human_review 0, none 0; human_review: match 0, mismatch 0, human_review 12, none 0
- Confusion routed_t90, rows expected, columns got: match: match 19, mismatch 0, human_review 0, none 0; mismatch: match 0, mismatch 10, human_review 0, none 0; human_review: match 0, mismatch 0, human_review 12, none 0
- Confusion routed_old_default, rows expected, columns got: match: match 19, mismatch 0, human_review 0, none 0; mismatch: match 0, mismatch 10, human_review 0, none 0; human_review: match 0, mismatch 0, human_review 12, none 0

## 4. Reason codes, routed at cap 0.05
| code | expected | detected | missed | abstained | false positive | detection |
|---|---|---|---|---|---|---|
| amount_mismatch | 2 | 2 | 0 | 0 | 0 | 1.000 [0.34, 1.00] 2/2 small n |
| gst_mismatch | 2 | 2 | 0 | 0 | 0 | 1.000 [0.34, 1.00] 2/2 small n |
| abn_mismatch | 1 | 1 | 0 | 0 | 0 | 1.000 [0.21, 1.00] 1/1 small n |
| currency_mismatch | 1 | 1 | 0 | 0 | 0 | 1.000 [0.21, 1.00] 1/1 small n |
| po_mismatch | 3 | 3 | 0 | 0 | 0 | 1.000 [0.44, 1.00] 3/3 small n |
| date_drift | 2 | 2 | 0 | 0 | 0 | 1.000 [0.34, 1.00] 2/2 small n |
| date_swap | 1 | 1 | 0 | 0 | 0 | 1.000 [0.21, 1.00] 1/1 small n |
| duplicate | 1 | 1 | 0 | 0 | 0 | 1.000 [0.21, 1.00] 1/1 small n |
| near_duplicate | 1 | 1 | 0 | 0 | 0 | 1.000 [0.21, 1.00] 1/1 small n |
| unknown_vendor | 1 | 1 | 0 | 0 | 0 | 1.000 [0.21, 1.00] 1/1 small n |
| vendor_borderline | 1 | 1 | 0 | 0 | 0 | 1.000 [0.21, 1.00] 1/1 small n |
| not_in_ledger | 1 | 1 | 0 | 0 | 0 | 1.000 [0.21, 1.00] 1/1 small n |
| invoice_number_variant | 1 | 1 | 0 | 0 | 0 | 1.000 [0.21, 1.00] 1/1 small n |
| cancelled_in_ledger | 1 | 1 | 0 | 0 | 0 | 1.000 [0.21, 1.00] 1/1 small n |
| internal_check_failed | 3 | 3 | 0 | 0 | 0 | 1.000 [0.44, 1.00] 3/3 small n |
| low_confidence (runtime only) | 0 | 0 | 0 | 0 | 0 | n/a (0) |
| missing_required_field (runtime only) | 0 | 0 | 0 | 0 | 0 | n/a (0) |
| budget_exhausted (runtime only) | 0 | 0 | 0 | 0 | 0 | n/a (0) |

Abstained means the document went to human review before the matcher ran. It is not counted as a miss. Every policy is in summary.json.

## 5. Cost and speed at cap 0.05
| policy | mean cost USD | without DI page | mean tokens | latency p50 s | latency p95 s | approx replay calls |
|---|---|---|---|---|---|---|
| routed | 0.012226 | 0.002226 | 1930 | 10.0 | 21.4 | 3 of 52 |
| tier1_only | 0.010481 | 0.000481 | 1263 | 9.9 | 13.0 | 0 of 41 |
| tier2_only | 0.016022 | 0.006022 | 2446 | 15.1 | 19.4 | 41 of 41 |
| di_only | 0.010000 | 0.000000 | 0 | 7.2 | 10.5 | 0 of 0 |
| routed_t90 | 0.014543 | 0.004543 | 2887 | 16.2 | 21.4 | 0 of 68 |
| routed_old_default | 0.014543 | 0.004543 | 2887 | 16.2 | 21.4 | 0 of 68 |

Latency sums the recorded call latencies along each document's path. Cached DI results count near 0 s.

## 6. DI confidence calibration
| field | bin | n | DI value correct | Tier 1 correct |
|---|---|---|---|---|
| vendor_name | under 0.70 | 6 | 1.000 [0.61, 1.00] 6/6 small n | 1.000 [0.61, 1.00] 6/6 small n |
| vendor_name | 0.70 to 0.80 | 7 | 1.000 [0.65, 1.00] 7/7 small n | 1.000 [0.65, 1.00] 7/7 small n |
| vendor_name | 0.80 to 0.90 | 9 | 1.000 [0.70, 1.00] 9/9 small n | 1.000 [0.70, 1.00] 9/9 small n |
| vendor_name | 0.90 to 0.95 | 19 | 1.000 [0.83, 1.00] 19/19 | 1.000 [0.83, 1.00] 19/19 |
| abn | under 0.70 | 3 | 1.000 [0.44, 1.00] 3/3 small n | 1.000 [0.44, 1.00] 3/3 small n |
| abn | 0.80 to 0.90 | 5 | 1.000 [0.57, 1.00] 5/5 small n | 1.000 [0.57, 1.00] 5/5 small n |
| abn | 0.90 to 0.95 | 22 | 1.000 [0.85, 1.00] 22/22 | 1.000 [0.85, 1.00] 22/22 |
| abn | 0.95 and above | 11 | 1.000 [0.74, 1.00] 11/11 | 1.000 [0.74, 1.00] 11/11 |
| invoice_number | 0.95 and above | 41 | 1.000 [0.91, 1.00] 41/41 | 1.000 [0.91, 1.00] 41/41 |
| invoice_date | 0.90 to 0.95 | 16 | 1.000 [0.81, 1.00] 16/16 | 1.000 [0.81, 1.00] 16/16 |
| invoice_date | 0.95 and above | 25 | 1.000 [0.87, 1.00] 25/25 | 1.000 [0.87, 1.00] 25/25 |
| gst | under 0.70 | 3 | 1.000 [0.44, 1.00] 3/3 small n | 1.000 [0.44, 1.00] 3/3 small n |
| gst | 0.95 and above | 38 | 1.000 [0.91, 1.00] 38/38 | 1.000 [0.91, 1.00] 38/38 |
| total | under 0.70 | 2 | 1.000 [0.34, 1.00] 2/2 small n | 1.000 [0.34, 1.00] 2/2 small n |
| total | 0.95 and above | 39 | 1.000 [0.91, 1.00] 39/39 | 1.000 [0.91, 1.00] 39/39 |

## 7. Slices, routed at cap 0.05
| slice | value | n | Tier 1 all fields right | routed agreement | human review rate | unsafe passes |
|---|---|---|---|---|---|---|
| currency | AUD | 38 | 1.000 [0.91, 1.00] 38/38 | 1.000 [0.91, 1.00] 38/38 | 0.316 [0.19, 0.47] 12/38 | 0 |
| currency | foreign | 3 (under 10) | 1.000 [0.44, 1.00] 3/3 small n | 1.000 [0.44, 1.00] 3/3 small n | 0.000 [0.00, 0.56] 0/3 small n | 0 |
| degraded | clean | 39 | 1.000 [0.91, 1.00] 39/39 | 1.000 [0.91, 1.00] 39/39 | 0.282 [0.17, 0.44] 11/39 | 0 |
| degraded | degraded scan | 2 (under 10) | 1.000 [0.34, 1.00] 2/2 small n | 1.000 [0.34, 1.00] 2/2 small n | 0.500 [0.09, 0.91] 1/2 small n | 0 |
| planted | abn_other | 1 (under 10) | 1.000 [0.21, 1.00] 1/1 small n | 1.000 [0.21, 1.00] 1/1 small n | 0.000 [0.00, 0.79] 0/1 small n | 0 |
| planted | amount_minus_101c | 1 (under 10) | 1.000 [0.21, 1.00] 1/1 small n | 1.000 [0.21, 1.00] 1/1 small n | 0.000 [0.00, 0.79] 0/1 small n | 0 |
| planted | amount_minus_2c | 1 (under 10) | 1.000 [0.21, 1.00] 1/1 small n | 1.000 [0.21, 1.00] 1/1 small n | 1.000 [0.21, 1.00] 1/1 small n | 0 |
| planted | cancelled | 1 (under 10) | 1.000 [0.21, 1.00] 1/1 small n | 1.000 [0.21, 1.00] 1/1 small n | 0.000 [0.00, 0.79] 0/1 small n | 0 |
| planted | clean | 16 | 1.000 [0.81, 1.00] 16/16 | 1.000 [0.81, 1.00] 16/16 | 0.000 [0.00, 0.19] 0/16 | 0 |
| planted | currency_gbp_vs_aud | 1 (under 10) | 1.000 [0.21, 1.00] 1/1 small n | 1.000 [0.21, 1.00] 1/1 small n | 0.000 [0.00, 0.79] 0/1 small n | 0 |
| planted | date_drift_minus | 2 (under 10) | 1.000 [0.34, 1.00] 2/2 small n | 1.000 [0.34, 1.00] 2/2 small n | 0.500 [0.09, 0.91] 1/2 small n | 0 |
| planted | date_swap | 1 (under 10) | 1.000 [0.21, 1.00] 1/1 small n | 1.000 [0.21, 1.00] 1/1 small n | 1.000 [0.21, 1.00] 1/1 small n | 0 |
| planted | duplicate | 1 (under 10) | 1.000 [0.21, 1.00] 1/1 small n | 1.000 [0.21, 1.00] 1/1 small n | 0.000 [0.00, 0.79] 0/1 small n | 0 |
| planted | gst_minus_100c | 1 (under 10) | 1.000 [0.21, 1.00] 1/1 small n | 1.000 [0.21, 1.00] 1/1 small n | 1.000 [0.21, 1.00] 1/1 small n | 0 |
| planted | gst_minus_1c | 1 (under 10) | 1.000 [0.21, 1.00] 1/1 small n | 1.000 [0.21, 1.00] 1/1 small n | 0.000 [0.00, 0.79] 0/1 small n | 0 |
| planted | gst_plus_101c | 1 (under 10) | 1.000 [0.21, 1.00] 1/1 small n | 1.000 [0.21, 1.00] 1/1 small n | 0.000 [0.00, 0.79] 0/1 small n | 0 |
| planted | ic1_total_off | 1 (under 10) | 1.000 [0.21, 1.00] 1/1 small n | 1.000 [0.21, 1.00] 1/1 small n | 1.000 [0.21, 1.00] 1/1 small n | 0 |
| planted | ic1_total_off_2c | 1 (under 10) | 1.000 [0.21, 1.00] 1/1 small n | 1.000 [0.21, 1.00] 1/1 small n | 1.000 [0.21, 1.00] 1/1 small n | 0 |
| planted | ic2_gst_rate | 1 (under 10) | 1.000 [0.21, 1.00] 1/1 small n | 1.000 [0.21, 1.00] 1/1 small n | 1.000 [0.21, 1.00] 1/1 small n | 0 |
| planted | inv_no_variant_drop | 1 (under 10) | 1.000 [0.21, 1.00] 1/1 small n | 1.000 [0.21, 1.00] 1/1 small n | 1.000 [0.21, 1.00] 1/1 small n | 0 |
| planted | near_dup_3_days | 1 (under 10) | 1.000 [0.21, 1.00] 1/1 small n | 1.000 [0.21, 1.00] 1/1 small n | 1.000 [0.21, 1.00] 1/1 small n | 0 |
| planted | near_dup_8_days | 1 (under 10) | 1.000 [0.21, 1.00] 1/1 small n | 1.000 [0.21, 1.00] 1/1 small n | 0.000 [0.00, 0.79] 0/1 small n | 0 |
| planted | not_in_ledger | 1 (under 10) | 1.000 [0.21, 1.00] 1/1 small n | 1.000 [0.21, 1.00] 1/1 small n | 0.000 [0.00, 0.79] 0/1 small n | 0 |
| planted | po_different | 1 (under 10) | 1.000 [0.21, 1.00] 1/1 small n | 1.000 [0.21, 1.00] 1/1 small n | 0.000 [0.00, 0.79] 0/1 small n | 0 |
| planted | po_missing_on_invoice | 1 (under 10) | 1.000 [0.21, 1.00] 1/1 small n | 1.000 [0.21, 1.00] 1/1 small n | 1.000 [0.21, 1.00] 1/1 small n | 0 |
| planted | po_missing_on_ledger | 1 (under 10) | 1.000 [0.21, 1.00] 1/1 small n | 1.000 [0.21, 1.00] 1/1 small n | 1.000 [0.21, 1.00] 1/1 small n | 0 |
| planted | unknown_vendor | 1 (under 10) | 1.000 [0.21, 1.00] 1/1 small n | 1.000 [0.21, 1.00] 1/1 small n | 0.000 [0.00, 0.79] 0/1 small n | 0 |
| planted | vendor_borderline | 1 (under 10) | 1.000 [0.21, 1.00] 1/1 small n | 1.000 [0.21, 1.00] 1/1 small n | 1.000 [0.21, 1.00] 1/1 small n | 0 |
| planted | vendor_variant_ok_usd | 1 (under 10) | 1.000 [0.21, 1.00] 1/1 small n | 1.000 [0.21, 1.00] 1/1 small n | 0.000 [0.00, 0.79] 0/1 small n | 0 |
| template | template A | 9 (under 10) | 1.000 [0.70, 1.00] 9/9 small n | 1.000 [0.70, 1.00] 9/9 small n | 0.222 [0.06, 0.55] 2/9 small n | 0 |
| template | template B | 13 | 1.000 [0.77, 1.00] 13/13 | 1.000 [0.77, 1.00] 13/13 | 0.462 [0.23, 0.71] 6/13 | 0 |
| template | template C | 11 | 1.000 [0.74, 1.00] 11/11 | 1.000 [0.74, 1.00] 11/11 | 0.364 [0.15, 0.65] 4/11 | 0 |
| template | template D | 8 (under 10) | 1.000 [0.68, 1.00] 8/8 small n | 1.000 [0.68, 1.00] 8/8 small n | 0.000 [0.00, 0.32] 0/8 small n | 0 |

## 8. Cap sweep
| cap | policy | human review rate | budget_exhausted | unsafe passes | accuracy non-abstained | mean cost USD |
|---|---|---|---|---|---|---|
| 0.012 | routed | 0.293 [0.18, 0.44] 12/41 | 3 | 0 | 1.000 [0.91, 1.00] 38/38 | 0.010481 |
| 0.012 | tier1_only | 0.293 [0.18, 0.44] 12/41 | 0 | 0 | 1.000 [0.91, 1.00] 38/38 | 0.010481 |
| 0.012 | tier2_only | 1.000 [0.91, 1.00] 41/41 | 41 | 0 | n/a (0) | 0.010000 |
| 0.012 | di_only | 0.317 [0.20, 0.47] 13/41 | 0 | 0 | 1.000 [0.90, 1.00] 36/36 | 0.010000 |
| 0.012 | routed_t90 | 0.293 [0.18, 0.44] 12/41 | 3 | 0 | 1.000 [0.91, 1.00] 38/38 | 0.010481 |
| 0.012 | routed_old_default | 0.732 [0.58, 0.84] 30/41 | 27 | 0 | 1.000 [0.78, 1.00] 14/14 | 0.010481 |
| 0.02 | routed | 0.293 [0.18, 0.44] 12/41 | 3 | 0 | 1.000 [0.91, 1.00] 38/38 | 0.010481 |
| 0.02 | tier1_only | 0.293 [0.18, 0.44] 12/41 | 0 | 0 | 1.000 [0.91, 1.00] 38/38 | 0.010481 |
| 0.02 | tier2_only | 1.000 [0.91, 1.00] 41/41 | 41 | 0 | n/a (0) | 0.010000 |
| 0.02 | di_only | 0.317 [0.20, 0.47] 13/41 | 0 | 0 | 1.000 [0.90, 1.00] 36/36 | 0.010000 |
| 0.02 | routed_t90 | 0.293 [0.18, 0.44] 12/41 | 3 | 0 | 1.000 [0.91, 1.00] 38/38 | 0.010481 |
| 0.02 | routed_old_default | 0.732 [0.58, 0.84] 30/41 | 27 | 0 | 1.000 [0.78, 1.00] 14/14 | 0.010481 |
| 0.036 | routed | 0.293 [0.18, 0.44] 12/41 | 0 | 0 | 1.000 [0.91, 1.00] 38/38 | 0.012226 |
| 0.036 | tier1_only | 0.293 [0.18, 0.44] 12/41 | 0 | 0 | 1.000 [0.91, 1.00] 38/38 | 0.010481 |
| 0.036 | tier2_only | 0.293 [0.18, 0.44] 12/41 | 0 | 0 | 1.000 [0.91, 1.00] 38/38 | 0.016022 |
| 0.036 | di_only | 0.317 [0.20, 0.47] 13/41 | 0 | 0 | 1.000 [0.90, 1.00] 36/36 | 0.010000 |
| 0.036 | routed_t90 | 0.293 [0.18, 0.44] 12/41 | 0 | 0 | 1.000 [0.91, 1.00] 38/38 | 0.014543 |
| 0.036 | routed_old_default | 0.293 [0.18, 0.44] 12/41 | 0 | 0 | 1.000 [0.91, 1.00] 38/38 | 0.014543 |
| 0.046 | routed | 0.293 [0.18, 0.44] 12/41 | 0 | 0 | 1.000 [0.91, 1.00] 38/38 | 0.012226 |
| 0.046 | tier1_only | 0.293 [0.18, 0.44] 12/41 | 0 | 0 | 1.000 [0.91, 1.00] 38/38 | 0.010481 |
| 0.046 | tier2_only | 0.293 [0.18, 0.44] 12/41 | 0 | 0 | 1.000 [0.91, 1.00] 38/38 | 0.016022 |
| 0.046 | di_only | 0.317 [0.20, 0.47] 13/41 | 0 | 0 | 1.000 [0.90, 1.00] 36/36 | 0.010000 |
| 0.046 | routed_t90 | 0.293 [0.18, 0.44] 12/41 | 0 | 0 | 1.000 [0.91, 1.00] 38/38 | 0.014543 |
| 0.046 | routed_old_default | 0.293 [0.18, 0.44] 12/41 | 0 | 0 | 1.000 [0.91, 1.00] 38/38 | 0.014543 |

## 9. Guard checks
Exact calls answer the very request that was recorded. Approx calls answer a different request, so they say less about live behaviour.

| call kind | replay | calls | min actual/est | mean | max |
|---|---|---|---|---|---|
| tier1 | exact | 820 | 0.977 | 0.979 | 0.980 |
| tier2 | approx | 132 | 0.900 | 0.916 | 0.924 |
| tier2 | exact | 186 | 0.903 | 0.906 | 0.909 |

Invariant violations: exact calls 0, approx calls 0. Replayed answers longer than the replayed request's output cap, turned into length failures: 0. Documents over cap with the guard on: 0. Routed with the guard off (blind), documents over cap: cap 0.012: 11, cap 0.02: 1, cap 0.036: 0, cap 0.046: 0.

## 10. tier2_lines repairs and pending duplicates
A repair is accepted only when every line amount and unit price it returned is a money token in the DI OCR text. Pending entries are documents that went to human review before the matcher, registered from their best-attempt fields. A hit on one sends the later document to human review.

| cap | policy | tier2_lines calls | accepted | rejected | failed validation | pending registered | not registered | pending duplicate hits | pending near duplicate hits |
|---|---|---|---|---|---|---|---|---|---|
| 0.012 | di_only | 0 | 0 | 0 | 0 | 5 | 0 | 0 | 0 |
| 0.012 | routed | 0 | 0 | 0 | 0 | 3 | 0 | 0 | 0 |
| 0.012 | routed_old_default | 0 | 0 | 0 | 0 | 27 | 0 | 0 | 0 |
| 0.012 | routed_t90 | 0 | 0 | 0 | 0 | 3 | 0 | 0 | 0 |
| 0.012 | tier1_only | 0 | 0 | 0 | 0 | 3 | 0 | 0 | 0 |
| 0.012 | tier2_only | 0 | 0 | 0 | 0 | 41 | 0 | 0 | 0 |
| 0.02 | di_only | 0 | 0 | 0 | 0 | 5 | 0 | 0 | 0 |
| 0.02 | routed | 0 | 0 | 0 | 0 | 3 | 0 | 0 | 0 |
| 0.02 | routed_old_default | 0 | 0 | 0 | 0 | 27 | 0 | 0 | 0 |
| 0.02 | routed_t90 | 0 | 0 | 0 | 0 | 3 | 0 | 0 | 0 |
| 0.02 | tier1_only | 0 | 0 | 0 | 0 | 3 | 0 | 0 | 0 |
| 0.02 | tier2_only | 0 | 0 | 0 | 0 | 41 | 0 | 0 | 0 |
| 0.036 | di_only | 0 | 0 | 0 | 0 | 5 | 0 | 0 | 0 |
| 0.036 | routed | 0 | 0 | 0 | 0 | 3 | 0 | 0 | 0 |
| 0.036 | routed_old_default | 0 | 0 | 0 | 0 | 3 | 0 | 0 | 0 |
| 0.036 | routed_t90 | 0 | 0 | 0 | 0 | 3 | 0 | 0 | 0 |
| 0.036 | tier1_only | 0 | 0 | 0 | 0 | 3 | 0 | 0 | 0 |
| 0.036 | tier2_only | 0 | 0 | 0 | 0 | 3 | 0 | 0 | 0 |
| 0.046 | di_only | 0 | 0 | 0 | 0 | 5 | 0 | 0 | 0 |
| 0.046 | routed | 0 | 0 | 0 | 0 | 3 | 0 | 0 | 0 |
| 0.046 | routed_old_default | 0 | 0 | 0 | 0 | 3 | 0 | 0 | 0 |
| 0.046 | routed_t90 | 0 | 0 | 0 | 0 | 3 | 0 | 0 | 0 |
| 0.046 | tier1_only | 0 | 0 | 0 | 0 | 3 | 0 | 0 | 0 |
| 0.046 | tier2_only | 0 | 0 | 0 | 0 | 3 | 0 | 0 | 0 |
| 0.05 | di_only | 0 | 0 | 0 | 0 | 5 | 0 | 0 | 0 |
| 0.05 | routed | 0 | 0 | 0 | 0 | 3 | 0 | 0 | 0 |
| 0.05 | routed_old_default | 0 | 0 | 0 | 0 | 3 | 0 | 0 | 0 |
| 0.05 | routed_t90 | 0 | 0 | 0 | 0 | 3 | 0 | 0 | 0 |
| 0.05 | tier1_only | 0 | 0 | 0 | 0 | 3 | 0 | 0 | 0 |
| 0.05 | tier2_only | 0 | 0 | 0 | 0 | 3 | 0 | 0 | 0 |

## 11. Tier and routed slices
All-fields-right rates for Tier 1, Tier 2 and DI on every document, and routed agreement at cap 0.05.

| slice | value | n | Tier 1 all fields right | Tier 2 all fields right | DI all fields right | routed agreement |
|---|---|---|---|---|---|---|
| template | template A | 9 (under 10) | 1.000 [0.70, 1.00] 9/9 small n | 1.000 [0.70, 1.00] 9/9 small n | 1.000 [0.70, 1.00] 9/9 small n | 1.000 [0.70, 1.00] 9/9 small n |
| template | template B | 13 | 1.000 [0.77, 1.00] 13/13 | 1.000 [0.77, 1.00] 13/13 | 1.000 [0.77, 1.00] 13/13 | 1.000 [0.77, 1.00] 13/13 |
| template | template C | 11 | 1.000 [0.74, 1.00] 11/11 | 1.000 [0.74, 1.00] 11/11 | 1.000 [0.74, 1.00] 11/11 | 1.000 [0.74, 1.00] 11/11 |
| template | template D | 8 (under 10) | 1.000 [0.68, 1.00] 8/8 small n | 1.000 [0.68, 1.00] 8/8 small n | 1.000 [0.68, 1.00] 8/8 small n | 1.000 [0.68, 1.00] 8/8 small n |

Skipped: severity, distractor. This ground truth has no such tags (the hard profile adds severity and distractor tags).
