# Zyre Proxy Scraper & Checker

[![CI on main](https://github.com/zyrexdz/proxy-scraper-checker/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/zyrexdz/proxy-scraper-checker/actions/workflows/ci.yml)
[![Latest release](https://img.shields.io/github/v/release/zyrexdz/proxy-scraper-checker)](https://github.com/zyrexdz/proxy-scraper-checker/releases/latest)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

Zyre is a proxy scraper and checker that runs in your terminal. It reads
public lists or a file of your own and saves the results as TXT, JSON or CSV.

[Releases](https://github.com/zyrexdz/proxy-scraper-checker/releases) · [What's changed](CHANGELOG.md) · [Report a bug](https://github.com/zyrexdz/proxy-scraper-checker/issues)

> [!NOTE]
> This is the 3.4.6 preview. The Windows download for 3.4.5 still saves
> passwords in plain text. The preview leaves them out of new exports.

## Running from source

Use Python 3.9 or newer. Open a terminal in the project folder, activate
your virtual environment and run:

```bash
python -m pip install -r requirements.txt
python main.py --help
```

## Which file do I open?

Look in `output/` for the folder with the date and time of your run. If you
checked a list, **open the file with the date in its name**.

```text
output/run_2026-12-18_000648_example/
  preliminary.jsonl            What passed the first check
  preliminary_http.txt         HTTP addresses from the log
  working_all_2026-12-18.json  Final results after filters
```

More rows in the log than in the final file? Zyre writes the log before it
applies your filters. If you picked **Scrape only**, nothing was checked,
even if the filename says `working`.

## What do the numbers mean?

**Last known** is how many entries Zyre found last time, not how many worked.
If two lists share the same address, it can count twice.

**Latency** is the fastest reply Zyre got. **Country** is based on the address
in your list. It might not match the country a website sees.

## Can I trust a proxy marked `elite`?

No. Zyre only checks a few headers. The proxy can still give away your IP.
Don't use public proxies for logins or anything private.

Only test addresses you have permission to check. Some checks use plain HTTP,
including optional country lookups through [IP-API](https://ip-api.com/docs/api:batch).
Their free service is for non-commercial use only.

## Known bugs on `main`

- **Scrape only** can crash as soon as it finds something to save.
- **SOCKS4 and SOCKS5** checks can stop with `Session is closed`.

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

## Running the tests

```bash
python -m pip install -e ".[dev]"
python -m pytest
ruff check proxy_scraper tests
mypy proxy_scraper
```

The [tests](tests/conftest.py) fake the IP lookup and HTTPS check by default.
That's why the SOCKS bug can slip through even when the tests pass.

## Found a bug?

[Open an issue](https://github.com/zyrexdz/proxy-scraper-checker/issues) with
your OS, what you clicked and what went wrong. Mention whether you used the
Windows download or ran the code from GitHub. Leave out passwords and real IPs.

[MIT license](LICENSE)
