"""The work view (change `fleet-work-view`): cards, states, waits, the arrangement, the routes."""

import json
import subprocess

import pytest
from fastapi import HTTPException

from set_orch.api import fleet as fleet_api
from set_orch.api import fleet_work_view as api
from set_orch.fleet import cards, work_view as V
from set_orch.fleet import requester as R
from set_orch.fleet import state as S
from set_orch.fleet.scopes import unit_name


def row(pid, label, **over):
    out = {"pid": pid, "terminal_label": label, "name": label, "runtime_name": label, "kind": "interactive",
           "unit": unit_name(label), "session_id": f"{pid:08x}-s", "project": "p", "population": "started-here",
           "state": "quiet", "attention": "input", "handover": None, "handover_text": None,
           "excerpt": None, "excerpt_from": None, "mandate": None, "started_by": None}
    out.update(over)
    return out


def by(pid, label="x", state="live"):
    return {"ref": label, "state": state, "pid": pid, "label": label}


def arrange(*rows, **kw):
    return V.arrange({"projects": [{"name": "p", "agents": list(rows)}]}, **kw)


def shape(answer):
    return {(g["kind"], g["name"]): [(a["label"], a["depth"]) for a in g["agents"]] for g in answer["groups"]}


# -- the arrangement ----------------------------------------------------------------- #

def test_a_worker_in_another_project_stays_under_its_starter():
    a = arrange(row(1, "lead"), row(2, "worker", project="q", started_by=by(1, "lead")),
                row(3, "sub", project="r", started_by=by(2, "worker")))
    assert shape(a) == {("project", "p"): [("lead", 0), ("worker", 1), ("sub", 2)]}


def test_a_declared_work_is_inherited_and_can_be_left():
    held = {"c1": {"id": "c1", "unit": unit_name("lead"), "work": "Release 53", "sessions": []},
            "c2": {"id": "c2", "unit": unit_name("other"), "work": "Videos", "sessions": []}}
    a = arrange(row(1, "lead"), row(2, "worker", started_by=by(1)), row(3, "other", started_by=by(1)), cards=held)
    assert shape(a) == {("work", "Release 53"): [("lead", 0), ("worker", 1)], ("work", "Videos"): [("other", 0)]}


def test_a_desk_is_the_top_of_its_own_project():
    desk = row(2, "q-desk", project="q", mandate={"kind": "desk", "project": "q"}, started_by=by(1, "lead"))
    a = arrange(row(1, "lead"), desk, row(3, "worker", project="q", started_by=by(2, "q-desk")))
    assert shape(a) == {("project", "p"): [("lead", 0)], ("project", "q"): [("q-desk", 0), ("worker", 1)]}


def test_an_ended_starter_is_named_and_its_card_still_groups():
    child = row(2, "worker", started_by=by(None, "gone", "ended"))
    node = arrange(child)["groups"][0]["agents"][0]
    assert node["started_by"]["state"] == "ended" and node["started_by"]["label"] == "gone"
    held = {"c": {"id": "c", "label": "gone", "work": "Videos", "sessions": [], "updated_at": 1}}
    assert shape(arrange(child, cards=held)) == {("work", "Videos"): [("worker", 0)]}


def test_two_records_naming_each_other_lose_nobody():
    a = arrange(row(1, "a", started_by=by(2)), row(2, "b", started_by=by(1)), row(3, "c"))
    assert sorted(x["label"] for g in a["groups"] for x in g["agents"]) == ["a", "b", "c"]


# -- one entry per project ------------------------------------------------------------- #

def projects(*rows, **kw):
    return [(p["name"], p["lead_pid"], [(a["pid"], a["depth"]) for a in p["agents"]]) for p in arrange(*rows, **kw)["projects"]]


DESK = {"mandate": {"kind": "desk", "project": "p"}}


