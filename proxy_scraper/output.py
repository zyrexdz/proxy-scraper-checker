"""Output writers.

Persists the validated proxy set in the user's chosen format(s). Each format
has trade-offs:

    - txt        compact, human-readable, what every existing tool consumes
    - txt-url    same line count, but `protocol://ip:port` is what
                 modern HTTP clients expect (curl --proxy, requests, mitmproxy)
    - json       metadata per proxy - best for piping into other tools and
                 for post-run analysis
    - csv        spreadsheet-friendly, easy to filter by country/anonymity
"""

from __future__ import annotations

import csv
import json
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import IO

from .checker import CheckResult
from .protocols import Protocol


@contextmanager
def _atomic_file(path: Path) -> Iterator[IO[str]]:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = None
    try:
        with NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="", dir=path.parent, delete=False
        ) as stream:
            tmp = Path(stream.name)
            yield stream
        tmp.replace(path)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


def _default_dir(out_dir: Path | None) -> Path:
    return Path(out_dir) if out_dir is not None else Path(".")


def _today_name(stem: str, ext: str, out_dir: Path | None) -> Path:
    return _default_dir(out_dir) / f"{stem}_{date.today().isoformat()}.{ext}"


def write_txt(results: Iterable[CheckResult], out_dir: Path | None = None) -> list[Path]:
    """Write one file per protocol: ``working_<proto>_<date>.txt``."""
    bucket: dict[Protocol, list[str]] = {}
    for r in results:
        if not r.ok:
            continue
        bucket.setdefault(r.protocol, []).append(str(r.proxy))

    out: list[Path] = []
    for proto, addrs in bucket.items():
        if not addrs:
            continue
        path = _today_name(f"working_{proto.label.lower()}", "txt", out_dir)
        with _atomic_file(path) as fh:
            fh.write("\n".join(sorted(set(addrs))) + "\n")
        out.append(path)
    return out


def write_txt_url(results: Iterable[CheckResult], out_dir: Path | None = None) -> list[Path]:
    """Write one file per protocol: ``working_<proto>_url_<date>.txt``.

    Format: ``socks5://1.2.3.4:1080`` per line.
    """
    bucket: dict[Protocol, list[str]] = {}
    for r in results:
        if not r.ok:
            continue
        bucket.setdefault(r.protocol, []).append(r.proxy.with_auth().to_url(r.protocol))

    out: list[Path] = []
    for proto, urls in bucket.items():
        if not urls:
            continue
        path = _today_name(f"working_{proto.label.lower()}_url", "txt", out_dir)
        with _atomic_file(path) as fh:
            fh.write("\n".join(sorted(set(urls))) + "\n")
        out.append(path)
    return out


def write_json(results: Iterable[CheckResult], out_dir: Path | None = None) -> list[Path]:
    """Write a single JSON file with full metadata per proxy."""
    data = [r.to_dict() for r in results if r.ok]
    if not data:
        return []
    path = _today_name("working_all", "json", out_dir)
    with _atomic_file(path) as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
    return [path]


def write_csv(results: Iterable[CheckResult], out_dir: Path | None = None) -> list[Path]:
    """Write a single CSV file with header row."""
    rows = [r.to_dict() for r in results if r.ok]
    if not rows:
        return []
    path = _today_name("working_all", "csv", out_dir)
    fieldnames = ["ip", "port", "protocol", "user", "passwd", "latency_ms", "country", "anonymity"]
    with _atomic_file(path) as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    return [path]


def write_combined(results: Iterable[CheckResult], out_dir: Path | None = None) -> list[Path]:
    """Write a single TXT file with every working proxy, all protocols mixed."""
    lines = sorted({str(r.proxy) for r in results if r.ok})
    if not lines:
        return []
    path = _today_name("working_all", "txt", out_dir)
    with _atomic_file(path) as fh:
        fh.write("\n".join(lines) + "\n")
    return [path]


# Format registry - used by the CLI to map user-friendly names to writers.
WRITERS = {
    "txt": write_txt,
    "txt-url": write_txt_url,
    "json": write_json,
    "csv": write_csv,
    "combined": write_combined,
}


def write_all(
    results: Iterable[CheckResult], *, formats: list[str], out_dir: Path | None = None
) -> list[Path]:
    """Invoke each requested writer and return the combined list of files written."""
    written: list[Path] = []
    results = list(results)
    for fmt in formats:
        writer = WRITERS.get(fmt)
        if writer is None:
            continue
        written.extend(writer(results, out_dir))
    return written
