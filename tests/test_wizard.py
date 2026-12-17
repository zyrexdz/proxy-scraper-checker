"""Tests for the interactive wizard."""

from __future__ import annotations

import io
from pathlib import Path

from rich.console import Console

from proxy_scraper.protocols import ALL_PROTOCOLS, Protocol
from proxy_scraper.wizard import run_wizard, wizard_to_namespace


def _stub_menus(monkeypatch, *, action=0, protocols=None, providers=None, formats=None, preset=1, filt=0, enrich=0):
    """Replace arrow-key menus with deterministic picks by prompt text."""
    from proxy_scraper import menu

    calls = {"count": 0}

    def _choose(console, title, choices, *, multi=False, preselect=None, **kwargs):
        if "What next" in title:
            return action
        if "protocols" in title.lower():
            return protocols if protocols is not None else list(range(len(choices)))
        if "formats" in title.lower():
            return formats if formats is not None else [0]
        if "strict" in title.lower():
            return preset
        if "target filter" in title.lower():
            return filt
        if "Which targets" in title:
            return [0, 1]
        if "anonymity" in title.lower():
            return enrich
        if "Providers" in title:
            return providers or []
        return 0

    monkeypatch.setattr(menu, "choose", _choose)
    return calls


def _stub_files(monkeypatch, path: Path | None = None):
    from proxy_scraper import wizard as w

    monkeypatch.setattr(w, "_prompt_input_file", lambda console: path)
    monkeypatch.setattr("rich.prompt.Confirm.ask", lambda *a, **k: True)
    monkeypatch.setattr("rich.prompt.Prompt.ask", lambda *a, **k: "")
    monkeypatch.setattr("rich.prompt.IntPrompt.ask", lambda *a, **k: 250)
    monkeypatch.setattr("rich.prompt.FloatPrompt.ask", lambda *a, **k: 8.0)


def _silent_console():
    return Console(force_terminal=False, file=io.StringIO(), width=80)


def test_wizard_run_action(monkeypatch):
    _stub_menus(monkeypatch, action=0)
    _stub_files(monkeypatch)
    plan = run_wizard(_silent_console(), default_out_dir=Path("."))
    assert plan.get("__quit__") is not True
    assert plan["action"] == "run"
    assert Protocol.HTTP in plan["protocols"]
    assert plan["formats"] == ["txt"]
    assert plan["preset_name"] == "balanced"


def test_wizard_scrape_action(monkeypatch):
    _stub_menus(monkeypatch, action=1)
    _stub_files(monkeypatch)
    plan = run_wizard(_silent_console(), default_out_dir=Path("."))
    assert plan["action"] == "scrape"


def test_wizard_quit(monkeypatch):
    _stub_menus(monkeypatch, action=3)
    _stub_files(monkeypatch)
    plan = run_wizard(_silent_console(), default_out_dir=Path("."))
    assert plan.get("__quit__") is True


def test_wizard_providers_selected(monkeypatch):
    from proxy_scraper import wizard as w

    _stub_menus(monkeypatch)
    _stub_files(monkeypatch)
    monkeypatch.setattr(w, "_providers_fallback", lambda console, stats: ["proxifly", "monosans"])
    plan = run_wizard(_silent_console(), default_out_dir=Path("."))
    assert plan["providers"] == ["proxifly", "monosans"]


def test_wizard_no_providers_means_all(monkeypatch):
    from proxy_scraper import wizard as w

    _stub_menus(monkeypatch)
    _stub_files(monkeypatch)
    monkeypatch.setattr(w, "_providers_fallback", lambda console, stats: None)
    plan = run_wizard(_silent_console(), default_out_dir=Path("."))
    assert plan["providers"] is None


def test_wizard_enrich_yes(monkeypatch):
    _stub_menus(monkeypatch, enrich=1)
    _stub_files(monkeypatch)
    plan = run_wizard(_silent_console(), default_out_dir=Path("."))
    assert plan["enrich"] is True


def test_wizard_to_namespace_sets_preset_values():
    plan = {
        "action": "run",
        "protocols": [Protocol.HTTP, Protocol.SOCKS5],
        "providers": ["proxifly"],
        "formats": ["txt", "json"],
        "preset_name": "balanced",
        "preset_values": {"timeout": 6.0, "max_latency_ms": 3500.0, "retries": 2, "concurrency": 300},
        "extra_sources": False,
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


def test_wizard_namespace_has_all_attrs():
    plan = {
        "action": "scrape",
        "protocols": list(ALL_PROTOCOLS),
        "providers": None,
        "formats": ["txt"],
        "preset_name": "ultimate",
        "preset_values": {"timeout": 3.0, "max_latency_ms": 1500.0, "retries": 1, "concurrency": 400},
        "extra_sources": False,
        "use_filter": False,
        "filter_targets": [],
        "enrich": False,
        "input_file": None,
        "out_dir": Path("."),
    }
    ns = wizard_to_namespace(plan)
    for attr in (
        "no_color", "non_interactive", "extra_sources", "config", "out_dir",
        "output_format", "protocol", "preset", "timeout", "max_latency",
        "retries", "concurrency", "input_file", "enrich", "providers", "filter_targets",
    ):
        assert hasattr(ns, attr), attr
