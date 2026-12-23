"""Unit tests for the geo lookup module with the network layer stubbed."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, cast

import pytest

from proxy_scraper import geo

if TYPE_CHECKING:
    import aiohttp


class _FakeResponse:
    def __init__(self, status: int, payload: list | None = None) -> None:
        self.status = status
        self._payload = payload or []

    async def json(self) -> list:
        return self._payload

    async def __aenter__(self) -> _FakeResponse:
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None


def test_one_batch_parses_success_entries(monkeypatch: pytest.MonkeyPatch) -> None:
    payload = [
        {"status": "success", "query": "1.2.3.4", "countryCode": "DE"},
        {"status": "fail", "query": "5.6.7.8", "countryCode": ""},
    ]

    class _Session:
        def post(self, *args: object, **kwargs: object) -> _FakeResponse:
            return _FakeResponse(200, payload)

    out = asyncio.run(geo._one_batch(cast("aiohttp.ClientSession", _Session()), ["1.2.3.4", "5.6.7.8"]))
    assert out == {"1.2.3.4": "DE"}


def test_one_batch_returns_empty_on_non_200() -> None:
    class _Session:
        def post(self, *args: object, **kwargs: object) -> _FakeResponse:
            return _FakeResponse(429, [])

    out = asyncio.run(geo._one_batch(cast("aiohttp.ClientSession", _Session()), ["1.2.3.4"]))
    assert out == {}


async def test_lookup_countries_empty_input() -> None:
    assert await geo.lookup_countries([]) == {}


async def test_lookup_countries_dedupes_and_batches(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[list[str]] = []

    async def fake_batch(session: object, ips: list[str], **kwargs: object) -> dict[str, str]:
        calls.append(list(ips))
        return {ip: "US" for ip in ips}

    monkeypatch.setattr(geo, "_one_batch", fake_batch)

    class _FakeSession:
        async def __aenter__(self) -> _FakeSession:
            return self

        async def __aexit__(self, *exc: object) -> None:
            return None

    monkeypatch.setattr(geo.aiohttp, "ClientSession", lambda *a, **k: _FakeSession())
    monkeypatch.setattr(geo, "_RATE_LIMIT_PER_MINUTE", 100000)

    result = await geo.lookup_countries(["1.1.1.1", "1.1.1.1", "2.2.2.2"])
    assert result == {"1.1.1.1": "US", "2.2.2.2": "US"}
    assert calls == [["1.1.1.1", "2.2.2.2"]]
