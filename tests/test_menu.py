from __future__ import annotations

import io

from rich.console import Console

from proxy_scraper import menu


def _console():
    return Console(file=io.StringIO(), force_terminal=False, width=80)


def test_choices_defined():
    c = menu.Choice("A", detail="d")
    assert c.label == "A"
    assert c.detail == "d"


def test_fallback_single(monkeypatch):
    monkeypatch.setattr("rich.prompt.Prompt.ask", lambda *a, **k: "2")
    choices = [menu.Choice("A"), menu.Choice("B"), menu.Choice("C")]
    assert menu.choose(_console(), "t", choices) == 1


def test_fallback_multi(monkeypatch):
    monkeypatch.setattr("rich.prompt.Prompt.ask", lambda *a, **k: "1,3")
    choices = [menu.Choice("A"), menu.Choice("B"), menu.Choice("C")]
    assert menu.choose(_console(), "t", choices, multi=True) == [0, 2]


def test_fallback_empty_default(monkeypatch):
    monkeypatch.setattr("rich.prompt.Prompt.ask", lambda *a, **k: "")
    choices = [menu.Choice("A"), menu.Choice("B")]
    assert menu.choose(_console(), "t", choices) == 0
    assert menu.choose(_console(), "t", choices, multi=True) == []


def test_empty_choices():
    assert menu.choose(_console(), "t", []) is None
    assert menu.choose(_console(), "t", [], multi=True) == []


def test_render_choices_markup():
    choices = [menu.Choice("A", detail="x"), menu.Choice("B")]
    body = menu._body(choices, 0, selected={0}, multi=True)
    assert body is not None


def test_render_choices_single():
    choices = [menu.Choice("A", detail="x"), menu.Choice("B")]
    assert menu._body(choices, 0, selected=None, multi=False) is not None


def test_keys_keyreader_non_interactive():
    from proxy_scraper.keys import KeyReader

    reader = KeyReader()
    assert reader.read_key() is None


def test_key_constants():
    from proxy_scraper import keys

    assert keys.ENTER == "enter"
    assert keys.SPACE == "space"
