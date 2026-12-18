from __future__ import annotations

import asyncio
import contextlib
import socket
import struct
import time
from collections.abc import Iterable
from dataclasses import dataclass, field
from ipaddress import ip_address
from typing import Callable, TypeVar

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
    "http://icanhazip.com",
    "http://ident.me",
)

SAMPLES_PER_CHECK: int = 2
LATENCY_VARIANCE_MULTIPLIER: float = 2.5
LATENCY_VARIANCE_FLOOR_MS: float = 150.0
JUDGE_ATTEMPT_TIMEOUT: float = 1.5
INF = float("inf")
T = TypeVar("T")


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


def _is_ip(raw: bytes) -> bool:
    text = raw.decode("ascii", "ignore").strip()
    if not text:
        return False
    try:
        ip_address(text)
    except ValueError:
        return False
    return True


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
            timeout=aiohttp.ClientTimeout(total=timeout, connect=min(2.5, timeout)),
            allow_redirects=False,
            **request_kwargs,
        ) as resp:
            if resp.status != 200:
                return INF
            body = await resp.read()
            if not _is_ip(body):
                return INF
    except (asyncio.TimeoutError, aiohttp.ClientError, OSError, ValueError):
        return INF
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
    session = _session_for(proxy, protocol)
    deadline = time.monotonic() + timeout
    try:
        for judge_index in range(len(JUDGES)):
            if len(samples) >= SAMPLES_PER_CHECK:
                break
            remaining = deadline - time.monotonic()
            if remaining <= 0.05:
                break
            judge_url = JUDGES[(judge_offset + judge_index) % len(JUDGES)]
            for _ in range(SAMPLES_PER_CHECK - len(samples)):
                remaining = deadline - time.monotonic()
                if remaining <= 0.05:
                    break
                attempt_timeout = min(JUDGE_ATTEMPT_TIMEOUT, remaining)
                elapsed = await _sample_judge(
                    proxy, protocol, judge_url, timeout=attempt_timeout, session=session
                )
                if elapsed == INF:
                    break
                samples.append(elapsed)
    finally:
        await session.close()

    if not samples:
        return CheckResult(proxy=proxy, protocol=protocol, ok=False)

    best = min(samples)
    worst = max(samples)
    if (
        len(samples) > 1
        and worst > best * LATENCY_VARIANCE_MULTIPLIER
        and (worst - best) > LATENCY_VARIANCE_FLOOR_MS
    ):
        return CheckResult(proxy=proxy, protocol=protocol, ok=False, samples_ms=tuple(samples))

    return CheckResult(
        proxy=proxy,
        protocol=protocol,
        latency_ms=best,
        samples_ms=tuple(samples),
        ok=True,
    )


async def _run_pool(
    items: list,
    handler: Callable,
    *,
    concurrency: int,
    progress_cb: Callable[[int, int], None] | None = None,
    on_result: Callable[[T], None] | None = None,
) -> list:
    if not items:
        return []
    total = len(items)
    queue: asyncio.Queue = asyncio.Queue()
    for item in items:
        queue.put_nowait(item)
    results: list = []
    lock = asyncio.Lock()
    completed = 0
    worker_count = max(1, min(concurrency, total))

    async def worker(index: int) -> None:
        nonlocal completed
        while True:
            try:
                item = queue.get_nowait()
            except asyncio.QueueEmpty:
                return
            result = await handler(item, index)
            async with lock:
                results.append(result)
                completed += 1
                if on_result is not None:
                    on_result(result)
                if progress_cb is not None:
                    progress_cb(completed, total)
            queue.task_done()

    await asyncio.gather(*(worker(i) for i in range(worker_count)))
    return results


_RESET_CLOSE = struct.pack("hh", 1, 0)


async def tcp_reachable(proxy: Proxy, timeout: float) -> bool:
    family = socket.AF_INET6 if ":" in proxy.ip else socket.AF_INET
    sock = socket.socket(family, socket.SOCK_STREAM)
    sock.setblocking(False)
    with contextlib.suppress(OSError):
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, _RESET_CLOSE)
    loop = asyncio.get_running_loop()
    try:
        await asyncio.wait_for(loop.sock_connect(sock, (proxy.ip, proxy.port)), timeout)
    except (OSError, asyncio.TimeoutError, ValueError):
        return False
    finally:
        with contextlib.suppress(OSError):
            sock.close()
    return True


async def prefilter(
    proxies: dict[Protocol, set[Proxy]],
    *,
    concurrency: int = 3000,
    timeout: float = 0.7,
    progress_cb: Callable[[int, int, int], None] | None = None,
) -> dict[Protocol, set[Proxy]]:
    unique: dict[tuple[str, int], Proxy] = {}
    for items in proxies.values():
        for proxy in items:
            unique.setdefault((proxy.ip, proxy.port), proxy)
    targets = list(unique.values())
    if not targets:
        return {proto: set() for proto in proxies}

    alive: set[tuple[str, int]] = set()
    done = 0
    lock = asyncio.Lock()
    total = len(targets)

    async def handler(proxy: Proxy, _index: int) -> tuple[Proxy, bool]:
        nonlocal done
        ok = await tcp_reachable(proxy, timeout)
        async with lock:
            done += 1
            if ok:
                alive.add((proxy.ip, proxy.port))
            if progress_cb is not None:
                progress_cb(done, total, len(alive))
        return proxy, ok

    await _run_pool(targets, handler, concurrency=concurrency)
    return {proto: {p for p in items if (p.ip, p.port) in alive} for proto, items in proxies.items()}


async def check_all(
    proxies: dict[Protocol, set[Proxy]],
    *,
    concurrency: int = 200,
    timeout: float = 8.0,
    retries: int = 2,
    progress_cb: Callable[[int, int], None] | None = None,
    on_result: Callable[[CheckResult], None] | None = None,
) -> list[CheckResult]:
    work: list[tuple[Proxy, Protocol]] = []
    for proto, items in proxies.items():
        for p in items:
            work.append((p, proto))
    if not work:
        return []

    async def handler(item: tuple[Proxy, Protocol], index: int) -> CheckResult:
        proxy, protocol = item
        return await _check_proxy(
            proxy,
            protocol,
            timeout=timeout,
            retries=retries,
            judge_offset=index,
        )

    return await _run_pool(
        work, handler, concurrency=concurrency, progress_cb=progress_cb, on_result=on_result
    )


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
