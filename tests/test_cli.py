"""Smoke tests for the CLI.

These run the argparse layer end-to-end and verify the dispatch path
doesn't crash. They do NOT trigger a real scrape or check (no network).
"""

from __future__ import annotations

import pytest

from proxy_scraper.cli import build_parser, main
from proxy_scraper.protocols import ALL_PROTOCOLS


def test_help_runs(capsys: pytest.CaptureFixture) -> None:
    """``--help`` should print help and exit 0."""
    with pytest.raises(SystemExit) as exc:
        main(["--help"])
    assert exc.value.code == 0
    out = capsys.readouterr().out
    assert "usage:" in out.lower()
    assert "--protocol" in out
    assert "--preset" in out
    assert "--no-color" in out


def test_version_runs(capsys: pytest.CaptureFixture) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    out = capsys.readouterr().out
    assert "3." in out  # 3.0.0


def test_parser_no_args_defaults_to_run() -> None:
    """``main.py`` with no args should parse as a 'run' command (not crash)."""
    from proxy_scraper.cli import _resolve_command

    parser = build_parser()
    args = parser.parse_args([])
    assert _resolve_command(args) == "run"
    assert args.input_file is None
    assert args.protocol is None
    assert args.preset == "balanced"
    assert args.no_color is False
    assert args.non_interactive is False
    assert args.out_dir is None
    assert args.config.name == "config.toml"


def test_parser_scrape_flag_sets_mode() -> None:
    from proxy_scraper.cli import _resolve_command

    parser = build_parser()
    args = parser.parse_args(["--scrape"])
    assert _resolve_command(args) == "scrape"


def test_parser_input_file_sets_check_mode(tmp_path) -> None:
    from proxy_scraper.cli import _resolve_command

    proxy_file = tmp_path / "proxies.txt"
    proxy_file.write_text("1.2.3.4:8080\n", encoding="utf-8")
    parser = build_parser()
    args = parser.parse_args([str(proxy_file), "--non-interactive"])
    assert _resolve_command(args) == "check"
    assert args.input_file == proxy_file
    assert args.non_interactive is True


def test_parser_scrape_with_input_file_errors() -> None:
    from proxy_scraper.cli import _resolve_command

    parser = build_parser()
    args = parser.parse_args(["--scrape", "proxies.txt"])
    with pytest.raises(SystemExit) as exc:
        _resolve_command(args)
    assert exc.value.code != 0


def test_parser_protocol_can_repeat() -> None:
    parser = build_parser()
    args = parser.parse_args(["-p", "http", "-p", "socks5"])
    assert args.protocol == ["http", "socks5"]


def test_parser_protocol_invalid_rejected() -> None:
    parser = build_parser()
    with pytest.raises(SystemExit) as exc:
        parser.parse_args(["-p", "telnet"])
    assert exc.value.code == 2


def test_parser_preset_valid() -> None:
    parser = build_parser()
    for preset in ("ultimate", "balanced", "recommended", "catch-all"):
        args = parser.parse_args(["--preset", preset])
        assert args.preset == preset


def test_parser_output_format_repeatable() -> None:
    parser = build_parser()
    args = parser.parse_args(["-f", "json", "-f", "csv"])
    assert args.output_format == ["json", "csv"]


def test_all_protocols_have_strings() -> None:
    """Protocol enum members must have lowercase string values usable as choices."""
    for p in ALL_PROTOCOLS:
        assert isinstance(p.value, str)
        assert p.value == p.value.lower()


def test_main_no_args_does_not_crash_attrerror(capsys: pytest.CaptureFixture) -> None:
    """Regression: argparse subparser struct meant args.no_color didn't exist
    when no subcommand was given. Make sure that's gone."""
    # We can't run a real main() because that triggers the actual scrape.
    # Instead, just confirm parsing succeeds and all expected attrs are present.
    parser = build_parser()
    args = parser.parse_args([])
    for required in (
        "no_color",
        "non_interactive",
        "enrich",
        "protocol",
        "preset",
        "timeout",
        "max_latency",
        "retries",
        "concurrency",
        "output_format",
        "out_dir",
        "config",
    ):
        assert hasattr(args, required), f"args.{required} missing"


def test_scrape_message_singular_plural() -> None:
    """The status line pluralizes 'source' and 'protocol' correctly."""
    from proxy_scraper.cli import _scrape_status_line

    assert _scrape_status_line(1, ["http"]) == "Downloading from 1 source (1 protocol)"
    assert (
        _scrape_status_line(150, ["http", "socks4", "socks5"]) == "Downloading from 150 sources (3 protocols)"
    )
    assert _scrape_status_line(2, ["http"]) == "Downloading from 2 sources (1 protocol)"


def test_apply_preset_custom_does_not_crash() -> None:
    from proxy_scraper.cli import _apply_preset

    parser = build_parser()
    args = parser.parse_args(["--preset", "custom"])
    args.timeout = 5.0
    result = _apply_preset(args)
    assert result["timeout"] == 5.0


def test_config_checker_values_applied_when_not_on_cli(tmp_path) -> None:
    from proxy_scraper.cli import _apply_preset
    from proxy_scraper.config import Config

    cfg_path = tmp_path / "config.toml"
    cfg_path.write_text("[checker]\ntimeout = 4.0\nretries = 5\n", encoding="utf-8")
    cfg = Config.load(cfg_path)
    parser = build_parser()
    args = parser.parse_args(["--config", str(cfg_path)])
    result = _apply_preset(args, cfg)
    assert result["timeout"] == 4.0
    assert result["retries"] == 5


