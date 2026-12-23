from __future__ import annotations

import fnmatch
import time
from dataclasses import dataclass
from urllib.parse import urlparse

from .sources import ALL_SOURCES, Source, SourceHealthBook

_PROVIDER_ALIASES = {
    "api.proxyscrape.com": "proxyscrape",
    "proxyscrape": "proxyscrape",
    "api.openproxylist.xyz": "openproxylist",
    "proxylist.geonode.com": "geonode",
    "imtaqin.id": "imtaqin",
    "pubproxy.com": "pubproxy",
    "hproxy-com": "hproxy",
    "hproxy.com": "hproxy",
    "databay-labs": "databay",
    "proxygenerator1": "proxygenerator",
    "freshfreeproxylist.wordpress.com": "freshfreeproxylist",
    "free-proxy-list.net": "free-proxy-list",
    "sslproxies.org": "sslproxies",
    "us-proxy.org": "us-proxy",
    "socks-proxy.net": "socks-proxy",
    "webanetlabs.net": "webanetlabs",
    "proxyhub.me": "proxyhub",
    "papaproxy.net": "papaproxy",
    "cyber-gateway.net": "cyber-gateway",
    "fineproxy.org": "fineproxy",
    "proxmint": "proxmint",
    "proxmint.com": "proxmint",
}


def provider_of(source: Source) -> str:
    parsed = urlparse(source.url)
    host = (parsed.hostname or "").lower().removeprefix("www.")
    if host in _PROVIDER_ALIASES:
        return _PROVIDER_ALIASES[host]
    if host in ("raw.githubusercontent.com", "github.com"):
        parts = parsed.path.strip("/").split("/")
        owner = parts[0] if parts else host
        if owner.lower() == "wiki" and len(parts) > 1:
            owner = parts[1]
        return _PROVIDER_ALIASES.get(owner.lower(), owner.lower())
    if host == "cdn.jsdelivr.net":
        parts = parsed.path.strip("/").split("/")
        owner = parts[1] if len(parts) > 1 else host
        return _PROVIDER_ALIASES.get(owner.lower(), owner.lower())
    return _PROVIDER_ALIASES.get(host, host) or "unknown"


@dataclass(frozen=True)
class Provider:
    name: str
    sources: tuple[Source, ...]

    @property
    def source_count(self) -> int:
        return len(self.sources)


@dataclass(frozen=True)
class ProviderStat:
    name: str
    sources: tuple[Source, ...]
    protocols: tuple[str, ...]
    seen_rows: int
    seen_at: float
    known_sources: int

    @property
    def estimated(self) -> int:
        return self.seen_rows

    @property
    def estimated_known(self) -> bool:
        return self.known_sources > 0


def providers() -> dict[str, Provider]:
    buckets: dict[str, list[Source]] = {}
    for source in ALL_SOURCES:
        buckets.setdefault(provider_of(source), []).append(source)
    return {name: Provider(name=name, sources=tuple(srcs)) for name, srcs in buckets.items()}


def provider_names() -> list[str]:
    return sorted(providers())


def _protocol_order(protocols: list) -> tuple[str, ...]:
    order = {"http": 0, "socks4": 1, "socks5": 2}
    return tuple(sorted(set(protocols), key=lambda p: order.get(p, 9)))


def provider_stats(
    health: SourceHealthBook | None = None,
    *,
    protocols: list | None = None,
) -> list[ProviderStat]:
    book = health or SourceHealthBook(auto_load=True)
    from .protocols import ALL_PROTOCOLS

    proto_list = protocols or list(ALL_PROTOCOLS)
    grouped: dict[str, list[Source]] = {}
    for source in ALL_SOURCES:
        if source.protocol not in proto_list:
            continue
        grouped.setdefault(provider_of(source), []).append(source)

    stats: list[ProviderStat] = []
    for name, sources in grouped.items():
        rows = 0
        stamp = 0.0
        known = 0
        for source in sources:
            record = book.get(source)
            if record.successes > 0:
                known += 1
                rows += record.last_seen_count
                stamp = max(stamp, record.last_success_ts)
        stats.append(
            ProviderStat(
                name=name,
                sources=tuple(sources),
                protocols=_protocol_order([s.protocol.value for s in sources]),
                seen_rows=rows,
                seen_at=stamp,
                known_sources=known,
            )
        )
    stats.sort(key=lambda item: (-item.seen_rows, item.name))
    return stats


def select_sources(
    protocols: list,
    *,
    selected: list[str] | None = None,
) -> tuple[Source, ...]:
    from .sources import sources_for

    pool = sources_for(protocols)
    if selected is None:
        return pool
    wanted = {name.lower() for name in selected}
    return tuple(s for s in pool if provider_of(s).lower() in wanted)


def expand_provider_patterns(patterns: list[str] | None) -> list[str] | None:
    if patterns is None:
        return None
    known = provider_names()
    out: list[str] = []
    for pattern in patterns:
        if "*" in pattern:
            out.extend(name for name in known if fnmatch.fnmatch(name.lower(), pattern.lower()))
        else:
            out.append(pattern)
    deduped: list[str] = []
    for name in out:
        if name not in deduped:
            deduped.append(name)
    return deduped


def unknown_providers(names: list[str] | None) -> list[str]:
    if names is None:
        return []
    known = {name.lower() for name in provider_names()}
    return [name for name in names if name.lower() not in known]


def parse_provider_list(raw: str | None) -> list[str] | None:
    if not raw:
        return None
    cleaned = [part.strip() for part in raw.split(",") if part.strip()]
    if not cleaned:
        return None
    if any(item.lower() in ("all", "*") for item in cleaned):
        return None
    return expand_provider_patterns(cleaned)


def selection_mode(raw: str | None) -> str:
    """Tell 'all', 'unspecified' and 'picked' apart."""
    if raw is None:
        return "unspecified"
    if any(part.strip().lower() in ("all", "*") for part in raw.split(",")):
        return "all"
    return "picked"


def age_text(timestamp: float, *, now: float | None = None) -> str:
    if not timestamp:
        return "-"
    delta = max(0.0, (now or time.time()) - timestamp)
    if delta < 3600:
        return f"{int(delta // 60)}m ago"
    if delta < 86400:
        return f"{int(delta // 3600)}h ago"
    return f"{int(delta // 86400)}d ago"
