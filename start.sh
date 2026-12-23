#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"

if [ -x "venv/bin/python" ]; then
    PY="venv/bin/python"
else
    PY="${PYTHON_BIN:-python3}"
fi

if ! "$PY" -c "import aiohttp, aiohttp_socks, rich, proxy_scraper.config" >/dev/null 2>&1; then
    echo "Installing dependencies..."
    "$PY" -m pip install -q -r requirements.txt
fi

exec "$PY" main.py "$@"