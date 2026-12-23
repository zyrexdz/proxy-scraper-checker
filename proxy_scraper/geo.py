from __future__ import annotations

import asyncio
from collections.abc import Iterable

import aiohttp

_BATCH_URL = "http://ip-api.com/batch"
_FIELDS = "status,countryCode,query"
_BATCH_SIZE = 100
_RATE_LIMIT_PER_MINUTE = 15


class _RateLimiter:
    def __init__(self, rate_per_minute: int) -> None:
        self._interval = 60.0 / max(1, rate_per_minute)
        self._lock = asyncio.Lock()
        self._next_at = 0.0

    async def acquire(self) -> None:
        async with self._lock:
            loop = asyncio.get_running_loop()
            now = loop.time()
            wait = self._next_at - now
            self._next_at = max(now, self._next_at) + self._interval
        if wait > 0:
            await asyncio.sleep(wait)

    async def defer(self, seconds: float) -> None:
        async with self._lock:
            self._next_at = max(self._next_at, asyncio.get_running_loop().time() + seconds)


class _Quota:
    def __init__(self) -> None:
        self.exhausted = False


def _header_int(resp: aiohttp.ClientResponse, name: str) -> int | None:
    headers = getattr(resp, "headers", None) or {}
    raw = headers.get(name)
    if raw is None:
        return None
    try:
        return int(raw)
    except ValueError:
        return None


async def _one_batch(
    session: aiohttp.ClientSession,
    ips: list[str],
    *,
    limiter: _RateLimiter | None = None,
    quota: _Quota | None = None,
) -> dict[str, str]:
    try:
        async with session.post(
            _BATCH_URL,
            json=ips,
            params={"fields": _FIELDS},
            timeout=aiohttp.ClientTimeout(total=20),
        ) as resp:
            remaining = _header_int(resp, "X-Rl")
            ttl = _header_int(resp, "X-Ttl")
            if resp.status == 429:
                if quota is not None:
                    quota.exhausted = True
                if limiter is not None:
                    await limiter.defer(max(60.0, float(ttl or 60)))
                return {}
            if resp.status != 200:
                return {}
            if remaining is not None and remaining <= 0:
                if quota is not None:
                    quota.exhausted = True
                if limiter is not None:
                    await limiter.defer(max(60.0, float(ttl or 60)))
            data = await resp.json()
    except (aiohttp.ClientError, asyncio.TimeoutError, ValueError):
        return {}

    out: dict[str, str] = {}
    for entry in data or []:
        if isinstance(entry, dict) and entry.get("status") == "success":
            ip = entry.get("query", "")
            cc = entry.get("countryCode", "")
            if ip and cc:
                out[ip] = cc
    return out


async def lookup_countries(ips: Iterable[str], *, concurrency: int = 2) -> dict[str, str]:
    ip_list = list(dict.fromkeys(ips))
    if not ip_list:
        return {}

    chunks = [ip_list[i : i + _BATCH_SIZE] for i in range(0, len(ip_list), _BATCH_SIZE)]
    sem = asyncio.Semaphore(max(1, concurrency))
    limiter = _RateLimiter(_RATE_LIMIT_PER_MINUTE)
    quota = _Quota()
    out: dict[str, str] = {}

    async with aiohttp.ClientSession() as session:

        async def run(chunk: list[str]) -> dict[str, str]:
            async with sem:
                if quota.exhausted:
                    return {}
                await limiter.acquire()
                if quota.exhausted:
                    return {}
                return await _one_batch(session, chunk, limiter=limiter, quota=quota)

        results = await asyncio.gather(*(run(c) for c in chunks))
        for r in results:
            out.update(r)
    return out
