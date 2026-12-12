"""Async source scraper.

Pulls a configured set of sources concurrently, parses each payload, and
returns the deduplicated union. Per-source success and failure counts are
recorded into a ``SourceHealthBook`` so chronically dead sources can be
auto-skipped on subsequent runs.

Supports an optional upstream proxy (HTTP or SOCKS) so the scraper can
reach blocked source lists (common from restricted networks).
"""

from __future__ import annotations

import asyncio
import random
from collections.abc import Iterable

import aiohttp

from .parser import Proxy, parse_by_protocol
from .protocols import Protocol
from .sources import Source, SourceHealthBook

# Realistic User-Agents. Picked from the latest stable browser versions
# known at release time; rotated to reduce per-source fingerprinting.
_USER_AGENTS: tuple[str, ...] = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_5) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Safari/605.1.15",
    "Mozilla/5.0 (X11; Linux x86_64; rv:128.0) Gecko/20100101 Firefox/128.0",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36 Edg/130.0.0.0",
    "Mozilla/5.0 (X11; Ubuntu; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
)


def _pick_headers(source: Source) -> dict[str, str]:
    """Build request headers, fanning the User-Agent to reduce per-source fingerprinting."""
    base = {"User-Agent": random.choice(_USER_AGENTS)}
    base.update(source.headers)
    return base


def build_session_kwargs(
    *,
    concurrency: int = 50,
    proxy: str | None = None,
) -> tuple[aiohttp.BaseConnector, dict]:
    """Return (connector, session_kwargs) honouring an optional upstream proxy.

    ``proxy`` examples:
        socks5://127.0.0.1:1080
        socks5h://user:pass@host:1080
        http://127.0.0.1:8080
        http://user:pass@host:8080
    """
    proxy = (proxy or "").strip()
    session_kwargs: dict = {}

    if not proxy:
        connector: aiohttp.BaseConnector = aiohttp.TCPConnector(
            limit=concurrency, ttl_dns_cache=300, ssl=False
        )
        return connector, session_kwargs

    lower = proxy.lower()
    if lower.startswith(("socks4://", "socks5://", "socks5h://", "socks4a://")):
        # SOCKS needs ProxyConnector from aiohttp-socks
        from aiohttp_socks import ProxyConnector

        # aiohttp-socks knows neither "socks5h" nor "socks4a"; rdns=True means the same.
        url = proxy.replace("socks5h://", "socks5://").replace("socks4a://", "socks4://")
        connector = ProxyConnector.from_url(url, limit=concurrency, rdns=True)
        return connector, session_kwargs

    # Plain HTTP/HTTPS proxy — aiohttp supports this via the proxy= kwarg
    # on each request, or as a default on the session.
    connector = aiohttp.TCPConnector(limit=concurrency, ttl_dns_cache=300, ssl=False)
    session_kwargs["proxy"] = proxy
    return connector, session_kwargs


async def _fetch_one(
    session: aiohttp.ClientSession,
    source: Source,
    *,
    timeout: float,
    health: SourceHealthBook,
) -> dict[Protocol, set[Proxy]]:
    if health.is_stale(source):
        return {}
    try:
        async with session.get(
            source.url,
            headers=_pick_headers(source),
            timeout=aiohttp.ClientTimeout(total=timeout),
            allow_redirects=True,
        ) as resp:
            if resp.status != 200:
                health.record_failure(source)
                return {}
            text = await resp.text(errors="ignore")
    except (asyncio.TimeoutError, aiohttp.ClientError, Exception):
        # All error classes — failures are recorded but never raised, so
        # one bad source never blocks the rest of the run.
        health.record_failure(source)
        return {}

    if not text:
        health.record_failure(source)
        return {}

    parsed = parse_by_protocol(
        text, default_protocol=source.protocol, source_url=source.url
    )
    parsed_count = sum(len(items) for items in parsed.values())
    if parsed_count:
        health.record_success(source, count=parsed_count)
    else:
        # Got a response but no proxies — counts as a "soft" failure for
        # health purposes (likely the source changed format).
        health.record_failure(source)
    return parsed


async def scrape(
    sources: Iterable[Source],
    *,
    concurrency: int = 50,
    timeout: float = 15.0,
    health: SourceHealthBook | None = None,
    proxy: str | None = None,
) -> dict[Protocol, set[Proxy]]:
    """Fetch and parse all sources in parallel.

    Returns a mapping of protocol -> set of proxies (already deduplicated
    across all sources for that protocol).

    ``proxy`` — optional upstream proxy URL used for *all* source fetches
    (useful when the source sites themselves are blocked).
    """
    sources = tuple(sources)
    if not sources:
        return {}

    health = health or SourceHealthBook(auto_load=False)
    out: dict[Protocol, set[Proxy]] = {}

    connector, session_kwargs = build_session_kwargs(
        concurrency=concurrency, proxy=proxy
    )
    async with aiohttp.ClientSession(connector=connector, **session_kwargs) as session:
        sem = asyncio.Semaphore(concurrency)

        async def run(src: Source) -> dict[Protocol, set[Proxy]]:
            async with sem:
                return await _fetch_one(session, src, timeout=timeout, health=health)

        tasks = [asyncio.create_task(run(s)) for s in sources]
        results = await asyncio.gather(*tasks, return_exceptions=False)

        for _src, parsed in zip(sources, results):
            for protocol, proxies in parsed.items():
                out.setdefault(protocol, set()).update(proxies)

    return out
