"""B-400 … B-403 — why finished work agents stayed open and nobody could say who started them.

Every shape here was read from the live fleet of 2026-12-24: the texts the framework types
into a session, a requester whose session id a `/clear` rotated, one recorded by label, and
one renamed after it started somebody.
"""

import json

import pytest

from set_orch.fleet import idle_close, mandate_cli, mandate_delivery, requester as R, roster, work_close
from set_orch.fleet import state as S
from set_orch.fleet.scopes import unit_name

T0 = "2026-12-24T08:00:00.000Z"
T1 = "2026-12-24T08:00:20.000Z"
NOW = S._epoch("2026-12-24T12:00:00.000Z")


def _typed(text, ts=T1):
    return {"type": "user", "timestamp": ts, "promptSource": "typed", "origin": {"kind": "human"},
            "message": {"role": "user", "content": text}}


def _command(name, args=""):
    return {"type": "user", "timestamp": T0, "message": {"role": "user", "content":
            f"<command-name>/{name}</command-name>\n<command-message>{name}</command-message>\n"
            f"<command-args>{args}</command-args>"}}


def _answer(ts=T1):
    return {"type": "assistant", "timestamp": ts,
            "message": {"role": "assistant", "content": [{"type": "text", "text": "ALL DONE: x"}]}}


def _state(tmp_path, *entries):
    log = tmp_path / "s.jsonl"
    log.write_text("".join(json.dumps(e) + "\n" for e in entries))
    return S.read_state(str(log), now=NOW)


# --------------------------------------------------------------------------- #
# B-400 — text the framework types is not a person
# --------------------------------------------------------------------------- #

INJECTED = [
    "IDLE WAIT RELOADED - this session was cleared after an idle wait (warm-idle): its last turn",
    "Autopilot continue after an automatic /clear (auto-continue): read the reloaded handoff",
    "Autopilot continue after an automatic /clear: read the reloaded handoff in full",
    '\n\n<pasted_content id="5584">\nAutopilot continue after an automatic /clear (auto-continue): read\n</pasted_content id="5584">\n',
    '\n\n<pasted_content id="bc4b">\nIDLE WAIT RELOADED - this session was cleared\n',
    "[fleet] Your request in bus room dm-a--b at 2026-12-23T14:04:42.123+01:00 was answered",
    "This session is being continued from a previous conversation that ran out of context.",
]


@pytest.mark.parametrize("text,person", [
    ("/handoff", False), ("/clear", False), ("/compact", False),
    ("/handoff 0101-a43d", True), ("/handoff kész vagy?", True), ("haladunk?", True)])
def test_a_watcher_command_in_an_agy_transcript_is_not_a_person(text, person):
    """B-468: `agy` records the command as bare text, without Claude's <command-name> wrapper."""
    line = json.dumps({"type": "USER_INPUT", "source": "USER_EXPLICIT", "created_at": T1,
                       "content": f"<USER_REQUEST>\n{text}\n</USER_REQUEST>\n<ADDITIONAL_METADATA>x</ADDITIONAL_METADATA>"})
    assert (S._human_entry_epoch(line) is not None) is person


@pytest.mark.parametrize("text", INJECTED)
def test_text_the_framework_typed_is_not_a_person(tmp_path, text):
    assert _state(tmp_path, _typed(text), _answer()).last_human_input_age is None


def test_both_start_prompts_are_not_a_person(tmp_path):
    prompts = [v for v in vars(mandate_delivery).values()
               if isinstance(v, str) and v.startswith("You were started ")]
    assert len(prompts) == 2, "a start prompt was added or renamed: hold it here too"
    for prompt in prompts:
        assert _state(tmp_path, _typed(prompt), _answer()).last_human_input_age is None


@pytest.mark.parametrize("entry", [_command("clear"), _command("compact"), _command("handoff")])
def test_a_command_the_watcher_types_is_not_evidence_of_a_person(tmp_path, entry):
    assert _state(tmp_path, entry, _answer()).last_human_input_age is None


