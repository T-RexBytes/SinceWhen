"""Shared test setup.

Tests never touch the network (AGENTS.md §3.8, TRD §15.3): every socket
connection attempt fails, so a test that forgets to use fixtures or the
FakeProvider fails loudly instead of quietly calling a live service.
"""

import socket
from typing import Any

import pytest


class NetworkBlockedError(RuntimeError):
    """Raised when a test tries to open a network connection."""


def _blocked(*_args: Any, **_kwargs: Any) -> None:
    raise NetworkBlockedError("network access is blocked in tests; use fixtures/")


@pytest.fixture(autouse=True)
def _no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(socket.socket, "connect", _blocked)
    monkeypatch.setattr(socket.socket, "connect_ex", _blocked)
    monkeypatch.setattr(socket, "create_connection", _blocked)
    monkeypatch.setattr(socket, "getaddrinfo", _blocked)


@pytest.fixture
def public_dns(_no_network: None, monkeypatch: pytest.MonkeyPatch) -> None:
    """Public DNS answer for tests serving feeds and pages with a mock transport."""

    def resolve(
        _host: str, port: int, *, type: int
    ) -> list[tuple[int, int, int, str, tuple[str, int]]]:
        return [(socket.AF_INET, type, socket.IPPROTO_TCP, "", ("1.1.1.1", port))]

    monkeypatch.setattr(socket, "getaddrinfo", resolve)
