# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## 3.4.7 - 2026-12-23

Fixes the findings from the independent audit of commit `ce4a58a`.

### Fixed

- SOCKS4 and SOCKS5 checks keep their session open through HTTPS
  verification and close it exactly once, so a successful handshake no
  longer stops the run with `Session is closed`.
- Scrape-only uses the typed `on_source(source, proxies)` callback and writes
  `raw_<protocol>.txt` plus clearly named `unverified_*` final files. Untested
  rows are never labeled working and have `verified: false` and
  `latency_ms: null`.
- Only rows that pass both the check and the latency limit reach the live
  writer and the final `working_*` files. Every run writes a `run.json`
  completion marker, including empty or interrupted runs.
- Exports, logs and journals never write usernames or passwords. Exported
  TXT, URL, JSON, CSV and combined files can be read back by check mode,
  including the `passwd` key and bracketed IPv6 URLs.
- List downloads require HTTPS, verify certificates and refuse redirects.
  The plain-HTTP catalog entry was removed.
- A rejected SOCKS handshake during filtering or anonymity is treated as a
  failed probe (no response) instead of crashing the stage. TLS interception
  is rejected by the HTTPS verification step.
- File mode keeps the scheme it was given (`socks5h`, `socks4a`, `https`),
  skips excluded protocols, and uses one explicit default for bare addresses.
  Ports must be 2-5 digits and URL rows honor the expected protocol.
- Anonymity is `unknown` when the baseline address or header probe is
  missing, and addresses are compared in normalized form.
- Country lookup honors the IP-API free-tier `X-Rl`/`X-Ttl` headers, stops on
  quota or 429 responses, and defers requests when the rate limit is hit.
- Escape and `q` always cancel the menu instead of selecting the default
  action. Wizard settings override config, and unknown filter site names are
  reported instead of silently skipped.
- Run folders use unique temporary names even when two runs start in the
  same second.
- Configuration validation rejects unknown keys, wrong types, out-of-range
  values and non-finite CLI numbers.
- Provider tables distinguish last-seen row counts from working proxies;
  unknown history shows `-` and the footer says the counts are untested.
  Provider aliases (`hproxy.com`, `proxmint.com`, wiki URLs) group together,
  and an explicit `--providers all` is no longer narrowed by config.
- Health history loads older files safely, validates each entry, reports
  problems and merges counters when saving.
- Scrape progress and unique counts are monotonic across protocols, and raw
  saving keeps the same address on two protocols as two rows.
- Checker timing uses `retries + 1` attempts inside the advertised budget,
  takes two samples when retries are enabled, records a failure `reason`,
  requires a public exit IP, and refreshes the own-IP cache every 600 seconds.
- Country annotation reaches every row sharing an IP; enrichment accepts an
  iterator once; anonymity opens a fresh connector per probe attempt.
- Responses are capped (8 MiB for list downloads, 64 bytes for judge
  answers), JSON/CSV exports stream rows, and the target filter reports
  observed block status separately from proxies that gave no response.
- Worker pools and scraper/checker tasks cancel and await children on error
  or cancellation. Anonymity and filter work no longer materialize full task
  or cross-product lists.
- Provider selection lists every row in fallback mode, `Source.method` is
  honored for requests, and the health key documentation matches the
  implementation.

### Changed

- Version is 3.4.7 in both entry points and packaging metadata.
- The tag build workflow now runs the Linux test matrix before building,
  pins release dependencies and PyInstaller, smoke-tests the executable with
  offline data, checks the tag against the reported version, and publishes a
  SHA-256 checksum next to the executable.
- `start.sh` is tracked as executable and `start.bat` propagates installation
  and program exit codes.
- README was rewritten for 3.4.7 and the old known-bugs section was removed.

### Added

- Opt-in `stub_network` test fixture; network decisions are no longer faked
  for the whole suite.
- Real loopback TLS test with a trusted certificate and a TLS interceptor,
  plus mixed-result, timeout, cancellation and failed-row finalization tests.

## 3.4.6rc1 - 2026-12-23

### Changed

- New exports leave out usernames and passwords. Old files stay as they are.
- The live log is now `preliminary.jsonl` instead of `results.jsonl`. Live
  text files also start with `preliminary_`. Final exports keep their names.
