"""A meeting capture fed by a browser's microphone (`fleet/remote_mic.py`)."""

from __future__ import annotations

import asyncio

import pytest

from set_orch.fleet import remote_mic as rm

OUTPUTS = """Source Output #240
\tDriver: protocol-native.c
\tClient: 10
\tSource: 11
\tProperties:
\t\tapplication.name = "parec"
\t\tapplication.process.id = "501"

Source Output #241
\tClient: 11
\tSource: 1
\tProperties:
\t\tapplication.process.id = "502"
Source Output #242
\tSource: 11
\tProperties:
\t\tapplication.process.id = "900"
"""
PROCS = {
    501: (500, "/usr/bin/parec --rate 16000 --device alsa_input.usb-mic"),
    502: (500, "/usr/bin/parec --rate 16000 --device @DEFAULT_MONITOR@"),
    900: (1, "/usr/bin/parec --device alsa_input.usb-mic"),
}


def test_only_the_captures_own_microphone_stream_is_moved(monkeypatch):
    rows = rm.parse_source_outputs(OUTPUTS)
    assert [r["id"] for r in rows] == [240, 241, 242]
    assert rm.mic_output(500, rows, proc=PROCS.get) == {"id": 240, "source": 11, "pid": 501}
    assert rm.mic_output(777, rows, proc=PROCS.get) is None

    calls = []

    def pactl(*args):
        calls.append(args)
        return {"source-outputs": OUTPUTS, "sources": "11\talsa_input.usb-mic\tx\n60\tset_remote_mic_a.monitor\tx\n"}.get(args[-1], "")

    monkeypatch.setattr(rm, "_pactl", pactl)
    monkeypatch.setattr(rm, "_forget_route", lambda: calls.append(("forget",)))
    monkeypatch.setattr(rm, "mic_output", lambda pid, r: {"id": 240, "source": 11, "pid": 501})
    assert rm.attach(500, "set_remote_mic_a") is True
    assert ("move-source-output", "240", "set_remote_mic_a.monitor") in calls
    assert calls[-1] == ("forget",)
    calls.clear()
    monkeypatch.setattr(rm, "mic_output", lambda pid, r: {"id": 240, "source": 60, "pid": 501})
    assert rm.attach(500, "set_remote_mic_a") is True
    assert not [c for c in calls if c[0] == "move-source-output"]


def test_a_sink_a_capture_still_reads_is_kept(monkeypatch):
    """Unloading it would send the capture back to the host's microphone, unnoticed."""
    unloaded = []
    answers = {
        ("list", "source-outputs"): OUTPUTS.replace("Source: 11", "Source: 60", 1),
        ("list", "short", "sources"): "11\talsa_input.usb-mic\n1\tout.monitor\n60\tset_remote_mic_a.monitor\n61\tset_remote_mic_b.monitor\n62\tset_remote_mic_c.monitor\n",
        ("list", "short", "sink-inputs"): "5\t33\t9\n",
        ("list", "short", "sinks"): "31\tset_remote_mic_a\n32\tset_remote_mic_b\n33\tset_remote_mic_c\n",
        ("list", "short", "modules"): "".join(
            f"{i}\tmodule-null-sink\tsink_name={n} rate=48000\t\n"
            for i, n in ((70, "set_remote_mic_a"), (71, "set_remote_mic_b"), (72, "set_remote_mic_c"), (73, "somebody_elses"))),
    }
    monkeypatch.setattr(rm, "_pactl", lambda *a: unloaded.append(a[1]) or "" if a[0] == "unload-module" else answers[a])
    rm.drop_unused_sinks()
    assert unloaded == ["71"]

    # A connection that has only just asked for its sink neither plays into it nor is read yet.
    unloaded.clear()
    monkeypatch.setattr(rm, "sink_name", lambda label: f"set_remote_mic_{label}")
    rm.feeds.claim("b", object(), "d1", resumed=False)
    rm.drop_unused_sinks()
    assert unloaded == []


def test_labels_with_the_same_slug_get_their_own_sink():
    assert rm.sink_name("a-b") != rm.sink_name("a b")
    assert rm.sink_name("raxis-megbeszélés").isascii()


class _Player:
    sink = "s"

    async def ensure(self):
        pass


@pytest.fixture(autouse=True)
def _fresh_feeds(monkeypatch):
    monkeypatch.setattr(rm, "feeds", rm.Feeds())


def _run(**kw):
    said = []

    async def tell(msg):
        said.append(msg["event"])

    reason = asyncio.run(rm.run_feed("a", _Player(), tell=tell, poll_seconds=0, **kw))
    return reason, said