def test_the_lead_is_the_session_nobody_started_then_the_desk_then_the_first():
    desk, worker = row(1, "p-desk", **DESK, started_by=by(9)), row(3, "w", started_by=by(2))
    hand = row(2, "mine", process_started_at=50)
    assert projects(desk, hand, worker) == [("p", 2, [(2, 0), (3, 1), (1, 0)])]
    assert projects(desk, row(4, "left", started_by=by(77, state="ended"))) == [("p", 1, [(1, 0), (4, 0)])]
    assert projects(row(4, "left", started_by=by(77, state="ended"))) == [("p", 4, [(4, 0)])]


def test_of_several_hand_started_sessions_the_coordinating_one_leads_then_the_oldest():
    old, new = row(9, "old", process_started_at=10), row(2, "new", process_started_at=20)
    assert projects(new, old)[0][1] == 9
    steering = row(5, "steer", process_started_at=30, provider={"recorded": True, "kind": "coordinate"})
    assert projects(new, old, steering)[0][1] == 5


def test_the_lead_and_the_order_do_not_follow_the_states():
    rows = [row(1, "a", project="b", process_started_at=1), row(2, "b", project="A", process_started_at=2),
            row(3, "c", project="b", process_started_at=3)]
    before = projects(*rows)
    assert [p[0] for p in before] == ["A", "b"]
    for state in ("asking", "working", "quiet"):
        assert projects(*[{**r, "state": state, "attention": None, "last_movement_seconds": 1} for r in rows]) == before


def test_a_declared_work_does_not_take_an_agent_out_of_its_project():
    held = {"c-1": {"id": "c-1", "work": "Release 53", "unit": unit_name("w"), "sessions": []}}
    answer = arrange(row(1, "lead"), row(2, "w", started_by=by(1), project="q"), cards=held)
    assert [g["name"] for g in answer["groups"]] == ["Release 53", "p"]
    assert [(p["name"], [a["pid"] for a in p["agents"]]) for p in answer["projects"]] == [("p", [1, 2])]


def test_a_node_carries_its_directory():
    """The automatic answers fork a lead's session from there (`worker-lead-consultation`)."""
    assert arrange(row(1, "a", cwd="/w/a"))["groups"][0]["agents"][0]["cwd"] == "/w/a"


def test_every_agent_is_in_exactly_one_project_even_when_two_name_each_other():
    assert projects(row(1, "a", started_by=by(2)), row(2, "b", started_by=by(1))) == [("p", 1, [(1, 0), (2, 1)])]


def test_a_checkout_that_is_gone_stays_with_its_project():
    a = arrange(row(1, "lead"), row(2, "w", project="p (deleted)"),
                row(3, "v", project="wt-x (deleted)", mandate={"kind": "work", "project": "p"}))
    assert list(shape(a)) == [("project", "p")]


def test_an_agent_outside_any_repository_can_still_be_opened():
    node = arrange(row(1, "a", project=None))["groups"][0]
    assert node["name"] == "p" and node["agents"][0]["project"] == "p"


# -- states --------------------------------------------------------------------------- #

@pytest.mark.parametrize("over,state", [
    ({"handover": "all_done"}, "done"),
    ({"handover": "all_done", "background_running": True}, "quiet"),
    ({"excerpt": "Minden kész, bezárhatod.", "excerpt_from": "agent"}, "quiet"),
    ({"state": "asking"}, "need"),
    ({"attention": "prompt", "state": "waiting"}, "need"),
    ({"handover": "need_input"}, "need"),
    ({"state": "working", "attention": "working"}, "work"),
    ({"attention": "working"}, "work"),
    ({"handover": "all_done", "attention": "working"}, "work"),
    ({"handover": "waiting_on"}, "wait"),
    ({}, "quiet"),
])
def test_one_state(over, state):
    a = arrange(row(1, "a", **over))
    assert a["groups"][0]["agents"][0]["state"] == state
    assert a["counts"][state] == 1 and sum(a["counts"].values()) == 1


