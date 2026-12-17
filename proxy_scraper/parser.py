"""Parse proxy entries out of arbitrary text or JSON payloads.

Public sources emit every format under the sun. This module normalizes them all
into a canonical ``Proxy`` value object: IP, port, optional user/pass.

Supported input shapes (one source payload may mix all of these):
    - ``{"data": [{"ip": "1.2.3.4", "port": 8080, "protocols": [...]}, ...]}``
    - ``[{"ip": "1.2.3.4", "port": 8080, ...}, ...]``
    - ``1.2.3.4:8080`` per line
    - ``1.2.3.4:8080:user:pass`` per line
    - ``http://1.2.3.4:8080`` per line
    - ``socks5://user:pass@1.2.3.4:8080`` per line
    - Free text with embedded IPs (URLs, HTML, etc.)
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from dataclasses import dataclass
from ipaddress import ip_address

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
    r"(?:\s|&nbsp;|[\"'>|,])+"
    r"(?P<port>\d{2,5})"
)
_URL_FORM = re.compile(
    r"(?P<scheme>https?|socks[45][ah]?)://"
    r"(?:(?P<user>[^:\s]+):(?P<pass>[^@\s]+)@)?"
    r"(?:\[(?P<host6>[0-9a-fA-F:]+)\]|(?P<host>\d{1,3}(?:\.\d{1,3}){3}))"
    r":(?P<port>\d{2,5})"
)


@dataclass(frozen=True)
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
        host = f"[{self.ip}]" if ":" in self.ip else self.ip
        return f"{protocol.scheme}://{auth}{host}:{self.port}"


def _valid_port(port: int) -> bool:
    return 1 <= port <= 65535


def _valid_ip(ip: str) -> bool:
    try:
        return ip_address(ip).is_global
    except ValueError:
        return False


def _from_url_form(text: str) -> Iterator[Proxy]:
    for m in _URL_FORM.finditer(text):
        port = int(m.group("port"))
        if not _valid_port(port):
            continue
        host = m.group("host") or m.group("host6")
        if not host or not _valid_ip(host):
            continue
        yield Proxy(
            ip=host,
            port=port,
            user=m.group("user") or "",
            passwd=m.group("pass") or "",
        )


def _protocol_matches(tag: str | None, expected: Protocol | None) -> bool:
    if expected is None or not tag:
        return True
    lowered = tag.lower()
    if expected == Protocol.HTTP:
        return "http" in lowered
    if expected == Protocol.SOCKS4:
        return "socks4" in lowered
    if expected == Protocol.SOCKS5:
        return "socks5" in lowered
    return True


def _from_structured(text: str, expected: Protocol | None) -> Iterator[Proxy] | None:
    try:
        payload = json.loads(text)
    except (json.JSONDecodeError, ValueError):
        return None

    if isinstance(payload, dict):
        items = payload.get("data") or payload.get("proxies") or payload.get("results")
    else:
        items = payload

    if not isinstance(items, list):
        return None

    out: list[Proxy] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        ip = item.get("ip") or item.get("ipAddress") or item.get("address")
        port = item.get("port") or item.get("portNumber")
        if ip is None or port is None:
            continue
        try:
            port_i = int(port)
        except (TypeError, ValueError):
            continue
        if not _valid_port(port_i) or not _valid_ip(str(ip)):
            continue
        tag = item.get("protocols") or item.get("protocol")
        if isinstance(tag, list):
            tag = ",".join(str(x) for x in tag)
        if not _protocol_matches(str(tag) if tag is not None else None, expected):
            continue
        out.append(
            Proxy(
                ip=str(ip),
                port=port_i,
                user=str(item.get("username") or item.get("user") or ""),
                passwd=str(item.get("password") or item.get("pass") or ""),
            )
        )
    return iter(out)


def _from_text(text: str) -> Iterator[Proxy]:
    seen: set[tuple[str, int]] = set()

    for p in _from_url_form(text):
        key = (p.ip, p.port)
        if key not in seen:
            seen.add(key)
            yield p

    for line in text.splitlines():
        line = line.strip().strip("'\"")
        m = _IPV4_PORT_AUTH.match(line)
        if not m:
            continue
        ip, port = m.group("ip"), int(m.group("port"))
        if _valid_port(port) and _valid_ip(ip) and (ip, port) not in seen:
            seen.add((ip, port))
            yield Proxy(ip=ip, port=port, user=m.group("user"), passwd=m.group("pass"))

    for token in re.split(r"[\s,;\[\](){}<>'\"]+", text):
        token = token.strip()
        if not token:
            continue
        m = _IPV4_PORT.fullmatch(token)
        if not m:
            continue
        ip, port = m.group("ip"), int(m.group("port"))
        if _valid_port(port) and _valid_ip(ip) and (ip, port) not in seen:
            seen.add((ip, port))
            yield Proxy(ip=ip, port=port)

    for m in _FREE_IP_PORT.finditer(text):
        ip, port = m.group("ip"), int(m.group("port"))
        if _valid_port(port) and _valid_ip(ip) and (ip, port) not in seen:
            seen.add((ip, port))
            yield Proxy(ip=ip, port=port)


def parse(text: str, *, expected: Protocol | None = None) -> set[Proxy]:
    if not text:
        return set()

    structured = _from_structured(text, expected)
    if structured is not None:
        items = list(structured)
        if items:
            return set(items)

    return set(_from_text(text))


def parse_file(path: str, *, expected: Protocol | None = None) -> set[Proxy]:
    try:
        with open(path, encoding="utf-8", errors="ignore") as fh:
            return parse(fh.read(), expected=expected)
    except OSError:
        return set()
