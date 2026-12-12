"""Parse proxy entries out of arbitrary text or JSON payloads."""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from dataclasses import dataclass
from ipaddress import IPv4Address

from .protocols import Protocol

_IPV4_PORT = re.compile(
    r"(?P<ip>(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)"
    r"(?:\.(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)){3})"
    r"\s*[:]\s*(?P<port>\d{2,5})",
)
_IPV4_PORT_AUTH = re.compile(
    r"^(?P<ip>\d{1,3}(?:\.\d{1,3}){3}):(?P<port>\d{2,5}):(?P<user>[^:\s]+):(?P<pass>[^:\s]+)$"
)
_FREE_IP_PORT = re.compile(
    r"(?P<ip>(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)"
    r"(?:\.(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)){3})"
    r"[^\w.]+"
    r"(?P<port>\d{2,5})"
)
_URL_FORM = re.compile(
    r"(?P<scheme>https?|socks[45][ah]?)://"
    r"(?:(?P<user>[^:\s]+):(?P<pass>[^@\s]+)@)?"
    r"(?P<host>\d{1,3}(?:\.\d{1,3}){3})"
    r":(?P<port>\d{2,5})"
)

_BLOCKED_SERVICE_PORTS: frozenset[int] = frozenset(
    {20, 21, 22, 23, 25, 53, 110, 111, 119, 135, 139, 143, 161, 389, 445, 465, 587, 993, 995,
     1433, 1521, 2049, 3306, 3389, 5432, 5900, 6379, 11211, 27017}
)
@dataclass(frozen=True, slots=True)
class Proxy:
    ip: str
    port: int
    user: str = ""
    passwd: str = ""

    def __str__(self) -> str:
        if self.user and self.passwd:
            return f"{self.user}:{self.passwd}@{self.ip}:{self.port}"
        return f"{self.ip}:{self.port}"

    def with_auth(self, user: str = "", passwd: str = "") -> Proxy:
        return Proxy(self.ip, self.port, user, passwd)

    @property
    def has_auth(self) -> bool:
        return bool(self.user) and bool(self.passwd)

    def to_url(self, protocol: Protocol) -> str:
        auth = f"{self.user}:{self.passwd}@" if self.has_auth else ""
        return f"{protocol.scheme}://{auth}{self.ip}:{self.port}"


def _valid_port(port: int) -> bool:
    return 1 <= port <= 65535


def _valid_ip(ip: str) -> bool:
    try:
        addr = IPv4Address(ip)
    except ValueError:
        return False
    return not (
        addr.is_unspecified or addr.is_loopback or addr.is_private
        or addr.is_link_local or addr.is_multicast or addr.is_reserved
    )


def _port_ok_for_protocol(port: int, expected: Protocol | None) -> bool:
    """Drop ports of well-known non-proxy services. A port never implies a protocol."""
    return expected is None or port not in _BLOCKED_SERVICE_PORTS


def _sanitize(proxy: Proxy, expected: Protocol | None) -> Proxy | None:
    if not _valid_ip(proxy.ip) or not _valid_port(proxy.port):
        return None
    if not _port_ok_for_protocol(proxy.port, expected):
        return None
    return proxy


def _from_url_form(text: str, expected: Protocol | None = None) -> Iterator[Proxy]:
    for m in _URL_FORM.finditer(text):
        scheme = (m.group("scheme") or "").lower()
        proto = Protocol.from_scheme(scheme)
        if proto is None:
            continue
        if expected is not None and proto != expected:
            continue
        port = int(m.group("port"))
        if not _valid_port(port) or not _valid_ip(m.group("host")):
            continue
        yield Proxy(
            ip=m.group("host"), port=port,
            user=m.group("user") or "", passwd=m.group("pass") or "",
        )


