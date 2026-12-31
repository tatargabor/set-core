"""The takeover watch: a request whose desk stopped moving is interrupted, then replaced.

The decision table is the contract (fleet-engagement-takeover specs). The two failure
directions both cost something real: acting on a working desk burns tokens and kills work;
not acting on a hung one stops the request for good — measured for three hours on 2026-11-24.
"""

from __future__ import annotations

import pytest

from set_orch.fleet import engagement as eng_mod
from set_orch.fleet import mandate_delivery
from set_orch.fleet import takeover as tk
from set_orch.fleet.desk import Desk
from set_orch.fleet.mandate import MandateStore

B = tk.Bounds(stall_seconds=300.0, ceiling_seconds=1800.0, cpu_percent=5.0, max_handovers=2)
NOW = 10_000.0


def eng(**over):
    record = {"id": "e-1", "state": "open", "sent_at": NOW - 600, "opened_at": NOW - 610,
              "nudged_at": None, "handovers": 0, "room": "dm-a--b", "ts": "2026-11-24T08:04:53.868+01:00",
              "asker": "alpha#aaaaaaaa", "project": "beta", "desk_label": "beta-desk",
              "desk_seat": "beta#0000dddd", "desk_mandate": "m-old"}
    record.update(over)
    return record


def row(**over):
    r = {"terminal_label": "beta-desk", "pid": 42, "unit": "set-agent-beta-desk.scope",
         "seat": "beta#0000dddd", "session_id": "sess-old", "state": "working",
         "last_movement_seconds": 2775.0,
         "mandate": {"id": "m-old", "kind": "desk", "project": "beta", "ended": None}}
    r.update(over)
    return r


def decide(e, r, cpu=1.7, asking=0, now=NOW):
    return tk.decide(e, r, cpu_percent=cpu, asking=asking, now=now, b=B)


# -- the stall test --------------------------------------------------------------------


def test_a_hung_tool_call_is_stalled_and_interrupted():
    assert decide(eng(), row()) == (tk.INTERRUPT, "stalled (movement+cpu)")


def test_an_idle_desk_the_bus_did_not_wake_is_nudged_early():
    """Measured: a desk idle at its prompt since long before the request never saw it."""
    e = eng(sent_at=NOW - 120)
    assert decide(e, row(state="quiet", last_movement_seconds=5000)) == (tk.INTERRUPT, "idle-not-woken")


@pytest.mark.parametrize("over, r", [
    ({"sent_at": NOW - 60}, {"state": "quiet", "last_movement_seconds": 5000}),   # give the bus a moment
    ({"sent_at": NOW - 120}, {"state": "quiet", "last_movement_seconds": 30}),    # it moved since: it saw it
    ({"sent_at": NOW - 120}, {"state": "working", "last_movement_seconds": 5000}),  # a turn is running
])
def test_an_idle_desk_is_not_nudged_early_otherwise(over, r):
    assert decide(eng(**over), row(**r))[1] != "idle-not-woken"


def test_a_long_test_run_with_background_cpu_is_left_alone():
    assert decide(eng(), row(), cpu=180.0) == (tk.NONE, "working")


def test_unmeasured_cpu_decides_on_movement_alone_and_says_so():
    assert decide(eng(), row(), cpu=None) == (tk.INTERRUPT, "stalled (movement-only)")


def test_a_first_cpu_sample_defers_the_stall_decision_one_round():
    """After a service restart every desk is unsampled; a quiet transcript alone must not
    interrupt what may be a long test run."""
    assert decide(eng(), row(), cpu=tk.PENDING) == (tk.NONE, "cpu-sampling")
    assert decide(eng(sent_at=NOW - 9999), row(), cpu=tk.PENDING)[0] == tk.NONE


def test_a_gone_desk_needs_no_cpu_sample():
    assert decide(eng(), None, cpu=tk.PENDING)[0] == tk.REPLACE


@pytest.mark.parametrize("moved", [10.0, 299.0, 300.0])
def test_a_moving_desk_is_left_alone(moved):
    assert decide(eng(), row(last_movement_seconds=moved))[0] == tk.NONE


@pytest.mark.parametrize("moved", [None, True, "4000"])
def test_unmeasured_movement_is_not_a_stall(moved):
    assert decide(eng(), row(last_movement_seconds=moved))[0] == tk.NONE


