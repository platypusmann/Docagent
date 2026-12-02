"""Suite-wide guards: no network, no Azure Monitor, no telemetry state leaking between tests."""

from __future__ import annotations

import socket

import pytest


class NetworkBlocked(RuntimeError):
    pass


def _blocked(*args, **kwargs):
    raise NetworkBlocked("tests must not open network connections")


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    monkeypatch.setattr(socket.socket, "connect", _blocked)
    monkeypatch.setattr(socket.socket, "connect_ex", _blocked)
    monkeypatch.setattr(socket, "create_connection", _blocked)


@pytest.fixture(autouse=True)
def no_azure_monitor(monkeypatch):
    monkeypatch.delenv("APPLICATIONINSIGHTS_CONNECTION_STRING", raising=False)
    import azure.monitor.opentelemetry as azmon

    def refuse(*args, **kwargs):
        raise AssertionError("configure_azure_monitor must never run in tests")

    monkeypatch.setattr(azmon, "configure_azure_monitor", refuse)


@pytest.fixture(autouse=True)
def fresh_telemetry_state(monkeypatch):
    from docagent import telemetry

    monkeypatch.setattr(telemetry, "_warned", set())
    monkeypatch.setattr(telemetry, "_enabled", False)
