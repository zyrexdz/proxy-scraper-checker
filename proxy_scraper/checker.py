"""Async proxy validator — tuned for large lists (100k–500k+)."""

from __future__ import annotations

import asyncio
import contextlib
import time
from collections.abc import Awaitable, Iterable
from dataclasses import dataclass, field
from ipaddress import ip_address
from typing import Callable, TypeVar

import aiohttp

from .anonymity import Anonymity, _direct_own_ip, classify_anonymity
from .geo import lookup_countries
from .parser import Proxy
from .protocols import Protocol
from .utils import cap_to_fd_limit, proxy_url, socks_connector

JUDGES: tuple[str, ...] = (
    "http://api.ipify.org/",
    "http://checkip.amazonaws.com/",
    "http://ifconfig.me/ip",
    "http://icanhazip.com/",
    "https://api.ipify.org/",
)

SAMPLES_PER_CHECK: int = 2
LATENCY_VARIANCE_MULTIPLIER: float = 2.5
LATENCY_VARIANCE_FLOOR_MS: float = 500.0
TCP_PREFILTER_TIMEOUT: float = 2.5

@dataclass(slots=True)
class CheckResult:
    proxy: Proxy
    protocol: Protocol
    latency_ms: float = 0.0
    samples_ms: tuple[float, ...] = field(default_factory=tuple)
    anonymity: Anonymity = Anonymity.UNKNOWN
    country: str = ""
    ok: bool = False

    def to_dict(self) -> dict:
        return {
            "ip": self.proxy.ip,
            "port": self.proxy.port,
            "protocol": self.protocol.value,
            "user": self.proxy.user,
            "passwd": self.proxy.passwd,
            "latency_ms": round(self.latency_ms, 1),
            "samples_ms": [round(s, 1) for s in self.samples_ms],
            "anonymity": self.anonymity.value,
            "country": self.country,
        }


def _looks_like_ip(body: bytes) -> bool:
    """True only if the whole body is one IPv4/IPv6 address (block pages are not)."""
    try:
        ip_address(body.decode("ascii").strip())
    except ValueError:
        return False
    return True


async def tcp_alive(proxy: Proxy, *, timeout: float = TCP_PREFILTER_TIMEOUT) -> bool:
    try:
        conn = asyncio.open_connection(proxy.ip, proxy.port)
        _reader, writer = await asyncio.wait_for(conn, timeout=timeout)
        writer.close()
        with contextlib.suppress(Exception):
            await writer.wait_closed()
        return True
    except (asyncio.TimeoutError, OSError, ConnectionError):
        return False


_T = TypeVar("_T")


async def _run_pool(items: list[_T], workers: int, fn: Callable[[_T], Awaitable[None]]) -> None:
    """Run ``fn`` over ``items`` with a fixed set of workers (no task per item)."""
    queue = iter(items)

    async def worker() -> None:
        for item in queue:
            await fn(item)

    await asyncio.gather(*(worker() for _ in range(max(1, min(workers, len(items))))))


async def tcp_prefilter(
    work: list[tuple[Proxy, Protocol]],
    *,
    concurrency: int = 3000,
    timeout: float = TCP_PREFILTER_TIMEOUT,
    progress_cb: Callable[[int, int], None] | None = None,
) -> list[tuple[Proxy, Protocol]]:
    """Drop entries whose port is closed. Each ip:port is probed once.

    ``progress_cb`` receives (entries dropped so far, total entries).
    """
    if not work:
        return []
    by_addr: dict[tuple[str, int], list[tuple[Proxy, Protocol]]] = {}
    for entry in work:
        by_addr.setdefault((entry[0].ip, entry[0].port), []).append(entry)
    kept: list[tuple[Proxy, Protocol]] = []
    dropped = 0

    async def one(entries: list[tuple[Proxy, Protocol]]) -> None:
        nonlocal dropped
        if await tcp_alive(entries[0][0], timeout=timeout):
            kept.extend(entries)
            return
        dropped += len(entries)
        if progress_cb is not None:
            progress_cb(dropped, len(work))

    await _run_pool(list(by_addr.values()), cap_to_fd_limit(concurrency), one)
    return kept


async def _sample_judge(
    proxy: Proxy,
    protocol: Protocol,
    judge_url: str,
    *,
    timeout: float,
) -> float:
    start = time.perf_counter()
    try:
        connector: aiohttp.BaseConnector
        kwargs: dict = {"allow_redirects": False}
        if protocol == Protocol.HTTP:
            connector = aiohttp.TCPConnector(ssl=False, force_close=True)
            kwargs["proxy"] = proxy_url(proxy, protocol)
        else:
            connector = socks_connector(proxy, protocol)
        # Only a total budget: a shorter connect limit would also cover the SOCKS
        # handshake / CONNECT tunnel and reject slow but working proxies.
        async with aiohttp.ClientSession(
            connector=connector, timeout=aiohttp.ClientTimeout(total=timeout)
        ) as session, session.get(judge_url, **kwargs) as resp:
            if resp.status != 200 or not _looks_like_ip(await resp.content.read(128)):
                return float("inf")
    except Exception:
        # Dead proxies fail in many ways; python-socks ProxyError is a bare Exception.
        return float("inf")
    return (time.perf_counter() - start) * 1000.0