def test_a_desk_asking_the_owner_is_never_interrupted():
    assert decide(eng(sent_at=NOW - 9999), row(state="asking")) == (tk.NONE, "desk-asking-owner")


def test_a_desk_waiting_on_its_own_request_is_left_to_that_request_s_watch():
    assert decide(eng(), row(), asking=1) == (tk.NONE, "desk-waiting-on-its-own-request")


# -- the ladder ------------------------------------------------------------------------


def test_past_the_ceiling_a_moving_desk_is_interrupted_once():
    assert decide(eng(sent_at=NOW - 1900), row(last_movement_seconds=5)) == (tk.INTERRUPT, "past-ceiling")
    after = eng(sent_at=NOW - 1900, nudged_at=NOW - 60)
    assert decide(after, row(last_movement_seconds=5))[0] == tk.NONE
    assert decide(after, row(last_movement_seconds=5), now=NOW + 3600)[0] == tk.NONE


def test_a_desk_still_stalled_one_bound_after_the_interrupt_is_replaced():
    e = eng(nudged_at=NOW - 301)
    assert decide(e, row(last_movement_seconds=400)) == (
        tk.REPLACE, "still-stalled-after-interrupt (movement+cpu)")


def test_the_interrupt_gets_one_full_stall_bound_to_work():
    assert decide(eng(nudged_at=NOW - 200), row(last_movement_seconds=4000))[0] == tk.NONE


def test_a_desk_that_moved_after_the_interrupt_is_kept():
    assert decide(eng(nudged_at=NOW - 400), row(last_movement_seconds=30))[0] == tk.NONE


def test_a_gone_desk_is_replaced_at_once():
    assert decide(eng(), None) == (tk.REPLACE, "desk-gone")


@pytest.mark.parametrize("r", [None, row()])
def test_past_the_takeover_bound_nothing_is_done(r):
    decision, why = decide(eng(handovers=2), r)
    assert decision == tk.BOUND and "2 takeover" in why


def test_below_the_bound_takeover_still_happens():
    assert decide(eng(handovers=1), None)[0] == tk.REPLACE


# -- background CPU --------------------------------------------------------------------


def test_cpu_rate_excludes_the_agent_s_own_process():
    samples = iter([(1_000_000, 500_000), (1_258_000, 590_000)])
    clock = iter([100.0, 110.0])
    current = {}

    def cg(pid):
        current["s"] = next(samples)
        return current["s"][0]

    sampler = tk.CpuSampler(cgroup=cg, process=lambda pid: current["s"][1], clock=lambda: next(clock))
    assert sampler.rate(None, 42) == tk.PENDING    # first sample: ask again, never zero
    # measured on the hung desk: 258 ms cgroup, 90 ms the agent itself, over 10 s
    assert sampler.rate(None, 42) == pytest.approx(1.68)


def test_a_failed_read_or_a_new_pid_is_not_a_rate():
    vals = iter([10, None, 20, 30])
    sampler = tk.CpuSampler(cgroup=lambda pid: next(vals), process=lambda pid: 0,
                            clock=iter([1.0, 2.0, 3.0, 4.0]).__next__)
    assert sampler.rate(None, 1) == tk.PENDING
    assert sampler.rate(None, 1) is None           # read failed: unmeasurable
    assert sampler.rate(None, 1) == tk.PENDING     # first sample after the failure
    assert sampler.rate(None, 2) == tk.PENDING     # another process: its own first sample


def test_the_live_row_shape_without_a_unit_is_measured(tmp_path):
    """The inventory row of a framework-held desk has `unit: None` (measured 2026-11-24).
    The real readers must still produce a rate from the pid alone."""
    import os
    pid = os.getpid()
    assert tk.cgroup_usage_usec(pid) is not None, "cgroup v2 not readable here"
    assert tk.process_cpu_usec(pid) is not None
    clock = iter([0.0, 1.0])
    sampler = tk.CpuSampler(clock=lambda: next(clock))
    assert sampler.rate(None, pid) == tk.PENDING
    rate = sampler.rate(None, pid)
    assert isinstance(rate, float) and rate >= 0.0


# -- the interrupt line ----------------------------------------------------------------


