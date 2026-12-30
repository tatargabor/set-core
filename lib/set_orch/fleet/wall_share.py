"""The `set-copilot` wall of a meeting, opened from another device of the tailnet.

The wall listens on the host's loopback only, and its page asks for `/wall.js`, `/events` and
`/api/...` from the root of its address. So it cannot live under a path of the dashboard; and it
should not, because it serves project files, which must not run in the dashboard's origin.

Each wall gets a listener of its own on this machine's tailnet address, the network the dashboard
itself is reached over. It is opened when somebody clicks the link and closed with the wall. Every
request is checked: the wall has a write path (`/api/input`) and trusts whoever reaches it.
"""

from __future__ import annotations

import asyncio
import ipaddress
import logging
import subprocess
from typing import Callable, Dict, List, Optional, Set, Tuple
from urllib.parse import urlparse

logger = logging.getLogger(__name__)

LOOPBACK = {"localhost", "127.0.0.1", "::1"}
_TAILNET = ipaddress.ip_network("100.64.0.0/10")
_HEAD_LIMIT = 64 * 1024
_HEAD_SECONDS = 20.0
_BODY_LIMIT = 1024 * 1024
#: How often a listener looks whether its wall still stands.
WATCH_SECONDS = 3.0


class WallShareError(RuntimeError):
    """The wall cannot be opened from another device."""


def tailnet_address() -> Optional[str]:
    """This machine's own tailnet address, or None.

    Asked of Tailscale, never guessed from the interfaces: carriers use the same 100.64/10 range,
    and a wall opened there would be open to strangers.
    """
    try:
        out = subprocess.run(["tailscale", "ip", "-4"], capture_output=True, text=True, timeout=5, check=False)
        address = out.stdout.split()[0] if out.returncode == 0 and out.stdout.split() else ""
        return address if ipaddress.ip_address(address) in _TAILNET else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def loopback_port(wall_url: str) -> Optional[int]:
    """The port of a wall on this host's loopback. Nothing else is ever forwarded to."""
    parsed = urlparse(wall_url)
    try:
        return parsed.port if parsed.scheme == "http" and parsed.hostname in LOOPBACK else None
    except ValueError:
        return None


def rewrite_head(raw: bytes, own: str, port: int) -> Tuple[Optional[bytes], int, str]:
    """(head for the wall, length of the body, why it is refused)."""
    lines = raw.decode("latin-1").split("\r\n")
    headers: List[Tuple[str, str]] = []
    for line in lines[1:]:
        if line:
            name, _, value = line.partition(":")
            headers.append((name.strip().lower(), value.strip()))
    values: Dict[str, str] = dict(headers)
    # Another name for this address is a rebound one; another origin is somebody else's page.
    if values.get("host", "").lower() != own:
        return None, 0, "unknown host"
    if values.get("origin", f"http://{own}").lower() != f"http://{own}":
        return None, 0, "cross-origin request refused"
    length = values.get("content-length", "0")
    if "transfer-encoding" in values or not (length.isascii() and length.isdigit()) or int(length) > _BODY_LIMIT:
        return None, 0, "unsupported body"
    kept = [(n, v) for n, v in headers if n not in ("host", "connection", "keep-alive", "upgrade")]
    # One request per connection, so that no later one passes unchecked.
    kept += [("host", f"localhost:{port}"), ("connection", "close")]
    head = "\r\n".join([lines[0], *(f"{n}: {v}" for n, v in kept)]) + "\r\n\r\n"
    return head.encode("latin-1"), int(length), ""


