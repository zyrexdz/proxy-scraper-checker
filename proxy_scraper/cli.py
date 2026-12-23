from __future__ import annotations

import argparse
import asyncio
import contextlib
import sys
from collections.abc import Sequence
from pathlib import Path

from . import __version__
from .checker import CheckResult, check_all, enrich_results, prefilter
from .config import FORMATS, Config, ConfigError, validate_number
from .filter import filter_targets, targets_by_names
from .output import write_all, write_unverified
from .parser import Proxy, parse_file
from .protocols import ALL_PROTOCOLS, Protocol
from .providers import (
    parse_provider_list,
    provider_stats,
    select_sources,
    selection_mode,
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

PRESETS = {
    "ultimate": dict(timeout=3.0, max_latency_ms=1500.0, retries=1, concurrency=800),
    "balanced": dict(timeout=6.0, max_latency_ms=3500.0, retries=2, concurrency=800),
    "recommended": dict(timeout=8.0, max_latency_ms=6000.0, retries=3, concurrency=800),
    "catch-all": dict(timeout=15.0, max_latency_ms=12000.0, retries=3, concurrency=600),
}

_SCRAPE_ONLY = "scrape-only"


def build_parser() -> argparse.ArgumentParser:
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
    if getattr(args, "preset", None) == "custom":
        given = [name for name, _ in _PRESET_KEYS if getattr(args, name, None) is not None]
        if not given:
            raise ConfigError(
                "Preset 'custom' needs at least one of --timeout, --max-latency, --retries or --concurrency."
            )
    preset = PRESETS.get(getattr(args, "preset", "balanced")) or PRESETS["balanced"]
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


def _scrape_status_line(total_sources: int, protocols) -> str:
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
    if total_sources == 0:
        console.print("[yellow]No sources match that provider choice.[/yellow]")
        return {}

    progress = SimpleProgress("Scraping", total_sources)
    progress.start()

    health = SourceHealthBook(auto_load=True)
    for problem in health.problems:
        console.print(f"  [yellow]{problem}[/yellow]")
    if reset_health:
        health.clear()

    def on_progress(done: int, total: int, found: int) -> None:
        progress.update(done, extra=f"{found:,} new proxies")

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

    unique_total = len({(p.ip, p.port) for items in out.values() for p in items})
    progress.finish(
        f"Got {unique_total:,} unique addresses from {total_sources} "
        f"{'source' if total_sources == 1 else 'sources'}"
    )
    return out


def _accept(result: CheckResult, max_latency_ms: float) -> bool:
    return bool(result.ok) and result.latency_ms <= max_latency_ms


async def _do_check(
    scraped: dict[Protocol, set[Proxy]],
    preset_args: dict,
    *,
    show_dashboard: bool = True,
    publish=None,
) -> list[CheckResult]:
    timeout = preset_args["timeout"]
    max_latency_ms = preset_args["max_latency_ms"]
    retries = preset_args["retries"]
    concurrency = preset_args["concurrency"]

    total_in = sum(len(items) for items in scraped.values())
    if not total_in:
        return []

    label = ", ".join(sorted(p.value for p in scraped))
    if preset_args.get("prefilter", True):
        pre = SimpleProgress("Checking which ports are open", total_in, color=CYAN)
        pre.start()

        def on_prefilter(done: int, _total: int, alive: int) -> None:
            pre.update(done, extra=f"{alive:,} reachable")

        scraped = await prefilter(scraped, concurrency=3000, timeout=0.7, progress_cb=on_prefilter)
        remaining = sum(len(items) for items in scraped.values())
        pre.finish(f"{remaining:,} of {total_in:,} proxies have an open port")
        if not remaining:
            return []

    live = {"checked": 0, "accepted": 0}

    def on_result(result: CheckResult) -> None:
        live["checked"] += 1
        if _accept(result, max_latency_ms):
            live["accepted"] += 1
            if publish is not None:
                publish(result)

    if not show_dashboard:

        def on_update(done: int, total: int) -> None:
            if done % 250 == 0 or done == total:
                console.print(f"  checked {done:,} / {total:,}", style=MUTED)

        out = await check_all(
            scraped,
            concurrency=concurrency,
            timeout=timeout,
            retries=retries,
            progress_cb=on_update,
            on_result=on_result,
        )
        return [r for r in out if _accept(r, max_latency_ms)]

    if sys.stderr.isatty():
        from .ui import RichTuiRunner

        runner = RichTuiRunner(
            total=sum(len(items) for items in scraped.values()),
            label=label,
            threads=concurrency,
            sources_total=sum(len(items) for items in scraped.values()),
        )
        runner.dashboard.set_phase("validating")

        async def check_with_events() -> list[CheckResult]:
            def on_update(_done: int, _total: int) -> None:
                runner.dashboard.update(checked=live["checked"], working=live["accepted"])

            out = await check_all(
                scraped,
                concurrency=concurrency,
                timeout=timeout,
                retries=retries,
                progress_cb=on_update,
                on_result=on_result,
            )
            accepted = [r for r in out if _accept(r, max_latency_ms)]
            runner.dashboard.update(checked=len(out), working=len(accepted))
            runner.dashboard.record_event("ok", f"validation complete ({len(accepted)} working)")
            return accepted

        return await runner.drive(check_with_events())

    dashboard = SimpleDashboard(
        total=sum(len(items) for items in scraped.values()), label=label, threads=concurrency
    )
    dashboard.start()
    stop = asyncio.Event()

    async def periodic() -> None:
        while not stop.is_set():
            dashboard.update(checked=live["checked"], working=live["accepted"])
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(stop.wait(), timeout=0.2)

    ticker = asyncio.create_task(periodic())
    checked: list[CheckResult] = []
    try:
        checked = await check_all(
            scraped,
            concurrency=concurrency,
            timeout=timeout,
            retries=retries,
            on_result=on_result,
        )
    finally:
        stop.set()
        await ticker
        accepted = [r for r in checked if _accept(r, max_latency_ms)]
        dashboard.update(checked=live["checked"], working=live["accepted"])
        dashboard.finish(total_working=len(accepted))
    return [r for r in checked if _accept(r, max_latency_ms)]


def _ok_within_latency(results: list[CheckResult], max_latency_ms: float) -> list[CheckResult]:
    return [r for r in results if _accept(r, max_latency_ms)]


def _parse_input_file(path: Path, types: list[Protocol]) -> dict[Protocol, set[Proxy]]:
    try:
        if not path.is_file():
            console.print(f"[red]Input is not a readable file: {path}[/red]")
            return {}
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        console.print(f"[red]Cannot read {path}: {exc.strerror or exc}[/red]")
        return {}
    out = parse_file(text, types)
    if not out or not any(out.values()):
        console.print(f"[red]No usable proxies in {path}.[/red]")
        console.print(
            "  [yellow]Supported: ip:port, scheme://ip:port, ip:port:user:pass, and JSON with "
            "ip/port fields.[/yellow]"
        )
        return {}
    return {k: v for k, v in out.items() if v}


async def cmd_scrape(args: argparse.Namespace) -> int:
    cfg = Config.load(args.config)
    protocols = _select_protocols(args)
    providers = _providers_from(args, cfg)
    formats, out_dir = _output_settings(args, cfg)
    with RawWriter(out_dir) as raw:
        console.print(f"  live output: {raw.dir}")
        try:
            out = await _do_scrape(
                protocols,
                cfg,
                reset_health=getattr(args, "reset_health", False),
                providers=providers,
                on_source=lambda source, proxies: raw.add(source.protocol, proxies),
            )
        except BaseException:
            raw.finish("interrupted", written=0, files=[])
            raise
    total = sum(len(v) for v in out.values())
    if total == 0:
        raw.finish("empty", written=0, files=[])
        console.print("[red]Nothing was scraped, stopping.[/red]")
        return 1
    written = write_unverified(
        ((proto, proxy) for proto, items in out.items() for proxy in items),
        formats=formats,
        out_dir=raw.dir,
    )
    raw.finish("done", written=total, files=written)
    console.print()
    if written:
        console.print(
            f"  [bold {GREEN}]Saved:[/] "
            + ", ".join(str(p) for p in written)
            + " [yellow](unverified, nothing was tested)[/yellow]"
        )
    return 0


async def _finish(
    args: argparse.Namespace,
    cfg: Config,
    writer: LiveWriter,
    results: list[CheckResult],
) -> int:
    formats, _ = _output_settings(args, cfg)
    results = await _maybe_enrich(results, cfg, args)
    filter_names = _filter_settings(args, cfg)
    if filter_names is not None:
        results = await _apply_target_filter(results, filter_names, timeout=cfg.filter.timeout)
    written = write_all(results, formats=formats, out_dir=writer.dir)
    accepted = [r for r in results if r.ok]
    writer.finish("done", written=len(accepted), files=written)
    _print_summary(accepted, written)
    return 0


async def cmd_check(args: argparse.Namespace) -> int:
    cfg = Config.load(args.config)
    if not args.input_file or not args.input_file.is_file():
        console.print(f"[red]Input file not found: {args.input_file}[/red]")
        return 1
    protocols = _select_protocols(args)
    preset = _apply_preset(args, cfg)

    scraped = _parse_input_file(args.input_file, protocols)
    if not scraped:
        return 1

    formats, out_dir = _output_settings(args, cfg)
    with LiveWriter(out_dir, formats) as writer:
        console.print(f"  live output: {writer.dir}")
        try:
            results = await _do_check(
                scraped, preset, show_dashboard=not args.non_interactive, publish=writer.add
            )
            return await _finish(args, cfg, writer, results)
        except BaseException:
            writer.finish("interrupted", written=0, files=[])
            raise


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
        try:
            results = await _do_check(
                scraped, preset, show_dashboard=not args.non_interactive, publish=writer.add
            )
            return await _finish(args, cfg, writer, results)
        except BaseException:
            writer.finish("interrupted", written=0, files=[])
            raise


def _providers_from(args: argparse.Namespace, cfg: Config) -> list[str] | None:
    raw = getattr(args, "providers", None)
    if isinstance(raw, list):
        selected: list[str] | None = [str(item) for item in raw] or None
        mode = "picked" if selected else "all"
    else:
        selected = parse_provider_list(raw)
        mode = selection_mode(raw)
    if mode == "all":
        return None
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
    if wanted:
        chosen = {i for i, stat in enumerate(stats) if stat.name.lower() in wanted}
        if not chosen:
            console.print("[yellow]No provider matches that choice.[/yellow]")
            return 1
    else:
        chosen = None
    console.print(theme.provider_table(stats, selected=chosen))
    total_sources = sum(len(stat.sources) for i, stat in enumerate(stats) if chosen is None or i in chosen)
    total_rows = sum(stat.seen_rows for i, stat in enumerate(stats) if chosen is None or i in chosen)
    known = any(stat.known_sources for i, stat in enumerate(stats) if chosen is None or i in chosen)
    estimate = (
        f"{total_rows:,} rows seen on earlier runs, not tested and may repeat"
        if known
        else "No list history yet."
    )
    console.print()
    console.print(f"  {total_sources} catalog entries. {estimate}", style=theme.AMBER)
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
    if geo:
        console.print(
            "  [yellow]Country lookup sends each address to ip-api.com over plain HTTP "
            "(free tier, non-commercial).[/yellow]",
            style=MUTED,
        )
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
        console.print(
            f"[yellow]None of those site names are known, filter skipped: {', '.join(target_names)}[/yellow]"
        )
        return results
    site_word = "site" if len(sites) == 1 else "sites"
    console.print(f"  [bold]Testing against {len(sites)} {site_word}.[/bold]")
    pool = [(r.proxy, r.protocol) for r in results if r.ok]
    total = len(pool) * len(sites)

    progress = SimpleProgress("Filtering", total or 1, color=RED)
    progress.start()

    def on_progress(done: int, _total: int, blocked: int, no_response: int) -> None:
        progress.update(done, extra=f"{blocked:,} blocked, {no_response:,} no response")

    report = await filter_targets(pool, sites, concurrency=80, timeout=timeout, progress_cb=on_progress)
    progress.update(
        total,
        extra=f"{len(report.blocked):,} blocked, {len(report.no_response):,} no response",
    )
    progress.finish(
        f"{len(report.passing):,} of {len(pool):,} proxies saw no block status on all "
        f"{len(sites)} {site_word} ({len(report.blocked):,} blocked, "
        f"{len(report.no_response):,} no response)"
    )
    return [r for r in results if not r.ok or (r.proxy, r.protocol) in report.passing]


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
        args = wizard_to_namespace(plan)
        cmd = plan["action"]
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
