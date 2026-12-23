"""Command-line interface and pipeline orchestrator.

Two workflows are supported:

    - ``scrape``: pull proxies from configured sources and write them raw to
      disk (no validation). Useful as a fast first pass.
    - ``check``: validate a previously scraped file (or any file of proxy
      addresses in ``ip:port`` format) and write the working subset.
    - ``run``:   full pipeline - scrape + validate (default).
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from collections.abc import Sequence
from pathlib import Path

from . import __version__
from .checker import CheckResult, check_all, enrich_results, prefilter
from .config import FORMATS, Config, ConfigError, validate_number
from .filter import filter_targets, targets_by_names
from .output import write_all
from .parser import Proxy, parse
from .protocols import ALL_PROTOCOLS, Protocol
from .providers import (
    parse_provider_list,
    provider_stats,
    select_sources,
    unknown_providers,
)
from .run_writer import LiveWriter, RawWriter
from .scraper import scrape
from .sources import SourceHealthBook
from .theme import CYAN, GREEN, MUTED, RED
from .ui import (
    SimpleDashboard,
    SimpleProgress,
    banner,
    console,
    summary_table,
)
from .utils import raise_fd_limit_windows, run_async

# Quality presets - exposed as CLI choices for ``--preset``.

PRESETS = {
    "ultimate": dict(timeout=3.0, max_latency_ms=1500.0, retries=1, concurrency=800),
    "balanced": dict(timeout=6.0, max_latency_ms=3500.0, retries=2, concurrency=800),
    "recommended": dict(timeout=8.0, max_latency_ms=6000.0, retries=3, concurrency=800),
    "catch-all": dict(timeout=15.0, max_latency_ms=12000.0, retries=3, concurrency=600),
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
        "--protocol",
        "-p",
        action="append",
        choices=[p.value for p in ALL_PROTOCOLS],
        help="Protocol to scrape. Repeatable. Default: all.",
    )
    parser.add_argument("--preset", choices=[*PRESETS, "custom"], default="balanced")
    parser.add_argument("--timeout", type=float, help="Override preset timeout (seconds).")
    parser.add_argument("--max-latency", type=float, help="Override preset max latency (ms).")
    parser.add_argument("--retries", type=int, help="Override preset retries.")
    parser.add_argument("--concurrency", type=int, help="Override concurrency.")
    parser.add_argument(
        "--output-format",
        "-f",
        action="append",
        choices=FORMATS,
        help="Output format(s). Repeatable. Default: txt.",
    )
    parser.add_argument("--out-dir", type=Path, default=None, help="Directory to write outputs to.")
    parser.add_argument("--config", type=Path, default=None, help="Config file path.")
    parser.add_argument(
        "--non-interactive", action="store_true", help="Disable all prompts; use defaults / config."
    )
    parser.add_argument("--no-color", action="store_true", help="Disable Rich colors.")
    parser.add_argument(
        "--reset-health", action="store_true", help="Forget the source health ledger before scraping."
    )
    parser.add_argument(
        "--enrich", action="store_true", help="Force-enable anonymity + geo enrichment (overrides config)."
    )
    parser.add_argument(
        "--providers",
        help="Only scrape these providers (comma separated, supports * wildcards). 'all' = every provider.",
    )
    parser.add_argument(
        "--list-providers",
        action="store_true",
        help="Show provider names, source counts and last-known proxy counts, then exit.",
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


_PRESET_KEYS = (
    ("timeout", "timeout"),
    ("max_latency", "max_latency_ms"),
    ("retries", "retries"),
    ("concurrency", "concurrency"),
)


def _apply_preset(args: argparse.Namespace, cfg: Config | None = None) -> dict:
    preset = PRESETS.get(args.preset) or PRESETS["balanced"]
    out: dict = {}
    for arg_name, preset_key in _PRESET_KEYS:
        cli_value = getattr(args, arg_name, None)
        if cli_value is not None:
            out[preset_key] = cli_value
        elif cfg is not None and cfg.has_explicit("checker", preset_key):
            out[preset_key] = getattr(cfg.checker, preset_key)
        else:
            out[preset_key] = preset[preset_key]
    for key, value in out.items():
        validate_number(key, value)
    return out


def _select_protocols(args: argparse.Namespace) -> list[Protocol]:
    raw = args.protocol or [p.value for p in ALL_PROTOCOLS]
    return [Protocol.parse(p) for p in raw]


# Pipeline phases.


def _scrape_status_line(total_sources: int, protocols) -> str:
    """Build the scrape-start status line with correct singular/plural."""
    proto_word = "protocol" if len(protocols) == 1 else "protocols"
    src_word = "source" if total_sources == 1 else "sources"
    return f"Downloading from {total_sources} {src_word} ({len(protocols)} {proto_word})"


async def _do_scrape(
    protocols: list[Protocol],
    config: Config,
    *,
    reset_health: bool = False,
    providers: list[str] | None = None,
    on_source=None,
) -> dict[Protocol, set[Proxy]]:
    sources = select_sources(protocols, selected=providers)
    total_sources = len(sources)
    console.print(f"  [bold]{_scrape_status_line(total_sources, protocols)}[/bold]")

    progress = SimpleProgress("Scraping", total_sources)
    progress.start()

    health = SourceHealthBook(auto_load=True)
    if reset_health:
        health.clear()

    def on_progress(done: int, total: int, found: int) -> None:
        progress.update(done, extra=f"{found:,} proxies")

    scraped = await scrape(
        sources,
        concurrency=config.scraper.concurrency,
        timeout=config.scraper.timeout,
        health=health,
        progress_cb=on_progress,
        on_source=on_source,
    )
    health.save()

    out: dict[Protocol, set[Proxy]] = {p: set() for p in protocols}
    for proto, items in scraped.items():
        out.setdefault(proto, set()).update(items)

    unique_total = sum(len(v) for v in out.values())
    progress.finish(
        f"Got {unique_total:,} unique proxies from {total_sources} "
        f"{'source' if total_sources == 1 else 'sources'}"
    )
    return out


async def _do_check(
    scraped: dict[Protocol, set[Proxy]],
    preset_args: dict,
    *,
    show_dashboard: bool = True,
    on_result=None,
) -> list[CheckResult]:
    timeout = preset_args["timeout"]
    max_latency_ms = preset_args["max_latency_ms"]
    retries = preset_args["retries"]
    concurrency = preset_args["concurrency"]

    flat: list[tuple[Proxy, Protocol]] = [(p, proto) for proto in sorted(scraped) for p in scraped[proto]]
    if not flat:
        return []

    label = ", ".join(sorted(p.value for p in scraped))
    if preset_args.get("prefilter", True):
        total_in = len(flat)
        pre = SimpleProgress("Checking which ports are open", total_in, color=CYAN)
        pre.start()

        def on_prefilter(done: int, _total: int, alive: int) -> None:
            pre.update(done, extra=f"{alive:,} reachable")

        scraped = await prefilter(scraped, concurrency=3000, timeout=0.7, progress_cb=on_prefilter)
        pre.finish(f"{sum(len(v) for v in scraped.values()):,} of {total_in:,} proxies have an open port")
        flat = [(p, proto) for proto in sorted(scraped) for p in scraped[proto]]
        if not flat:
            return []

    if not show_dashboard:

        def _on_update(done: int, total: int) -> None:
            if done % 250 == 0 or done == total:
                console.print(f"  checked {done:,} / {total:,}", style=MUTED)

        headless_results = await check_all(
            scraped,
            concurrency=concurrency,
            timeout=timeout,
            retries=retries,
            progress_cb=_on_update,
            on_result=on_result,
        )
        return _ok_within_latency(headless_results, max_latency_ms)

    import sys as _sys

    use_tui = _sys.stderr.isatty() and show_dashboard
    if use_tui:
        from .ui import RichTuiRunner

        runner = RichTuiRunner(
            total=len(flat),
            label=label,
            threads=concurrency,
            sources_total=sum(len(v) for v in scraped.values()),
        )
        runner.dashboard.set_phase("validating")
        live = {"checked": 0, "ok": 0}

        async def check_with_events():
            def on_ok(result: CheckResult) -> None:
                live["checked"] += 1
                if result.ok and result.latency_ms <= max_latency_ms:
                    live["ok"] += 1
                if on_result is not None:
                    on_result(result)

            def on_update(done: int, _total: int) -> None:
                runner.dashboard.update(checked=done, working=live["ok"])

            out = await check_all(
                scraped,
                concurrency=concurrency,
                timeout=timeout,
                retries=retries,
                progress_cb=on_update,
                on_result=on_ok,
            )
            tui_results = _ok_within_latency(out, max_latency_ms)
            runner.dashboard.update(
                checked=len(out),
                working=len(tui_results),
            )
            runner.dashboard.record_event("ok", f"validation complete ({len(tui_results)} working)")
            return tui_results

        return await runner.drive(check_with_events())

    dashboard = SimpleDashboard(
        total=len(flat),
        label=label,
        threads=concurrency,
    )
    dashboard.start()

    results: list[CheckResult] = []
    live = {"checked": 0, "ok": 0}

    async def run_check() -> list[CheckResult]:
        nonlocal results

        def on_ok(result: CheckResult) -> None:
            live["checked"] += 1
            if result.ok and result.latency_ms <= max_latency_ms:
                live["ok"] += 1
            if on_result is not None:
                on_result(result)

        out = await check_all(
            scraped,
            concurrency=concurrency,
            timeout=timeout,
            retries=retries,
            on_result=on_ok,
        )
        results = out
        return out

    task = asyncio.create_task(run_check())

    while not task.done():
        dashboard.update(checked=live["checked"], working=live["ok"])
        await asyncio.sleep(0.1)
    results = await task
    filtered = _ok_within_latency(results, max_latency_ms)
    dashboard.update(checked=len(results), working=len(filtered))
    dashboard.finish(total_working=len(filtered))
    return filtered


def _ok_within_latency(results: list[CheckResult], max_latency_ms: float) -> list[CheckResult]:
    return [r for r in results if r.ok and r.latency_ms <= max_latency_ms]


# File mode - validate a previously scraped file.


def _parse_input_file(path: Path, types: list[Protocol]) -> dict[Protocol, set[Proxy]]:
    """Parse a proxy file, honouring a protocol prefix or scheme when present."""
    text = path.read_text(encoding="utf-8", errors="ignore")
    out: dict[Protocol, set[Proxy]] = {proto: set() for proto in types}
    matched_any = False
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        proto = None
        for candidate in types:
            for scheme in (candidate.value, "socks5h", "https", "socks4a"):
                prefix = f"{scheme}://"
                if line.startswith(prefix):
                    proto = candidate
                    line = line[len(prefix) :]
                    break
            if proto is not None:
                break
        parsed = parse(line, expected=proto)
        if not parsed:
            continue
        matched_any = True
        bucket = proto if proto is not None else types[0]
        out[bucket].update(parsed)
    if not matched_any:
        console.print(f"[red]No proxies in {path}.[/red]")
        return {}
    return {k: v for k, v in out.items() if v}


# Command implementations.


async def cmd_scrape(args: argparse.Namespace) -> int:
    cfg = Config.load(args.config)
    protocols = _select_protocols(args)
    providers = _providers_from(args, cfg)
    formats, out_dir = _output_settings(args, cfg)
    with RawWriter(out_dir) as raw:
        console.print(f"  live output: {raw.dir}")
        out = await _do_scrape(
            protocols,
            cfg,
            reset_health=getattr(args, "reset_health", False),
            providers=providers,
            on_source=raw.add,
        )
    total = sum(len(v) for v in out.values())
    if total == 0:
        console.print("[red]Nothing was scraped, stopping.[/red]")
        return 1
    written = write_all(
        (CheckResult(proxy=p, protocol=proto, ok=True) for proto, items in out.items() for p in items),
        formats=formats,
        out_dir=raw.dir,
    )
    console.print()
    if written:
        console.print(f"  [bold {GREEN}]Saved:[/] " + ", ".join(str(p) for p in written))
    return 0


async def cmd_check(args: argparse.Namespace) -> int:
    if not args.input_file or not args.input_file.is_file():
        console.print(f"[red]Input file not found: {args.input_file}[/red]")
        return 1
    cfg = Config.load(args.config)
    protocols = _select_protocols(args)
    preset = _apply_preset(args, cfg)

    scraped = _parse_input_file(args.input_file, protocols)
    if not scraped:
        return 1

    formats, out_dir = _output_settings(args, cfg)
    with LiveWriter(out_dir, formats) as writer:
        console.print(f"  live output: {writer.dir}")
        results = await _do_check(
            scraped, preset, show_dashboard=not args.non_interactive, on_result=writer.add
        )
        results = await _maybe_enrich(results, cfg, args)

        filter_targets = _filter_settings(args, cfg)
        if filter_targets is not None:
            results = await _apply_target_filter(results, filter_targets, timeout=cfg.filter.timeout)

        written = write_all(results, formats=formats, out_dir=writer.dir)
    _print_summary(results, written)
    return 0


async def cmd_run(args: argparse.Namespace) -> int:
    cfg = Config.load(args.config)
    protocols = _select_protocols(args)
    preset = _apply_preset(args, cfg)

    providers = _providers_from(args, cfg)
    scraped = await _do_scrape(
        protocols,
        cfg,
        reset_health=getattr(args, "reset_health", False),
        providers=providers,
    )
    total = sum(len(v) for v in scraped.values())
    if total == 0:
        console.print("[red]Nothing was scraped, stopping.[/red]")
        return 1

    scrape_summary = summary_table(
        "Scrape Results",
        ["Protocol", "Unique Proxies"],
        [[proto.label, f"{len(scraped.get(proto, [])):,}"] for proto in protocols]
        + [["[bold]TOTAL[/bold]", f"[bold {GREEN}]{total:,}[/]"]],
    )
    console.print(scrape_summary)
    console.print()

    formats, out_dir = _output_settings(args, cfg)
    with LiveWriter(out_dir, formats) as writer:
        console.print(f"  live output: {writer.dir}")
        results = await _do_check(
            scraped, preset, show_dashboard=not args.non_interactive, on_result=writer.add
        )
        results = await _maybe_enrich(results, cfg, args)

        filter_targets = _filter_settings(args, cfg)
        if filter_targets is not None:
            results = await _apply_target_filter(results, filter_targets, timeout=cfg.filter.timeout)

        written = write_all(results, formats=formats, out_dir=writer.dir)
    _print_summary(results, written)
    return 0


def _providers_from(args: argparse.Namespace, cfg: Config) -> list[str] | None:
    raw = getattr(args, "providers", None)
    if isinstance(raw, list):
        selected: list[str] | None = [str(item) for item in raw] or None
    else:
        selected = parse_provider_list(raw)
    if selected is None and cfg.sources.providers:
        selected = list(cfg.sources.providers)
    if selected:
        bad = unknown_providers(selected)
        if bad:
            console.print(f"[yellow]I don't know these providers: {', '.join(bad)}[/yellow]")
    return selected


def print_providers(protocols: list[Protocol] | None = None, selected: list[str] | None = None) -> int:
    from . import theme

    stats = provider_stats(protocols=list(protocols) if protocols else None)
    if not stats:
        console.print("[yellow]No providers for that protocol choice.[/yellow]")
        return 1
    if selected:
        bad = unknown_providers(selected)
        if bad:
            console.print(f"[yellow]I don't know these providers: {', '.join(bad)}[/yellow]")
    wanted = {n.lower() for n in selected} if selected else None
    chosen = {i for i, stat in enumerate(stats) if wanted and stat.name.lower() in wanted} if wanted else None
    console.print(theme.provider_table(stats, selected=chosen))
    total_sources = sum(len(stat.sources) for i, stat in enumerate(stats) if chosen is None or i in chosen)
    total_est = sum(stat.estimated for i, stat in enumerate(stats) if chosen is None or i in chosen)
    known = any(stat.estimated_known for i, stat in enumerate(stats) if chosen is None or i in chosen)
    estimate = f"{total_est:,} historical rows (unverified)" if known else "No history yet."
    console.print()
    console.print(
        f"  {total_sources} catalog entries. {estimate}",
        style=theme.AMBER,
    )
    return 0


async def _maybe_enrich(
    results: list[CheckResult], cfg: Config, args: argparse.Namespace
) -> list[CheckResult]:
    enrich = bool(getattr(args, "enrich", False))
    interactive = hasattr(args, "filter_targets")
    anonymity = enrich or (not interactive and cfg.enrichment.anonymity)
    geo = enrich or (not interactive and cfg.enrichment.geo)
    if not (anonymity or geo):
        return results
    return await enrich_results(results, anonymity=anonymity, geo=geo)


def _output_settings(args: argparse.Namespace, cfg: Config) -> tuple[list[str], Path]:
    formats = args.output_format or cfg.output.formats or ["txt"]
    out_dir = args.out_dir if args.out_dir is not None else Path(cfg.output.out_dir)
    return formats, out_dir


def _filter_settings(args: argparse.Namespace, cfg: Config) -> list[str] | None:
    wizard_targets = getattr(args, "filter_targets", None)
    if wizard_targets is not None:
        return list(wizard_targets) or None
    if cfg.filter.enabled and cfg.filter.targets:
        return list(cfg.filter.targets)
    return None


async def _apply_target_filter(
    results: list[CheckResult], target_names: list[str], *, timeout: float
) -> list[CheckResult]:
    sites = targets_by_names(target_names)
    if not sites:
        return results
    site_word = "site" if len(sites) == 1 else "sites"
    console.print(f"  [bold]Testing against {len(sites)} {site_word}.[/bold]")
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
    progress.finish(f"{len(passing):,} of {len(pool):,} proxies survived all {len(sites)} {site_word}")

    return [r for r in results if not r.ok or (r.proxy, r.protocol) in passing]


def _print_summary(results: list[CheckResult], written: list[Path]) -> None:
    ok = [r for r in results if r.ok]
    console.print()
    if ok:
        rows = []
        for proto in sorted({r.protocol for r in ok}):
            count = sum(1 for r in ok if r.protocol == proto)
            rows.append([proto.label, f"{count:,}"])
        rows.append(["[bold]TOTAL[/bold]", f"[bold {GREEN}]{len(ok):,}[/]"])
        console.print(summary_table("Working Proxies Summary", ["Protocol", "Working"], rows))
    if written:
        console.print(f"\n  [bold {GREEN}]Saved:[/] " + ", ".join(str(p) for p in written))
    if not ok:
        console.print("[yellow]No working proxies.[/yellow]")


# Entry point.


def main(argv: Sequence[str] | None = None) -> int:
    try:
        return _dispatch(argv)
    except (KeyboardInterrupt, EOFError):
        console.print("Stopped.", style=RED)
        return 130
    except ConfigError as exc:
        console.print(f"Settings error: {exc}", markup=False, style=RED)
        return 2
    except OSError as exc:
        console.print(f"Operation failed: {exc.strerror or 'I/O error'}", markup=False, style=RED)
        return 1


def _dispatch(argv: Sequence[str] | None) -> int:
    raise_fd_limit_windows()
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.no_color:
        console.no_color = True
        console._color_system = None

    if getattr(args, "list_providers", False):
        return print_providers(
            protocols=_select_protocols(args),
            selected=parse_provider_list(getattr(args, "providers", None)),
        )

    cmd = _resolve_command(args)

    raw_argv = argv if argv is not None else sys.argv[1:]
    flags_given = any(a.startswith("-") and a != "--no-color" for a in raw_argv)
    interactive_ok = not args.non_interactive and not flags_given and cmd != "check"

    if interactive_ok:
        from .wizard import run_wizard, wizard_to_namespace

        plan = run_wizard(console, default_out_dir=args.out_dir)
        if plan.get("__quit__"):
            console.print(f"[{MUTED}]Bye.[/{MUTED}]")
            return 0
        # Overlay wizard choices onto the parsed args.
        args = wizard_to_namespace(plan)
        cmd = plan["action"]
        args.timeout = plan["preset_values"]["timeout"]
        args.max_latency = plan["preset_values"]["max_latency_ms"]
        args.retries = plan["preset_values"]["retries"]
    else:
        console.print()
        console.print(banner())
        console.print()

    if cmd == "scrape":
        return run_async(cmd_scrape(args))
    if cmd == "check":
        return run_async(cmd_check(args))
    return run_async(cmd_run(args))


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
