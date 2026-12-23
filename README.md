# Zyre Proxy Scraper & Checker

[![CI on main](https://github.com/zyrexdz/proxy-scraper-checker/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/zyrexdz/proxy-scraper-checker/actions/workflows/ci.yml)
[![Latest release](https://img.shields.io/github/v/release/zyrexdz/proxy-scraper-checker)](https://github.com/zyrexdz/proxy-scraper-checker/releases/latest)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

Zyre is a proxy scraper and checker that runs in your terminal. It reads
public lists or a file of your own and saves the results as TXT, JSON or CSV.

[Releases](https://github.com/zyrexdz/proxy-scraper-checker/releases) · [What's changed](CHANGELOG.md) · [Report a bug](https://github.com/zyrexdz/proxy-scraper-checker/issues)

> [!NOTE]
> Version 3.4.7 fixes the findings from the independent audit. New exports and
> logs do not include usernames or passwords. Older downloads, such as the
> 3.4.5 Windows build, still write credentials in plain text. Delete any old
> export that contains passwords.

## Running from source

Use Python 3.9 or newer. Open a terminal in the project folder, activate
your virtual environment and run:

```bash
python -m pip install -r requirements.txt
python main.py --help
```

The Windows release includes `ZyreProxyScraper.exe` and a `.sha256` checksum.
Verify the download before running it.

## Which file do I open?

Look in `output/` for the folder with the date and time of your run. Each run
folder has a `run.json` completion marker with its final status, counts and
file names.

```text
output/run_2026-12-18_000648_ab12cd34/
  run.json                     Status, counts and generated file names
  preliminary.jsonl            Verified rows as they were accepted
  preliminary_http.txt         HTTP addresses from the live log
  working_http_2026-12-18.txt  Final addresses after your filters
  working_all_2026-12-18.json  Final results after filters and enrichment
```

More rows in the live log than in the final file? Zyre writes accepted rows
to `preliminary.*` before the optional site filter runs, so the site filter
can remove rows from the final `working_*` files.

If you picked **Scrape only**, nothing was checked. Live rows go to
`raw_<protocol>.txt` and final files are named `unverified_*`. JSON records
mark `verified: false`, `latency_ms: null` and `reason: "scrape-only"`. No
`working_*` file is written for untested rows.

## What do the numbers mean?

**Rows last seen** is how many entries Zyre saw in a list on its last
successful download, not how many worked. If two lists share the same
address, it can count twice. A provider with no history shows `-`, and the
provider list footer says the counts are untested.

**Latency** is the fastest reply Zyre got. **Country** is based on the address
in your list. It might not match the country a website sees.

## Can I trust a proxy marked `elite`?

No. Zyre only checks a few headers through the proxy. When the baseline or
the header probe is missing, the label is `unknown`. Even an `elite` label is
not a guarantee that a proxy hides your IP. Don't use public proxies for
logins or anything private.

Only test addresses you have permission to check. List downloads require
HTTPS and verify certificates. Some optional checks use plain HTTP, including
country lookups through [IP-API](https://ip-api.com/docs/api:batch). Their
free service is for non-commercial use only.

## Example config.toml

Put `config.toml` in the folder you run Zyre from.

```toml
[output]
formats = ["txt", "json"]
out_dir = "output"

[enrichment]
anonymity = false
geo = false
```

Set `ZPS_OUTPUT_FORMATS="txt,json"` to override the formats in the file.
Unknown config keys and invalid values are rejected instead of guessed.

## Running the tests

```bash
python -m pip install -e ".[dev]"
python -m pytest
ruff check proxy_scraper tests
mypy proxy_scraper
```

The test suite runs offline by default: an autouse guard blocks connections
outside loopback. Tests that need the network stubs opt in with the
`stub_network` fixture, while handshake tests use local HTTP, SOCKS4 and
SOCKS5 servers. The HTTPS decision is covered by a local TLS test that
generates temporary certificates with `openssl` and exercises real
certificate verification for both a trusted proxy and a TLS interceptor.

## Found a bug?

[Open an issue](https://github.com/zyrexdz/proxy-scraper-checker/issues) with
your OS, what you clicked and what went wrong. Mention whether you used the
Windows download or ran the code from GitHub. Leave out passwords and real IPs.

[MIT license](LICENSE)
