# Zyre Proxy Scraper & Checker

[![CI](https://github.com/zyrexdz/proxy-scraper-checker/actions/workflows/ci.yml/badge.svg)](https://github.com/zyrexdz/proxy-scraper-checker/actions/workflows/ci.yml)
[![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

Pull free proxies from 115 public sources, check which ones really work, and
save the working ones to a folder as they come in. If the script dies halfway
through, everything found so far is already on disk.

```text
1. Scrape    115 sources (HTTP, SOCKS4, SOCKS5)
2. Filter    TCP probe every candidate, drop dead ports in seconds
3. Check     two latency samples against several IP-echo judges
4. Save      txt / txt-url / json / csv, written live
```

## Features

- **Picks only working proxies.** A dead proxy is never marked alive.
- **Fast prefilter.** 1,500 TCP probes at once; a 330k scrape drops ~92% of
  dead entries in seconds before the slow validation starts.
- **Live saving.** Every working proxy is appended to disk the moment it is
  found, inside its own run folder. Crash or Ctrl-C mid-run leaves a usable
  file behind.
- **Provider selection.** Grouped by provider (proxifly, monosans,
  proxyscrape, ...). Pick only the providers you want, or leave it on all.
- **Arrow-key menu.** No typing numbers.
- **Tagging (optional).** Anonymity level and country per proxy.
- **Zero config.** One file `config.toml` if you want defaults.
- **Python 3.9 to 3.12.** Windows, Linux, macOS.

## Quick start

**Windows:** double-click `start.bat`.

**Linux / macOS:**

```bash
git clone https://github.com/zyrexdz/proxy-scraper-checker.git
cd proxy-scraper-checker
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt
python main.py
```

First run shows a menu:

```text
What do you want to do?
  > Scrape and check   download fresh proxies and test them
    Scrape only        just download, no testing
    Check a file       test a list you already have
    Providers          all
    More options       protocols, output, strictness, filter, tags
    Quit
```

Move with the arrow keys, `enter` to pick, `esc` to go back.

Picking *Scrape and check* asks which protocols (space to tick), which file
format, and how strict the check should be. Then it runs.

## Output

Every run creates its own folder under `output/`:

```text
output/
  run_2026-12-18_000648/
    results.jsonl          all working proxies, written as they are found
    working_http.txt       ip:port per line, one file per protocol
    working_socks4.txt
    working_socks5.txt
    working_all_2026-12-18.json    final files in the formats you chose
```

`results.jsonl` and the `working_*.txt` files are appended live and flushed
each time a proxy passes. Kill the process halfway and those files still
have everything found up to that point.

### Formats

| Format | What you get |
|---|---|
| `txt` | `1.2.3.4:8080`, one file per protocol |
| `txt-url` | `socks5://user:pass@1.2.3.4:1080` per line |
| `json` | all fields: ip, port, protocol, latency, anonymity, country |
| `csv` | same as json, spreadsheet friendly |
| `combined` | one txt with all protocols in one file |

## Command line

```bash
python main.py --non-interactive                  # no prompts, defaults
python main.py --preset balanced -f json -p http  # flags straight away
python main.py proxies.txt --non-interactive      # check an existing file
python main.py --providers monosans,proxifly      # only these providers
python main.py --list-providers                   # every provider + counts
python main.py --enrich                           # add anonymity + country
```

### Presets

| Preset | Timeout | Max ping | Tries |
|---|---|---|---|
| `ultimate` | 3s | 1500ms | 1 |
| `balanced` | 6s | 3500ms | 2 |
| `recommended` | 8s | 6000ms | 3 |
| `catch-all` | 15s | 12000ms | 3 |

Override anything: `--timeout 4 --max-latency 5000 --retries 2 --concurrency 400`.

## Providers

`python main.py --list-providers` prints every provider with its source
count, protocols and last-known proxy count.

```text
        Provider              Src  Protocols             Last known
  >  [x] proxifly               8  http socks4 socks5        26,464
     [ ] monosans               3  http socks4 socks5           834
     [ ] proxyscrape           12  http socks4 socks5         9,039
```

In the menu, open **Providers**, tick with space, `a` for all/none, enter
saves. Unticking everything means all providers.

## Configuration

`config.toml` next to `main.py` (optional):

```toml
[scraper]
timeout = 15.0
concurrency = 150

[checker]
timeout = 8.0
retries = 2
concurrency = 300
max_latency_ms = 5000.0

[output]
formats = ["txt", "json"]
out_dir = "output"

[filter]
enabled = false
targets = ["Cloudflare", "Discord"]

[sources]
providers = []

[enrichment]
anonymity = false
geo = false
```

Environment variables use the `ZPS_` prefix, for example
`ZPS_CHECKER_TIMEOUT=5.0` or `ZPS_OUTPUT_FORMATS="txt,json"`.

## How the check works

1. Every scraped candidate gets a TCP connect probe (0.7s timeout, 1,500 at
   once). Closed ports are dropped right away.
2. Survivors are tested through public IP-echo judges (api.ipify.org,
   checkip.amazonaws.com, ifconfig.me, ...). Two timing samples. The response
   has to be a real IP address. Slow, inconsistent or non-IP replies fail.
3. Optionally each working proxy is tagged with anonymity (httpbin.org) and
   country (ip-api.com, limited to the free tier rate).

Source health is saved in `sources_health.json`. A source that fails 5 times
in a row is skipped for 12 hours. `--reset-health` clears it.

## Library

```python
import asyncio
from proxy_scraper import checker, scraper
from proxy_scraper.protocols import Protocol
from proxy_scraper.sources import sources_for

async def main():
    scraped = await scraper.scrape(sources_for([Protocol.HTTP]))
    results = await checker.check_all(scraped, concurrency=200)
    print(sum(1 for r in results if r.ok), "working")

asyncio.run(main())
```

## Development

```bash
pip install -e ".[dev]"
pytest                  # 128 tests, no network needed
ruff check proxy_scraper tests
mypy proxy_scraper
```

Add a source with one line in `proxy_scraper/sources.py`:

```python
Source("https://raw.githubusercontent.com/<user>/<repo>/main/list.txt", Protocol.HTTP)
```

## License

MIT. See [LICENSE](LICENSE).
