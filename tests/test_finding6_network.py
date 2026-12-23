"""Finding 6: real HTTPS certificate decisions plus mixed/timeout/cancel runs.

These tests build local TLS servers with certificates generated on the fly by
the ``openssl`` CLI (no private keys are stored in the repository). The
checker's real ``_verify_https`` code runs; only the trust store (a connector
that trusts the test CA) and the judge URL are pointed at the local server.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import shutil
import ssl
import subprocess
from pathlib import Path

import aiohttp
import pytest

from proxy_scraper import checker, cli
from proxy_scraper.checker import CheckResult
from proxy_scraper.parser import Proxy
from proxy_scraper.protocols import Protocol

EXIT_IP = b"93.184.216.34"


def _openssl(*args: str, cwd: Path) -> None:
    result = subprocess.run(["openssl", *args], cwd=str(cwd), capture_output=True, text=True, check=False)
    if result.returncode != 0:
        pytest.skip(f"openssl cannot create test certificates: {result.stderr[:200]}")


@pytest.fixture
def tls_certs(tmp_path: Path) -> dict[str, Path]:
    if shutil.which("openssl") is None:
        pytest.skip("openssl is required for the local TLS certificate test")
    ca_key = tmp_path / "ca_private.pem"
    ca_cert = tmp_path / "ca.pem"
    server_key = tmp_path / "server_private.pem"
    server_csr = tmp_path / "server.csr"
    server_cert = tmp_path / "server.pem"
    mitm_key = tmp_path / "mitm_private.pem"
    mitm_cert = tmp_path / "mitm.pem"
    ext = tmp_path / "server.ext"
    ext.write_text(
        "subjectAltName=DNS:localhost,IP:127.0.0.1\nextendedKeyUsage=serverAuth\n", encoding="utf-8"
    )

    _openssl(
        "req",
        "-x509",
        "-newkey",
        "rsa:2048",
        "-nodes",
        "-keyout",
        str(ca_key),
        "-out",
        str(ca_cert),
        "-days",
        "3650",
        "-subj",
        "/CN=Zyre Test CA",
        cwd=tmp_path,
    )
    _openssl(
        "req",
        "-newkey",
        "rsa:2048",
        "-nodes",
        "-keyout",
        str(server_key),
        "-out",
        str(server_csr),
        "-subj",
        "/CN=localhost",
        cwd=tmp_path,
    )
    _openssl(
        "x509",
        "-req",
        "-in",
        str(server_csr),
        "-CA",
        str(ca_cert),
        "-CAkey",
        str(ca_key),
        "-CAcreateserial",
        "-out",
        str(server_cert),
        "-days",
        "3650",
        "-extfile",
        str(ext),
        cwd=tmp_path,
    )
    _openssl(
        "req",
        "-x509",
        "-newkey",
        "rsa:2048",
        "-nodes",
        "-keyout",
        str(mitm_key),
        "-out",
        str(mitm_cert),
        "-days",
        "3650",
        "-subj",
        "/CN=localhost",
        "-addext",
        "subjectAltName=DNS:localhost,IP:127.0.0.1",
        cwd=tmp_path,
    )
    return {
        "ca": ca_cert,
        "server_cert": server_cert,
        "server_key": server_key,
        "mitm_cert": mitm_cert,
        "mitm_key": mitm_key,
    }


@contextlib.asynccontextmanager
async def tls_http_server(cert: Path, key: Path):
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(str(cert), str(key))

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            await reader.readuntil(b"\r\n\r\n")
            writer.write(
                b"HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\nConnection: close\r\n"
                b"Content-Length: %d\r\n\r\n%s" % (len(EXIT_IP), EXIT_IP)
            )
            await writer.drain()
        except (OSError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
            pass
        finally:
            writer.close()
            with contextlib.suppress(Exception):
                await writer.wait_closed()

    server = await asyncio.start_server(handle, "127.0.0.1", 0, ssl=ctx)
    async with server:
        yield server.sockets[0].getsockname()[1]


@contextlib.asynccontextmanager
async def connect_proxy(backend_port: int):
    """Minimal CONNECT proxy that always forwards to one local backend."""

    async def pipe(src: asyncio.StreamReader, dst: asyncio.StreamWriter) -> None:
        try:
            while True:
                chunk = await src.read(65536)
                if not chunk:
                    break
                dst.write(chunk)
                await dst.drain()
        except (OSError, asyncio.CancelledError, ConnectionError):
            pass
        finally:
            with contextlib.suppress(OSError):
                dst.write_eof()

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        upstream_writer: asyncio.StreamWriter | None = None
        try:
            head = await reader.readuntil(b"\r\n\r\n")
            if not head.startswith(b"CONNECT "):
                writer.write(b"HTTP/1.1 405 Method Not Allowed\r\nContent-Length: 0\r\n\r\n")
                await writer.drain()
                return
            upstream_reader, upstream_writer = await asyncio.open_connection("127.0.0.1", backend_port)
            writer.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
            await writer.drain()
            await asyncio.gather(
                pipe(reader, upstream_writer),
                pipe(upstream_reader, writer),
                return_exceptions=True,
            )
        except (OSError, asyncio.IncompleteReadError, asyncio.CancelledError):
            pass
        finally:
            if upstream_writer is not None:
                upstream_writer.close()
                with contextlib.suppress(Exception):
                    await upstream_writer.wait_closed()
            writer.close()
            with contextlib.suppress(Exception):
                await writer.wait_closed()

    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    async with server:
        yield server.sockets[0].getsockname()[1]


async def test_real_https_verification_accepts_good_proxy_and_rejects_interceptor(
    tls_certs: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    trusted_ctx = ssl.create_default_context(cafile=str(tls_certs["ca"]))

    def session_for(proxy: Proxy, protocol: Protocol) -> aiohttp.ClientSession:
        return aiohttp.ClientSession(connector=aiohttp.TCPConnector(ssl=trusted_ctx))

    async def fake_sample(*args: object, **kwargs: object) -> float:
        return 80.0

    monkeypatch.setattr(checker, "_session_for", session_for)
    monkeypatch.setattr(checker, "_sample_judge", fake_sample)

    async with (
        tls_http_server(tls_certs["server_cert"], tls_certs["server_key"]) as good_backend,
        tls_http_server(tls_certs["mitm_cert"], tls_certs["mitm_key"]) as bad_backend,
        connect_proxy(good_backend) as good_proxy_port,
        connect_proxy(bad_backend) as bad_proxy_port,
    ):
        monkeypatch.setattr(checker, "HTTPS_JUDGE", f"https://localhost:{good_backend}/")
        good_proxy = Proxy("127.0.0.1", good_proxy_port)
        assert await checker._verify_https(good_proxy, Protocol.HTTP, timeout=3.0) is True
        good = await checker._check_proxy(good_proxy, Protocol.HTTP, timeout=5.0, retries=2)
        assert good.ok is True and good.reason == "ok"

        # A TLS-intercepting proxy presents its own certificate, which is not
        # signed by the trusted CA, so the real handshake must fail.
        monkeypatch.setattr(checker, "HTTPS_JUDGE", f"https://localhost:{bad_backend}/")
        bad_proxy = Proxy("127.0.0.1", bad_proxy_port)
        assert await checker._verify_https(bad_proxy, Protocol.HTTP, timeout=3.0) is False
        bad = await checker._check_proxy(bad_proxy, Protocol.HTTP, timeout=5.0, retries=2)
        assert bad.ok is False and bad.reason == "tls"


async def test_check_all_handles_mixed_results_and_enforces_timeout(
    stub_network, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fake_sample(proxy: Proxy, protocol: Protocol, judge_url: str, *, timeout: float, **kw):
        if proxy.ip == "1.1.1.1":
            return 30.0
        if proxy.ip == "2.2.2.2":
            return float("inf")
        await asyncio.sleep(10)
        return 50.0

    monkeypatch.setattr(checker, "_sample_judge", fake_sample)
    proxies = {Protocol.HTTP: {Proxy("1.1.1.1", 80), Proxy("2.2.2.2", 80), Proxy("3.3.3.3", 80)}}
    seen: list[CheckResult] = []
    progress: list[tuple[int, int]] = []
    loop = asyncio.get_running_loop()
    started = loop.time()
    results = await checker.check_all(
        proxies,
        concurrency=3,
        timeout=0.6,
        retries=1,
        progress_cb=lambda done, total: progress.append((done, total)),
        on_result=seen.append,
    )
    elapsed = loop.time() - started
    by_ip = {r.proxy.ip: r for r in results}
    assert set(by_ip) == {"1.1.1.1", "2.2.2.2", "3.3.3.3"}
    assert by_ip["1.1.1.1"].ok is True
    assert by_ip["2.2.2.2"].ok is False and by_ip["2.2.2.2"].reason == "no_answer"
    assert by_ip["3.3.3.3"].ok is False and by_ip["3.3.3.3"].reason == "no_answer"
    assert len(seen) == 3 and progress[-1] == (3, 3)
    assert elapsed < 4.0


async def test_check_all_cancellation_stops_workers_and_closes_shared_session(
    stub_network, monkeypatch: pytest.MonkeyPatch
) -> None:
    started = asyncio.Event()
    entered = {"count": 0}
    cancelled = {"count": 0}

    async def fake_sample(*args: object, **kwargs: object) -> float:
        entered["count"] += 1
        if entered["count"] == 2:
            started.set()
        try:
            await asyncio.sleep(10)
        except asyncio.CancelledError:
            cancelled["count"] += 1
            raise
        return 50.0

    created: list[aiohttp.ClientSession] = []
    real_session = aiohttp.ClientSession

    def make_session(*args: object, **kwargs: object) -> aiohttp.ClientSession:
        session = real_session(*args, **kwargs)
        created.append(session)
        return session

    monkeypatch.setattr(checker, "_sample_judge", fake_sample)
    monkeypatch.setattr(checker.aiohttp, "ClientSession", make_session)

    proxies = {Protocol.HTTP: {Proxy("1.1.1.1", 80), Proxy("2.2.2.2", 80)}}
    task = asyncio.create_task(checker.check_all(proxies, concurrency=2, timeout=5.0, retries=1))
    await asyncio.wait_for(started.wait(), timeout=1.0)
    before = set(asyncio.all_tasks())
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert cancelled["count"] == 2
    assert created and all(session.closed for session in created)
    assert asyncio.all_tasks() <= before


async def test_failed_row_does_not_prevent_finalization(
    tmp_path: Path, stub_network, monkeypatch: pytest.MonkeyPatch
) -> None:
    good = CheckResult(
        Proxy("1.1.1.1", 80), Protocol.HTTP, latency_ms=20.0, samples_ms=(20.0,), ok=True, reason="ok"
    )
    bad = CheckResult(Proxy("2.2.2.2", 80), Protocol.HTTP, samples_ms=(), ok=False, reason="no_answer")

    async def fake_check_all(proxies: object, **kwargs: object) -> list[CheckResult]:
        on_result = kwargs.get("on_result")
        for row in (good, bad):
            if callable(on_result):
                on_result(row)
        return [good, bad]

    monkeypatch.setattr(cli, "check_all", fake_check_all)
    args = cli.build_parser().parse_args(["--non-interactive", "--out-dir", str(tmp_path), "-f", "txt"])
    cfg = cli.Config.load(None)
    preset = {"timeout": 1.0, "max_latency_ms": 100.0, "retries": 1, "concurrency": 2, "prefilter": False}
    with cli.LiveWriter(tmp_path, ["txt"]) as writer:
        results = await cli._do_check(
            {Protocol.HTTP: {good.proxy, bad.proxy}},
            preset,
            show_dashboard=False,
            publish=writer.add,
        )
        code = await cli._finish(args, cfg, writer, [good, bad])
    assert code == 0 and [r.ok for r in results] == [True]
    state = json.loads((writer.dir / "run.json").read_text(encoding="utf-8"))
    assert state["status"] == "done"
    assert state["written"] == 1 and state["preliminary"] == 1
    assert any(path.name.startswith("working_http") for path in writer.dir.iterdir())
