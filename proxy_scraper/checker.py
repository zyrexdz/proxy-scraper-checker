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

# Cloudflare edge ranges (https://www.cloudflare.com/ips). Free "proxies" that
# land on one of these are not proxies at all: the edge answers the request
# itself and reports either our own IP or a Cloudflare address. Reject them.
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
INF = float("inf")
T = TypeVar("T")

_OWN_IP_URLS: tuple[str, ...] = (
    "http://api.ipify.org",
    "http://checkip.amazonaws.com",
    "http://ifconfig.me/ip",
    "http://icanhazip.com",
)
_own_ips: set[str] | None = None


async def own_ips(*, timeout: float = 5.0, refresh: bool = False) -> set[str]:
    """Return every public IP this machine answers with, fetched once.

    Judges split between IPv4 and IPv6 (ipify returns IPv4 while ifconfig.me
    and icanhazip.com answer with IPv6). A proxy that echoes back any of our
    own addresses is not proxying at all: it is a CDN edge or a hijacker
    answering on its own. Reject every one of them.
    """
    global _own_ips
    if _own_ips is not None and not refresh:
        return _own_ips
    found: set[str] = set()
    for url in _OWN_IP_URLS:
        try:
            async with (
                aiohttp.ClientSession() as session,
                session.get(url, timeout=aiohttp.ClientTimeout(total=timeout), allow_redirects=False) as resp,
            ):
                if resp.status != 200:
                    continue
                raw = await resp.read()
                if _is_ip(raw):
                    found.add(raw.decode("ascii", "ignore").strip())
        except (asyncio.TimeoutError, aiohttp.ClientError, SocksProxyError, OSError, ValueError):
            continue
    if found:
        _own_ips = found
    return found or set()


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
            answer = body.decode("ascii", "ignore").strip()
            if reject_ips and answer in reject_ips:
                return INF
            if _is_cdn_ip(answer):
                return INF
    except (asyncio.TimeoutError, aiohttp.ClientError, SocksProxyError, OSError, ValueError):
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
    """Confirm the proxy tunnels HTTPS end to end with a valid certificate.

    A TLS-intercepting proxy fails the normal certificate check, so a 200
    here means the tunnel is real. The answer must be a valid public IP that
    is neither ours nor a Cloudflare edge. The exit IP may differ from the
    proxy address (chained proxies), so any other public IP is accepted.
    """
    own_session = session is None
    active_session: aiohttp.ClientSession = session if session is not None else _session_for(proxy, protocol)
    request_kwargs: dict = {}
    if protocol == Protocol.HTTP:
        request_kwargs["proxy"] = proxy_url(proxy, protocol)
    try:
        async with active_session.get(
            HTTPS_JUDGE,
            timeout=aiohttp.ClientTimeout(total=timeout, connect=min(3.0, timeout)),
            allow_redirects=False,
            **request_kwargs,
        ) as resp:
            if resp.status != 200:
                return False
            body = await resp.read()
            if not _is_ip(body):
                return False
            answer = body.decode("ascii", "ignore").strip()
            if reject_ips and answer in reject_ips:
                return False
            return not _is_cdn_ip(answer)
    except (asyncio.TimeoutError, aiohttp.ClientError, SocksProxyError, OSError, ValueError):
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
    samples: list[float] = []
    own_session = shared_session is None
    session = shared_session if shared_session is not None else _session_for(proxy, protocol)
    deadline = time.monotonic() + timeout
    max_attempts = max(2, retries + 1)
    attempts = 0
    try:
        for judge_index in range(len(JUDGES)):
            if len(samples) >= SAMPLES_PER_CHECK or attempts >= max_attempts:
                break
            remaining = deadline - time.monotonic()
            if remaining <= 0.05:
                break
            judge_url = JUDGES[(judge_offset + judge_index) % len(JUDGES)]
            for _ in range(SAMPLES_PER_CHECK - len(samples)):
                remaining = deadline - time.monotonic()
                if remaining <= 0.05 or attempts >= max_attempts:
                    break
                attempt_timeout = min(JUDGE_ATTEMPT_TIMEOUT, remaining)
                attempts += 1
                elapsed = await _sample_judge(
                    proxy,
                    protocol,
                    judge_url,
                    timeout=attempt_timeout,
                    session=session,
                    reject_ips=reject_ips,
                )
                if elapsed == INF:
                    break
                samples.append(elapsed)
    finally:
        if own_session:
            await session.close()

    if not samples:
        return CheckResult(proxy=proxy, protocol=protocol, ok=False)

    https_budget = max(1.0, deadline - time.monotonic())
    if not await _verify_https(
        proxy, protocol, timeout=min(HTTPS_TIMEOUT, https_budget), session=session, reject_ips=reject_ips
    ):
        return CheckResult(proxy=proxy, protocol=protocol, ok=False, samples_ms=tuple(samples))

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