def test_cli_flag_overrides_config(tmp_path) -> None:
    from proxy_scraper.cli import _apply_preset
    from proxy_scraper.config import Config

    cfg_path = tmp_path / "config.toml"
    cfg_path.write_text("[checker]\ntimeout = 4.0\n", encoding="utf-8")
    cfg = Config.load(cfg_path)
    parser = build_parser()
    args = parser.parse_args(["--config", str(cfg_path), "--timeout", "9.5"])
    result = _apply_preset(args, cfg)
    assert result["timeout"] == 9.5


def test_output_settings_fall_back_to_config(tmp_path) -> None:
    from proxy_scraper.cli import _output_settings
    from proxy_scraper.config import Config

    cfg_path = tmp_path / "config.toml"
    cfg_path.write_text('[output]\nformats = ["json"]\nout_dir = "./out"\n', encoding="utf-8")
    cfg = Config.load(cfg_path)
    parser = build_parser()
    args = parser.parse_args(["--config", str(cfg_path)])
    formats, out_dir = _output_settings(args, cfg)
    assert formats == ["json"]
    assert str(out_dir).endswith("out")


def test_wizard_filter_reaches_namespace() -> None:
    from proxy_scraper.protocols import Protocol
    from proxy_scraper.wizard import wizard_to_namespace

    plan = {
        "action": "run",
        "protocols": [Protocol.HTTP],
        "formats": ["txt"],
        "preset_name": "balanced",
        "preset_values": {"timeout": 6.0, "max_latency_ms": 3500.0, "retries": 2, "concurrency": 300},
        "extra_sources": False,
        "use_filter": True,
        "filter_targets": ["Cloudflare", "Discord"],
        "input_file": None,
        "out_dir": ".",
    }
    ns = wizard_to_namespace(plan)
    assert ns.filter_targets == ["Cloudflare", "Discord"]

    plan["use_filter"] = False
    ns_off = wizard_to_namespace(plan)
    assert ns_off.filter_targets == []


async def test_ok_within_latency_filters_slow() -> None:
    from proxy_scraper.checker import CheckResult
    from proxy_scraper.cli import _ok_within_latency
    from proxy_scraper.parser import Proxy
    from proxy_scraper.protocols import Protocol

    fast = CheckResult(proxy=Proxy("1.2.3.4", 80), protocol=Protocol.HTTP, latency_ms=100.0, ok=True)
    slow = CheckResult(proxy=Proxy("5.6.7.8", 80), protocol=Protocol.HTTP, latency_ms=900.0, ok=True)
    dead = CheckResult(proxy=Proxy("9.9.9.9", 80), protocol=Protocol.HTTP, ok=False)
    out = _ok_within_latency([fast, slow, dead], 500.0)
    assert [r.proxy.ip for r in out] == ["1.2.3.4"]


async def test_enrich_flag_forces_both(monkeypatch) -> None:
    from proxy_scraper.checker import CheckResult
    from proxy_scraper.cli import _maybe_enrich
    from proxy_scraper.config import Config
    from proxy_scraper.parser import Proxy
    from proxy_scraper.protocols import Protocol

    captured = {}

    async def fake_enrich(results, *, anonymity=True, geo=True):
        captured["anonymity"] = anonymity
        captured["geo"] = geo
        return list(results)

    monkeypatch.setattr("proxy_scraper.cli.enrich_results", fake_enrich)
    args = build_parser().parse_args(["--enrich"])
    results = [CheckResult(proxy=Proxy("1.2.3.4", 80), protocol=Protocol.HTTP, ok=True)]
    await _maybe_enrich(results, Config(), args)
    assert captured == {"anonymity": True, "geo": True}


def test_providers_from_accepts_wizard_list() -> None:
    from proxy_scraper.cli import _providers_from
    from proxy_scraper.config import Config

    args = build_parser().parse_args([])
    args.providers = ["proxifly"]
    assert _providers_from(args, Config()) == ["proxifly"]


def test_providers_from_accepts_comma_string() -> None:
    from proxy_scraper.cli import _providers_from
    from proxy_scraper.config import Config

    args = build_parser().parse_args(["--providers", "proxifly,monosans"])
    assert _providers_from(args, Config()) == ["proxifly", "monosans"]


def test_wizard_plan_runs_into_providers_from() -> None:
    from proxy_scraper.cli import _providers_from
    from proxy_scraper.config import Config
    from proxy_scraper.protocols import Protocol
    from proxy_scraper.wizard import wizard_to_namespace

    plan = {
        "action": "run",
        "protocols": [Protocol.HTTP],
        "providers": ["proxifly"],
        "formats": ["txt"],
        "preset_name": "balanced",
        "preset_values": {"timeout": 6.0, "max_latency_ms": 3500.0, "retries": 2, "concurrency": 300},
        "use_filter": False,
        "filter_targets": [],
        "enrich": False,
        "input_file": None,
        "out_dir": None,
    }
    ns = wizard_to_namespace(plan)
    assert _providers_from(ns, Config()) == ["proxifly"]
