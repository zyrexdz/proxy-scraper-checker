from __future__ import annotations

import asyncio
import contextlib
import socket
import struct
import time
from collections.abc import Iterable
from dataclasses import dataclass, field
from ipaddress import ip_address, ip_network
from typing import Callable, TypeVar

import aiohttp
from aiohttp_socks import ProxyConnector
from aiohttp_socks import ProxyError as SocksProxyError

from .anonymity import Anonymity, classify_anonymity
from .geo import lookup_countries
from .parser import Proxy
from .protocols import Protocol
from .utils import TRANSPORT_ERRORS, proxy_url, read_body

JUDGES: tuple[str, ...] = (
    "http://api.ipify.org",
    "http://checkip.amazonaws.com",
    "http://ifconfig.me/ip",
    "https://api.ipify.org",
    "https://ifconfig.io/ip",
    "http://icanhazip.com",
    "http://ident.me",
)

_CDN_RANGES: tuple[str, ...] = (
    "173.245.48.0/20",
    "103.21.244.0/22",
    "103.22.200.0/22",
    "103.31.4.0/22",
    "141.101.64.0/18",
    "108.162.192.0/18",
    "190.93.240.0/20",
    "188.114.96.0/20",
    "197.234.240.0/22",
    "198.41.128.0/17",
    "162.158.0.0/15",
    "104.16.0.0/13",
    "104.24.0.0/14",
    "172.64.0.0/13",
    "131.0.72.0/22",
    "2400:cb00::/32",
    "2606:4700::/32",
    "2803:f800::/32",
    "2405:b500::/32",
    "2405:8100::/32",
    "2a06:98c0::/29",
    "2c0f:f248::/32",
)
_CDN_NETS = tuple(ip_network(cidr) for cidr in _CDN_RANGES)

SAMPLES_PER_CHECK: int = 2
LATENCY_VARIANCE_MULTIPLIER: float = 2.5
LATENCY_VARIANCE_FLOOR_MS: float = 150.0
JUDGE_ATTEMPT_TIMEOUT: float = 1.5
HTTPS_TIMEOUT: float = 4.0
_ANSWER_BYTES: int = 64
_OWN_IPS_TTL: float = 600.0
INF = float("inf")
T = TypeVar("T")

_OWN_IP_URLS: tuple[str, ...] = (
    "http://api.ipify.org",
    "http://checkip.amazonaws.com",
    "http://ifconfig.me/ip",
    "http://icanhazip.com",
)
_own_ips: set[str] | None = None
_own_ips_at: float = 0.0


def _is_ip(raw: bytes) -> bool:
    return bool(_public_ip(raw.decode("ascii", "ignore")))


def _public_ip(text: str) -> str:
    try:
        addr = ip_address(text.strip())
    except ValueError:
        return ""
    return str(addr) if addr.is_global else ""


def _normalize_reject(reject_ips: Iterable[str] | None) -> frozenset[str]:
    if not reject_ips:
        return frozenset()
    return frozenset(filter(None, (_public_ip(value) for value in reject_ips)))


async def own_ips(*, timeout: float = 5.0, refresh: bool = False) -> set[str]:
    global _own_ips, _own_ips_at
    fresh = _own_ips is not None and (time.monotonic() - _own_ips_at) < _OWN_IPS_TTL
    if fresh and not refresh:
        return _own_ips or set()
    found: set[str] = set()
    for url in _OWN_IP_URLS:
        try:
            async with (
                aiohttp.ClientSession() as session,
                session.get(url, timeout=aiohttp.ClientTimeout(total=timeout), allow_redirects=False) as resp,
            ):
                if resp.status != 200:
                    continue
                normalized = _public_ip((await read_body(resp, _ANSWER_BYTES)).decode("ascii", "ignore"))
                if normalized:
                    found.add(normalized)
        except TRANSPORT_ERRORS:
            continue
    if found:
        _own_ips = found
        _own_ips_at = time.monotonic()
        return found
    return set()


