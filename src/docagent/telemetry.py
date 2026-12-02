"""Optional OpenTelemetry for Application Insights, and audit anchors.

Nothing here configures anything at import time. setup_telemetry() has to be
called explicitly by a script, and it only configures Azure Monitor when
APPLICATIONINSIGHTS_CONNECTION_STRING is set. Without it, the OpenTelemetry
API is a no-op and spans and events go nowhere.

Telemetry must never break processing or change a decision. Every call is
wrapped: a failure is reported once on stderr and processing continues.

Where things land in Application Insights (azure-monitor-opentelemetry):
- the per-document span (INTERNAL kind) -> dependencies table, type InProc
- span events, including audit_anchor -> traces table, message = event name,
  attributes in customDimensions
"""

from __future__ import annotations

import json
import os
import sys
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

CONNECTION_ENV = "APPLICATIONINSIGHTS_CONNECTION_STRING"
TRACER_NAME = "docagent"
ANCHOR_EVENT = "audit_anchor"

_warned: set[str] = set()
_enabled = False


def _warn_once(key: str, message: str) -> None:
    if key not in _warned:
        _warned.add(key)
        print(f"telemetry warning: {message}", file=sys.stderr)


def enabled() -> bool:
    return _enabled


def setup_telemetry() -> bool:
    """Configure Azure Monitor if the connection string is set. Returns whether it is on."""
    global _enabled
    conn = os.environ.get(CONNECTION_ENV)
    if not conn:
        _warn_once("no_connection", f"{CONNECTION_ENV} is not set, telemetry is off")
        return False
    try:
        from azure.monitor.opentelemetry import configure_azure_monitor

        configure_azure_monitor(connection_string=conn)
    except Exception as e:  # never echo the connection string, only the error type
        _warn_once("setup", f"Azure Monitor setup failed ({type(e).__name__}), continuing without telemetry")
        return False
    _enabled = True
    return True


def flush(timeout_ms: int = 15_000) -> None:
    """Push buffered spans before the process exits."""
    try:
        from opentelemetry import trace

        provider = trace.get_tracer_provider()
        if hasattr(provider, "force_flush"):
            provider.force_flush(timeout_ms)
    except Exception as e:
        _warn_once("flush", f"flush failed ({type(e).__name__})")


# ------------------------------------------------------------- document span

@contextmanager
def document_span(task_id: str) -> Iterator[Any]:
    """One span per document. Yields the span, or None if telemetry fails."""
    span = token = None
    try:
        from opentelemetry import context, trace

        span = trace.get_tracer(TRACER_NAME).start_span("process_document", attributes={"docagent.task_id": task_id})
        token = context.attach(trace.set_span_in_context(span))
    except Exception as e:
        _warn_once("span_start", f"could not start document span ({type(e).__name__})")
        span = None
    try:
        yield span
    finally:
        try:
            if token is not None:
                from opentelemetry import context

                context.detach(token)
            if span is not None:
                span.end()
        except Exception as e:
            _warn_once("span_end", f"could not end document span ({type(e).__name__})")


def set_document_result(span: Any, decision: Any) -> None:
    """Attributes on the document span: decision, reason codes, total spend."""
    if span is None:
        return
    try:
        budget = decision.budget or {}
        span.set_attribute("docagent.decision", decision.decision or "none")
        span.set_attribute("docagent.reason_codes", list(decision.reason_codes))
        span.set_attribute("docagent.tier_used", int(decision.tier_used))
        span.set_attribute("docagent.spend_usd", float(budget.get("spent") or 0))
        span.set_attribute("docagent.cap_usd", float(budget.get("cap") or 0))
    except Exception as e:
        _warn_once("span_attrs", f"could not set document span attributes ({type(e).__name__})")


# ------------------------------------------------------------------ anchors

def anchor(log: Any, reason: str, task_id: str | None = None) -> dict | None:
    """Record the log's current head (seq, hash, run_id) outside the log.

    1. Appended to <run_id>.anchors.jsonl beside the log, fsynced, so
       verification works offline.
    2. Emitted as an audit_anchor span event through OpenTelemetry, which
       lands in Application Insights when telemetry is on.
    Returns the anchor record, or None if the log is empty.
    """
    from docagent.audit import anchors_path

    seq, head = log.head
    if seq is None:
        return None
    from datetime import datetime, timezone

    record = {"seq": seq, "hash": head, "run_id": log.run_id, "task_id": task_id, "reason": reason,
              "ts": datetime.now(timezone.utc).isoformat(timespec="microseconds")}
    try:
        path = anchors_path(Path(log.path))
        with path.open("a", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps(record, sort_keys=True) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
    except Exception as e:
        _warn_once("anchor_file", f"could not write local anchor ({type(e).__name__})")

    attrs = {"audit.run_id": str(log.run_id), "audit.seq": str(seq), "audit.hash": head,
             "audit.reason": reason, "audit.task_id": task_id or ""}
    try:
        from opentelemetry import trace

        current = trace.get_current_span()
        if current is not None and current.is_recording():
            current.add_event(ANCHOR_EVENT, attributes=attrs)
        else:
            with trace.get_tracer(TRACER_NAME).start_as_current_span(ANCHOR_EVENT) as span:
                span.add_event(ANCHOR_EVENT, attributes=attrs)
    except Exception as e:
        _warn_once("anchor_event", f"could not emit anchor event ({type(e).__name__})")
    return record