- Runs started in the same second now get separate folders. If a write fails,
  the previous final file stays in place.
- Escape backs out of the menu. Starting a run now takes an explicit yes.
- Invalid settings produce an error. Remove the unused `types`,
  `checker.two_sample` and `output.combined` keys from older configs.
- List downloads require HTTPS, check certificates and refuse redirects.

### Known bugs

- Scrape-only can crash when it first tries to save a result.
- SOCKS4 and SOCKS5 checks can stop with `Session is closed`.

### Fixed

- A rejected SOCKS handshake (for example a server that offers no acceptable
  auth method) raised `aiohttp_socks.ProxyError`, which the checker did not
  catch. The initial handshake now handles this error. This change does not
  cover the later HTTPS verification step.

### Added

- Live proxy tests: tiny in-process HTTP, SOCKS4 and SOCKS5 servers that do a
  real handshake. The final HTTPS decision is simulated by the test suite.
  Adapted from pull request 1 by beatzip.
- 72 catalog entries from pull request 1, bringing the total to 214 distinct
  URLs. This count does not indicate current availability.
- Test that the source catalogue contains no duplicate URLs.

## [3.4.5] - 2026-12-18

### Fixed

- HTTPS verification no longer requires the exit IP to equal the proxy's own
  address. Chained proxies exit as another public IP and were wrongly rejected.
  It now only rejects our own IP and Cloudflare edge addresses.
- 6 new proxyscrape sources: fresh 3s timeout lists and SSL-only lists from
  both the v2 and v4 API. These are the lists with the most real HTTPS
  proxies per entry. Catalog now 142 sources.

## [3.4.4] - 2026-12-18

### Fixed

- Proxies that break HTTPS are no longer saved. Many free "proxies" intercept
  TLS: they answer plain HTTP with their own address but every HTTPS request
  through them fails with a certificate error (or is served by the interceptor).
  The checker now requires one normal HTTPS request with a valid certificate to
  succeed and report the proxy's own address. Re-checking the 121 proxies from
  the last run left 4. A fresh 5,000 open-port sample had 0, which matches the
  low quality of these lists.

## [3.4.3] - 2026-12-18

### Fixed

- Speed: the "Tries" setting was never used, so every dead proxy burned the
  whole 6 second timeout cycling through seven judges. A proxy now stops
  after retries+1 tries (each at most 1.5 seconds). Measured on a live
  sample: 300 -> 800 concurrent checks take it from about 85 to 150 checks
  per second, and with one try up to 300 per second.
- One shared HTTP connection pool instead of a fresh one per proxy.
- Default concurrency raised to 800 for every preset (600 for catch-all), so
  the check phase no longer sits idle behind slow proxies.
- The live counter shows checks per second instead of per minute.

## [3.4.2] - 2026-12-18

### Fixed

- Fake "proxies" are no longer saved. Many entries are actually Cloudflare
  edge servers on port 80 that answer the check themselves and report the
  user's own IP (or a Cloudflare address) instead of a real proxy exit. The
  checker now fetches our own IPv4 and IPv6 once and rejects any reply equal
  to them or inside Cloudflare's published ranges. Re-checking 300 entries
  from a list that reported 1,567 working left 27 that really work.

### Changed

- Port check faster (3.4.1), judge attempt capped, live working counter fixed.

## [3.4.1] - 2026-12-18

### Fixed

- Live dashboard working count and hit rate now update during the check.
  They were stuck at 0 because the TUI fed its own value back to itself and
  the plain dashboard only read results after the run ended.
- One slow or blocked judge no longer rejects a healthy proxy. Each judge
  attempt is capped at 1.5 seconds and the check moves on to the next judge.
  Live sample: 120 working vs 104 before.
- Port check is about 2.3x faster: raw non-blocking sockets closed with a
  reset avoid filling Windows TIME_WAIT ports (about 3400/s at 3000
  concurrent, was about 1450/s at 1500).

## [3.4.0] - 2026-12-18

### Added

- 21 new sources, all checked live and returning proxies: proxy-list.download
  (4), proxylist-to (3), Anonym0usWork1221 (3), B4RC0DE-TM (3), rdavydov (3),
  TuanMinPay (3), themiralay (1), clarketm combined (1). The catalog now has
  136 sources (67 HTTP, 32 SOCKS4, 37 SOCKS5) from 50 providers, all alive.

