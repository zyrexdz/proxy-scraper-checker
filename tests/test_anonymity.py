"""Unit tests for the anonymity classifier.

The HTTP layer is stubbed via monkeypatch so no network is ever touched.
"""

from __future__ import annotations

import pytest

from proxy_scraper import anonymity
from proxy_scraper.anonymity import Anonymity, classify_anonymity
from proxy_scraper.parser import Proxy
from proxy_scraper.protocols import Protocol

_OWN_IP = "203.0.113.9"


@pytest.fixture(autouse=True)
def _own_ip(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_own_ip() -> str:
        return _OWN_IP

    monkeypatch.setattr(anonymity, "_direct_own_ip", fake_own_ip)


def _stub_headers(monkeypatch: pytest.MonkeyPatch, headers: dict[str, str] | None) -> None:
    async def fake_headers(proxy: Proxy, protocol: Protocol) -> dict[str, str] | None:
        return headers

    monkeypatch.setattr(anonymity, "_headers_via_proxy", fake_headers)


async def test_unknown_when_probe_returns_none(monkeypatch: pytest.MonkeyPatch) -> None:
    _stub_headers(monkeypatch, None)
    result = await classify_anonymity(Proxy("1.2.3.4", 80), Protocol.HTTP)
    assert result is Anonymity.UNKNOWN


async def test_transparent_when_own_ip_leaks(monkeypatch: pytest.MonkeyPatch) -> None:
    _stub_headers(monkeypatch, {"x-forwarded-for": _OWN_IP})
    result = await classify_anonymity(Proxy("1.2.3.4", 80), Protocol.HTTP)
    assert result is Anonymity.TRANSPARENT


async def test_anonymous_when_proxy_header_reveals_itself(monkeypatch: pytest.MonkeyPatch) -> None:
    _stub_headers(monkeypatch, {"via": "1.1 someproxy"})
    result = await classify_anonymity(Proxy("1.2.3.4", 80), Protocol.HTTP)
    assert result is Anonymity.ANONYMOUS


async def test_anonymous_when_forwarded_header_present_with_other_ip(monkeypatch: pytest.MonkeyPatch) -> None:
    _stub_headers(monkeypatch, {"x-real-ip": "198.51.100.7"})
    result = await classify_anonymity(Proxy("1.2.3.4", 80), Protocol.HTTP)
    assert result is Anonymity.ANONYMOUS


async def test_elite_when_no_identifying_headers(monkeypatch: pytest.MonkeyPatch) -> None:
    _stub_headers(monkeypatch, {"user-agent": "curl/8.0"})
    result = await classify_anonymity(Proxy("1.2.3.4", 80), Protocol.HTTP)
    assert result is Anonymity.ELITE


def test_anonymity_rank_ordering() -> None:
    assert (
        Anonymity.ELITE.rank > Anonymity.ANONYMOUS.rank > Anonymity.TRANSPARENT.rank > Anonymity.UNKNOWN.rank
    )