@dataclass
class CheckResult:
    proxy: Proxy
    protocol: Protocol
    latency_ms: float = 0.0
    samples_ms: tuple[float, ...] = field(default_factory=tuple)
    anonymity: Anonymity = Anonymity.UNKNOWN
    country: str = ""
    ok: bool = False
    reason: str = ""
    baseline_known: bool = True

    def to_dict(self) -> dict:
        return {
            "ip": self.proxy.ip,
            "port": self.proxy.port,
            "protocol": self.protocol.value,
            "verified": self.ok,
            "reason": self.reason,
            "latency_ms": round(self.latency_ms, 1) if self.samples_ms or self.ok else None,
            "samples": len(self.samples_ms),
            "samples_ms": [round(s, 1) for s in self.samples_ms],
            "anonymity": self.anonymity.value,
            "country": self.country,
            "country_of": "listed_address",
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


def _is_cdn_ip(text: str) -> bool:
    try:
        addr = ip_address(text)
    except ValueError:
        return False
    return any(addr in net for net in _CDN_NETS if addr.version == net.version)


async def _sample_judge(
    proxy: Proxy,
    protocol: Protocol,
    judge_url: str,
    *,
    timeout: float,
    session: aiohttp.ClientSession | None = None,
    reject_ips: set[str] | None = None,
) -> float:
    start = time.perf_counter()
    own_session = session is None
    active_session: aiohttp.ClientSession = session if session is not None else _session_for(proxy, protocol)
    request_kwargs: dict = {}
    if protocol == Protocol.HTTP:
        request_kwargs["proxy"] = proxy_url(proxy, protocol)
    reject = _normalize_reject(reject_ips)
    try:
        async with active_session.get(
            judge_url,
            timeout=aiohttp.ClientTimeout(total=timeout, connect=min(2.5, timeout)),
            allow_redirects=False,
            **request_kwargs,
        ) as resp:
            if resp.status != 200:
                return INF
            raw = await read_body(resp, _ANSWER_BYTES)
            answer = _public_ip(raw.decode("ascii", "ignore"))
            if not answer or answer in reject or _is_cdn_ip(answer):
                return INF
    except TRANSPORT_ERRORS:
        return INF
    finally:
        if own_session:
            await active_session.close()
    return (time.perf_counter() - start) * 1000.0


HTTPS_JUDGE = "https://api.ipify.org"


async def _verify_https(
    proxy: Proxy,
    protocol: Protocol,
    *,
    timeout: float,
    session: aiohttp.ClientSession | None = None,
    reject_ips: set[str] | None = None,
) -> bool:
    own_session = session is None
    active_session: aiohttp.ClientSession = session if session is not None else _session_for(proxy, protocol)
    request_kwargs: dict = {}
    if protocol == Protocol.HTTP:
        request_kwargs["proxy"] = proxy_url(proxy, protocol)
    reject = _normalize_reject(reject_ips)
    try:
        async with active_session.get(
            HTTPS_JUDGE,
            timeout=aiohttp.ClientTimeout(total=timeout, connect=min(3.0, timeout)),
            allow_redirects=False,
            **request_kwargs,
        ) as resp:
            if resp.status != 200:
                return False
            raw = await read_body(resp, _ANSWER_BYTES)
            answer = _public_ip(raw.decode("ascii", "ignore"))
            if not answer:
                return False
            return answer not in reject and not _is_cdn_ip(answer)
    except TRANSPORT_ERRORS:
        return False
    finally:
        if own_session:
            await active_session.close()


async def _check_proxy(
    proxy: Proxy,
    protocol: Protocol,
    *,
    timeout: float,
    retries: int,
    judge_offset: int = 0,
    reject_ips: set[str] | None = None,
    shared_session: aiohttp.ClientSession | None = None,
) -> CheckResult:
    own_session = shared_session is None
    session = shared_session if shared_session is not None else _session_for(proxy, protocol)
    baseline_known = bool(reject_ips)
    deadline = time.monotonic() + timeout
    reserve = min(HTTPS_TIMEOUT, timeout / 3.0)
    sample_deadline = deadline - reserve
    required = 1 if retries <= 0 else SAMPLES_PER_CHECK
    max_attempts = max(1, retries + 1)
    samples: list[float] = []
    attempts = 0
    try:
        for judge_index in range(len(JUDGES)):
            if len(samples) >= required or attempts >= max_attempts:
                break
            if sample_deadline - time.monotonic() <= 0.05:
                break
            judge_url = JUDGES[(judge_offset + judge_index) % len(JUDGES)]
            while len(samples) < required and attempts < max_attempts:
                remaining = sample_deadline - time.monotonic()
                if remaining <= 0.05:
                    break
                attempts += 1
                attempt_timeout = min(JUDGE_ATTEMPT_TIMEOUT, remaining)
                try:
                    elapsed = await asyncio.wait_for(
                        _sample_judge(
                            proxy,
                            protocol,
                            judge_url,
                            timeout=attempt_timeout,
                            session=session,
                            reject_ips=reject_ips,
                        ),
                        timeout=attempt_timeout + 0.05,
                    )
                except asyncio.TimeoutError:
                    break
                if elapsed == INF:
                    break
                samples.append(elapsed)

        if len(samples) < required:
            return CheckResult(
                proxy=proxy,
                protocol=protocol,
                samples_ms=tuple(samples),
                ok=False,
                reason="no_answer" if not samples else "insufficient_samples",
                baseline_known=baseline_known,
            )

        budget = deadline - time.monotonic()
        if budget <= 0.05:
            return CheckResult(
                proxy=proxy,
                protocol=protocol,
                samples_ms=tuple(samples),
                ok=False,
                reason="timeout",
                baseline_known=baseline_known,
            )
        verify_timeout = min(HTTPS_TIMEOUT, budget)
        try:
            verified = await asyncio.wait_for(
                _verify_https(
                    proxy, protocol, timeout=verify_timeout, session=session, reject_ips=reject_ips
                ),
                timeout=verify_timeout + 0.05,
            )
        except asyncio.TimeoutError:
            verified = False
        if not verified:
            return CheckResult(
                proxy=proxy,
                protocol=protocol,
                samples_ms=tuple(samples),
                ok=False,
                reason="tls",
                baseline_known=baseline_known,
            )

        best = min(samples)
        worst = max(samples)
        if (
            len(samples) > 1
            and worst > best * LATENCY_VARIANCE_MULTIPLIER
            and (worst - best) > LATENCY_VARIANCE_FLOOR_MS
        ):
            return CheckResult(
                proxy=proxy,
                protocol=protocol,
                samples_ms=tuple(samples),
                ok=False,
                reason="variance",
                baseline_known=baseline_known,
            )

        return CheckResult(
            proxy=proxy,
            protocol=protocol,
            latency_ms=best,
            samples_ms=tuple(samples),
            ok=True,
            reason="ok",
            baseline_known=baseline_known,
        )
    finally:
        if own_session:
            await session.close()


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
    work = iter(items)
    results: list = []
    lock = asyncio.Lock()
    completed = 0
    worker_count = max(1, min(concurrency, total))

    async def worker(index: int) -> None:
        nonlocal completed
        while True:
            try:
                item = next(work)
            except StopIteration:
                return
            result = await handler(item, index)
            async with lock:
                results.append(result)
                completed += 1
                if on_result is not None:
                    on_result(result)
                if progress_cb is not None:
                    progress_cb(completed, total)

    workers = [asyncio.create_task(worker(i)) for i in range(worker_count)]
    try:
        await asyncio.gather(*workers)
    except BaseException:
        for task in workers:
            task.cancel()
        await asyncio.gather(*workers, return_exceptions=True)
        raise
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
    except (OSError, asyncio.TimeoutError, ValueError, SocksProxyError):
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
    reject_ips: set[str] | None = None,
) -> list[CheckResult]:
    work: list[tuple[Proxy, Protocol]] = []
    for proto, items in proxies.items():
        for p in items:
            work.append((p, proto))
    if not work:
        return []

    reject = reject_ips if reject_ips is not None else await own_ips()

    shared: aiohttp.ClientSession | None = None
    if any(protocol == Protocol.HTTP for _proxy, protocol in work):
        connector = aiohttp.TCPConnector(limit=max(100, concurrency * 2), force_close=True)
        shared = aiohttp.ClientSession(connector=connector, timeout=aiohttp.ClientTimeout(total=None))

    async def handler(item: tuple[Proxy, Protocol], index: int) -> CheckResult:
        proxy, protocol = item
        return await _check_proxy(
            proxy,
            protocol,
            timeout=timeout,
            retries=retries,
            judge_offset=index,
            reject_ips=reject,
            shared_session=shared if protocol == Protocol.HTTP else None,
        )

    try:
        return await _run_pool(
            work, handler, concurrency=concurrency, progress_cb=progress_cb, on_result=on_result
        )
    finally:
        if shared is not None:
            await shared.close()


async def enrich_results(
    results: Iterable[CheckResult],
    *,
    anonymity: bool = True,
    geo: bool = True,
    geo_concurrency: int = 4,
) -> list[CheckResult]:
    items = list(results)
    working = [r for r in items if r.ok]
    if not working:
        return items

    if anonymity:
        await _annotate_anonymity(working)

    if geo:
        await _annotate_geo(working, concurrency=geo_concurrency)

    return items


async def _annotate_anonymity(results: list[CheckResult]) -> None:
    work = iter(results)

    async def worker() -> None:
        while True:
            try:
                row = next(work)
            except StopIteration:
                return
            row.anonymity = await classify_anonymity(row.proxy, row.protocol)

    workers = max(1, min(80, len(results)))
    await asyncio.gather(*(worker() for _ in range(workers)))


async def _annotate_geo(results: list[CheckResult], *, concurrency: int) -> None:
    by_ip: dict[str, list[CheckResult]] = {}
    for result in results:
        by_ip.setdefault(result.proxy.ip, []).append(result)
    countries = await lookup_countries(list(by_ip), concurrency=concurrency)
    for ip, rows in by_ip.items():
        country = countries.get(ip, "")
        for row in rows:
            row.country = country
