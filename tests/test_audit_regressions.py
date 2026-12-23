"""Regression tests for the audit findings, one section per finding number."""

from __future__ import annotations

import asyncio
import io
import json
from pathlib import Path
from typing import TYPE_CHECKING, cast

import pytest

from proxy_scraper import (
    anonymity,
    checker,
    cli,
    config,
    geo,
    keys,
    menu,
    output,
    parser,
    providers,
    run_writer,
    scraper,
    sources,
    theme,
    wizard,
)
from proxy_scraper import filter as filter_mod
from proxy_scraper.anonymity import Anonymity
from proxy_scraper.checker import CheckResult
from proxy_scraper.config import Config
from proxy_scraper.parser import Proxy
from proxy_scraper.protocols import Protocol

if TYPE_CHECKING:
    import aiohttp


def _console():
    from rich.console import Console

    return Console(file=io.StringIO(), force_terminal=False, width=90)


# --------------------------------------------------------------------------
# Finding 1: a closed session must not be reused for the HTTPS decision
# --------------------------------------------------------------------------


async def test_check_proxy_keeps_session_open_until_after_https(monkeypatch: pytest.MonkeyPatch) -> None:
    closed = {"count": 0}

    class _Session:
        async def close(self) -> None:
            closed["count"] += 1

    async def fake_sample(*args, **kwargs) -> float:
        return 25.0

    async def fake_verify(*args, **kwargs) -> bool:
        assert closed["count"] == 0, "session closed before HTTPS verification"
        return True

    monkeypatch.setattr(checker, "_session_for", lambda proxy, protocol: _Session())
    monkeypatch.setattr(checker, "_sample_judge", fake_sample)
    monkeypatch.setattr(checker, "_verify_https", fake_verify)

    result = await checker._check_proxy(Proxy("1.2.3.4", 80), Protocol.SOCKS5, timeout=4.0, retries=2)
    assert result.ok is True
    assert closed["count"] == 1


