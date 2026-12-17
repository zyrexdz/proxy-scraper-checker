from __future__ import annotations

import asyncio
from enum import Enum

import aiohttp

from .parser import Proxy
from .protocols import Protocol
from .utils import proxy_url

_HEADER_PROBE_URLS = (
    "http://httpbin.org/headers",
    "https://httpbingo.org/headers",
)

_LEAKING_HEADERS = (
    "x-forwarded-for",
    "x-real-ip",
    "x-client-ip",
    "client-ip",
    "forwarded",
    "true-client-ip",
    "cf-connecting-ip",
)

_PROXY_REVEALING_HEADERS = (
    "via",
    "proxy-connection",
    "x-proxy-id",
    "x-proxy",
    "x-bluecoat-via",
)


class Anonymity(str, Enum):
    UNKNOWN = "unknown"
    TRANSPARENT = "transparent"
    ANONYMOUS = "anonymous"
    ELITE = "elite"

    @property
    def rank(self) -> int:
        return {
            Anonymity.UNKNOWN: 0,
            Anonymity.TRANSPARENT: 1,
            Anonymity.ANONYMOUS: 2,
            Anonymity.ELITE: 3,
        }[self]


_own_ip_cache: str | None = None


async def _direct_own_ip() -> str:
    global _own_ip_cache
    if _own_ip_cache is not None:
        return _own_ip_cache
    try:
        async with (
            aiohttp.ClientSession() as session,
            session.get("http://api.ipify.org", timeout=aiohttp.ClientTimeout(total=5)) as resp,
        ):
            if resp.status == 200:
                _own_ip_cache = (await resp.text()).strip()
                return _own_ip_cache
    except (aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError):
        pass
    return ""


async def _headers_via_proxy(proxy: Proxy, protocol: Protocol) -> dict[str, str] | None:
    request_kwargs: dict = {}
    connector = None
    if protocol == Protocol.HTTP:
        request_kwargs["proxy"] = proxy_url(proxy, protocol)
    else:
        from aiohttp_socks import ProxyConnector

        connector = ProxyConnector.from_url(proxy_url(proxy, protocol))
    for probe_url in _HEADER_PROBE_URLS:
        try:
            async with (
                aiohttp.ClientSession(connector=connector) as session,
                session.get(
                    probe_url,
                    timeout=aiohttp.ClientTimeout(total=8.0, connect=4.0),
                    allow_redirects=False,
                    **request_kwargs,
                ) as resp,
            ):
                if resp.status != 200:
                    continue
                data = await resp.json()
                raw = data.get("headers") or {}
                return {k.lower(): (str(v[-1]) if isinstance(v, list) else str(v)) for k, v in raw.items()}
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError):
            continue
    return None


async def classify_anonymity(proxy: Proxy, protocol: Protocol) -> Anonymity:
    headers = await _headers_via_proxy(proxy, protocol)
    if not headers:
        return Anonymity.UNKNOWN

    own_ip = await _direct_own_ip()
    if own_ip:
        for h in _LEAKING_HEADERS:
            if own_ip in headers.get(h, ""):
                return Anonymity.TRANSPARENT

    for h in _PROXY_REVEALING_HEADERS:
        if h in headers:
            return Anonymity.ANONYMOUS

    for h in _LEAKING_HEADERS:
        if h in headers:
            return Anonymity.ANONYMOUS

    return Anonymity.ELITE