### Changed

- README rewritten in plain English for newcomers: what it does, easy start,
  where files go, providers, presets, how the test works.
- README now links the Windows .exe download on the release page.
- Em and en dashes removed everywhere; plain hyphens only.
- CLI Ctrl-C message is now "Stopped."
- After the menu, runs now go into `output/` as intended; before, they could
  land in the current folder.

### Fixed

- Release workflow smoke-tests the built exe and writes friendly release
  notes.

## [3.3.0] - 2026-12-18

### Added

- **Live output folder.** Each run creates its own folder under `output/`
  (`output/run_<date_time>/`). Every working proxy is appended to
  `results.jsonl` and `working_<proto>.txt` and flushed the moment it is
  found, so a crash or Ctrl-C mid-run still leaves everything found so far.
  The final files in the chosen formats are written into the same folder.
- `RawWriter` does the same for scrape-only mode (`raw_<proto>.txt`).

### Changed

- Default output directory is now `output/` instead of the current folder.
- README rewritten with badges, a features list, live-output docs and the
  current CLI.

## [3.2.0] - 2026-12-17

### Changed

- **Simpler menu.** The wizard is now one arrow-key menu:
  Scrape + validate / Scrape only / Validate a file / Providers / Settings /
  Quit. Providers and Settings open their own screens and come back.
  Providers is optional and off by default (all providers) until chosen.
- **Plain chrome.** The heavy hero banner, step headers, decorative dots and
  taglines are gone. A plain title bar, one-line settings summary, and
  simple tables remain.

### Removed

- `setup.bat`, `setup.sh` (replaced by `start.bat`, `start.sh`)
- `scripts/make_preview.py` and `preview.gif`
- dead helpers: `sources_by_protocol`, `all_targets`, `parse_file`,
  `count_preview`, `--extra-sources` (was always empty), `ProgressCallback`
- the unused `include_extra` parameter across the scrape pipeline

### Fixed

- Config parser no longer stores a `None` table name (pyright error).
- Tests updated for the new menu flow.

## [3.1.1] - Unreleased

### Added

- **TCP prefilter before the real check.** Every scraped candidate is first
  probed for a live TCP port (1,500 concurrent, 0.7s timeout). On a typical
  330k scrape that removes ~92% of dead entries in a few seconds, so the real
  two-sample validation only runs on reachable candidates.
- **Arrow-key menus** for the whole wizard: move with up/down, toggle with
  space, `a` selects all/none, enter confirms. The provider picker is a live
  table with checkmarks, per-provider bars and a running estimate of sources
  and proxies for the current selection.
- `start.bat` / `start.sh` quick launchers (install deps if missing, then run).
- Judges return an IP is validated (bad/HTML bodies are rejected).
- Variance filter has an absolute floor (150 ms) so a fast proxy with a 2.4x
  timing ratio is not thrown away for a 20 ms difference.

### Fixed

- Asyncio `ConnectionResetError` tracebacks on Windows are suppressed.
- The live dashboard no longer disappears after the wizard (it was being
  switched off by the wizard namespace).
- After the wizard the preset timeout/retries actually reach the checker.
- Judge rotation now works per proxy; a proxy that fails one judge retries the
  next judge before being rejected.

### Removed

- REVIEW.md scratch file, section divider comment banners.

## [3.1.0] - Unreleased

### Added

- **Provider selection.** Sources are grouped into providers (proxifly,
  monosans, proxyscrape, ...). `--providers` limits a scrape to named
  providers (comma list or `*` wildcards), `--list-providers` prints each
  provider with source count, protocols and last-known proxy count.
- **Interactive provider picker** in the wizard with per-provider bar
  charts and an animated preview of how many proxies a selection should
  yield.
- **Visual redesign**: themed palette, hero banner, step headers, gradient
  progress bars, sparkline of the live hit rate, and an animated spinner in
  the TUI dashboard. All glyphs fall back to ASCII on non-UTF-8 terminals.
- `[sources] providers` config section and `ZPS_SOURCES_PROVIDERS` env var.
- `--list-providers` command.

### Fixed

- Anonymity: any X-Forwarded-For style header without our IP is now
  classified anonymous rather than transparent; header probe falls back to
  httpbingo.org and accepts list-shaped header values.
