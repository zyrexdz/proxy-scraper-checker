"""Tests for the interactive wizard.

The wizard is driven by ``rich.prompt.Prompt.ask`` and friends. Tests
monkeypatch those to return canned answers and verify the resulting plan
matches.
"""

from __future__ import annotations

import io
from pathlib import Path

from rich.console import Console

from proxy_scraper.protocols import Protocol
from proxy_scraper.wizard import run_wizard, wizard_to_namespace


def _stub_prompts(monkeypatch, *, action="1", protocols="1,2,3", providers="", formats="1", preset="2", extra="n", filt="1", enrich="n"):
    """Replace all wizard prompt inputs with deterministic values."""

    def _prompt(*args, **kwargs):
        text = str(args[0]) if args else ""
        if "choice" in text:
            return action
        if "toggle" in text:
            return protocols
        if "pick providers" in text:
            return providers
        if "pick (e.g. 1,3)" in text:
            return formats
        if "preset" in text:
            return preset
        if "target numbers" in text:
            return filt
        if "path to proxy file" in text:
            return ""
        return ""

    def _confirm(*args, **kwargs):
        text = str(args[0]) if args else ""
        if "anonymity" in text:
            return str(enrich).lower().startswith("y")
        return "try again" not in text

    monkeypatch.setattr("rich.prompt.Prompt.ask", _prompt)
    monkeypatch.setattr("rich.prompt.Confirm.ask", _confirm)
    monkeypatch.setattr("rich.prompt.IntPrompt.ask", lambda *a, **k: 250)
    monkeypatch.setattr("rich.prompt.FloatPrompt.ask", lambda *a, **k: 8.0)


def _silent_console():
    """A Rich Console that writes to a throw-away StringIO."""
    return Console(force_terminal=False, file=io.StringIO(), width=80)


def test_wizard_run_action(monkeypatch):
    _stub_prompts(monkeypatch)
    plan = run_wizard(_silent_console(), default_out_dir=Path("."))
    assert plan.get("__quit__") is not True
    assert plan["action"] == "run"
    assert Protocol.HTTP in plan["protocols"]
    assert plan["formats"] == ["txt"]
    assert plan["preset_name"] == "balanced"


def test_wizard_scrape_action(monkeypatch):
    _stub_prompts(monkeypatch, action="2")
    plan = run_wizard(_silent_console(), default_out_dir=Path("."))
    assert plan["action"] == "scrape"


def test_wizard_quit(monkeypatch):
    _stub_prompts(monkeypatch, action="4")
    plan = run_wizard(_silent_console(), default_out_dir=Path("."))
    assert plan.get("__quit__") is True


def test_wizard_to_namespace():
    plan = {
        "action":         "run",
        "protocols":      [Protocol.HTTP, Protocol.SOCKS5],
        "formats":        ["txt", "json"],
        "preset_name":    "balanced",
        "preset_values":  {"timeout": 6.0, "max_latency_ms": 3500.0, "retries": 2, "concurrency": 300},
        "extra_sources":  False,
        "use_filter":     True,
        "filter_targets": ["Cloudflare", "Discord"],
        "input_file":     None,
        "out_dir":        Path("./out"),
    }
    ns = wizard_to_namespace(plan)
    assert ns.protocol == ["http", "socks5"]
    assert ns.output_format == ["txt", "json"]
    assert ns.preset == "balanced"
    assert ns.concurrency == 300
    assert ns.input_file is None
    assert ns.extra_sources is False
    assert ns.out_dir == Path("./out")


def test_wizard_provider_selection(monkeypatch):
    _stub_prompts(monkeypatch, providers="proxifly,monosans")
    plan = run_wizard(_silent_console(), default_out_dir=Path("."))
    assert plan["providers"] == ["proxifly", "monosans"]
    assert plan["enrich"] is False


def test_wizard_all_providers_when_blank(monkeypatch):
    _stub_prompts(monkeypatch, providers="")
    plan = run_wizard(_silent_console(), default_out_dir=Path("."))
    assert plan["providers"] is None


def test_wizard_provider_numbers(monkeypatch):
    _stub_prompts(monkeypatch, providers="1,2")
    plan = run_wizard(_silent_console(), default_out_dir=Path("."))
    assert plan["providers"] is not None
    assert len(plan["providers"]) == 2


def test_wizard_enrich_yes(monkeypatch):
    _stub_prompts(monkeypatch, enrich="y")
    plan = run_wizard(_silent_console(), default_out_dir=Path("."))
    assert plan["enrich"] is True


def test_wizard_enrich_reaches_namespace():
    from proxy_scraper.wizard import wizard_to_namespace

    plan = {
        "action": "run",
        "protocols": [Protocol.HTTP],
        "providers": ["proxifly"],
        "formats": ["txt"],
        "preset_name": "balanced",
        "preset_values": {"timeout": 6.0, "max_latency_ms": 3500.0, "retries": 2, "concurrency": 300},
        "extra_sources": False,
        "use_filter": False,
        "filter_targets": [],
        "enrich": True,
        "input_file": None,
        "out_dir": ".",
    }
    ns = wizard_to_namespace(plan)
    assert ns.enrich is True
    assert ns.providers == ["proxifly"]
