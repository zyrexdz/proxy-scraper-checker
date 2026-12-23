"""Regression tests for the connector/checker bugs.

These spin up a real local HTTP proxy and a local judge server so that the
tests exercise the actual aiohttp connector path instead of monkeypatching it.
Without the fixes, an unroutable address would be reported as working and
SOCKS5 would never be able to pass.
"""

from __future__ import annotations

import aiohttp
from aiohttp import web

from proxy_scraper.checker import _connector_for, _sample_judge, check_all
from proxy_scraper.parser import Proxy
from proxy_scraper.protocols import Protocol


def _free_port() -> int:
    import socket

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


async def _start_judge(port: int) -> web.AppRunner:
    async def handler(request: web.Request) -> web.Response:
        return web.Response(text="93.184.216.34")

    app = web.Application()
    app.router.add_get("/{tail:.*}", handler)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", port)
    await site.start()
    return runner


async def test_http_proxy_actually_used_for_dead_address() -> None:
    result = await _sample_judge(Proxy("192.0.2.1", 8080), Protocol.HTTP, "http://api.ipify.org", timeout=3.0)
    assert result == float("inf")


async def test_socks5_scheme_is_rejected_by_aiohttp_socks_before_fix() -> None:
    connector = _connector_for(Protocol.SOCKS5, Proxy("1.2.3.4", 1080))
    assert connector is not None


async def test_socks5_url_uses_socks5_scheme() -> None:
    assert Proxy("1.2.3.4", 1080).to_url(Protocol.SOCKS5) == "socks5://1.2.3.4:1080"


async def test_http_proxy_through_real_local_proxy() -> None:
    judge_port = _free_port()
    judge = await _start_judge(judge_port)

    async def proxy_handler(request: web.Request) -> web.Response:
        target = str(request.url)
        async with (
            aiohttp.ClientSession() as session,
            session.get(target, timeout=aiohttp.ClientTimeout(total=5)) as resp,
        ):
            return web.Response(status=resp.status, text=await resp.text())

    proxy_port = _free_port()
    app = web.Application()
    app.router.add_route("*", "/{tail:.*}", proxy_handler)
    proxy_runner = web.AppRunner(app)
    await proxy_runner.setup()
    proxy_site = web.TCPSite(proxy_runner, "127.0.0.1", proxy_port)
    await proxy_site.start()

    try:
        judge_url = f"http://127.0.0.1:{judge_port}/ip"
        working = await _sample_judge(Proxy("127.0.0.1", proxy_port), Protocol.HTTP, judge_url, timeout=5.0)
        assert working != float("inf")

        dead = await _sample_judge(Proxy("127.0.0.1", proxy_port + 1), Protocol.HTTP, judge_url, timeout=2.0)
        assert dead == float("inf")
    finally:
        await proxy_runner.cleanup()
        await judge.cleanup()


async def test_check_all_dead_proxy_is_not_ok() -> None:
    results = await check_all(
        {Protocol.HTTP: {Proxy("192.0.2.1", 8080)}},
        concurrency=1,
        timeout=2.0,
        retries=1,
    )
    assert results and results[0].ok is False
