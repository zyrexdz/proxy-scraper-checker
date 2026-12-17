from __future__ import annotations

import asyncio
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Callable

import aiohttp

from .parser import Proxy
from .protocols import Protocol
from .utils import proxy_url


@dataclass(frozen=True)
class TargetSite:
    name: str
    url: str
    block_codes: frozenset[int] = frozenset({403, 429})

    def is_blocked(self, code: int) -> bool:
        return code in self.block_codes or code >= 500


DEFAULT_TARGETS: tuple[TargetSite, ...] = (
    TargetSite("Cloudflare", "https://cloudflare.com/"),
    TargetSite("Discord", "https://discord.com/"),
    TargetSite("Steam", "https://store.steampowered.com/"),
    TargetSite("Twitch", "https://www.twitch.tv/"),
    TargetSite("Google", "https://www.google.com/"),
    TargetSite("Netflix", "https://www.netflix.com/"),
    TargetSite("Amazon", "https://www.amazon.com/"),
    TargetSite("Instagram", "https://www.instagram.com/"),
    TargetSite("Twitter/X", "https://x.com/"),
    TargetSite("Spotify", "https://www.spotify.com/"),
    TargetSite("Riot Games", "https://www.riotgames.com/"),
    TargetSite("Epic Games", "https://www.epicgames.com/"),
    TargetSite("YouTube", "https://www.youtube.com/"),
    TargetSite("Reddit", "https://www.reddit.com/"),
    TargetSite("GitHub", "https://github.com/"),
)


def all_targets() -> tuple[TargetSite, ...]:
    return DEFAULT_TARGETS


def targets_by_names(names: Iterable[str]) -> tuple[TargetSite, ...]:
    by_name = {s.name: s for s in DEFAULT_TARGETS}
    return tuple(by_name[n] for n in names if n in by_name)


async def _test_one(
    proxy: Proxy,
    protocol: Protocol,
    site: TargetSite,
    *,
    timeout: float,
) -> bool:
    request_kwargs: dict = {}
    connector = None
    if protocol == Protocol.HTTP:
        request_kwargs["proxy"] = proxy_url(proxy, protocol)
    elif protocol in (Protocol.SOCKS4, Protocol.SOCKS5):
        from aiohttp_socks import ProxyConnector

        connector = ProxyConnector.from_url(proxy_url(proxy, protocol))
    try:
        async with (
            aiohttp.ClientSession(connector=connector) as session,
            session.get(
                site.url,
                timeout=aiohttp.ClientTimeout(total=timeout, connect=min(4.0, timeout)),
                allow_redirects=True,
                headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"},
                **request_kwargs,
            ) as resp,
        ):
            return not site.is_blocked(resp.status)
    except (aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError):
        return False


async def filter_targets(
    proxies: list[tuple[Proxy, Protocol]],
    sites: tuple[TargetSite, ...],
    *,
    concurrency: int = 100,
    timeout: float = 8.0,
    progress_cb: Callable[[int, int], None] | None = None,
) -> set[tuple[Proxy, Protocol]]:
    if not proxies or not sites:
        return set(proxies)

    work = [(proxy, proto, site) for (proxy, proto) in proxies for site in sites]
    total = len(work)
    completed = 0
    fail: set[tuple[Proxy, Protocol]] = set()
    lock = asyncio.Lock()
    queue: asyncio.Queue = asyncio.Queue()
    for item in work:
        queue.put_nowait(item)

    async def worker() -> None:
        nonlocal completed
        while True:
            try:
                proxy, protocol, site = queue.get_nowait()
            except asyncio.QueueEmpty:
                return
            ok = await _test_one(proxy, protocol, site, timeout=timeout)
            async with lock:
                completed += 1
                if not ok:
                    fail.add((proxy, protocol))
                if progress_cb is not None:
                    progress_cb(completed, total)
            queue.task_done()

    workers = max(1, min(concurrency, total))
    await asyncio.gather(*(worker() for _ in range(workers)))
    return set(proxies) - fail