def test_feed_waits_for_the_capture_then_ends_with_it(monkeypatch):
    real_sleep = asyncio.sleep
    monkeypatch.setattr(rm.asyncio, "sleep", lambda _s: real_sleep(0))
    found = iter([None, None, 500])
    alive = iter([True, True, False])
    attached = iter([False, True])
    reason, said = _run(find_capture=lambda: next(found), capture_alive=lambda _p: next(alive),
                        attach=lambda _p, _s: next(attached))
    assert said == ["waiting", "live"]
    assert reason == "the meeting ended"
    assert rm.feeds.capture_of("a") is None


def test_a_reconnect_finds_the_capture_it_fed_before(monkeypatch):
    """After a clear the session has a new id, so its folder no longer leads to the capture."""
    rm.feeds.attached("a", 500)
    alive = iter([True, True, False])
    real_sleep = asyncio.sleep
    monkeypatch.setattr(rm.asyncio, "sleep", lambda _s: real_sleep(0))
    reason, said = _run(find_capture=lambda: pytest.fail("already known"), capture_alive=lambda _p: next(alive),
                        attach=lambda _p, _s: True)
    assert (said, reason) == (["live"], "the meeting ended")


def test_a_device_that_comes_back_after_the_meeting_closes_its_microphone():
    rm.feeds.attached("a", 500)
    reason, said = _run(find_capture=lambda: pytest.fail("must not wait for another meeting"),
                        capture_alive=lambda _p: False, resumed=True)
    assert (said, reason) == ([], "the meeting ended")


def test_feed_gives_up_when_no_meeting_starts():
    ticks = iter([0.0, 1.0, 700.0])
    reason, said = _run(find_capture=lambda: None, capture_alive=lambda _p: True, clock=lambda: next(ticks))
    assert said == ["waiting"] and "no meeting" in reason


def test_a_wait_longer_than_a_start_takes_says_what_is_missing(monkeypatch):
    """The first remote meeting waited 3 minutes for a session that had started a dictation."""
    real_sleep = asyncio.sleep
    monkeypatch.setattr(rm.asyncio, "sleep", lambda _s: real_sleep(0))
    now = [0.0]
    events = []

    async def tell(msg):
        events.append(msg)

    def find():
        now[0] += 10.0
        return 500 if now[0] >= 60.0 else None

    attached = iter([False, True])
    alive = iter([True, True, False])
    asyncio.run(rm.run_feed("a", _Player(), tell=tell, find_capture=find, capture_alive=lambda _p: next(alive),
                            attach=lambda _p, _s: next(attached), clock=lambda: now[0]))
    assert [e["event"] for e in events] == ["waiting", "waiting", "waiting", "live"]
    assert "reason" not in events[0]
    assert "no meeting capture was found" in events[1]["reason"]
    assert "could not be connected" in events[2]["reason"]


def test_a_device_that_comes_back_does_not_take_the_meeting_from_the_one_chosen_since():
    laptop, phone, laptop_again = object(), object(), object()
    assert rm.feeds.claim("a", laptop, "laptop", resumed=False) == (True, None)
    rm.feeds.release("a", laptop)
    assert rm.feeds.claim("a", phone, "phone", resumed=False) == (True, None)
    assert rm.feeds.claim("a", laptop_again, "laptop", resumed=True) == (False, None)
    assert rm.feeds.claim("a", laptop_again, "laptop-2", resumed=False) == (True, phone)
    rm.feeds.release("a", phone)        # the replaced connection must not take the new one's place away
    assert rm.feeds.owned() == ["a"]
    assert rm.Feeds().claim("a", laptop, "laptop", resumed=True)[0]     # this server was restarted


def test_state_is_live_only_while_samples_arrive():
    one = object()
    assert rm.feeds.state("a", False, now=0.0) is None
    assert rm.feeds.state("a", True, now=0.0) == "lost"     # moved, and this server never saw the browser
    rm.feeds.claim("a", one, "d", resumed=False)
    assert rm.feeds.state("a", True, now=100.0) == "lost"
    rm.feeds.heard("a", now=100.0)
    assert rm.feeds.state("a", True, now=101.0) == "live"
    assert rm.feeds.state("a", True, now=100.0 + rm.QUIET_SECONDS) == "lost"
    rm.feeds.release("a", one)
    assert rm.feeds.state("a", True, now=101.0) == "lost"


def test_the_microphone_a_capture_records_is_asked_of_pulseaudio(monkeypatch):
    monkeypatch.setattr(rm, "available", lambda: True)
    monkeypatch.setattr(rm, "_pactl", lambda *a: OUTPUTS if a[-1] == "source-outputs" else "11\tset_remote_mic_a.monitor\n")
    monkeypatch.setattr(rm, "mic_output", lambda pid, rows: {500: rows[0], 600: rows[1]}.get(pid))
    assert rm.captures_on_remote([500, 600, 700]) == {500}
