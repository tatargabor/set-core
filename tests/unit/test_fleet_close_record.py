"""fleet-close-record — the closing record every fleet close writes, held in both directions.

Each requirement of the capability has at least one test that fails without its wiring.
"""

import json
import logging
import os
import stat
import time
from types import SimpleNamespace

import pytest

from set_orch.fleet import close_record as CR
from set_orch.fleet import mandate, mandate_cli


@pytest.fixture(autouse=True)
def _state(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("SET_AGENT_COMM_DIR", str(tmp_path / "bus"))
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)


def _seat(text, at="2026-12-04T01:00:00Z"):
    return SimpleNamespace(focus_text=text, focus_at=at)


def _mandate(**over):
    rec = {"id": "m-1", "kind": "desk", "cwd": "/nowhere", "scope": {"paths": [], "change": None},
           "session_ids": ["S1"], "declared_at": 1000.0, "unit": "set-agent-p-desk.scope"}
    rec.update(over)
    return rec


# --------------------------------------------------------------------------- #
# Requirement: every close writes a closing record
# --------------------------------------------------------------------------- #

def test_a_quiet_desk_records_its_focus_its_answers_and_its_requests():
    engagements = [
        {"id": "e-1", "desk_mandate": "m-1", "state": "answered", "answer_ts": "T1"},
        {"id": "e-2", "desk_mandate": "m-1", "state": "answered", "answer_ts": "T2"},
        {"id": "e-3", "desk_mandate": "m-other", "state": "open"},
    ]
    rec = CR.build("desk-quiet", mandate=_mandate(), seats={"S1": _seat("closing the review")},
                   engagements=engagements, now=2000.0)
    assert rec["focus"] == {"value": {"text": "closing the review", "at": "2026-12-04T01:00:00Z"}}
    assert rec["requests"]["value"]["held"] == 2 and rec["requests"]["value"]["answered"] == 2
    assert rec["requests"]["value"]["waiting"] == []
    assert rec["report"] == {"value": {"answers": ["T1", "T2"]}}
    assert rec["reason"] == "desk-quiet" and rec["session_id"] == "S1"
    assert "cause" not in rec


def test_an_unreadable_registry_is_a_stated_absence_not_a_blank():
    rec = CR.build("desk-quiet", mandate=_mandate(), seats=None, engagements=[])
    assert rec["focus"] == {"unmeasured": "registry-unreadable"}


def test_no_declared_focus_is_said_and_nothing_is_derived_from_the_label():
    rec = CR.build("stopped", mandate=_mandate(label="reviewing-the-docs"), seats={}, engagements=[])
    assert rec["focus"] == {"unmeasured": "no-focus-declared"}
    assert "reviewing" not in json.dumps(rec)


def test_every_field_is_a_value_or_an_unmeasured_reason():
    rec = CR.build("ended", mandate=_mandate(), seats=None, engagements=None,
                   cause={"unmeasured": "cause-unmeasured"})
    for field in ("focus", "report", "requests", "open_work", "cause"):
        assert set(rec[field]) in ({"value"}, {"unmeasured"}), field


