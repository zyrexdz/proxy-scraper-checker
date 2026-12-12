"""Tests for output writers."""

from __future__ import annotations

from pathlib import Path

from proxy_scraper.anonymity import Anonymity
from proxy_scraper.checker import CheckResult
from proxy_scraper.output import (
    write_combined,
    write_csv,
    write_json,
    write_scraped,
    write_txt,
    write_txt_url,
)
from proxy_scraper.parser import Proxy, parse_by_protocol
from proxy_scraper.protocols import Protocol


def _results() -> list[CheckResult]:
    return [
        CheckResult(
            proxy=Proxy("1.2.3.4", 80),
            protocol=Protocol.HTTP,
            latency_ms=120.5,
            samples_ms=(110.0, 131.0),
            anonymity=Anonymity.ELITE,
            country="US",
            ok=True,
        ),
        CheckResult(
            proxy=Proxy("5.6.7.8", 1080, "user", "pass"),
            protocol=Protocol.SOCKS5,
            latency_ms=84.0,
            ok=True,
        ),
        CheckResult(
            proxy=Proxy("9.9.9.9", 3128),
            protocol=Protocol.HTTP,
            ok=False,  # should be excluded from outputs
        ),
    ]


def test_write_txt_per_protocol(tmp_path: Path) -> None:
    paths = write_txt(_results(), out_dir=tmp_path)
    names = {p.name for p in paths}
    assert any(name.startswith("working_http_") for name in names)
    assert any(name.startswith("working_socks5_") for name in names)

    # Each file has exactly the working proxies, one per line.
    for p in paths:
        content = p.read_text(encoding="utf-8").strip().splitlines()
        if p.name.startswith("working_http_"):
            assert "1.2.3.4:80" in content
        else:
            assert "user:pass@5.6.7.8:1080" in content


def test_write_txt_url_uses_scheme(tmp_path: Path) -> None:
    paths = write_txt_url(_results(), out_dir=tmp_path)
    for p in paths:
        content = p.read_text(encoding="utf-8").strip().splitlines()
        if p.name.startswith("working_socks5_"):
            assert "socks5h://user:pass@5.6.7.8:1080" in content


def test_write_json_includes_metadata(tmp_path: Path) -> None:
    paths = write_json(_results(), out_dir=tmp_path)
    assert len(paths) == 1
    import json as _json

    data = _json.loads(paths[0].read_text(encoding="utf-8"))
    assert len(data) == 2  # only working
    by_ip = {d["ip"]: d for d in data}
    assert by_ip["1.2.3.4"]["latency_ms"] == 120.5
    assert by_ip["1.2.3.4"]["country"] == "US"
    assert by_ip["1.2.3.4"]["anonymity"] == "elite"


def test_write_csv(tmp_path: Path) -> None:
    paths = write_csv(_results(), out_dir=tmp_path)
    assert len(paths) == 1
    text = paths[0].read_text(encoding="utf-8")
    assert "ip,port,protocol" in text.splitlines()[0]
    assert "1.2.3.4,80,http,US,elite" in text.replace(" ", "") or "1.2.3.4,80,http" in text


def test_write_txt_skips_empty_protocols(tmp_path: Path) -> None:
    only_socks4 = [
        CheckResult(proxy=Proxy("1.2.3.4", 1080), protocol=Protocol.SOCKS4, ok=False),
    ]
    paths = write_txt(only_socks4, out_dir=tmp_path)
    assert paths == []


def test_write_scraped_creates_protocol_separated_non_working_files(tmp_path: Path) -> None:
    data = {
        Protocol.HTTP: {Proxy("1.2.3.4", 80)},
        Protocol.SOCKS4: {Proxy("5.6.7.8", 1080)},
        Protocol.SOCKS5: {Proxy("9.9.9.9", 1080)},
    }
    paths = write_scraped(data, formats=["txt", "txt-url"], out_dir=tmp_path)
    assert len(paths) == 6
    assert all(p.name.startswith("scraped_") for p in paths)
    by_name = {p.name: p.read_text(encoding="utf-8").strip() for p in paths}
    assert any(
        name.startswith("scraped_http_") and content == "1.2.3.4:80"
        for name, content in by_name.items()
    )
    assert any(
        name.startswith("scraped_socks4_") and content == "5.6.7.8:1080"
        for name, content in by_name.items()
    )
    assert any(
        name.startswith("scraped_socks5_url_") and content == "socks5h://9.9.9.9:1080"
        for name, content in by_name.items()
    )


def test_combined_output_preserves_protocol_identity(tmp_path: Path) -> None:
    results = [
        CheckResult(proxy=Proxy("1.2.3.4", 1080), protocol=Protocol.SOCKS5, ok=True),
        CheckResult(proxy=Proxy("1.2.3.4", 1080), protocol=Protocol.HTTP, ok=True),
    ]
    paths = write_combined(results, out_dir=tmp_path)
    lines = set(paths[0].read_text(encoding="utf-8").splitlines())
    assert lines == {"http://1.2.3.4:1080", "socks5h://1.2.3.4:1080"}


def test_six_schemes_end_up_in_three_files(tmp_path: Path) -> None:
    schemes = ("http", "https", "socks4", "socks4a", "socks5", "socks5h")
    text = "\n".join(f"{s}://8.8.8.{i}:3000" for i, s in enumerate(schemes, 1))
    results = [
        CheckResult(proxy=proxy, protocol=protocol, ok=True)
        for protocol, proxies in parse_by_protocol(text).items()
        for proxy in proxies
    ]
    files = {
        p.name.rsplit("_", 1)[0]: p.read_text(encoding="utf-8").split()
        for p in write_txt(results, out_dir=tmp_path)
    }
    assert files == {
        "working_http": ["8.8.8.1:3000", "8.8.8.2:3000"],
        "working_socks4": ["8.8.8.3:3000", "8.8.8.4:3000"],
        "working_socks5": ["8.8.8.5:3000", "8.8.8.6:3000"],
    }
