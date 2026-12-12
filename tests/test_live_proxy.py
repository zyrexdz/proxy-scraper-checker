"""End-to-end checks against tiny in-process HTTP / SOCKS4 / SOCKS5 proxies."""

from __future__ import annotations

import asyncio
import contextlib

import pytest

from proxy_scraper import anonymity, checker, filter
from proxy_scraper.cli import _apply_preset, build_parser
from proxy_scraper.parser import Proxy
from proxy_scraper.protocols import Protocol

EXIT_IP = b"93.184.216.34"
JUDGE = "http://localhost:9/"  # nothing listens here: only a proxied request can succeed


async def _reply(reader, writer, body: bytes) -> None:
    await reader.readuntil(b"\r\n\r\n")
    writer.write(b"HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Length: %d\r\n\r\n%s" % (len(body), body))
    await writer.drain()


async def _http(reader, writer):
    await _reply(reader, writer, EXIT_IP)


async def _socks5(reader, writer):
    _, count = await reader.readexactly(2)
    await reader.readexactly(count)
    writer.write(b"\x05\x00")
    head = await reader.readexactly(4)
    size = 4 if head[3] == 1 else (await reader.readexactly(1))[0]
    await reader.readexactly(size + 2)
    writer.write(b"\x05\x00\x00\x01" + bytes(6))
    await _reply(reader, writer, EXIT_IP)


async def _socks4(reader, writer):
    head = await reader.readexactly(8)
    await reader.readuntil(b"\x00")
    if head[4:7] == b"\x00\x00\x00":  # SOCKS4a: plain SOCKS4 servers reject it
        writer.write(b"\x00\x5b" + bytes(6))
        return
    writer.write(b"\x00\x5a" + bytes(6))
    await _reply(reader, writer, EXIT_IP)


async def _rejecting(reader, writer):
    await reader.read(3)
    writer.write(b"\x05\xff")


@contextlib.asynccontextmanager
async def serve(handler):
    async def safe(reader, writer):
        with contextlib.suppress(Exception):
            await handler(reader, writer)
        writer.close()

    server = await asyncio.start_server(safe, "127.0.0.1", 0)
    async with server:
        yield Proxy("127.0.0.1", server.sockets[0].getsockname()[1])


@pytest.mark.parametrize(
    "protocol,handler",
    [(Protocol.HTTP, _http), (Protocol.SOCKS4, _socks4), (Protocol.SOCKS5, _socks5)],
)
async def test_working_proxy_is_accepted(monkeypatch, protocol, handler):
    monkeypatch.setattr(checker, "JUDGES", (JUDGE,))
    async with serve(handler) as proxy:
        results = await checker.check_all(
            {protocol: {proxy}}, timeout=3.0, tcp_prefilter_enabled=True
        )
    assert [r.ok for r in results] == [True]


async def test_rejected_socks_handshake_does_not_crash_the_run(monkeypatch):
    monkeypatch.setattr(checker, "JUDGES", (JUDGE,))
    async with serve(_rejecting) as proxy:
        results = await checker.check_all({Protocol.SOCKS5: {proxy}}, timeout=3.0)
    assert [r.ok for r in results] == [False]


async def test_http_anonymity_and_target_filter_go_through_the_proxy(monkeypatch):
    seen = []

    async def handler(reader, writer):
        seen.append(True)
        await _reply(reader, writer, b'{"headers": {}}')

    monkeypatch.setattr(anonymity, "_HEADER_PROBE_URL", JUDGE)
    async with serve(handler) as proxy:
        headers = await anonymity._headers_via_proxy(proxy, Protocol.HTTP)
        reached = await filter._test_one(
            proxy.to_url(Protocol.HTTP), filter.TargetSite("t", JUDGE), timeout=3.0
        )
    assert headers == {} and reached and len(seen) == 2


def test_cli_keeps_preset_tcp_prefilter_and_can_disable_it():
    parse = build_parser().parse_args
    assert _apply_preset(parse([]))["tcp_prefilter"] is True
    assert _apply_preset(parse(["--no-tcp-prefilter"]))["tcp_prefilter"] is False
