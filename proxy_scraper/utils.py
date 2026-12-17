from __future__ import annotations

import asyncio
import contextlib
import sys

from .parser import Proxy
from .protocols import Protocol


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
