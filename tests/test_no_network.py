"""The test suite cannot reach the network (AGENTS.md §3.8)."""

import socket

import pytest

BLOCKED = "network access is blocked in tests"


def test_socket_connect_is_blocked() -> None:
    with (
        socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock,
        pytest.raises(RuntimeError, match=BLOCKED),
    ):
        sock.connect(("192.0.2.1", 443))


def test_create_connection_is_blocked() -> None:
    with pytest.raises(RuntimeError, match=BLOCKED):
        socket.create_connection(("example.com", 443), timeout=1)


def test_dns_lookup_is_blocked() -> None:
    with pytest.raises(RuntimeError, match=BLOCKED):
        socket.getaddrinfo("example.com", 443)