def test_the_lines_say_what_a_label_cannot():
    lines = {n["label"]: n["line"] for n in arrange(
        row(1, "a", state="working", attention="working", tool_elapsed_seconds=8.5 * 3600),
        row(2, "b", handover="all_done", handover_text="the **tab** is on [main](file:///x)"),
        row(3, "c", background_running=True)).get("groups")[0]["agents"]}
    assert lines == {"a": "one command has been running for 8 h", "b": "the tab is on main",
                     "c": "a background command is running"}


def test_a_command_cut_off_by_the_close_is_not_running_after_a_resume():
    import time
    def node(**over):
        return arrange(row(1, "a", state="working", attention="working", tool_elapsed_seconds=500.0,
                           process_started_at=time.time() - 60, **over))["groups"][0]["agents"][0]
    assert node(runtime_status="idle")["state"] == "quiet" and "cut off" in node(runtime_status="idle")["line"]
    assert node(runtime_status="busy")["state"] == "work"      # it has begun a new turn
    assert arrange(row(1, "a", state="working", tool_elapsed_seconds=30.0, runtime_status="idle",
                       process_started_at=time.time() - 60))["counts"]["work"] == 1


def test_a_permission_prompt_is_on_top_and_names_the_tool():
    out = arrange(row(1, "a", state="asking", attention="prompt", waiting_for="permission prompt", tool="Bash",
                      input_wait_seconds=40000.0, last_movement_seconds=300.0))
    agent = out["groups"][0]["agents"][0]
    assert (agent["state"], agent["line"], out["counts"]["need"]) == ("need", "permission prompt: Bash", 1)
    assert agent["needed_seconds"] == 40000.0
    assert arrange(row(1, "a", state="working", input_wait_seconds=None))["groups"][0]["agents"][0]["needed_seconds"] is None


def _log(tmp_path, text):
    path = tmp_path / "s.jsonl"
    path.write_text(json.dumps({"type": "assistant", "timestamp": "2026-12-24T08:00:00Z", "message": {
        "role": "assistant", "content": [{"type": "text", "text": text}]}}) + "\n")
    return S.read_state(str(path), now=1.8e9)


def test_the_wait_line_is_read_with_the_check_it_names(tmp_path):
    st = _log(tmp_path, "Report.\n\nWAITING ON: the release; `git tag --contains fbb2039b` is empty.\n\nMore.")
    assert (st.handover, st.handover_text) == \
        ("waiting_on", "the release; `git tag --contains fbb2039b` is empty.")


def test_an_agent_that_also_waits_has_not_finished(tmp_path):
    assert _log(tmp_path, "ALL DONE: the tab\n\nWAITING ON: the lead").handover == "waiting_on"
    assert _log(tmp_path, "WAITING ON: x\nNEED INPUT: which one?").handover == "need_input"
    assert _log(tmp_path, "It said ALL DONE: somewhere").handover is None


# -- titles --------------------------------------------------------------------------- #

@pytest.mark.parametrize("card,runtime,goal,expected", [
    ({"title": "Backup"}, "Invoice OCR", "g", ("Backup", "card")),
    (None, "Invoice OCR", "g", ("Invoice OCR", "runtime")),
    (None, "Agent mandate session", "Do the backup\nRules: …", ("Do the backup", "goal")),
    (None, "Auto-continue after clear: custom fields", "", ("lbl", "label")),
    (None, "lbl", None, ("lbl", "label")),
])
def test_the_title_and_where_it_came_from(card, runtime, goal, expected):
    assert V.title_of(card, runtime, goal, "lbl") == expected


# -- waits ---------------------------------------------------------------------------- #

@pytest.fixture
def repo(tmp_path):
    def git(*args):
        return subprocess.run(["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@example.com",
                               *args], check=True, capture_output=True, text=True).stdout.strip()
    git("init", "-q")
    git("commit", "-q", "--allow-empty", "-m", "a")
    V._tag_cache.clear()
    return tmp_path, git("rev-parse", "HEAD"), git