- Target filter uses a bounded worker pool instead of one task per pair.
- Scraper rotates User-Agents deterministically (no insecure randomness).
- `--extra-sources` hidden (was a no-op since the empty extra list).
- Target filter now also applies in check mode.
- Wizard can enable anonymity/geo enrichment.

## [3.0.1] - Unreleased

### Fixed

- **HTTP checks now go through the proxy.** `_connector_for` returned a bare
  `TCPConnector`, so every HTTP proxy was validated against a direct connection
  and a dead address was reported as working. Same bug fixed in the anonymity
  probe and the target filter.
- **SOCKS5 can pass again.** The scheme was `socks5h`, which aiohttp-socks
  rejects with `ValueError: Invalid scheme component`. Changed to `socks5`.
- Private, loopback, link-local, multicast, reserved and unspecified IPs are
  now rejected at parse time, and JSON entries whose `protocols` field does
  not match the source bucket are dropped.
- IPv6 addresses work in JSON and URL forms; IPv6 URLs are bracketed.
- Config `[checker]` values (timeout, retries, concurrency, max_latency_ms)
  and `[output]` values (formats, out_dir) now apply unless overridden on the
  CLI. `--enrich` now actually forces anonymity and geo enrichment, and
  `--max-latency` is applied on every code path (including the TUI and
  headless paths).
- The wizard's target filter now reaches the pipeline.
- `--no-color` actually disables color on Windows; the wizard no longer runs
  when any flag is passed; `--preset custom` no longer KeyErrors.
- `--reset-health` clears the source health ledger, and stale source entries
  expire after 12 hours instead of being skipped forever.
- Windows fd-limit bump now calls `_setmaxstdio` on ucrtbase, not ws2_32.
- Source catalog pruned to 115 live entries; 35 dead/empty URLs removed and a
  malformed URL fixed.
- Removed the dead v2 UI panel code, unused helpers, and duplicated scrape
  loop (CLI now calls `scraper.scrape`).
- Checker and scraper share one aiohttp session per proxy/run; check_all uses
  a bounded worker queue instead of one task per proxy; judge selection is
  rotated per worker; geo lookups are rate-limited to 45/min.

### Changed

- Default preset is `balanced` (was `recommended`), matching the README.
- `Python 3.9` compatibility restored: removed `slots=True` from dataclasses.
- Tests: 79 (was 61), including real local HTTP proxy regression tests.

## [3.0.0] - 2026-XX-XX

### Changed

- **Complete rewrite**. The codebase is now a properly modular Python package
  under ``proxy_scraper/`` with type hints throughout.
- **Pure asyncio I/O.** The checker and scraper now use ``aiohttp`` instead of
  thread pools; throughput improves 2-5× on the same hardware.
- **2-sample latency with variance rejection.** Each proxy is sampled twice;
  if the slower sample is more than 2.5× the faster, the proxy is rejected
  as flaky.
- **Multi-format output.** ``txt`` (legacy), ``txt-url``
  (``socks5://user:pass@ip:port``), ``json``, ``csv``.
- **CLI via argparse**, with non-interactive mode for automation / CI.

### Added

- **Anonymity classification** (transparent / anonymous / elite) via
  ``httpbin.org/headers`` probing.
- **Country lookup** via ip-api.com batch endpoint (only for the working
  subset, to stay under free-tier rate limits).
- **Source health ledger** persisted to ``sources_health.json``. Sources that
  fail 5 times in a row are auto-skipped on subsequent runs.
- **Configuration file** (``config.toml``) and environment-variable overrides
  (prefix ``ZPS_``).
- **Tests** with ``pytest`` (parser, sources, output, checker orchestration).
- **CI workflow** running tests on Python 3.9-3.12 + ruff + mypy.

### Removed

- Multiprocess + thread hybrid (replaced by asyncio + semaphore).
- ``sources.py`` global dict (replaced by typed ``Source`` dataclass catalog).

## [2.0.0] - 2025

- Multiprocess checker with custom timeouts and ping limits.
- 235 public-API sources.
- Optional target-site ban filter (Discord, Steam, Cloudflare, etc.).
- Rich TUI dashboard.

## [1.0.0] - 2024

- Initial release: HTTP / SOCKS4 / SOCKS5 scraping from a small source list,
  sequential checking, plain text output.
