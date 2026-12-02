"""Canonical JSON and SHA-256, shared by the audit log and the request input hashes.

Canonical form: sorted keys, no whitespace, ASCII only, NaN and infinity
refused. Decimal is written in fixed point (never 1E+2 or 0E-10), dates and
datetimes as ISO 8601 strings, tuples and sets as lists (sets sorted). The
same value always gives the same bytes, whatever order its dict keys were
built in.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
from datetime import date, datetime
from decimal import Decimal
from typing import Any

ZERO_HASH = "0" * 64


def _plain(obj: Any) -> Any:
    if isinstance(obj, Decimal):
        return format(obj, "f")
    if isinstance(obj, (datetime, date)):
        return obj.isoformat()
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        return {f.name: _plain(getattr(obj, f.name)) for f in dataclasses.fields(obj)}
    if hasattr(obj, "model_dump"):
        return _plain(obj.model_dump(mode="json"))
    if isinstance(obj, dict):
        return {str(k): _plain(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_plain(v) for v in obj]
    if isinstance(obj, (set, frozenset)):
        return sorted(_plain(v) for v in obj)
    if isinstance(obj, bytes):
        raise TypeError("hash bytes with sha256_hex, not canonical JSON")
    return obj


def to_plain(obj: Any) -> Any:
    """The JSON-ready form canonical_json hashes. Write this, and the file re-hashes identically."""
    return _plain(obj)


def canonical_json(obj: Any) -> str:
    return json.dumps(_plain(obj), sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)


def sha256_hex(data: bytes | str) -> str:
    if isinstance(data, str):
        data = data.encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def hash_obj(obj: Any) -> str:
    return sha256_hex(canonical_json(obj))
