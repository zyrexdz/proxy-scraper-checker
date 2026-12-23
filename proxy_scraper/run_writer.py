from __future__ import annotations

import json
import tempfile
import time
from pathlib import Path
from typing import TextIO

from .checker import CheckResult
from .protocols import Protocol

NEWLINE = chr(10)
RUN_STATE = "run.json"


def _new_run(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y-%m-%d_%H%M%S")
    return Path(tempfile.mkdtemp(prefix=f"run_{stamp}_", dir=root))


def _write_state(directory: Path, status: str, **extra: object) -> None:
    payload = {"status": status, "updated": time.time(), **extra}
    try:
        (directory / RUN_STATE).write_text(json.dumps(payload, indent=2), encoding="utf-8")
    except OSError:
        return


def _line(value: object) -> str:
    return str(value).replace(NEWLINE, " ").replace(chr(13), " ")


class LiveWriter:
    """Append-only output folder: ``output/run_<date>_<id>/``.

    Every verified proxy is flushed to ``preliminary.jsonl`` the moment it is
    found, so a crash or Ctrl-C mid-run still leaves what was already found.
    The log is labelled preliminary because the latency limit and the site
    filter are applied after this point.
    """

    def __init__(self, root: Path, formats: list[str]) -> None:
        self.dir = _new_run(root)
        self.formats = formats
        self.results_path = self.dir / "preliminary.jsonl"
        self._jsonl: TextIO = self.results_path.open("a", encoding="utf-8")
        self._txt: dict[str, TextIO] = {}
        self._count = 0
        _write_state(self.dir, "running")

    @property
    def count(self) -> int:
        return self._count

    def add(self, result: CheckResult) -> None:
        if not result.ok:
            return
        self._jsonl.write(_line(json.dumps(result.to_dict())) + "\n")
        self._jsonl.flush()
        if "txt" in self.formats:
            proto = result.protocol.label.lower()
            handle = self._txt.get(proto)
            if handle is None:
                handle = (self.dir / f"preliminary_{proto}.txt").open("a", encoding="utf-8")
                self._txt[proto] = handle
            handle.write(_line(result.proxy) + "\n")
            handle.flush()
        self._count += 1

    def finish(self, status: str, *, written: int, files: list[Path]) -> None:
        _write_state(
            self.dir,
            status,
            preliminary=self._count,
            written=written,
            files=[path.name for path in files],
        )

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


class RawWriter:
    """Append-only sink for scrape-only mode: ``raw_<proto>.txt``."""

    def __init__(self, root: Path) -> None:
        self.dir = _new_run(root)
        self._handles: dict[str, TextIO] = {}
        self._seen: set[tuple[str, int, str]] = set()
        self._count = 0
        _write_state(self.dir, "running")

    @property
    def count(self) -> int:
        return self._count

    def add(self, protocol: Protocol, proxies: set) -> None:
        proto = protocol.label.lower()
        handle = self._handles.get(proto)
        if handle is None:
            handle = (self.dir / f"raw_{proto}.txt").open("a", encoding="utf-8")
            self._handles[proto] = handle
        for proxy in proxies:
            key = (proxy.ip, proxy.port, proto)  # same address on another protocol is kept
            if key in self._seen:
                continue
            self._seen.add(key)
            handle.write(_line(proxy) + NEWLINE)
            self._count += 1
        handle.flush()

    def finish(self, status: str, *, written: int, files: list[Path]) -> None:
        _write_state(self.dir, status, raw=self._count, written=written, files=[n.name for n in files])

    def close(self) -> None:
        for handle in self._handles.values():
            if not handle.closed:
                handle.close()
        self._handles = {}

    def __enter__(self) -> RawWriter:
        return self

    def __exit__(self, *exc) -> None:
        self.close()