def test_the_line_names_the_request_by_pointer_and_asks_for_a_linked_reply():
    line = tk.interrupt_line(eng(), "stalled (movement+cpu)", now=NOW)
    assert "dm-a--b" in line and "2026-11-24T08:04:53.868+01:00" in line
    assert "--re 2026-11-24T08:04:53.868+01:00" in line and "\n" not in line


def test_the_interrupt_is_esc_then_line_then_enter():
    writes = []

    class Client:
        def write(self, label, data):
            writes.append((label, data))
            return 1

    tk.owner_interrupt("beta-desk", "hello  there", client=Client(), sleep=lambda s: None)
    assert writes == [("beta-desk", b"\x1b"), ("beta-desk", b"hello there"), ("beta-desk", b"\r")]


# -- the watch end to end, on real stores ---------------------------------------------


class Fakes:
    def __init__(self, tmp_path):
        self.now = NOW
        self.engagements = eng_mod.EngagementStore(str(tmp_path / "e.json"), clock=lambda: self.now)
        self.mandates = MandateStore(str(tmp_path / "m.json"))
        self.interrupts, self.stops, self.starts = [], [], []
        old = self.mandates.create(kind="desk", goal="Answer requests", project="beta", cwd="/x/beta",
                                   label="beta-desk", unit="set-agent-beta-desk.scope")
        self.old_mandate = old["id"]
        e = self.engagements.open(asker="alpha#aaaaaaaa", project="beta")
        self.engagements.set_desk(e["id"], label="beta-desk", seat="beta#0000dddd", mandate_id=old["id"])
        self.engagements.mark_sent(e["id"], room="dm-a--b", ts="2026-11-24T08:04:53.868+01:00")
        self.eid = e["id"]

    def watch(self, rows, cpu=None):
        def start_desk(project, *, requested_by, takeover):
            self.starts.append((project, requested_by, takeover))
            made = self.mandates.create(kind="desk", goal="Answer requests", project=project, cwd="/x",
                                        label="beta-desk", takeover=takeover)
            return Desk(project=project, label="beta-desk", seat="beta#0000eeee",
                        mandate_id=made["id"], started=True)

        return tk.TakeoverWatch(
            engagements=self.engagements, mandates=self.mandates, rows=rows,
            cpu=lambda unit, pid: cpu, interrupt=lambda label, line: self.interrupts.append((label, line)),
            stop=lambda label: self.stops.append(label), start_desk=start_desk, b=B,
            clock=lambda: self.now)


def _row_for(f, **over):
    return row(mandate={"id": f.old_mandate, "kind": "desk", "project": "beta", "ended": None}, **over)


def test_watch_interrupts_then_replaces_a_hung_desk(tmp_path):
    f = Fakes(tmp_path)
    f.now = NOW + 400
    out = f.watch([_row_for(f)]).run()
    assert out[0]["decision"] == tk.INTERRUPT
    assert f.interrupts and f.interrupts[0][0] == "beta-desk"
    assert f.engagements.get(f.eid)["nudged_at"] == NOW + 400
    assert f.stops == [] and f.starts == []

    f.now = NOW + 400 + 301
    out = f.watch([_row_for(f, last_movement_seconds=5000)]).run()
    assert out[0]["decision"] == tk.REPLACE
    assert f.stops == ["beta-desk"]
    assert f.mandates.get(f.old_mandate)["ended"]["reason"] == "replaced"
    project, requested_by, takeover = f.starts[0]
    assert project == "beta" and requested_by == "alpha#aaaaaaaa"
    assert takeover == {"room": "dm-a--b", "ts": "2026-11-24T08:04:53.868+01:00",
                        "asker": "alpha#aaaaaaaa", "from_seat": "beta#0000dddd",
                        "from_session": "sess-old", "engagement_id": f.eid}
    after = f.engagements.get(f.eid)
    assert after["state"] == "open" and after["handovers"] == 1 and after["nudged_at"] is None
    assert after["desk_seat"] == "beta#0000eeee"


def test_watch_replaces_a_gone_desk_without_stopping_anything(tmp_path):
    f = Fakes(tmp_path)
    out = f.watch([]).run()
    assert out[0]["decision"] == tk.REPLACE and f.stops == [] and len(f.starts) == 1
    assert f.starts[0][2]["from_session"] is None      # the mandate never saw a session


