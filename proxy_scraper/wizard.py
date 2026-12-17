from __future__ import annotations

import argparse
from pathlib import Path

from rich.console import Console, Group
from rich.prompt import Confirm, FloatPrompt, IntPrompt, Prompt
from rich.text import Text

from . import keys, menu, theme
from .cli import PRESETS
from .filter import DEFAULT_TARGETS
from .protocols import ALL_PROTOCOLS, Protocol
from .providers import provider_stats

_VALID_FORMATS = ["txt", "txt-url", "json", "csv", "combined"]
_FORMAT_DETAILS = {
    "txt": "ip:port per line",
    "txt-url": "protocol://user:pass@ip:port",
    "json": "with latency/country/anonymity",
    "csv": "spreadsheet friendly",
    "combined": "one TXT with all protocols",
}


class _State:
    def __init__(self) -> None:
        self.protocols: list[Protocol] = list(ALL_PROTOCOLS)
        self.providers: list[str] | None = None
        self.formats: list[str] = ["txt"]
        self.preset_name = "balanced"
        self.preset_values: dict = dict(PRESETS["balanced"])
        self.filter_targets: list[str] = []
        self.enrich = False
        self.input_file: Path | None = None


def _header(console: Console) -> None:
    console.print()
    console.print(theme.banner())
    console.print()


def _summary(state: _State) -> Text:
    g = theme.glyphs()
    line = Text()
    pieces = [
        ("protocols", ", ".join(p.value for p in state.protocols) or "none"),
        ("providers", "all" if state.providers is None else f"{len(state.providers)} picked"),
        ("output", ", ".join(state.formats)),
        ("preset", state.preset_name),
        ("filter", "on" if state.filter_targets else "off"),
        ("enrich", "on" if state.enrich else "off"),
    ]
    for index, (key, value) in enumerate(pieces):
        if index:
            line.append(f"  {g['dot']}  ", style=theme.DIM)
        line.append(f"{key} ", style=theme.MUTED)
        line.append(value, style=theme.WHITE)
    return line


def _prompt_input_file(console: Console) -> Path | None:
    while True:
        raw = Prompt.ask("path to proxy file")
        path = Path(raw.strip())
        if path.is_file():
            return path
        console.print(f"  {path} not found", style=theme.RED)
        if not Confirm.ask("try again?", default=True):
            return None


def _providers_fallback(console: Console, stats) -> list[str] | None:
    console.print(theme.provider_table(stats))
    raw = Prompt.ask("provider numbers or names (blank = all)", default="").strip()
    if not raw:
        return None
    picked: list[str] = []
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        if part.isdigit():
            index = int(part) - 1
            if 0 <= index < len(stats):
                picked.append(stats[index].name)
        else:
            picked.append(part)
    return picked or None


def _choose_providers(console: Console, state: _State) -> None:
    stats = provider_stats(protocols=list(state.protocols))
    if not stats:
        console.print("  no providers available", style=theme.MUTED)
        return

    reader = keys.KeyReader()
    if not reader.interactive or not getattr(console, "is_terminal", False):
        picked = _providers_fallback(console, stats)
        state.providers = picked
        return

    from rich.live import Live

    cursor = 0
    selected = {i for i, s in enumerate(stats) if state.providers and s.name in state.providers}

    def frame() -> theme.Panel:
        total_opt = sum(s.estimated for i, s in enumerate(stats) if i in selected)
        body = Group(
            theme.provider_table(stats, selected=selected, cursor=cursor),
            Text(""),
            Text(
                f"  {len(selected)} selected  {theme.glyphs()['dot']}  "
                f"~{total_opt:,} proxies",
                style=theme.MUTED,
            ),
        )
        return theme.menu_frame(
            "Providers", body, hint="up/down move   space toggle   a all/none   enter save   esc back"
        )

    with reader, Live(frame(), console=console, transient=True, auto_refresh=False) as live:
        while True:
            live.update(frame(), refresh=True)
            key = reader.read_key()
            if key == keys.UP:
                cursor = (cursor - 1) % len(stats)
            elif key == keys.DOWN:
                cursor = (cursor + 1) % len(stats)
            elif key == keys.SPACE:
                selected.symmetric_difference_update({cursor})
            elif key == "a":
                if len(selected) == len(stats):
                    selected.clear()
                else:
                    selected = set(range(len(stats)))
            elif key == keys.ENTER:
                break
            elif key in (keys.ESCAPE, "q"):
                return
    state.providers = [stats[i].name for i in sorted(selected)] or None


