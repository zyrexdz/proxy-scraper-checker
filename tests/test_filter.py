"""Unit tests for the per-target reachability filter (network stubbed)."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from proxy_scraper import filter as filter_mod
from proxy_scraper.filter import (
    DEFAULT_TARGETS,
    ProbeOutcome,
    TargetSite,
    targets_by_names,
)
from proxy_scraper.parser import Proxy
from proxy_scraper.protocols import Protocol

if TYPE_CHECKING:
    pass


def test_target_site_blocks_configured_codes_and_5xx() -> None:
    site = TargetSite("Example", "https://example.com/")
    assert site.is_blocked(403) is True
    assert site.is_blocked(429) is True
    assert site.is_blocked(500) is True
    assert site.is_blocked(503) is True
    assert site.is_blocked(200) is False
    assert site.is_blocked(404) is False


def test_targets_by_names_filters_to_known_names() -> None:
    picked = targets_by_names(["Discord", "Unknown", "GitHub"])
    assert [s.name for s in picked] == ["Discord", "GitHub"]


def test_default_targets_unique_names() -> None:
    names = [s.name for s in DEFAULT_TARGETS]
    assert len(names) == len(set(names))


async def test_filter_targets_empty_input_returns_all() -> None:
    empty = await filter_mod.filter_targets([], DEFAULT_TARGETS)
    assert empty.passing == set() and not empty.blocked and not empty.no_response
    single = [(Proxy("1.2.3.4", 80), Protocol.HTTP)]
    report = await filter_mod.filter_targets(single, ())
    assert report.passing == set(single) and not report.blocked and not report.no_response


async def test_filter_targets_drops_blocked_proxy(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[Proxy, Protocol, TargetSite]] = []

    async def fake_test(
        proxy: Proxy, protocol: Protocol, site: TargetSite, *, timeout: float
    ) -> ProbeOutcome:
        calls.append((proxy, protocol, site))
        if proxy.ip == "9.9.9.9":
            return ProbeOutcome.BLOCKED
        if proxy.ip == "8.8.8.8":
            return ProbeOutcome.NO_RESPONSE
        return ProbeOutcome.RESPONDED

    monkeypatch.setattr(filter_mod, "_test_one", fake_test)

    good = Proxy("1.1.1.1", 80)
    bad = Proxy("9.9.9.9", 80)
    silent = Proxy("8.8.8.8", 80)
    sites = (TargetSite("A", "https://a.example/"), TargetSite("B", "https://b.example/"))
    report = await filter_mod.filter_targets(
        [(good, Protocol.HTTP), (bad, Protocol.HTTP), (silent, Protocol.HTTP)],
        sites,
        concurrency=2,
    )

    assert report.passing == {(good, Protocol.HTTP)}
    assert report.blocked == {(bad, Protocol.HTTP)}
    assert report.no_response == {(silent, Protocol.HTTP)}
    assert len(calls) == 6


async def test_filter_targets_reports_unknown_when_one_site_gets_no_response(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    outcomes = iter([ProbeOutcome.BLOCKED, ProbeOutcome.NO_RESPONSE])

    async def fake_test(*args: object, **kwargs: object) -> ProbeOutcome:
        return next(outcomes)

    monkeypatch.setattr(filter_mod, "_test_one", fake_test)
    proxy = (Proxy("1.2.3.4", 80), Protocol.HTTP)
    sites = (TargetSite("A", "https://a.example/"), TargetSite("B", "https://b.example/"))
    report = await filter_mod.filter_targets([proxy], sites, concurrency=1)
    assert report.blocked == {proxy} and not report.passing and not report.no_response


class _Resp:
    def __init__(self, status: int) -> None:
        self.status = status

    async def __aenter__(self) -> _Resp:
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None


class _FakeSession:
    def __init__(self, status: int) -> None:
        self._status = status

    def get(self, *args: object, **kwargs: object) -> _Resp:
        return _Resp(self._status)

    async def __aenter__(self) -> _FakeSession:
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None


async def test_test_one_reports_responded_on_success(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(filter_mod.aiohttp, "ClientSession", lambda *a, **k: _FakeSession(200))
    outcome = await filter_mod._test_one(
        Proxy("1.2.3.4", 80), Protocol.HTTP, TargetSite("A", "https://a.example/"), timeout=2.0
    )
    assert outcome is ProbeOutcome.RESPONDED


async def test_test_one_reports_blocked_on_block(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(filter_mod.aiohttp, "ClientSession", lambda *a, **k: _FakeSession(429))
    outcome = await filter_mod._test_one(
        Proxy("1.2.3.4", 80), Protocol.HTTP, TargetSite("A", "https://a.example/"), timeout=2.0
    )
    assert outcome is ProbeOutcome.BLOCKED


async def test_test_one_reports_no_response_on_transport_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _FailingSession:
        def __init__(self, *a: object, **k: object) -> None:
            pass

        def get(self, *a: object, **k: object) -> object:
            raise TimeoutError("no answer")

        async def __aenter__(self) -> _FailingSession:
            return self

        async def __aexit__(self, *exc: object) -> None:
            return None

    monkeypatch.setattr(filter_mod.aiohttp, "ClientSession", lambda *a, **k: _FailingSession())
    outcome = await filter_mod._test_one(
        Proxy("1.2.3.4", 80), Protocol.HTTP, TargetSite("A", "https://a.example/"), timeout=2.0
    )
    assert outcome is ProbeOutcome.NO_RESPONSE
