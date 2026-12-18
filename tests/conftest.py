from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _no_network_own_ips(monkeypatch: pytest.MonkeyPatch) -> None:
    async def no_own_ips(*args, **kwargs):
        return set()

    monkeypatch.setattr("proxy_scraper.checker.own_ips", no_own_ips)


@pytest.fixture(autouse=True)
def _verify_https_ok(monkeypatch: pytest.MonkeyPatch) -> None:
    async def always_ok(*args, **kwargs):
        return True

    monkeypatch.setattr("proxy_scraper.checker._verify_https", always_ok)