def _choose_protocols(console: Console, state: _State) -> None:
    choices = [menu.Choice(p.label) for p in ALL_PROTOCOLS]
    picked = menu.choose(
        console,
        "Protocols",
        choices,
        multi=True,
        preselect=[i for i, p in enumerate(ALL_PROTOCOLS) if p in state.protocols],
        fallback_prompt="protocols (e.g. 1,3)",
        fallback_default="1,2,3",
    )
    indexes = picked if isinstance(picked, list) else []
    if indexes:
        state.protocols = [ALL_PROTOCOLS[i] for i in indexes]


def _choose_formats(console: Console, state: _State) -> None:
    choices = [menu.Choice(fmt, detail=_FORMAT_DETAILS[fmt]) for fmt in _VALID_FORMATS]
    picked = menu.choose(
        console,
        "Output formats",
        choices,
        multi=True,
        preselect=[i for i, f in enumerate(_VALID_FORMATS) if f in state.formats],
        fallback_prompt="formats (e.g. 1,3)",
        fallback_default="1",
    )
    indexes = picked if isinstance(picked, list) else []
    if indexes:
        state.formats = [_VALID_FORMATS[i] for i in indexes]


def _choose_preset(console: Console, state: _State) -> None:
    rows = [
        ("ultimate", "ULTIMATE", "3s timeout, 1.5s max ping, 1 try"),
        ("balanced", "BALANCED", "6s timeout, 3.5s max ping, 2 tries"),
        ("recommended", "RECOMMENDED", "8s timeout, 6s max ping, 3 tries"),
        ("catch-all", "CATCH-ALL", "15s timeout, 12s max ping, 3 tries"),
        ("custom", "CUSTOM", "set the values yourself"),
    ]
    choices = [menu.Choice(label, detail=desc) for _, label, desc in rows]
    index = menu.choose(
        console,
        "Quality preset",
        choices,
        preselect=[i for i, row in enumerate(rows) if row[0] == state.preset_name],
        fallback_prompt="preset",
        fallback_default="2",
    )
    chosen = rows[index if isinstance(index, int) else 1][0]
    if chosen != "custom":
        state.preset_name = chosen
        state.preset_values = dict(PRESETS[chosen])
        return
    state.preset_name = "custom"
    threads = IntPrompt.ask("threads", default=250)
    timeout = FloatPrompt.ask("timeout per check (s)", default=8.0)
    max_ping = FloatPrompt.ask("max ping (ms)", default=5000.0)
    retries = IntPrompt.ask("retries", default=2)
    state.preset_values = {
        "timeout": timeout,
        "max_latency_ms": max_ping,
        "retries": retries,
        "concurrency": threads,
    }


def _choose_filter(console: Console, state: _State) -> None:
    targets = [s.name for s in DEFAULT_TARGETS]
    choices = [
        menu.Choice("No filter"),
        menu.Choice("Quick", detail="Cloudflare, Discord, Google"),
        menu.Choice("Full", detail=f"all {len(targets)} sites"),
        menu.Choice("Custom"),
    ]
    index = menu.choose(console, "Target filter", choices, preselect=[0], fallback_prompt="filter", fallback_default="1")
    choice = index if isinstance(index, int) else 0
    if choice == 0:
        state.filter_targets = []
    elif choice == 1:
        state.filter_targets = ["Cloudflare", "Discord", "Google"]
    elif choice == 2:
        state.filter_targets = targets
    else:
        picked = menu.choose(
            console,
            "Targets",
            [menu.Choice(name) for name in targets],
            multi=True,
            preselect=[0, 1, 4] if len(targets) > 4 else [0],
            fallback_prompt="target numbers",
            fallback_default="1,2,5",
        )
        indexes = picked if isinstance(picked, list) else []
        state.filter_targets = [targets[i] for i in indexes]