def test_with_autostart_off_a_gone_desk_is_not_replaced(tmp_path, monkeypatch):
    """The owner's brake: a replacement is a stop and a start, and neither happens."""
    monkeypatch.setenv(tk.local_config.env_key("fleet_desk_autostart"), "off")
    f = Fakes(tmp_path)
    out = f.watch([]).run()
    assert (out[0]["decision"], out[0]["why"]) == (tk.NONE, "autostart-off")
    assert f.stops == [] and f.starts == []
    rec = f.engagements.get(f.eid)
    assert rec["handovers"] == 0 and rec["state"] == "open"
    assert f.mandates.get(f.old_mandate).get("ended") is None


def test_in_the_bounded_mode_a_gone_desk_is_not_replaced(tmp_path, monkeypatch):
    monkeypatch.setenv(tk.local_config.env_key("fleet_desk_autostart"), "bounded")
    f = Fakes(tmp_path)
    out = f.watch([]).run()
    assert (out[0]["decision"], out[0]["why"]) == (tk.NONE, "autostart-off")
    assert f.stops == [] and f.starts == [] and f.engagements.get(f.eid)["handovers"] == 0


def test_a_gone_desk_s_session_comes_from_its_mandate(tmp_path):
    """Measured live: a desk replaced because it was gone handed over with no session."""
    f = Fakes(tmp_path)
    f.mandates.observe_session(f.old_mandate, "sess-1")
    f.mandates.observe_session(f.old_mandate, "sess-2")
    f.watch([]).run()
    assert f.starts[0][2]["from_session"] == "sess-2"


def test_watch_leaves_a_busy_desk_alone(tmp_path):
    f = Fakes(tmp_path)
    f.now = NOW + 400
    out = f.watch([_row_for(f)], cpu=150.0).run()
    assert out[0]["decision"] == tk.NONE and not f.interrupts and not f.starts


def test_an_answered_engagement_is_not_watched(tmp_path):
    f = Fakes(tmp_path)
    f.engagements.mark_answered(f.eid, "2026-11-24T09:00:00.000+01:00")
    assert f.watch([]).run() == []


def test_a_failing_start_leaves_the_engagement_open_for_the_next_round(tmp_path):
    f = Fakes(tmp_path)
    w = f.watch([])

    def broken(*a, **k):
        raise RuntimeError("owner down")

    w.start_desk = broken
    out = w.run()
    assert out[0]["decision"] == "error"
    assert f.engagements.get(f.eid)["state"] == "open"
    assert f.engagements.get(f.eid)["handovers"] == 0


# -- the record and the context --------------------------------------------------------


def test_the_takeover_is_kept_on_the_mandate_and_shown_to_the_desk(tmp_path):
    store = MandateStore(str(tmp_path / "m.json"))
    made = store.create(kind="desk", goal="Answer requests that other agents address to beta",
                        project="beta", cwd="/x", label="beta-desk",
                        takeover={"room": "dm-a--b", "ts": "T1", "asker": "alpha#a",
                                  "from_seat": "beta#d", "from_session": "sess-old",
                                  "engagement_id": "e-1", "text": "must not be kept"})
    record = store.get(made["id"])
    assert "text" not in record["takeover"]
    context = mandate_delivery.render_context(record)
    for needle in ("TAKING OVER", "dm-a--b", "T1", "alpha#a", "beta#d", "sess-old",
                   "WITHOUT `--re`", "`--re T1`", "openspec", "`sac dm alpha#a`",
                   "answer IN `dm-a--b`"):
        assert needle in context, needle


def test_a_desk_without_a_takeover_is_told_nothing_about_one(tmp_path):
    store = MandateStore(str(tmp_path / "m.json"))
    made = store.create(kind="desk", goal="Answer", project="beta", cwd="/x", label="beta-desk")
    assert "TAKING OVER" not in mandate_delivery.render_context(store.get(made["id"]))


def test_a_takeover_without_a_place_on_the_bus_is_dropped(tmp_path):
    store = MandateStore(str(tmp_path / "m.json"))
    made = store.create(kind="desk", goal="Answer", project="beta", cwd="/x", label="beta-desk",
                        takeover={"asker": "alpha#a"})
    assert store.get(made["id"])["takeover"] is None


