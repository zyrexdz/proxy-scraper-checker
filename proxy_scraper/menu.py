from __future__ import annotations

from dataclasses import dataclass

from rich import box
from rich.console import Console, Group
from rich.live import Live
from rich.panel import Panel
from rich.prompt import Prompt
from rich.table import Table
from rich.text import Text

from . import keys, theme


@dataclass(frozen=True)
class Choice:
    label: str
    hint: str = ""
    detail: str = ""
    value: object = None

def _render_choices(
    choices: list[Choice],
    cursor: int,
    *,
    title: str,
    selected: set[int] | None,
    multi: bool,
    footer: str,
) -> Panel:
    table = Table(
        box=box.SIMPLE,
        show_header=False,
        show_edge=False,
        pad_edge=False,
        expand=True,
        padding=(0, 1),
    )
    table.add_column("mark", width=3, no_wrap=True)
    table.add_column("label", no_wrap=True)
    table.add_column("detail", ratio=1)
    g = theme.glyphs()

    for index, choice in enumerate(choices):
        active = index == cursor
        if multi and selected is not None:
            mark = theme.badge("x", "good") if index in selected else Text("   ")
        else:
            mark = Text("   ")
        label_style = f"bold {theme.GREEN}" if active else f"bold {theme.WHITE}"
        if active:
            mark = Text(f" {g['active']} ", style=f"bold {theme.GREEN}")
        detail_style = theme.MUTED
        label_text = choice.label
        if active:
            label_text = choice.label
        table.add_row(
            mark,
            Text(label_text, style=label_style),
            Text(choice.detail or choice.hint, style=detail_style),
        )

    legend = Text()
    legend.append("  ", style=theme.DIM)
    legend.append(g["arrow"], style=theme.MUTED)
    legend.append(" / ", style=theme.DIM)
    legend.append(g["arrow"], style=theme.MUTED)
    legend.append(" move", style=theme.MUTED)
    if multi:
        legend.append("   space", style=f"bold {theme.CYAN}")
        legend.append(" toggle", style=theme.MUTED)
        legend.append("   a", style=f"bold {theme.CYAN}")
        legend.append(" all/none", style=theme.MUTED)
    legend.append("   enter", style=f"bold {theme.CYAN}")
    legend.append(" confirm", style=theme.MUTED)
    legend.append("   esc", style=f"bold {theme.CYAN}")
    legend.append(" back", style=theme.MUTED)

    head = Text(title, style=f"bold {theme.WHITE}")
    return Panel(
        Group(head, Text(""), table, Text(""), legend),
        box=box.ROUNDED,
        border_style=theme.BORDER,
        padding=(0, 1),
        subtitle=f"[{theme.MUTED}]{footer}[/]" if footer else None,
    )

def choose(
    console: Console,
    title: str,
    choices: list[Choice],
    *,
    multi: bool = False,
    preselect: list[int] | None = None,
    footer: str = "",
    fallback_prompt: str = "> choice",
    fallback_default: str = "1",
) -> list[int] | int | None:
    if not choices:
        return [] if multi else None

    reader = keys.KeyReader()
    if not reader.interactive or not getattr(console, "is_terminal", False):
        return _fallback(choices, multi=multi, prompt=fallback_prompt, default=fallback_default)

    cursor = 0
    selected: set[int] = set(preselect or [])
    with reader, Live(
        _render_choices(choices, cursor, title=title, selected=selected, multi=multi, footer=footer),
        console=console,
        refresh_per_second=30,
        transient=True,
        auto_refresh=False,
    ) as live:
        while True:
            live.update(
                _render_choices(choices, cursor, title=title, selected=selected, multi=multi, footer=footer),
                refresh=True,
            )
            key = reader.read_key()
            if key == keys.UP:
                cursor = (cursor - 1) % len(choices)
            elif key == keys.DOWN:
                cursor = (cursor + 1) % len(choices)
            elif key == keys.SPACE and multi:
                selected.symmetric_difference_update({cursor})
            elif key == "a" and multi:
                if len(selected) == len(choices):
                    selected.clear()
                else:
                    selected = set(range(len(choices)))
            elif key == keys.ENTER:
                if multi:
                    return sorted(selected)
                return cursor
            elif key in (keys.ESCAPE, "q"):
                return [] if multi else None

def _fallback(
    choices: list[Choice],
    *,
    multi: bool,
    prompt: str,
    default: str,
) -> list[int] | int | None:
    for index, choice in enumerate(choices, 1):
        suffix = f"  ({choice.detail})" if choice.detail else ""
        print(f"  {index:>2}  {choice.label}{suffix}")
    raw = Prompt.ask(prompt, default=default)
    parts = [part.strip() for part in raw.split(",") if part.strip()]
    picked: list[int] = []
    for part in parts:
        if part.isdigit():
            index = int(part) - 1
            if 0 <= index < len(choices) and index not in picked:
                picked.append(index)
    if multi:
        return sorted(picked)
    return picked[0] if picked else 0