@pytest.mark.parametrize("entry", [
    _typed("zarhatok itt?"),
    _typed("why did it say IDLE WAIT RELOADED - this session was cleared?"),
    _typed('<pasted_content id="1">\nIDLE WAIT RELOADED - this\n</pasted_content id="1">\nwhat is this?'),
    _typed('<pasted_content id="1">\nsome log line\n</pasted_content id="1">'),
    _command("handoff", "1222-a596"),
    _command("opsx:apply"),
])
def test_what_a_person_typed_still_is(tmp_path, entry):
    assert _state(tmp_path, entry, _answer()).last_human_input_age is not None


def _row(state, **over):
    row = {"state": "quiet", "attention": "input", "runtime_status": "idle", "tool": None,
           "kind": "interactive", "population": "started-here", "terminal_label": "worker",
           "last_movement_seconds": 3 * 3600.0,
           "last_human_input_seconds": state.last_human_input_age,
           "session_age_seconds": state.session_age,
           "mandate": {"kind": "work", "requested_by": "proj-desk", "ended": None,
                       "declared_at": NOW - 16 * 3600}}
    row.update(over)
    return row


def test_a_finished_work_agent_is_closed_after_an_auto_clear(tmp_path):
    st = _state(tmp_path, _command("clear"), _typed(INJECTED[0]), _answer())
    assert work_close.decision(_row(st), bound=7200, now=NOW) == ("stop", "work-idle")


def test_a_work_agent_a_person_typed_into_is_kept(tmp_path):
    st = _state(tmp_path, _command("clear"), _typed(INJECTED[0]), _typed("zarhatok itt?"), _answer())
    assert work_close.decision(_row(st), bound=7200, now=NOW) == ("keep", "operator-took-over")


@pytest.mark.parametrize("over,why", [
    ({"handover": "waiting_on"}, "declared-waiting"), ({"background_running": True}, "busy")])
def test_an_agent_that_waits_or_still_runs_something_is_not_forgotten(tmp_path, over, why):
    row = _row(_state(tmp_path, _command("clear"), _typed(INJECTED[0]), _answer()), **over)
    assert work_close.decision(row, bound=7200, now=NOW) == ("keep", why)


def test_a_takeover_outlives_the_clear_that_hides_it(tmp_path):
    from set_orch.fleet.mandate import MandateStore
    store = MandateStore(str(tmp_path / "m.json"), clock=lambda: NOW - 16 * 3600)
    rec = store.create(goal="g", project="p", cwd="/x", label="worker", requested_by="proj-desk")
    typed = _row(_state(tmp_path, _typed("zarhatok itt?"), _answer()))
    at = work_close.typed_after_brief(typed, NOW)
    assert at == pytest.approx(S._epoch(T1))
    assert store.mark_operator(rec["id"], at) and not store.mark_operator(rec["id"], at + 1)
    cleared = _row(_state(tmp_path, _command("clear"), _typed(INJECTED[0]), _answer()))
    cleared["mandate"] = MandateStore(str(tmp_path / "m.json")).get(rec["id"])
    assert cleared["mandate"]["operator_at"] == at
    assert work_close.decision(cleared, bound=7200, now=NOW) == ("keep", "operator-took-over")


def test_text_typed_into_an_agy_session_is_judged_the_same_way():
    def agy(text):
        return json.dumps({"type": "USER_INPUT", "source": "USER_EXPLICIT", "created_at": T1,
                           "content": f"<USER_REQUEST>{text}</USER_REQUEST>"})
    assert S._human_entry_epoch(agy("[fleet] Your request was answered")) is None
    assert S._human_entry_epoch(agy("zarhatok itt?")) is not None


def test_a_cleared_session_is_unattended_since_its_start_not_unmeasured(tmp_path):
    st = _state(tmp_path, _command("clear"), _typed(INJECTED[0]), _answer())
    assert st.session_age == pytest.approx(4 * 3600)
    row = _row(st)
    assert idle_close.classify(row, 3 * 3600) == idle_close.CLOSE
    assert idle_close.classify(row, 5 * 3600) == idle_close.KEEP_RECENT