def _waiting(root, text):
    return arrange(row(1, "a", handover="waiting_on", handover_text=text, cwd=str(root)))["groups"][0]["agents"][0]


def test_a_released_commit_ends_the_wait(repo):
    root, sha, git = repo
    text = f"the release; `git tag --contains {sha[:8]}` is empty"
    assert _waiting(root, text)["state"] == "wait"
    git("tag", "v0.1.0-s51")
    V._tag_cache.clear()
    node = _waiting(root, text)
    assert node["state"] == "over" and "v0.1.0-s51" in node["line"]


def test_an_unknown_commit_or_a_missing_checkout_keeps_waiting(repo):
    root, _sha, git = repo
    git("tag", "v1")
    assert _waiting(root, "`git tag --contains deadbeef`")["state"] == "wait"
    assert _waiting(root / "gone", "`git tag --contains deadbeef`")["state"] == "wait"


def test_nothing_from_the_line_but_a_commit_id_reaches_a_command(monkeypatch, tmp_path):
    seen = []
    monkeypatch.setattr(V.subprocess, "run", lambda argv, **k: seen.append(argv) or
                        subprocess.CompletedProcess(argv, 0, "", ""))
    V._tag_cache.clear()
    _waiting(tmp_path, "git tag --contains abcdef12; rm -rf / and git tag --contains --exec=x and "
                       "git tag --contains $(id)")
    assert seen == [["git", "-C", str(tmp_path), "tag", "--sort=creatordate", "--contains", "abcdef12"]]


def test_waiting_for_another_agent():
    def state(*others, **kw):
        return arrange(row(1, "a", handover="waiting_on", handover_text="agent:b to finish"), *others, **kw)[
            "groups"][0]["agents"][0]["state"]
    assert state(row(2, "b", state="working", attention="working")) == "wait"
    assert state(row(2, "b", handover="all_done")) == "over"
    assert state(row(2, "b", handover="all_done", background_running=True)) == "wait"
    assert state(sessions=[R.RecordedSession("s", "b", 1.0)]) == "over"
    assert state() == "wait"  # nobody knows a "b"


# -- closed agents -------------------------------------------------------------------- #

def close(label, at, **over):
    return {"id": f"c-{label}-{at}", "label": label, "project": "p", "at": at, "reason": "agent-done",
            "resumable": True, "session_id": f"s-{label}-{at}", "goal": None, "requested_by": None,
            "kind": None, **over}


def test_closed_agents_are_listed_once_in_their_group_and_only_on_request():
    held = {"c1": {"id": "c1", "unit": unit_name("lead"), "label": "lead", "work": "Release", "sessions": []}}
    closes = [close("w", 100.0, requested_by="lead", goal="Do x"), close("w", 90.0), close("old", 10.0),
              close("lead", 95.0), close("q-desk", 99.0, project="q", kind="desk", requested_by="lead"),
              close("sub", 98.0, requested_by="w")]
    sessions = [R.RecordedSession("s-w-100.0", "w", 100.0)]
    a = arrange(row(1, "lead"), cards=held, closes=closes, closed_since=50.0, sessions=sessions)
    got = {g["name"]: [(c["label"], c["times"], c["title"]) for c in g["closed"]] for g in a["groups"]}
    assert got == {"Release": [("w", 2, "Do x"), ("sub", 1, "sub")], "q": [("q-desk", 1, V.DESK_TITLE)]}
    assert a["closed_count"] == 3
    assert arrange(row(1, "lead"), closes=closes)["closed_count"] == 0


def test_a_session_running_under_another_name_is_not_closed():
    a = arrange(row(1, "new-name", session_id="s-old-1.0"), closes=[close("old", 1.0)], closed_since=0.0)
    assert a["closed_count"] == 0


# -- cards ---------------------------------------------------------------------------- #

@pytest.fixture
def store(tmp_path):
    return cards.CardStore(str(tmp_path / "cards.json"), clock=lambda: 1000.0)


