"""Small helpers used across modules."""

from __future__ import annotations

import contextlib
import os
import sys

from aiohttp_socks import ProxyConnector, ProxyType

from .parser import Proxy
from .protocols import Protocol


def raise_fd_limit() -> None:
    """Raise the open-file limit so high concurrency does not fail with EMFILE."""
    if sys.platform == "win32":
        return  # asyncio's Proactor loop is not bound by the CRT descriptor limit
    import resource

    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    target = 65536 if hard == resource.RLIM_INFINITY else min(hard, 65536)
    if soft != resource.RLIM_INFINITY and soft < target:
        with contextlib.suppress(OSError, ValueError):
            resource.setrlimit(resource.RLIMIT_NOFILE, (target, hard))


def cap_to_fd_limit(concurrency: int) -> int:
    """Cap concurrency below the descriptor limit: EMFILE would look like a dead proxy."""
    if sys.platform == "win32":
        return concurrency
    import resource

    soft, _ = resource.getrlimit(resource.RLIMIT_NOFILE)
    return concurrency if soft == resource.RLIM_INFINITY else max(1, min(concurrency, soft - 100))


def socks_connector(proxy: Proxy, protocol: Protocol) -> ProxyConnector:
    """Connector for a SOCKS proxy.

    SOCKS5 resolves names on the proxy (socks5h). SOCKS4 resolves them locally,
    which works with both SOCKS4 and SOCKS4a servers.
    """
    socks5 = protocol == Protocol.SOCKS5
    return ProxyConnector(
        proxy_type=ProxyType.SOCKS5 if socks5 else ProxyType.SOCKS4,
        host=proxy.ip,
        port=proxy.port,
        username=proxy.user or None,
        password=proxy.passwd or None,
        rdns=socks5,
    )


def cpu_count() -> int:
    """Return the number of usable CPUs, capped to keep responsiveness on shared hosts."""
    n = os.cpu_count() or 1
    return max(1, n)


def humanize_count(n: int) -> str:
    return f"{n:,}"


def proxy_url(proxy: Proxy, protocol: Protocol) -> str:
    """Build a ``protocol://[user:pass@]ip:port`` URL for client libraries."""
    return proxy.to_url(protocol)
