"""Command-line interface and pipeline orchestrator.

Two workflows are supported:

    - ``scrape``: pull proxies from configured sources and write them raw to
      disk (no validation). Useful as a fast first pass.
    - ``check``: validate a previously scraped file (or any file of proxy
      addresses in ``ip:port`` format) and write the working subset.
    - ``run``:   full pipeline — scrape + validate (default).
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import sys
from collections.abc import Sequence
from pathlib import Path

import aiohttp

from . import __version__
from .checker import CheckResult, check_all, enrich_results
from .config import Config
from .filter import filter_targets, targets_by_names
from .output import write_all, write_scraped
from .parser import Proxy, parse, parse_by_protocol
from .protocols import ALL_PROTOCOLS, Protocol
from .sources import SourceHealthBook, sources_by_protocol
from .ui import (
    GREEN,
    MUTED,
    RED,
    SimpleDashboard,
    SimpleProgress,
    banner,
    console,
    summary_table,
)
from .utils import raise_fd_limit

# ---------------------------------------------------------------------------
# Quality presets — exposed as CLI choices for ``--preset``.
# ---------------------------------------------------------------------------

PRESETS = {
    # speed-first: 1 sample, high concurrency (wizard "FAST")
    "fast": dict(
        timeout=2.0,
        max_latency_ms=2000.0,
        retries=1,
        concurrency=800,
        fast=True,
        tcp_prefilter=True,
    ),
    # strict latency / fewer retries
    "ultimate": dict(
        timeout=2.5,
        max_latency_ms=1200.0,
        retries=1,
        concurrency=600,
        fast=False,
        tcp_prefilter=True,
    ),
    # default trade-off
    "balanced": dict(
        timeout=5.0,
        max_latency_ms=3000.0,
        retries=2,
        concurrency=400,
        fast=False,
        tcp_prefilter=True,
    ),
    "recommended": dict(
        timeout=7.0,
        max_latency_ms=5000.0,
        retries=2,
        concurrency=300,
        fast=False,
        tcp_prefilter=True,
    ),
    "catch-all": dict(
        timeout=12.0,
        max_latency_ms=10000.0,
        retries=3,
        concurrency=200,
        fast=False,
        tcp_prefilter=True,
    ),
}


def build_parser() -> argparse.ArgumentParser:
    """Build the CLI parser.

    Single parser, no subcommands. The pipeline mode is inferred:

        * ``python main.py``                       -> run   (scrape + validate)
        * ``python main.py --scrape``              -> scrape (raw, no validation)
        * ``python main.py proxies.txt``           -> check (validate the file)
        * ``python main.py --scrape proxies.txt``  -> error (modes are exclusive)
    """
    parser = argparse.ArgumentParser(
        prog="zyre-proxy-scraper",
        description="Scrape and validate free public proxies across HTTP, SOCKS4, SOCKS5.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument(
        "--scrape",
        action="store_true",
        help="Scrape only (no validation). Without this flag, the default is 'run' (scrape+validate).",
    )
    parser.add_argument(
        "input_file",
        nargs="?",
        default=None,
        type=Path,
        help="(check mode) Path to a file containing proxies (one per line, ip:port format).",
    )
    parser.add_argument(
        "--protocol", "-p",
        action="append",
        choices=[p.value for p in ALL_PROTOCOLS],
        help="Protocol to scrape. Repeatable. Default: all.",
    )
    parser.add_argument("--preset", choices=list(PRESETS), default="recommended")
    parser.add_argument("--timeout", type=float, help="Override preset timeout (seconds).")
    parser.add_argument("--max-latency", type=float, help="Override preset max latency (ms).")
    parser.add_argument("--retries", type=int, help="Override preset retries.")
    parser.add_argument("--concurrency", type=int, help="Override concurrency.")
    parser.add_argument(
        "--output-format", "-f",
        action="append",
        choices=["txt", "txt-url", "json", "csv", "combined"],
        help="Output format(s). Repeatable. Default: txt.",
    )
    parser.add_argument("--out-dir", type=Path, default=Path("."), help="Directory to write outputs to.")
    parser.add_argument("--config", type=Path, default=Path("config.toml"), help="Config file path.")
    parser.add_argument("--non-interactive", action="store_true", help="Disable all prompts; use defaults / config.")
    parser.add_argument("--no-color", action="store_true", help="Disable Rich colors.")
    parser.add_argument("--extra-sources", action="store_true", help="Include HTML scraper sources (experimental).")
    parser.add_argument("--enrich", action="store_true", help="Force-enable anonymity + geo enrichment (overrides config).")
    parser.add_argument(
        "--proxy",
        default=None,
        help="Upstream proxy for fetching source lists "
        "(e.g. socks5://127.0.0.1:1080 or http://user:pass@host:8080). "
        "Also settable via config.toml [scraper] proxy=... or ZPS_SCRAPER_PROXY.",
    )
    parser.add_argument(
        "--fast",
        action="store_true",
        help="Fast check mode: 1 judge sample, no variance filter. Best for 100k+ lists.",
    )
    parser.add_argument(
        "--tcp-prefilter",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="TCP connect pre-filter before the full check (presets enable it).",
    )
    parser.add_argument(
        "--tcp-concurrency",
        type=int,
        default=2000,
        help="Concurrency for --tcp-prefilter (default 2000).",
    )
    return parser


def _resolve_command(args: argparse.Namespace) -> str:
    """Pick the pipeline mode from the parsed args."""
    if args.scrape and args.input_file is not None:
        raise SystemExit("error: --scrape and an input file are mutually exclusive")
    if args.scrape:
        return "scrape"
    if args.input_file is not None:
        return "check"
    return "run"


def _apply_preset(args: argparse.Namespace) -> dict:
    """Merge CLI overrides onto the chosen preset (including fast / tcp flags)."""
    if getattr(args, "preset", None) in PRESETS:
        preset = dict(PRESETS[args.preset])
    else:
        # wizard "custom" or unknown
        preset = {
            "timeout": 8.0,
            "max_latency_ms": 5000.0,
            "retries": 2,
            "concurrency": 300,
            "fast": False,
            "tcp_prefilter": True,
        }
        if args.timeout is not None:
            preset["timeout"] = args.timeout
        if args.max_latency is not None:
            preset["max_latency_ms"] = args.max_latency
        if args.retries is not None:
            preset["retries"] = args.retries
        if args.concurrency is not None:
            preset["concurrency"] = args.concurrency

    # CLI --fast forces on; otherwise take preset default
    fast = bool(preset.get("fast", False)) or bool(getattr(args, "fast", False))
    # tcp_prefilter: BooleanOptionalAction default True; preset can set
    tcp = preset.get("tcp_prefilter", True)
    if hasattr(args, "tcp_prefilter") and args.tcp_prefilter is not None:
        tcp = bool(args.tcp_prefilter)

    return {
        "timeout": args.timeout if args.timeout is not None else preset["timeout"],
        "max_latency_ms": args.max_latency if args.max_latency is not None else preset["max_latency_ms"],
        "retries": args.retries if args.retries is not None else preset["retries"],
        "concurrency": args.concurrency if args.concurrency is not None else preset["concurrency"],
        "fast": fast,
        "tcp_prefilter": tcp,
    }



def _select_protocols(args: argparse.Namespace) -> list[Protocol]:
    raw = args.protocol or [p.value for p in ALL_PROTOCOLS]
    return [Protocol.parse(p) for p in raw]


# ---------------------------------------------------------------------------
# Pipeline phases.
# ---------------------------------------------------------------------------

def _scrape_status_line(total_sources: int, protocols) -> str:
    """Build the scrape-start status line with correct singular/plural."""
    proto_word = "protocol" if len(protocols) == 1 else "protocols"
    src_word = "source" if total_sources == 1 else "sources"
    return f"Scraping {total_sources} {src_word} across {len(protocols)} {proto_word}."


async def _do_scrape(
    protocols: list[Protocol],
    config: Config,
    *,
    include_extra: bool,
) -> dict[Protocol, set[Proxy]]:
    by_proto = sources_by_protocol(protocols, include_extra=include_extra)
    total_sources = sum(len(v) for v in by_proto.values())
    console.print(f"  [bold]{_scrape_status_line(total_sources, protocols)}[/bold]")

    upstream = (config.scraper.proxy or "").strip()
    if upstream:
        console.print(f"  [dim]Upstream proxy: {upstream}[/dim]")

    progress = SimpleProgress("Scraping", total_sources)
    progress.start()

    sources = tuple(src for srcs in by_proto.values() for src in srcs)

    from .scraper import _pick_headers, build_session_kwargs
    from .sources import Source

    sem = asyncio.Semaphore(config.scraper.concurrency)
    out: dict[Protocol, set[Proxy]] = {p: set() for p in protocols}
    health = SourceHealthBook(auto_load=True)
    out_lock = asyncio.Lock()

    def _unique_count() -> int:
        return sum(len(v) for v in out.values())

    connector, session_kwargs = build_session_kwargs(
        concurrency=config.scraper.concurrency * 2,
        proxy=upstream or None,
    )

    async with aiohttp.ClientSession(connector=connector, **session_kwargs) as session:
        async def run(source: Source) -> None:
            async with sem:
                if health.is_stale(source):
                    progress.update(progress._done + 1, extra=f"{_unique_count():,} unique")
                    return
                try:
                    async with session.get(
                        source.url,
                        headers=_pick_headers(source),
                        timeout=aiohttp.ClientTimeout(total=config.scraper.timeout),
                    ) as resp:
                        if resp.status == 200:
                            text = await resp.text(errors="ignore")
                            parsed_by_protocol = parse_by_protocol(
                                text,
                                default_protocol=source.protocol,
                                source_url=source.url,
                            )
                            accepted = {
                                protocol: proxies
                                for protocol, proxies in parsed_by_protocol.items()
                                if protocol in out and proxies
                            }
                            parsed_count = sum(len(proxies) for proxies in accepted.values())
                            if parsed_count:
                                async with out_lock:
                                    for protocol, proxies in accepted.items():
                                        out[protocol].update(proxies)
                                health.record_success(source, count=parsed_count)
                            else:
                                health.record_failure(source)
                        else:
                            health.record_failure(source)
                except (asyncio.TimeoutError, aiohttp.ClientError, Exception):
                    health.record_failure(source)
                finally:
                    # Always show de-duplicated unique count (not sum of source hits).
                    progress.update(progress._done + 1, extra=f"{_unique_count():,} unique")

        await asyncio.gather(*(run(s) for s in sources))

    unique_total = _unique_count()
    progress.finish(
        f"Scraped {unique_total:,} unique proxies from {total_sources} "
        f"{'source' if total_sources == 1 else 'sources'}"
    )
    # Per-protocol breakdown (unique within each bucket — same ip:port may
    # appear in more than one protocol if different sources claimed it).
    parts = []
    for proto in sorted(out.keys(), key=lambda p: p.value):
        parts.append(f"{proto.value}={len(out[proto]):,}")
    if parts:
        console.print(f"  [dim]by protocol: {'  '.join(parts)}[/dim]")
        # Cross-bucket overlap (same ip:port labeled under 2+ protocols)
        from collections import Counter
        addr_hits: Counter[tuple[str, int]] = Counter()
        for _proto, proxies in out.items():
            for p in proxies:
                addr_hits[(p.ip, p.port)] += 1
        multi = sum(1 for n in addr_hits.values() if n > 1)
        if multi:
            console.print(
                f"  [dim]cross-protocol overlap: {multi:,} addresses appear "
                f"in more than one protocol bucket[/dim]"
            )
    health.save()
    return out


async def _do_check(
    scraped: dict[Protocol, set[Proxy]],
    preset_args: dict,
    *,
    show_dashboard: bool = True,
    fast: bool = False,
    tcp_prefilter_enabled: bool = False,
    tcp_concurrency: int = 2000,
) -> list[CheckResult]:
    timeout = preset_args["timeout"]
    max_latency_ms = preset_args["max_latency_ms"]
    retries = preset_args["retries"]
    concurrency = preset_args["concurrency"]

    flat: list[tuple[Proxy, Protocol]] = [
        (p, proto) for proto in sorted(scraped) for p in scraped[proto]
    ]
    if not flat:
        return []

    label = ", ".join(sorted(p.value for p in scraped))
    if fast or tcp_prefilter_enabled:
        bits = []
        if tcp_prefilter_enabled:
            bits.append(f"tcp-prefilter×{tcp_concurrency}")
        if fast:
            bits.append("fast-1-sample")
        console.print(f"  [dim]Check mode: {', '.join(bits)}[/dim]")

    check_kwargs = dict(
        concurrency=concurrency,
        timeout=timeout,
        retries=retries,
        fast=fast,
        tcp_prefilter_enabled=tcp_prefilter_enabled,
        tcp_concurrency=tcp_concurrency,
        max_latency_ms=max_latency_ms,
    )

    if not show_dashboard:
        # Headless mode for CI / scripts.
        def _on_update(done: int, total: int) -> None:
            if done % 250 == 0 or done == total:
                console.print(f"  checked {done:,} / {total:,}", style=MUTED)
        return await check_all(
            scraped,
            progress_cb=_on_update,
            **check_kwargs,
        )

    working = 0
    checked = 0

    def on_result(result: CheckResult) -> None:
        nonlocal working
        working += result.ok

    if sys.stderr.isatty():
        from .ui import RichTuiRunner

        runner = RichTuiRunner(
            total=len(flat),
            label=label,
            threads=concurrency,
            sources_total=sum(len(v) for v in scraped.values()),
        )
        runner.dashboard.set_phase("validating")

        def on_tui_progress(done: int, _total: int) -> None:
            runner.dashboard.update(checked=done, working=working)

        async def check_with_events() -> list[CheckResult]:
            results = await check_all(
                scraped, progress_cb=on_tui_progress, result_cb=on_result, **check_kwargs
            )
            runner.dashboard.record_event("ok", f"validation complete ({working} working)")
            return results

        return await runner.drive(check_with_events())

    # Plain-ASCII path (CI / piped / non-TTY capture)
    dashboard = SimpleDashboard(total=len(flat), label=label, threads=concurrency)
    dashboard.start()

    def on_progress(done: int, _total: int) -> None:
        nonlocal checked
        checked = done
        dashboard.update(checked=checked, working=working)

    results = await check_all(scraped, progress_cb=on_progress, result_cb=on_result, **check_kwargs)
    dashboard.finish(total_working=working)
    return results


# ---------------------------------------------------------------------------
# File mode — validate a previously scraped file.
# ---------------------------------------------------------------------------

def _parse_input_file(path: Path, types: list[Protocol]) -> dict[Protocol, set[Proxy]]:
    """Parse a proxy file without re-labelling known protocol-specific files.

    Files emitted by this application use names such as ``working_socks5_*``
    and ``scraped_http_*``. Their plain ``ip:port`` rows inherit that protocol
    even when the wizard's default selection is all protocols. For arbitrary
    user files, explicit URL/JSON protocol tags are preserved; untagged rows
    retain the legacy behavior of being assigned to the selected protocols.
    """
    try:
        text = path.read_text(encoding="utf-8", errors="ignore")
    except OSError as exc:
        console.print(f"[red]Cannot read {path}: {exc}[/red]")
        return {}

    if not text.strip():
        console.print(f"[red]No proxies found in {path}.[/red]")
        return {}

    # Only infer the protocol from our own stable output filename convention.
    inferred: Protocol | None = None
    parts = path.stem.lower().split("_")
    if len(parts) >= 2 and parts[0] in {"working", "scraped"}:
        with contextlib.suppress(ValueError):
            inferred = Protocol.parse(parts[1])

    if inferred is not None:
        parsed = parse_by_protocol(text, default_protocol=inferred)
        out = {p: proxies for p, proxies in parsed.items() if p in types and proxies}
    else:
        # Explicit schemes / JSON metadata are authoritative. Bare rows in an
        # arbitrary file do not carry a protocol, so preserve the previous
        # behavior and assign only those untagged candidates to selected types.
        tagged = parse_by_protocol(text)
        explicitly_tagged = set().union(*tagged.values()) if tagged else set()
        untagged = parse(text) - explicitly_tagged
        out = {p: set(tagged.get(p, set())) for p in types if tagged.get(p)}
        if untagged:
            for proto in types:
                out.setdefault(proto, set()).update(untagged)

    if not any(out.values()):
        console.print(f"[red]No proxies for selected protocol(s) found in {path}.[/red]")
        return {}
    return out


# ---------------------------------------------------------------------------
# Command implementations.
# ---------------------------------------------------------------------------

def _apply_cli_overrides(cfg: Config, args: argparse.Namespace) -> None:
    """Merge CLI flags that affect config into the loaded Config object."""
    if getattr(args, "proxy", None):
        cfg.scraper.proxy = args.proxy.strip()


async def cmd_scrape(args: argparse.Namespace) -> int:
    cfg = Config.load(args.config)
    _apply_cli_overrides(cfg, args)
    protocols = _select_protocols(args)
    out = await _do_scrape(protocols, cfg, include_extra=args.extra_sources)
    total = sum(len(v) for v in out.values())
    if total == 0:
        console.print("[red]No proxies scraped. Exiting.[/red]")
        return 1
    formats = args.output_format or ["txt"]
    written = write_scraped(out, formats=formats, out_dir=args.out_dir)
    console.print()
    if written:
        console.print(f"  [bold {GREEN}]Saved:[/] " + ", ".join(str(p) for p in written))
    return 0


def _check_flags(args: argparse.Namespace, preset: dict | None = None) -> dict:
    """Flags for _do_check from merged preset + CLI."""
    preset = preset or {}
    fast = bool(preset.get("fast", False)) or bool(getattr(args, "fast", False))
    tcp = preset.get("tcp_prefilter", True)
    if hasattr(args, "tcp_prefilter") and args.tcp_prefilter is not None:
        tcp = bool(args.tcp_prefilter)
    return dict(
        fast=fast,
        tcp_prefilter_enabled=bool(tcp),
        tcp_concurrency=int(getattr(args, "tcp_concurrency", 3000) or 3000),
    )


async def _enrich(
    results: list[CheckResult], cfg: Config, args: argparse.Namespace
) -> list[CheckResult]:
    force = getattr(args, "enrich", False)
    anonymity = force or cfg.enrichment.anonymity
    geo = force or cfg.enrichment.geo
    if not (anonymity or geo):
        return results
    return await enrich_results(results, anonymity=anonymity, geo=geo)


async def cmd_check(args: argparse.Namespace) -> int:
    if not args.input_file or not args.input_file.exists():
        console.print(f"[red]Input file not found: {args.input_file}[/red]")
        return 1
    cfg = Config.load(args.config)
    protocols = _select_protocols(args)
    preset = _apply_preset(args)
    cflags = _check_flags(args, preset)

    scraped = _parse_input_file(args.input_file, protocols)
    if not scraped:
        return 1

    results = await _do_check(
        scraped, preset, show_dashboard=not args.non_interactive, **cflags
    )
    results = await _enrich(results, cfg, args)

    formats = args.output_format or ["txt"]
    written = write_all(results, formats=formats, out_dir=args.out_dir)
    _print_summary(results, written)
    return 0


async def cmd_run(args: argparse.Namespace) -> int:
    cfg = Config.load(args.config)
    _apply_cli_overrides(cfg, args)
    protocols = _select_protocols(args)
    preset = _apply_preset(args)
    cflags = _check_flags(args, preset)

    scraped = await _do_scrape(protocols, cfg, include_extra=args.extra_sources)
    total = sum(len(v) for v in scraped.values())
    if total == 0:
        console.print("[red]No proxies scraped. Exiting.[/red]")
        return 1

    scrape_summary = summary_table(
        "Scrape Results",
        ["Protocol", "Unique Proxies"],
        [[proto.label, f"{len(scraped.get(proto, [])):,}"] for proto in protocols]
        + [["[bold]TOTAL[/bold]", f"[bold {GREEN}]{total:,}[/]"]],
    )
    console.print(scrape_summary)
    console.print()

    results = await _do_check(
        scraped, preset, show_dashboard=not args.non_interactive, **cflags
    )
    results = await _enrich(results, cfg, args)

    # Target filter: the wizard's choice wins over config.toml
    targets = getattr(args, "filter_targets", None)
    if targets is None:
        targets = cfg.filter.targets if cfg.filter.enabled else []
    if targets:
        results = await _apply_target_filter(results, targets, timeout=cfg.filter.timeout)

    formats = args.output_format or ["txt"]
    written = write_all(results, formats=formats, out_dir=args.out_dir)
    _print_summary(results, written)
    return 0


async def _apply_target_filter(
    results: list[CheckResult], target_names: list[str], *, timeout: float
) -> list[CheckResult]:
    sites = targets_by_names(target_names)
    if not sites:
        return results
    site_word = "site" if len(sites) == 1 else "sites"
    console.print(f"  [bold]Filtering against {len(sites)} target {site_word}.[/bold]")
    pool = [(r.proxy, r.protocol) for r in results if r.ok]
    total = len(pool) * len(sites)

    # Plain-ASCII progress so output stays clean in any terminal / log.
    progress = SimpleProgress("Filtering", total or 1, color=RED)
    progress.start()
    blocked = [0]

    def cb(done: int, _tot: int) -> None:
        progress.update(done, extra=f"{blocked[0]:,} blocked")

    passing = await filter_targets(pool, sites, concurrency=80, timeout=timeout, progress_cb=cb)
    blocked[0] = len(pool) - len(passing)
    progress.update(total, extra=f"{blocked[0]:,} blocked")
    progress.finish(
        f"{len(passing):,} of {len(pool):,} proxies survived all {len(sites)} {site_word}"
    )

    return [r for r in results if not r.ok or (r.proxy, r.protocol) in passing]


def _print_summary(results: list[CheckResult], written: list[Path]) -> None:
    ok = [r for r in results if r.ok]
    console.print()
    if ok:
        rows = []
        for proto in sorted({r.protocol for r in ok}):
            count = sum(1 for r in ok if r.protocol == proto)
            fname = f"working_{proto.label.lower()}_{date_str()}.txt"
            rows.append([proto.label, f"{count:,}", fname])
        rows.append(["[bold]TOTAL[/bold]", f"[bold {GREEN}]{len(ok):,}[/]", ""])
        console.print(summary_table("Working Proxies Summary", ["Protocol", "Working", "File"], rows))
    if written:
        console.print(f"\n  [bold {GREEN}]Saved:[/] " + ", ".join(str(p) for p in written))
    if not ok:
        console.print("[yellow]No working proxies found.[/yellow]")


def date_str() -> str:
    from datetime import date
    return date.today().isoformat()


# ---------------------------------------------------------------------------
# Entry point.
# ---------------------------------------------------------------------------


def _silence_proactor_noise(loop: asyncio.AbstractEventLoop) -> None:
    """Swallow Windows Proactor SSL/connection-reset callback noise.

    When dozens of HTTPS source fetches are cancelled or reset, asyncio on
    Windows logs ConnectionResetError inside _call_connection_lost. Harmless
    but floods the console; we filter only that pattern.
    """
    default_handler = loop.get_exception_handler()

    def handler(loop: asyncio.AbstractEventLoop, context: dict) -> None:
        exc = context.get("exception")
        if isinstance(exc, ConnectionResetError):
            return
        # SSL errors during connection teardown on Windows
        if isinstance(exc, OSError) and getattr(exc, "winerror", None) == 10054:
            return
        msg = context.get("message", "")
        if isinstance(msg, str) and "_call_connection_lost" in msg:
            return
        if default_handler is not None:
            default_handler(loop, context)
        else:
            loop.default_exception_handler(context)

    loop.set_exception_handler(handler)


def main(argv: Sequence[str] | None = None) -> int:
    raise_fd_limit()
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.no_color:
        console.no_color = True

    cmd = _resolve_command(args)

    # Interactive wizard when:
    #   * the user did not pass --non-interactive
    #   * AND we're not already mid-pipeline (no input_file given)
    interactive_ok = (
        not args.non_interactive
        and cmd != "check"  # check requires a file path
    )

    if interactive_ok:
        from .wizard import run_wizard, wizard_to_namespace

        plan = run_wizard(console, default_out_dir=args.out_dir)
        if plan.get("__quit__"):
            console.print(f"[{MUTED}]Goodbye.[/{MUTED}]")
            return 0
        # Overlay wizard choices onto the parsed args.
        upstream = args.proxy
        args = wizard_to_namespace(plan)
        args.proxy = upstream
        cmd = plan["action"]
        # Wizard already showed its own header — don't print the banner twice.
        args.timeout = plan["preset_values"]["timeout"]
        args.max_latency = plan["preset_values"]["max_latency_ms"]
        args.retries = plan["preset_values"]["retries"]
        args.enrich = False
    else:
        console.print()
        console.print(banner())
        console.print()

    async def _run() -> int:
        loop = asyncio.get_running_loop()
        _silence_proactor_noise(loop)
        if cmd == "scrape":
            return await cmd_scrape(args)
        if cmd == "check":
            return await cmd_check(args)
        return await cmd_run(args)

    try:
        rc = asyncio.run(_run())
    except KeyboardInterrupt:
        console.print("\n[red]Interrupted by user.[/red]")
        return 130
    return rc


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
