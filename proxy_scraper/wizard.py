from __future__ import annotations

import argparse
from pathlib import Path

from rich.console import Console, Group
from rich.prompt import Confirm, FloatPrompt, IntPrompt, Prompt
from rich.text import Text

from . import keys, menu, theme
from .cli import PRESETS
from .config import FORMATS
from .filter import DEFAULT_TARGETS
from .protocols import ALL_PROTOCOLS, Protocol
from .providers import provider_stats

_VALID_FORMATS = FORMATS
_FORMAT_DETAILS = {
    "txt": "just ip:port, one file per protocol",
    "txt-url": "scheme and address only",
    "json": "with latency, country, anonymity",
    "csv": "for spreadsheets",
    "combined": "one txt with all protocols mixed",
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


def _line(console: Console, state: _State) -> None:
    console.print(_summary(state))
    console.print()


def _summary(state: _State) -> Text:
    line = Text()
    pieces = [
        ("protocols", ", ".join(p.value for p in state.protocols) or "none"),
        ("providers", "all" if state.providers is None else f"{len(state.providers)} picked"),
        ("output", ", ".join(state.formats)),
        ("preset", state.preset_name),
        ("filter", "on" if state.filter_targets else "off"),
        ("tags", "on" if state.enrich else "off"),
    ]
    for index, (name, value) in enumerate(pieces):
        if index:
            line.append("\n" if index == 3 else "    ")
        line.append(f"{name.title()} ", style=theme.MUTED)
        line.append(value, style=theme.CYAN if value != "off" else theme.MUTED)
    return line


def _prompt_input_file(console: Console) -> Path | None:
    while True:
        raw = Prompt.ask("path to the proxy file")
        path = Path(raw.strip())
        if path.is_file():
            return path
        console.print(f"  {path} not found", style=theme.RED)
        if not Confirm.ask("try again?", default=True):
            return None


def _providers_fallback(console: Console, stats) -> list[str] | None:
    console.print(theme.provider_table(stats))
    raw = Prompt.ask("numbers or names, comma separated (blank = all)", default="").strip()
    if not raw or raw.lower() in ("all", "*"):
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


def _pick_providers(console: Console, state: _State) -> None:
    stats = provider_stats(protocols=list(state.protocols))
    if not stats:
        console.print("  no providers for that protocol choice", style=theme.MUTED)
        return

    reader = keys.KeyReader()
    if not reader.interactive or not getattr(console, "is_terminal", False):
        state.providers = _providers_fallback(console, stats)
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
                f"  {len(selected)} ticked  {theme.glyphs()['dot']}  ~{total_opt:,} proxies last time",
                style=theme.MUTED,
            ),
        )
        return theme.menu_frame(
            "Providers",
            body,
            hint="up/down move   space tick/untick   a all/none   enter save   esc back",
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


def _pick_protocols(console: Console, state: _State) -> bool:
    choices = [menu.Choice(p.label) for p in ALL_PROTOCOLS]
    picked = menu.choose(
        console,
        "Which protocols?",
        choices,
        multi=True,
        preselect=[i for i, p in enumerate(ALL_PROTOCOLS) if p in state.protocols],
        fallback_prompt="protocols (for example 1,3)",
        fallback_default="1,2,3",
    )
    if picked is None:
        return False
    indexes = picked if isinstance(picked, list) else [picked]
    state.protocols = [ALL_PROTOCOLS[i] for i in indexes] or list(ALL_PROTOCOLS)
    return True


def _pick_formats(console: Console, state: _State) -> bool:
    choices = [menu.Choice(fmt, detail=_FORMAT_DETAILS[fmt]) for fmt in _VALID_FORMATS]
    picked = menu.choose(
        console,
        "What should the file look like?",
        choices,
        multi=True,
        preselect=[i for i, f in enumerate(_VALID_FORMATS) if f in state.formats],
        fallback_prompt="formats (for example 1,3)",
        fallback_default="1",
    )
    if picked is None:
        return False
    indexes = picked if isinstance(picked, list) else [picked]
    state.formats = [_VALID_FORMATS[i] for i in indexes] or ["txt"]
    return True


def _pick_preset(console: Console, state: _State) -> bool:
    rows = [
        ("ultimate", "ULTIMATE", "fast only, 3s timeout, 1.5s max ping"),
        ("balanced", "BALANCED", "normal, 6s timeout, 3.5s max ping"),
        ("recommended", "RECOMMENDED", "more proxies, 8s timeout, 6s max ping"),
        ("catch-all", "CATCH-ALL", "slow too, 15s timeout"),
        ("custom", "CUSTOM", "type your own numbers"),
    ]
    choices = [menu.Choice(label, detail=desc) for _, label, desc in rows]
    index = menu.choose(
        console,
        "How strict?",
        choices,
        preselect=[i for i, row in enumerate(rows) if row[0] == state.preset_name],
        fallback_prompt="preset",
        fallback_default="2",
    )
    if index is None:
        return False
    chosen = rows[index if isinstance(index, int) else 1][0]
    if chosen != "custom":
        state.preset_name = chosen
        state.preset_values = dict(PRESETS[chosen])
        return True
    state.preset_name = "custom"
    threads = IntPrompt.ask("threads", default=800)
    timeout = FloatPrompt.ask("timeout per check in seconds", default=8.0)
    max_ping = FloatPrompt.ask("max ping in ms", default=5000.0)
    retries = IntPrompt.ask("tries (each one is 1.5s max)", default=2)
    state.preset_values = {
        "timeout": timeout,
        "max_latency_ms": max_ping,
        "retries": retries,
        "concurrency": threads,
    }
    return True


def _pick_filter(console: Console, state: _State) -> None:
    targets = [s.name for s in DEFAULT_TARGETS]
    choices = [
        menu.Choice("None", detail="keep everything that works"),
        menu.Choice("Quick", detail="drop proxies blocked on Cloudflare, Discord, Google"),
        menu.Choice("All sites", detail=f"test all {len(targets)} sites (slow)"),
        menu.Choice("Pick sites", detail="choose from the list"),
    ]
    index = menu.choose(
        console,
        "Filter out proxies blocked on big sites?",
        choices,
        fallback_prompt="filter",
        fallback_default="1",
    )
    if index is None:
        return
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
            "Which sites?",
            [menu.Choice(name) for name in targets],
            multi=True,
            fallback_prompt="site numbers",
            fallback_default="1",
        )
        if picked is None:
            return
        indexes = picked if isinstance(picked, list) else [picked]
        state.filter_targets = [targets[i] for i in indexes]


