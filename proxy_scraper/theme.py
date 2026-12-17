from __future__ import annotations

from rich.align import Align
from rich.box import ROUNDED, SIMPLE_HEAD
from rich.console import Group
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from . import __version__

GREEN = "#2ee6a6"
MINT = "#7ff0c6"
CYAN = "#4cc9f0"
BLUE = "#6c8cff"
VIOLET = "#b388ff"
AMBER = "#ffc857"
RED = "#ff5c7c"
MUTED = "grey58"
DIM = "grey35"
WHITE = "#eef2f7"
BORDER = "#2a3340"

PALETTE = (GREEN, CYAN, VIOLET, AMBER, BLUE, MINT)

_GLYPHS_UNICODE = {
    "done": "✔",
    "active": "◆",
    "todo": "○",
    "blocked": "✖",
    "arrow": "→",
    "spark": "✦",
    "bars": "▁▂▃▄▅▆▇█",
    "rule": "─",
}

_GLYPHS_ASCII = {
    "done": "[x]",
    "active": ">",
    "todo": "[ ]",
    "blocked": "[!]",
    "arrow": "->",
    "spark": "*",
    "bars": ".:-=+*#%",
    "rule": "-",
}


def _supports_unicode() -> bool:
    import sys

    encoding = (getattr(sys.stdout, "encoding", "") or "").lower()
    if "utf" in encoding:
        return True
    for stream in (sys.stdout, sys.stderr):
        try:
            "─✦".encode(stream.encoding or "ascii")
        except (UnicodeEncodeError, AttributeError, TypeError):
            return False
    return True


def glyphs() -> dict[str, str]:
    return _GLYPHS_UNICODE if _supports_unicode() else _GLYPHS_ASCII


def bar(pct: float, width: int = 32, *, color: str = GREEN, track: str = DIM) -> Text:
    pct = max(0.0, min(100.0, pct))
    filled = int(round(width * pct / 100))
    text = Text()
    text.append("█" * filled if _supports_unicode() else "#" * filled, style=f"bold {color}")
    text.append("░" * (width - filled) if _supports_unicode() else "." * (width - filled), style=track)
    text.append(f"  {pct:5.1f}%", style=f"bold {WHITE}")
    return text


def meter(value: int, max_value: int, width: int = 18, *, color: str = CYAN) -> Text:
    ratio = (value / max_value) if max_value else 0.0
    filled = int(round(width * min(1.0, ratio)))
    text = Text()
    text.append("▇" * filled if _supports_unicode() else "=" * filled, style=f"bold {color}")
    text.append("▁" * (width - filled) if _supports_unicode() else " " * (width - filled), style=DIM)
    return text


def sparkline(values: list[float], width: int = 28) -> Text:
    if not values:
        return Text(" " * width, style=DIM)
    window = values[-width:]
    low, high = min(window), max(window)
    span = high - low or 1.0
    bars = glyphs()["bars"]
    chars = []
    for value in window:
        index = int((value - low) / span * (len(bars) - 1))
        chars.append(bars[index])
    return Text("".join(chars), style=f"bold {CYAN}")


def badge(label: str, tone: str = "info") -> Text:
    colors = {"good": GREEN, "warn": AMBER, "bad": RED, "info": CYAN, "muted": MUTED}
    color = colors.get(tone, CYAN)
    text = Text()
    text.append(" ")
    text.append(label.upper(), style=f"bold {color}")
    text.append(" ")
    return text


def rule(title: str = "", *, color: str = BORDER) -> Text:
    width = 68
    dash = glyphs()["rule"]
    text = Text()
    if title:
        text.append(f"{dash} ", style=color)
        text.append(title, style=f"bold {CYAN}")
        text.append(" ")
        text.append(dash * max(0, width - len(title) - 4), style=color)
    else:
        text.append(dash * width, style=color)
    return text


def hero_banner(*, sources: int, providers: int) -> Panel:
    g = glyphs()
    title = Text()
    title.append("ZYRE", style=f"bold {GREEN}")
    title.append("  ", style=MUTED)
    title.append("PROXY SCRAPER", style=f"bold {WHITE}")
    title.append("  ", style=MUTED)
    title.append("& CHECKER", style=f"bold {CYAN}")

    tagline = Text()
    tagline.append(f"{g['spark']} ", style=f"bold {AMBER}")
    tagline.append(f"{sources} sources", style=f"bold {WHITE}")
    tagline.append("  from ", style=MUTED)
    tagline.append(f"{providers} providers", style=f"bold {WHITE}")
    tagline.append("  across ", style=MUTED)
    tagline.append("HTTP / SOCKS4 / SOCKS5", style=f"bold {CYAN}")

    meta = Text()
    meta.append("async I/O", style=MUTED)
    meta.append("  -  ", style=DIM)
    meta.append("multi-judge validation", style=MUTED)
    meta.append("  -  ", style=DIM)
    meta.append(f"v{__version__}", style=f"bold {VIOLET}")

    body = Group(title, Text(""), tagline, meta)
    return Panel(
        Align.left(body),
        border_style=GREEN,
        box=ROUNDED,
        padding=(1, 3),
    )