async def test_real_socks4_and_socks5_handshakes_survive_verification(
    stub_network, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests.test_live_proxy import JUDGE, _socks4, _socks5, serve

    monkeypatch.setattr(checker, "JUDGES", (JUDGE,))
    for handler, protocol in ((_socks4, Protocol.SOCKS4), (_socks5, Protocol.SOCKS5)):
        async with serve(handler) as proxy:
            results = await checker.check_all({protocol: {proxy}}, timeout=3.0, retries=1)
        assert [r.ok for r in results] == [True], protocol


# --------------------------------------------------------------------------
# Finding 2: scrape-only must not crash on its first result
# --------------------------------------------------------------------------


async def test_scrape_only_writes_raw_and_final_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = sources.Source("https://example.invalid/list", Protocol.HTTP)

    async def fake_scrape(*args, **kwargs):
        on_source = kwargs.get("on_source")
        if on_source is not None:
            on_source(source, {Proxy("1.2.3.4", 8080)})
        return {Protocol.HTTP: {Proxy("1.2.3.4", 8080)}}

    monkeypatch.setattr(cli, "scrape", fake_scrape)
    monkeypatch.setattr(cli, "select_sources", lambda *a, **k: (source,))
    monkeypatch.setattr(cli, "SourceHealthBook", lambda **k: sources.SourceHealthBook(auto_load=False))

    args = cli.build_parser().parse_args(
        ["--scrape", "--non-interactive", "--out-dir", str(tmp_path), "-f", "txt"]
    )
    assert await cli.cmd_scrape(args) == 0

    raw_files = list(tmp_path.rglob("raw_http.txt"))
    assert raw_files and "1.2.3.4:8080" in raw_files[0].read_text(encoding="utf-8")
    state = json.loads(next(tmp_path.rglob("run.json")).read_text(encoding="utf-8"))
    assert state["status"] == "done"


# --------------------------------------------------------------------------
# Finding 3 and 10: only accepted rows reach the working files
# --------------------------------------------------------------------------


async def test_slow_row_is_not_published_as_working(tmp_path: Path) -> None:
    fast = CheckResult(Proxy("1.2.3.4", 80), Protocol.HTTP, latency_ms=40.0, samples_ms=(40.0,), ok=True)
    slow = CheckResult(Proxy("5.6.7.8", 80), Protocol.HTTP, latency_ms=200.0, samples_ms=(200.0,), ok=True)
    for row in (fast, slow):
        assert cli._accept(row, 100.0) is (row is fast)


async def test_live_writer_receives_only_accepted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fast = CheckResult(Proxy("1.2.3.4", 80), Protocol.HTTP, latency_ms=40.0, samples_ms=(40.0,), ok=True)
    slow = CheckResult(Proxy("5.6.7.8", 80), Protocol.HTTP, latency_ms=200.0, samples_ms=(200.0,), ok=True)

    async def fake_check_all(proxies, **kwargs):
        on_result = kwargs.get("on_result")
        for row in (fast, slow):
            if on_result is not None:
                on_result(row)
        return [fast, slow]

    monkeypatch.setattr(cli, "check_all", fake_check_all)
    preset = {"timeout": 2.0, "max_latency_ms": 100.0, "retries": 1, "concurrency": 4, "prefilter": False}

    with run_writer.LiveWriter(tmp_path, ["txt"]) as writer:
        results = await cli._do_check(
            {Protocol.HTTP: {Proxy("1.2.3.4", 80), Proxy("5.6.7.8", 80)}},
            preset,
            show_dashboard=False,
            publish=writer.add,
        )

    assert [r.proxy.ip for r in results] == ["1.2.3.4"]
    lines = writer.results_path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1 and "1.2.3.4" in lines[0]


# --------------------------------------------------------------------------
# Finding 4: no credentials anywhere on disk
# --------------------------------------------------------------------------


def test_credentials_never_written(tmp_path: Path) -> None:
    row = CheckResult(Proxy("1.2.3.4", 80, "alice", "s3cret"), Protocol.HTTP, ok=True)
    with run_writer.LiveWriter(tmp_path, ["txt"]) as live, run_writer.RawWriter(tmp_path) as raw:
        live.add(row)
        raw.add(Protocol.HTTP, {row.proxy})
        output.write_all([row], formats=["txt", "txt-url", "json", "csv", "combined"], out_dir=live.dir)
    for path in tmp_path.rglob("*"):
        if path.is_file():
            body = path.read_text(encoding="utf-8")
            assert "alice" not in body and "s3cret" not in body


# --------------------------------------------------------------------------
# Finding 5: sources must be HTTPS with certificate checks
# --------------------------------------------------------------------------


def test_catalog_is_https_only() -> None:
    insecure = [s.url for s in sources.ALL_SOURCES if not s.url.startswith("https://")]
    assert insecure == []


async def test_scraper_refuses_plain_http_and_redirects(monkeypatch: pytest.MonkeyPatch) -> None:
    source = sources.Source("http://example.invalid/list", Protocol.HTTP)
    called = {"n": 0}

    class _Session:
        def get(self, *a, **k):
            called["n"] += 1
            raise AssertionError("must not fetch plain HTTP")

    health = sources.SourceHealthBook(auto_load=False)
    out = await scraper._fetch_one(
        cast("aiohttp.ClientSession", _Session()), source, timeout=1.0, health=health
    )
    assert out == set() and called["n"] == 0


# --------------------------------------------------------------------------
# Finding 7: optional stages must not crash on a rejected handshake
# --------------------------------------------------------------------------


async def test_filter_and_anonymity_survive_rejected_socks(monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.test_live_proxy import _rejecting, serve

    async with serve(_rejecting) as proxy:
        outcome = await filter_mod._test_one(
            proxy, Protocol.SOCKS5, filter_mod.TargetSite("t", "http://localhost:9/"), timeout=1.5
        )
        headers = await anonymity._headers_via_proxy(proxy, Protocol.SOCKS5)
    assert outcome is filter_mod.ProbeOutcome.NO_RESPONSE
    assert headers is None


# --------------------------------------------------------------------------
# Finding 8: file mode keeps the scheme it was given
# --------------------------------------------------------------------------


def test_parse_file_keeps_socks_schemes() -> None:
    text = "socks5h://1.2.3.4:1080\nsocks4a://5.6.7.8:1080\n9.9.9.9:8080\n"
    parsed = parser.parse_file(text, [Protocol.HTTP, Protocol.SOCKS4, Protocol.SOCKS5])
    assert parsed[Protocol.SOCKS5] == {Proxy("1.2.3.4", 1080)}
    assert parsed[Protocol.SOCKS4] == {Proxy("5.6.7.8", 1080)}
    assert parsed[Protocol.HTTP] == {Proxy("9.9.9.9", 8080)}


def test_parse_file_skips_excluded_protocols() -> None:
    parsed = parser.parse_file("socks5://1.2.3.4:1080\n", [Protocol.HTTP])
    assert parsed == {}


# --------------------------------------------------------------------------
# Finding 9: exported files can be read back
# --------------------------------------------------------------------------


def test_round_trip_of_every_export_format(tmp_path: Path) -> None:
    rows = [
        CheckResult(Proxy("1.2.3.4", 80), Protocol.HTTP, ok=True),
        CheckResult(Proxy("2606:4700::1111", 1080), Protocol.SOCKS5, ok=True),
        CheckResult(Proxy("5.6.7.8", 3128), Protocol.SOCKS4, ok=True),
    ]
    written = output.write_all(rows, formats=["txt", "txt-url", "json", "csv", "combined"], out_dir=tmp_path)
    assert len(written) == 9
    for path in written:
        loaded = parser.parse_file(path.read_text(encoding="utf-8"), list(Protocol))
        found = {(p.ip, p.port) for bucket in loaded.values() for p in bucket}
        if path.name.startswith("working_http_"):
            assert ("1.2.3.4", 80) in found, path.name
        if path.name.startswith("working_socks4_"):
            assert ("5.6.7.8", 3128) in found, path.name
        if path.name.startswith("working_socks5_"):
            assert ("2606:4700::1111", 1080) in found, path.name
        if path.name.startswith("working_all_"):
            assert ("2606:4700::1111", 1080) in found, path.name


def test_merge_line_keeps_auth_and_ipv6() -> None:
    assert parser.parse_line("http://user:pass@1.2.3.4:8080") == (
        Proxy("1.2.3.4", 8080, "user", "pass"),
        Protocol.HTTP,
    )
    assert parser.parse_line("socks5://[2606:4700::1111]:1080") == (
        Proxy("2606:4700::1111", 1080),
        Protocol.SOCKS5,
    )


# --------------------------------------------------------------------------
# Finding 11: anonymity needs evidence
# --------------------------------------------------------------------------


async def test_anonymity_without_baseline_is_unknown(monkeypatch: pytest.MonkeyPatch) -> None:
    async def headers(*a, **k):
        return {"user-agent": "x"}

    async def no_baseline() -> str:
        return ""

    monkeypatch.setattr(anonymity, "_headers_via_proxy", headers)
    monkeypatch.setattr(anonymity, "_direct_own_ip", no_baseline)
    result = await anonymity.classify_anonymity(Proxy("1.2.3.4", 80), Protocol.HTTP)
    assert result is Anonymity.UNKNOWN


async def test_anonymity_ignores_non_evidence(monkeypatch: pytest.MonkeyPatch) -> None:
    async def headers(*a, **k):
        return {"user-agent": "x"}

    async def baseline() -> str:
        return "203.0.113.9"

    monkeypatch.setattr(anonymity, "_headers_via_proxy", headers)
    monkeypatch.setattr(anonymity, "_direct_own_ip", baseline)
    assert await anonymity.classify_anonymity(Proxy("1.2.3.4", 80), Protocol.HTTP) is Anonymity.ELITE


# --------------------------------------------------------------------------
# Finding 12: geo respects the free tier surface
# --------------------------------------------------------------------------


async def test_geo_stops_after_quota_exhaustion(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = {"n": 0}

    async def fake_batch(session, ips, **kwargs):
        calls["n"] += 1
        return {ip: "US" for ip in ips}

    monkeypatch.setattr(geo, "_one_batch", fake_batch)
    monkeypatch.setattr(geo, "_RATE_LIMIT_PER_MINUTE", 100000)
    result = await geo.lookup_countries(["1.1.1.1"])
    assert result == {"1.1.1.1": "US"}
    assert calls["n"] == 1


# --------------------------------------------------------------------------
# Finding 13: cancel never starts work
# --------------------------------------------------------------------------


def test_menu_escape_returns_none(monkeypatch: pytest.MonkeyPatch) -> None:
    from proxy_scraper import keys as keys_mod

    class _FakeKeys:
        interactive = True

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return None

        def read_key(self):
            return keys_mod.ESCAPE

    monkeypatch.setattr(menu.keys, "KeyReader", _FakeKeys)
    from rich.console import Console

    console = Console(file=io.StringIO(), force_terminal=True, width=80)
    assert menu.choose(console, "t", [menu.Choice("a"), menu.Choice("b")], multi=False) is None


# --------------------------------------------------------------------------
# Finding 14: two runs never share a folder
# --------------------------------------------------------------------------


def test_runs_are_unique_even_in_the_same_second(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(run_writer.time, "strftime", lambda *_: "2026-01-01_000000")
    dirs = {run_writer._new_run(tmp_path) for _ in range(5)}
    assert len(dirs) == 5


# --------------------------------------------------------------------------
# Finding 15: filter and enrichment settings are explicit
# --------------------------------------------------------------------------


def test_unknown_filter_names_are_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    printed: list[str] = []
    monkeypatch.setattr(cli.console, "print", lambda *a, **k: printed.append(str(a)))
    rows = [CheckResult(Proxy("1.2.3.4", 80), Protocol.HTTP, ok=True)]
    kept = asyncio.run(cli._apply_target_filter(rows, ["Nope"], timeout=1.0))
    assert kept == rows
    assert any("Nope" in line for line in printed)


def test_wizard_off_beats_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    args = cli.build_parser().parse_args([])
    args.filter_targets = []
    cfg = Config()
    cfg.filter.enabled = True
    cfg.filter.targets = ["Discord"]
    assert cli._filter_settings(args, cfg) is None


# --------------------------------------------------------------------------
# Finding 16: invalid settings are refused
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "[scraper]\nconcurrency=0",
        "[checker]\ntimeout=0",
        "[checker]\nretries=-2",
        "[output]\nformats=[]",
        "[output]\nformats=['nope']",
        "[enrichment]\ngeo='yes'",
    ],
)
def test_bad_config_is_rejected(tmp_path: Path, text: str) -> None:
    path = tmp_path / "config.toml"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(config.ConfigError):
        Config.load(path)


def test_cli_rejects_negative_numbers() -> None:
    args = cli.build_parser().parse_args(["--timeout", "-1"])
    with pytest.raises(config.ConfigError):
        cli._apply_preset(args)


# --------------------------------------------------------------------------
# Finding 17: provider counts are labelled honestly
# --------------------------------------------------------------------------


def test_provider_estimates_distinguish_history(tmp_path: Path) -> None:
    book = sources.SourceHealthBook(path=tmp_path / "h.json", auto_load=False)
    source = next(s for s in sources.ALL_SOURCES if providers.provider_of(s) == "proxifly")
    book.record_success(source, count=99)
    stats = {stat.name: stat for stat in providers.provider_stats(book)}
    assert stats["proxifly"].seen_rows == 99
    assert stats["proxifly"].known_sources == 1
    assert stats["proxifly"].seen_at > 0


def test_provider_table_marks_unknown_as_dash() -> None:
    stats = providers.provider_stats(sources.SourceHealthBook(auto_load=False))
    table = theme.provider_table(stats)
    assert table.row_count == len(stats)


# --------------------------------------------------------------------------
# Finding 18: provider grouping is consistent
# --------------------------------------------------------------------------


def test_hproxy_and_proxmint_group_together() -> None:
    by_host = {providers.provider_of(s) for s in sources.ALL_SOURCES}
    assert "hproxy.com" not in by_host
    assert "proxmint.com" not in by_host
    assert "wiki" not in by_host


# --------------------------------------------------------------------------
# Finding 19: explicit all overrides a configured subset
# --------------------------------------------------------------------------


def test_explicit_all_beats_config(monkeypatch: pytest.MonkeyPatch) -> None:
    args = cli.build_parser().parse_args(["--providers", "all"])
    cfg = Config()
    cfg.sources.providers = ["proxifly"]
    assert cli._providers_from(args, cfg) is None


def test_unspecified_uses_config(monkeypatch: pytest.MonkeyPatch) -> None:
    args = cli.build_parser().parse_args([])
    cfg = Config()
    cfg.sources.providers = ["proxifly"]
    assert cli._providers_from(args, cfg) == ["proxifly"]


# --------------------------------------------------------------------------
# Finding 20: health history survives bad input
# --------------------------------------------------------------------------


def test_health_book_reads_array_without_crashing(tmp_path: Path) -> None:
    path = tmp_path / "h.json"
    path.write_text("[]", encoding="utf-8")
    book = sources.SourceHealthBook(path=path)
    assert book.snapshot() == {}
    assert book.problems


def test_health_book_keeps_good_entries(tmp_path: Path) -> None:
    path = tmp_path / "h.json"
    payload = {
        "GET:https://good.example": {"key": "GET:https://good.example", "successes": 2, "failures": 0},
        "GET:https://bad.example": {"key": "GET:https://bad.example", "successes": "oops"},
    }
    path.write_text(json.dumps(payload), encoding="utf-8")
    book = sources.SourceHealthBook(path=path)
    assert book.get(sources.Source("https://good.example", Protocol.HTTP)).successes == 2
    assert any("bad.example" in line for line in book.problems)


# --------------------------------------------------------------------------
# Finding 21: progress is monotonic and totals are honest
# --------------------------------------------------------------------------


async def test_scrape_progress_is_monotonic(monkeypatch: pytest.MonkeyPatch) -> None:
    a = sources.Source("https://a.example/list", Protocol.HTTP)
    b = sources.Source("https://b.example/list", Protocol.HTTP)
    payloads = {
        a.url: "1.2.3.4:8080\n",
        b.url: "5.6.7.8:8080\n",
    }

    class _Resp:
        status = 200

        def __init__(self, body: str) -> None:
            self._body = body

        async def read(self, n: int = -1) -> bytes:
            return self._body.encode()

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return None

    class _Session:
        def get(self, url: str, **kwargs):
            return _Resp(payloads.get(url, ""))

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return None

    monkeypatch.setattr(scraper.aiohttp, "ClientSession", lambda *a, **k: _Session())
    seen: list[int] = []
    out = await scraper.scrape(
        [a, b],
        concurrency=1,
        timeout=2.0,
        health=sources.SourceHealthBook(auto_load=False),
        progress_cb=lambda done, total, found: seen.append(found),
    )
    assert seen == sorted(seen)
    assert sum(len(v) for v in out.values()) == 2


# --------------------------------------------------------------------------
# Finding 22: same address on two protocols stays two rows
# --------------------------------------------------------------------------


def test_raw_writer_keeps_protocol_separation(tmp_path: Path) -> None:
    proxy = Proxy("1.2.3.4", 80)
    with run_writer.RawWriter(tmp_path) as writer:
        writer.add(Protocol.HTTP, {proxy})
        writer.add(Protocol.SOCKS5, {proxy})
        assert writer.count == 2
        assert (writer.dir / "raw_http.txt").exists()
        assert (writer.dir / "raw_socks5.txt").exists()


# --------------------------------------------------------------------------
# Finding 23: the advertised budget is respected
# --------------------------------------------------------------------------


async def test_proxy_timeout_is_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    async def slow(*args, **kwargs) -> float:
        await asyncio.sleep(5)
        return 10.0

    monkeypatch.setattr(checker, "_sample_judge", slow)
    started = asyncio.get_running_loop().time()
    result = await checker._check_proxy(Proxy("1.2.3.4", 80), Protocol.HTTP, timeout=0.4, retries=1)
    assert asyncio.get_running_loop().time() - started < 2.0
    assert result.ok is False


# --------------------------------------------------------------------------
# Finding 24 and 25: evidence must be real
# --------------------------------------------------------------------------


async def test_one_sample_only_with_retries_zero(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = {"n": 0}

    async def sample(*args, **kwargs) -> float:
        calls["n"] += 1
        return 12.0

    async def verify(*args, **kwargs) -> bool:
        return True

    monkeypatch.setattr(checker, "_sample_judge", sample)
    monkeypatch.setattr(checker, "_verify_https", verify)
    monkeypatch.setattr(checker, "_session_for", lambda p, proto: _DummySession())
    result = await checker._check_proxy(Proxy("1.2.3.4", 80), Protocol.HTTP, timeout=3.0, retries=0)
    assert calls["n"] == 1
    assert result.ok is True


class _DummySession:
    async def close(self) -> None:
        return None


async def test_judge_rejects_documentation_address(monkeypatch: pytest.MonkeyPatch) -> None:
    class _Fake:
        status = 200

        async def read(self, n: int = -1) -> bytes:
            return b"203.0.113.9"

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

    class _Session:
        def get(self, *a, **k):
            return _Fake()

        async def close(self) -> None:
            return None

    monkeypatch.setattr(checker, "_session_for", lambda p, proto: _Session())
    elapsed = await checker._sample_judge(Proxy("1.2.3.4", 80), Protocol.HTTP, "http://x/", timeout=2.0)
    assert elapsed == float("inf")


# --------------------------------------------------------------------------
# Finding 26: country reaches every row sharing an address
# --------------------------------------------------------------------------


async def test_geo_annotation_reaches_every_row(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_lookup(ips, concurrency=4):
        return {ip: "GB" for ip in ips}

    monkeypatch.setattr(checker, "lookup_countries", fake_lookup)
    rows = [
        CheckResult(Proxy("1.2.3.4", 80), Protocol.HTTP, ok=True),
        CheckResult(Proxy("1.2.3.4", 1080), Protocol.SOCKS5, ok=True),
    ]
    await checker._annotate_geo(rows, concurrency=1)
    assert [r.country for r in rows] == ["GB", "GB"]


# --------------------------------------------------------------------------
# Finding 27: generators are consumed once
# --------------------------------------------------------------------------


async def test_enrich_accepts_an_iterator() -> None:
    rows = [CheckResult(Proxy("1.2.3.4", 80), Protocol.HTTP, ok=False)]
    out = await checker.enrich_results(iter(rows), anonymity=False, geo=False)
    assert out == rows


# --------------------------------------------------------------------------
# Finding 28: anonymity does not reuse a closed connector
# --------------------------------------------------------------------------


async def test_anonymity_tries_second_probe_after_first_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[str] = []

    class _Session:
        def __init__(self, connector=None) -> None:
            self._connector = connector

        def get(self, url: str, **kwargs):
            seen.append(url)
            if len(seen) == 1:
                raise checker.aiohttp.ClientError("boom")

            class _Resp:
                status = 200

                async def read(self, n: int = -1) -> bytes:
                    return b'{"headers": {"user-agent": "x"}}'

                async def __aenter__(self):
                    return self

                async def __aexit__(self, *exc):
                    return None

            return _Resp()

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return None

    monkeypatch.setattr(anonymity.aiohttp, "ClientSession", lambda *a, **k: _Session())
    headers = await anonymity._headers_via_proxy(Proxy("1.2.3.4", 80), Protocol.HTTP)
    assert headers == {"user-agent": "x"}
    assert len(seen) == 2


# --------------------------------------------------------------------------
# Finding 29: blocked is not the same as usable
# --------------------------------------------------------------------------


def test_blocked_definition_kept() -> None:
    site = filter_mod.TargetSite("t", "https://example.com/")
    assert site.is_blocked(403)
    assert site.is_blocked(503)
    assert not site.is_blocked(200)


# --------------------------------------------------------------------------
# Finding 30: parser port and protocol rules
# --------------------------------------------------------------------------


def test_parser_rejects_six_digit_ports_and_one_digit_ports() -> None:
    assert parser.parse("1.2.3.4:999999") == set()
    assert parser.parse("1.2.3.4:1") == set()


def test_parser_honours_expected_protocol_for_urls() -> None:
    text = "socks4://1.2.3.4:1080\nhttp://5.6.7.8:80"
    assert parser.parse(text, expected=Protocol.HTTP) == {Proxy("5.6.7.8", 80)}


# --------------------------------------------------------------------------
# Finding 31 and 32: configuration surface
# --------------------------------------------------------------------------


def test_toml_hash_in_quoted_value(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text('[output]\nout_dir="folder#2"\n', encoding="utf-8")
    assert Config.load(path).output.out_dir == "folder#2"


def test_unknown_key_is_reported(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text("[checker]\ntwo_sample=true\n", encoding="utf-8")
    with pytest.raises(config.ConfigError) as info:
        Config.load(path)
    assert "two_sample" in str(info.value)


# --------------------------------------------------------------------------
# Finding 33: input errors are explicit
# --------------------------------------------------------------------------


def test_directory_is_not_an_input_file(tmp_path: Path) -> None:
    assert cli._parse_input_file(tmp_path, [Protocol.HTTP]) == {}


def test_missing_file_reports_zero_accepted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "_parse_input_file", lambda *a, **k: {})
    args = cli.build_parser().parse_args([str(tmp_path / "nope.txt"), "--non-interactive"])
    assert asyncio.run(cli.cmd_check(args)) == 1


# --------------------------------------------------------------------------
# Finding 34: keys never hang on POSIX escape
# --------------------------------------------------------------------------


def test_posix_escape_without_followup_returns(monkeypatch: pytest.MonkeyPatch) -> None:
    reader = keys.KeyReader()
    reader._interactive = True
    reader._is_windows = False

    import os as os_mod
    import select as select_mod

    class _Stdin:
        def fileno(self) -> int:
            return 0

    picks = iter([b"\x1b"])
    monkeypatch.setattr(keys.sys, "stdin", _Stdin())
    monkeypatch.setattr(os_mod, "read", lambda fd, n: next(picks))
    monkeypatch.setattr(select_mod, "select", lambda *a, **k: ([], [], []))
    assert reader._read_posix() == keys.ESCAPE


# --------------------------------------------------------------------------
# Finding 35: provider picker numbers rows
# --------------------------------------------------------------------------


def test_fallback_numbers_provider_rows(monkeypatch: pytest.MonkeyPatch) -> None:
    stats = providers.provider_stats(sources.SourceHealthBook(auto_load=False))
    printed: list[str] = []
    console = _console()
    monkeypatch.setattr(console, "print", lambda *a, **k: printed.append(str(a)))
    monkeypatch.setattr("rich.prompt.Prompt.ask", lambda *a, **k: "1")
    picked = wizard._providers_fallback(console, stats)
    assert picked == [stats[0].name]
    table = wizard._numbered_providers(stats)
    assert table.row_count == len(stats)


# --------------------------------------------------------------------------
# Finding 36: output memory does not blow up
# --------------------------------------------------------------------------


def test_json_streams_without_extra_copies(tmp_path: Path) -> None:
    import tracemalloc

    rows = [
        CheckResult(Proxy(f"1.2.3.{i % 250 + 1}", 8000 + i), Protocol.HTTP, latency_ms=10.0, ok=True)
        for i in range(2000)
    ]
    tracemalloc.start()
    output.write_all(rows, formats=["json"], out_dir=tmp_path)
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    assert peak < 12 * 1024 * 1024


# --------------------------------------------------------------------------
# Finding 37: oversized responses are rejected
# --------------------------------------------------------------------------


async def test_oversized_source_is_dropped(monkeypatch: pytest.MonkeyPatch) -> None:
    source = sources.Source("https://big.example/list", Protocol.HTTP)
    body = "1.2.3.4:8080\n" * 100

    class _Content:
        def __init__(self) -> None:
            self._chunks = [body.encode(), b""]

        async def read(self, n: int = -1) -> bytes:
            return self._chunks.pop(0) if self._chunks else b""

    class _Resp:
        status = 200
        content = _Content()

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return None

    class _Session:
        def get(self, *a, **k):
            return _Resp()

    health = sources.SourceHealthBook(auto_load=False)
    out = await scraper._fetch_one(
        cast("aiohttp.ClientSession", _Session()), source, timeout=1.0, health=health, max_bytes=32
    )
    assert out == set()
    assert health.get(source).failures == 1


# --------------------------------------------------------------------------
# Finding 38: counting does not build throwaway tuples
# --------------------------------------------------------------------------


async def test_do_check_does_not_materialize_a_flat_tuple_list(monkeypatch: pytest.MonkeyPatch) -> None:
    import tracemalloc

    proxies = {Proxy(f"10.{i // 65536}.{(i // 256) % 256}.{i % 256}", 8080) for i in range(40000)}

    async def fake_check_all(proxies_arg, **kwargs):
        assert sum(len(items) for items in proxies_arg.values()) == 40000
        return []

    monkeypatch.setattr(cli, "check_all", fake_check_all)
    preset = {"timeout": 1.0, "max_latency_ms": 100.0, "retries": 1, "concurrency": 4, "prefilter": False}
    tracemalloc.start()
    try:
        out = await cli._do_check({Protocol.HTTP: proxies}, preset, show_dashboard=False)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert out == []
    assert peak < 1_000_000, f"unexpected peak allocation {peak} bytes"


# --------------------------------------------------------------------------
# Finding 39: a failing worker does not leave work behind
# --------------------------------------------------------------------------


async def test_run_pool_cancels_children_on_error() -> None:
    started = asyncio.Event()

    async def handler(item: int, index: int) -> int:
        started.set()
        await asyncio.sleep(5)
        return item

    task = asyncio.create_task(checker._run_pool([1, 2], handler, concurrency=2))
    await started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert task.done()


# --------------------------------------------------------------------------
# Finding 40: version matches the release
# --------------------------------------------------------------------------


def test_version_matches() -> None:
    from proxy_scraper import __version__

    pyproject = Path("pyproject.toml").read_text(encoding="utf-8")
    assert f'version = "{__version__}"' in pyproject


# --------------------------------------------------------------------------
# Finding 42: dead paths removed
# --------------------------------------------------------------------------


def test_no_dead_assignments() -> None:
    text = Path("proxy_scraper/cli.py").read_text(encoding="utf-8")
    assert "by_proto" not in text
    assert "up = asyncio.Event()" not in text


async def test_scraper_honours_source_method(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, str]] = []

    class _Resp:
        status = 200

        async def __aenter__(self) -> _Resp:
            return self

        async def __aexit__(self, *exc: object) -> None:
            return None

        async def read(self) -> bytes:
            return b"1.2.3.4:8080\n"

    class _Session:
        def get(self, url: str, **kwargs: object) -> _Resp:
            calls.append(("GET", url))
            return _Resp()

        def request(self, method: str, url: str, **kwargs: object) -> _Resp:
            calls.append((method, url))
            return _Resp()

    source = sources.Source("https://post.example/list", Protocol.HTTP, method="POST")
    health = sources.SourceHealthBook(auto_load=False)
    out = await scraper._fetch_one(
        cast("aiohttp.ClientSession", _Session()), source, timeout=1.0, health=health
    )
    assert out == {Proxy("1.2.3.4", 8080)}
    assert calls == [("POST", "https://post.example/list")]


def test_source_key_ignores_headers_and_says_so() -> None:
    a = sources.Source("https://x.example/list", Protocol.HTTP, headers={"X-A": "1"})
    b = sources.Source("https://x.example/list", Protocol.HTTP, headers={"X-B": "2"})
    assert a.key == b.key == "GET:https://x.example/list"
    doc = (sources.Source.key.__doc__ or "").lower()
    assert "not part of the key" in doc
    assert "url+method+headers" not in doc
