# Zyre Proxy Scraper & Checker

Scrapes free public proxies from 115 sources, checks which ones actually work,
and writes the working set to txt, json or csv.

Requires Python 3.9+.

## Run

Windows: double-click `start.bat` (first run installs dependencies into `venv`).

Linux / macOS:

```bash
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt
python main.py
```

Everything else is optional:

```bash
python main.py --non-interactive                    # no prompts, defaults
python main.py --preset balanced -f json -p http    # flags directly
python main.py proxies.txt --non-interactive        # check an existing file
python main.py --providers monosans,proxifly        # scrape selected providers
python main.py --list-providers                     # provider list and counts
```

## Menu

Running `main.py` with no flags shows a small menu you drive with the arrow
keys (enter selects):

```
What do you want to do?
  > Scrape + validate      pull fresh proxies and check them
    Scrape only            pull proxies, no checking
    Validate a file        check a list you already have
    Providers              all
    Settings               protocols, output, preset, filter, enrich
    Quit
```

`Providers` and `Settings` open their own screens and return to this menu.
Providers is off by default (all providers are used) until you open it and
pick a subset. Settings holds: protocols, output formats, quality preset,
target filter, anonymity + country tagging.

Each menu screen shows the current choice line under it, e.g.
`protocols http · providers all · output txt · preset balanced · filter off · enrich off`.

## What it does

1. Scrapes the 115 sources (58 HTTP, 26 SOCKS4, 31 SOCKS5).
2. TCP-probes every candidate (0.7s timeout, 1500 at once) and drops closed
   ports.
3. Validates what is left through judges (api.ipify.org, checkicanhazip.com,
   ifconfig.me, ...): two timing samples, rejects slow or inconsistent
   proxies, and requires the judge response to be an IP address.
4. Optionally tags anonymity (httpbin.org) and country (ip-api.com).
5. Writes the working proxies in the chosen formats.

## Output formats

| Format | Line |
|---|---|
| `txt` | `1.2.3.4:8080`, one file per protocol |
| `txt-url` | `socks5://user:pass@1.2.3.4:1080`, one file per protocol |
| `json` | one file, all fields: ip, port, protocol, latency, anonymity, country |
| `csv` | one file, same fields as json |
| `combined` | one txt with all protocols |

## Presets

| Preset | Timeout | Max ping | Tries |
|---|---|---|---|
| ultimate | 3.0s | 1500ms | 1 |
| balanced | 6.0s | 3500ms | 2 |
| recommended | 8.0s | 6000ms | 3 |
| catch-all | 15.0s | 12000ms | 3 |

Override any value: `--timeout 4 --max-latency 5000 --retries 2 --concurrency 400`.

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
out_dir = "./output"

[filter]
enabled = true
targets = ["Cloudflare", "Discord"]

[sources]
providers = ["monosans", "proxifly"]
```

Environment variables use the `ZPS_` prefix: `ZPS_CHECKER_TIMEOUT=5.0`,
`ZPS_OUTPUT_FORMATS="txt,json"`.

## Sources and health

Sources are grouped into providers (`proxifly`, `monosans`, `proxyscrape`,
`thespeedx`, ...). `--list-providers` prints each provider with its source
count, protocols and last-known proxy count.

Source health is saved in `sources_health.json`. A source that fails 5 times
in a row is skipped for 12 hours. `--reset-health` clears the file.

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
pytest
ruff check proxy_scraper tests
mypy proxy_scraper
```

Adding a source is one line in `proxy_scraper/sources.py`:

```python
Source("https://raw.githubusercontent.com/<user>/<repo>/main/list.txt", Protocol.HTTP)
```

## License

MIT. See `LICENSE`.