def test_a_card_survives_a_clear_a_rename_and_a_resume(store):
    store.set(unit="u1", session_id="s1", label="a", fields={"title": "  Backup \n and restore ", "work": "R53"})
    store.observe([("u1", "s2", "a")])            # /clear
    store.observe([("u1", "s2", "renamed")])      # rename
    store.observe([("u2", "s2", "renamed")])      # closed, then resumed under a new unit
    card = cards.find(store.all(), unit="u2", session_id="s3")
    assert (card["title"], card["work"], card["label"]) == ("Backup and restore", "R53", "renamed")
    assert store.observe([("u2", "s2", "renamed")]) == 0


def test_an_empty_value_removes_the_field_and_an_empty_card(store):
    store.set(unit="u", session_id="s", label="a", fields={"title": "T", "work": "W"})
    assert store.set(unit="u", session_id="s", label="a", fields={"title": ""})["work"] == "W"
    assert store.set(unit="u", session_id="s", label="a", fields={"work": " "}) is None
    assert store.all() == {}


def test_a_reused_name_does_not_hand_over_the_card_of_a_known_session():
    held = {"a": {"id": "a", "unit": "u", "sessions": ["s1"], "updated_at": 9},
            "b": {"id": "b", "unit": "u", "sessions": ["s2"], "updated_at": 1}}
    assert cards.find(held, unit="u", session_id="s2")["id"] == "b"


@pytest.mark.parametrize("fields", [{}, {"title": "New"}])
def test_a_name_given_again_starts_with_its_own_card(store, fields):
    store.set(unit="u", session_id="s1", label="foo", fields={"title": "Old", "work": "W"})
    store.begin(unit="u", label="foo", fields=fields)
    store.observe([("u", "s2", "foo")])
    new, old = (cards.find(store.all(), unit=unit, session_id=sid) for unit, sid in (("u", "s2"), (None, "s1")))
    assert (new or {}).get("title") == fields.get("title") and not (new or {}).get("work")
    assert (old["title"], old["sessions"]) == ("Old", ["s1"])
    store.observe([("u2", "s1", "foo-2")])  # the old one resumed beside it
    assert cards.find(store.all(), unit="u2", session_id="s1")["title"] == "Old"


def test_an_unreadable_file_is_never_overwritten(tmp_path):
    path = tmp_path / "cards.json"
    path.write_text("{broken")
    with pytest.raises(cards.CardsUnreadable):
        cards.CardStore(str(path)).set(unit="u", session_id=None, label="a", fields={"title": "T"})
    assert path.read_text() == "{broken"


# -- routes --------------------------------------------------------------------------- #

