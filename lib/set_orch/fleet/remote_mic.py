"""A meeting capture on this host, fed by the microphone of a browser on another device.

`set-copilot capture` reads its microphone with `parec`. The browser's audio is played into a
virtual PulseAudio sink, and the running `parec` is moved onto that sink's monitor. The capture
itself is not touched: its PID file, transcript, `poll`, `status` and `stop` work as always.

**The capture never goes back to the host's microphone.** When the browser drops, the virtual
source keeps delivering silence: recording the room the host stands in, unnoticed, would be worse
than recording nothing. `state()` says "lost" so the dashboard can show it.

Audio only passes through. Nothing is written down or logged but labels, pids and byte counts.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import re
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

logger = logging.getLogger(__name__)

SINK_PREFIX = "set_remote_mic_"
#: A Homebrew PulseAudio build earlier on PATH can hang against the system's server.
PACTL = "/usr/bin/pactl"
PACAT = "/usr/bin/pacat"
PAREC = "/usr/bin/parec"
MIN_RATE, MAX_RATE = 8_000, 48_000
#: Audio waiting for `pacat`, beyond which new audio is dropped: a stalled link must not leave the
#: transcript running behind the meeting for the rest of it.
MAX_LAG_SECONDS = 3.0
#: No samples for this long: the browser is connected and delivers nothing.
QUIET_SECONDS = 5.0
#: A session starts its capture well within this; past it, the person has to be told.
LATE_SECONDS = 30.0

#: Making, using and removing a sink exclude each other: a sink removed between two of those steps
#: puts the capture back on the host's microphone.
_sinks_lock = threading.Lock()


class RemoteMicError(RuntimeError):
    """The host's audio server refused, or is not there."""


def available() -> bool:
    return os.path.exists(PACTL) and os.path.exists(PACAT)


def _pactl(*args: str) -> str:
    try:
        proc = subprocess.run([PACTL, *args], capture_output=True, text=True, timeout=5.0, check=False,
                              env={**os.environ, "LC_ALL": "C"})
    except (OSError, subprocess.SubprocessError) as exc:
        raise RemoteMicError(f"pactl {args[0]} failed ({type(exc).__name__})") from exc
    if proc.returncode != 0:
        raise RemoteMicError(f"pactl {args[0]} failed: {(proc.stderr or '').strip()[:160]}")
    return proc.stdout


def sink_name(label: str) -> str:
    """One virtual sink per terminal; the digest keeps two labels with the same slug apart."""
    slug = re.sub(r"[^a-z0-9]+", "_", label.lower()).strip("_")[:30]
    return f"{SINK_PREFIX}{slug}_{hashlib.sha1(label.encode()).hexdigest()[:6]}"


def _table(kind: str) -> Dict[str, str]:
    """`pactl list short <kind>` → {index: name}."""
    rows = (line.split("\t") for line in _pactl("list", "short", kind).splitlines())
    return {row[0]: row[1] for row in rows if len(row) > 1}


def _ensure_sink(name: str) -> None:
    if name in _table("sinks").values():
        return
    _pactl("load-module", "module-null-sink", f"sink_name={name}", "rate=48000", "channels=1",
           f"sink_properties=device.description={name}")
    logger.info("remote mic: created %s", name)


def ensure_sink(name: str) -> None:
    with _sinks_lock:
        _ensure_sink(name)


def parse_source_outputs(text: str) -> List[Dict[str, int]]:
    """`pactl list source-outputs` → [{id, source, pid}]."""
    out: List[Dict[str, int]] = []
    for block in re.split(r"\n(?=Source Output #)", text):
        head = re.match(r"\s*Source Output #(\d+)", block)
        source = re.search(r"^\s*Source: (\d+)", block, re.M)
        pid = re.search(r'application\.process\.id = "(\d+)"', block)
        if head and source and pid:
            out.append({"id": int(head[1]), "source": int(source[1]), "pid": int(pid[1])})
    return out


def _parent_and_args(pid: int) -> Tuple[Optional[int], str]:
    try:
        stat = Path(f"/proc/{pid}/stat").read_text()
        args = Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\0", b" ").decode("utf-8", "replace")
        return int(stat.rsplit(")", 1)[1].split()[1]), args
    except (OSError, ValueError, IndexError):
        return None, ""


