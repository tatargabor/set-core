"""The owner service and the socket the dashboard reaches it through — task 5.8.

What is asserted here is the *decision logic*: what the daemon refuses, what the
client refuses to do on the caller's behalf, and whether the tail admits to
having lost bytes. The mechanism itself — that a real agent starts in a sibling
scope and does not freeze — was measured end to end on 2026-08-18 and is not
reproducible in a unit test:

    with the drain:     the child wrote 400 000 bytes and exited
    with it disabled:   the child wrote 0 and blocked, and had to be killed

That mutation is why `_attach_drain` exists at all, and it is stated here because
a unit test cannot hold it: nothing short of a real pty and a real writer
distinguishes "drained" from "never had to be".

The load-bearing test in this file is `test_a_live_socket_is_never_clobbered`.
The rest guard mistakes that announce themselves; that one guards a mistake that
does not — two owners on one path, the second answering `list` with agents it
does not hold and losing every keystroke addressed to a real one.
"""

from __future__ import annotations

import asyncio
import base64
import os
import socket
from pathlib import Path

import pytest

from set_orch.fleet import ownerd as ownerd_mod
from set_orch.fleet.owner import OwnedAgent, OwnerError
from set_orch.fleet.owner_client import (
    OwnerClient,
    OwnerClientError,
    OwnerUnavailable,
    owner_available,
    start_command,
)
from set_orch.fleet.ownerd import OwnerDaemon
from set_orch.fleet.protocol import (
    SUPPORTED_METHODS, Request, Response, make_frame,
)


def _run(coro):
    """Run a coroutine WITHOUT disturbing the thread's ambient event loop.

    `asyncio.run()` would be the obvious call and it is the wrong one here: it
    closes the loop it created *and* clears the thread's current loop, so every
    later test that reaches for `asyncio.get_event_loop()` gets a `RuntimeError`
    rather than a loop.

    Measured 2026-08-18, and the direction is what makes it worth a comment: an
    earlier version of this file used `asyncio.run` and turned **10 tests in
    `test_status_follow_stream.py` red** — none of which touch the fleet, and all
    of which pass when that file is run on its own. The failure surfaces far from
    its cause, in a full-suite run, and reads as a regression in unrelated code.

    `new_event_loop()` does not call `set_event_loop`, so the ambient state is
    left exactly as it was found.
    """
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        # A scenario that opens a server leaves one handler task per connection
        # suspended on `readline()`. Closing the loop under them destroys them
        # *pending*, and their `finally` then runs from the garbage collector —
        # after the loop is gone, so the cleanup cannot do its job and the
        # transport close raises where nothing can catch it. Python reports that
        # as an unraisable exception and attributes it to whichever test happens
        # to be running when the collector fires, which is how a fault in this
        # file surfaced as a `KeyError` in an unrelated import lock (task 10.3).
        # Cancelling here runs each handler's cleanup while the loop is alive.
        pending = [t for t in asyncio.all_tasks(loop) if not t.done()]
        for task in pending:
            task.cancel()
        if pending:
            loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
        loop.close()


def _daemon(sock_dir, **kwargs) -> OwnerDaemon:
    return OwnerDaemon(str(sock_dir / "owner.sock"), **kwargs)


def test_this_file_leaves_the_ambient_event_loop_alone():
    """Holds the pattern that was WRONG, so a later simplification back to
    `asyncio.run()` fails HERE instead of in ten unrelated streaming tests that
    only fail in a full-suite run. A comment asks to be believed; a test refuses
    to be reverted.
    """
    try:
        previous = asyncio.get_event_loop()
    except RuntimeError:
        previous = None
    marker = asyncio.new_event_loop()
    asyncio.set_event_loop(marker)
    try:
        _run(asyncio.sleep(0))
        assert asyncio.get_event_loop() is marker, (
            "running a coroutine here replaced or cleared the thread's event loop"
        )
    finally:
        asyncio.set_event_loop(previous)
        marker.close()


def test_no_test_in_this_file_calls_asyncio_run():
    """The guard above proves `_run` is safe. It does NOT prove anybody used it.

    Measured 2026-08-22, four days after that guard was written: two new tests
    in this file called `asyncio.run` directly, the guard stayed green, and
    **eleven tests in two unrelated files went red** — visible only in a
    full-suite run, and looking exactly like a regression in streaming code.

    That is the mechanism-versus-result split: the first test verifies the
    helper works, this one verifies it is what the file actually calls. Parsed
    rather than grepped, because `asyncio.run` appears in the prose above and a
    substring check would fail on the documentation warning against it.
    """
    import ast
    tree = ast.parse(Path(__file__).read_text(encoding="utf-8"))
    offenders = [
        node.lineno for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
        and node.func.attr == "run" and isinstance(node.func.value, ast.Name)
        and node.func.value.id == "asyncio"
    ]
    assert offenders == [], (
        f"asyncio.run() called at line(s) {offenders}; use _run() — it leaves the "
        "thread's ambient event loop alone, and the tests that pay for this are "
        "in other files"
    )


# --------------------------------------------------------------------------- #
# the protocol
# --------------------------------------------------------------------------- #

def test_bytes_travel_base64_so_a_split_utf8_sequence_survives():
    """A pty read can end in the middle of a multi-byte character — that is
    normal, not corruption. Carrying terminal bytes as a JSON string would force
    a decode at the boundary and lose them silently, which is the direction that
    looks like data.
    """
    half = "á".encode()[:1]                       # a lone continuation-less lead byte
    with pytest.raises(UnicodeDecodeError):
        half.decode("utf-8")                      # it genuinely cannot be a string
    wire = base64.b64encode(half).decode("ascii")
    assert base64.b64decode(wire) == half