@pytest.fixture
def fleet(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    rows = [row(1, "a", handover="all_done"), row(2, "b", handover="all_done"), row(3, "c")]
    listing = {"projects": [{"name": "p", "agents": rows}]}
    monkeypatch.setattr(fleet_api, "fleet_agents", lambda **k: listing)
    monkeypatch.setattr(fleet_api, "fleet_agents_route", lambda **k: listing)
    monkeypatch.setattr(fleet_api, "_mandates_for_listing", lambda: {})
    monkeypatch.setattr(R, "recorded_sessions", lambda path=None: [])
    live = {r["pid"]: r for r in rows}

    class Agent:
        def __init__(self, r):
            self.session_id, self.session_log, self.record = r["session_id"], r["pid"], None
    monkeypatch.setattr(api, "discover_agent", lambda pid: Agent(live[pid]) if pid in live else None)
    monkeypatch.setattr(api, "read_state", lambda log, record=None: S.AgentState(
        state=live[log]["state"], attention=live[log]["attention"], handover=live[log]["handover"],
        background_running=bool(live[log].get("background_running"))))
    stopped = []
    monkeypatch.setattr(fleet_api, "fleet_stop_agent", lambda label, **k: stopped.append(label) or {"found": True})
    return live, stopped


def _close(*items):
    return api.fleet_close_finished(api.CloseFinishedBody(agents=[
        {"label": label, "session_id": sid} for label, sid in items]))


def test_only_what_is_still_finished_is_closed(fleet):
    live, stopped = fleet
    live[2].update(state="working", attention="working")
    out = _close(("a", "00000001-s"), ("b", "00000002-s"), ("c", "00000003-s"), ("gone", "x"))
    assert stopped == out["closed"] == ["a"]
    assert [k["label"] for k in out["kept"]] == ["b", "c", "gone"]


def test_a_new_session_or_a_running_command_keeps_the_agent(fleet):
    live, stopped = fleet
    live[2]["background_running"] = True
    assert len(_close(("a", "an-older-session"), ("b", "00000002-s"))["kept"]) == 2
    assert stopped == []


def test_a_card_is_set_through_the_route_and_shown(fleet):
    assert api.fleet_set_card("a", api.CardBody(title="Backup", work="Release 53")) == \
        {"label": "a", "title": "Backup", "work": "Release 53"}
    answer = api.fleet_work_view(closed_hours=0)
    assert answer["groups"][0]["name"] == "Release 53" and answer["groups"][0]["agents"][0]["title"] == "Backup"
    assert api.fleet_set_card("a", api.CardBody(title=""))["work"] == "Release 53"
    for label, body in (("nobody", {"title": "x"}), ("a", {})):
        with pytest.raises(HTTPException):
            api.fleet_set_card(label, api.CardBody(**body))


def test_an_unreadable_card_file_is_said_not_hidden(fleet, monkeypatch):
    def broken(self):
        raise cards.CardsUnreadable("x")
    monkeypatch.setattr(cards.CardStore, "all", broken)
    answer = api.fleet_work_view(closed_hours=0)
    assert answer["sources"]["cards"] is False and answer["agents"] == 3


def test_a_running_agent_says_that_a_process_of_it_was_killed_for_memory():
    from set_orch.fleet.memory_kills import KERNEL, Kill
    rows = [row(1, "a", unit="ua", process_started_at=100.0), row(2, "b", unit="ub", process_started_at=300.0)]
    answer = arrange(*rows, kills={"ua": [Kill(200.0, KERNEL)], "ub": [Kill(200.0, KERNEL)]})
    got = {a["pid"]: a["memory_kill_at"] for g in answer["groups"] for a in g["agents"]}
    assert got == {1: 200.0, 2: None}          # the second one started after it, under a reused name


def test_a_closed_agent_carries_its_measured_cause():
    close = {"id": "c", "label": "x", "project": "p", "at": 50.0, "reason": "gone",
             "cause": {"value": {"cause": "memory-kill"}}}
    unmeasured = {**close, "id": "d", "label": "y", "cause": {"unmeasured": "cause-unmeasured"}}
    answer = arrange(closes=[close, unmeasured], closed_since=0.0)
    assert {c["label"]: c["cause"] for g in answer["groups"] for c in g["closed"]} == {"x": "memory-kill", "y": None}


@pytest.mark.parametrize("over, state, brief", [
    ({"handover_text": "the next round at 15:28 (`ScheduleWakeup`)."}, V.WAIT, "until 15:28"),
    ({"handover_text": "a request; the one of 11:22:08 is closed"}, V.WAIT, None),
    ({"handover_text": "the run started at 14:39"}, V.WAIT, None),       # when it began, not when it ends
    ({"handover_text": "ScheduleWakeup 15:28, since 14:57"}, V.WAIT, None),
    ({"handover_text": "check: agent:lead-2"}, V.WAIT, "for an agent"),
    ({"handover_text": "the tests", "background_running": True}, V.WAIT, "for its command"),
    ({"tool_elapsed_seconds": 3 * 3600}, V.WORK, "one command, 3 h"),
    ({"tool_elapsed_seconds": 60}, V.WORK, None),
])
def test_the_word_beside_the_title_claims_only_what_is_known(over, state, brief):
    assert V.brief_of(row(1, "a", **over), state) == brief


def _said(tmp_path, *entries, **record):
    log = tmp_path / "s.jsonl"
    log.write_text("".join(json.dumps(e) + "\n" for e in entries))
    return S.read_state(str(log), record={"status": "idle", **record})


def test_when_the_agent_spoke_last_is_told_only_for_a_turn_that_is_over(tmp_path):
    def entry(role, stamp, *blocks):
        return {"type": role, "timestamp": stamp, "message": {"role": role, "content": list(blocks)}}
    text = {"type": "text", "text": "report"}
    report = entry("assistant", "2026-12-24T13:57:12Z", text)
    assert _said(tmp_path, report).said_at == 1798120632.0
    # The person wrote after it: nothing waits for them.
    assert _said(tmp_path, report, entry("user", "2026-12-24T13:58:00Z", text)).said_at is None
    # A notification of the runtime is nobody who read it.
    notice = {**entry("user", "2026-12-24T13:58:00Z", text), "origin": {"kind": "task-notification"}}
    assert _said(tmp_path, report, notice).said_at == 1798120632.0
    call = entry("assistant", "2026-12-24T13:58:00Z", {"type": "tool_use", "id": "t", "name": "Bash", "input": {}})
    assert _said(tmp_path, report, call, status="busy").said_at is None
    asking = entry("assistant", "2026-12-24T13:58:00Z", {"type": "tool_use", "id": "q", "name": "AskUserQuestion", "input": {}})
    assert _said(tmp_path, report, asking, status="waiting").said_at is None


# -- what each runs as ------------------------------------------------------------- #

def runs(recorded, running, provider="anthropic", effort=None, **kw):
    node = row(1, "a", context={"state": "measured", "model": running},
               provider={"recorded": True, "provider": provider, "model": recorded,
                         "kind": "hard", "effort": effort})
    return arrange(node, **kw)["groups"][0]["agents"][0]["runs"]


@pytest.mark.parametrize("recorded,running,provider,effort", [
    ("sonnet", "claude-sonnet-5-6", "anthropic", None),
    ("opus-5-6", "claude-opus-5-6[1m]", "anthropic", None),
    ("opus-1m", "claude-opus-5-6", "anthropic", None),
    ("haiku", "claude-haiku-5-5-20251001", "anthropic", None),
    ("gemini-4-neon-high", "gemini-4-neon-high", "agy", None),
    ("gemini-4-neon", "gemini-4-neon-high", "agy", "high"),
    ("fable", "claude-fable-5-2", "anthropic", None),
    ("sonnet", "glm-5.3", "glm", None),
    ("opus", "<synthetic>", "anthropic", None),
])
def test_two_spellings_of_one_model_are_no_difference(recorded, running, provider, effort):
    assert runs(recorded, running, provider, effort)["differs"] is False


@pytest.mark.parametrize("recorded,running,provider,effort", [
    ("sonnet", "claude-opus-5-6", "anthropic", None),
    ("claude-opus-5-5", "claude-opus-5-6", "anthropic", None),
    ("gemini-4-neon", "gemini-4-neon-low", "agy", "high"),
])
def test_another_model_than_the_recorded_one_is_marked(recorded, running, provider, effort):
    said = runs(recorded, running, provider, effort)
    assert said["differs"] is True
    assert (said["kind"], said["model"], said["running_model"]) == ("hard", recorded, running)


def test_the_machine_s_own_table_decides_what_a_name_means():
    assert runs("sonnet", "claude-sonnet-5-5",
                model_ids={"anthropic": {"sonnet": "claude-sonnet-5-5"}})["differs"] is False


def test_an_agent_without_a_record_shows_its_model_and_no_kind():
    node = row(1, "a", cache={"model": "claude-opus-5-6"}, provider={"recorded": False, "kind": "x"})
    assert arrange(node)["groups"][0]["agents"][0]["runs"] == {
        "kind": None, "provider": None, "model": None, "effort": None,
        "running_model": "claude-opus-5-6", "differs": False}