def _settings_menu(console: Console, state: _State) -> None:
    while True:
        choices = [
            menu.Choice("Protocols", detail=", ".join(p.value for p in state.protocols)),
            menu.Choice("Output formats", detail=", ".join(state.formats)),
            menu.Choice("Quality preset", detail=state.preset_name),
            menu.Choice("Target filter", detail=", ".join(state.filter_targets) or "off"),
            menu.Choice("Anonymity + country", detail="on" if state.enrich else "off"),
            menu.Choice("Back"),
        ]
        index = menu.choose(console, "Settings", choices, preselect=[5], fallback_prompt="setting", fallback_default="6")
        choice = index if isinstance(index, int) else 5
        if choice == 0:
            _choose_protocols(console, state)
        elif choice == 1:
            _choose_formats(console, state)
        elif choice == 2:
            _choose_preset(console, state)
        elif choice == 3:
            _choose_filter(console, state)
        elif choice == 4:
            state.enrich = not state.enrich
        else:
            return


def run_wizard(console: Console, *, default_out_dir: Path | None = None) -> dict:
    state = _State()
    out_dir = default_out_dir if default_out_dir is not None else Path(".")
    _header(console)

    while True:
        console.print(_summary(state))
        console.print()
        choices = [
            menu.Choice("Scrape + validate", detail="pull fresh proxies and check them"),
            menu.Choice("Scrape only", detail="pull proxies, no checking"),
            menu.Choice("Validate a file", detail="check a list you already have"),
            menu.Choice(
                "Providers",
                detail="all" if state.providers is None else f"{len(state.providers)} selected",
            ),
            menu.Choice("Settings", detail="protocols, output, preset, filter, enrich"),
            menu.Choice("Quit"),
        ]
        index = menu.choose(
            console,
            "What do you want to do?",
            choices,
            preselect=[0],
            fallback_prompt="choice",
            fallback_default="1",
            hint="up/down move   enter choose",
        )
        choice = index if isinstance(index, int) else 0
        if choice in (3, 4):
            if choice == 3:
                _choose_providers(console, state)
            else:
                _settings_menu(console, state)
            console.print()
            continue
        if choice == 5:
            return {"__quit__": True}
        action = ("run", "scrape", "check")[choice]
        if action == "check":
            path = _prompt_input_file(console)
            if path is None:
                return {"__quit__": True}
            state.input_file = path
        if not Confirm.ask("start?", default=True):
            return {"__quit__": True}
        return {
            "action": action,
            "protocols": state.protocols,
            "providers": state.providers,
            "formats": state.formats,
            "preset_name": state.preset_name,
            "preset_values": state.preset_values,
            "use_filter": bool(state.filter_targets),
            "filter_targets": state.filter_targets,
            "enrich": state.enrich,
            "input_file": state.input_file,
            "out_dir": out_dir,
        }


def wizard_to_namespace(plan: dict) -> argparse.Namespace:
    ns = argparse.Namespace()
    ns.no_color = False
    ns.non_interactive = False
    ns.config = Path("config.toml")
    ns.out_dir = plan["out_dir"]
    ns.output_format = plan["formats"]
    ns.protocol = [p.value for p in plan["protocols"]]
    ns.preset = plan["preset_name"]
    ns.timeout = plan["preset_values"]["timeout"]
    ns.max_latency = plan["preset_values"]["max_latency_ms"]
    ns.retries = plan["preset_values"]["retries"]
    ns.concurrency = plan["preset_values"]["concurrency"]
    ns.input_file = plan["input_file"]
    ns.enrich = bool(plan.get("enrich", False))
    ns.providers = plan.get("providers")
    ns.filter_targets = plan.get("filter_targets", []) if plan.get("use_filter") else []
    ns.reset_health = False
    return ns
