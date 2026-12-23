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
from .parser import Proxy
from .protocols import Protocol

CSV_FIELDS = (
    "ip",
    "port",
    "protocol",
    "verified",
    "reason",
    "latency_ms",
    "samples",
    "country",
    "country_of",
    "anonymity",
)


@contextmanager
def _atomic_file(path: Path) -> Iterator[IO[str]]:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp: Path | None = None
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


def _accepted(results: Iterable[CheckResult]) -> Iterator[CheckResult]:
    for result in results:
        if result.ok:
            yield result


def write_txt(results: Iterable[CheckResult], out_dir: Path | None = None) -> list[Path]:
    bucket: dict[Protocol, set[str]] = {}
    for r in _accepted(results):
        bucket.setdefault(r.protocol, set()).add(str(r.proxy))

    out: list[Path] = []
    for proto, addrs in bucket.items():
        if not addrs:
            continue
        path = _today_name(f"working_{proto.label.lower()}", "txt", out_dir)
        with _atomic_file(path) as fh:
            fh.write("\n".join(sorted(addrs)) + "\n")
        out.append(path)
    return out


def write_txt_url(results: Iterable[CheckResult], out_dir: Path | None = None) -> list[Path]:
    bucket: dict[Protocol, set[str]] = {}
    for r in _accepted(results):
        bucket.setdefault(r.protocol, set()).add(r.proxy.with_auth().to_url(r.protocol))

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
    accepted = list(_accepted(results))
    if not accepted:
        return []
    path = _today_name("working_all", "json", out_dir)
    with _atomic_file(path) as fh:
        fh.write("[")
        for index, result in enumerate(accepted):
            if index:
                fh.write(",")
            fh.write("\n  " + json.dumps(result.to_dict(), ensure_ascii=False))
        fh.write("\n]\n")
    return [path]


def write_csv(results: Iterable[CheckResult], out_dir: Path | None = None) -> list[Path]:
    rows = (r.to_dict() for r in _accepted(results))
    path = _today_name("working_all", "csv", out_dir)
    written = 0
    with _atomic_file(path) as fh:
        writer = csv.DictWriter(fh, fieldnames=list(CSV_FIELDS), extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow(row)
            written += 1
    if not written:
        path.unlink(missing_ok=True)
        return []
    return [path]


def write_combined(results: Iterable[CheckResult], out_dir: Path | None = None) -> list[Path]:
    lines: set[str] = set()
    for r in _accepted(results):
        lines.add(f"{r.protocol.scheme}://{r.proxy.with_auth().to_url(r.protocol).split('://', 1)[1]}")
    if not lines:
        return []
    path = _today_name("working_all", "txt", out_dir)
    with _atomic_file(path) as fh:
        fh.write("\n".join(sorted(lines)) + "\n")
    return [path]


WRITERS = {
    "txt": write_txt,
    "txt-url": write_txt_url,
    "json": write_json,
    "csv": write_csv,
    "combined": write_combined,
}


def write_unverified(
    rows: Iterable[tuple[Protocol, Proxy]], *, formats: list[str], out_dir: Path | None = None
) -> list[Path]:
    """Write scraped but untested rows under an explicit ``unverified_`` name."""
    items = list(rows)
    if not items:
        return []
    written: list[Path] = []
    if "txt" in formats:
        bucket: dict[Protocol, set[str]] = {}
        for proto, proxy in items:
            bucket.setdefault(proto, set()).add(str(proxy))
        for proto, addrs in bucket.items():
            path = _today_name(f"unverified_{proto.label.lower()}", "txt", out_dir)
            with _atomic_file(path) as fh:
                fh.write("\n".join(sorted(addrs)) + "\n")
            written.append(path)
    if "txt-url" in formats:
        bucket_url: dict[Protocol, set[str]] = {}
        for proto, proxy in items:
            bucket_url.setdefault(proto, set()).add(proxy.with_auth().to_url(proto))
        for proto, urls in bucket_url.items():
            path = _today_name(f"unverified_{proto.label.lower()}_url", "txt", out_dir)
            with _atomic_file(path) as fh:
                fh.write("\n".join(sorted(urls)) + "\n")
            written.append(path)
    if "json" in formats:
        path = _today_name("unverified_all", "json", out_dir)
        with _atomic_file(path) as fh:
            fh.write("[")
            for index, (proto, proxy) in enumerate(items):
                if index:
                    fh.write(",")
                record = {
                    "ip": proxy.ip,
                    "port": proxy.port,
                    "protocol": proto.value,
                    "verified": False,
                    "reason": "scrape-only",
                    "latency_ms": None,
                    "country": "",
                    "anonymity": "unknown",
                }
                fh.write("\n  " + json.dumps(record, ensure_ascii=False))
            fh.write("\n]\n")
        written.append(path)
    if "csv" in formats:
        path = _today_name("unverified_all", "csv", out_dir)
        with _atomic_file(path) as fh:
            writer = csv.DictWriter(fh, fieldnames=list(CSV_FIELDS), extrasaction="ignore")
            writer.writeheader()
            for proto, proxy in items:
                writer.writerow(
                    {
                        "ip": proxy.ip,
                        "port": proxy.port,
                        "protocol": proto.value,
                        "verified": False,
                        "reason": "scrape-only",
                        "country": "",
                        "anonymity": "unknown",
                    }
                )
        written.append(path)
    if "combined" in formats:
        path = _today_name("unverified_all", "txt", out_dir)
        lines = sorted({f"{proto.scheme}://{proxy}" for proto, proxy in items})
        with _atomic_file(path) as fh:
            fh.write("\n".join(lines) + "\n")
        written.append(path)
    return written


def write_all(
    results: Iterable[CheckResult], *, formats: list[str], out_dir: Path | None = None
) -> list[Path]:
    written: list[Path] = []
    for fmt in formats:
        writer = WRITERS.get(fmt)
        if writer is None:
            continue
        written.extend(writer(results, out_dir))
    return written