def test_the_handover_fact_does_not_close_the_request(tmp_path):
    """An unlinked entry by the project is not the answer; only a linked one is."""
    root = tmp_path / "bus"
    room = root / "channels" / "dm-a--b"
    room.mkdir(parents=True)
    (room / "beta#0000eeee.md").write_text(
        "## 2026-11-24T09:00:00.000+01:00 — FACT  \nrequest moved\n", encoding="utf-8")
    assert eng_mod.linked_reply("dm-a--b", "2026-11-24T08:04:53.868+01:00", "beta", store_root=root) is None
    with open(room / "beta#0000eeee.md", "a", encoding="utf-8") as handle:
        handle.write("## 2026-11-24T09:10:00.000+01:00 — ANSWER (re: 2026-11-24T08:04:53.868+01:00)\nok\n")
    assert eng_mod.linked_reply("dm-a--b", "2026-11-24T08:04:53.868+01:00", "beta",
                                store_root=root) == "2026-11-24T09:10:00.000+01:00"


def test_the_desk_clock_of_a_released_hold_starts_at_the_release():
    """B-280: a desk cannot have seen a held request before its release."""
    held = eng(sent_at=NOW - 30_000, released_at=NOW - 90)
    assert decide(held, row(last_movement_seconds=5)) == (tk.NONE, "moving")
    assert decide(eng(sent_at=NOW - 30_000), row(last_movement_seconds=5)) == (tk.INTERRUPT, "past-ceiling")
    assert "open for 1 min" in tk.interrupt_line(held, "past-ceiling", now=NOW)


def test_a_replaced_desk_leaves_a_closing_record_with_its_waiting_request(tmp_path, monkeypatch):
    """fleet-close-record: the replaced desk's record holds the request it was holding."""
    from set_orch.fleet import close_record
    monkeypatch.setattr(close_record, "_read_seats", lambda: {})
    f = Fakes(tmp_path)
    f.watch([]).run()
    closing = f.mandates.get(f.old_mandate)["ended"]["closing"]
    assert closing["reason"] == "replaced"
    assert set(closing) >= {"focus", "report", "requests", "open_work"}
    # Read BEFORE the handover moved the request to the new desk.
    assert closing["requests"]["value"]["waiting"] == [f.eid]


def test_terminal_lock_serializes_owner_type_and_is_reentrant():
    """Shared per-label RLock serializes owner_type/owner_interrupt across capture, copilot, and wake."""
    import threading
    from set_orch.fleet import capture as cap

    label = "test-shared-lock-agent"
    assert cap.terminal_lock(label) is tk.terminal_lock(label)

    writes = []
    first_wrote = threading.Event()
    allow_finish = threading.Event()

    class _FakeClient:
        def write(self, lbl: str, data: bytes) -> None:
            writes.append((lbl, data))

    client = _FakeClient()

    # Re-entrant: holding terminal_lock(label) in the same thread must not deadlock owner_type.
    with tk.terminal_lock(label):
        tk.owner_type(label, "hello", client=client, sleep=lambda _s: None)
    assert writes == [(label, b"hello"), (label, b"\r")]

    # Cross-thread serialization: a second thread writing to the same label waits until the first finishes.
    writes.clear()

    def _pause_first(_s: float) -> None:
        first_wrote.set()
        allow_finish.wait(timeout=2.0)

    t1 = threading.Thread(target=tk.owner_type, args=(label, "first"), kwargs={"client": client, "sleep": _pause_first})
    t2 = threading.Thread(target=tk.owner_interrupt, args=(label, "second"), kwargs={"client": client, "sleep": lambda _s: None})
    t1.start()
    assert first_wrote.wait(timeout=2.0)
    t2.start()
    # Give t2 a moment to block on the lock, then release t1.
    threading.Event().wait(0.05)
    assert writes == [(label, b"first")]
    allow_finish.set()
    t1.join(timeout=2.0)
    t2.join(timeout=2.0)
    assert writes == [
        (label, b"first"),
        (label, b"\r"),
        (label, b"\x1b"),
        (label, b"second"),
        (label, b"\r"),
    ]


# --------------------------------------------------------------------------- #
# B-459 — a line typed at a dialog is taken as its answer
# --------------------------------------------------------------------------- #