def test_a_builder_that_breaks_does_not_stop_the_close(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("source on fire")
    monkeypatch.setattr(CR, "_requests", boom)
    rec = CR.build("desk-quiet", mandate=_mandate(), seats={}, engagements=[])
    assert rec["focus"] == {"unmeasured": "build-failed"}


# --------------------------------------------------------------------------- #
# Requirement: open work only from a declared scope
# --------------------------------------------------------------------------- #

def test_open_work_is_copied_from_the_change_the_scope_names(tmp_path):
    tasks = tmp_path / "openspec" / "changes" / "x" / "tasks.md"
    tasks.parent.mkdir(parents=True)
    tasks.write_text("- [x] a\n- [ ] b\n- [ ] c\n  - [X] d\n- [ ] e\n")
    rec = CR.build("work-idle", mandate=_mandate(cwd=str(tmp_path), scope={"paths": [], "change": "x"}),
                   seats={}, engagements=[])
    assert rec["open_work"] == {"value": {"change": "x", "unticked": 3, "ticked": 2}}


def test_a_scope_with_paths_only_declares_no_open_work(tmp_path):
    rec = CR.build("work-idle", mandate=_mandate(cwd=str(tmp_path), scope={"paths": ["a.py"], "change": None}),
                   seats={}, engagements=[])
    assert rec["open_work"] == {"unmeasured": "not-declared"}


# --------------------------------------------------------------------------- #
# Requirement: an ended mandate names its measured cause
# --------------------------------------------------------------------------- #

def _show(owner_mono_usec=None, scope=None):
    def show(unit, props):
        if unit == CR.OWNER_UNIT:
            return None if owner_mono_usec is None else {
                "ExecMainStartTimestampMonotonic": str(owner_mono_usec)}
        return scope
    return show


def test_an_owner_restart_is_named_from_the_2026_12_04_timings():
    # Wall 10 000 s = mono 500 s. The owner started at wall 9 990 (mono 490 s), the agent long
    # before; the end came 4 s after the owner started — the shape measured that night.
    cause = CR.measure_cause(unit="u.scope", agent_started_at=5000.0, ended_at=9994.0,
                             show=_show(owner_mono_usec=490_000_000), clock=lambda: 10000.0,
                             mono=lambda: 500.0)
    assert cause["value"]["cause"] == "owner-restart"
    assert cause["value"]["owner_started_at"] == pytest.approx(9990.0)


def test_an_owner_that_started_before_the_agent_is_not_the_cause():
    cause = CR.measure_cause(unit=None, agent_started_at=9995.0, ended_at=9999.0,
                             show=_show(owner_mono_usec=490_000_000), clock=lambda: 10000.0,
                             mono=lambda: 500.0)
    assert cause == {"unmeasured": "cause-unmeasured"}


def test_a_loaded_inactive_scope_carries_its_result_and_names_no_guess():
    cause = CR.measure_cause(unit="u.scope", agent_started_at=1.0, ended_at=10.0,
                             show=_show(scope={"LoadState": "loaded", "ActiveState": "inactive",
                                               "Result": "signal"}),
                             clock=lambda: 10.0, mono=lambda: 10.0)
    assert cause == {"value": {"cause": "scope-exited", "result": "signal"}}


def test_b347_owner_reaped_exit_is_recorded_and_surfaced_when_scope_is_unloaded(tmp_path):
    """B-347: when the owner reaps a self-exited or signaled agent and systemd unloads its
    transient scope, measure_cause returns the owner's observed exit instead of cause-unmeasured."""
    import signal

    store = str(tmp_path / "reaped.json")
    # Clean exit (code 0)
    CR.record_reaped_exit(unit="set-agent-a.scope", label="a", pid=1234, status=0, at=9998.0, path=store)
    cause = CR.measure_cause(
        unit="set-agent-a.scope", agent_started_at=5000.0, ended_at=10000.0, alive_at=9995.0,
        show=_show(scope={"LoadState": "not-found", "ActiveState": "inactive", "Result": ""}),
        clock=lambda: 10000.0, mono=lambda: 500.0, kills=lambda: {},
        reaped=lambda u: CR.read_reaped_exit(u, path=store),
    )
    assert cause == {"value": {
        "cause": "owner-reaped", "kind": "exited", "code": 0,
        "description": "exited cleanly", "reaped_at": 9998.0,
    }}

    # Non-zero exit code (status = code << 8 on POSIX)
    CR.record_reaped_exit(unit="set-agent-b.scope", label="b", pid=1235, status=(2 << 8), at=9998.0, path=store)
    cause_err = CR.measure_cause(
        unit="set-agent-b.scope", agent_started_at=5000.0, ended_at=10000.0,
        show=_show(), clock=lambda: 10000.0, mono=lambda: 500.0, kills=lambda: {},
        reaped=lambda u: CR.read_reaped_exit(u, path=store),
    )
    assert cause_err["value"]["cause"] == "owner-reaped"
    assert cause_err["value"]["code"] == 2
    assert cause_err["value"]["description"] == "exited with code 2"

    # Signal kill (status = SIGTERM on POSIX)
    CR.record_reaped_exit(unit="set-agent-c.scope", label="c", pid=1236,
                          status=int(signal.SIGTERM), at=9998.0, path=store)
    cause_sig = CR.measure_cause(
        unit="set-agent-c.scope", agent_started_at=5000.0, ended_at=10000.0,
        show=_show(), clock=lambda: 10000.0, mono=lambda: 500.0, kills=lambda: {},
        reaped=lambda u: CR.read_reaped_exit(u, path=store),
    )
    assert cause_sig["value"]["kind"] == "signaled"
    assert cause_sig["value"]["signal"] == int(signal.SIGTERM)
    assert cause_sig["value"]["signal_name"] == "SIGTERM"

    # A stale reap from BEFORE this agent started is ignored (falls back to cause-unmeasured).
    stale = CR.measure_cause(
        unit="set-agent-a.scope", agent_started_at=9999.0, ended_at=10010.0,
        show=_show(), clock=lambda: 10010.0, mono=lambda: 510.0, kills=lambda: {},
        reaped=lambda u: CR.read_reaped_exit(u, path=store),
    )
    assert stale == {"unmeasured": "cause-unmeasured"}

    # A corrupt reaped-exits store (invalid JSON or invalid UTF-8 bytes) is moved aside, not wiped.
    corrupt_path = tmp_path / "corrupt-reaped.json"
    corrupt_path.write_text("{not valid json", encoding="utf-8")
    CR.record_reaped_exit(unit="set-agent-d.scope", label="d", pid=1237, status=0, at=10000.0, path=str(corrupt_path))
    assert list(tmp_path.glob("corrupt-reaped.json.corrupt.*"))
    assert CR.read_reaped_exit("set-agent-d.scope", path=str(corrupt_path))["code"] == 0

    bad_utf8 = tmp_path / "bad-utf8-reaped.json"
    bad_utf8.write_bytes(b"\xff\xfe")
    CR.record_reaped_exit(unit="set-agent-e.scope", label="e", pid=1238, status=0, at=10001.0, path=str(bad_utf8))
    assert list(tmp_path.glob("bad-utf8-reaped.json.corrupt.*"))
    assert CR.read_reaped_exit("set-agent-e.scope", path=str(bad_utf8))["code"] == 0

    # An unreadable store (OSError) is left untouched rather than overwritten.
    unreadable = tmp_path / "unreadable-reaped.json"
    unreadable.write_text('{"version": 1, "units": {"keep.scope": {"at": 10000.0}}}', encoding="utf-8")
    os.chmod(unreadable, 0)
    try:
        CR.record_reaped_exit(unit="set-agent-f.scope", label="f", pid=1239, status=0, at=10002.0, path=str(unreadable))
    finally:
        os.chmod(unreadable, 0o600)
    assert "keep.scope" in unreadable.read_text(encoding="utf-8")


def test_a_memory_kill_of_its_own_unit_outranks_what_is_inferred():
    from set_orch.fleet.memory_kills import OOMD, Kill
    cause = CR.measure_cause(unit="u.scope", agent_started_at=5000.0, ended_at=9994.0,
                             show=_show(owner_mono_usec=490_000_000), clock=lambda: 10000.0,
                             mono=lambda: 500.0, kills=lambda: {"u.scope": [Kill(9992.0, OOMD)]})
    assert cause == {"value": {"cause": "memory-kill", "by": OOMD, "killed_at": 9992.0}}


def test_an_owner_restart_outranks_the_kernels_kill_of_one_process():
    from set_orch.fleet.memory_kills import KERNEL, Kill
    kw = dict(unit="u.scope", agent_started_at=5000.0, ended_at=9994.0, alive_at=9985.0,
              clock=lambda: 10000.0, mono=lambda: 500.0, kills=lambda: {"u.scope": [Kill(9988.0, KERNEL)]})
    assert CR.measure_cause(show=_show(owner_mono_usec=490_000_000), **kw)["value"]["cause"] == "owner-restart"
    assert CR.measure_cause(show=_show(), **kw)["value"]["cause"] == "memory-kill"


def test_both_kinds_of_agent_are_measured_from_when_they_were_last_seen(monkeypatch):
    from set_orch.api import fleet as api
    seen = []
    monkeypatch.setattr(CR, "measure_cause", lambda **k: seen.append(k["alive_at"]) or CR.unmeasured("x"))
    monkeypatch.setattr(CR, "_read_seats", lambda: {})
    monkeypatch.setattr(api, "_GONE_WATCH", CR.GoneWatch())
    monkeypatch.setattr(api, "_MANDATE_SEEN", {})
    monkeypatch.setattr(api.fleet_mandate, "unit_alive", lambda unit: False)
    api._settle_unmandated([{"agents": [_row()]}])
    api._settle_unmandated([{"agents": []}])
    record = api.fleet_mandate.MandateStore(clock=lambda: time.time() - 600).create(  # past the grace
        kind="work", label="w", project="p", cwd="/x/p", goal="g", requested_by=None, unit="u.scope")
    held = {record["id"]: {**record, "ended": None, "source": "start", "session_ids": ["S1"]}}
    api._settle_mandates([{"agents": [{"session_id": "S1", "mandate": {"id": record["id"]}}]}], held)
    api._settle_mandates([{"agents": []}], held)
    assert len(seen) == 2 and all(isinstance(at, float) for at in seen)


def test_a_slow_listing_does_not_move_the_last_sighting(monkeypatch):
    from set_orch.api import fleet as api
    monkeypatch.setattr(api, "_GONE_WATCH", CR.GoneWatch())
    monkeypatch.setattr(api, "_MANDATE_SEEN", {})
    held = {"m1": {"id": "m1", "ended": None, "source": "start", "session_ids": ["S1"], "operator_at": None}}
    listing = [{"agents": [_row(), {"session_id": "S1", "mandate": {"id": "m1"}}]}]
    for read_at in (50.0, 40.0):               # the second one began earlier and finished later
        api._settle_mandates(listing, held, read_at)
        api._settle_unmandated(listing, read_at)
    assert api._MANDATE_SEEN == {"m1": 50.0}
    assert api._GONE_WATCH._seen["S9"]["last_seen"] == 50.0


def test_the_kill_of_another_unit_is_not_this_ones_cause():
    from set_orch.fleet.memory_kills import OOMD, Kill
    cause = CR.measure_cause(unit="u.scope", agent_started_at=1.0, ended_at=10.0,
                             show=lambda unit, props: None,
                             kills=lambda: {"other.scope": [Kill(9.0, OOMD)]})
    assert cause == {"unmeasured": "cause-unmeasured"}


def test_nothing_readable_is_unmeasured_never_blank():
    cause = CR.measure_cause(unit="u.scope", agent_started_at=1.0, ended_at=10.0,
                             show=lambda unit, props: None)
    assert cause == {"unmeasured": "cause-unmeasured"}


# --------------------------------------------------------------------------- #
# The mandate store carries it — each close path
# --------------------------------------------------------------------------- #

def test_end_stores_the_closing_record():
    store = mandate.MandateStore()
    rec = store.create(kind="desk", goal="g", project="p", cwd="/x", label="p-desk")
    store.end(rec["id"], "desk-quiet", closing={"reason": "desk-quiet", "focus": {"value": 1}})
    assert store.get(rec["id"])["ended"]["closing"]["focus"] == {"value": 1}


def test_end_missing_stores_a_record_for_each_gone_mandate_and_survives_a_broken_builder():
    clock = [1000.0]
    store = mandate.MandateStore(clock=lambda: clock[0])
    a = store.create(kind="desk", goal="g", project="p", cwd="/x", label="a", unit="a.scope")
    b = store.create(kind="desk", goal="g", project="p", cwd="/x", label="b", unit="b.scope")
    clock[0] = 2000.0

    def closing_for(record, at):
        if record["id"] == b["id"]:
            raise RuntimeError("broken")
        return {"reason": "ended", "at": at}
    ended = store.end_missing([], unit_alive=lambda unit: False, closing_for=closing_for)
    assert set(ended) == {a["id"], b["id"]}
    assert store.get(a["id"])["ended"]["closing"] == {"reason": "ended", "at": 2000.0}
    # A broken builder still leaves a record, one that says so — never none (verify W3).
    assert store.get(b["id"])["ended"]["closing"]["focus"] == {"unmeasured": "build-failed"}
    assert store.get(b["id"])["ended"]["closing"]["cause"] == {"unmeasured": "build-failed"}
    assert store.get(b["id"])["ended"]["reason"] == "ended"


def test_the_done_step_writes_the_done_line_into_the_closing_record(monkeypatch):
    store = mandate.MandateStore()
    monkeypatch.setattr(mandate_cli, "_post_to_requester", lambda who, text, quiet=False: None)
    monkeypatch.setattr(mandate_cli, "_stop_label", lambda label: None)
    monkeypatch.setattr(CR, "_read_seats", lambda: {})
    monkeypatch.setattr(mandate_cli, "measure_running_commands", lambda *a, **k: (0, "", []))
    rec = store.create(kind="work", goal="g", project="p", cwd="/x/p", label="p-1",
                       unit="set-agent-p-1.scope", requested_by="other#abcd1234")
    monkeypatch.setenv(mandate.ENV_MANDATE, rec["id"])
    assert mandate_cli.main(["done", "answered all three"]) == 0
    closing = store.get(rec["id"])["ended"]["closing"]
    assert closing["report"] == {"value": {"done_line": "answered all three"}}
    assert closing["reason"] == "agent-done"


def test_the_desk_sweep_records_before_it_stops(monkeypatch):
    from set_orch.api import fleet_mandate as api
    store = mandate.MandateStore()
    rec = store.create(kind="desk", goal="g", project="p", cwd="/x", label="p-desk")
    order = []
    monkeypatch.setattr(api, "_live_rows", lambda: [{
        "mandate": mandate.public(store.get(rec["id"])), "population": "started-here",
        "terminal_label": "p-desk", "session_id": "S1", "pid": 1, "seat": "p#s1",
        "last_movement_seconds": 99999}])
    monkeypatch.setattr(api.fleet_desk, "sweep_decision", lambda row, **k: (api.fleet_desk.STOP, "quiet"))
    monkeypatch.setattr(api.fleet_engagement, "refresh", lambda store: None)
    monkeypatch.setattr(api.close_record, "for_mandate",
                        lambda reason, mid, session_id=None: order.append(("record", reason, session_id))
                        or {"reason": reason})

    class Owner:
        def stop(self, label):
            order.append(("stop", label))
            return {"found": True}
    monkeypatch.setattr(api, "OwnerClient", lambda *a, **k: Owner())
    api.sweep_desks()
    assert order == [("record", "desk-quiet", "S1"), ("stop", "p-desk")]
    assert store.get(rec["id"])["ended"]["closing"] == {"reason": "desk-quiet"}


def test_the_work_sweep_records_before_it_stops(monkeypatch):
    from set_orch.api import fleet_work as api
    from set_orch.api import fleet_mandate
    store = mandate.MandateStore()
    rec = store.create(kind="work", goal="g", project="p", cwd="/x", label="p-1",
                       requested_by="o#1")
    order = []
    monkeypatch.setattr(fleet_mandate, "_live_rows", lambda: [{
        "mandate": mandate.public(store.get(rec["id"])), "terminal_label": "p-1",
        "session_id": "S2", "pid": 2}])
    monkeypatch.setattr(api.work_close, "is_work_agent", lambda row: True)
    monkeypatch.setattr(api.work_close, "decision", lambda row, bound: (api.work_close.STOP, "idle"))
    monkeypatch.setattr(api.close_record, "for_mandate",
                        lambda reason, mid, session_id=None: order.append(("record", reason, session_id))
                        or {"reason": reason})

    class Owner:
        def stop(self, label):
            order.append(("stop", label))
            return {"found": True}
    monkeypatch.setattr(api, "OwnerClient", lambda *a, **k: Owner())
    api.sweep_work_agents()
    assert order == [("record", "work-idle", "S2"), ("stop", "p-1")]
    assert store.get(rec["id"])["ended"]["closing"] == {"reason": "work-idle"}


def test_the_stop_route_records_before_it_stops_and_takes_the_idle_close_reason(monkeypatch):
    from set_orch.api import fleet as api
    store = mandate.MandateStore()
    rec = store.create(kind="desk", goal="g", project="p", cwd="/x", label="p-desk")
    order = []
    monkeypatch.setattr(api.close_record, "build",
                        lambda reason, mandate=None, **k: order.append(("record", reason)) or {"reason": reason})

    class Owner:
        def stop(self, label):
            order.append(("stop", label))
            return {"found": True, "population": "started-here", "gone": True}
    monkeypatch.setattr(api, "OwnerClient", lambda *a, **k: Owner())
    api.fleet_stop_agent("p-desk", reason="idle-close")
    assert order == [("record", "idle-close"), ("stop", "p-desk")]
    ended = store.get(rec["id"])["ended"]
    assert ended["reason"] == "stopped" and ended["closing"] == {"reason": "idle-close"}


def test_the_stop_route_refuses_an_unknown_reason():
    from fastapi import HTTPException
    from set_orch.api import fleet as api
    with pytest.raises(HTTPException) as exc:
        api.fleet_stop_agent("p-desk", reason="because")
    assert exc.value.status_code == 400


def test_idle_close_asks_the_stop_route_as_idle_close():
    from set_orch.fleet import idle_close
    import inspect
    assert "stop?reason=idle-close" in inspect.getsource(idle_close.run)


# --------------------------------------------------------------------------- #
# Requirement: an agent with no mandate still leaves a record
# --------------------------------------------------------------------------- #

def _row(sid="S9", label="op-agent", mandate_=None):
    return {"session_id": sid, "terminal_label": label, "project": "p", "cwd": "/x/p",
            "mandate": mandate_}


def test_an_agent_with_no_mandate_measured_gone_is_returned():
    watch = CR.GoneWatch()
    assert watch.observe([_row()], unit_alive=lambda u: True, unit_of=lambda l: l, now=1.0) == []
    gone = watch.observe([], unit_alive=lambda u: False, unit_of=lambda l: l, now=2.0)
    assert [(g["session_id"], g["label"], g["reason"]) for g in gone] == [("S9", "op-agent", "gone")]


def test_a_gap_in_one_listing_records_nothing_and_is_watched_again():
    watch = CR.GoneWatch(patience=600)
    watch.observe([_row()], unit_alive=lambda u: True, unit_of=lambda l: l, now=1.0)
    assert watch.observe([], unit_alive=lambda u: True, unit_of=lambda l: l, now=2.0) == []
    assert watch.observe([], unit_alive=lambda u: None, unit_of=lambda l: l, now=3.0) == []
    gone = watch.observe([], unit_alive=lambda u: False, unit_of=lambda l: l, now=4.0)
    assert len(gone) == 1


def test_agents_with_a_mandate_or_without_a_label_are_not_watched():
    watch = CR.GoneWatch()
    watch.observe([_row(mandate_={"id": "m"}), _row(sid="S8", label=None)],
                  unit_alive=lambda u: False, unit_of=lambda l: l, now=1.0)
    assert watch.observe([], unit_alive=lambda u: False, unit_of=lambda l: str(l), now=2.0) == []


def test_a_renamed_agent_is_measured_by_the_unit_it_runs_in():
    """One of the two agents killed on 2026-12-24 ran in a unit that kept its older name."""
    asked = []
    watch = CR.GoneWatch()
    watch.observe([{**_row(), "unit": "set-agent-older.scope"}], unit_alive=lambda u: True,
                  unit_of=lambda l: l, now=1.0)
    gone = watch.observe([], unit_alive=lambda u: asked.append(u) or False, unit_of=lambda l: l, now=2.0)
    assert asked == ["set-agent-older.scope"] and gone[0]["unit"] == "set-agent-older.scope"


def test_a_close_that_was_asked_for_keeps_its_reason():
    watch = CR.GoneWatch()
    watch.observe([_row()], unit_alive=lambda u: True, unit_of=lambda l: l, now=1.0)
    watch.expect("op-agent", "idle-close", now=1.5)
    gone = watch.observe([], unit_alive=lambda u: False, unit_of=lambda l: l, now=2.0)
    assert gone[0]["reason"] == "idle-close"


def test_the_listing_writes_a_close_for_a_gone_agent_with_no_mandate(monkeypatch):
    from set_orch.api import fleet as api
    monkeypatch.setattr(api, "_GONE_WATCH", CR.GoneWatch())
    monkeypatch.setattr(api.fleet_mandate, "unit_alive", lambda unit: False)
    monkeypatch.setattr(CR, "_read_seats", lambda: {"S9": _seat("half way through")})
    api._settle_unmandated([{"agents": [_row()]}])
    api._settle_unmandated([{"agents": []}])
    closes = list(CR.CloseStore().closes().values())
    assert len(closes) == 1
    c = closes[0]
    assert (c["session_id"], c["label"], c["reason"]) == ("S9", "op-agent", "gone")
    assert c["focus"]["value"]["text"] == "half way through"


# --------------------------------------------------------------------------- #
# Requirement: flags
# --------------------------------------------------------------------------- #

def test_a_quiet_desk_with_a_waiting_request_is_flagged_unanswered():
    rec = CR.build("desk-quiet", mandate=_mandate(), seats={},
                   engagements=[{"id": "e-1", "desk_mandate": "m-1", "state": "open"}])
    assert CR.flagged(rec) == ["unanswered"]


def test_a_clean_done_is_not_flagged():
    rec = CR.build("agent-done", mandate=_mandate(kind="work"), seats={}, done_line="did it",
                   engagements=[{"id": "e-1", "desk_mandate": "m-1", "state": "answered", "answer_ts": "T"}])
    assert CR.flagged(rec) == []


@pytest.mark.parametrize("reason", ["ended", "stopped", "work-idle", "idle-close", "gone"])
def test_a_cut_close_is_flagged(reason):
    assert CR.flagged({"reason": reason, "requests": {"unmeasured": "none-held"}}) == ["cut"]


def test_replaced_is_not_flagged_on_its_reason_and_no_mandate_is():
    assert CR.flagged({"reason": "replaced", "requests": {"unmeasured": "none-held"}}) == []
    assert CR.flagged({"reason": "desk-quiet"}, had_mandate=False) == ["cut"]


# --------------------------------------------------------------------------- #
# The store, and the never-logged rule
# --------------------------------------------------------------------------- #

def test_the_close_store_is_owner_only_and_dismissals_are_stored():
    store = CR.CloseStore()
    cid = store.add(label="a", project="p", cwd="/x", record={"at": 1e12, "reason": "gone"})
    assert stat.S_IMODE(os.stat(store.path).st_mode) == 0o600
    assert store.dismiss([cid, cid]) == 1
    assert cid in CR.CloseStore().dismissed()


def test_closing_text_is_never_logged(caplog, monkeypatch):
    caplog.set_level(logging.DEBUG)
    secret = "focus naming SecretClient Ltd"
    store = mandate.MandateStore()
    rec = store.create(kind="desk", goal="g", project="p", cwd="/x", label="p-desk")
    closing = CR.build("desk-quiet", mandate=store.get(rec["id"]), session_id="S1",
                       seats={"S1": _seat(secret)}, engagements=[])
    store.end(rec["id"], "desk-quiet", closing=closing)
    CR.CloseStore().add(label="a", project="p", cwd="/x", record=closing)
    assert closing["focus"]["value"]["text"] == secret
    assert "SecretClient" not in caplog.text


# --------------------------------------------------------------------------- #
# Requirement: the fleet screen lists closes until the owner dismisses them
# --------------------------------------------------------------------------- #

@pytest.fixture
def listed(monkeypatch, tmp_path):
    from set_orch.api import fleet_mandate as api
    from set_orch.fleet import discovery
    import time as _time
    NOW = _time.time()
    store = mandate.MandateStore()
    clean = store.create(kind="work", goal="g", project="p", cwd="/x/p", label="clean",
                         requested_by="o#1")
    store.end(clean["id"], "agent-done", closing={
        "at": NOW - 10, "reason": "agent-done", "session_id": "S-clean",
        "report": {"value": {"done_line": "x"}}, "requests": {"unmeasured": "none-held"}})
    cut = store.create(kind="desk", goal="g", project="p", cwd="/x/p", label="cut")
    store.end(cut["id"], "ended", closing={"at": NOW - 30, "reason": "ended", "session_id": "S-cut",
                                           "requests": {"unmeasured": "none-held"}})
    old = store.create(kind="desk", goal="g", project="p", cwd="/x/p", label="old")
    store.end(old["id"], "desk-quiet")          # ended before closing records existed
    agent = CR.CloseStore().add(label="op", project="p", cwd="/x/p",
                                record={"at": NOW - 20, "reason": "gone", "session_id": "S-gone"})
    monkeypatch.setattr(discovery, "session_log_index",
                        lambda *a, **k: {"S-clean": "/t/S-clean.jsonl", "S-gone": "/t/S-gone.jsonl"})
    return api, {"clean": clean["id"], "cut": cut["id"], "old": old["id"], "agent": agent}


def test_closes_are_listed_flagged_first_and_newest_first(listed):
    api, ids = listed
    out = api.fleet_closes()
    assert [r["id"] for r in out["closes"]] == [ids["agent"], ids["cut"], ids["clean"]]
    assert ids["old"] not in [r["id"] for r in out["closes"]]
    assert out["counts"] == {"shown": 3, "flagged": 2, "dismissed": 0}
    by = {r["id"]: r for r in out["closes"]}
    assert by[ids["agent"]]["flags"] == ["cut"] and by[ids["clean"]]["flags"] == []


def test_an_agent_done_close_with_tasks_left_counts_in_the_flagged_number(listed):
    """The header's number, not only the flag: `agent-done` was never flagged before."""
    import json as _json
    import time as _time
    api, ids = listed
    store = mandate.MandateStore()
    left = store.create(kind="work", goal="g", project="p", cwd="/x/p", label="left",
                        requested_by="o#1")
    assert store.add_partial(left["id"], "PARTIAL-LINE-TEXT") is None
    store.end(left["id"], "agent-done", closing={
        "at": _time.time() - 5, "reason": "agent-done", "session_id": "S-left",
        "report": {"value": {"done_line": "x"}}, "requests": {"unmeasured": "none-held"},
        "open_work": {"value": {"change": "c", "unticked": 2, "ticked": 1}}})
    out = api.fleet_closes()
    assert out["counts"] == {"shown": 4, "flagged": 3, "dismissed": 0}
    by = {r["id"]: r for r in out["closes"]}
    assert by[left["id"]]["flags"] == ["open-work"]
    # a partial line stays in the machine-local store: never on the panel's answer
    assert "PARTIAL-LINE-TEXT" not in _json.dumps(out)


def test_a_partial_line_is_never_written_into_a_closing_record():
    import json as _json
    rec = CR.build("agent-done", seats={}, engagements=[], mandate=_mandate(
        kind="work", partials=[{"at": 1.0, "line": "PARTIAL-LINE-TEXT"}]))
    assert "PARTIAL-LINE-TEXT" not in _json.dumps(rec, default=str)


def test_resumability_is_read_from_the_transcripts_at_read_time(listed):
    api, ids = listed
    by = {r["id"]: r for r in api.fleet_closes()["closes"]}
    assert by[ids["clean"]]["resumable"] is True
    assert by[ids["cut"]]["resumable"] is False
    assert by[ids["cut"]]["resume_problem"] == "its transcript is gone"


def test_a_dismissal_is_server_side_and_hides_the_close_everywhere(listed):
    api, ids = listed
    assert api.fleet_closes_dismiss(api.DismissBody(ids=[ids["cut"]])) == {"dismissed": 1}
    assert ids["cut"] not in [r["id"] for r in api.fleet_closes()["closes"]]
    assert ids["cut"] in [r["id"] for r in api.fleet_closes(include_dismissed=True)["closes"]]
    assert api.fleet_closes_dismiss(api.DismissBody(all=True)) == {"dismissed": 2}
    assert api.fleet_closes()["closes"] == []


def test_resume_puts_the_roster_entry_back_and_restores_that_session(listed, monkeypatch):
    from set_orch.fleet import restore as fleet_restore
    from set_orch.fleet import roster
    api, ids = listed
    seen = {}
    monkeypatch.setattr(api.fleet_api, "_known_roots", lambda: {"/x/p"})
    monkeypatch.setattr(fleet_restore, "restore",
                        lambda project, keys=None, **k: seen.update(project=project, keys=keys)
                        or {"started": keys})
    api.fleet_closes_resume(ids["agent"])
    assert seen == {"project": "p", "keys": ["S-gone"]}
    held = roster._load(roster.default_roster_path())[0]["projects"]["p"]
    assert held["S-gone"]["label"] == "op" and held["S-gone"]["cwd"] == "/x/p"


def test_a_close_without_a_transcript_is_refused_not_attempted(listed):
    from fastapi import HTTPException
    api, ids = listed
    with pytest.raises(HTTPException) as exc:
        api.fleet_closes_resume(ids["cut"])
    assert exc.value.status_code == 409


# --------------------------------------------------------------------------- #
# Verify findings, 2026-12-04
# --------------------------------------------------------------------------- #

def test_a_gone_agent_with_no_mandate_records_its_measured_cause(monkeypatch):
    """C1: the no-mandate record holds a cause; an owner restart is named from first_seen."""
    from set_orch.api import fleet as api
    seen = {}

    def fake_cause(*, unit, agent_started_at, ended_at, **k):
        seen.update(unit=unit, started=agent_started_at)
        return {"value": {"cause": "owner-restart", "owner_started_at": 5.0}}
    watch = CR.GoneWatch()
    monkeypatch.setattr(api, "_GONE_WATCH", watch)
    monkeypatch.setattr(api.fleet_mandate, "unit_alive", lambda unit: False)
    monkeypatch.setattr(api.close_record, "measure_cause", fake_cause)
    monkeypatch.setattr(CR, "_read_seats", lambda: {})
    api._settle_unmandated([{"agents": [_row()]}])
    first = watch._seen["S9"]["first_seen"]
    api._settle_unmandated([{"agents": []}])
    c = next(iter(CR.CloseStore().closes().values()))
    assert c["cause"] == {"value": {"cause": "owner-restart", "owner_started_at": 5.0}}
    assert seen["started"] == first and seen["unit"].endswith(".scope")


def test_first_seen_is_kept_across_listings():
    watch = CR.GoneWatch()
    watch.observe([_row()], unit_alive=lambda u: True, unit_of=lambda l: l, now=1.0)
    watch.observe([_row()], unit_alive=lambda u: True, unit_of=lambda l: l, now=9.0)
    assert watch._seen["S9"]["first_seen"] == 1.0 and watch._seen["S9"]["last_seen"] == 9.0


def test_a_no_mandate_close_asked_for_names_the_request_as_its_cause(monkeypatch):
    from set_orch.api import fleet as api
    watch = CR.GoneWatch()
    monkeypatch.setattr(api, "_GONE_WATCH", watch)
    monkeypatch.setattr(api.fleet_mandate, "unit_alive", lambda unit: False)
    monkeypatch.setattr(CR, "_read_seats", lambda: {})
    api._settle_unmandated([{"agents": [_row()]}])
    watch.expect("op-agent", "idle-close")
    api._settle_unmandated([{"agents": []}])
    c = next(iter(CR.CloseStore().closes().values()))
    assert c["cause"] == {"value": {"cause": "closed-on-request:idle-close"}}


def test_a_failed_request_is_unanswered_and_a_withdrawn_one_is_not():
    """W2: a request that failed left its asker without an answer; one withdrawn did not."""
    failed = CR.build("desk-quiet", mandate=_mandate(), seats={},
                      engagements=[{"id": "e-1", "desk_mandate": "m-1", "state": "failed"}])
    assert CR.flagged(failed) == ["unanswered"]
    assert failed["requests"]["value"]["waiting"] == []
    withdrawn = CR.build("desk-quiet", mandate=_mandate(), seats={},
                         engagements=[{"id": "e-1", "desk_mandate": "m-1", "state": "withdrawn"}])
    assert CR.flagged(withdrawn) == []


def test_a_record_written_before_unanswered_existed_still_flags_on_waiting():
    assert CR.flagged({"reason": "desk-quiet", "requests": {"value": {"waiting": ["e-1"]}}}) == ["unanswered"]


def test_a_close_with_no_mandate_id_still_gets_a_record():
    rec = CR.for_mandate("work-idle", None, session_id="S1")
    assert rec["focus"] == {"unmeasured": "no-mandate-id"} and rec["session_id"] == "S1"


def test_a_stop_whose_mandate_cannot_be_read_still_leaves_a_record(monkeypatch):
    """Re-verify W1: the end may succeed on the second read; it must not end without a record."""
    from set_orch.api import fleet as api

    class Unreadable:
        def all(self):
            raise OSError("store busy")
    monkeypatch.setattr(api.fleet_mandate, "MandateStore", lambda *a, **k: Unreadable())
    rec = api._closing_of("p-desk", "stopped")
    assert rec["focus"] == {"unmeasured": "mandate-unreadable"} and rec["reason"] == "stopped"


def test_a_close_whose_write_failed_is_written_on_the_next_round(monkeypatch):
    """Re-verify W2: a failed write handed the close back instead of losing it."""
    from set_orch.api import fleet as api
    monkeypatch.setattr(api, "_GONE_WATCH", CR.GoneWatch())
    monkeypatch.setattr(api.fleet_mandate, "unit_alive", lambda unit: False)
    monkeypatch.setattr(CR, "_read_seats", lambda: {})
    real_add = CR.CloseStore.add
    calls = []

    def flaky(self, **kw):
        calls.append(1)
        if len(calls) == 1:
            raise OSError("disk full")
        return real_add(self, **kw)
    monkeypatch.setattr(CR.CloseStore, "add", flaky)
    api._settle_unmandated([{"agents": [_row()]}])
    api._settle_unmandated([{"agents": []}])          # write fails
    assert CR.CloseStore().closes() == {}
    api._settle_unmandated([{"agents": []}])          # retried
    closes = list(CR.CloseStore().closes().values())
    assert [(c["session_id"], c["reason"]) for c in closes] == [("S9", "gone")]


def test_an_unreadable_mandate_store_is_not_reported_as_no_mandate(monkeypatch):
    from set_orch.fleet import mandate as M

    class Unreadable:
        def get(self, mid):
            raise OSError("busy")
    monkeypatch.setattr(M, "MandateStore", lambda *a, **k: Unreadable())
    rec = CR.for_mandate("work-idle", "m-1")
    assert rec["requests"] == {"unmeasured": "mandate-unreadable"}


# --------------------------------------------------------------------------- #
# Requirement: a close with unticked tasks is flagged (mandate-done-open-work)
# --------------------------------------------------------------------------- #

def test_an_agent_done_close_with_tasks_left_is_flagged_open_work():
    rec = {"reason": "agent-done", "report": {"value": {"done_line": "x"}},
           "open_work": {"value": {"change": "c", "unticked": 2, "ticked": 1}}}
    assert CR.flagged(rec) == ["open-work"]


def test_open_work_flag_is_added_to_other_flags():
    rec = {"reason": "stopped", "open_work": {"value": {"unticked": 1}}}
    assert CR.flagged(rec) == ["cut", "open-work"]


@pytest.mark.parametrize("open_work", [
    {"unmeasured": "not-declared"}, None, "x", [], {"value": None}, {"value": {"unticked": 0}},
    {"value": {"unticked": "3"}}, {"value": {"unticked": True}}, {"value": "x"}])
def test_open_work_that_is_not_a_positive_number_never_flags(open_work):
    assert CR.flagged({"reason": "agent-done", "open_work": open_work}) == []


def test_a_clean_done_with_every_task_ticked_is_not_flagged():
    rec = {"reason": "agent-done", "report": {"value": {"done_line": "x"}},
           "open_work": {"value": {"change": "c", "unticked": 0, "ticked": 4}}}
    assert CR.flagged(rec) == []


def test_unticked_lines_never_raises_and_is_bounded(tmp_path):
    assert CR.unticked_lines(None) == [] and CR.unticked_lines({"scope": "x"}) == []
    assert CR.unticked_lines({"cwd": str(tmp_path), "scope": {"change": "nope"}}) == []
    t = tmp_path / "openspec" / "changes" / "c" / "tasks.md"
    t.parent.mkdir(parents=True)
    t.write_text("- [x] a\n" + "".join(f"- [ ] {i}\n" for i in range(9)))
    got = CR.unticked_lines({"cwd": str(tmp_path), "scope": {"change": "c"}})
    assert got == [f"- [ ] {i}" for i in range(5)]


def test_a_change_named_dot_dot_never_reads_the_folder_above(tmp_path):
    """`..` alone has no separator: joined, it would read `openspec/tasks.md`."""
    from set_orch.fleet import close_record
    (tmp_path / "openspec" / "changes").mkdir(parents=True)
    (tmp_path / "openspec" / "tasks.md").write_text("- [ ] not this change's task\n")
    for name in ("..", " .. ", "a..b"):
        mandate = {"scope": {"change": name}, "cwd": str(tmp_path)}
        measured = close_record.open_work(mandate)
        assert "value" not in measured, (name, measured)
        assert close_record.unticked_lines(mandate) == []
    (tmp_path / "openspec" / "changes" / "real").mkdir()
    (tmp_path / "openspec" / "changes" / "real" / "tasks.md").write_text("- [ ] one\n- [x] two\n")
    real = close_record.open_work({"scope": {"change": "real"}, "cwd": str(tmp_path)})
    assert real["value"]["unticked"] == 1 and real["value"]["ticked"] == 1
