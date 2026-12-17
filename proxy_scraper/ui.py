from __future__ import annotations

import asyncio
import ctypes
import sys
import time
from collections import deque

from rich.console import Console
from rich.layout import Layout
from rich.live import Live
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from . import theme
from .theme import CYAN, GREEN, MUTED, WHITE


def _enable_windows_vt() -> bool:
    if sys.platform != "win32":
        return True
    try:
        kernel32 = ctypes.windll.kernel32
        handles = (-11, -12)
        updated = False
        for handle_id in handles:
            handle = kernel32.GetStdHandle(handle_id)
            if not handle or handle == ctypes.c_void_p(-1).value:
                continue
            mode = ctypes.c_uint32()
            if not kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
                continue
            kernel32.SetConsoleMode(handle, mode.value | 0x0004)
            updated = True
        return updated
    except (OSError, AttributeError):
        return False


def _build_console() -> Console:
    if sys.platform == "win32":
        return Console(legacy_windows=not _enable_windows_vt(), force_terminal=True)
    return Console()


console = _build_console()


class SimpleProgress:
    def __init__(self, label: str, total: int, *, color: str = GREEN) -> None:
        self.label = label
        self.total = total
        self.color = color
        self._done = 0
        self._last_print = 0.0
        self._start = 0.0
        self._finished = False
        self._tty = sys.stderr.isatty()
        self._last_len = 0

    def start(self) -> None:
        self._start = time.time()
        self._print(0, "", force=True)

    def update(self, done: int, *, extra: str = "") -> None:
        self._done = done
        now = time.time()
        if now - self._last_print < 0.2 and done < self.total:
            return
        self._last_print = now
        self._print(done, extra, force=False)

    def _print(self, done: int, extra: str, *, force: bool) -> None:
        pct = (done / self.total * 100) if self.total else 0.0
        elapsed = time.time() - self._start if self._start else 0.0
        bar = "[" + "=" * int(30 * pct / 100) + " " * (30 - int(30 * pct / 100)) + "]"
        suffix = f"  {extra}" if extra else ""
        line = f"  {bar} {pct:5.1f}%  {done:,}/{self.total:,}  {elapsed:5.1f}s{suffix}"
        if self._tty:
            pad = max(0, self._last_len - len(line))
            sys.stderr.write("\r" + line + " " * pad)
            sys.stderr.flush()
            self._last_len = len(line)
        else:
            sys.stderr.write(line + "\n")
            sys.stderr.flush()

    def finish(self, summary: str) -> None:
        if self._finished:
            return
        self._finished = True
        elapsed = time.time() - self._start if self._start else 0.0
        if self._tty:
            sys.stderr.write("\r" + " " * self._last_len + "\r")
        sys.stderr.write(
            f"  {self.label} complete  {self._done:,}/{self.total:,} in {elapsed:.1f}s\n"
        )
        sys.stderr.flush()
        console.print(f"  [bold {self.color}]{summary}[/]")


class SimpleDashboard:
    def __init__(self, total: int, label: str, threads: int) -> None:
        self.total = total
        self.label = label
        self.threads = threads
        self._checked = 0
        self._working = 0
        self._start = 0.0
        self._last_print = 0.0
        self._samples: list[tuple[float, int, int]] = []
        self._done = False
        self._tty = sys.stderr.isatty()
        self._last_len = 0

    def start(self) -> None:
        self._start = time.time()
        self._last_print = self._start
        self._print()

    def update(self, checked: int, working: int) -> None:
        self._checked = checked
        self._working = working
        self._samples.append((time.time(), checked, working))
        if len(self._samples) > 60:
            self._samples = self._samples[-60:]
        if time.time() - self._last_print < 0.2 and checked < self.total:
            return
        self._last_print = time.time()
        self._print()

    def _print(self) -> None:
        pct = (self._checked / self.total * 100) if self.total else 0.0
        elapsed = time.time() - self._start if self._start else 0.0
        cpm = self._checked / max(elapsed, 1e-6) * 60.0
        hit = (self._working / self._checked * 100) if self._checked else 0.0
        filled = int(30 * pct / 100)
        bar = "[" + "=" * filled + " " * (30 - filled) + "]"
        line = (
            f"  {bar} {pct:5.1f}%  {self._checked:,}/{self.total:,}  "
            f"working={self._working:,}  hit={hit:.1f}%  cpm={cpm:,.0f}  {elapsed:5.1f}s"
        )
        if self._tty:
            pad = max(0, self._last_len - len(line))
            sys.stderr.write("\r" + line + " " * pad)
            sys.stderr.flush()
            self._last_len = len(line)
        else:
            sys.stderr.write(line + "\n")
            sys.stderr.flush()

    def finish(self, total_working: int) -> None:
        if self._done:
            return
        self._done = True
        elapsed = time.time() - self._start if self._start else 0.0
        if self._tty:
            sys.stderr.write("\r" + " " * self._last_len + "\r")
        sys.stderr.write(
            f"  Validation complete  {total_working:,} working of {self.total:,} in {elapsed:.1f}s\n"
        )
        sys.stderr.flush()


