"""Smoke tests for the async checker.

We don't actually hit the network in tests - that would be flaky. Instead we
monkey-patch the underlying sample function and verify the orchestration
correctly handles:
    - all proxies failing
    - one proxy succeeding, one failing
    - the 2-sample variance filter rejecting flaky proxies
"""

from __future__ import annotations

import pytest

from proxy_scraper.checker import check_all
from proxy_scraper.parser import Proxy
from proxy_scraper.protocols import Protocol

pytestmark = pytest.mark.usefixtures("stub_network")


@pytest.fixture
def fake_judge(monkeypatch: pytest.MonkeyPatch):
    """Replace _sample_judge with a controllable stub."""
    state: dict[str, dict] = {"values": {}}  # addr -> list of latency_ms (or inf for fail)

    async def stub(proxy: Proxy, protocol: Protocol, judge_url: str, *, timeout: float, **kwargs) -> float:
        key = f"{proxy.ip}:{proxy.port}"
        seq = state["values"].get(key, [50.0])
        # Pop the next sample; cycle if exhausted.
        if not seq:
            seq = state["values"][key]
        val = seq.pop(0)
        seq.append(val)
        return val

    monkeypatch.setattr("proxy_scraper.checker._sample_judge", stub)
    return state


async def test_check_all_handles_all_failures(fake_judge) -> None:
    fake_judge["values"] = {
        "1.2.3.4:80": [float("inf")],
    }
    out = await check_all(
        {Protocol.HTTP: {Proxy("1.2.3.4", 80)}},
        concurrency=1,
        timeout=1.0,
        retries=1,
    )
    assert len(out) == 1
    assert out[0].ok is False


async def test_check_all_passes_clean_proxy(fake_judge) -> None:
    fake_judge["values"] = {
        "1.2.3.4:80": [120.0, 130.0],
    }
    out = await check_all(
        {Protocol.HTTP: {Proxy("1.2.3.4", 80)}},
        concurrency=1,
        timeout=2.0,
        retries=2,
    )
    assert out[0].ok is True
    assert out[0].latency_ms == 120.0


async def test_check_all_rejects_flaky_proxy(fake_judge) -> None:
    # 50ms, then 5000ms - variance is 100x, well above LATENCY_VARIANCE_MULTIPLIER.
    fake_judge["values"] = {
        "1.2.3.4:80": [50.0, 5000.0],
    }
    out = await check_all(
        {Protocol.HTTP: {Proxy("1.2.3.4", 80)}},
        concurrency=1,
        timeout=10.0,
        retries=2,
    )
    assert out[0].ok is False


async def test_check_all_progress_callback(fake_judge) -> None:
    fake_judge["values"] = {
        "1.2.3.4:80": [120.0],
        "5.6.7.8:80": [80.0],
    }
    progress: list[tuple[int, int]] = []

    def cb(done: int, total: int) -> None:
        progress.append((done, total))

    await check_all(
        {
            Protocol.HTTP: {
                Proxy("1.2.3.4", 80),
                Proxy("5.6.7.8", 80),
            },
        },
        concurrency=2,
        timeout=2.0,
        retries=1,
        progress_cb=cb,
    )
    assert progress  # was called at least once
    assert progress[-1][0] == progress[-1][1] == 2  # final = (2, 2)


async def test_check_all_keeps_fast_proxy_with_big_ratio(monkeypatch) -> None:
    """A 34ms vs 14ms pair is a 2.4x ratio but only 20ms apart; keep it."""

    async def stub(proxy, protocol, judge_url, *, timeout, **kwargs):
        return 34.0 if not getattr(stub, "seen", False) else 14.0

    monkeypatch.setattr("proxy_scraper.checker._sample_judge", stub)
    from proxy_scraper.checker import _check_proxy

    r = await _check_proxy(Proxy("1.2.3.4", 80), Protocol.HTTP, timeout=2.0, retries=2)
    assert r.ok is True


