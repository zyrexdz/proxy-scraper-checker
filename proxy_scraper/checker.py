from __future__ import annotations

import asyncio
import time
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Callable

import aiohttp
from aiohttp_socks import ProxyConnector

from .anonymity import Anonymity, classify_anonymity
from .geo import lookup_countries
from .parser import Proxy
from .protocols import Protocol
from .utils import proxy_url

JUDGES: tuple[str, ...] = (
    "http://api.ipify.org",
    "http://checkip.amazonaws.com",
    "http://ifconfig.me/ip",
    "https://api.ipify.org",
    "https://ifconfig.io/ip",
)

SAMPLES_PER_CHECK: int = 2

LATENCY_VARIANCE_MULTIPLIER: float = 2.5


@dataclass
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


def _connector_for(protocol: Protocol, proxy: Proxy) -> aiohttp.BaseConnector | None:
    if protocol == Protocol.HTTP:
        return None
    if protocol in (Protocol.SOCKS4, Protocol.SOCKS5):
        return ProxyConnector.from_url(proxy_url(proxy, protocol))
    raise ValueError(f"unsupported protocol: {protocol}")


def _session_for(proxy: Proxy, protocol: Protocol) -> aiohttp.ClientSession:
    connector = _connector_for(protocol, proxy)
    if connector is None:
        return aiohttp.ClientSession()
    return aiohttp.ClientSession(connector=connector)


async def _sample_judge(
    proxy: Proxy,
    protocol: Protocol,
    judge_url: str,
    *,
    timeout: float,
    session: aiohttp.ClientSession | None = None,
) -> float:
    start = time.perf_counter()
    own_session = session is None
    active_session: aiohttp.ClientSession = session if session is not None else _session_for(proxy, protocol)
    request_kwargs: dict = {}
    if protocol == Protocol.HTTP:
        request_kwargs["proxy"] = proxy_url(proxy, protocol)
    try:
        async with active_session.get(
            judge_url,
            timeout=aiohttp.ClientTimeout(total=timeout, connect=min(3.0, timeout)),
            allow_redirects=False,
            **request_kwargs,
        ) as resp:
            if resp.status != 200:
                return float("inf")
            await resp.read()
    except (asyncio.TimeoutError, aiohttp.ClientError, OSError, ValueError):
        return float("inf")
    finally:
        if own_session:
            await active_session.close()
    return (time.perf_counter() - start) * 1000.0


async def _check_proxy(
    proxy: Proxy,
    protocol: Protocol,
    *,
    timeout: float,
    retries: int,
    judge_offset: int = 0,
) -> CheckResult:
    samples: list[float] = []
    attempts = max(SAMPLES_PER_CHECK, retries)
    session = _session_for(proxy, protocol)
    try:
        for attempt in range(attempts):
            judge_url = JUDGES[(judge_offset + attempt) % len(JUDGES)]
            elapsed = await _sample_judge(proxy, protocol, judge_url, timeout=timeout, session=session)
            if elapsed != float("inf"):
                samples.append(elapsed)
                if len(samples) >= SAMPLES_PER_CHECK:
                    break
    finally:
        await session.close()

    if not samples:
        return CheckResult(proxy=proxy, protocol=protocol, ok=False)

    best = min(samples)
    worst = max(samples)
    if len(samples) > 1 and worst > best * LATENCY_VARIANCE_MULTIPLIER:
        return CheckResult(proxy=proxy, protocol=protocol, ok=False, samples_ms=tuple(samples))

    return CheckResult(
        proxy=proxy,
        protocol=protocol,
        latency_ms=best,
        samples_ms=tuple(samples),
        ok=True,
    )


async def check_all(
    proxies: dict[Protocol, set[Proxy]],
    *,
    concurrency: int = 200,
    timeout: float = 8.0,
    retries: int = 2,
    progress_cb: Callable[[int, int], None] | None = None,
) -> list[CheckResult]:
    work: list[tuple[Proxy, Protocol]] = []
    for proto, items in proxies.items():
        for p in items:
            work.append((p, proto))
    if not work:
        return []

    total = len(work)
    results: list[CheckResult] = []
    lock = asyncio.Lock()
    completed = 0

    async def worker(index: int, queue: asyncio.Queue) -> None:
        nonlocal completed
        while True:
            try:
                proxy, protocol = queue.get_nowait()
            except asyncio.QueueEmpty:
                return
            res = await _check_proxy(
                proxy,
                protocol,
                timeout=timeout,
                retries=retries,
                judge_offset=index,
            )
            async with lock:
                results.append(res)
                completed += 1
                if progress_cb is not None:
                    progress_cb(completed, total)
            queue.task_done()

    queue: asyncio.Queue = asyncio.Queue()
    for item in work:
        queue.put_nowait(item)

    worker_count = max(1, min(concurrency, total))
    tasks = [asyncio.create_task(worker(i, queue)) for i in range(worker_count)]
    await asyncio.gather(*tasks)
    return results


async def enrich_results(
    results: Iterable[CheckResult],
    *,
    anonymity: bool = True,
    geo: bool = True,
    geo_concurrency: int = 4,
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

    async def run(r: CheckResult) -> None:
        async with sem:
            r.anonymity = await classify_anonymity(r.proxy, r.protocol)

    await asyncio.gather(*(run(r) for r in results))


async def _annotate_geo(results: list[CheckResult], *, concurrency: int) -> None:
    by_ip = {r.proxy.ip: r for r in results}
    countries = await lookup_countries(list(by_ip.keys()), concurrency=concurrency)
    for ip, country in countries.items():
        if ip in by_ip:
            by_ip[ip].country = country