def test_with_neither_measured_an_agent_is_kept():
    row = {"kind": "interactive", "terminal_label": "a"}
    assert S.attended_seconds(row) is None
    assert idle_close.classify(row, 1) == idle_close.KEEP_UNMEASURED


# --------------------------------------------------------------------------- #
# B-401, B-403 — who the recorded requester is today
# --------------------------------------------------------------------------- #

OLD, NEW = "724ede33-69e2-4204-82c9-50f63591df66", "0efb4a06-0000-4000-8000-000000000000"


def _live(pid=1, label="lead", unit=None, sid=NEW, mandate=None):
    return R.LiveAgent(pid=pid, label=label, unit=unit or unit_name(label), session_id=sid, mandate_id=mandate)


def test_a_requester_that_was_cleared_resolves_through_the_roster():
    d = R.Directory([_live()], {}, [R.RecordedSession(OLD, "lead", 5.0)])
    assert d.resolve("proj#724ede33") == {"state": "live", "pid": 1, "label": "lead"}


def test_a_requester_that_was_cleared_resolves_through_its_mandate():
    d = R.Directory([_live(label="new-name", unit="x.scope", mandate="m-1")],
                    {"m-1": {"id": "m-1", "session_ids": [OLD, NEW], "label": "whatever", "declared_at": 1}})
    assert d.resolve("proj#724ede33")["pid"] == 1


def test_a_renamed_requester_resolves_by_the_name_it_was_started_under():
    renamed = _live(label="disk-cleanup", unit=unit_name("set-core-1409"))
    d = R.Directory([renamed, _live(pid=2, label="other")])
    # Before the rename and after it, its environment says the same thing.
    assert d.resolve("set-core-1409") == {"state": "live", "pid": 1, "label": "disk-cleanup"}
    assert d.resolve("disk-cleanup")["pid"] == 1


def test_cleared_and_then_renamed():
    renamed = _live(label="disk-cleanup", unit=unit_name("set-core-1409"))
    d = R.Directory([renamed], {}, [R.RecordedSession(OLD, "set-core-1409", 5.0)])
    assert d.resolve("set-core#724ede33")["pid"] == 1


def test_a_requester_that_ended_says_ended_and_a_stranger_says_unresolved():
    d = R.Directory([_live()], {}, [R.RecordedSession(OLD, "video-round", 5.0)])
    assert d.resolve("proj#724ede33") == {"state": "ended", "pid": None, "label": "video-round"}
    assert d.resolve("video-round")["state"] == "ended"
    assert d.resolve("proj#ffffffff") == {"state": "unresolved", "pid": None, "label": None}
    assert d.resolve("proj") == {"state": "unresolved", "pid": None, "label": None}


def test_an_agent_given_the_name_later_is_not_the_requester():
    asked = 1000.0
    late = R.LiveAgent(pid=9, label="foo", unit=unit_name("foo"), session_id=NEW, started_at=5000.0)
    sessions = [R.RecordedSession(NEW, "foo", 6000.0, 5000.0), R.RecordedSession(OLD, "foo", 900.0, 800.0)]
    d = R.Directory([late], {}, sessions)
    assert d.resolve("foo", asked) == {"state": "ended", "pid": None, "label": "foo"}
    assert d.resolve("p#724ede33", asked)["state"] == "ended"
    assert d.sessions_of("foo", asked) == [OLD]
    # Asked after it started: it is the one.
    assert d.resolve("foo", 5500.0)["pid"] == 9