def test_an_unknown_method_is_refused_and_the_answer_names_what_exists(sock_dir):
    daemon = _daemon(sock_dir)
    resp = _run(daemon.dispatch(Request(method="exec", params={})))
    assert not resp.ok
    assert "exec" in resp.error
    # An error that only says "no" makes the caller guess the surface.
    for method in ("start", "stop", "health"):
        assert method in resp.error


def test_every_supported_method_has_a_handler(sock_dir):
    """A name in the protocol with no handler behind it fails as `AttributeError`
    at request time — a shape error reported as a crash.
    """
    daemon = _daemon(sock_dir)
    missing = [m for m in SUPPORTED_METHODS if not hasattr(daemon, f"_do_{m}")]
    assert missing == []


# --------------------------------------------------------------------------- #
# the drain and its tail
# --------------------------------------------------------------------------- #

class _FakeOwner:
    """Enough of `AgentOwner` to drive the daemon without systemd or a pty."""

    def __init__(self, chunks=(), held=None):
        self._chunks = list(chunks)
        self.agents = []
        self.stopped = []
        #: fd -> the label this owner holds it under, and the drain must ask it
        #: EVERY time: a rename moves the name while the fd stays put.
        self.held = {-1: "x"} if held is None else dict(held)

    def label_for_fd(self, fd):
        return self.held.get(fd)

    def read(self, label, size=65536):
        if label not in self.held.values():
            raise OwnerError(f"no terminal owned here for {label}")
        return self._chunks.pop(0) if self._chunks else b""

    def owned(self):
        return list(self.agents)

    def stop(self, label):
        self.stopped.append(label)
        return True

    # The geometry the buffered screen was drawn at (B-16). This double answers
    # a fixed pair; that the REAL owner READS the fd rather than remembering a
    # number is asserted in `test_fleet_owner_window.py` — it has to be
    # separate, because a double returning a constant cannot tell the two apart.
    def window(self, label):
        return getattr(self, "geometry", (24, 80))


def test_the_tail_is_bounded_and_admits_when_it_lost_its_head(sock_dir):
    """A tail that silently starts mid-stream reads as the whole stream. The
    same false-absence class as a count taken from a declaration.
    """
    daemon = _daemon(sock_dir, owner=_FakeOwner([b"a" * 100, b"b" * 100]), tail_bytes=150)
    daemon._tails["x"] = bytearray()
    daemon._dropped["x"] = False
    daemon._drained["x"] = 0

    daemon._drain(-1)
    assert daemon._dropped["x"] is False           # 100 bytes still fit
    daemon._drain(-1)

    assert len(daemon._tails["x"]) == 150          # bounded
    assert daemon._dropped["x"] is True            # and it says so
    assert daemon._drained["x"] == 200             # while the true total is kept
    assert bytes(daemon._tails["x"]).endswith(b"b" * 100)


def test_a_rename_does_not_end_the_drain(sock_dir):
    """MEASURED 2026-08-23 on a live agent, and it is why a renamed terminal
    went silent.

    The reader was installed with `functools`-style bound arguments carrying the
    LABEL, so after a rename the drain asked the owner for a name the rename had
    just removed. `owner.read` refused, the refusal was caught as an empty read,
    and an empty read is EOF — so the reader was removed and the pty stopped
    being drained. The log said `terminal of <old name> reached EOF after 0
    bytes`, which is a false value twice over: nothing had ended, and 0 was the
    freshly re-keyed counter rather than the traffic.

    Both failures point the reassuring way. A viewer sees a terminal that shows
    nothing new — a keystroke still reaches the pty, it simply never echoes, so
    it reads as *I cannot type into it*. And an undrained pty fills after about a
    screenful, at which point the agent BLOCKS: a rename that promises to touch
    nothing eventually stops the process.
    """
    owner = _FakeOwner([b"after the rename"], held={7: "old"})
    daemon = _daemon(sock_dir, owner=owner)
    daemon._tails["old"] = bytearray()
    daemon._dropped["old"] = False
    daemon._drained["old"] = 0
    detached = []
    daemon._detach_drain = lambda fd: detached.append(fd)

    # Exactly what a rename does: the owner re-keys its map, the daemon re-keys
    # its stores. Nothing tells the installed reader about either.
    owner.held[7] = "new"
    daemon._rekey("old", "new")

    daemon._drain(7)

    assert detached == []                                    # the drain lives
    assert bytes(daemon._tails["new"]) == b"after the rename"  # under the new name
    assert daemon._drained["new"] == 16
    assert "old" not in daemon._tails


def test_a_drain_on_an_fd_nobody_holds_is_not_reported_as_eof(sock_dir):
    """The other half of the same defect: a refusal read as an ending.

    `_detach_drain` is still right here — there is nothing to read and nowhere to
    put it — but calling it EOF told a reader the terminal had finished when the
    truth was that the daemon had lost track of it.
    """
    daemon = _daemon(sock_dir, owner=_FakeOwner([b"never read"], held={}))
    detached = []
    daemon._detach_drain = lambda fd: detached.append(fd)

    daemon._drain(7)

    assert detached == [7]
    assert daemon._tails == {}          # nothing was invented under a guessed name


def test_the_tail_answer_reports_truncation_it_caused_itself(sock_dir):
    """Clipping to `max_bytes` is also a lost head, even when the ring never
    wrapped — the flag is about the answer, not only about the buffer.
    """
    daemon = _daemon(sock_dir, owner=_FakeOwner(), tail_bytes=1000)
    daemon._tails["x"] = bytearray(b"z" * 500)
    daemon._dropped["x"] = False
    daemon._drained["x"] = 500

    whole = _run(daemon.dispatch(Request(method="tail", params={"label": "x"})))
    assert whole.result["truncated"] is False

    clipped = _run(daemon.dispatch(Request(method="tail", params={"label": "x", "max_bytes": 10})))
    assert clipped.result["bytes"] == 10
    assert clipped.result["truncated"] is True
    assert clipped.result["drained_total"] == 500


