"""Async source scraper.

Pulls a configured set of sources concurrently, parses each payload, and
returns the deduplicated union. Per-source success and failure counts are
recorded into a ``SourceHealthBook`` so chronically dead sources can be
auto-skipped on subsequent runs.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Iterable
from itertools import cycle

import aiohttp

from .parser import Proxy, parse
from .protocols import Protocol
from .sources import Source, SourceHealthBook
from .utils import TRANSPORT_ERRORS, read_body

MAX_RESPONSE_BYTES = 8 * 1024 * 1024

_USER_AGENTS: tuple[str, ...] = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_5) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Safari/605.1.15",
    "Mozilla/5.0 (X11; Linux x86_64; rv:128.0) Gecko/20100101 Firefox/128.0",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36 Edg/130.0.0.0",
    "Mozilla/5.0 (X11; Ubuntu; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
)

_ua_cycle = cycle(_USER_AGENTS)


def _pick_headers(source: Source) -> dict[str, str]:
    base = {"User-Agent": next(_ua_cycle)}
    base.update(source.headers)
    return base


async def _fetch_one(
    session: aiohttp.ClientSession,
    source: Source,
    *,
    timeout: float,
    health: SourceHealthBook,
    max_bytes: int = MAX_RESPONSE_BYTES,
) -> set[Proxy]:
    if not source.url.lower().startswith("https://") or health.is_stale(source):
        return set()
    method = source.method.upper()
    headers = _pick_headers(source)
    client_timeout = aiohttp.ClientTimeout(total=timeout)
    try:
        if method == "GET":
            request = session.get(
                source.url,
                headers=headers,
                timeout=client_timeout,
                allow_redirects=False,
            )
        else:
            request = session.request(
                method,
                source.url,
                headers=headers,
                timeout=client_timeout,
                allow_redirects=False,
            )
        async with request as resp:
            if resp.status != 200:
                health.record_failure(source)
                return set()
            body = await read_body(resp, max_bytes)
            if len(body) > max_bytes:
                health.record_failure(source)
                return set()
    except TRANSPORT_ERRORS:
        health.record_failure(source)
        return set()

    if not body:
        health.record_failure(source)
        return set()

    parsed = parse(body.decode("utf-8", "ignore"), expected=source.protocol)
    if parsed:
        health.record_success(source, count=len(parsed))
    else:
        health.record_failure(source)
    return parsed


async def scrape(
    sources: Iterable[Source],
    *,
    concurrency: int = 50,
    timeout: float = 15.0,
    health: SourceHealthBook | None = None,
    progress_cb: Callable[[int, int, int], None] | None = None,
    on_source: Callable[[Source, set[Proxy]], None] | None = None,
) -> dict[Protocol, set[Proxy]]:
    source_list = tuple(sources)
    if not source_list:
        return {}

    book = health or SourceHealthBook(auto_load=False)
    out: dict[Protocol, set[Proxy]] = {}
    total = len(source_list)
    completed = 0
    found = 0
    lock = asyncio.Lock()

    connector = aiohttp.TCPConnector(limit=max(1, concurrency), ttl_dns_cache=300)
    async with aiohttp.ClientSession(connector=connector) as session:
        sem = asyncio.Semaphore(max(1, concurrency))

        async def run(src: Source) -> set[Proxy]:
            nonlocal completed, found
            async with sem:
                proxies = await _fetch_one(session, src, timeout=timeout, health=book)
            async with lock:
                completed += 1
                fresh = proxies.difference(out.setdefault(src.protocol, set()))
                if fresh:
                    out[src.protocol].update(fresh)
                    found += len(fresh)
                if on_source is not None and proxies:
                    on_source(src, proxies)
                if progress_cb is not None:
                    progress_cb(completed, total, found)
            return proxies

        tasks = [asyncio.create_task(run(src)) for src in source_list]
        try:
            await asyncio.gather(*tasks, return_exceptions=False)
        except BaseException:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            raise

    return out
