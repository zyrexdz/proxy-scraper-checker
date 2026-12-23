from __future__ import annotations

from enum import Enum
from ipaddress import ip_address

import aiohttp
from aiohttp_socks import ProxyConnector

from .parser import Proxy
from .protocols import Protocol
from .utils import TRANSPORT_ERRORS, proxy_url, read_body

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

_ANSWER_BYTES = 4096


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


def _addresses_in(value: str) -> list[str]:
    found: list[str] = []
    for token in str(value).replace(",", " ").split():
        candidate = token.strip().strip("[]")
        if candidate.lower().startswith("for="):
            candidate = candidate[4:]
        try:
            found.append(str(ip_address(candidate)))
        except ValueError:
            continue
    return found


async def _direct_own_ip() -> str:
    global _own_ip_cache
    if _own_ip_cache is not None:
        return _own_ip_cache
    try:
        async with (
            aiohttp.ClientSession() as session,
            session.get(
                "http://api.ipify.org",
                timeout=aiohttp.ClientTimeout(total=5),
                allow_redirects=False,
            ) as resp,
        ):
            if resp.status == 200:
                answer = (await read_body(resp, 64)).decode("ascii", "ignore").strip()
                try:
                    _own_ip_cache = str(ip_address(answer))
                except ValueError:
                    _own_ip_cache = None
                    return ""
                return _own_ip_cache
    except TRANSPORT_ERRORS:
        return ""
    return ""


def _parse_header_map(payload: object) -> dict[str, str] | None:
    if not isinstance(payload, dict):
        return None
    raw = payload.get("headers")
    if not isinstance(raw, dict) or not raw:
        return None
    headers: dict[str, str] = {}
    for key, value in raw.items():
        if isinstance(value, list):
            value = value[-1] if value else ""
        headers[str(key).lower()] = str(value)
    return headers or None


async def _headers_via_proxy(proxy: Proxy, protocol: Protocol) -> dict[str, str] | None:
    request_kwargs: dict = {}
    if protocol == Protocol.HTTP:
        request_kwargs["proxy"] = proxy_url(proxy, protocol)
    elif protocol not in (Protocol.SOCKS4, Protocol.SOCKS5):
        return None

    for probe_url in _HEADER_PROBE_URLS:
        connector = ProxyConnector.from_url(proxy_url(proxy, protocol)) if protocol != Protocol.HTTP else None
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
                body = await read_body(resp, _ANSWER_BYTES * 4)
                try:
                    import json

                    payload = json.loads(body.decode("utf-8", "ignore"))
                except ValueError:
                    continue
                headers = _parse_header_map(payload)
                if headers is not None:
                    return headers
        except TRANSPORT_ERRORS:
            continue
    return None


async def classify_anonymity(proxy: Proxy, protocol: Protocol) -> Anonymity:
    headers = await _headers_via_proxy(proxy, protocol)
    if not headers:
        return Anonymity.UNKNOWN

    own_ip = await _direct_own_ip()
    if not own_ip:
        return Anonymity.UNKNOWN

    for header in _LEAKING_HEADERS:
        if own_ip in _addresses_in(headers.get(header, "")):
            return Anonymity.TRANSPARENT

    for header in _PROXY_REVEALING_HEADERS:
        if headers.get(header, "").strip():
            return Anonymity.ANONYMOUS

    for header in _LEAKING_HEADERS:
        if headers.get(header, "").strip():
            return Anonymity.ANONYMOUS

    return Anonymity.ELITE