def test_a_tail_for_an_unheld_terminal_is_a_refusal_not_an_empty_answer(sock_dir):
    """An empty tail and no terminal at all must not look alike."""
    daemon = _daemon(sock_dir, owner=_FakeOwner())
    resp = _run(daemon.dispatch(Request(method="tail", params={"label": "nobody"})))
    assert not resp.ok
    assert "nobody" in resp.error


def test_an_owner_refusal_comes_back_as_an_error_not_as_a_crash(sock_dir):
    class _Refusing(_FakeOwner):
        def stop(self, label):
            raise OwnerError("this owner does not hold that")

    daemon = _daemon(sock_dir, owner=_Refusing())
    resp = _run(daemon.dispatch(Request(method="stop", params={"label": "x"})))
    assert not resp.ok and "does not hold" in resp.error


def test_a_missing_parameter_is_a_bad_request_not_a_daemon_fault(sock_dir):
    daemon = _daemon(sock_dir, owner=_FakeOwner())
    resp = _run(daemon.dispatch(Request(method="stop", params={})))
    assert not resp.ok and "bad request" in resp.error


# --------------------------------------------------------------------------- #
# the socket — the load-bearing part
# --------------------------------------------------------------------------- #

def test_a_live_socket_is_never_clobbered(sock_dir):
    """Two owners on one path is the worst failure this service has: the second
    answers for terminals it does not hold, and every keystroke addressed to a
    real agent lands nowhere. Unlinking is irreversible, so the question asked
    first is whether anything is *listening* — not whether a file is there.
    """
    path = str(sock_dir / "owner.sock")
    live = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    live.bind(path)
    live.listen(1)
    try:
        daemon = OwnerDaemon(path)
        with pytest.raises(OwnerError) as excinfo:
            daemon._claim_socket()
        assert "already listening" in str(excinfo.value)
        assert os.path.exists(path), "the live owner's socket must survive the refusal"
    finally:
        live.close()


def test_a_stale_socket_file_is_removed_rather_than_refused(sock_dir):
    """The other direction, and it matters as much: a crashed owner leaves the
    file behind, and refusing on file-presence would make every crash need a
    manual `rm` before the service could start again.
    """
    path = str(sock_dir / "owner.sock")
    dead = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    dead.bind(path)
    dead.close()                                   # bound, never listened, now gone
    assert os.path.exists(path)

    OwnerDaemon(path)._claim_socket()
    assert not os.path.exists(path)


def test_a_file_presence_check_would_not_have_told_the_two_apart(sock_dir):
    """Holds the pattern that was WRONG, so a later simplification back to
    `os.path.exists` fails instead of looking identical and checking nothing.
    """
    live_path = str(sock_dir / "live.sock")
    stale_path = str(sock_dir / "stale.sock")
    live = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    live.bind(live_path)
    live.listen(1)
    stale = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    stale.bind(stale_path)
    stale.close()
    try:
        assert os.path.exists(live_path) == os.path.exists(stale_path) is True
        # The two need opposite handling, and file presence is identical for both.
        with pytest.raises(OwnerError):
            OwnerDaemon(live_path)._claim_socket()
        OwnerDaemon(stale_path)._claim_socket()
    finally:
        live.close()


# --------------------------------------------------------------------------- #
# the client — what it refuses to do FOR you
# --------------------------------------------------------------------------- #

def test_the_client_does_not_start_the_owner_and_says_which_command_does(sock_dir):
    """The one place this client departs from the removed memory daemon's client, which
    auto-starts its daemon. An owner started from inside the web service joins
    its control group and dies with it (CB-1) — the exact defect the second
    service exists to remove. Convenience here would rebuild it silently.
    """
    path = str(sock_dir / "nothing.sock")
    with pytest.raises(OwnerUnavailable) as excinfo:
        OwnerClient(path).health()
    message = str(excinfo.value)
    assert start_command() in message
    assert not os.path.exists(path), "an absent owner must not be started by the caller"


def test_availability_is_asked_by_connecting_not_by_file_presence(sock_dir):
    """A crashed owner leaves its socket file behind. Reading presence as
    availability is the proxy-instead-of-the-thing class, and it fails toward
    'yes' — the screen would offer a start that cannot work.
    """
    path = str(sock_dir / "owner.sock")
    dead = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    dead.bind(path)
    dead.close()
    assert os.path.exists(path)
    assert owner_available(path) is False


def test_a_refusal_from_the_owner_is_not_reported_as_unavailability(sock_dir):
    """"The owner said no" and "the owner is not there" need opposite responses
    from the surface — a 409 and a 503 — so the client must not collapse them
    into one error. Driven over a real socket, because the distinction is made
    on the wire and a type-level assertion would not exercise it.
    """
    path = str(sock_dir / "owner.sock")

    class _Refusing(_FakeOwner):
        def stop(self, label):
            raise OwnerError("label already owned here")

    daemon = OwnerDaemon(path, owner=_Refusing())

    async def scenario():
        daemon._claim_socket()
        server = await asyncio.start_unix_server(daemon._serve_client, path=path)
        async with server:
            return await asyncio.to_thread(_call)

    def _call():
        try:
            OwnerClient(path).stop("x")
        except BaseException as exc:  # noqa: BLE001 - the type IS the assertion
            return exc
        return None

    error = _run(scenario())
    assert isinstance(error, OwnerClientError)
    assert not isinstance(error, OwnerUnavailable), (
        "a reachable owner that refused must not be reported as an absent one"
    )
    assert "already owned" in str(error)