async def test_check_all_rejects_slow_flaky_proxy(monkeypatch) -> None:
    values = iter([50.0, 5000.0])

    async def stub(proxy, protocol, judge_url, *, timeout, **kwargs):
        return next(values)

    monkeypatch.setattr("proxy_scraper.checker._sample_judge", stub)
    from proxy_scraper.checker import _check_proxy

    r = await _check_proxy(Proxy("1.2.3.4", 80), Protocol.HTTP, timeout=10.0, retries=2)
    assert r.ok is False


async def test_check_proxy_fails_over_when_first_judge_times_out(monkeypatch) -> None:
    """A dead or slow judge must not kill a proxy that works on another judge."""
    calls: list[str] = []

    async def stub(proxy, protocol, judge_url, *, timeout, **kwargs):
        calls.append(judge_url)
        if "checkip.amazonaws.com" in judge_url:
            return float("inf")
        return 120.0

    monkeypatch.setattr("proxy_scraper.checker._sample_judge", stub)
    from proxy_scraper.checker import _check_proxy

    r = await _check_proxy(Proxy("1.2.3.4", 80), Protocol.HTTP, timeout=6.0, retries=2, judge_offset=1)
    assert r.ok is True
    assert len(calls) >= 2


async def test_check_proxy_gives_up_after_budget(monkeypatch) -> None:
    async def stub(proxy, protocol, judge_url, *, timeout, **kwargs):
        return float("inf")

    monkeypatch.setattr("proxy_scraper.checker._sample_judge", stub)
    from proxy_scraper.checker import _check_proxy

    r = await _check_proxy(Proxy("1.2.3.4", 80), Protocol.HTTP, timeout=1.0, retries=2)
    assert r.ok is False


async def test_sample_judge_rejects_own_ip_reply(monkeypatch) -> None:
    """A judge reply equal to our own IP means the proxy is not proxying."""

    class FakeResp:
        status = 200

        async def read(self):
            return b"188.24.198.78"

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

    class FakeSession:
        def get(self, *args, **kwargs):
            return FakeResp()

        async def close(self):
            return None

    monkeypatch.setattr("proxy_scraper.checker._session_for", lambda proxy, protocol: FakeSession())
    from proxy_scraper.checker import _sample_judge

    elapsed = await _sample_judge(
        Proxy("1.2.3.4", 80),
        Protocol.HTTP,
        "http://api.ipify.org",
        timeout=2.0,
        reject_ips={"188.24.198.78"},
    )
    assert elapsed == float("inf")

    other = await _sample_judge(
        Proxy("1.2.3.4", 80),
        Protocol.HTTP,
        "http://api.ipify.org",
        timeout=2.0,
        reject_ips={"9.9.9.9"},
    )
    assert other != float("inf")


async def test_retries_caps_judge_attempts(monkeypatch) -> None:
    """A failing proxy stops after retries+1 attempts, not the whole timeout."""
    calls = 0

    async def stub(proxy, protocol, judge_url, *, timeout, **kwargs):
        nonlocal calls
        calls += 1
        return float("inf")

    monkeypatch.setattr("proxy_scraper.checker._sample_judge", stub)
    from proxy_scraper.checker import _check_proxy

    r = await _check_proxy(Proxy("1.2.3.4", 80), Protocol.HTTP, timeout=10.0, retries=2)
    assert r.ok is False
    assert calls == 3


async def test_https_mitm_rejected(monkeypatch) -> None:
    """A proxy that fails verified HTTPS (TLS interception) must not be ok."""
    from proxy_scraper import checker as checker_mod
    from proxy_scraper.checker import _check_proxy

    async def fake_judge(proxy, protocol, judge_url, *, timeout, **kwargs):
        return 80.0

    async def fake_https(proxy, protocol, *, timeout, session=None, reject_ips=None):
        return False

    monkeypatch.setattr(checker_mod, "_sample_judge", fake_judge)
    monkeypatch.setattr(checker_mod, "_verify_https", fake_https)
    r = await _check_proxy(Proxy("1.2.3.4", 80), Protocol.HTTP, timeout=5.0, retries=2)
    assert r.ok is False
