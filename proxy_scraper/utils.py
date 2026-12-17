from __future__ import annotations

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
