# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [3.3.1] — 2026-12-07

### Fixed
- Protocol URL schemes (`http://`, `socks4://`, `socks5://`) are preserved by
  the parser and override a source's default protocol classification.
- Structured JSON protocol metadata (`protocol`, `protocols`, `type`,
  `scheme`) is routed into the correct output buckets; Geonode is now queried
  through protocol-filtered endpoints.
- Removed port-number protocol heuristics: ports such as 80, 1080, and 8080 do
  not establish which proxy protocol an endpoint speaks.
- Re-importing generated `working_<protocol>_*` and `scraped_<protocol>_*`
  files now preserves their protocol even when the wizard has all protocols
  selected. Mixed URL-form files retain their explicit schemes.
- Raw scrape-only output is named `scraped_*`, not `working_*`; a raw scrape is
  no longer presented as a validated working list.
- Combined exports retain each proxy's protocol scheme. Non-200 responses in
  the async scraper return the expected empty mapping.
- Source failures trigger a one-hour cooldown rather than permanently
  suppressing a source after five consecutive failures.
- Exact duplicate source URL/protocol registrations are removed from the
  runtime catalog (235 default + 27 optional feeds); no URL is registered
  under multiple protocols.

### Added
- 16 per-protocol feeds from MADEVAL, Dahono, Litport, ProxyScraper, and GProxyNet.
- Regression tests for protocol metadata, source inheritance, URL schemes,
  deduplication, generated file re-import, output naming, and cooldown expiry.

## [3.3.0] — 2026-12-07

### Fixed
- **Version string still reported `3.0.0` in CLI/EXE** while git tags were
  already at 3.2.x. `__version__` and `pyproject.toml` now match the release
  tag (`3.3.0`).
- README and project URLs pointed at the upstream fork name; docs now use
  `https://github.com/beatzip/proxy-scraper-checker`.

### Changed
- README rewritten for current feature set: ~266 sources, protocol filters,
  unique counters, Windows EXE notes, high-concurrency check workflow.

### Added (docs)
- Clear “what's new in 3.x” section and About-oriented one-liner for GitHub.

## [3.2.2] — 2026-12-01

### Added
- More free sources: FusionProxies, maximilianfeix (+ proxy-scraper.de mirror),
  proxio-io, proxy-free, HProxy live API, stormsia, Vann-Dev (HTTP/SOCKS4/SOCKS5
  where available).

## [3.2.1] — 2026-12-01

### Added
- ProxMint and ProxyWing free list/API endpoints.

### Fixed
- Windows Proactor / SSL `ConnectionResetError` (WinError 10054) noise during
  mass checks.
- Ruff SIM issues in checker/parser; CI matrix adjustments (drop unavailable
  Python 3.9 on newer Ubuntu runners where needed).

## [3.2.0] — 2026-11-30

### Added
- Protocol-aware port filtering (`_port_ok_for_protocol`) to stop HTTP ports
  flooding SOCKS5 scrape output.
- Stricter `_valid_ip` (reject private / reserved / bogon).
- Unique proxy progress counter during scrape.
- Faster check path and high-concurrency flags suitable for large lists.

### Fixed
- Inflated scrape counts vs actual unique lines in output files.
- PyInstaller packaging so `proxy_scraper` imports correctly inside the EXE.

## [3.1.0] — 2026-11-29

### Added
- Expanded source catalog (Spys, Geonode, classic list sites, additional
  GitHub raw lists).
- Site-oriented parsing improvements for HTML/API responses.
- Windows build workflow for standalone `ZyreProxyScraper.exe`.

## [3.0.0] — 2026

### Changed
- **Complete rewrite**. Modular package under `proxy_scraper/` with type hints.
- **Pure asyncio I/O** via `aiohttp` (replacing thread-pool heavy paths).
- **2-sample latency with variance rejection.**
- **Multi-format output:** `txt`, `txt-url`, `json`, `csv`.
- **CLI via argparse**, including non-interactive mode.

### Added
- Anonymity classification and optional country lookup.
- Source health ledger (`sources_health.json`).
- `config.toml` + `ZPS_` environment overrides.
- Tests, ruff, mypy CI.

### Removed
- Multiprocess + thread hybrid checker.
- Untyped global sources dict.

## [2.0.0] — 2025

- Multiprocess checker with custom timeouts and ping limits.
- Large public-API source set.
- Optional target-site ban filter.
- Rich TUI dashboard.

## [1.0.0] — 2024

- Initial release: HTTP / SOCKS4 / SOCKS5 scraping from a small source list,
  sequential checking, plain text output.