def test_an_agent_renamed_and_then_resumed_answers_to_its_old_name(tmp_path):
    # B-409: the resumed process has a unit of the NEW name; only its session knows the old one.
    from set_orch.fleet import roster
    path = str(tmp_path / "fleet-roster.json")
    roster.ensure_entry("p", OLD, label="set-core-1409", cwd="/x", last_seen=900.0, path=path)
    assert roster.relabel(OLD, "disk-cleanup", path=path) == 1
    resumed = R.LiveAgent(pid=3, label="disk-cleanup", unit=unit_name("disk-cleanup"), session_id=OLD,
                          started_at=5000.0)
    d = R.Directory([resumed], {}, R.recorded_sessions(path))
    assert d.resolve("set-core-1409", 1000.0) == {"state": "live", "pid": 3, "label": "disk-cleanup"}
    assert OLD in d.sessions_of("set-core-1409", 1000.0)
    # An agent that never had the name does not get it, and with nobody live it has ended.
    other = R.LiveAgent(pid=4, label="other", unit=unit_name("other"), session_id=NEW)
    assert R.Directory([other], {}, R.recorded_sessions(path)).resolve("set-core-1409", 1000.0)["state"] == "ended"


def test_an_old_name_follows_its_agent_and_nobody_else():
    S = R.RecordedSession
    renamed = S(OLD, "x", 6000.0, 900.0, ("lead",))
    # Resumed at 5000 and cleared at 6000: the running session never had the old name.
    cleared = R.LiveAgent(pid=3, label="x", unit=unit_name("x"), session_id=NEW, started_at=5000.0)
    assert R.Directory([cleared], {}, [S(NEW, "x", 7000.0, 6000.0), renamed]).resolve("lead", 1000.0)["pid"] == 3
    # Another agent was given the name and asked: the first holder does not answer for it.
    later = [renamed, S("c" * 8, "lead", 3000.0, 2000.0)]
    assert R.Directory([cleared], {}, later).resolve("lead", 2500.0)["state"] == "ended"
    assert R.Directory([cleared], {}, later).resolve("lead", 1000.0)["pid"] == 3
    # The label was free again and went to a new agent, long after the renamed session ended.
    stranger = R.LiveAgent(pid=5, label="x", unit=unit_name("x"), session_id=NEW, started_at=9000.0)
    assert R.Directory([stranger], {}, [renamed]).resolve("lead", 1000.0)["state"] == "ended"
    # A desk's label is an address.
    desk = S(OLD, "x", 6000.0, 900.0, ("p-desk",))
    assert R.Directory([cleared], {}, [desk]).resolve("p-desk", 1000.0)["state"] == "ended"


def test_the_roster_keeps_the_names_a_session_had(tmp_path):
    from set_orch.fleet import roster
    path = str(tmp_path / "fleet-roster.json")
    roster.ensure_entry("p", OLD, label="a", cwd="/x", path=path)
    for name in ("b", "b", "c", "a"):
        roster.relabel(OLD, name, path=path)
    [row] = R.recorded_sessions(path)
    assert (row.label, row.former) == ("a", ("b", "c"))


def test_a_desk_and_a_restored_agent_are_still_the_requester():
    desk = R.LiveAgent(pid=1, label="p-desk", unit=unit_name("p-desk"), session_id=NEW, started_at=5000.0)
    assert R.Directory([desk]).resolve("p-desk", 1000.0)["pid"] == 1
    restored = R.LiveAgent(pid=2, label="lead", unit=unit_name("lead"), session_id=OLD, started_at=5000.0)
    d = R.Directory([restored], {}, [R.RecordedSession(OLD, "lead", 6000.0, 900.0)])
    assert d.resolve("lead", 1000.0)["pid"] == 2


def test_the_start_of_this_process_is_measured():
    import os
    import time
    at = R.process_started_at(os.getpid())
    assert at is None or 0 <= time.time() - at < 3600
    assert R.process_started_at(2 ** 30) is None


def test_the_roster_is_read_newest_first_and_again_when_it_changed(tmp_path):
    path = tmp_path / "fleet-roster.json"

    def write(*rows):
        path.write_text(json.dumps({"version": 1, "projects": {"p": {
            sid: {"session_id": sid, "label": label, "cwd": "/x", "project": "p",
                  "kind": "interactive", "first_seen": seen, "last_seen": seen}
            for sid, label, seen in rows}}}))

    write((OLD, "a", 1.0), (NEW, "b", 2.0))
    assert [s.label for s in R.recorded_sessions(str(path))] == ["b", "a"]
    write((OLD, "a", 1.0), (NEW, "bb", 2.0), ("c" * 8, "c", 3.0))
    assert [s.label for s in R.recorded_sessions(str(path))] == ["c", "bb", "a"]
    assert R.recorded_sessions(str(tmp_path / "absent.json")) == []


