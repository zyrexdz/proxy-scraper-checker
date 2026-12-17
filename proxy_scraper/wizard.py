from __future__ import annotations

import argparse
from pathlib import Path

from rich import box
from rich.console import Console, Group
from rich.live import Live
from rich.panel import Panel
from rich.prompt import Confirm, FloatPrompt, IntPrompt, Prompt
from rich.table import Table
from rich.text import Text

from . import keys, menu, theme
from .cli import PRESETS
from .filter import DEFAULT_TARGETS
from .protocols import ALL_PROTOCOLS, Protocol
from .providers import provider_stats
from .sources import ALL_SOURCES
from .ui import RED, YELLOW

_VALID_FORMATS = ["txt", "txt-url", "json", "csv", "combined"]
_FORMAT_DETAILS = {
    "txt": "ip:port per line, one file per protocol",
    "txt-url": "protocol://user:pass@ip:port per line",
    "json": "one file with ip/port/latency/country/anonymity",
    "csv": "single CSV, spreadsheet-friendly",
    "combined": "one TXT with every working proxy",
}

_STEP_TOTAL = 7

def _header(console: Console) -> None:
    from .providers import provider_names

    console.print()
    console.print(theme.hero_banner(sources=len(ALL_SOURCES), providers=len(provider_names())))

def _step(console: Console, index: int, title: str, *, hint: str = "") -> None:
    console.print()
    console.print(theme.step_header(index, _STEP_TOTAL, title, hint=hint))

def _fallback_confirm(console: Console, prompt: str, *, default: bool = True) -> bool:
    return Confirm.ask(f"[bold]>[/] {prompt}", default=default)

def _prompt_action(console: Console) -> str:
    _step(console, 1, "Choose an action")
    choices = [
        menu.Choice("Scrape + validate", detail="pull fresh proxies and check them"),
        menu.Choice("Scrape only", detail="pull fresh proxies, no checking"),
        menu.Choice("Validate a file", detail="re-check a list you already have"),
        menu.Choice("Quit", detail="exit"),
    ]
    index = menu.choose(
        console,
        "What next?",
        choices,
        footer="enter to pick",
        fallback_prompt="choice",
        fallback_default="1",
    )
    return ["run", "scrape", "check", "quit"][index if isinstance(index, int) else 0]

def _prompt_protocols(console: Console) -> list[Protocol]:
    _step(console, 2, "Protocols", hint="space toggles, enter confirms")
    choices = [menu.Choice(p.label, detail=t) for p, t in zip(
        ALL_PROTOCOLS,
        ("plain HTTP and HTTPS proxies", "SOCKS4 proxies", "SOCKS5 proxies"),
    )]
    picked = menu.choose(
        console,
        "Which protocols?",
        choices,
        multi=True,
        preselect=list(range(len(ALL_PROTOCOLS))),
        footer="all selected by default",
        fallback_prompt="toggle (e.g. 1,3)",
        fallback_default="1,2,3",
    )
    indexes = picked if isinstance(picked, list) else []
    if not indexes:
        return list(ALL_PROTOCOLS)
    return [ALL_PROTOCOLS[i] for i in indexes]

def _prompt_formats(console: Console) -> list[str]:
    _step(console, 4, "Output formats", hint="space toggles, enter confirms")
    choices = [menu.Choice(fmt, detail=_FORMAT_DETAILS[fmt]) for fmt in _VALID_FORMATS]
    picked = menu.choose(
        console,
        "Which output formats?",
        choices,
        multi=True,
        preselect=[0],
        footer="txt selected by default",
        fallback_prompt="pick (e.g. 1,3)",
        fallback_default="1",
    )
    indexes = picked if isinstance(picked, list) else []
    if not indexes:
        return ["txt"]
    return [_VALID_FORMATS[i] for i in indexes]

def _prompt_preset(console: Console) -> tuple[str, dict]:
    _step(console, 5, "Quality preset", hint="higher presets are slower but keep more proxies")
    rows = [
        ("ultimate", "ULTIMATE", "3.0s", "1500ms", "1"),
        ("balanced", "BALANCED", "6.0s", "3500ms", "2"),
        ("recommended", "RECOMMENDED", "8.0s", "6000ms", "3"),
        ("catch-all", "CATCH-ALL", "15.0s", "12000ms", "3"),
        ("custom", "CUSTOM", "pick your own", "", ""),
    ]
    choices = [
        menu.Choice(label, detail=f"timeout {timeout}  max ping {ping}  tries {tries}".strip())
        for _key, label, timeout, ping, tries in rows
    ]
    index = menu.choose(
        console,
        "How strict should validation be?",
        choices,
        preselect=[1],
        footer="enter to pick",
        fallback_prompt="preset",
        fallback_default="2",
    )
    chosen = index if isinstance(index, int) else 1
    name = rows[chosen][0]
    if name != "custom":
        return name, PRESETS[name]
    console.print("[bold]Custom values[/]")
    threads = IntPrompt.ask("[bold]>[/] threads", default=250)
    timeout = FloatPrompt.ask("[bold]>[/] timeout per check (s)", default=8.0)
    max_ping = FloatPrompt.ask("[bold]>[/] max ping (ms)", default=5000.0)
    retries = IntPrompt.ask("[bold]>[/] retries", default=3)
    return name, dict(
        timeout=timeout,
        max_latency_ms=max_ping,
        retries=retries,
        concurrency=threads,
    )

