from __future__ import annotations

import json
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from ipaddress import ip_address

from .protocols import Protocol

_IPV4 = r"(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)(?:\.(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)){3}"
_IPV4_PORT = re.compile(rf"^(?P<ip>{_IPV4}):(?P<port>\d{{2,5}})$")
_IPV4_PORT_AUTH = re.compile(rf"^(?P<ip>{_IPV4}):(?P<port>\d{{2,5}}):(?P<user>[^:\s]+):(?P<pass>[^:\s]+)$")
_IPV6_PORT = re.compile(r"^\[(?P<ip>[0-9a-fA-F:]+)\]:\d{1,5}$")
_FREE_IP_PORT = re.compile(rf"(?<![0-9.]){_IPV4}(?:\s|&nbsp;|[\"'>|,])+(?P<port>\d{{2,5}})(?![0-9])")
_URL_FORM = re.compile(
    r"(?P<scheme>https?|socks[45][ah]?)://"
    r"(?:(?P<user>[^:\s/@]+):(?P<pass>[^@\s]+)@)?"
    r"(?:\[(?P<host6>[0-9a-fA-F:]+)\]|(?P<host>\d{1,3}(?:\.\d{1,3}){3}))"
    r":(?P<port>\d{1,5})(?![0-9])"
)
_SCHEMES: dict[str, Protocol] = {
    "http": Protocol.HTTP,
    "https": Protocol.HTTP,
    "socks4": Protocol.SOCKS4,
    "socks4a": Protocol.SOCKS4,
    "socks5": Protocol.SOCKS5,
    "socks5h": Protocol.SOCKS5,
}


@dataclass(frozen=True)
class Proxy:
    ip: str
    port: int
    user: str = field(default="", repr=False)
    passwd: str = field(default="", repr=False)

    def __str__(self) -> str:
        host = f"[{self.ip}]" if ":" in self.ip else self.ip
        return f"{host}:{self.port}"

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


def _port(raw: str) -> int | None:
    try:
        value = int(raw)
    except ValueError:
        return None
    return value if _valid_port(value) else None


def _from_url_form(text: str, expected: Protocol | None) -> Iterator[Proxy]:
    for m in _URL_FORM.finditer(text):
        port = _port(m.group("port"))
        if port is None:
            continue
        host = m.group("host") or m.group("host6")
        if not host or not _valid_ip(host):
            continue
        scheme = m.group("scheme").lower()
        if expected is not None and _SCHEMES[scheme] is not expected:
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


def _structured_items(payload: object) -> list | None:
    if isinstance(payload, dict):
        items = payload.get("data") or payload.get("proxies") or payload.get("results")
    else:
        items = payload
    return items if isinstance(items, list) else None


def _from_structured(text: str, expected: Protocol | None) -> Iterator[Proxy] | None:
    try:
        payload = json.loads(text)
    except (json.JSONDecodeError, ValueError):
        return None

    items = _structured_items(payload)
    if items is None:
        return None

    out: list[Proxy] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        ip = item.get("ip") or item.get("ipAddress") or item.get("address")
        port = item.get("port") or item.get("portNumber")
        if ip is None or port is None:
            continue
        port_i = _port(str(port))
        if port_i is None or not _valid_ip(str(ip)):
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
                passwd=str(item.get("password") or item.get("passwd") or item.get("pass") or ""),
            )
        )
    return iter(out)


def _from_text(text: str, expected: Protocol | None) -> Iterator[Proxy]:
    seen: set[tuple[str, int]] = set()

    for p in _from_url_form(text, expected):
        key = (p.ip, p.port)
        if key not in seen:
            seen.add(key)
            yield p

    for line in text.splitlines():
        line = line.strip().strip("'\"")
        m = _IPV4_PORT_AUTH.match(line)
        if m:
            port = _port(m.group("port"))
            ip = m.group("ip")
            if port is not None and _valid_ip(ip) and (ip, port) not in seen:
                seen.add((ip, port))
                yield Proxy(ip=ip, port=port, user=m.group("user"), passwd=m.group("pass"))

    for token in re.split(r"[\s,;\[\](){}<>'\"]+", text):
        token = token.strip()
        if not token:
            continue
        m = _IPV4_PORT.fullmatch(token)
        if not m:
            continue
        port = _port(m.group("port"))
        ip = m.group("ip")
        if port is not None and _valid_ip(ip) and (ip, port) not in seen:
            seen.add((ip, port))
            yield Proxy(ip=ip, port=port)

    for m in _FREE_IP_PORT.finditer(text):
        port = _port(m.group("port"))
        if port is None:
            continue
        ip = m.group(0)[: m.start("port") - m.start(0)].strip()
        ip = ip.split()[0].strip("<>|,'\"")
        if _valid_ip(ip) and (ip, port) not in seen:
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

    return set(_from_text(text, expected))