def step_header(index: int, total: int, title: str, *, hint: str = "") -> Panel:
    g = glyphs()
    head = Text()
    head.append(f" STEP {index}", style=f"bold {VIOLET}")
    head.append(f" of {total}", style=MUTED)
    head.append("  ", style=MUTED)
    head.append(g["arrow"], style=CYAN)
    head.append("  ", style=MUTED)
    head.append(title, style=f"bold {WHITE}")
    if hint:
        head.append("   ", style=MUTED)
        head.append(hint, style=f"italic {MUTED}")
    return Panel(head, border_style=BORDER, box=SIMPLE_HEAD, padding=(0, 2))


def summary_table(title: str, headers: list[str], rows: list[list[str]]) -> Table:
    table = Table(
        box=ROUNDED,
        border_style=BORDER,
        header_style=f"bold {CYAN}",
        title=f"[bold {WHITE}]{title}[/]",
        title_justify="left",
        expand=False,
        padding=(0, 2),
    )
    for h in headers:
        table.add_column(h, style=f"bold {WHITE}")
    for row in rows:
        table.add_row(*row)
    return table


def provider_table(stats, *, selected: set[str] | None = None) -> Table:
    table = Table(
        box=ROUNDED,
        border_style=BORDER,
        header_style=f"bold {CYAN}",
        title=f"[bold {WHITE}]Providers[/]",
        title_justify="left",
        padding=(0, 1),
    )
    table.add_column("#", justify="right", style=f"bold {MUTED}", width=3)
    table.add_column("", width=2)
    table.add_column("Provider", style=f"bold {WHITE}")
    table.add_column("Sources", justify="right", style=CYAN)
    table.add_column("Protocols", style=MUTED)
    table.add_column("Est. proxies", justify="right", style=AMBER)

    for index, stat in enumerate(stats, 1):
        chosen = selected is None or stat.name.lower() in selected
        mark = badge("on", "good") if chosen and selected is not None else Text("")
        if selected is None:
            mark = Text("")
        est = f"{stat.estimated:,}" if stat.estimated_known else "-"
        table.add_row(
            str(index),
            mark,
            stat.name,
            str(len(stat.sources)),
            " ".join(stat.protocols),
            est,
        )
    return table


def provider_bars(stats, *, top: int = 12, selected: set[str] | None = None) -> Group:
    subset = [s for s in stats if selected is None or s.name.lower() in selected][:top]
    if not subset:
        return Group(Text("  no providers selected", style=MUTED))
    max_est = max((s.estimated for s in subset), default=1) or 1
    lines: list[Text] = []
    for stat in subset:
        line = Text()
        line.append(f"  {stat.name:<16}", style=f"bold {WHITE}")
        line.append_text(meter(stat.estimated, max_est, width=20, color=GREEN))
        line.append(f"  {stat.estimated:>9,}" if stat.estimated_known else "          -", style=AMBER)
        line.append(f"  {len(stat.sources)} src", style=MUTED)
        lines.append(line)
    return Group(*lines)


def theme_title(label: str) -> Text:
    g = glyphs()
    text = Text()
    text.append(f"{g['spark']} ", style=f"bold {AMBER}")
    text.append(label, style=f"bold {WHITE}")
    return text


def animate_preview(
    console,
    stats,
    selected: set[str] | None,
    *,
    duration: float = 0.9,
    steps: int = 14,
) -> Panel:
    import time

    chosen = [s for s in stats if selected is None or s.name.lower() in selected]
    total_est = sum(s.estimated for s in chosen)
    total_sources = sum(len(s.sources) for s in chosen)
    known = any(s.estimated_known for s in chosen)
    headline = (
        f"~{total_est:,} proxies expected from {total_sources} sources"
        if known
        else f"{total_sources} sources selected - no cached count yet"
    )
    body = Group(
        theme_title("Selection preview"),
        provider_bars(stats, top=10, selected=selected),
        Text(""),
        Text(headline, style=f"bold {AMBER}" if known else MUTED),
    )
    panel = Panel(
        body,
        border_style=CYAN,
        box=ROUNDED,
        padding=(0, 1),
        title=f"[bold {CYAN}]Providers[/]",
    )
    if console.is_terminal and console.file.isatty():
        from rich.live import Live

        shown = 0
        with Live(panel, console=console, refresh_per_second=20, transient=True) as live:
            for frame in range(steps):
                fraction = (frame + 1) / steps
                shown = int(total_est * fraction)
                current = Group(
                    theme_title("Selection preview"),
                    provider_bars(stats, top=10, selected=selected),
                    Text(""),
                    Text(
                        f"~{shown:,} " if known else "",
                        style=f"bold {GREEN}",
                    )
                    + Text("proxies expected", style=MUTED),
                    bar(fraction * 100, width=34, color=CYAN),
                )
                live.update(
                    Panel(
                        current,
                        border_style=CYAN,
                        box=ROUNDED,
                        padding=(0, 1),
                        title=f"[bold {CYAN}]Providers[/]",
                    )
                )
                time.sleep(duration / steps)
    console.print(panel)
    return panel