async def _check_proxy(
    proxy: Proxy,
    protocol: Protocol,
    *,
    timeout: float,
    retries: int,
    fast: bool = False,
    max_latency_ms: float | None = None,
    judge_offset: int = 0,
) -> CheckResult:
    """``retries`` is how many failed requests are tolerated beyond the first."""
    n_samples = 1 if fast else SAMPLES_PER_CHECK
    attempts = 1 if fast else max(n_samples, retries + 1)
    samples: list[float] = []

    for attempt in range(attempts):
        # Give up once the remaining attempts cannot produce enough samples.
        if n_samples - len(samples) > attempts - attempt:
            break
        judge_url = JUDGES[(judge_offset + attempt) % len(JUDGES)]
        elapsed = await _sample_judge(proxy, protocol, judge_url, timeout=timeout)
        if elapsed != float("inf"):
            samples.append(elapsed)
            if len(samples) >= n_samples:
                break

    result = CheckResult(proxy=proxy, protocol=protocol, samples_ms=tuple(samples))
    if len(samples) < n_samples:
        return result
    best, worst = min(samples), max(samples)
    result.latency_ms = best
    too_slow = max_latency_ms is not None and best > max_latency_ms
    flaky = worst > max(best * LATENCY_VARIANCE_MULTIPLIER, best + LATENCY_VARIANCE_FLOOR_MS)
    result.ok = not (too_slow or flaky)
    return result


async def check_all(
    proxies: dict[Protocol, set[Proxy]],
    *,
    concurrency: int = 200,
    timeout: float = 8.0,
    retries: int = 2,
    progress_cb: Callable[[int, int], None] | None = None,
    result_cb: Callable[[CheckResult], None] | None = None,
    fast: bool = False,
    tcp_prefilter_enabled: bool = False,
    tcp_concurrency: int = 3000,
    tcp_timeout: float = TCP_PREFILTER_TIMEOUT,
    max_latency_ms: float | None = None,
) -> list[CheckResult]:
    """Check every proxy. Entries dropped by the prefilter get no result.

    ``progress_cb`` counts them as done, so ``total`` stays constant.
    """
    work = [(p, proto) for proto, items in proxies.items() for p in items]
    total = len(work)
    if tcp_prefilter_enabled:
        work = await tcp_prefilter(
            work,
            concurrency=tcp_concurrency,
            timeout=min(tcp_timeout, timeout),
            progress_cb=progress_cb,
        )
    completed = total - len(work)
    results: list[CheckResult] = []

    async def run(item: tuple[int, tuple[Proxy, Protocol]]) -> None:
        nonlocal completed
        index, (proxy, protocol) = item
        res = await _check_proxy(
            proxy,
            protocol,
            timeout=timeout,
            retries=retries,
            fast=fast,
            max_latency_ms=max_latency_ms,
            judge_offset=index,  # spread load so one judge is not rate-limited
        )
        results.append(res)
        completed += 1
        if result_cb is not None:
            result_cb(res)
        if progress_cb is not None:
            progress_cb(completed, total)

    await _run_pool(list(enumerate(work)), cap_to_fd_limit(concurrency), run)
    return results


async def enrich_results(
    results: Iterable[CheckResult],
    *,
    anonymity: bool = True,
    geo: bool = True,
    geo_concurrency: int = 50,
) -> list[CheckResult]:
    working = [r for r in results if r.ok]
    if not working:
        return list(results)
    if anonymity:
        await _annotate_anonymity(working)
    if geo:
        await _annotate_geo(working, concurrency=geo_concurrency)
    return list(results)


async def _annotate_anonymity(results: list[CheckResult]) -> None:
    sem = asyncio.Semaphore(80)

    own_ip = await _direct_own_ip()

    async def run(r: CheckResult) -> None:
        async with sem:
            r.anonymity = await classify_anonymity(r.proxy, r.protocol, own_ip=own_ip)

    await asyncio.gather(*(run(r) for r in results))


async def _annotate_geo(results: list[CheckResult], *, concurrency: int) -> None:
    by_ip = {r.proxy.ip: r for r in results}
    countries = await lookup_countries(list(by_ip.keys()), concurrency=concurrency)
    for ip, country in countries.items():
        if ip in by_ip:
            by_ip[ip].country = country
