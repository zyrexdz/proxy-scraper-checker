from __future__ import annotations

import asyncio
import itertools
from collections.abc import Iterable
from dataclasses import dataclass
from enum import Enum
from typing import Callable

import aiohttp
from aiohttp_socks import ProxyConnector

from .parser import Proxy
from .protocols import Protocol
from .utils import TRANSPORT_ERRORS, proxy_url


class ProbeOutcome(str, Enum):
    """What a single target-site probe actually observed."""

    RESPONDED = "responded"  # an HTTP response with no configured block status
    BLOCKED = "blocked"  # an HTTP response with a block status
    NO_RESPONSE = "no_response"  # timeout or transport failure; outcome unknown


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


def targets_by_names(names: Iterable[str]) -> tuple[TargetSite, ...]:
    by_name = {s.name.lower(): s for s in DEFAULT_TARGETS}
    picked: list[TargetSite] = []
    for name in names:
        site = by_name.get(str(name).strip().lower())
        if site is not None and site not in picked:
            picked.append(site)
    return tuple(picked)


@dataclass
class FilterReport:
    """Per-proxy verdicts from the target-site filter.

    ``blocked`` means a block status was observed on at least one site.
    ``no_response`` means no block was seen but at least one probe failed to
    get any response, so the proxy is neither proven blocked nor proven usable.
    ``passing`` is the remaining set: every probe got a response that was not
    in the configured block codes. That is not a guarantee that the site works
    through the proxy.
    """

    passing: set[tuple[Proxy, Protocol]]
    blocked: set[tuple[Proxy, Protocol]]
    no_response: set[tuple[Proxy, Protocol]]


async def _test_one(
    proxy: Proxy,
    protocol: Protocol,
    site: TargetSite,
    *,
    timeout: float,
) -> ProbeOutcome:
    request_kwargs: dict = {}
    connector = None
    if protocol == Protocol.HTTP:
        request_kwargs["proxy"] = proxy_url(proxy, protocol)
    elif protocol in (Protocol.SOCKS4, Protocol.SOCKS5):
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
            if site.is_blocked(resp.status):
                return ProbeOutcome.BLOCKED
            return ProbeOutcome.RESPONDED
    except TRANSPORT_ERRORS:
        return ProbeOutcome.NO_RESPONSE


async def filter_targets(
    proxies: list[tuple[Proxy, Protocol]],
    sites: tuple[TargetSite, ...],
    *,
    concurrency: int = 100,
    timeout: float = 8.0,
    progress_cb: Callable[[int, int, int, int], None] | None = None,
) -> FilterReport:
    if not proxies or not sites:
        return FilterReport(passing=set(proxies), blocked=set(), no_response=set())

    total = len(proxies) * len(sites)
    completed = 0
    observed_blocked: set[tuple[Proxy, Protocol]] = set()
    observed_no_response: set[tuple[Proxy, Protocol]] = set()
    lock = asyncio.Lock()
    # Shared iterator instead of a materialized cross-product queue: a worker
    # pulls the next pair only when it is free, so memory stays flat.
    work = iter(itertools.product(proxies, sites))

    async def worker() -> None:
        nonlocal completed
        while True:
            try:
                entry, site = next(work)
            except StopIteration:
                return
            proxy, protocol = entry
            outcome = await _test_one(proxy, protocol, site, timeout=timeout)
            async with lock:
                completed += 1
                if outcome is ProbeOutcome.BLOCKED:
                    observed_blocked.add((proxy, protocol))
                elif outcome is ProbeOutcome.NO_RESPONSE:
                    observed_no_response.add((proxy, protocol))
                if progress_cb is not None:
                    blocked_now = len(observed_blocked)
                    missing_now = len(observed_no_response - observed_blocked)
                    progress_cb(completed, total, blocked_now, missing_now)

    workers = max(1, min(concurrency, total))
    tasks = [asyncio.create_task(worker()) for _ in range(workers)]
    try:
        await asyncio.gather(*tasks)
    except BaseException:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        raise
    no_response = observed_no_response - observed_blocked
    passing = set(proxies) - observed_blocked - no_response
    return FilterReport(passing=passing, blocked=observed_blocked, no_response=no_response)