def _from_structured(text: str, expected: Protocol | None = None) -> Iterator[Proxy] | None:
    try:
        payload = json.loads(text)
    except (json.JSONDecodeError, ValueError):
        return None
    if isinstance(payload, dict):
        items = payload.get("data") or payload.get("proxies") or payload.get("results") or payload.get("list")
    else:
        items = payload
    if not isinstance(items, list):
        return None
    out: list[Proxy] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        row_protos: list[Protocol] = []
        for field in ("protocol", "type", "scheme"):
            val = item.get(field)
            if isinstance(val, str) and val.strip():
                proto = Protocol.from_scheme(val)
                if proto is not None and proto not in row_protos:
                    row_protos.append(proto)
        protos = item.get("protocols")
        if isinstance(protos, list):
            for val in protos:
                if isinstance(val, str):
                    proto = Protocol.from_scheme(val)
                    if proto is not None and proto not in row_protos:
                        row_protos.append(proto)
        if expected is not None and row_protos and expected not in row_protos:
            continue
        raw_ip = item.get("ip") or item.get("ipAddress") or item.get("address") or item.get("host")
        raw_port = item.get("port") or item.get("portNumber")
        if raw_ip is None or raw_port is None:
            proxy_str = item.get("proxy") or item.get("addr")
            if isinstance(proxy_str, str) and ":" in proxy_str:
                parts = proxy_str.rsplit(":", 1)
                if len(parts) == 2:
                    raw_ip, raw_port = parts[0], parts[1]
                else:
                    continue
            else:
                continue
        try:
            port_i = int(raw_port)
        except (TypeError, ValueError):
            continue
        ip_s = str(raw_ip).strip()
        if not _valid_port(port_i) or not _valid_ip(ip_s):
            continue
        out.append(Proxy(
            ip=ip_s, port=port_i,
            user=str(item.get("username") or item.get("user") or ""),
            passwd=str(item.get("password") or item.get("pass") or ""),
        ))
    return iter(out) if out else iter([])


def _from_text(text: str, expected: Protocol | None = None) -> Iterator[Proxy]:
    seen: set[tuple[str, int, str, str]] = set()
    for p in _from_url_form(text, expected=expected):
        key = (p.ip, p.port, p.user, p.passwd)
        if key not in seen:
            seen.add(key)
            yield p
    for line in text.splitlines():
        line = line.strip().strip("'\"")
        if not line or "://" in line:
            continue
        m = _IPV4_PORT_AUTH.match(line)
        if m:
            ip, port = m.group("ip"), int(m.group("port"))
            user, passwd = m.group("user"), m.group("pass")
            key = (ip, port, user, passwd)
            if _valid_port(port) and _valid_ip(ip) and key not in seen:
                seen.add(key)
                yield Proxy(ip=ip, port=port, user=user, passwd=passwd)
            continue
        m = _IPV4_PORT.match(line)
        if not m:
            for token in re.split(r"[\s,;\[\](){}<>'\"]+", line):
                token = token.strip()
                if not token:
                    continue
                m2 = _IPV4_PORT.match(token)
                if not m2:
                    continue
                ip, port = m2.group("ip"), int(m2.group("port"))
                if _valid_port(port) and _valid_ip(ip) and (ip, port, "", "") not in seen:
                    seen.add((ip, port, "", ""))
                    yield Proxy(ip=ip, port=port)
            continue
        ip, port = m.group("ip"), int(m.group("port"))
        if _valid_port(port) and _valid_ip(ip) and (ip, port, "", "") not in seen:
            seen.add((ip, port, "", ""))
            yield Proxy(ip=ip, port=port)
    _JUNK_PORTS = frozenset({200, 300, 400, 500, 600, 1000, 1024} | set(range(1900, 2100)))
    scrubbed = _URL_FORM.sub(" ", text)
    scrubbed = "\n".join(
        " " if _IPV4_PORT_AUTH.match(line.strip().strip("'\"")) else line
        for line in scrubbed.splitlines()
    )
    for m in _FREE_IP_PORT.finditer(scrubbed):
        ip, port = m.group("ip"), int(m.group("port"))
        if port in _JUNK_PORTS:
            continue
        if _valid_port(port) and _valid_ip(ip) and (ip, port, "", "") not in seen:
            seen.add((ip, port, "", ""))
            yield Proxy(ip=ip, port=port)


def parse(
    text: str,
    *,
    expected: Protocol | None = None,
    source_url: str | None = None,
) -> set[Proxy]:
    if not text:
        return set()
    structured = _from_structured(text, expected=expected)
    if structured is not None:
        items = list(structured)
        raw = items or list(_from_text(text, expected=expected))
    else:
        raw = list(_from_text(text, expected=expected))
    out: set[Proxy] = set()
    for p in raw:
        cleaned = _sanitize(p, expected)
        if cleaned is not None:
            out.add(cleaned)
    return out


