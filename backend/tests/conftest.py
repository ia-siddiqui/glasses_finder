"""Shared test configuration.

Every test runs with outbound network connections disabled, so fixtures and
mocked transports are the only data sources. Tests marked ``live`` are excluded
by default and are the only ones allowed to reach the internet.
"""

from __future__ import annotations

import functools
import socket
import ssl
from collections.abc import Iterator
from typing import Any

import pytest

_LOCAL_HOSTS = {"127.0.0.1", "::1", "localhost"}


class NetworkBlockedError(RuntimeError):
    """Raised when a non-live test attempts a real network connection."""


def _host_of(address: Any) -> str | None:
    if isinstance(address, tuple) and address:
        return str(address[0])
    return None


@pytest.fixture(autouse=True)
def _block_network(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> Iterator[None]:
    if request.node.get_closest_marker("live"):
        yield
        return

    original_connect = socket.socket.connect

    def guarded_connect(self: socket.socket, address: Any) -> None:
        host = _host_of(address)
        if host is not None and host not in _LOCAL_HOSTS:
            raise NetworkBlockedError(f"Network access to {host!r} is blocked in tests")
        original_connect(self, address)

    monkeypatch.setattr(socket.socket, "connect", guarded_connect)
    yield


@pytest.fixture(scope="session", autouse=True)
def _share_certificates() -> Iterator[None]:
    """Load the certificate store once. It takes about a second per HTTP client."""
    with pytest.MonkeyPatch.context() as patch:
        shared = functools.cache(ssl.create_default_context)
        patch.setattr(ssl, "create_default_context", shared)
        yield


class FakeClock:
    """A clock that only moves when something sleeps, so tests never really wait."""

    def __init__(self) -> None:
        self.now = 1000.0
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()
