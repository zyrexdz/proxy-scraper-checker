# Zyre Proxy Scraper & Checker

[![CI on main](https://github.com/zyrexdz/proxy-scraper-checker/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/zyrexdz/proxy-scraper-checker/actions/workflows/ci.yml)
[![Latest release](https://img.shields.io/github/v/release/zyrexdz/proxy-scraper-checker)](https://github.com/zyrexdz/proxy-scraper-checker/releases/latest)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

Zyre is a Python terminal app for reviewing HTTP, SOCKS4 and SOCKS5 proxy lists.
It records connection results and latency in text, JSON or CSV. A successful
check describes one connection at one point in time, not a guarantee of uptime
or anonymity.

[Release status](#release-status) · [Output files](#output-files) · [Privacy](#privacy) · [Contributing](#contributing) · [Changelog](CHANGELOG.md)

> [!WARNING]
> **Keep output files private.** If an input contains a username and password,
> Zyre can write both in plain text, including in the automatic `results.jsonl`
> file. Do not attach real input or output files to a public issue.

## Release status

The [Windows release](https://github.com/zyrexdz/proxy-scraper-checker/releases/latest)
comes from a tagged commit. This page describes `main`, which also includes
[unreleased changes](CHANGELOG.md#unreleased). The version shown in the
terminal can differ from the package metadata. Include the tag or commit
when reporting a problem.

Two known issues affect `main`:

- **Scrape only** can stop when the first nonempty list reaches the file writer.
- **SOCKS4 and SOCKS5** checks can stop with `Session is closed` during HTTPS
  verification, even after a successful handshake.

## Terminal preview

The numbered menu appears when arrow-key input is unavailable.

```text
1  Scrape and check  download fresh proxies and test them
2  Scrape only       just download, no testing
3  Check a file      test a list you already have
4  Providers         all
5  More options      protocols, output, strictness, filter, tags
6  Quit
```

Choose **Quit** to exit. Escape does not reliably cancel the top-level menu.

## Output files

A run can create several files in `output/run_<date>_<time>/`. The date in a
filename helps distinguish a final export from a running log.

| Example | What it contains |
| --- | --- |
| `raw_http.txt` | Unchecked records from a source, if the raw write succeeds. |
| `results.jsonl` | Preliminary results, one JSON object per line. |
| `working_http.txt` | Preliminary addresses when TXT output is selected. |
| `working_all_2026-12-18.json` | A dated export written at the end of a run. |

**Why do the numbers differ?** The running log is written before the latency
limit, optional site filters and tags are applied. A row can appear there but
not in the final export. Scrape-only records are never verified, regardless
of the filename. An interrupted run may leave incomplete files.

### Reading the results

- **Last known** is a historical count of parsed rows. Lists can overlap or
  go stale. It is not a count of working addresses or a provider rating.
- **Latency** is the fastest recorded sample, not an average. A result can
  have only one successful sample.
- **Country** refers to the listed address, which may differ from the exit
  address. A blank means no country was recorded.
- **Anonymity** describes selected headers from a test request. Even the
  highest label does not establish that your identity is protected.

## Privacy

Use only endpoints you have permission to test. Public proxies are untrusted.
Do not send account credentials or sensitive traffic through them.

Source downloads on `main` do not verify TLS certificates. Treat downloaded
lists as untrusted input. Some checks contact third-party services over HTTP.
Optional country lookup sends addresses to [IP-API](https://ip-api.com/docs/api:batch),
whose free endpoint does not allow commercial use.

## Local setup

From the directory containing `main.py`, use a Python 3.9+ virtual environment.
These commands display the version and help without starting a proxy check.

```bash
python -m pip install -r requirements.txt
python main.py --version
python main.py --help
```

### Settings file

Zyre looks for `config.toml` in the current working directory. The reader
supports a subset of TOML. Keep lists on a single line. For example:

```toml
[output]
formats = ["txt", "json"]
out_dir = "output"

[enrichment]
anonymity = false
geo = false
```

Environment variables beginning with `ZPS_` override file settings. For
example, `ZPS_OUTPUT_FORMATS="txt,json"` selects two output formats.

## Contributing

Install the development dependencies in a virtual environment, then run the
same checks used by [CI](.github/workflows/ci.yml):

```bash
python -m pip install -e ".[dev]"
python -m pytest
ruff check proxy_scraper tests
mypy proxy_scraper
```

The [test fixtures](tests/conftest.py) replace address discovery and HTTPS
verification by default. Passing tests do not establish that the full HTTPS
check or the published executable works.

When [reporting a bug](https://github.com/zyrexdz/proxy-scraper-checker/issues),
include your operating system, tag or commit, menu action, expected result and
a redacted error message. Use synthetic examples instead of real addresses.

## License

[MIT](LICENSE)
