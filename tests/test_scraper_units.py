"""Unit tests for the async scraper layer with the HTTP session stubbed."""

from __future__ import annotations

import pytest

from proxy_scraper import scraper
from proxy_scraper.parser import Proxy
from proxy_scraper.protocols import Protocol
from proxy_scraper.sources import Source, SourceHealthBook


class _Resp:
    def __init__(self, status: int, text: str) -> None:
        self.status = status
        self._text = text

    async def text(self, errors: str = "ignore") -> str:
        return self._text

    async def __aenter__(self) -> _Resp:
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None


class _FakeSession:
    def __init__(self, responses: dict[str, tuple[int, str]]) -> None:
        self._responses = responses

    def get(self, url: str, **kwargs: object) -> _Resp:
        status, text = self._responses.get(url, (404, ""))
        return _Resp(status, text)

    async def __aenter__(self) -> _FakeSession:
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None


async def test_scrape_empty_sources_returns_empty() -> None:
    assert await scraper.scrape([]) == {}


async def test_scrape_parses_and_dedupes(monkeypatch: pytest.MonkeyPatch) -> None:
    a = Source("https://a.example/list", Protocol.HTTP)
    b = Source("https://b.example/list", Protocol.HTTP)
    responses = {
        a.url: (200, "1.2.3.4:8080\n5.6.7.8:3128\n"),
        b.url: (200, "1.2.3.4:8080\n9.9.9.9:80\n"),
    }
    monkeypatch.setattr(scraper.aiohttp, "ClientSession", lambda *args, **kwargs: _FakeSession(responses))

    health = SourceHealthBook(auto_load=False)
    out = await scraper.scrape([a, b], concurrency=2, timeout=2.0, health=health)

    assert out[Protocol.HTTP] == {
        Proxy("1.2.3.4", 8080),
        Proxy("5.6.7.8", 3128),
        Proxy("9.9.9.9", 80),
    }


async def test_scrape_records_failure_on_non_200(monkeypatch: pytest.MonkeyPatch) -> None:
    a = Source("https://dead.example/list", Protocol.HTTP)
    monkeypatch.setattr(scraper.aiohttp, "ClientSession", lambda *args, **kwargs: _FakeSession({}))

    health = SourceHealthBook(auto_load=False)
    out = await scraper.scrape([a], concurrency=1, timeout=2.0, health=health)
    assert out == {Protocol.HTTP: set()}
    assert health.get(a).failures == 1


async def test_scrape_skips_stale_sources(monkeypatch: pytest.MonkeyPatch) -> None:
    a = Source("https://stale.example/list", Protocol.HTTP)
    health = SourceHealthBook(auto_load=False)

    for _ in range(10):
        health.record_failure(a)

    called = {"count": 0}

    class _SpySession(_FakeSession):
        def get(self, url: str, **kwargs: object) -> _Resp:
            called["count"] += 1
            return super().get(url, **kwargs)

    monkeypatch.setattr(scraper.aiohttp, "ClientSession", lambda *args, **kwargs: _SpySession({}))

    out = await scraper.scrape([a], concurrency=1, timeout=2.0, health=health)
    assert out == {Protocol.HTTP: set()}
    assert called["count"] == 0


async def test_scrape_reports_progress_and_callback(monkeypatch: pytest.MonkeyPatch) -> None:
    a = Source("https://a.example/list", Protocol.HTTP)
    monkeypatch.setattr(
        scraper.aiohttp,
        "ClientSession",
        lambda *args, **kwargs: _FakeSession({a.url: (200, "1.2.3.4:8080\n")}),
    )

    progress: list[tuple[int, int, int]] = []
    seen: list[Source] = []

    def on_source(source: Source, proxies: set[Proxy]) -> None:
        seen.append(source)

    await scraper.scrape(
        [a],
        concurrency=1,
        timeout=2.0,
        progress_cb=lambda done, total, found: progress.append((done, total, found)),
        on_source=on_source,
    )

    assert progress and progress[-1][0] == 1
    assert seen == [a]
