# Zyre Proxy Scraper & Checker

[![CI](https://github.com/zyrexdz/proxy-scraper-checker/actions/workflows/ci.yml/badge.svg)](https://github.com/zyrexdz/proxy-scraper-checker/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/zyrexdz/proxy-scraper-checker?label=release)](https://github.com/zyrexdz/proxy-scraper-checker/releases/latest)
[![Download](https://img.shields.io/badge/download-.exe-brightgreen)](https://github.com/zyrexdz/proxy-scraper-checker/releases/latest)
[![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

Finds free proxies on the internet, tests them, and keeps the ones that
actually work. Saves them to a file as it goes, so you never lose what was
found if you stop early.

```text
Download proxies -> throw out the dead ones -> test the rest -> save working ones
```

## What it does

- Looks through 214 public lists for HTTP, SOCKS4 and SOCKS5 proxies.
- Throws out everything that does not respond in under a second.
- Tests the rest to see they really work and how fast they are.
- Saves working proxies to a text, JSON or CSV file while it runs.
- Optionally adds the country and anonymity level of each proxy.

## Easy start

**Windows, no Python needed:** download `ZyreProxyScraper.exe` from the
[latest release](https://github.com/zyrexdz/proxy-scraper-checker/releases/latest)
and double-click it. That is it.

**Windows, from source:** double-click `start.bat`.

**Linux or macOS:**

```bash
git clone https://github.com/zyrexdz/proxy-scraper-checker.git
cd proxy-scraper-checker
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
python main.py
```

The first screen is a simple menu:

```text
What do you want to do?
  > Scrape and check   download fresh proxies and test them
    Scrape only        just download, no testing
    Check a file       test a list you already have
    Providers          all
    More options       protocols, output, strictness, filter, tags
    Quit
```

Use the arrow keys to move, `enter` to pick, `esc` to go back. Nothing to
type, no flags to remember.

If you pick *Scrape and check*, it then asks three small questions:

1. Which protocols do you want? (HTTP, SOCKS4, SOCKS5 - tick with space)
2. What should the file look like? (txt, json, csv, ...)
3. How strict should the test be? (a preset from fast to thorough)

Then it runs.

## Where files go

Each run makes its own folder inside `output/`:

```text
output/
  run_2026-12-18_000648/
    results.jsonl              every working proxy, added the moment it is found
    working_http.txt           one list per protocol
    working_socks4.txt
    working_socks5.txt
    working_all_2026-12-18.json   the final files in the formats you picked
```

`results.jsonl` and `working_*.txt` are written while the run is going. If
the program crashes or you press Ctrl-C, those files still hold every proxy
that had passed so far. Nothing is lost.

## Output formats

| Format | Looks like |
|---|---|
| `txt` | `1.2.3.4:8080` |
| `txt-url` | `socks5://user:pass@1.2.3.4:1080` |
| `json` | ip, port, protocol, speed, country, anonymity |
| `csv` | same as json, opens in Excel |
| `combined` | all protocols in one txt |

## Providers

Sources are grouped by where they come from. Run this to see them all:

```bash
python main.py --list-providers
```

```text
        Provider              Src  Protocols             Last known
  >  [x] proxifly               8  http socks4 socks5        26,464
     [ ] monosans               3  http socks4 socks5           834
     [ ] proxyscrape           12  http socks4 socks5         9,039
```

In the menu, open **Providers**, tick the ones you want with space, press
enter to save. Leave everything unticked to use all of them.

## Command line

You do not need these, the menu does everything. But if you like flags:

```bash
python main.py --non-interactive                 # run with defaults, no prompts
python main.py --preset balanced -f json -p http # pick preset, format, protocol
python main.py proxies.txt --non-interactive     # test a file you already have
python main.py --providers monosans,proxifly     # only these providers
python main.py --list-providers                  # show providers
python main.py --enrich                          # add country and anonymity
```

### Presets

| Preset | How long it waits | Max speed | Tries |
|---|---|---|---|
| `ultimate` | 3s | 1500ms | 1 |
| `balanced` | 6s | 3500ms | 2 |
| `recommended` | 8s | 6000ms | 3 |
| `catch-all` | 15s | 12000ms | 3 |

A try is up to 1.5 seconds on one judge. A dead proxy stops after the number of tries shown, instead of burning the whole wait time.

You can change any number yourself:
`--timeout 4 --max-latency 5000 --retries 2 --concurrency 400`.

## Settings file

Optional. Make a file called `config.toml` next to `main.py`:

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

Or set environment variables that start with `ZPS_`, like
`ZPS_CHECKER_TIMEOUT=5.0` or `ZPS_OUTPUT_FORMATS="txt,json"`.

## How the test works

1. Every address found is checked to see if something is actually listening
   on that port. Dead ones are dropped right away.
2. The rest are sent through public "what is my IP" pages. Two speed
   measurements are taken. If the answer is not a real IP address, if it
   matches your own address, or if it is a Cloudflare address, the proxy is
   thrown out.
3. Each proxy that gets this far must also make a normal HTTPS request with
   a valid certificate. Many free proxies intercept HTTPS and break it. Those
   are thrown out too.
4. Optionally each working proxy gets its country and anonymity level.

Sources that keep failing are remembered in `sources_health.json` and
skipped for 12 hours. `--reset-health` wipes that memory.

## Use in your own code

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

## Want to help

```bash
pip install -e ".[dev]"
pytest                  # 128 tests, no internet needed
ruff check proxy_scraper tests
mypy proxy_scraper
```

Adding a new source is one line in `proxy_scraper/sources.py`:

```python
Source("https://raw.githubusercontent.com/<user>/<repo>/main/list.txt", Protocol.HTTP)
```

## License

MIT. See [LICENSE](LICENSE).
