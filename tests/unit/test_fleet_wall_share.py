"""A meeting's wall opened from another device (`fleet/wall_share.py`)."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from set_orch.fleet import wall_share as ws

OWN = "127.0.0.1:4210"


def _head(*lines: str) -> bytes:
    return "\r\n".join(["POST /api/input HTTP/1.1", *lines]).encode()


@pytest.mark.parametrize("url,port", [
    ("http://localhost:4210", 4210), ("http://127.0.0.1:4210/wall", 4210),
    ("http://10.0.0.5:80", None), ("http://localhost.example.com:80", None), ("https://localhost:4210", None),
    ("http://localhost:99999", None), ("http://localhost", None),
])
def test_only_a_wall_on_the_loopback_is_forwarded_to(url, port):
    assert ws.loopback_port(url) == port


@pytest.mark.parametrize("lines,why", [
    (["Host: evil.example:4210"], "unknown host"),
    ([], "unknown host"),
    ([f"Host: {OWN}", "Origin: https://evil.example"], "cross-origin"),
    ([f"Host: {OWN}", "Origin: null"], "cross-origin"),
    ([f"Host: {OWN}", "Transfer-Encoding: chunked"], "unsupported"),
    ([f"Host: {OWN}", "Content-Length: -1"], "unsupported"),
])
def test_requests_of_another_page_or_name_are_refused(lines, why):
    head, _, refused = ws.rewrite_head(_head(*lines), OWN, 5000)
    assert head is None and why in refused


def test_the_walls_own_page_passes_one_request_per_connection():
    head, length, _ = ws.rewrite_head(
        _head(f"Host: {OWN}", f"Origin: http://{OWN}", "Connection: keep-alive", "Content-Length: 7"), OWN, 5000)
    text = head.decode()
    assert length == 7 and text.startswith("POST /api/input HTTP/1.1\r\n") and text.endswith("\r\n\r\n")
    assert "host: localhost:5000" in text and "connection: close" in text and "keep-alive" not in text


async def _ask(address: str, head: str, body: bytes = b"") -> bytes:
    host, port = address.split(":")
    reader, writer = await asyncio.open_connection(host, int(port))
    writer.write(head.encode() + body)
    try:
        return await asyncio.wait_for(reader.read(), 5)
    finally:
        writer.close()


def test_a_wall_is_reachable_while_it_stands_and_only_then(monkeypatch):
    monkeypatch.setattr(ws, "tailnet_address", lambda: "127.0.0.1")
    monkeypatch.setattr(ws, "WATCH_SECONDS", 0.02)
    monkeypatch.setattr(ws, "_shares", {})
    got = []
    left = []

    async def wall(reader, writer):
        head = (await reader.readuntil(b"\r\n\r\n")).decode()
        if head.startswith("GET /events"):
            writer.write(b"HTTP/1.1 200 OK\r\n\r\ndata: 1\n\n")
            await writer.drain()
            await reader.read()             # an event stream ends when the browser leaves
            left.append(True)
        else:
            got.append((head, await reader.readexactly(4)))
            writer.write(b"HTTP/1.1 204 No Content\r\n\r\n")
        writer.close()

    async def run():
        server = await asyncio.start_server(wall, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        standing = [True]
        url = await ws.share("dir", f"http://localhost:{port}", lambda: standing[0])
        assert await ws.share("dir", f"http://localhost:{port}", lambda: True) == url
        own = url.removeprefix("http://").rstrip("/")
        assert own != f"127.0.0.1:{port}"   # that number is taken by the wall itself here

        answer = await _ask(own, f"POST /api/input HTTP/1.1\r\nHost: {own}\r\nContent-Length: 4\r\n\r\n", b"text")
        assert answer.startswith(b"HTTP/1.1 204") and got[0][1] == b"text"
        refused = await _ask(own, f"POST /api/input HTTP/1.1\r\nHost: {own}\r\nOrigin: http://evil\r\nContent-Length: 4\r\n\r\n", b"text")
        assert refused.startswith(b"HTTP/1.1 403") and len(got) == 1

        host, number = own.split(":")
        reader, writer = await asyncio.open_connection(host, int(number))
        writer.write(f"GET /events HTTP/1.1\r\nHost: {own}\r\n\r\n".encode())
        assert b"data: 1" in await asyncio.wait_for(reader.readuntil(b"data: 1\n\n"), 5)
        writer.close()
        for _ in range(100):
            if left:
                break
            await asyncio.sleep(0.02)
        assert left, "the wall must learn that the browser left"

        standing[0] = False
        for _ in range(100):
            if not ws._shares:
                break
            await asyncio.sleep(0.02)
        with pytest.raises(OSError):
            await asyncio.open_connection(host, int(number))
        server.close()

    asyncio.run(run())


@pytest.mark.parametrize("code,out,address", [
    (0, "100.104.0.9\n", "100.104.0.9"), (1, "Tailscale is stopped.\n", None), (0, "", None), (0, "203.0.113.4\n", None),
])
def test_the_address_is_the_one_tailscale_names(monkeypatch, code, out, address):
    monkeypatch.setattr(ws.subprocess, "run", lambda *_a, **_k: SimpleNamespace(returncode=code, stdout=out))
    assert ws.tailnet_address() == address


def test_without_a_tailnet_nothing_is_opened(monkeypatch):
    monkeypatch.setattr(ws, "tailnet_address", lambda: None)
    monkeypatch.setattr(ws, "_shares", {})
    with pytest.raises(ws.WallShareError, match="Tailscale"):
        asyncio.run(ws.share("dir", "http://localhost:4210", lambda: True))
