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
    table.add_column("ptr", width=2, no_wrap=True)
    if multi:
        table.add_column("mark", width=4, no_wrap=True)
    table.add_column("label", no_wrap=True)
    table.add_column("detail", ratio=1)

    for index, choice in enumerate(choices):
        active = index == cursor
        ptr = Text("> " if active else "  ", style=theme.GREEN if active else theme.MUTED)
        label = Text(choice.label, style=f"bold {theme.GREEN}" if active else theme.WHITE)
        detail = Text(choice.detail, style=theme.MUTED)
        if multi:
            checked = index in (selected or set())
            mark = Text("[x] " if checked else "[ ] ", style=theme.GREEN if checked else theme.MUTED)
            table.add_row(ptr, mark, label, detail)
        else:
            table.add_row(ptr, label, detail)
    return table


def _hint(multi: bool) -> str:
    if multi:
        return "up/down move   space tick/untick   a all/none   enter done   esc back"
    return "up/down move   enter pick   esc back"


def choose(
    console: Console,
    title: str,
    choices: list[Choice],
    *,
    multi: bool = False,
    preselect: list[int] | None = None,
    hint: str = "",
    fallback_prompt: str = "number",
    fallback_default: str = "1",
) -> list[int] | int | None:
    """Show choices. Returns the picked index (or list), None if the user backed out."""
    if not choices:
        return [] if multi else None

    reader = keys.KeyReader()
    if not reader.interactive or not getattr(console, "is_terminal", False):
        return _fallback(choices, multi=multi, prompt=fallback_prompt, default=fallback_default)

    selected: set[int] = set(preselect or [])
    cursor = min(selected) if selected else 0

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
                return None


def _fallback(
    choices: list[Choice],
    *,
    multi: bool,
    prompt: str,
    default: str,
) -> list[int] | int | None:
    for index, choice in enumerate(choices, 1):
        suffix = f"  {choice.detail}" if choice.detail else ""
        print(f"  {index:>2}  {choice.label}{suffix}")
    raw = Prompt.ask(prompt, default=default).strip()
    if raw.lower() in ("q", "back", "esc"):
        return None
    picked: list[int] = []
    for part in raw.split(","):
        part = part.strip()
        if not part.isdigit():
            continue
        index = int(part) - 1
        if 0 <= index < len(choices) and index not in picked:
            picked.append(index)
    if multi:
        return sorted(picked)
    return picked[0] if picked else 0
