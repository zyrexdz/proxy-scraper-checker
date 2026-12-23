from __future__ import annotations

from pathlib import Path

from proxy_scraper.checker import CheckResult
from proxy_scraper.parser import Proxy
from proxy_scraper.protocols import Protocol
from proxy_scraper.run_writer import LiveWriter, RawWriter


def _res(ip="1.2.3.4", port=80, proto=Protocol.HTTP, ok=True) -> CheckResult:
    return CheckResult(proxy=Proxy(ip, port), protocol=proto, latency_ms=50.0, ok=ok)


def test_live_writer_creates_run_folder(tmp_path: Path) -> None:
    writer = LiveWriter(tmp_path, ["txt"])
    try:
        assert writer.dir.exists()
        assert writer.dir.parent == tmp_path
        assert writer.dir.name.startswith("run_")
    finally:
        writer.close()


def test_live_writer_flushes_each_result(tmp_path: Path) -> None:
    writer = LiveWriter(tmp_path, ["txt"])
    try:
        writer.add(_res())
        lines = writer.results_path.read_text(encoding="utf-8").splitlines()
        assert len(lines) == 1
        assert '"ip": "1.2.3.4"' in lines[0]
        txt = (writer.dir / "preliminary_http.txt").read_text(encoding="utf-8").splitlines()
        assert txt == ["1.2.3.4:80"]
    finally:
        writer.close()


def test_live_writer_skips_failed(tmp_path: Path) -> None:
    writer = LiveWriter(tmp_path, ["txt"])
    try:
        writer.add(_res(ok=False))
        assert writer.count == 0
        assert writer.results_path.read_text(encoding="utf-8") == ""
    finally:
        writer.close()


def test_live_writer_accumulates(tmp_path: Path) -> None:
    writer = LiveWriter(tmp_path, [])
    try:
        writer.add(_res("1.2.3.4", 80))
        writer.add(_res("5.6.7.8", 80))
        assert writer.count == 2
        assert len(writer.results_path.read_text(encoding="utf-8").splitlines()) == 2
    finally:
        writer.close()


def test_raw_writer_dedupes_and_flushes(tmp_path: Path) -> None:
    writer = RawWriter(tmp_path)
    try:
        proxies = {Proxy("1.2.3.4", 80), Proxy("5.6.7.8", 80)}
        writer.add(Protocol.HTTP, proxies)
        writer.add(Protocol.HTTP, proxies)
        text = (writer.dir / "raw_http.txt").read_text(encoding="utf-8").splitlines()
        assert sorted(text) == ["1.2.3.4:80", "5.6.7.8:80"]
        assert writer.count == 2
    finally:
        writer.close()


def test_raw_writer_context_manager(tmp_path: Path) -> None:
    with RawWriter(tmp_path) as writer:
        writer.add(Protocol.SOCKS5, {Proxy("1.2.3.4", 1080)})
    assert (writer.dir / "raw_socks5.txt").exists()