def mic_output(capture_pid: int, outputs: List[Dict[str, int]], *, proc=_parent_and_args) -> Optional[Dict[str, int]]:
    """The capture's MICROPHONE stream: its other `parec` records a monitor (what the host plays)."""
    mine = []
    for row in outputs:
        parent, args = proc(row["pid"])
        if parent == capture_pid and "monitor" not in args.lower():
            mine.append(row)
    return min(mine, key=lambda r: r["pid"]) if mine else None


def attach(capture_pid: int, sink: str) -> bool:
    """Put the capture's microphone stream on the sink's monitor. False: no such stream (yet)."""
    monitor = f"{sink}.monitor"
    with _sinks_lock:
        row = mic_output(capture_pid, parse_source_outputs(_pactl("list", "source-outputs")))
        if row is None:
            return False
        if _table("sources").get(str(row["source"])) == monitor:
            return True
        _ensure_sink(sink)
        _pactl("move-source-output", str(row["id"]), monitor)
        logger.info("remote mic: capture %d now records %s", capture_pid, monitor)
        _forget_route()
    return True


def _forget_route() -> None:
    """Undo what PulseAudio learned from the move.

    It remembers a moved stream's device per application, and every recorder here is `parec`:
    measured, the next one that names no device would record our sink instead of the default
    microphone. Moving a throwaway `parec` to the default source clears that.
    """
    try:
        probe = subprocess.Popen([PAREC, "--format=s16le", "--rate=16000", "--channels=1"],
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError as exc:
        logger.warning("remote mic: could not reset the recording route (%s)", type(exc).__name__)
        return
    try:
        for _ in range(20):
            row = next((r for r in parse_source_outputs(_pactl("list", "source-outputs")) if r["pid"] == probe.pid), None)
            if row is not None:
                _pactl("move-source-output", str(row["id"]), "@DEFAULT_SOURCE@")
                return
            time.sleep(0.1)
        logger.warning("remote mic: could not reset the recording route (no stream)")
    except RemoteMicError as exc:
        logger.warning("remote mic: could not reset the recording route (%s)", exc)
    finally:
        probe.kill()
        probe.wait()


def captures_on_remote(capture_pids: List[int]) -> Set[int]:
    """Which of these captures record one of our sinks. Asked of PulseAudio, so a restart forgets nothing."""
    if not capture_pids or not available():
        return set()
    outputs = parse_source_outputs(_pactl("list", "source-outputs"))
    sources = _table("sources")
    return {pid for pid in capture_pids
            if (row := mic_output(pid, outputs)) and sources.get(str(row["source"]), "").startswith(SINK_PREFIX)}


def drop_unused_sinks() -> None:
    """Unload our sinks that no capture reads, nobody plays into and no connection owns."""
    with _sinks_lock:
        read = {str(row["source"]) for row in parse_source_outputs(_pactl("list", "source-outputs"))}
        keep = {name.removesuffix(".monitor") for index, name in _table("sources").items() if index in read}
        sinks = _table("sinks")
        # The second column of a sink input is the sink it plays into.
        keep |= {sinks.get(sink, "") for sink in _table("sink-inputs").values()}
        keep |= {sink_name(label) for label in feeds.owned()}
        for line in _pactl("list", "short", "modules").splitlines():
            found = re.search(rf"^(\d+)\tmodule-null-sink\t.*sink_name=({SINK_PREFIX}\w+)", line)
            if found and found[2] not in keep:
                _pactl("unload-module", found[1])
                logger.info("remote mic: removed %s", found[2])


class Player:
    """`pacat` playing the browser's samples into the sink; started again if it dies."""

    def __init__(self, sink: str, rate: int) -> None:
        self.sink, self.rate = sink, rate
        self.proc: Optional[asyncio.subprocess.Process] = None
        self.dropped = 0

    async def ensure(self) -> None:
        if self.proc is not None and self.proc.returncode is None:
            return
        try:
            self.proc = await asyncio.create_subprocess_exec(
                PACAT, "--playback", f"--device={self.sink}", "--format=s16le", f"--rate={self.rate}",
                "--channels=1", "--latency-msec=200",
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
        except OSError as exc:
            raise RemoteMicError(f"pacat did not start ({type(exc).__name__})") from exc

    def write(self, samples: bytes) -> None:
        proc = self.proc
        if proc is None or proc.returncode is not None or proc.stdin is None or proc.stdin.is_closing():
            self.dropped += len(samples)
            return
        if proc.stdin.transport.get_write_buffer_size() > MAX_LAG_SECONDS * self.rate * 2:
            self.dropped += len(samples)
            return
        proc.stdin.write(samples)

    async def close(self) -> None:
        if self.proc is not None and self.proc.returncode is None:
            self.proc.terminate()
            await self.proc.wait()


class Feeds:
    """Which connection feeds which terminal's meeting. In memory: after a restart the browsers come back."""

    def __init__(self) -> None:
        self._capture: Dict[str, int] = {}
        self._owner: Dict[str, Any] = {}
        self._device: Dict[str, str] = {}
        self._heard: Dict[str, float] = {}

    def claim(self, label: str, owner: Any, device: str, *, resumed: bool) -> Tuple[bool, Any]:
        """Take the terminal's feed: (granted, the connection that held it).

        A device that only comes BACK does not take it from the one somebody chose in the meantime.
        """
        if resumed and self._device.get(label, device) != device:
            return False, None
        self._device[label] = device
        previous, self._owner[label] = self._owner.get(label), owner
        self._heard.pop(label, None)
        return True, previous

    def release(self, label: str, owner: Any) -> None:
        if self._owner.get(label) is owner:
            del self._owner[label]

    def owned(self) -> List[str]:
        return list(self._owner)

    def heard(self, label: str, now: Optional[float] = None) -> None:
        self._heard[label] = time.monotonic() if now is None else now

    def attached(self, label: str, capture_pid: int) -> None:
        self._capture[label] = capture_pid

    def capture_of(self, label: str) -> Optional[int]:
        return self._capture.get(label)

    def ended(self, label: str) -> None:
        self._capture.pop(label, None)

    def state(self, label: str, on_remote: bool, now: Optional[float] = None) -> Optional[str]:
        """`live`, `lost` (the capture hears silence), or None (it records the host's own microphone)."""
        if not on_remote:
            return None
        now = time.monotonic() if now is None else now
        fresh = now - self._heard.get(label, float("-inf")) < QUIET_SECONDS
        return "live" if label in self._owner and fresh else "lost"


feeds = Feeds()


async def run_feed(label: str, player: Player, *, find_capture, capture_alive, tell, resumed: bool = False,
                   poll_seconds: float = 0.5, wait_seconds: float = 600.0,
                   attach=attach, clock=time.monotonic) -> str:
    """Wait for the terminal's meeting capture, keep it on our source, and return why it ended."""
    pid = feeds.capture_of(label)
    if pid is not None and not capture_alive(pid):
        feeds.ended(label)
        if resumed:
            return "the meeting ended"
        pid = None
    started = clock()
    said: Dict[str, str] = {}
    failures = 0
    while True:
        await player.ensure()
        waited = clock() - started
        if pid is None:
            pid = await asyncio.to_thread(find_capture)
        if pid is None:
            if waited > wait_seconds:
                return "no meeting is running in this terminal"
            status = "waiting"
        elif not capture_alive(pid):
            feeds.ended(label)
            return "the meeting ended"
        else:
            try:
                there = await asyncio.to_thread(attach, pid, player.sink)
                failures = 0
            except RemoteMicError:
                failures += 1
                if failures >= 5:
                    raise
                there = False
            if there:
                feeds.attached(label, pid)
            status = "live" if there else "waiting"
        event = {"event": status}
        if status == "waiting" and waited > LATE_SECONDS:
            event["reason"] = (
                "no meeting capture was found in this terminal. If the session started a dictation or another "
                "recording, ask it to start the meeting capture of its skill" if pid is None else
                "the meeting's capture runs, but its microphone could not be connected")
        if event != said:
            said = event
            await tell(event)
        await asyncio.sleep(poll_seconds if status == "waiting" else 2.0)