def _refusal(status: str, text: str) -> bytes:
    body = f"{text}\n".encode()
    return (f"HTTP/1.1 {status}\r\nContent-Type: text/plain; charset=utf-8\r\n"
            f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n").encode() + body


async def _copy(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    while chunk := await reader.read(64 * 1024):
        writer.write(chunk)
        await writer.drain()


async def _until_closed(reader: asyncio.StreamReader) -> None:
    while await reader.read(1024):
        pass


class _Share:
    def __init__(self, port: int, still_there: Callable[[], bool]) -> None:
        self.port, self.still_there = port, still_there
        self.own = ""
        self.server: Optional[asyncio.Server] = None
        self.watch: Optional[asyncio.Task] = None
        self.connections: Set[asyncio.Task] = set()

    async def open(self, address: str) -> None:
        try:
            # The wall's own number when it is free: a tab stays valid when the link is opened again.
            self.server = await asyncio.start_server(self._serve, address, self.port, limit=_HEAD_LIMIT)
        except OSError:
            self.server = await asyncio.start_server(self._serve, address, 0, limit=_HEAD_LIMIT)
        self.own = f"{address}:{self.server.sockets[0].getsockname()[1]}"

    def close(self) -> None:
        if self.server is not None:
            self.server.close()
        for task in list(self.connections):
            task.cancel()

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        task = asyncio.current_task()
        assert task is not None
        self.connections.add(task)
        upstream: Optional[asyncio.StreamWriter] = None
        try:
            try:
                raw = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), _HEAD_SECONDS)
            except (asyncio.TimeoutError, asyncio.LimitOverrunError):
                return
            head, length, refused = rewrite_head(raw[:-4], self.own, self.port)
            if head is None:
                writer.write(_refusal("403 Forbidden", refused))
                await writer.drain()
                return
            body = await asyncio.wait_for(reader.readexactly(length), _HEAD_SECONDS)
            try:
                from_wall, upstream = await asyncio.open_connection("localhost", self.port)
            except OSError:
                writer.write(_refusal("502 Bad Gateway", "the wall is not running any more"))
                await writer.drain()
                return
            upstream.write(head + body)
            await upstream.drain()
            # The event stream never ends by itself: the browser leaving has to end it too.
            both = [asyncio.create_task(_copy(from_wall, writer)), asyncio.create_task(_until_closed(reader))]
            try:
                await asyncio.wait(both, return_when=asyncio.FIRST_COMPLETED)
            finally:
                for one in both:
                    one.cancel()
                await asyncio.gather(*both, return_exceptions=True)
        except (OSError, asyncio.IncompleteReadError, asyncio.TimeoutError):
            pass  # one side left
        finally:
            self.connections.discard(task)
            writer.close()
            if upstream is not None:
                upstream.close()


_shares: Dict[str, _Share] = {}
_opening = asyncio.Lock()


async def _watch(key: str, share: _Share) -> None:
    try:
        while await asyncio.to_thread(share.still_there):
            await asyncio.sleep(WATCH_SECONDS)
    finally:
        share.close()
        if _shares.get(key) is share:
            del _shares[key]
        logger.info("wall share: closed %s", share.own)


async def share(key: str, wall_url: str, still_there: Callable[[], bool]) -> str:
    """The wall's address for another device of the tailnet; the same one while the wall stands.

    `key` names the wall's runtime directory. `still_there` says whether the same wall still runs.
    """
    port = loopback_port(wall_url)
    if port is None:
        raise WallShareError("the wall's address is not on this host's loopback")
    async with _opening:
        known = _shares.get(key)
        if known is not None and known.port == port and known.watch is not None and not known.watch.done():
            return f"http://{known.own}/"
        address = await asyncio.to_thread(tailnet_address)
        if address is None:
            raise WallShareError("this host has no Tailscale address, so its wall opens only on the host")
        opened = _Share(port, still_there)
        try:
            await opened.open(address)
        except OSError as exc:
            raise WallShareError(f"could not open a port for the wall ({type(exc).__name__})") from exc
        opened.watch = asyncio.create_task(_watch(key, opened))
        _shares[key] = opened
        logger.info("wall share: port %d of the loopback is open at %s", port, opened.own)
        return f"http://{opened.own}/"
