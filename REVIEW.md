# Zyre Proxy Scraper Checker: full code review

Reviewed commit: 1e6fb9f (v3.0.0). Line numbers are from this commit.
Repository: https://github.com/zyrexdz/proxy-scraper-checker

Verdict: the tool does not work. Its core purpose (find working proxies) is
inverted for HTTP and broken for SOCKS5. A dead proxy gets reported as
working. I proved this by running it.

## Severity 1: the core is broken

### 1.1 HTTP checking never uses the proxy (checker.py:79-86)
`_connector_for()` returns a bare `TCPConnector()` for HTTP instead of an
aiohttp proxy connector. Every HTTP proxy is "checked" by connecting
DIRECTLY to the judge, ignoring the proxy address.

Proven:
- `_sample_judge(Proxy("192.0.2.1", 8080), HTTP, ...)` -> 165 ms (success).
  192.0.2.1 is TEST-NET-1, unroutable. It cannot be a working proxy.
- Full CLI run on a file containing only `192.0.2.1:8080` wrote
  `working_http_2026-12-17.txt` with that address in it, "HTTP 1 working".
- Every HTTP source (74 of 150) therefore yields ~100% false positives.

The same bug is copy-pasted in:
- anonymity.py:94 (HTTP branch uses TCPConnector -> anonymity probe goes direct)
- filter.py:87 (HTTP branch uses TCPConnector -> target filter goes direct)

So HTTP anonymity is always "elite" (proven: dead proxy -> "elite"),
and HTTP target filtering always passes (proven: dead proxy -> True).

### 1.2 SOCKS5 can never pass (protocols.py:32 + checker.py)
`Protocol.SOCKS5.scheme` returns `socks5h`. aiohttp-socks `ProxyConnector`
rejects `socks5h` with `ValueError: Invalid scheme component: socks5h`.

Proven:
- `_connector_for(Protocol.SOCKS5, ...)` raises ValueError.
- `_sample_judge` catches ValueError and returns `inf`, so every SOCKS5
  proxy is silently marked dead.
- 41 socks5 sources (plus 1 extra) are dead weight. Zero can ever pass.

Net effect: of 150 sources, HTTP is all false positives and SOCKS5 is all
false negatives. Only SOCKS4 checks actually work (35 sources).

### 1.3 SOCKS4 auth is impossible
`socks4://user:pass@ip:port` is built for every proxy with auth, and SOCKS4
has no username/password auth in the classic protocol. aiohttp-socks will
either reject it or misparse it. Proxies with auth get a made-up URL.

## Severity 2: advertised features that do nothing

### 2.1 The config file is mostly dead (config.py, cli.py)
`[checker]`, `[output]` sections are parsed and then never read. Verified:
no `cfg.checker` or `cfg.output` reference exists in cli.py.
- `[checker] timeout/retries/concurrency/max_latency_ms/two_sample`: ignored.
- `[output] formats/out_dir/combined`: ignored; CLI always uses
  `args.output_format or ["txt"]` and `args.out_dir`.
- Only `[scraper]` (scraper.timeout/concurrency), `[filter]`, and
  `[enrichment]` are actually wired.

### 2.2 `--enrich` flag is half-wired
cli.py:103 says "--enrich: Force-enable anonymity + geo enrichment".
- cmd_check (cli.py:388) checks `getattr(args, "enrich", False)` in the if,
  but then passes `cfg.enrichment.anonymity` / `.geo` (which are False) to
  `enrich_results`. So with --enrich alone, enrichment runs with both flags
  False -> does nothing.
- cmd_run (cli.py:422) never looks at args.enrich at all.
Wizard also force-sets args.enrich = False (cli.py:526).

### 2.3 The wizard silently drops the target filter
wizard.py:287-289 builds `use_filter` and `filter_targets` into the plan,
but wizard_to_namespace never copies them. cmd_run only reads
`cfg.filter.enabled` from config.toml. So picking "quick/full filter" in the
wizard does nothing unless you also hand-write config.toml.

### 2.4 `--max-latency` is not applied on two of three code paths
cli.py:231 headless path returns `check_all(...)` immediately: no filtering.
cli.py:282 TUI path returns `runner.drive(...)` immediately: no filtering.
Only the SimpleDashboard path (cli.py:320-327) filters by max_latency_ms.
In a real terminal (TUI) the preset max ping is ignored; with
--non-interactive (headless) it is ignored too.

### 2.5 `--extra-sources` HTML scrapers produce zero proxies
Proven live: all 8 extra sources return 0 proxies. spys.one and
advanced.name return 403 bot pages; hidemy.name, hide.mn, geonix,
live-socks return a bot wall / JS-only page. The parser cannot extract
anything. README sells "158 if you opt in", but the 8 extra add nothing.
The wizard also hardcodes extra_sources = True (wizard.py:287).