def parse_by_protocol(
    text: str,
    *,
    default_protocol: Protocol | None = None,
    source_url: str | None = None,
) -> dict[Protocol, set[Proxy]]:
    """Parse a payload into protocol buckets.

    Explicit URL schemes (http/https, socks4/socks4a, socks5/socks5h) and JSON
    protocol metadata are authoritative. Untagged rows inherit default_protocol.
    """
    buckets: dict[Protocol, set[Proxy]] = {}
    if not text:
        return buckets

    def _add(proto: Protocol, proxy: Proxy, *, strict_ports: bool = True) -> None:
        if not _valid_ip(proxy.ip) or not _valid_port(proxy.port):
            return
        if strict_ports and not _port_ok_for_protocol(proxy.port, proto):
            return
        buckets.setdefault(proto, set()).add(proxy)

    url_seen: set[tuple[str, int, str, str]] = set()
    for m in _URL_FORM.finditer(text):
        scheme = (m.group("scheme") or "").lower()
        proto = Protocol.from_scheme(scheme)
        if proto is None:
            continue
        port = int(m.group("port"))
        if not _valid_port(port) or not _valid_ip(m.group("host")):
            continue
        proxy = Proxy(
            ip=m.group("host"), port=port,
            user=m.group("user") or "", passwd=m.group("pass") or "",
        )
        url_seen.add((proxy.ip, proxy.port, proxy.user, proxy.passwd))
        _add(proto, proxy, strict_ports=False)

    try:
        payload = json.loads(text)
    except (json.JSONDecodeError, ValueError):
        payload = None

    structured_handled = False
    if payload is not None:
        if isinstance(payload, dict):
            items = payload.get("data") or payload.get("proxies") or payload.get("results") or payload.get("list")
        else:
            items = payload
        if isinstance(items, list):
            structured_handled = True
            for item in items:
                if not isinstance(item, dict):
                    continue
                row_protos: list[Protocol] = []
                for field in ("protocol", "type", "scheme"):
                    val = item.get(field)
                    if isinstance(val, str) and val.strip():
                        proto = Protocol.from_scheme(val)
                        if proto is not None and proto not in row_protos:
                            row_protos.append(proto)
                protos = item.get("protocols")
                if isinstance(protos, list):
                    for val in protos:
                        if isinstance(val, str):
                            proto = Protocol.from_scheme(val)
                            if proto is not None and proto not in row_protos:
                                row_protos.append(proto)
                if not row_protos:
                    if default_protocol is None:
                        continue
                    row_protos = [default_protocol]
                raw_ip = item.get("ip") or item.get("ipAddress") or item.get("address") or item.get("host")
                raw_port = item.get("port") or item.get("portNumber")
                if raw_ip is None or raw_port is None:
                    proxy_str = item.get("proxy") or item.get("addr")
                    if isinstance(proxy_str, str) and ":" in proxy_str:
                        parts = proxy_str.rsplit(":", 1)
                        if len(parts) == 2:
                            raw_ip, raw_port = parts[0], parts[1]
                        else:
                            continue
                    else:
                        continue
                try:
                    port_i = int(raw_port)
                except (TypeError, ValueError):
                    continue
                ip_s = str(raw_ip).strip()
                if not _valid_port(port_i) or not _valid_ip(ip_s):
                    continue
                proxy = Proxy(
                    ip=ip_s, port=port_i,
                    user=str(item.get("username") or item.get("user") or ""),
                    passwd=str(item.get("password") or item.get("pass") or ""),
                )
                for proto in row_protos:
                    _add(proto, proxy, strict_ports=False)

    if default_protocol is not None and not structured_handled:
        for proxy in _from_text(text, expected=None):
            key = (proxy.ip, proxy.port, proxy.user, proxy.passwd)
            if key in url_seen:
                continue
            _add(default_protocol, proxy)

    return buckets


def parse_file(path: str, *, expected: Protocol | None = None) -> set[Proxy]:
    with open(path, encoding="utf-8", errors="ignore") as fh:
        return parse(fh.read(), expected=expected)
