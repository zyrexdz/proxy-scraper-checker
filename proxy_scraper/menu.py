from __future__ import annotations

from dataclasses import dataclass

from rich.console import Console, Group
from rich.prompt import Prompt
from rich.table import Table
from rich.text import Text

from . import keys, theme


@dataclass(frozen=True)
class Choice:
    label: str
    detail: str = ""


def _body(
    choices: list[Choice],
    cursor: int,
    *,
    selected: set[int] | None,
    multi: bool,
) -> Table:
    table = Table(
        box=None,
        show_header=False,
        show_edge=False,
        pad_edge=False,
        expand=True,
        padding=(0, 1),
    )
    table.add_column("ptr", width=1, no_wrap=True)
    if multi:
        table.add_column("mark", width=1, no_wrap=True)
    table.add_column("label", no_wrap=True)
    table.add_column("detail", ratio=1, style=theme.MUTED)

    for index, choice in enumerate(choices):
        active = index == cursor
        ptr = Text(">" if active else " ", style=theme.GREEN)
        label = Text(choice.label, style=f"bold {theme.GREEN}" if active else theme.WHITE)
        if multi:
            checked = "x" if index in (selected or set()) else " "
            table.add_row(ptr, Text(checked, style=theme.GREEN), label, choice.detail)
        else:
            table.add_row(ptr, label, choice.detail)
    return table


def _hint(multi: bool) -> str:
    common = "up/down move   enter pick   esc back"
    if multi:
        return "up/down move   space toggle   a all/none   enter confirm   esc back"
    return common


def choose(
    console: Console,
    title: str,
    choices: list[Choice],
    *,
    multi: bool = False,
    preselect: list[int] | None = None,
    hint: str = "",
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

    def frame() -> theme.Panel:
        return theme.menu_frame(
            title,
            Group(_body(choices, cursor, selected=selected, multi=multi)),
            hint=hint or _hint(multi),
        )

    from rich.live import Live

    with reader, Live(frame(), console=console, transient=True, auto_refresh=False) as live:
        while True:
            live.update(frame(), refresh=True)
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
        if not part.isdigit():
            continue
        index = int(part) - 1
        if 0 <= index < len(choices) and index not in picked:
            picked.append(index)
    if multi:
        return sorted(picked)
    return picked[0] if picked else 0
