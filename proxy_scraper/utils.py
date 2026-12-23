from __future__ import annotations

import asyncio
import contextlib
import sys

import aiohttp
from aiohttp_socks import ProxyError as SocksProxyError

from .parser import Proxy
from .protocols import Protocol

TRANSPORT_ERRORS: tuple[type[BaseException], ...] = (
    asyncio.TimeoutError,
    aiohttp.ClientError,
    SocksProxyError,
    OSError,
    ValueError,
)


async def read_body(resp, limit: int) -> bytes:
    """Read at most ``limit`` bytes from a response.

    Real aiohttp responses stream through ``resp.content``. The small fakes in
    the unit tests only offer ``read``. Both are handled here so the limit is
    enforced wherever a response can be a real socket stream.
    """
    content = getattr(resp, "content", None)
    if content is not None and hasattr(content, "read"):
        chunks: list[bytes] = []
        size = 0
        while size < limit:
            chunk = await content.read(min(65536, limit - size + 1))
            if chunk is None:
                raise ValueError("empty response body")
            if isinstance(chunk, str):
                chunk = chunk.encode("utf-8", "ignore")
            if not chunk:
                break
            chunks.append(chunk)
            size += len(chunk)
        return b"".join(chunks)
    reader = getattr(resp, "read", None)
    if reader is not None:
        data = await reader()
        if isinstance(data, str):
            data = data.encode("utf-8", "ignore")
        return data[:limit]
    text_reader = getattr(resp, "text", None)
    if text_reader is not None:
        data = await text_reader()
        return str(data).encode("utf-8", "ignore")[:limit]
    raise ValueError("response has no readable body")


def raise_fd_limit_windows() -> None:
    if sys.platform != "win32":
        return
    with contextlib.suppress(OSError, ImportError, AttributeError):
        import ctypes

        ucrtbase = ctypes.CDLL("ucrtbase")
        ucrtbase._setmaxstdio(2048)


def proxy_url(proxy: Proxy, protocol: Protocol) -> str:
    return proxy.to_url(protocol)


def install_noise_filter(loop: asyncio.AbstractEventLoop) -> None:
    previous = loop.get_exception_handler()

    def handler(active_loop, context):
        exc = context.get("exception")
        if isinstance(exc, (ConnectionResetError, BrokenPipeError)):
            return
        if previous is not None:
            previous(active_loop, context)
        else:
            active_loop.default_exception_handler(context)

    loop.set_exception_handler(handler)


def run_async(coro):
    async def runner():
        install_noise_filter(asyncio.get_running_loop())
        return await coro

    return asyncio.run(runner())