def test_the_listing_says_who_started_each_agent_and_counts_downwards(monkeypatch):
    from set_orch.api import fleet as api
    monkeypatch.setattr(R, "recorded_sessions", lambda path=None: [R.RecordedSession(OLD, "lead", 5.0)])

    def row(pid, label, parent=None, source="recorded"):
        return {"pid": pid, "terminal_label": label, "unit": unit_name(label), "session_id": f"{pid}",
                "mandate": None, "parent": {"seat": parent, "source": source} if parent else None,
                "descendants": {"known": False, "live": 0, "pids": [], "live_only": True, "reason": "r"}}
    rows = [row(1, "lead"), row(2, "w-a", "proj#724ede33"), row(3, "w-b", "lead"),
            row(4, "w-c", "nobody-knows"), row(5, "w-d", "w-d"), row(6, "sub", "p#1", "ancestry"), row(7, "mine", R.OPERATOR)]
    api._attach_lineage([{"name": "p", "agents": rows[:3]}, {"name": "q", "agents": rows[3:]}], {})
    assert [(r["started_by"] or {}).get("state") for r in rows] == \
        [None, "live", "live", "unresolved", "unresolved", None, None]
    assert rows[1]["parent"] == {"seat": "proj#724ede33", "source": "recorded"}
    assert rows[0]["descendants"]["pids"] == [2, 3] and rows[0]["descendants"]["known"]
    assert rows[1]["descendants"]["known"] is False


# --------------------------------------------------------------------------- #
# B-402 — a finished agent whose requester was recorded by label can end itself
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize("running", [True, False])
def test_a_label_requester_is_told_at_its_seat(monkeypatch, running):
    listing = {"projects": [{"agents": [{"pid": 1, "terminal_label": "proj-desk", "session_id": NEW,
                                         "unit": unit_name("proj-desk")}] if running else []}]}
    monkeypatch.setattr(mandate_cli, "_live_listing", lambda: listing)
    monkeypatch.setattr(R, "recorded_sessions", lambda path=None: [R.RecordedSession(OLD, "proj-desk", 5.0)])
    # The registry keeps the seat under the id from before the clear.
    monkeypatch.setattr(mandate_cli.bus_addressed, "seats_of_sessions",
                        lambda ids: ["proj#724ede33"] if ids == [OLD] else [])
    assert mandate_cli._requester_seat("proj-desk", {}) == "proj#724ede33"


def test_a_seat_is_used_as_it_is_and_an_unknown_name_is_not_invented(monkeypatch):
    monkeypatch.setattr(mandate_cli, "_live_listing", lambda: pytest.fail("a seat needs no lookup"))
    assert mandate_cli._requester_seat("proj#724ede33", {}) == "proj#724ede33"
    monkeypatch.setattr(mandate_cli, "_live_listing", lambda: {})
    monkeypatch.setattr(R, "recorded_sessions", lambda path=None: [])
    assert mandate_cli._requester_seat("some-project", {}) == "some-project"