def parse_line(line: str, *, default: Protocol | None = None) -> tuple[Proxy, Protocol] | None:
    """Parse one line of a proxy file, keeping the scheme when present.

    Returns ``None`` for blank, malformed or non-global entries. A bare
    address without a scheme takes ``default``; without a default it is
    treated as HTTP.
    """
    text = line.strip()
    if not text:
        return None

    protocol = default or Protocol.HTTP
    body = text
    if "://" in text:
        scheme, _, rest = text.partition("://")
        mapped = _SCHEMES.get(scheme.lower())
        if mapped is None:
            return None
        protocol = mapped
        body = rest

    body = body.strip()
    if "@" in body:
        auth, _, host = body.rpartition("@")
        if "@" in auth or ":" not in auth:
            auth, host = "", body
    else:
        auth, host = "", body

    user = passwd = ""
    if auth:
        user, _, passwd = auth.partition(":")

    host = host.strip("/")
    if "?" in host:
        host = host.split("?", 1)[0]
    if host.startswith("["):
        m = _IPV6_PORT.match(host)
        if not m:
            return None
        ip = m.group("ip")
        port = _port(host.rsplit("]", 1)[1].lstrip(":"))
    else:
        if host.count(":") != 1:
            return None
        ip, _, raw_port = host.partition(":")
        port = _port(raw_port)

    if port is None or not _valid_ip(ip):
        return None
    return Proxy(ip, port, user, passwd), protocol


def _from_csv(text: str, allowed: tuple[Protocol, ...]) -> dict[Protocol, set[Proxy]]:
    import csv
    import io

    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames or "ip" not in reader.fieldnames or "port" not in reader.fieldnames:
        return {}
    fallback = Protocol.HTTP if Protocol.HTTP in allowed else allowed[0]
    out: dict[Protocol, set[Proxy]] = {}
    for row in reader:
        ip = (row.get("ip") or "").strip()
        port = _port(str(row.get("port") or "").strip())
        if port is None or not _valid_ip(ip):
            continue
        raw_proto = (row.get("protocol") or "").strip().lower()
        mapped = _SCHEMES.get(raw_proto, fallback if not raw_proto else None)
        if mapped is None or mapped not in allowed:
            mapped = fallback
        out.setdefault(mapped, set()).add(Proxy(ip, port))
    return out


def parse_file(text: str, allowed: Iterable[Protocol]) -> dict[Protocol, set[Proxy]]:
    """Parse a whole proxy file, honouring schemes, JSON and CSV layouts."""
    protocols = tuple(allowed)
    if not protocols:
        return {}
    fallback = Protocol.HTTP if Protocol.HTTP in protocols else protocols[0]
    per_protocol: dict[Protocol, set[Proxy]] = {}

    head = text.lstrip()
    if head.startswith("{") or head.startswith("["):
        csv_out = _from_csv(text, protocols)
        if csv_out:
            return csv_out

    try:
        payload = json.loads(text)
    except (json.JSONDecodeError, ValueError):
        payload = None
    if payload is not None:
        items = _structured_items(payload)
        if items is not None:
            for entry in items:
                if not isinstance(entry, dict):
                    continue
                ip = entry.get("ip") or entry.get("ipAddress") or entry.get("address")
                port = _port(str(entry.get("port") or entry.get("portNumber") or ""))
                if ip is None or port is None or not _valid_ip(str(ip)):
                    continue
                tag = entry.get("protocols") or entry.get("protocol") or entry.get("type")
                candidates = [tag] if not isinstance(tag, list) else list(tag)
                if not candidates:
                    candidates = [fallback.value]
                proxy = Proxy(
                    str(ip),
                    port,
                    str(entry.get("username") or entry.get("user") or ""),
                    str(entry.get("password") or entry.get("passwd") or entry.get("pass") or ""),
                )
                for raw in candidates:
                    mapped = _SCHEMES.get(str(raw).lower())
                    if mapped is None:
                        continue
                    if mapped in protocols:
                        per_protocol.setdefault(mapped, set()).add(proxy)
            return per_protocol

    csv_out = _from_csv(text, protocols)
    if csv_out:
        return csv_out

    for line in text.splitlines():
        parsed = parse_line(line, default=fallback)
        if parsed is None:
            continue
        proxy, protocol = parsed
        if protocol in protocols:
            per_protocol.setdefault(protocol, set()).add(proxy)
    return per_protocol
