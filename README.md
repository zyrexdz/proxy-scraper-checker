# Zyre Proxy Scraper & Checker

Free public proxies change every day. Most lists contain unstable endpoints
and inconsistent formats. Zyre scrapes **262 distinct source endpoints**
(235 default + 27 optional), preserves protocol metadata, removes duplicates
within each protocol, checks candidates with protocol-specific handshakes, and
exports the working set.

![preview](preview.gif)

**Latest:** `v3.3.1` · Windows one-file EXE in
[Releases](https://github.com/beatzip/proxy-scraper-checker/releases)

---

## What it does

1. **Pulls** proxies from 262 distinct APIs, GitHub raw lists, and HTML sources
   (HTTP/HTTPS, SOCKS4, SOCKS5 — with auth where supported).
2. **Classifies candidates** from explicit URL schemes and JSON protocol
   metadata. Plain `IP:PORT` rows inherit the source's declared protocol;
   port numbers are never treated as proof of a protocol.
3. **Deduplicates** candidates within each protocol, validates public IPv4
   addresses, then checks each proxy with the corresponding protocol
   handshake and multi-sample requests against several judges.
4. **(Optional)** tags working proxies with country and anonymity
   (transparent / anonymous / elite).
5. **Writes** `txt`, `txt-url`, `json`, `csv`, or scheme-preserving `combined`
   exports locally.

Nothing is stored on a server. The tool only queries public endpoints and
writes files on your machine.

---

## What's new in 3.x (fork highlights)

| Area | Change |
|------|--------|
| **Sources** | 262 distinct configured endpoints; added MADEVAL, Dahono, Litport, ProxyScraper and GProxyNet feeds, and separated Geonode by protocol |
| **Parsing** | URL schemes and JSON protocol metadata retained; untagged rows inherit the source's protocol, with no port-number guessing |
| **Deduplication** | Duplicate `(IP, port, credentials)` entries collapse within each protocol across all sources |
| **Output** | Raw scrape files are named `scraped_*`; checked files are `working_*`; generated protocol-specific filenames retain their protocol when re-imported |
| **Checker** | Faster async path, high concurrency (1000+), soft→hard workflow friendly |
| **Windows** | Proactor/`WinError 10054` noise suppressed; PyInstaller package layout fixed (`proxy_scraper` import) |
| **CI** | Python 3.9 dropped where runners lack it; ruff/mypy cleanups; build workflow for Windows EXE |

---

## Installation

### Windows

```bash
git clone https://github.com/beatzip/proxy-scraper-checker.git
cd proxy-scraper-checker
setup.bat
```

Or with Python already installed:

```bash
pip install -r requirements.txt
python main.py
```

Or download the pre-built **`ZyreProxyScraper.exe`** from
[Releases](https://github.com/beatzip/proxy-scraper-checker/releases) — no
Python needed.

### Linux / macOS / WSL

```bash
git clone https://github.com/beatzip/proxy-scraper-checker.git
cd proxy-scraper-checker
chmod +x setup.sh && ./setup.sh
```

Or:

```bash
pip install -r requirements.txt
python3 main.py
```

Requires **Python 3.10+** recommended (3.9 may still work in some setups).
Tested on Windows 11, Ubuntu 22.04+, macOS.

---

## Using it

### Wizard

Run `python main.py` (or the `.exe`) with no flags for a short interactive
flow: scrape+check / scrape only / validate file, protocols, formats, preset.

### Common commands

```bash
# One-shot defaults
python main.py --non-interactive

# Strict latency, high concurrency, URL form
python main.py --non-interactive --preset ultimate --concurrency 1000 -f txt-url

# Scrape only (raw candidates, not checked for reachability)
python main.py --non-interactive --scrape-only -f txt
# creates scraped_http_*.txt, scraped_socks4_*.txt, scraped_socks5_*.txt

# Re-check an existing list
python main.py working_http.txt --non-interactive --preset balanced --concurrency 1000

# JSON for tooling
python main.py --non-interactive --preset balanced -f json
```

With the EXE on Windows:

```text
ZyreProxyScraper.exe --non-interactive --preset ultimate --concurrency 1000 -f txt-url
ZyreProxyScraper.exe working_socks5.txt --non-interactive --preset balanced --concurrency 1000
```

Show version (must match the release tag, e.g. **3.3.1**):

```bash
python main.py --version
# or
ZyreProxyScraper.exe --version
```

### As a library

```python
import asyncio
from proxy_scraper import scraper, checker
from proxy_scraper.protocols import Protocol
from proxy_scraper.sources import sources_by_protocol

async def main():
    sources = [s for ss in sources_by_protocol([Protocol.HTTP]).values() for s in ss]
    scraped = await scraper.scrape(sources)
    results = await checker.check_all(scraped, concurrency=200)
    print(f"{sum(1 for r in results if r.ok)} working")

asyncio.run(main())
```

---

## Output formats

| Format    | Example |
|-----------|---------|
| `txt`     | `1.2.3.4:8080`; one file per protocol |
| `txt-url` | `socks5h://user:pass@5.6.7.8:1080`; scheme included |
| `json`    | metadata + protocol + latency / country when enabled |
| `csv`     | tabular export with protocol column |
| `combined` | one mixed file with explicit URL schemes (protocol identity retained) |

`--scrape` writes `scraped_*` candidate files and does **not** validate that
they are reachable. The full scrape-and-check pipeline writes `working_*`
files only for candidates that passed validation. The wizard's empty protocol
selection means all three protocols. When re-importing this tool's generated
`working_<protocol>_*` or `scraped_<protocol>_*` files, the filename preserves
the protocol even when all protocols are selected. Arbitrary plain `IP:PORT`
files do not contain protocol information and must be interpreted according to
the selected protocol(s).

---

## Quality presets

| Preset        | Timeout | Max ping | Tries | Role |
|---------------|---------|----------|-------|------|
| **BALANCED**  | 6.0s    | 3.5s     | 2     | Default yield/speed trade-off |
| **ULTIMATE**  | 3.0s    | 1.5s     | 1     | Fastest only |
| **RECOMMENDED** | 8.0s  | 6.0s     | 3     | More working, slower |
| **CATCH-ALL** | 15.0s   | 12.0s    | 3     | Include slow / distant |

For large candidate pools: scrape → soft check (recommended/catch-all) →
optional hard pass (ultimate) on the survivors.

```bash
python main.py --preset balanced --concurrency 500 --timeout 4 --retries 3
```

---

## Where the proxies come from

**262 distinct source endpoints** (235 default + 27 optional; exact duplicate
URL/protocol registrations removed), including:

- **APIs** — ProxyScrape v2/v4, Geonode, Proxifly, HProxy, ProxMint, ProxyWing, OpenProxyList, proxy-list.download, …
- **GitHub raw** — TheSpeedX, monosans, FusionProxies, proxio-io, MADEVAL, Dahono, Litport, ProxyScraper, GProxyNet, maximilianfeix / proxy-scraper.de, proxy-free, stormsia, Vann-Dev, clarketm, hookzof, databay-labs, hproxy-com, and many others
- **Classic list sites** — free-proxy-list.net, sslproxies, us-proxy, socks-proxy, Spys.one (where parsers apply)

Source health is tracked in `sources_health.json`; after five consecutive
failures a source is temporarily skipped for one hour, then retried so a
temporarily unavailable feed can recover automatically.

---

## Configuration (optional)

`config.toml` next to `main.py`:

```toml
[scraper]
timeout = 20.0
concurrency = 200

[checker]
timeout = 8.0
retries = 3
concurrency = 400
max_latency_ms = 5000.0

[output]
formats = ["txt", "json"]
out_dir = "./output"

[filter]
enabled = true
targets = ["Cloudflare", "Discord"]
```

Env overrides use the `ZPS_` prefix, e.g. `ZPS_CHECKER_TIMEOUT=5.0`.

---

## Privacy

Zyre does not run a proxy network and does not store your traffic. It only:

- fetches public lists / APIs,
- probes candidates via judges (ipify, AWS checkip, ifconfig, httpbin, …),
- optionally looks up country for **working** proxies (ip-api free tier).

Public free proxies are unstable and may log or alter traffic — do not use
them for accounts, payments, or private data.

---

## Development

```bash
pip install -e ".[dev]"
pytest
ruff check .
mypy proxy_scraper
```

Add a source in `proxy_scraper/sources.py`:

```python
Source("https://raw.githubusercontent.com/<user>/<repo>/main/list.txt", Protocol.HTTP)
```

---

## License

MIT — see [LICENSE](LICENSE).