def _settings(console: Console, state: _State) -> None:
    while True:
        _line(console, state)
        choices = [
            menu.Choice("Protocols", detail=", ".join(p.value for p in state.protocols)),
            menu.Choice("Output", detail=", ".join(state.formats)),
            menu.Choice("Strictness", detail=state.preset_name),
            menu.Choice("Site filter", detail=", ".join(state.filter_targets) or "none"),
            menu.Choice("Tag country + anonymity", detail="on" if state.enrich else "off"),
            menu.Choice("Back"),
        ]
        index = menu.choose(
            console, "Settings", choices, preselect=[5], fallback_prompt="number", fallback_default="6"
        )
        if index is None or index == 5:
            return
        if index == 0:
            _pick_protocols(console, state)
        elif index == 1:
            _pick_formats(console, state)
        elif index == 2:
            _pick_preset(console, state)
        elif index == 3:
            _pick_filter(console, state)
        elif index == 4:
            state.enrich = not state.enrich


def _ask_protocols_and_formats(console: Console, state: _State) -> bool:
    return _pick_protocols(console, state) and _pick_formats(console, state) and _pick_preset(console, state)


def run_wizard(console: Console, *, default_out_dir: Path | None = None) -> dict:
    state = _State()
    out_dir = default_out_dir
    _header(console)

    while True:
        _line(console, state)
        choices = [
            menu.Choice("Scrape and check", detail="download fresh proxies and test them"),
            menu.Choice("Scrape only", detail="just download, no testing"),
            menu.Choice("Check a file", detail="test a list you already have"),
            menu.Choice(
                "Providers",
                detail="all" if state.providers is None else f"{len(state.providers)} picked",
            ),
            menu.Choice("More options", detail="protocols, output, strictness, filter, tags"),
            menu.Choice("Quit"),
        ]
        index = menu.choose(
            console, "What do you want to do?", choices, fallback_prompt="Choice", fallback_default="6"
        )
        if not isinstance(index, int):
            return {"__quit__": True}
        choice = index
        if choice == 3:
            _pick_providers(console, state)
            continue
        if choice == 4:
            _settings(console, state)
            continue
        if choice == 5:
            return {"__quit__": True}
        action = ("run", "scrape", "check")[choice]
        if action in ("run", "scrape") and not _ask_protocols_and_formats(console, state):
            continue
        if action == "check":
            path = _prompt_input_file(console)
            if path is None:
                return {"__quit__": True}
            state.input_file = path
        if state.enrich and action != "scrape":
            console.print("Tags share addresses with external services over HTTP.", style=theme.AMBER)
        if not Confirm.ask("Start now?", console=console, default=False):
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
    ns.config = None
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