#: The dialog as captured from a held terminal on 2026-12-31 (addresses replaced). The menu is
#: painted word by word with cursor moves between the words.
_ACCOUNT_DIALOG = (
    "Worked for 3m 12s\r\n\x1b[1mThis session belongs to another account\x1b[22m\r\n"
    "Started as    a@example.com\r\nLogged in as  b@example.com\r\n"
    "\u276f\x1b[1CExit\x1b[1CClaude\x1b[1CCode\r\nChange\x1b[1Clogin\r\n"
    "Copy\x1b[1Cto\x1b[1Cb@example.com\x1b[1Cand\x1b[1Ccontinue\r\n"
    "enter to confirm \u00b7 esc to exit")


class _Terminal:
    def __init__(self, screen):
        self.screen, self.writes = screen, []

    def list_agents(self):
        return [{"label": "a-1", "pid": 4242}]

    def tail(self, label, max_bytes=None):
        return {"data": self.screen.encode("utf-8")}

    def write(self, label, data):
        self.writes.append(data)


def _with_status(monkeypatch, status):
    from set_orch.fleet import auto_answer
    monkeypatch.setattr(auto_answer, "_read_session_record_for_pid",
                        lambda pid, records: {"status": status} if status else None)


@pytest.mark.parametrize("status", ["waiting", None])
@pytest.mark.parametrize("typed", [tk.owner_type, tk.owner_interrupt])
@pytest.mark.parametrize("moved", ["", "\x1b[4A  Exit Claude Code\r\n\u276f Change login"])
def test_nothing_is_typed_at_a_dialog_that_ends_the_session(monkeypatch, status, typed, moved):
    _with_status(monkeypatch, status)
    terminal = _Terminal(_ACCOUNT_DIALOG + moved)
    with pytest.raises(tk.TerminalAtDialog):
        typed("a-1", "[fleet] go on", client=terminal, sleep=lambda _s: None)
    assert terminal.writes == [], "a byte reached the dialog"


def test_an_ordinary_question_stops_the_line_but_not_the_interrupt(monkeypatch):
    """The interrupt's Esc dismisses a question on purpose; the plain line would answer it."""
    _with_status(monkeypatch, "waiting")
    terminal = _Terminal("Which one?\r\n\u276f 1. This\r\n  2. That\r\nEnter to select \u00b7 Esc to cancel")
    with pytest.raises(tk.TerminalAtDialog):
        tk.owner_type("a-1", "go on", client=terminal, sleep=lambda _s: None)
    assert terminal.writes == []
    tk.owner_interrupt("a-1", "go on", client=terminal, sleep=lambda _s: None)
    assert terminal.writes == [b"\x1b", b"go on", b"\r"]


@pytest.mark.parametrize("status, screen", [
    ("idle", _ACCOUNT_DIALOG),                               # the record outranks an old screen
    ("busy", "working"),
    (None, _ACCOUNT_DIALOG + "\r\n" + "the conversation again " * 30),   # answered, then repainted
    (None, "a free prompt"),
])
def test_a_line_is_typed_where_no_dialog_stands(monkeypatch, status, screen):
    _with_status(monkeypatch, status)
    terminal = _Terminal(screen)
    tk.owner_type("a-1", "go on", client=terminal, sleep=lambda _s: None)
    assert terminal.writes == [b"go on", b"\r"]


def test_the_footer_is_known_when_its_words_are_painted_apart(monkeypatch):
    _with_status(monkeypatch, None)
    screen = _ACCOUNT_DIALOG.replace("esc to exit", "esc\x1b[1Cto\x1b[1Cexit")
    with pytest.raises(tk.TerminalAtDialog):
        tk.owner_type("a-1", "go on", client=_Terminal(screen), sleep=lambda _s: None)


def test_a_decided_answer_is_held_until_the_dialog_is_gone():
    """The answer files are consumed before the typing, so a refusal must not drop the answer."""
    from set_orch.fleet import relay_backfill as rb
    typed, refusals = [], [1, 1]

    def type_line(label, line):
        if refusals:
            refusals.pop()
            raise tk.TerminalAtDialog("at a dialog")
        typed.append(line)

    now = [0.0]
    args = dict(clock=lambda: now[0], sleep=lambda s: now.__setitem__(0, now[0] + s), deadline=1e6)
    assert rb._type_when_free(type_line, "a-1", "the answer", label_live=lambda _l: True, **args)
    assert typed == ["the answer"]
    refusals[:] = [1]
    assert not rb._type_when_free(type_line, "a-1", "x", label_live=lambda _l: False, **args)
    assert typed == ["the answer"]