# --------------------------------------------------------------------------- #
# round trip over a real socket
# --------------------------------------------------------------------------- #

def test_a_request_crosses_the_socket_and_comes_back(sock_dir):
    path = str(sock_dir / "owner.sock")
    daemon = OwnerDaemon(path, owner=_FakeOwner())

    async def scenario():
        daemon._claim_socket()
        server = await asyncio.start_unix_server(daemon._serve_client, path=path)
        async with server:
            result = await asyncio.to_thread(OwnerClient(path).health)
        return result

    health = _run(scenario())
    assert health["ok"] is True
    assert health["held"] == 0
    assert health["socket"] == path


def test_an_unparseable_line_is_answered_rather_than_dropped(sock_dir):
    """A client that gets no answer waits for its read timeout — 30 seconds of
    looking like a slow owner instead of one second of a clear error.
    """
    path = str(sock_dir / "owner.sock")
    daemon = OwnerDaemon(path, owner=_FakeOwner())

    async def scenario():
        daemon._claim_socket()
        server = await asyncio.start_unix_server(daemon._serve_client, path=path)

        def talk():
            sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            sock.settimeout(5)
            sock.connect(path)
            sock.sendall(b"{not json at all\n")
            data = sock.recv(65536)
            sock.close()
            return data

        async with server:
            return await asyncio.to_thread(talk)

    answer = Response.from_json(_run(scenario()).decode())
    assert not answer.ok and "unparseable" in answer.error


# --------------------------------------------------------------------------- #
# the stream — two bugs an end-to-end probe found that unit tests had not
# --------------------------------------------------------------------------- #

class _Streamable(_FakeOwner):
    """An owner with one held agent whose terminal we can feed by hand."""

    def __init__(self):
        super().__init__()
        self.written = []

    def write(self, label, data):
        self.written.append((label, data))
        return len(data)

    def resize(self, label, rows, cols):
        self.resized = (label, rows, cols)


def _daemon_with_terminal(path, tail=b"SCREEN-AS-IT-WAS"):
    daemon = OwnerDaemon(path, owner=_Streamable())
    daemon._tails["term"] = bytearray(tail)
    daemon._dropped["term"] = False
    daemon._drained["term"] = len(tail)
    return daemon


def test_the_replayed_screen_is_not_eaten_by_the_attach_response(sock_dir):
    """The first of two bugs the end-to-end probe found, and the reason the
    client may not read its own answers.

    The owner writes the buffered screen BEFORE the attach response. A client
    that reads lines until one carries an `id`, skipping what it passes, throws
    that screen away — measured live: **1752 bytes sent, 44 arrived**, and the
    terminal's first screen was wrong rather than absent, which is the direction
    nobody investigates.
    """
    path = str(sock_dir / "owner.sock")
    daemon = _daemon_with_terminal(path)

    async def scenario():
        from set_orch.fleet.owner_client import OwnerStream
        daemon._claim_socket()
        server = await asyncio.start_unix_server(daemon._serve_client, path=path)
        async with server:
            stream = OwnerStream("term", path)
            ack = await asyncio.wait_for(stream.open(), timeout=5)
            # Bounded on purpose. A regression here makes this WAIT rather than
            # fail — measured: the mutation that drops frames turned this test
            # into a hang, and a hanging test burns a CI budget and reads as an
            # infrastructure flake, which is how a real guard gets disabled.
            frame, replay = await asyncio.wait_for(stream.frames().__anext__(), timeout=5)
            await stream.close()
            return ack, frame, replay

    ack, frame, replay = _run(scenario())
    assert ack["replayed_bytes"] == len(b"SCREEN-AS-IT-WAS")
    assert frame == b"SCREEN-AS-IT-WAS", "the replayed screen was consumed by the response reader"
    assert replay is True, "a viewer that cannot tell replay from live output cannot know what is now"


def test_a_keystroke_while_streaming_does_not_kill_the_connection(sock_dir):
    """The second bug, and it produced a terminal that showed output until you
    touched it: with the output pump and a keystroke's request both reading the
    same stream, the connection died on the first keystroke.

    Exactly one loop may read. This drives the failing shape — write WHILE
    consuming frames — because a test that writes with nothing pumping would
    pass on the broken version too.
    """
    path = str(sock_dir / "owner.sock")
    daemon = _daemon_with_terminal(path)

    async def scenario():
        from set_orch.fleet.owner_client import OwnerStream
        daemon._claim_socket()
        server = await asyncio.start_unix_server(daemon._serve_client, path=path)
        async with server:
            stream = OwnerStream("term", path)
            await asyncio.wait_for(stream.open(), timeout=5)

            seen = []

            async def pump():
                async for data, _replay in stream.frames():
                    seen.append(data)

            pumping = asyncio.create_task(pump())
            await asyncio.sleep(0.05)
            # Bounded: the two-readers bug makes this hang rather than raise.
            written = await asyncio.wait_for(
                stream.write(b"keystroke"), timeout=5                 # while the pump reads
            )
            daemon._drain_from(b"echo")                          # live output after it
            await asyncio.sleep(0.05)
            await asyncio.wait_for(stream.resize(30, 100), timeout=5)   # still live
            await asyncio.sleep(0.05)
            pumping.cancel()
            await stream.close()
            return written, seen

    written, seen = _run(scenario())
    assert written == len(b"keystroke")
    assert daemon.owner.written == [("term", b"keystroke")]
    assert daemon.owner.resized == ("term", 30, 100)
    assert b"echo" in b"".join(seen), "live output after a keystroke never arrived"