class RichTUIDashboard:
    def __init__(self, total: int, label: str, threads: int, sources_total: int = 0) -> None:
        self.total = total
        self.label = label
        self.threads = threads
        self.sources_total = sources_total
        self._started_at = time.time()
        self._checked = 0
        self._working = 0
        self._samples: list[tuple[float, int, int]] = []
        self._events: deque[tuple[str, str, str]] = deque(maxlen=6)
        self._frame = 0

    def set_phase(self, phase: str) -> None:
        self._events.append(("phase", phase, time.strftime("%H:%M:%S")))

    def record_event(self, kind: str, msg: str) -> None:
        self._events.append((kind, msg, time.strftime("%H:%M:%S")))

    def update(self, checked: int, working: int) -> None:
        self._checked = checked
        self._working = working
        self._samples.append((time.time(), checked, working))
        if len(self._samples) > 120:
            self._samples = self._samples[-120:]

    def _spark_values(self) -> list[float]:
        rates: list[float] = []
        window = self._samples[-40:]
        for index in range(1, len(window)):
            _, c0, w0 = window[index - 1]
            _, c1, w1 = window[index]
            dc = c1 - c0
            rates.append(((w1 - w0) / dc * 100.0) if dc > 0 else 0.0)
        return rates

    def render(self) -> Layout:
        pct = (self._checked / self.total * 100) if self.total else 0.0
        elapsed = max(time.time() - self._started_at, 1e-6)
        cpm = self._checked / elapsed * 60.0
        hit = (self._working / self._checked * 100) if self._checked else 0.0

        layout = Layout()
        layout.split_column(
            Layout(name="header", size=3),
            Layout(name="body"),
            Layout(name="footer", size=5),
        )
        layout["body"].split_row(Layout(name="left", ratio=2), Layout(name="right"))

        header = Text()
        header.append("  ZYRE", style=f"bold {GREEN}")
        header.append("  validating  ", style=MUTED)
        header.append(self.label, style=WHITE)
        header.append(f"  {cpm:,.0f}/min", style=theme.AMBER)
        layout["header"].update(Panel(header, box=theme.ROUNDED, border_style=GREEN))

        left = Text()
        left.append_text(theme.bar(pct, width=44))
        left.append("\n\n")
        left.append(f"  {self._checked:,}", style=f"bold {WHITE}")
        left.append(f" / {self.total:,} checked\n\n", style=MUTED)
        left.append("  working ", style=MUTED)
        left.append(f"{self._working:,}\n", style=f"bold {GREEN}")
        left.append("  hit rate ", style=MUTED)
        left.append(f"{hit:.1f}%\n\n", style=CYAN)
        left.append_text(theme.sparkline(self._spark_values(), width=44))
        layout["left"].update(Panel(left, box=theme.ROUNDED, border_style=theme.BORDER, title="Check"))

        stats = Table.grid(padding=(0, 2))
        stats.add_column(style=MUTED)
        stats.add_column(justify="right", style=f"bold {WHITE}")
        stats.add_row("working", f"{self._working:,}")
        stats.add_row("hit rate", f"{hit:.1f}%")
        stats.add_row("progress", f"{pct:.1f}%")
        stats.add_row("elapsed", f"{elapsed:,.0f}s")
        layout["right"].update(
            Panel(stats, box=theme.ROUNDED, border_style=theme.BORDER, title="Stats")
        )

        events = []
        for kind, msg, ts in list(self._events)[-4:]:
            color = GREEN if kind == "ok" else theme.RED if kind == "fail" else CYAN
            events.append(f"  [{color}]{ts}[/{color}]  {msg}")
        layout["footer"].update(
            Panel(
                Text.from_markup(chr(10).join(events) or "  waiting"),
                box=theme.ROUNDED,
                border_style=theme.BORDER,
                title="Events",
            )
        )
        return layout


class RichTuiRunner:
    def __init__(self, total: int, label: str, threads: int, sources_total: int = 0) -> None:
        self.dashboard = RichTUIDashboard(total, label, threads, sources_total)

    async def drive(self, check_coro) -> list:
        task = asyncio.create_task(check_coro)
        with Live(self.dashboard.render(), console=console, refresh_per_second=8) as live:
            while not task.done():
                await asyncio.sleep(0.1)
                live.update(self.dashboard.render())
            results = list(await task)
            live.update(self.dashboard.render())
        return results


def banner() -> Panel:
    return theme.banner()


def summary_table(title: str, headers: list[str], rows: list[list[str]]) -> Table:
    return theme.table(title, headers, rows)
