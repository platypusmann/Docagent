"""Azure prices in USD, used by the cost cap.

Source: Azure Retail Prices API (prices.azure.com/api/retail/prices), Australia
East rows, retrieved 2026-12-02 by the project owner, effective 2025-08-01.

- gpt-5-mini Global Standard: 0.25 input, 2.00 output, per 1M tokens
- gpt-5 Global Standard: 1.25 input, 10.00 output, per 1M tokens
- Document Intelligence prebuilt invoice: 10.00 per 1000 pages (S0), so 0.01
  per page. The Australia East row could not be read, so this price comes from
  other regions. It is modelled even though the project runs on the free F0
  tier, so cost per document and cap behaviour reflect a paid deployment.

Cached input discounts are ignored. Every input token is charged at the full
rate, which can only overstate cost, never understate it.
"""

from __future__ import annotations

from decimal import Decimal

from docagent.budget import ModelPrice

# Keyed by model name. The runner maps deployment names onto these.
MODEL_PRICES: dict[str, ModelPrice] = {
    "gpt-5-mini": ModelPrice(input_per_million=Decimal("0.25"), output_per_million=Decimal("2.00")),
    "gpt-5": ModelPrice(input_per_million=Decimal("1.25"), output_per_million=Decimal("10.00")),
}

PAGE_PRICES: dict[str, Decimal] = {
    "prebuilt-invoice": Decimal("0.01"),
}

PRICES_RETRIEVED = "2026-12-02"
PRICES_EFFECTIVE = "2025-08-01"