def test_a_frame_and_a_response_are_told_apart_by_the_id_not_by_the_result(sock_dir):
    """Drives the discriminator instead of asserting about shapes.

    A first version of this test compared a frame dict with a response dict and
    passed on the broken client too — mutating `if request_id is not None` to
    `if payload.get("result") is not None` changed nothing it could see, because
    no method in this protocol currently returns a null result. That made it a
    test of today's method list rather than of the rule.

    So the server here answers with `result: null` on purpose. If the client
    branches on the result instead of on the id, that answer is taken for a
    terminal frame, the request never resolves, and the `wait_for` below fails
    instead of the whole suite hanging.
    """
    import json as _json
    path = str(sock_dir / "owner.sock")

    async def scenario():
        from set_orch.fleet.owner_client import OwnerStream

        async def handle(reader, writer):
            line = await reader.readline()                 # the attach
            request_id = _json.loads(line)["id"]
            writer.write((make_frame("term", base64.b64encode(b"SCREEN").decode()) + "\n").encode())
            # A response whose result IS null — the shape the mutation confuses.
            writer.write((_json.dumps({"id": request_id, "result": None}) + "\n").encode())
            await writer.drain()
            # The handler owns this transport and must close it. Returning
            # without closing leaves the connection open, and from Python 3.12
            # the exit of `async with server` waits for open connections — so an
            # unclosed transport here hangs the test rather than failing it.
            writer.close()

        server = await asyncio.start_unix_server(handle, path=path)
        async with server:
            stream = OwnerStream("term", path)
            try:
                ack = await asyncio.wait_for(stream.open(), timeout=5)
                frame, _replay = await asyncio.wait_for(stream.frames().__anext__(), timeout=5)
            finally:
                # The transport directly, not `stream.close()`: that sends a
                # `detach` and waits for an answer, and the fake server above
                # implements exactly two writes and no method table.
                #
                # Closing at all is not tidiness. From Python 3.12 the exit of
                # `async with server` waits for open CONNECTIONS as well as for
                # handlers, so leaving this one open hangs the block — and a
                # hanging test is worse than a failing one, because the suite
                # stops rather than reports. Measured 2026-08-27: this test hung
                # indefinitely the first time it was able to bind its socket.
                if stream._pump is not None:
                    stream._pump.cancel()
                if stream._writer is not None:
                    stream._writer.close()
                    try:
                        await asyncio.wait_for(stream._writer.wait_closed(), timeout=2)
                    except (asyncio.TimeoutError, ConnectionResetError, BrokenPipeError):
                        pass
            return ack, frame

    ack, frame = _run(scenario())
    assert ack is None, "a null result is a real answer, not an absent one"
    assert frame == b"SCREEN", "the frame was consumed as though it were the response"


def test_a_viewer_detaching_leaves_the_agent_held_and_running(sock_dir):
    """Task 5.4: stopping is a deliberate act, never a consequence of closing a
    view. Driven through the real attach/detach path rather than asserted about
    it, because the hazard is a future "tidy up on disconnect" — which would look
    reasonable and would live exactly where this test drives.

    Verified end to end on 2026-08-19 too: after the WebSocket closed, the agent
    was still in the fleet listing. This holds the code path so the live check
    does not have to be the only guard.
    """
    path = str(sock_dir / "owner.sock")
    daemon = _daemon_with_terminal(path)
    daemon.owner.agents = [
        OwnedAgent(label="term", unit="set-agent-term.scope", pid=7, cwd="/tmp", master_fd=-1)
    ]

    async def scenario():
        from set_orch.fleet.owner_client import OwnerStream
        daemon._claim_socket()
        server = await asyncio.start_unix_server(daemon._serve_client, path=path)
        async with server:
            stream = OwnerStream("term", path)
            await asyncio.wait_for(stream.open(), timeout=5)
            await stream.close()
            await asyncio.sleep(0.05)
            return len(daemon._subscribers.get("term", [])), [a.label for a in daemon.owner.owned()]

    viewers, still_held = _run(scenario())
    assert viewers == 0, "the viewer was not forgotten"
    assert still_held == ["term"], "closing a view stopped the agent"
    assert daemon.owner.stopped == [], "detach must never reach the stop path"


def test_a_second_viewer_attaches_to_the_same_terminal(sock_dir):
    """Reattachable, and by more than one reader: the terminal belongs to the
    owner, not to whoever is looking at it. Each arrival is sent the buffered
    screen, so a viewer that joins late does not start blank halfway through.
    """
    path = str(sock_dir / "owner.sock")
    daemon = _daemon_with_terminal(path, tail=b"ALREADY-ON-SCREEN")

    async def scenario():
        from set_orch.fleet.owner_client import OwnerStream
        daemon._claim_socket()
        server = await asyncio.start_unix_server(daemon._serve_client, path=path)
        async with server:
            first = OwnerStream("term", path)
            second = OwnerStream("term", path)
            ack1 = await asyncio.wait_for(first.open(), timeout=5)
            ack2 = await asyncio.wait_for(second.open(), timeout=5)
            f1, _ = await asyncio.wait_for(first.frames().__anext__(), timeout=5)
            f2, _ = await asyncio.wait_for(second.frames().__anext__(), timeout=5)
            daemon._drain_from(b"-LIVE")
            l1, _ = await asyncio.wait_for(first.frames().__anext__(), timeout=5)
            l2, _ = await asyncio.wait_for(second.frames().__anext__(), timeout=5)
            await first.close()
            await second.close()
            return ack1["viewers"], ack2["viewers"], (f1, f2), (l1, l2)

    v1, v2, replays, lives = _run(scenario())
    assert (v1, v2) == (1, 2)
    assert replays == (b"ALREADY-ON-SCREEN", b"ALREADY-ON-SCREEN")
    assert lives == (b"-LIVE", b"-LIVE"), "live output must reach every viewer, not just the first"


