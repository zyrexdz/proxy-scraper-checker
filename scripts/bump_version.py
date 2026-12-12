#!/usr/bin/env python3
"""Bump project version in lockstep across the repo.

Updates:
  - proxy_scraper/__init__.py  (__version__)
  - pyproject.toml             (version = "...")
  - README.md                  (**Latest:** `vX.Y.Z`) when present
  - CHANGELOG.md               inserts ## [X.Y.Z] — YYYY-MM-DD if missing

Usage:
  python scripts/bump_version.py patch          # 3.3.0 -> 3.3.1
  python scripts/bump_version.py minor          # 3.3.0 -> 3.4.0
  python scripts/bump_version.py major          # 3.3.0 -> 4.0.0
  python scripts/bump_version.py 3.4.0          # set exact
  python scripts/bump_version.py patch --tag    # also git commit + annotated tag
  python scripts/bump_version.py --show         # print current only
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INIT = ROOT / "proxy_scraper" / "__init__.py"
PYPROJECT = ROOT / "pyproject.toml"
README = ROOT / "README.md"
CHANGELOG = ROOT / "CHANGELOG.md"

VERSION_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)(?:([a-zA-Z0-9.-]+))?$")


def parse_version(s: str) -> tuple[int, int, int, str]:
    m = VERSION_RE.match(s.strip())
    if not m:
        raise SystemExit(f"invalid version: {s!r} (want MAJOR.MINOR.PATCH)")
    major, minor, patch, pre = m.groups()
    return int(major), int(minor), int(patch), pre or ""


def format_version(parts: tuple[int, int, int, str]) -> str:
    major, minor, patch, pre = parts
    base = f"{major}.{minor}.{patch}"
    return f"{base}{pre}" if pre else base


def read_current() -> str:
    text = INIT.read_text(encoding="utf-8")
    m = re.search(r'__version__\s*=\s*["\']([^"\']+)["\']', text)
    if not m:
        raise SystemExit(f"__version__ not found in {INIT}")
    return m.group(1)


def bump(parts: tuple[int, int, int, str], kind: str) -> tuple[int, int, int, str]:
    major, minor, patch, _pre = parts
    if kind == "major":
        return major + 1, 0, 0, ""
    if kind == "minor":
        return major, minor + 1, 0, ""
    if kind == "patch":
        return major, minor, patch + 1, ""
    raise SystemExit(f"unknown bump kind: {kind}")


def replace_file(path: Path, pattern: str, repl: str, flags: int = 0) -> bool:
    text = path.read_text(encoding="utf-8")
    new, n = re.subn(pattern, repl, text, count=1, flags=flags)
    if n == 0:
        return False
    path.write_text(new, encoding="utf-8")
    return True


def update_init(version: str) -> None:
    ok = replace_file(
        INIT,
        r'(__version__\s*=\s*)["\'][^"\']+["\']',
        rf'\1"{version}"',
    )
    if not ok:
        raise SystemExit(f"failed to update {INIT}")


def update_pyproject(version: str) -> None:
    ok = replace_file(
        PYPROJECT,
        r'(?m)^(version\s*=\s*)["\'][^"\']+["\']',
        rf'\1"{version}"',
    )
    if not ok:
        raise SystemExit(f"failed to update {PYPROJECT}")


def update_readme(version: str) -> None:
    if not README.exists():
        return
    text = README.read_text(encoding="utf-8")
    # **Latest:** `v3.3.0`  or **Latest:** v3.3.0
    new, n = re.subn(
        r"(\*\*Latest:\*\*\s*`?v?)(\d+\.\d+\.\d+(?:[a-zA-Z0-9.-]+)?)(`?)",
        rf"\g<1>{version}\g<3>",
        text,
        count=1,
    )
    if n:
        README.write_text(new, encoding="utf-8")
        return
    # soft fallback: first lone vX.Y.Z under title area — skip if ambiguous
    print("note: README has no **Latest:** line; left unchanged", file=sys.stderr)


def update_changelog(version: str) -> None:
    if not CHANGELOG.exists():
        return
    text = CHANGELOG.read_text(encoding="utf-8")
    heading = f"## [{version}]"
    if heading in text:
        return
    today = date.today().isoformat()
    block = (
        f"## [{version}] — {today}\n\n"
        f"### Changed\n"
        f"- Version bump to `{version}`.\n\n"
    )
    # insert after the intro (after first blank line following title)
    m = re.search(r"(# Changelog\n(?:.*?\n)*?\n)", text, flags=re.DOTALL)
    if m:
        insert_at = m.end()
        text = text[:insert_at] + block + text[insert_at:]
    else:
        text = block + text
    CHANGELOG.write_text(text, encoding="utf-8")


def git(*args: str) -> None:
    subprocess.check_call(["git", *args], cwd=ROOT)


def main() -> None:
    p = argparse.ArgumentParser(description="Bump Zyre version across the repo")
    p.add_argument(
        "target",
        nargs="?",
        help="patch | minor | major | X.Y.Z",
    )
    p.add_argument("--show", action="store_true", help="print current version and exit")
    p.add_argument(
        "--tag",
        action="store_true",
        help="git add, commit, and create annotated tag vX.Y.Z",
    )
    p.add_argument(
        "--message",
        "-m",
        default="",
        help="optional commit/tag message body",
    )
    p.add_argument(
        "--no-changelog",
        action="store_true",
        help="do not insert a CHANGELOG stub",
    )
    args = p.parse_args()

    current = read_current()
    if args.show or not args.target:
        if args.show or not args.target:
            print(current)
            if not args.target:
                if not args.show:
                    p.print_help()
                    raise SystemExit(0)
            return

    kind = args.target.lower()
    if kind in {"patch", "minor", "major"}:
        new = format_version(bump(parse_version(current), kind))
    else:
        new = format_version(parse_version(args.target))

    if new == current:
        print(f"already at {current}")
        return

    update_init(new)
    update_pyproject(new)
    update_readme(new)
    if not args.no_changelog:
        update_changelog(new)

    print(f"{current} -> {new}")

    if args.tag:
        files = [str(INIT.relative_to(ROOT)), str(PYPROJECT.relative_to(ROOT))]
        if README.exists():
            files.append(str(README.relative_to(ROOT)))
        if CHANGELOG.exists() and not args.no_changelog:
            files.append(str(CHANGELOG.relative_to(ROOT)))
        msg = args.message or f"chore(release): bump version to {new}"
        git("add", *files)
        git("commit", "-m", msg)
        git("tag", "-a", f"v{new}", "-m", args.message or f"v{new}")
        print(f"committed and tagged v{new}")
        print("push with:  git push origin HEAD && git push origin v" + new)


if __name__ == "__main__":
    main()
