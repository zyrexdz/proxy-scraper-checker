"""Tests for the interactive wizard."""

from __future__ import annotations

import io
from pathlib import Path

from rich.console import Console

from proxy_scraper.protocols import ALL_PROTOCOLS, Protocol
from proxy_scraper.wizard import run_wizard, wizard_to_namespace


def _stub_menus(monkeypatch, picks):
    """Stub menu.choose: returns queued answers in order, matched by title."""
    from proxy_scraper import menu

    answers = list(picks)

    def _choose(console, title, choices, **kwargs):
        if answers:
            return answers.pop(0)
        return 0

    monkeypatch.setattr(menu, "choose", _choose)


def _stub_files(monkeypatch):
    from proxy_scraper import wizard as w

    monkeypatch.setattr(w, "_prompt_input_file", lambda console: Path("proxies.txt"))
    monkeypatch.setattr("rich.prompt.Confirm.ask", lambda *a, **k: True)
    monkeypatch.setattr("rich.prompt.Prompt.ask", lambda *a, **k: "")
    monkeypatch.setattr("rich.prompt.IntPrompt.ask", lambda *a, **k: 250)
    monkeypatch.setattr("rich.prompt.FloatPrompt.ask", lambda *a, **k: 8.0)


def _console():
    return Console(force_terminal=False, file=io.StringIO(), width=80)


def test_wizard_default_action_is_run(monkeypatch):
    _stub_menus(monkeypatch, [0])
    _stub_files(monkeypatch)
    plan = run_wizard(_console(), default_out_dir=Path("."))
    assert plan["action"] == "run"
    assert plan["providers"] is None
    assert plan["formats"] == ["txt"]
    assert plan["preset_name"] == "balanced"
    assert Protocol.HTTP in plan["protocols"]


def test_wizard_scrape_only(monkeypatch):
    _stub_menus(monkeypatch, [1])
    _stub_files(monkeypatch)
    plan = run_wizard(_console(), default_out_dir=Path("."))
    assert plan["action"] == "scrape"


def test_wizard_check_action(monkeypatch):
    _stub_menus(monkeypatch, [2])
    _stub_files(monkeypatch)
    plan = run_wizard(_console(), default_out_dir=Path("."))
    assert plan["action"] == "check"


def test_wizard_quit(monkeypatch):
    _stub_menus(monkeypatch, [5])
    _stub_files(monkeypatch)
    plan = run_wizard(_console(), default_out_dir=Path("."))
    assert plan.get("__quit__") is True


def test_wizard_providers_is_optional(monkeypatch):
    from proxy_scraper import wizard as w

    called = {"n": 0}

    def fake_choose_providers(console, state):
        called["n"] += 1
        state.providers = ["proxifly"]

    monkeypatch.setattr(w, "_choose_providers", fake_choose_providers)
    _stub_menus(monkeypatch, [3, 0])
    _stub_files(monkeypatch)
    plan = run_wizard(_console(), default_out_dir=Path("."))
    assert called["n"] == 1
    assert plan["providers"] == ["proxifly"]
    assert plan["action"] == "run"


def test_wizard_never_opens_providers_unless_chosen(monkeypatch):
    from proxy_scraper import wizard as w

    called = {"n": 0}

    def fake_choose_providers(console, state):
        called["n"] += 1

    monkeypatch.setattr(w, "_choose_providers", fake_choose_providers)
    _stub_menus(monkeypatch, [0])
    _stub_files(monkeypatch)
    plan = run_wizard(_console(), default_out_dir=Path("."))
    assert called["n"] == 0
    assert plan["providers"] is None


def test_wizard_settings_changes_protocols(monkeypatch):
    _stub_menus(monkeypatch, [4, 0, [0], 5, 0])
    _stub_files(monkeypatch)
    plan = run_wizard(_console(), default_out_dir=Path("."))
    assert plan["protocols"] == [Protocol.HTTP]


def test_wizard_settings_toggles_enrich(monkeypatch):
    _stub_menus(monkeypatch, [4, 4, 5, 0])
    _stub_files(monkeypatch)
    plan = run_wizard(_console(), default_out_dir=Path("."))
    assert plan["enrich"] is True


def test_wizard_namespace_roundtrip():
    plan = {
        "action": "run",
        "protocols": [Protocol.HTTP, Protocol.SOCKS5],
        "providers": ["proxifly"],
        "formats": ["txt", "json"],
        "preset_name": "balanced",
        "preset_values": {"timeout": 6.0, "max_latency_ms": 3500.0, "retries": 2, "concurrency": 300},
        "use_filter": True,
        "filter_targets": ["Cloudflare"],
        "enrich": True,
        "input_file": None,
        "out_dir": Path("./out"),
    }
    ns = wizard_to_namespace(plan)
    assert ns.protocol == ["http", "socks5"]
    assert ns.output_format == ["txt", "json"]
    assert ns.preset == "balanced"
    assert ns.timeout == 6.0
    assert ns.max_latency == 3500.0
    assert ns.retries == 2
    assert ns.concurrency == 300
    assert ns.enrich is True
    assert ns.providers == ["proxifly"]
    assert ns.filter_targets == ["Cloudflare"]
    assert ns.non_interactive is False
    assert ns.input_file is None


def test_wizard_namespace_has_all_attrs():
    plan = {
        "action": "scrape",
        "protocols": list(ALL_PROTOCOLS),
        "providers": None,
        "formats": ["txt"],
        "preset_name": "ultimate",
        "preset_values": {"timeout": 3.0, "max_latency_ms": 1500.0, "retries": 1, "concurrency": 400},
        "use_filter": False,
        "filter_targets": [],
        "enrich": False,
        "input_file": None,
        "out_dir": Path("."),
    }
    ns = wizard_to_namespace(plan)
    for attr in (
        "no_color",
        "non_interactive",
        "config",
        "out_dir",
        "output_format",
        "protocol",
        "preset",
        "timeout",
        "max_latency",
        "retries",
        "concurrency",
        "input_file",
        "enrich",
        "providers",
        "filter_targets",
        "reset_health",
    ):
        assert hasattr(ns, attr), attr