def test_a_full_screen_replay_survives_the_wire(sock_dir):
    """The third bug the live probe found, and the only one that was CERTAIN
    rather than merely likely.

    Measured 2026-08-19 in a browser: the first attach to a freshly started
    agent worked (0 bytes replayed), and the reattach a minute later reported
    *the agent owner closed the terminal connection* — with the owner's own log
    showing a clean attach at the same second. The owner had closed nothing.

    A frame is one JSON line and its payload is base64, so N raw bytes go out as
    4N/3. `asyncio.StreamReader` refuses a line over 64 KiB and raises
    `LimitOverrunError`; that is not a short read and not a closed socket, so
    the read loop died with an exception nobody retrieved and every waiter was
    told the owner had hung up.

    The two sizes in this file made it deterministic, not a race: `tail_bytes`
    is 64 KiB and `owner.read()` takes 64 KiB at once, so any terminal that had
    produced ~48 KiB could never be reattached to again. The failure direction
    is what hid it — an EMPTY terminal is exactly the case that works, so every
    quick check passed.

    Sized at 60 KiB: over the 48 KiB where the old code starts failing, under
    the 64 KiB tail cap so nothing here is testing truncation instead.
    """
    path = str(sock_dir / "owner.sock")
    screen = bytes(bytearray((i * 7 + 33) % 94 + 32 for i in range(60 * 1024)))
    daemon = _daemon_with_terminal(path, tail=screen)

    async def scenario():
        from set_orch.fleet.owner_client import OwnerStream
        daemon._claim_socket()
        server = await asyncio.start_unix_server(daemon._serve_client, path=path)
        async with server:
            stream = OwnerStream("term", path)
            ack = await asyncio.wait_for(stream.open(), timeout=5)
            got = bytearray()
            frames = stream.frames()
            while len(got) < len(screen):
                chunk, replay = await asyncio.wait_for(frames.__anext__(), timeout=5)
                assert replay is True, "a replayed chunk that claims to be live misdates the screen"
                got.extend(chunk)
            await stream.close()
            return ack, bytes(got)

    ack, got = _run(scenario())
    assert ack["replayed_bytes"] == len(screen)
    # Whole and in order. A split that loses or reorders a piece renders as
    # garbage rather than as a gap, because escape sequences do not survive
    # being cut — so equality is the only assertion worth making here.
    assert got == screen, "the replayed screen did not arrive intact"


def test_no_single_frame_exceeds_the_readers_line_limit(sock_dir):
    """The rule stated as a size, so a later change cannot quietly re-cross it.

    The test above proves the client survives today's owner. This one proves the
    OWNER stays inside the limit that any default `StreamReader` enforces —
    including one in a different process, an older client, or a consumer written
    against the protocol rather than against this class.
    """
    daemon = OwnerDaemon(str(sock_dir / "owner.sock"), owner=_Streamable())
    frames = daemon._frames("term", b"x" * (64 * 1024), replay=True)
    assert len(frames) > 1, "a 64 KiB chunk must not go out as one line"
    assert max(len(f) for f in frames) < 64 * 1024, (
        "a frame at or over 64 KiB kills a default StreamReader with LimitOverrunError"
    )
    # The split is the only thing allowed to change the shape; the bytes are not.
    import base64 as _b64, json as _json
    rebuilt = b"".join(_b64.b64decode(_json.loads(f)["data_b64"]) for f in frames)
    assert rebuilt == b"x" * (64 * 1024)


# --------------------------------------------------------------------------- #
# teardown — the client handlers, and what happens to them when the loop ends
#
# Task 10.3's symptom was a `KeyError` inside an import lock in a test file that
# does not touch the fleet. Its cause is here: asyncio makes one handler task per
# accepted connection and keeps no public handle on it, `Server.wait_closed()`
# answers about the listening sockets rather than about the handlers, and a
# handler still suspended when the loop closes has its `finally` run by the
# garbage collector instead — at which point the loop is gone, the unsubscribe is
# skipped, and `writer.close()` raises where nothing can catch it.
#
# The direction is what makes it expensive: Python prints an *unraisable*
# exception and carries on, so no caller ever sees a failure and the traceback is
# attributed to whichever test the collector happened to interrupt.
# --------------------------------------------------------------------------- #

def test_shutdown_ends_the_client_handlers_while_the_loop_is_still_alive(sock_dir):
    """`wait_closed()` is not enough, and the gap is invisible without this.

    Stash the `_clients` cancellation in `shutdown()` and this test fails with a
    handler still pending — which is exactly the state that produces the
    unraisable exception one garbage collection later.
    """
    path = str(sock_dir / "owner.sock")
    daemon = OwnerDaemon(path, owner=_Streamable())

    async def scenario():
        daemon._claim_socket()
        daemon._server = await asyncio.start_unix_server(
            daemon._serve_client, path=path
        )
        reader, writer = await asyncio.open_unix_connection(path)
        await asyncio.sleep(0.05)          # let the handler task reach readline()
        handlers = list(daemon._clients)
        assert handlers, "no handler task was tracked for an accepted connection"
        await daemon.shutdown()
        # Asked HERE, inside the loop, and that placement is the whole test.
        # `_run` cancels whatever is left before closing the loop, so a question
        # asked after it returns is answered by the runner's cleanup rather than
        # by `shutdown()` — measured: the first version of this test passed with
        # the cancellation removed. Same class as the check that proves the
        # renderer produced a node and says nothing about the screen.
        still_pending = [t for t in handlers if not t.done()]
        writer.close()
        return still_pending, list(daemon._clients)

    still_pending, tracked = _run(scenario())
    assert not still_pending, (
        "a client handler outlived shutdown(); its cleanup will run from the "
        "garbage collector, after the loop is closed"
    )
    assert not tracked, "shutdown() left tracked client tasks behind"