### 2.6 `--no-color` does not disable colors
ui.py builds the Console at import with force_terminal=True on Windows
(ui.py:91-104). cli.py:500 sets `console.no_color = True` after creation.
The Console was already built with force_terminal=True, so escape codes are
emitted even when piped. The flag is at best partial.

### 2.7 README claims don't match default behavior
- README says BALANCED is the default preset. argparse default is
  "recommended" (cli.py:93).
- README says a config.toml sets checker/output defaults. They are dead.
- README says "61 tests, no network required". True, but 0 tests cover
  checker connectors, anonymity, filter, geo, scraper, or config wiring.
- README says 150 (+8 extra) sources. Verified 150.

## Severity 3: correctness / robustness bugs

### 3.1 `--scrape` writes unvalidated proxies as "ok=True"
cmd_scrape builds CheckResult(ok=True) for every scraped proxy and writes
them straight to txt/json/csv. It never dedupes across protocols, never
validates. Fine as a feature, but the output writer names and summary can
mislead ("working_http_...") for unchecked data.

### 3.2 `_parse_input_file` assigns every protocol to every proxy
cli.py:336-344: checking a file puts the same proxy set in all selected
protocol buckets. A SOCKS5 proxy in the input will be tested as HTTP, etc.
There is no per-line protocol info parsing. Combined with 1.1/1.2 this
compounds false results.

### 3.3 `check_all` builds one task per proxy, unbounded
checker.py:199 `tasks = [asyncio.create_task(run(p, proto)) for ...]`.
A 500k-proxy scrape creates 500k tasks. Semaphore bounds concurrency of
work, but not task/memory count. Should be a worker pool.

### 3.4 One ClientSession + TCPConnector per sample
checker.py:107, anonymity.py:97, filter.py:88 create a fresh
ClientSession and connector for every single request. For 100k proxies x
2 samples that is 200k sessions/connectors, each with its own socket pool
and DNS cache. Huge perf cost and fd churn. Should reuse one session per
worker / per run.

### 3.5 Judge rotation is broken (checker.py:136)
`judges = JUDGES[:SAMPLES_PER_CHECK]` always takes the first 2 judges
(api.ipify.org, checkip.amazonaws.com). The docstring says "rotated per
proxy so load is even" but there is no rotation by index. All traffic hits
2 endpoints.

### 3.6 Variance rejection can't work with retries=1
With the ULTIMATE preset retries=1, only one sample is ever taken
(`len(samples) > 1` is false), so variance is never checked. README sells
ULTIMATE as 1 try, 2-sample. Contradiction.

### 3.7 Broad `except Exception` swallows everything
6 places do `except (aiohttp.ClientError, asyncio.TimeoutError, Exception)`.
The first two types are redundant once Exception is listed. Programming
errors (AttributeError, TypeError) are swallowed as "proxy failed",
hiding bugs. This is how 1.1/1.2 went unnoticed.

### 3.8 geo.py rate limit is wrong
ip-api.com free tier is 45 req/min. The code sends batches with
sleep(0.25) at concurrency 4 -> up to ~16 req/s = ~960/min, 20x over the
limit. Most lookups will be silently dropped (`except ... Exception: {}`).
Also geo_concurrency default in checker.py is 50, passed down, so even the
"small" default is far over.

### 3.9 Anonymity classification makes 2 requests per proxy, uncached
`classify_anonymity` calls `_direct_own_ip()` (an HTTP request) for every
proxy instead of once per run. Two extra requests per working proxy.
The `_LEAKING_HEADERS` logic marks ANY x-forwarded-for as transparent even
when it doesn't contain our IP (second loop), which mislabels anonymous
proxies as transparent.

### 3.10 Parser false positives
`_valid_ip` is IPv4-only (parser.py:88-93) so IPv6 never works, though the
Proxy docstring says "could be IPv4 or IPv6". `_FREE_IP_PORT` matches
`1.2.3.4` inside version strings or CSS urls. Proven:
"version 1.2.3.4:9999" -> Proxy("1.2.3.4", 9999).

### 3.11 `_filter_by_protocol` is a no-op
parser.py:220: it is called with `expected` but just returns set(items).
JSON sources that tag a `protocols` field (e.g. geonode) are not filtered,
so socks5 IPs from a JSON source land in the HTTP bucket.

### 3.12 Windows fd-limit bump is a no-op
utils.py:25 calls `ws2_32._setmaxstdio`, but that function is not in
ws2_32; it is in the C runtime (ucrtbase). Proven:
`hasattr(ws2_32, "_setmaxstdio") == False`, `hasattr(ucrtbase, ...) == True`.
The try/except hides the AttributeError so the limit is never raised.

### 3.13 Python 3.9 is claimed but broken
pyproject requires-python >=3.9, classifiers list 3.9, CI runs 3.9.
But 4 dataclasses use `slots=True` (3.10+ only): checker.py:53,
filter.py:31, parser.py:52, sources.py:26. The Python 3.9 CI job is
currently FAILING on main for this. Verified from GitHub Actions API:
"Tests (Python 3.9) failure ... FAILED STEP: Test (pytest with coverage)".

