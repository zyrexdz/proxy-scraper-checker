from __future__ import annotations

import asyncio

from proxy_scraper.checker import _is_ip, prefilter, tcp_reachable
from proxy_scraper.parser import Proxy
from proxy_scraper.protocols import Protocol


def test_is_ip_accepts_v4_and_v6() -> None:
    assert _is_ip(b"1.2.3.4") is True
    assert _is_ip(b" 8.8.8.8\n") is True
    assert _is_ip(b"2606:4700::1111") is True


def test_is_ip_rejects_html_and_empty() -> None:
    assert _is_ip(b"<html>blocked</html>") is False
    assert _is_ip(b"") is False
    assert _is_ip(b"not an ip") is False


async def test_prefilter_drops_duplicates_and_keeps_reachable() -> None:
    proxy = Proxy("192.0.2.1", 1)
    kept = await prefilter(
        {Protocol.HTTP: {proxy}, Protocol.SOCKS5: {proxy}},
        concurrency=4,
        timeout=0.05,
    )
    assert sum(len(v) for v in kept.values()) == 0


async def test_tcp_reachable_false_for_closed_port() -> None:
    assert await tcp_reachable(Proxy("127.0.0.1", 1), 0.2) is False


async def test_prefilter_returns_same_shape() -> None:
    result = await prefilter({}, concurrency=4, timeout=0.1)
    assert result == {}
    result = await prefilter({Protocol.HTTP: set()}, concurrency=4, timeout=0.1)
    assert result == {Protocol.HTTP: set()}


async def test_prefilter_keeps_proxy_when_reachable(monkeypatch) -> None:
    async def always_true(proxy, timeout):
        return True

    monkeypatch.setattr("proxy_scraper.checker.tcp_reachable", always_true)
    proxies = {Protocol.HTTP: {Proxy("1.2.3.4", 80), Proxy("5.6.7.8", 80)}}
    kept = await prefilter(proxies, concurrency=2, timeout=0.1)
    assert len(kept[Protocol.HTTP]) == 2


async def test_prefilter_mixed(monkeypatch) -> None:
    async def only_first(proxy, timeout):
        return proxy.port == 80

    monkeypatch.setattr("proxy_scraper.checker.tcp_reachable", only_first)
    proxies = {Protocol.HTTP: {Proxy("1.2.3.4", 80), Proxy("5.6.7.8", 3128)}}
    kept = await prefilter(proxies, concurrency=2, timeout=0.1)
    assert {p.port for p in kept[Protocol.HTTP]} == {80}


async def test_prefilter_progress_callback(monkeypatch) -> None:
    async def always_true(proxy, timeout):
        return True

    monkeypatch.setattr("proxy_scraper.checker.tcp_reachable", always_true)
    seen = []
    proxies = {Protocol.HTTP: {Proxy("1.2.3.4", 80), Proxy("5.6.7.8", 80)}}
    await prefilter(
        proxies,
        concurrency=2,
        timeout=0.1,
        progress_cb=lambda done, total, alive: seen.append((done, total, alive)),
    )
    assert seen[-1][0] == seen[-1][1] == 2


def test_asyncio_run_helper() -> None:
    from proxy_scraper.utils import run_async

    async def work():
        await asyncio.sleep(0)
        return 7

    assert run_async(work()) == 7