# --------------------------------------------------------------------------- #
# B-461 — a requester recorded by its runtime id, `claude:<prefix>`
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize("listing, recorded, seat_under", [
    # running, and never cleared
    ({"projects": [{"agents": [{"pid": 1, "session_id": OLD}]}]}, [], OLD),
    # cleared since: the seat may be under the new id or still under the old one
    ({"projects": [{"agents": [{"pid": 1, "terminal_label": "lead", "session_id": NEW,
                                "unit": unit_name("lead"), "process_started_at": 2.0}]}]},
     [R.RecordedSession(OLD, "lead", 5.0)], NEW),
    ({"projects": [{"agents": [{"pid": 1, "terminal_label": "lead", "session_id": NEW,
                                "unit": unit_name("lead"), "process_started_at": 2.0}]}]},
     [R.RecordedSession(OLD, "lead", 5.0)], OLD),
    # gone: its seat stays in the registry and the line waits there
    ({}, [R.RecordedSession(OLD, "lead", 5.0)], OLD),
])
def test_a_runtime_id_requester_is_told_at_its_seat(monkeypatch, listing, recorded, seat_under):
    monkeypatch.setattr(mandate_cli, "_live_listing", lambda: listing)
    monkeypatch.setattr(R, "recorded_sessions", lambda path=None: recorded)
    monkeypatch.setattr(mandate_cli.bus_addressed, "seats_of_sessions",
                        lambda ids: ["proj#724ede33"] if ids == [seat_under] else [])
    assert mandate_cli._requester_seat(f"claude:{OLD[:8]}", {}) == "proj#724ede33"


@pytest.mark.parametrize("label", ["lead", "proj-desk"])
@pytest.mark.parametrize("started", [50.0, 9000.0, None])
def test_a_runtime_id_never_reaches_somebody_else_with_the_same_label(monkeypatch, label, started):
    """The label was given again, before or after the request; its new holder asked for nothing."""
    monkeypatch.setattr(mandate_cli, "_live_listing", lambda: {"projects": [{"agents": [
        {"pid": 2, "terminal_label": label, "session_id": NEW, "unit": unit_name(label),
         "process_started_at": started}]}]})
    monkeypatch.setattr(R, "recorded_sessions", lambda path=None: [
        R.RecordedSession(NEW, label, 9500.0, 50.0), R.RecordedSession(OLD, label, 5.0, 1.0)])
    monkeypatch.setattr(mandate_cli.bus_addressed, "seats_of_sessions",
                        lambda ids: ["other#1"] if ids == [NEW] else [])
    ref = f"claude:{OLD[:8]}"
    assert mandate_cli._requester_seat(ref, {}, 100.0) == ref


def test_a_runtime_id_follows_its_agent_through_the_mandate(monkeypatch):
    monkeypatch.setattr(mandate_cli, "_live_listing", lambda: {"projects": [{"agents": [
        {"pid": 3, "terminal_label": "lead", "session_id": NEW, "mandate": {"id": "m-1"}}]}]})
    monkeypatch.setattr(R, "recorded_sessions", lambda path=None: [])
    monkeypatch.setattr(mandate_cli.bus_addressed, "seats_of_sessions",
                        lambda ids: ["proj#724ede33"] if ids == [NEW] else [])
    records = {"m-1": {"id": "m-1", "label": "lead", "session_ids": [OLD, NEW], "declared_at": 1.0}}
    assert mandate_cli._requester_seat(f"claude:{OLD[:8]}", records, 100.0) == "proj#724ede33"


# --------------------------------------------------------------------------- #
# B-469 — a requester that sits on the bus without a session id (an `agy` agent)
# --------------------------------------------------------------------------- #

@pytest.fixture
def sessionless_bus(tmp_path, monkeypatch):
    root = tmp_path / "bus"
    root.mkdir()
    (root / "registry.json").write_text(json.dumps({"agents": {
        "proj": {"agent": "proj", "project": "/w/proj",
                 "seats": {"proj": {"session": None}, "proj#bdc5f8ea": {"session": "bdc5"}}},
        "other": {"agent": "other", "project": "/w/other", "seats": {"other#1": {"session": "1"}}}}}))
    monkeypatch.setenv("SET_AGENT_COMM_DIR", str(root))
    monkeypatch.setattr(R, "recorded_sessions", lambda path=None: [])
    return root


