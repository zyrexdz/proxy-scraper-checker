from __future__ import annotations

import json
import time
from pathlib import Path
from typing import TextIO

from .checker import CheckResult
from .parser import Proxy

NEWLINE = chr(10)


class LiveWriter:
    """Append-only output folder: ``output/run_<date>/``.

    Every working proxy is written to ``results.jsonl`` and flushed the
    moment it is found, so a crash or Ctrl-C mid-run still leaves what was
    already found.
    """

    def __init__(self, root: Path, formats: list[str]) -> None:
        stamp = time.strftime("%Y-%m-%d_%H%M%S")
        self.dir = root / f"run_{stamp}"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.formats = formats
        self.results_path = self.dir / "results.jsonl"
        self._jsonl: TextIO = self.results_path.open("a", encoding="utf-8")
        self._txt: dict[str, TextIO] = {}
        self._count = 0

    @property
    def count(self) -> int:
        return self._count

    def add(self, result: CheckResult) -> None:
        if not result.ok:
            return
        self._count += 1
        self._jsonl.write(json.dumps(result.to_dict()) + "\n")
        self._jsonl.flush()
        if "txt" in self.formats:
            proto = result.protocol.label.lower()
            handle = self._txt.get(proto)
            if handle is None:
                handle = (self.dir / f"working_{proto}.txt").open("a", encoding="utf-8")
                self._txt[proto] = handle
            handle.write(_addr_line(result.proxy) + "\n")
            handle.flush()

    def close(self) -> None:
        if not self._jsonl.closed:
            self._jsonl.close()
        for handle in self._txt.values():
            if not handle.closed:
                handle.close()
        self._txt = {}

    def __enter__(self) -> LiveWriter:
        return self

    def __exit__(self, *exc) -> None:
        self.close()


def _addr_line(proxy: Proxy) -> str:
    if proxy.has_auth:
        return f"{proxy.user}:{proxy.passwd}@{proxy.ip}:{proxy.port}"
    return f"{proxy.ip}:{proxy.port}"


class RawWriter:
    """Append-only sink for scrape-only mode: ``output/run_<date>/raw_<proto>.txt``."""

    def __init__(self, root: Path) -> None:
        stamp = time.strftime("%Y-%m-%d_%H%M%S")
        self.dir = root / f"run_{stamp}"
        self.dir.mkdir(parents=True, exist_ok=True)
        self._handles: dict[str, TextIO] = {}
        self._seen: set[tuple[str, int]] = set()
        self._count = 0

    @property
    def count(self) -> int:
        return self._count

    def add(self, protocol, proxies) -> None:
        proto = protocol.label.lower()
        handle = self._handles.get(proto)
        if handle is None:
            handle = (self.dir / f"raw_{proto}.txt").open("a", encoding="utf-8")
            self._handles[proto] = handle
        for proxy in proxies:
            key = (proxy.ip, proxy.port)
            if key in self._seen:
                continue
            self._seen.add(key)
            handle.write(_addr_line(proxy) + NEWLINE)
            self._count += 1
        handle.flush()

    def close(self) -> None:
        for handle in self._handles.values():
            if not handle.closed:
                handle.close()
        self._handles = {}

    def __enter__(self) -> RawWriter:
        return self

    def __exit__(self, *exc) -> None:
        self.close()