def test_the_handlers_cleanup_survives_a_transport_that_can_no_longer_be_closed(sock_dir):
    """The second half, for the connection that arrives during the race.

    Cancelling the tracked handlers closes the ordinary path. It cannot close the
    one where the loop is already gone by the time the `finally` runs — there the
    close raises `RuntimeError: Event loop is closed` from inside the collector.
    Driven here with a transport that refuses to close, because that is the one
    condition the real failure has and a live socket never reproduces on demand.
    """
    class _DeadWriter:
        def close(self):
            raise RuntimeError("Event loop is closed")

    class _EmptyReader:
        async def readline(self):
            return b""                      # returns at once, so the finally runs

    daemon = OwnerDaemon(str(sock_dir / "owner.sock"), owner=_Streamable())
    _run(daemon._serve_client(_EmptyReader(), _DeadWriter()))   # must not raise


def test_this_files_loop_runner_does_not_abandon_pending_tasks():
    """Holds the pattern that was WRONG — a bare `loop.close()` in `_run`.

    Its sibling above guards `asyncio.run`. This one guards the other half of the
    same teardown: closing the loop with a task still pending is what turned an
    owner-test fault into a `KeyError` in an unrelated file's import. A comment
    asks to be believed; a test refuses to be reverted.
    """
    seen = {}

    async def scenario():
        async def forever():
            try:
                await asyncio.sleep(3600)
            except asyncio.CancelledError:
                seen["cancelled"] = True
                raise

        task = asyncio.ensure_future(forever())
        await asyncio.sleep(0)
        seen["task"] = task

    _run(scenario())
    assert seen["task"].done(), "_run() closed the loop with a task still pending"
    assert seen.get("cancelled"), "the pending task was destroyed rather than cancelled"


# --------------------------------------------------------------------------- #
# rename — every per-label store moves, or the terminal goes silent
# --------------------------------------------------------------------------- #

class _RenamingOwner(_FakeOwner):
    def rename(self, label, new_label):
        agent = next(a for a in self.agents if a.label == label)
        agent.label = new_label
        return agent


def test_a_rename_leaves_no_per_label_state_behind(sock_dir):
    """Asserted against the THING, not against a list somebody maintains.

    The daemon keeps four dictionaries keyed by label, and `LABEL_KEYED` names
    them — which makes it a second copy that drifts the moment a fifth is added.
    So this test does not read that tuple: it finds every dict on the daemon that
    holds the old label, renames, and requires that none of them still does.
    A store added later and forgotten in `_rekey` fails here.
    """
    agent = OwnedAgent(label="before", unit="set-agent-before.scope", pid=7, cwd="/tmp", master_fd=-1)
    daemon = _daemon(sock_dir, owner=_RenamingOwner())
    daemon.owner.agents.append(agent)
    daemon._tails["before"] = bytearray(b"scrollback")
    daemon._dropped["before"] = True
    daemon._drained["before"] = 10
    daemon._subscribers["before"] = ["a-viewer"]

    before = [n for n, v in vars(daemon).items() if isinstance(v, dict) and "before" in v]
    assert len(before) >= 4, f"the fixture must seed every per-label store; seeded {before}"

    result = _run(daemon._do_rename({"label": "before", "new_label": "after"}))

    assert result["label"] == "after"
    left = [n for n, v in vars(daemon).items() if isinstance(v, dict) and "before" in v]
    assert left == [], f"per-label state stranded under the old name: {left}"
    assert bytes(daemon._tails["after"]) == b"scrollback", "the scrollback must survive a rename"
    assert daemon._subscribers["after"] == ["a-viewer"], "a viewer must not be dropped by a rename"
    assert daemon._drained["after"] == 10


def test_a_rename_the_owner_refuses_comes_back_as_an_error_and_moves_nothing(sock_dir):
    class _Refusing(_FakeOwner):
        def rename(self, label, new_label):
            raise OwnerError("taken")

    daemon = _daemon(sock_dir, owner=_Refusing())
    daemon._tails["before"] = bytearray(b"x")
    response = _run(daemon.dispatch(Request(id=1, method="rename",
                                                   params={"label": "before", "new_label": "after"})))
    assert response.error is not None and "taken" in response.error
    assert "before" in daemon._tails and "after" not in daemon._tails


# ─── B-82: where the ring buffer is allowed to cut ───────────────────────────


def test_a_cut_inside_an_escape_sequence_does_not_leave_its_tail_behind(sock_dir):
    """The reported defect, with the reported bytes.

    A terminal stream is mostly escape sequences — measured on 12 live agents,
    one `ESC` every 8-18 bytes — so a cut at `len - cap` lands inside one most
    of the time. What is replayed then begins with the sequence's TAIL, and
    xterm draws it: `ESC[55;1H` arrives as `55;1H` and appears in the corner of
    the tile, which is exactly what the 2026-08-26 screenshot shows.

    The assertion is on what the buffer BEGINS with, because that is what the
    viewer renders first. Asserting only that the length is bounded — which the
    test above does — passes on the broken behaviour.
    """
    daemon = _daemon(sock_dir, owner=_FakeOwner(), tail_bytes=20)
    daemon._tails["x"] = bytearray()
    daemon._dropped["x"] = False
    daemon._drained["x"] = 0

    # 30 bytes: the cut at `len - 20` falls between the `ESC[` and the `55;1H`.
    daemon._drain_from(b"0123456789" + b"\x1b[55;1H" + b"----------", "x")

    kept = bytes(daemon._tails["x"])
    assert daemon._dropped["x"] is True
    assert not kept.startswith(b"55;1H"), "a decapitated escape sequence was kept"
    # It resynchronised FORWARD to the sequence's own start, so nothing after
    # the cut was lost either.
    assert kept.startswith(b"\x1b[55;1H")


