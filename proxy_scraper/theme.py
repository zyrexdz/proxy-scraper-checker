from __future__ import annotations

from rich.box import ROUNDED
from rich.console import Group
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from . import __version__

GREEN = "#2ee6a6"
CYAN = "#4cc9f0"
AMBER = "#ffc857"
RED = "#ff5c7c"
VIOLET = "#b388ff"
MUTED = "grey70"
DIM = "grey35"
WHITE = "#eef2f7"
BORDER = "#2a3240"

_ASCII = {
    "check": "[x]",
    "dot": "*",
    "ptr": ">",
    "bars": ".:-=+*#%",
}


def _uni() -> bool:
    import sys

    encoding = (getattr(sys.stdout, "encoding", "") or "").lower()
    return "utf" in encoding


def glyphs() -> dict[str, str]:
    if _uni():
        return {
            "check": "✓",
            "dot": "·",
            "ptr": ">",
            "bars": "▁▂▃▄▅▆▇█",
        }
    return _ASCII


def bar(pct: float, width: int = 32, *, color: str = GREEN) -> Text:
    pct = max(0.0, min(100.0, pct))
    filled = int(round(width * pct / 100))
    text = Text()
    text.append("█" * filled, style=color)
    text.append("░" * (width - filled), style=DIM)
    text.append(f"  {pct:5.1f}%", style=WHITE)
    return text


def sparkline(values: list[float], width: int = 28) -> Text:
    if not values:
        return Text(" " * width, style=DIM)
    window = values[-width:]
    low, high = min(window), max(window)
    span = high - low or 1.0
    bars = glyphs()["bars"]
    chars = [bars[int((value - low) / span * (len(bars) - 1))] for value in window]
    return Text("".join(chars), style=CYAN)


def banner() -> Panel:
    title = Text()
    title.append("ZYRE", style=f"bold {GREEN}")
    title.append("  ", style=MUTED)
    title.append("Proxy Scraper & Checker", style=WHITE)
    title.append("  ", style=MUTED)
    title.append(f"v{__version__}", style=MUTED)
    return Panel(title, box=ROUNDED, border_style=CYAN, padding=(0, 1))


def menu_frame(title: str, body, *, hint: str = "") -> Panel:
    parts = [body]
    if hint:
        parts.append(Text(""))
        parts.append(Text(hint, style=MUTED))
    return Panel(
        Group(*parts),
        title=Text(title, style=f"bold {GREEN}"),
        title_align="left",
        box=ROUNDED,
        border_style=BORDER,
        padding=(0, 1),
    )


def table(title: str, headers: list[str], rows: list[list[str]]) -> Table:
    widget = Table(
        box=ROUNDED,
        border_style=BORDER,
        header_style=f"bold {CYAN}",
        title=f"[bold {WHITE}]{title}[/]",
        title_justify="left",
        expand=False,
        padding=(0, 2),
    )
    for header in headers:
        widget.add_column(header, style=WHITE)
    for row in rows:
        widget.add_row(*row)
    return widget


def provider_table(
    stats,
    *,
    selected: set[int] | None = None,
    cursor: int | None = None,
    show_marks: bool = True,
) -> Table:
    widget = Table(
        box=None,
        show_header=True,
        show_edge=False,
        pad_edge=False,
        expand=True,
        padding=(0, 1),
    )
    widget.add_column("", width=2, no_wrap=True)
    if show_marks:
        widget.add_column("", width=4, no_wrap=True)
    widget.add_column("Provider", no_wrap=True)
    widget.add_column("Src", justify="right", style=CYAN)
    widget.add_column("Protocols", style=MUTED)
    widget.add_column("Rows last seen", justify="right", style=AMBER)
    widget.add_column("When", justify="right", style=MUTED)

    from .providers import age_text

    for index, stat in enumerate(stats):
        active = cursor is not None and index == cursor
        pointer = Text("> " if active else "  ", style=GREEN if active else MUTED)
        name = Text(stat.name, style=f"bold {GREEN}" if active else WHITE)
        rows = f"{stat.seen_rows:,}" if stat.known_sources else "-"
        when = age_text(stat.seen_at) if stat.known_sources else "-"
        cells: list[Text | str] = [pointer]
        if show_marks:
            ticked = index in (selected or set())
            cells.append(Text("[x] " if ticked else "[ ] ", style=GREEN if ticked else MUTED))
        cells += [name, str(len(stat.sources)), " ".join(stat.protocols), rows, when]
        widget.add_row(*cells)
    return widget