@pytest.mark.parametrize("over,second,seat", [
    ({}, None, "proj"),
    ({"cwd": "/w/other"}, None, "proj-lead"),
    ({"cwd": None}, None, "proj-lead"),
    # A Claude agent never sits there: the seat is somebody else's, and a send to it would count as told.
    ({"provider": {"provider": "anthropic"}}, None, "proj-lead"),
    # Two `agy` agents in one folder: the seat does not say which.
    ({}, {"pid": 2, "cwd": "/w/proj", "provider": {"provider": "agy"}}, "proj-lead"),
    ({}, {"pid": 2, "cwd": "/w/proj", "provider": {"provider": "anthropic"}}, "proj"),
])
def test_a_live_requester_without_a_session_seat_is_told_at_its_folders_seat(
        monkeypatch, sessionless_bus, over, second, seat):
    lead = {"pid": 1, "terminal_label": "proj-lead", "session_id": NEW, "cwd": "/w/proj", "seat": None,
            "provider": {"provider": "agy"}, "unit": unit_name("proj-lead"), **over}
    listing = {"projects": [{"agents": [lead] + ([second] if second else [])}]}
    monkeypatch.setattr(mandate_cli, "_live_listing", lambda: listing)
    assert mandate_cli._requester_seat("proj-lead", {}) == seat


def test_a_requester_that_has_ended_is_not_guessed_from_a_folder(monkeypatch, sessionless_bus):
    monkeypatch.setattr(mandate_cli, "_live_listing", lambda: {})
    assert mandate_cli._requester_seat("proj-lead", {}) == "proj-lead"


@pytest.mark.parametrize("name,opens", [("proj", True), ("other", False), ("unknown", False)])
def test_only_a_seat_without_a_session_opens_a_room_by_its_bare_name(monkeypatch, sessionless_bus, name, opens):
    asked = []

    def fake_run(argv, **kw):
        asked.append(argv)
        return type("P", (), {"returncode": 0, "stdout": '{"room": "dm-a--proj"}', "stderr": ""})()
    monkeypatch.setattr(mandate_cli.subprocess, "run", fake_run)
    assert mandate_cli._pair_room("sac", name) == ("dm-a--proj" if opens else None)
    assert bool(asked) is opens


def test_an_ended_session_is_not_told_through_whoever_has_its_label_now(monkeypatch, sessionless_bus):
    """`claude:<prefix>` names one session; the label went to an `agy` agent since."""
    monkeypatch.setattr(R, "recorded_sessions", lambda path=None: [R.RecordedSession(OLD, "proj-lead", 5.0)])
    monkeypatch.setattr(mandate_cli, "_live_listing", lambda: {"projects": [{"agents": [
        {"pid": 1, "terminal_label": "proj-lead", "session_id": NEW, "cwd": "/w/proj", "seat": None,
         "provider": {"provider": "agy"}, "unit": unit_name("proj-lead")}]}]})
    ref = f"claude:{OLD[:8]}"
    assert mandate_cli._requester_seat(ref, {}) == ref


def test_the_report_of_a_worker_without_a_session_seat_is_seen(sessionless_bus):
    room = sessionless_bus / "channels" / "dm-a--proj"
    room.mkdir(parents=True)
    (room / "proj.md").write_text("## 2027-01-01T22:00:00.000+01:00 — ANSWER → lead#abcd1234\nbody\n")
    record = {"declared_at": 1000.0, "cwd": "/w/proj", "session_ids": [NEW]}
    assert mandate_cli._check_already_reported(record, "lead#abcd1234", {}) == ("2027-01-01T22:00:00.000+01:00", True)


@pytest.mark.parametrize("second,found", [(None, True), ("agy", False), ("anthropic", True)])
def test_the_reply_wake_finds_an_asker_without_a_session_seat(sessionless_bus, second, found):
    """Measured 2027-01-01: two answers to `agy` askers were recorded as "asker gone" while both ran."""
    from set_orch.fleet import takeover
    lead = {"pid": 1, "session_id": NEW, "cwd": "/w/proj", "seat": None, "provider": {"provider": "agy"}}
    rows = [lead] + ([{"pid": 2, "session_id": "x", "cwd": "/w/proj", "seat": None,
                       "provider": {"provider": second}}] if second else [])
    got = takeover._asker_row("proj", rows, owner_pid=lambda seat: None)
    assert got is (lead if found else None)
    assert takeover._asker_row("proj#bdc5f8ea", rows, owner_pid=lambda seat: None) is None