def _provider_render(
    stats,
    cursor: int,
    selected: set[int],
    *,
    title: str,
) -> Panel:
    table = Table(
        box=box.SIMPLE,
        show_header=True,
        show_edge=False,
        pad_edge=False,
        expand=True,
        padding=(0, 1),
    )
    table.add_column("", width=2, no_wrap=True)
    table.add_column("", width=3, no_wrap=True)
    table.add_column("Provider", no_wrap=True)
    table.add_column("Src", justify="right", style=theme.CYAN)
    table.add_column("Protocols", style=theme.MUTED)
    table.add_column("Last known", justify="right", style=theme.AMBER)
    table.add_column("bar", ratio=1)
    g = theme.glyphs()

    max_est = max((s.estimated for s in stats), default=1) or 1
    for index, stat in enumerate(stats):
        active = index == cursor
        mark = Text(f"{g['done']}", style=f"bold {theme.GREEN}") if index in selected else Text(" ")
        cursor_mark = Text(f"{g['active']}", style=f"bold {theme.GREEN}") if active else Text(" ")
        label = Text(stat.name, style=f"bold {theme.GREEN}" if active else f"bold {theme.WHITE}")
        est = f"{stat.estimated:,}" if stat.estimated_known else "-"
        bar = theme.meter(stat.estimated, max_est, width=14, color=theme.GREEN if active else theme.CYAN)
        table.add_row(
            cursor_mark,
            mark,
            label,
            str(len(stat.sources)),
            " ".join(stat.protocols),
            est,
            bar,
        )

    total_est = sum(s.estimated for i, s in enumerate(stats) if i in selected)
    total_sources = sum(len(s.sources) for i, s in enumerate(stats) if i in selected)
    summary = Text()
    summary.append("  selected ", style=theme.MUTED)
    summary.append(f"{len(selected)} provider{'s' if len(selected) != 1 else ''}", style=f"bold {theme.WHITE}")
    summary.append("  ·  ", style=theme.DIM)
    summary.append(f"{total_sources} sources", style=f"bold {theme.CYAN}")
    summary.append("  ·  ", style=theme.DIM)
    summary.append(f"~{total_est:,} proxies", style=f"bold {theme.AMBER}")

    legend = Text()
    for key_name, label_text in (
        ("up/down", "move"),
        ("space", "toggle"),
        ("a", "all/none"),
        ("enter", "confirm"),
    ):
        legend.append(f"  {key_name}", style=f"bold {theme.CYAN}")
        legend.append(f" {label_text} ", style=theme.MUTED)

    return Panel(
        Group(Text(title, style=f"bold {theme.WHITE}"), Text(""), table, Text(""), summary, legend),
        box=box.ROUNDED,
        border_style=theme.BORDER,
        padding=(0, 1),
    )

def _prompt_providers(console: Console, protocols: list[Protocol]) -> list[str] | None:
    stats = provider_stats(protocols=list(protocols))
    _step(console, 3, "Providers", hint="pick where the proxies come from")
    if not stats:
        return None

    reader = keys.KeyReader()
    if not reader.interactive or not getattr(console, "is_terminal", False):
        return _providers_fallback(console, stats)

    cursor = 0
    selected: set[int] = set()
    with reader, Live(
        _provider_render(stats, cursor, selected, title="Providers"),
        console=console,
        refresh_per_second=30,
        transient=True,
        auto_refresh=False,
    ) as live:
        while True:
            live.update(
                _provider_render(stats, cursor, selected, title="Providers"),
                refresh=True,
            )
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
                return None

    if not selected:
        return None
    return [stats[i].name for i in sorted(selected)]

def _providers_fallback(console: Console, stats) -> list[str] | None:
    console.print(theme.provider_table(stats))
    raw = Prompt.ask(
        "[bold]>[/] pick providers (e.g. 1,3 or names, enter for all)",
        default="",
    ).strip()
    if not raw or raw.lower() in ("all", "*"):
        return None
    selected: list[str] = []
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        if part.isdigit():
            idx = int(part) - 1
            if 0 <= idx < len(stats):
                selected.append(stats[idx].name)
        else:
            selected.append(part)
    return selected or None

