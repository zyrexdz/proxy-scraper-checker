from __future__ import annotations

import pytest


@pytest.fixture
def stub_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Opt-in stub for the two network decisions that make tests flaky.

    Tests that want the real behaviour simply do not request it. Requesting it
    means the test never touches the internet.
    """

    async def no_own_ips(*args, **kwargs):
        return set()

    async def https_ok(*args, **kwargs):
        return True

    monkeypatch.setattr("proxy_scraper.checker.own_ips", no_own_ips)
    monkeypatch.setattr("proxy_scraper.checker._verify_https", https_ok)


@pytest.fixture(autouse=True)
def _no_live_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep a stray test from dialling out, without faking a decision.

    The socket layer is blocked only for non-loopback addresses; tests that
    build their own loopback servers keep working.
    """
    import socket

    real_connect = socket.socket.connect

    def guarded(self, address):
        host = address[0] if isinstance(address, tuple) else str(address)
        if host not in ("127.0.0.1", "::1", "localhost"):
            raise OSError("network access is disabled in tests")
        return real_connect(self, address)

    monkeypatch.setattr(socket.socket, "connect", guarded)
