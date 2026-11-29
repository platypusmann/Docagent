"""ledger.csv read and write. The generator writes with this and the matcher reads with it.

Format: header row of LEDGER_COLUMNS, one row per LedgerRow, None written as an
empty cell, dates ISO, money as Decimal strings. Reading turns an empty optional
cell back into None, so write then read round trips exactly.
"""

from __future__ import annotations

import csv
from pathlib import Path

from docagent.schema import LEDGER_COLUMNS, LedgerRow

_OPTIONAL = {name for name, f in LedgerRow.model_fields.items() if not f.is_required()}


def _cell(value: object) -> str:
    return "" if value is None else str(value)


def write_ledger(rows: list[LedgerRow], path: Path) -> None:
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(LEDGER_COLUMNS)
        for r in rows:
            d = r.model_dump(mode="json")
            w.writerow([_cell(d[c]) for c in LEDGER_COLUMNS])


def read_ledger(path: Path) -> list[LedgerRow]:
    """Rows in file order. Ledger index i is the i-th data row."""
    with Path(path).open(newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        if reader.fieldnames != LEDGER_COLUMNS:
            raise ValueError(f"unexpected ledger columns {reader.fieldnames}, want {LEDGER_COLUMNS}")
        return [
            LedgerRow(**{k: (None if (v == "" and k in _OPTIONAL) else v) for k, v in row.items()})
            for row in reader
        ]