def _prompt_filter(console: Console) -> tuple[bool, list[str]]:
    _step(console, 6, "Target filter", hint="drop proxies blocked on sites you care about")
    keys_list = [s.name for s in DEFAULT_TARGETS]
    choices = [
        menu.Choice("No filter", detail="keep every working proxy"),
        menu.Choice("Quick filter", detail="Cloudflare, Discord, Google"),
        menu.Choice("Full filter", detail=f"all {len(keys_list)} targets (slower)"),
        menu.Choice("Custom", detail="choose targets yourself"),
    ]
    index = menu.choose(
        console,
        "Target filter",
        choices,
        preselect=[0],
        fallback_prompt="choice",
        fallback_default="1",
    )
    choice = index if isinstance(index, int) else 0
    if choice == 0:
        return False, []
    if choice == 1:
        return True, ["Cloudflare", "Discord", "Google"]
    if choice == 2:
        return True, keys_list
    target_choices = [menu.Choice(name) for name in keys_list]
    picked = menu.choose(
        console,
        "Which targets?",
        target_choices,
        multi=True,
        preselect=[0, 1, 4] if len(keys_list) > 4 else [0],
        fallback_prompt="target numbers",
        fallback_default="1,2,5",
    )
    indexes = picked if isinstance(picked, list) else []
    if not indexes:
        return True, ["Cloudflare", "Discord", "Google"]
    return True, [keys_list[i] for i in indexes]

def _prompt_enrich(console: Console) -> bool:
    choices = [
        menu.Choice("No", detail="faster, only latency is measured"),
        menu.Choice("Yes", detail="tag anonymity + country (extra requests)"),
    ]
    index = menu.choose(
        console,
        "Tag anonymity and country?",
        choices,
        preselect=[0],
        fallback_prompt="choice",
        fallback_default="1",
    )
    return (index if isinstance(index, int) else 0) == 1

def _summary_table(console: Console, plan: dict) -> None:
    console.print()
    table = Table(
        box=box.ROUNDED,
        border_style=theme.BORDER,
        title="Plan",
        title_justify="left",
        padding=(0, 2),
    )
    table.add_column("Setting", style=f"bold {theme.CYAN}")
    table.add_column("Value", style=f"bold {theme.WHITE}")
    for label, value in plan.items():
        table.add_row(label, value)
    console.print(table)

def _prompt_input_file(console: Console) -> Path | None:
    while True:
        raw = Prompt.ask("[bold]>[/] path to proxy file")
        p = Path(raw.strip())
        if p.is_file():
            return p
        console.print(f"  [{RED}]{p}[/{RED}] not found")
        if not Confirm.ask("[bold]>[/] try again?", default=True):
            return None

def run_wizard(console: Console, *, default_out_dir: Path | None = None) -> dict:
    _header(console)

    action = _prompt_action(console)
    if action == "quit":
        return {"__quit__": True}

    protocols = _prompt_protocols(console)
    providers: list[str] | None = None
    if action in ("run", "scrape"):
        providers = _prompt_providers(console, protocols)
    formats = _prompt_formats(console)
    preset_name, preset_vals = _prompt_preset(console)
    use_filter = False
    filter_targets: list[str] = []
    input_file: Path | None = None
    if action in ("run", "scrape"):
        use_filter, filter_targets = _prompt_filter(console)
    enrich = False
    if action in ("run", "check"):
        enrich = _prompt_enrich(console)
    if action == "check":
        input_file = _prompt_input_file(console)
        if input_file is None:
            return {"__quit__": True}

    out_dir_default = default_out_dir if default_out_dir is not None else Path(".")
    plan = {
        "Action": {"run": "scrape + validate", "scrape": "scrape only", "check": "validate file"}[action],
        "Protocols": ", ".join(p.value for p in protocols),
        "Providers": ", ".join(providers) if providers else "all",
        "Output": ", ".join(formats) or "txt",
        "Preset": f"{preset_name} (timeout {preset_vals['timeout']}s, max ping {preset_vals['max_latency_ms']:.0f}ms)",
        "Concurrency": f"{preset_vals['concurrency']} threads",
        "Filter": ", ".join(filter_targets) if use_filter else "off",
        "Enrich": "anonymity + country" if enrich else "off",
        "Output dir": str(out_dir_default),
    }
    if action == "check":
        plan["Input file"] = str(input_file)
    _summary_table(console, plan)

    if not Confirm.ask("[bold]>[/] run with this plan?", default=True):
        console.print(f"  [{YELLOW}]cancelled[/{YELLOW}]")
        return {"__quit__": True}

    return {
        "action": action,
        "protocols": protocols,
        "providers": providers,
        "formats": formats,
        "preset_name": preset_name,
        "preset_values": preset_vals,
        "extra_sources": False,
        "use_filter": use_filter,
        "filter_targets": filter_targets,
        "enrich": enrich,
        "input_file": input_file,
        "out_dir": out_dir_default,
    }

def wizard_to_namespace(plan: dict) -> argparse.Namespace:
    ns = argparse.Namespace()
    ns.no_color = False
    ns.non_interactive = False
    ns.extra_sources = plan["extra_sources"]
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
    return ns