### 3.14 CI is red on main
Latest CI run on main (1e6fb9f) conclusion: failure. Only 3.9 fails.
The build workflow passed.

### 3.15 Source catalog has dead and malformed entries
Verified live against the 150 default sources: 121 return HTTP 200,
115 yield at least one proxy, 29 fail (404 / 403 / DNS / timeout),
6 return 200 but 0 proxies. Dead entries include openproxy.space (DNS),
monosans https.txt (404), all 4 elliottophellia paths (404),
ClearProxy (404), openproxyhub (404), Thordata (404), r00tee (404),
gfpcom wiki (timeout), proxyscan.io (403), proxy5.net (403).
And sources.py:245 has a malformed URL
`https://saisuiu/Lionkings-Http-Proxys-Proxies/main/cnfree.txt`
(missing raw.githubusercontent.com) -> DNS error.
sources.py also lists the same live-socks.net URL twice for SOCKS4 and
SOCKS5 (deduped only by URL in health, but counted twice in the banner).

### 3.16 Source health ledger has no decay
Auto-skip after 5 consecutive failures. A source that is temporarily down
for 5 runs is skipped forever with no re-check, no timestamp-based expiry,
no way to reset from CLI. `reset_consecutive()` exists but is never called.

### 3.17 Ctrl-C during the async work is not graceful
check_all's gather has 500k pending tasks; KeyboardInterrupt cancels the
run, but `asyncio.run` cancels tasks abruptly; sessions may leak warnings.
Not fatal, but no cleanup path for partial output.

## Severity 4: code quality / maintenance

### 4.1 Duplicated pipeline
`_do_scrape` in cli.py re-implements scraper.py's fetch loop (parse,
health, headers, connector) nearly line-for-line instead of calling
`scraper.scrape()`. scraper.py's `scrape()` is tested by 0 tests and used
by nothing (the "library" API in README is the only caller). Divergence
risk is high.

### 4.2 Dead / unused code
- utils.cpu_count, humanize_count: never called.
- parser.Proxy.with_auth, _filter_by_protocol: never called usefully.
- sources.SourceHealthBook.reset_consecutive: never called.
- ui.scrape_progress, filter_progress, build_panel, DashboardState,
  _bar, _recent_hit_rate: never called (old v2 panel code).
- config OutputConfig.combined, CheckerConfig.two_sample: read nowhere.
- `maxminddb` listed as optional geo dep but nothing imports it.

### 4.3 Coverage is 59% and misses every broken module
anonymity 37%, cli 28%, filter 39%, geo 23%, scraper 0%, ui 55%.
The 61 tests pass because none of them exercise the real connectors
(they monkeypatch `_sample_judge`), so the two showstopper bugs are
completely invisible to the suite.

### 4.4 Comment style and meta-comments
Lots of "Bug:", "MARKUP FIX:", "the new hotness", "Regression:",
narrating change history. Noisy for a clean repo.

### 4.5 `_print_summary` always prints txt filenames
cli.py:476 hardcodes `working_<proto>_<date>.txt` even when the user
asked for json/csv only. Misleading.

### 4.6 Minor
- output.py:110 `row["protocol"] = row["protocol"]` is a no-op line.
- `date.today()` in filenames makes re-runs same-day overwrite silently.
- The README banner says 158 APIs (banner uses len(ALL_SOURCES)) but the
  actual default run uses 150 and the 8 extra yield nothing.

## What I actually verified (evidence)

- Full pytest: 61 passed.
- ruff: all checks passed. mypy: no issues.
- Coverage: 59%.
- CLI end-to-end on dead HTTP proxy -> reported "working", written to file.
- _sample_judge on dead HTTP proxy -> 165 ms (should be inf).
- _sample_judge on dead SOCKS4 -> inf (correct).
- SOCKS5 connector -> ValueError Invalid scheme component: socks5h.
- Dead HTTP proxy classified as anonymity "elite" and passing target filter.
- --extra-sources (8 URLs) -> all 0 proxies live.
- Source catalog live check: 29/150 fail, 6/150 empty.
- GitHub Actions: main CI failure on Python 3.9.
- slots=True requires Python 3.10; breaks the 3.9 CI job.
- ws2_32._setmaxstdio missing; it lives in ucrtbase.

## Fix status (3.0.1)

All Severity 1, 2 and 3 items in this file are fixed except:
- 3.6 (variance with retries=1): attempts is now max(2, retries), so the
  variance guard always gets two samples.
- 3.17 (Ctrl-C): cancelled tasks are aborted by asyncio.run; no extra
  cleanup added.

Tests grew from 61 to 79, including real local HTTP proxy regression tests
in tests/test_connectors.py. Coverage 59% -> 64%. ruff and mypy clean.
Live check: dead 192.0.2.1 rejected, real proxy 185.146.173.37:80 verified
independently, scrape produced 330,600 proxies from 58 HTTP sources.