def test_resynchronising_never_drops_more_than_the_window(sock_dir):
    """A far-away escape must not drag the cut across the whole buffer.

    The fail direction that matters: keeping some plain text that renders
    perfectly well is right; emptying an already-truncated replay is not.

    ⚠ **The first version of this test used a payload with no escape in it at
    all**, so `find` returned -1 whichever limit it was given and the bound was
    never exercised — removing the window entirely left the test green.
    Measured, not assumed. The payload now puts the only `ESC` well beyond the
    window, which is the case the bound exists for: unbounded, the cut would
    jump to it and take everything before it.
    """
    # The cap must exceed the window, or the retained region is shorter than the
    # search and the bound cannot be reached at all — which is how the first
    # version of this test managed to pass against every mutation.
    cap = ownerd_mod._RESYNC_WINDOW * 2
    daemon = _daemon(sock_dir, owner=_FakeOwner(), tail_bytes=cap)
    daemon._tails["x"] = bytearray()
    daemon._dropped["x"] = False
    daemon._drained["x"] = 0

    # The cut lands 50 bytes in; the only ESC is 1500 bytes past it, well beyond
    # the window. Unbounded, the cut would jump to it and take 1500 bytes of
    # perfectly renderable text with it.
    drop, far = 50, 1500
    daemon._drain_from(b"x" * (drop + far) + b"\x1b[0m" + b"y" * (cap - far - 4), "x")

    kept = bytes(daemon._tails["x"])
    assert kept.startswith(b"x")
    assert len(kept) == cap


def test_a_cut_inside_a_utf8_character_does_not_leave_continuation_bytes(sock_dir):
    """The smaller version of the same defect, and where it actually shows.

    An agent's TUI is drawn with box characters, every one of them three bytes.
    A cut inside one leaves continuation bytes at the head, which render as
    replacement characters. Asserted here rather than assumed because this path
    is the FALLBACK — it only runs when no escape is within reach, so a mistake
    in it would be invisible in every ordinary stream.
    """
    daemon = _daemon(sock_dir, owner=_FakeOwner(), tail_bytes=10)
    daemon._tails["x"] = bytearray()
    daemon._dropped["x"] = False
    daemon._drained["x"] = 0

    # `│` is b'\xe2\x94\x82'. Twelve bytes of them: the cut at `len - 10` falls
    # one byte into the first character.
    daemon._drain_from(("│" * 4).encode(), "x")

    kept = bytes(daemon._tails["x"])
    assert kept.decode("utf-8")            # decodes, rather than raising
    assert kept == ("│" * 3).encode()


def test_the_tail_answer_cuts_at_the_same_boundary_as_the_ring(sock_dir):
    """Two places clip a byte stream at an arbitrary offset, not one.

    `_do_tail`'s `max_bytes` is the second, and a caller rendering ITS answer
    would draw the decapitated sequence just the same. Made to agree by calling
    one function; asserted so that a later edit to either cannot quietly
    separate them.
    """
    daemon = _daemon(sock_dir, owner=_FakeOwner(), tail_bytes=1000)
    daemon._tails["x"] = bytearray(b"0123456789" + b"\x1b[55;1H" + b"----------")
    daemon._dropped["x"] = False

    answer = _run(daemon._do_tail({"label": "x", "max_bytes": 20}))
    data = base64.b64decode(answer["data_b64"])
    assert not data.startswith(b"55;1H")
    assert data.startswith(b"\x1b[55;1H")
    assert answer["truncated"] is True


def test_a_paste_into_a_pty_nobody_reads_does_not_block_the_loop(sock_dir):
    """2026-12-15 fleet freeze: a blocking os.write on the loop deadlocked ownerd.

    A real pty whose slave side never reads: the input queue fills after a few
    KiB. The write must return at once, the loop must keep ticking, and the
    bytes must arrive in order once the slave drains.
    """
    import fcntl
    import os
    import pty
    import time
    import types

    from set_orch.fleet.owner import AgentOwner as Owner

    master, slave = pty.openpty()
    import tty
    tty.setraw(slave)            # canonical mode would hold bytes back until a newline
    fcntl.fcntl(master, fcntl.F_SETFL, fcntl.fcntl(master, fcntl.F_GETFL) | os.O_NONBLOCK)
    owner = Owner.__new__(Owner)
    owner._agents = {"a": types.SimpleNamespace(label="a", master_fd=master)}
    owner.label_for_fd = lambda fd: "a" if fd == master else None
    daemon = _daemon(sock_dir)
    daemon.owner = owner
    payload = b"x" * 200_000
    received = bytearray()

    async def scenario():
        started = time.monotonic()
        n = daemon._queue_write("a", payload)
        returned = time.monotonic() - started
        ticks = 0
        end = time.monotonic() + 1.0
        # The slave reads slowly, as an agent mid-output would.
        os.set_blocking(slave, False)
        while time.monotonic() < end and len(received) < len(payload):
            await asyncio.sleep(0.01)
            ticks += 1
            try:
                received.extend(os.read(slave, 1024))
            except BlockingIOError:
                pass
        return n, returned, ticks

    try:
        n, returned, ticks = _run(scenario())
    finally:
        os.close(master)
        os.close(slave)
    assert n == len(payload)
    assert returned < 0.5, "the write blocked the loop"
    assert ticks > 5, "the loop did not keep running"
    assert len(received) > 0
    assert bytes(received) == payload[: len(received)], "input order was not kept"
