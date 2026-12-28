"""The one-line input: whose text it is, and what the model may not do with it."""

import json

import pytest

from set_orch.fleet import capture, drafts

REGISTRY = [{"name": "alpha", "path": "/w/alpha"}, {"name": "beta", "path": "/w/beta"},
            {"name": "old", "path": "/w/old", "archived": True}]
WORK = {"projects": [{"name": "alpha", "lead_pid": 1, "agents": [{"pid": 1, "depth": 0}, {"pid": 2, "depth": 1}]}],
        "groups": [{"agents": [
            {"pid": 1, "title": "Steers alpha", "label": "alpha-1", "session_id": "s1", "state": "need", "last_movement_seconds": 60,
             "line": "SECRET LINE"},
            {"pid": 2, "title": "Export", "label": "x", "session_id": "s2", "state": "done", "last_movement_seconds": 7200}],
            "closed": [{"project": "beta", "title": "Import", "at": 400.0, "reason": "agent-done"}]}]}


def route(text, reply=None, aliases=None):
    prompts = []

    def ask(prompt):
        prompts.append(prompt)
        if isinstance(reply, Exception):
            raise reply
        return (reply if isinstance(reply, str) or reply is None else json.dumps(reply)), "why"
    return capture.route(text, work=WORK, registry=REGISTRY, aliases=aliases, ask=ask, now=lambda: 1000.0), prompts


def test_a_line_addressed_to_one_project_needs_no_model_and_goes_to_its_lead():
    out, prompts = route("Beta: run the import again")
    assert not prompts and [(p["project"], p["to"], p["root"]) for p in out["parts"]] == [("beta", None, "/w/beta")]
    out, prompts = route("alpha: fix the export")
    assert not prompts and out["parts"][0]["to"]["pid"] == 1


@pytest.mark.parametrize("text", ["in alpha update the notes of the meeting", "alpha: do X, and beta: do Y",
                                  "note: tell alpha", "update the notes of the meeting"])
def test_a_name_found_anywhere_else_decides_nothing(text):
    out, prompts = route(text, aliases={"meeting": "beta"})
    assert len(prompts) == 1 and "beta: meeting" in prompts[0] and out["parts"][0]["project"] is None


def test_two_projects_are_cut_in_the_owners_own_words():
    text = "do X in alpha,  also check Y in beta"
    out, _ = route(text, {"parts": [{"project": "alpha", "text": "do X in alpha"}, {"project": "beta", "text": "also check Y in beta"}]})
    assert [(p["project"], p["text"]) for p in out["parts"]] == [("alpha", "do X in alpha"), ("beta", "also check Y in beta")]


def test_words_that_are_in_no_part_are_named():
    text = "do not delete X in alpha, and check Y in beta"
    out, _ = route(text, {"parts": [{"project": "alpha", "text": "delete X in alpha"}, {"project": "beta", "text": "check Y in beta"}]})
    assert out["left_out"] == "do not"
    out, _ = route(text, {"parts": [{"project": "alpha", "text": "do not delete X in alpha"}, {"project": "beta", "text": "check Y in beta"}]})
    assert out["left_out"] is None


def test_a_source_that_could_not_be_read_is_said_to_the_model():
    assert {"could not be read, so this list is incomplete": ["closes"]} in capture.snapshot(
        {**WORK, "sources": {"cards": True, "closes": False}}, 1000.0)


@pytest.mark.parametrize("reply", [
    {"parts": [{"project": "alpha", "text": "delete alpha"}, {"project": "beta", "text": "also check Y in beta"}]},
    {"parts": [], "answer": None}, {"parts": "x"}, {"parts": 1}, "no json", None, RuntimeError("down"),
])
def test_words_the_owner_did_not_say_and_a_failed_model_leave_the_choice_to_the_owner(reply):
    text = "do X in alpha, also check Y in beta"
    out, _ = route(text, reply)
    assert out["parts"] == [{"text": text, "project": None, "to": None, "root": None}] and out["note"]


def test_a_single_part_keeps_the_whole_text_and_an_unknown_project_is_no_project():
    out, _ = route("fix the login please", {"parts": [{"project": "gamma", "text": "fix the login"}]})
    assert [(p["project"], p["text"]) for p in out["parts"]] == [(None, "fix the login please")]
    assert "old" not in [p["name"] for p in out["projects"]]


def test_a_question_about_the_fleet_is_answered_from_titles_and_states_only():
    out, prompts = route("what finished?", {"parts": [], "answer": "Export and Import."})
    assert out["answer"] == "Export and Import." and out["parts"] == []
    assert "Export: finished, last moved 2 h ago" in prompts[0] and "beta: Import, closed 10 min ago" in prompts[0]
    assert "SECRET LINE" not in prompts[0]


def test_a_question_beside_an_order_is_answered_and_not_sent():
    out, _ = route("fix the login in alpha. What finished?", {"parts": [{"project": "alpha", "text": "fix the login in alpha."}],
                                                               "answer": "Export."})
    assert out["answer"] == "Export." and [p["text"] for p in out["parts"]] == ["fix the login in alpha."]
    assert out["left_out"] == "What finished?"


def test_text_that_looks_like_a_placeholder_is_left_alone():
    _, prompts = route("what is {fleet} and {projects}?", {"parts": [], "answer": "x"})
    assert prompts[0].rstrip().endswith("what is {fleet} and {projects}?")


def test_target_prefers_named_coordinator_and_desk_over_generic_lead_and_supports_model_agent_pick(caplog):
    multi_work = {
        "projects": [
            {"name": "alpha", "lead_pid": 10, "agents": [
                {"pid": 10, "depth": 0}, {"pid": 11, "depth": 1}, {"pid": 12, "depth": 1},
                {"pid": 13, "depth": 1}, {"pid": 14, "depth": 1}, {"pid": 15, "depth": 1},
            ]},
            {"name": "beta", "lead_pid": 20, "agents": [
                {"pid": 20, "depth": 0}, {"pid": 21, "depth": 1}, {"pid": 22, "depth": 1},
            ]},
        ],
        "groups": [{"agents": [
            {"pid": 10, "project": "alpha", "title": "alpha-1528", "label": "alpha-1528", "session_id": "s10", "state": "quiet", "desk": False, "runs": {"kind": None}},
            {"pid": 11, "project": "alpha", "title": "Alpha coordinator", "label": "alpha-koordinátor", "session_id": "s11", "state": "work", "desk": False, "runs": {"kind": "coordinate"}},
            {"pid": 12, "project": "alpha", "title": "Stage builder", "label": "alpha-builder", "session_id": "s12", "state": "quiet", "desk": False, "runs": {"kind": "fix"}},
            {"pid": 13, "project": "alpha", "title": "Old coordinator", "label": "alpha-coord-99", "session_id": "s13", "state": "done", "desk": False, "runs": {"kind": "coordinate"}},
            {"pid": 14, "project": "gamma", "title": "Foreign coord", "label": "gamma-koordinator", "session_id": "s14", "state": "work", "desk": False, "runs": {"kind": "coordinate"}},
            {"pid": 15, "project": "alpha (deleted)", "title": "Non-matching coord fix", "label": "alpha-coord-fix", "session_id": "s15", "state": "quiet", "desk": False, "runs": {"kind": "fix"}},
            {"pid": 20, "project": "beta", "title": "Desk", "label": "beta-desk", "session_id": "s20", "state": "work", "desk": True, "runs": {"kind": "coordinate"}},
            {"pid": 21, "project": "beta", "title": "Coord impl", "label": "fleet-super-coordinator-impl", "session_id": "s21", "state": "work", "desk": False, "runs": {"kind": "fix"}},
            {"pid": 22, "project": "beta", "title": "Coding lane", "label": "beta-build-1228", "session_id": "s22", "state": "work", "desk": False, "runs": {"kind": "coordinate"}},
        ], "closed": []}],
    }
    # Default routing picks own accented coordinator over generic lead, non-suffix coord-fix, foreign coord, and done coord.
    prompts = []
    out = capture.route(
        "how is alpha?",
        work=multi_work,
        registry=REGISTRY,
        ask=lambda p: (prompts.append(p), json.dumps({"parts": [{"project": "alpha", "agent": None, "text": "how is alpha?"}], "answer": None}), "ok")[1:],
        now=lambda: 1000.0,
    )
    assert out["parts"][0]["to"]["label"] == "alpha-koordinátor"
    assert out["parts"][0]["to"]["state"] == "work"
    assert "[agent: alpha-koordinátor]" in prompts[0]
    proj_map = {p["name"]: p for p in out["projects"]}
    assert [a["label"] for a in proj_map["alpha"]["agents"]] == [
        "alpha-koordinátor", "alpha-1528", "alpha-builder", "alpha-coord-fix", "gamma-koordinator", "alpha-coord-99",
    ]
    # `fleet-super-coordinator-impl` does NOT match tier 0, so desk beats it; non-lead coordinate lane beats fix lane.
    assert [a["label"] for a in proj_map["beta"]["agents"]] == ["beta-desk", "beta-build-1228", "fleet-super-coordinator-impl"]
    assert proj_map["beta"]["to"]["label"] == "beta-desk"

    # Model-picked specialist agent is honored; unknown agent falls back to the coordinator and logs at debug.
    out_spec = capture.route(
        "tell the builder to fix stages",
        work=multi_work,
        registry=REGISTRY,
        ask=lambda p: (json.dumps({"parts": [{"project": "alpha", "agent": "alpha-builder", "text": "tell the builder to fix stages"}], "answer": None}), "ok"),
        now=lambda: 1000.0,
    )
    assert out_spec["parts"][0]["to"]["label"] == "alpha-builder"

    with caplog.at_level("DEBUG", logger="set_orch.fleet.capture"):
        out_bad = capture.route(
            "status in alpha",
            work=multi_work,
            registry=REGISTRY,
            ask=lambda p: (json.dumps({"parts": [{"project": "alpha", "agent": "nonexistent", "text": "status in alpha"}], "answer": None}), "ok"),
            now=lambda: 1000.0,
        )
    assert out_bad["parts"][0]["to"]["label"] == "alpha-koordinátor"
    assert "nonexistent" in caplog.text

    # `project:` prefix fast path honors one explicitly named live agent without calling the model...
    called = []
    out_fast = capture.route(
        "alpha: tell alpha-builder to fix stages",
        work=multi_work,
        registry=REGISTRY,
        ask=lambda p: (called.append(p), None, "unused")[1:],
        now=lambda: 1000.0,
    )
    assert not called and out_fast["by"] == "name" and out_fast["parts"][0]["to"]["label"] == "alpha-builder"

    # ...while naming two distinct agents falls through to the model so it can split them.
    out_two_named = capture.route(
        "alpha: tell alpha-builder X and ask alpha-koordinátor Y",
        work=multi_work,
        registry=REGISTRY,
        ask=lambda p: (called.append(p), json.dumps({"parts": [
            {"project": "alpha", "agent": "alpha-builder", "text": "tell alpha-builder X"},
            {"project": "alpha", "agent": "alpha-koordinátor", "text": "ask alpha-koordinátor Y"},
        ], "answer": None}), "ok")[1:],
        now=lambda: 1000.0,
    )
    assert len(called) == 1 and [p["to"]["label"] for p in out_two_named["parts"]] == ["alpha-builder", "alpha-koordinátor"]


def test_target_ranking_tiers_2_3_4_and_foreign_deleted_child():
    work = {
        "projects": [
            {"name": "alpha", "lead_pid": 1, "agents": [{"pid": 1, "depth": 0}, {"pid": 2, "depth": 1}, {"pid": 3, "depth": 1}, {"pid": 4, "depth": 1}]},
            {"name": "beta", "lead_pid": 10, "agents": [{"pid": 10, "depth": 0}, {"pid": 11, "depth": 1}]},
        ],
        "groups": [{"agents": [
            {"pid": 1, "project": "alpha", "title": "Coord lead", "label": "alpha-lead", "session_id": "s1", "state": "quiet", "desk": False, "runs": {"kind": "coordinate"}},
            {"pid": 2, "project": "alpha", "title": "Other coord", "label": "alpha-sub", "session_id": "s2", "state": "work", "desk": False, "runs": {"kind": "coordinate"}},
            {"pid": 3, "project": "alpha", "title": "Fix lane", "label": "alpha-fix", "session_id": "s3", "state": "work", "desk": False, "runs": {"kind": "fix"}},
            {"pid": 4, "project": "gamma (deleted)", "title": "Foreign coord", "label": "gamma-coord", "session_id": "s4", "state": "work", "desk": False, "runs": {"kind": "coordinate"}},
            {"pid": 10, "project": "beta", "title": "Hand lead", "label": "beta-1500", "session_id": "s10", "state": "quiet", "desk": False, "runs": {"kind": None}},
            {"pid": 11, "project": "beta", "title": "Coord child", "label": "beta-coord-1432", "session_id": "s11", "state": "work", "desk": False, "runs": {"kind": "coordinate"}},
        ], "closed": []}],
    }
    assert [t["label"] for t in capture._targets("alpha", work)] == ["alpha-lead", "alpha-sub", "alpha-fix", "gamma-coord"]
    # Trailing digits after `coord` (`beta-coord-1432`) still match tier 0.
    assert [t["label"] for t in capture._targets("beta", work)] == ["beta-coord-1432", "beta-1500"]


# -- sending --------------------------------------------------------------------------- #

FREE = {"pid": 7, "session_id": "s", "population": "started-here", "terminal_label": "a-1", "state": "quiet", "attention": "input",
        "runtime_status": "idle", "last_human_input_seconds": 900.0, "instructable": True}


@pytest.fixture
def send(monkeypatch):
    from set_orch.api import fleet_capture as api
    capture.terminal_queue.clear()
    done = []
    monkeypatch.setattr(api.takeover, "owner_type", lambda label, line: done.append(("typed", label, line)))
    monkeypatch.setattr(api.fleet_api, "fleet_instruct_agent", lambda pid, body: done.append(("bus", pid, body.text)) or {"outcome": "x"})
    # Avoid spawning background polling threads during synchronous unit tests.
    real_enqueue = capture.terminal_queue.enqueue

    def sync_enqueue(pid, sid, label, text, **kw):
        kw.pop("list_rows", None)
        kw.pop("list_rows_fresh", None)
        kw.pop("type_line", None)
        pos = real_enqueue(pid, sid, label, text, **kw)
        done.append(("queued", label, text))
        return pos
    monkeypatch.setattr(capture.terminal_queue, "enqueue", sync_enqueue)

    def run(text="do X", session="s", **over):
        monkeypatch.setattr(api.fleet_api, "fleet_agents_route", lambda **k: {"projects": [{"agents": [{**FREE, **over}]}]})
        try:
            res = api.fleet_capture_send(api.SendBody(pid=7, session_id=session, text=text))
        except api.HTTPException as exc:
            return done, exc.detail["reason"]
        return done, None if res.get("outcome") != "queued" else "outcome:queued"
    yield run
    capture.terminal_queue.clear()


def test_a_lead_at_a_free_prompt_gets_the_owners_words_in_its_terminal(send):
    assert send(instructable=False) == ([("typed", "a-1", "do X")], None)


def test_a_recently_used_lead_still_accepts_an_explicit_operator_tell(send):
    """An explicit send from `tell` is not blocked by `last_human_input_seconds` when no draft stands."""
    assert send(last_human_input_seconds=5.0, instructable=False) == ([("typed", "a-1", "do X")], None)


def test_a_working_lead_uses_bus_when_instructable_and_server_queues_otherwise(send):
    """A busy enrolled agent uses the bus; a busy framework-held agent without a bus seat is held on the server
    (never typed while working!) and delivered once at_free_prompt becomes true."""
    assert send(state="working", runtime_status="busy", attention="working", instructable=True) == ([("bus", 7, "do X")], None)
    done, tag = send(state="working", runtime_status="busy", attention="working", instructable=False)
    assert tag == "outcome:queued" and done[-1] == ("queued", "a-1", "do X")
    done2, tag2 = send(state="quiet", runtime_status="busy", attention="working", instructable=False)
    assert tag2 == "outcome:queued" and done2[-1] == ("queued", "a-1", "do X")
    # Command prefixes are still refused before queuing.
    _, cmd_err = send(text="/clear", state="working", runtime_status="busy", attention="working", instructable=False)
    assert "is a command" in cmd_err


def test_working_agent_with_dialog_or_draft_is_never_queued_or_typed(send):
    for over in (
        {"state": "working", "runtime_status": "waiting"},
        {"state": "working", "attention": "prompt"},
        {"state": "asking", "runtime_status": "busy"},
    ):
        _, reason = send(**over, instructable=False)
        assert "dialog" in reason.lower()
    drafts.feed("a-1", b"partial")
    try:
        _, reason = send(state="working", runtime_status="busy", attention="working", instructable=False)
        assert "half-written line" in reason
    finally:
        drafts.feed("a-1", b"\r")


def test_terminal_queue_delivers_only_at_free_prompt_and_drops_on_session_change():
    q = capture.TerminalQueue(ttl_s=60.0, settle_s=10.0)
    typed = []
    q.enqueue(7, "s1", "a-1", "first", now=10.0)
    q.enqueue(7, "s1", "a-1", "second", now=11.0)
    # Busy -> stays queued, never typed
    busy = {**FREE, "session_id": "s1", "state": "working", "runtime_status": "busy", "attention": "working"}
    assert q.step(lambda: [busy], lambda l, t: typed.append((l, t)), now=15.0) == []
    assert typed == [] and q.pending_count(7) == 2
    # Transient owner-unreachable poll (`population == "unknown"`, `terminal_label == None`) -> preserved, NOT dropped!
    unknown_owner = {**FREE, "session_id": "s1", "population": "unknown", "terminal_label": None}
    assert q.step(lambda: [unknown_owner], lambda l, t: typed.append((l, t)), now=16.0) == []
    assert q.pending_count(7) == 2
    # Free prompt -> delivers ONLY the first message this tick (FIFO, max 1 per agent per tick)
    free = {**FREE, "session_id": "s1"}
    assert q.step(lambda: [free], lambda l, t: typed.append((l, t)), now=20.0) == ["delivered:a-1"]
    assert typed == [("a-1", "first")] and q.pending_count(7) == 1
    # Within settle cooldown while still reading idle -> waits instead of hammering a busy terminal
    assert q.step(lambda: [free], lambda l, t: typed.append((l, t)), now=22.0) == []
    assert q.pending_count(7) == 1
    # Fresh check spots a dialog right before typing -> holds cleanly
    dialog = {**FREE, "session_id": "s1", "attention": "prompt"}
    assert q.step(lambda: [free], lambda l, t: typed.append((l, t)), list_rows_fresh=lambda: [dialog], now=35.0) == []
    assert q.pending_count(7) == 1
    # Session changed before second could deliver -> dropped cleanly and recorded in recent_events
    moved = {**FREE, "session_id": "s2"}
    assert q.step(lambda: [moved], lambda l, t: typed.append((l, t)), now=36.0) == ["dropped:a-1"]
    assert q.pending_count(7) == 0 and any(e["kind"] == "dropped" for e in q.recent_events())


def test_direct_send_enqueues_behind_pending_items_to_preserve_fifo(send):
    _, tag1 = send(text="first", state="working", runtime_status="busy", attention="working", instructable=False)
    assert tag1 == "outcome:queued"
    # Even if the agent looks idle a beat later, a second send queues behind `first` instead of overtaking it.
    done, tag2 = send(text="second", instructable=False)
    assert tag2 == "outcome:queued" and done[-2:] == [("queued", "a-1", "first"), ("queued", "a-1", "second")]


def test_terminal_queue_drops_expired_entries():
    q = capture.TerminalQueue(ttl_s=30.0)
    typed = []
    q.enqueue(7, "s1", "a-1", "stale", now=0.0)
    busy = {**FREE, "session_id": "s1", "state": "working", "runtime_status": "busy"}
    assert q.step(lambda: [busy], lambda l, t: typed.append((l, t)), now=31.0) == ["expired:a-1"]
    assert typed == [] and q.pending_count() == 0


def test_capture_routes_reject_foreign_origin():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from set_orch.api import fleet_capture as api
    app = FastAPI()
    app.include_router(api.router)
    client = TestClient(app)
    r1 = client.post("/api/fleet/capture", json={"text": "hi"}, headers={"Origin": "https://evil.example"})
    r2 = client.post("/api/fleet/capture/send", json={"pid": 7, "session_id": "s", "text": "hi"},
                     headers={"Origin": "https://evil.example"})
    assert r1.status_code == 403 and r2.status_code == 403


@pytest.mark.parametrize("over", [{"state": "asking"}, {"attention": "prompt"}, {"runtime_status": "waiting"},
                                  {"runtime_status": None}, {"terminal_label": None}, {"population": "elsewhere"}])
def test_nothing_is_typed_where_it_could_answer_a_question_or_run_into_a_line(send, over):
    assert send(**over) == ([("bus", 7, "do X")], None)
    done, reason = send(**over, instructable=False)
    assert len(done) == 1 and "terminal" in reason.lower()


def test_a_finished_turn_that_asks_for_a_line_gets_one(send):
    assert send(attention="prompt", handover="need_input") == ([("typed", "a-1", "do X")], None)


def test_nothing_is_typed_behind_a_half_written_line(send):
    drafts.feed("a-1", b"do not pu")
    try:
        assert send() == ([("bus", 7, "do X")], None)
        _, reason = send(instructable=False)
        assert "half-written line" in reason
    finally:
        drafts.feed("a-1", b"\r")
    assert send()[0][-1][0] == "typed"


def test_stale_draft_clears_after_newer_submitted_prompt_while_live_draft_persists(send, tmp_path):
    """A half-written line from before a submitted prompt (e.g. relay continuation) clears via absolute
    `last_prompt_submitted_at`, whereas an unsent draft typed after the last prompt stays protected
    even on a stale cached row or after an Esc interrupt or `AskUserQuestion` answer."""
    from set_orch.fleet import state as fleet_state

    drafts.clear("a-1")
    try:
        # C1: submit at t=0, draft typed at t=1.0 -> even checked hours later with a cached row, NOT cleared!
        drafts.feed("a-1", b"still typing", now=1.0)
        # Focus/mouse control reports must NOT refresh `_updated_at` (S1).
        drafts.feed("a-1", b"\x1b[I\x1b[<35;10;5M", now=100.0)
        assert drafts.stands("a-1", last_prompt_submitted_at=0.0) is True
        # Within 2s slack -> still kept
        assert drafts.stands("a-1", last_prompt_submitted_at=2.5) is True
        # Strictly newer submitted prompt (> 2s after draft at t=1.0, despite focus report at t=100.0) -> cleared!
        assert drafts.stands("a-1", last_prompt_submitted_at=5.0) is False
        assert drafts.stands("a-1") is False

        # C2: verify state.read_state() excludes Esc interrupts, AskUserQuestion answers, and queued prompts
        log = tmp_path / "claude.jsonl"
        entries = [
            {"type": "user", "timestamp": "2026-12-28T20:00:00Z", "promptSource": "typed", "message": {"content": "initial prompt"}},
            {"type": "assistant", "timestamp": "2026-12-28T20:00:05Z", "message": {"content": [{"type": "text", "text": "ok"}]}},
            {"type": "user", "timestamp": "2026-12-28T20:05:00Z", "message": {"content": [{"type": "text", "text": "[Request interrupted by user for tool use]"}]}},
            {"type": "user", "timestamp": "2026-12-28T20:06:00Z",
             "toolUseResult": {"questions": [{"question": "Go?"}], "answers": {"Go?": "Yes"}},
             "message": {"content": [{"type": "tool_result", "tool_use_id": "t1", "content": 'User has answered your questions: "Go?"="Yes"'}]}},
            {"type": "user", "timestamp": "2026-12-28T20:07:00Z", "promptSource": "queued",
             "origin": {"kind": "human"}, "message": {"content": "queued earlier while working"}},
        ]
        log.write_text("\n".join(json.dumps(e) for e in entries) + "\n", encoding="utf-8")
        st = fleet_state.read_state(str(log))
        t_initial = fleet_state._epoch("2026-12-28T20:00:00Z")
        assert st.last_prompt_submitted_at == t_initial
        # Draft typed at 20:01:00 stays protected despite 20:05 Esc, 20:06 AskUserQuestion, and 20:07 queued dequeue!
        drafts.feed("a-1", b"unsent draft", now=t_initial + 60.0)
        assert drafts.stands("a-1", last_prompt_submitted_at=st.last_prompt_submitted_at) is True

        # Now an agy USER_EXPLICIT submission arrives at 20:10:00 -> advances last_prompt_submitted_at and clears draft!
        agy_log = tmp_path / "agy.jsonl"
        agy_log.write_text(json.dumps({
            "type": "USER_INPUT", "source": "USER_EXPLICIT", "created_at": "2026-12-28T20:10:00Z",
            "content": "<USER_REQUEST>submitted turn</USER_REQUEST>",
        }) + "\n", encoding="utf-8")
        st_agy = fleet_state.read_state(str(agy_log))
        assert st_agy.last_prompt_submitted_at == fleet_state._epoch("2026-12-28T20:10:00Z")
        assert send(last_prompt_submitted_at=st_agy.last_prompt_submitted_at, instructable=False) == ([("typed", "a-1", "do X")], None)
    finally:
        drafts.clear("a-1")


def test_owner_type_and_owner_interrupt_clear_tracked_draft():
    from set_orch.fleet import takeover

    class FakeClient:
        def __init__(self):
            self.writes = []

        def write(self, label, data):
            self.writes.append((label, data))

    for fn in (takeover.owner_type, takeover.owner_interrupt):
        drafts.feed("t-clear", b"partial")
        assert drafts.stands("t-clear") is True
        try:
            client = FakeClient()
            fn("t-clear", "hello", client=client, sleep=lambda _: None)
            assert drafts.stands("t-clear") is False
            assert client.writes[-1] == ("t-clear", b"\r")
        finally:
            drafts.clear("t-clear")


@pytest.mark.parametrize("keys,stands", [
    ([b"ab", b"\r"], False), ([b"ab"], True), ([b"ab\n"], True), ([b"a", b"\x1b[D", b"\x7f"], True), ([b"a", b"\x01", b"\r", b"b", b"\x7f"], False), ([b"ab", b"\x7f\x7f"], False), ([b"ab", b"\x03"], False), ([b"\x1b[A", b"\x1b[I", b"\x1b[<35;10;5M"], False),
    ([b"\x1b[200~two\rlines\x1b[201~"], True), (["é".encode(), b"\x7f"], False), ([b"\r", b"next"], True), ([b"\x1bOB"], False), ([b"\x1b]11;rgb:28/2c/34\x1b\\", b"\x1bP1$r0m\x1b\\", b"\x1b[?1;2c"], False)])
def test_what_stands_half_written(keys, stands):
    for key in keys:
        drafts.feed("t", key)
    try:
        assert drafts.stands("t") is stands
    finally:
        drafts.feed("t", b"\r")


def test_what_is_typed_in_a_dashboard_terminal_is_counted(monkeypatch):
    import asyncio

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from set_orch.api import fleet as api
    written = []

    class Stream:
        def __init__(self, label): pass
        async def open(self): return {"replayed_bytes": 0}
        async def write(self, data): written.append((data, drafts.stands("t-ws")))
        async def close(self): pass

        async def frames(self):
            await asyncio.sleep(30)
            yield b"", False
    monkeypatch.setattr(api, "OwnerStream", Stream)
    app = FastAPI()
    app.include_router(api.router)
    try:
        with TestClient(app).websocket_connect("/ws/fleet/agents/t-ws/terminal") as ws:
            ws.receive_json()
            ws.send_bytes(b"half a li")
            ws.send_text("{}")
        assert written == [(b"half a li", True)] and drafts.stands("t-ws")
    finally:
        drafts.feed("t-ws", b"\r")


def test_a_terminal_that_could_not_be_written_is_not_called_unsent(send, monkeypatch):
    from set_orch.api import fleet_capture as api

    def down(*a):
        raise api.OwnerClientError("down")
    monkeypatch.setattr(api.takeover, "owner_type", down)
    assert "may stand in its terminal" in send()[1]


def test_another_session_and_a_terminal_command_are_refused(send):
    assert send(session="old") == ([], "it has started a new session since")
    assert send(pid=8)[1] == "it is not running any more"
    assert "is a command" in send("!rm x")[1] and send("/clear")[0] == []


def test_concurrent_direct_sends_do_not_double_type_w1(monkeypatch):
    """W1: two concurrent direct sends to a free-prompt agent serialize; the second queues via cooldown."""
    import threading
    from set_orch.api import fleet_capture as api

    typed = []
    started = threading.Event()
    release = threading.Event()
    fresh_queue = capture.TerminalQueue(ttl_s=60.0, poll_s=60.0, settle_s=10.0)

    def _slow_type(label: str, text: str) -> None:
        started.set()
        release.wait(timeout=2.0)
        typed.append((label, text))

    monkeypatch.setattr(capture, "terminal_queue", fresh_queue)
    monkeypatch.setattr(api.takeover, "owner_type", _slow_type)
    row = {**FREE, "session_id": "s1"}
    monkeypatch.setattr(api.fleet_api, "fleet_agents_route", lambda **kw: {"projects": [{"agents": [dict(row)]}], "unattached": []})

    outcomes = []

    def _call(msg: str) -> None:
        res = api.fleet_capture_send(api.SendBody(pid=7, session_id="s1", text=msg))
        outcomes.append((msg, res["outcome"]))

    t1 = threading.Thread(target=_call, args=("first",))
    t2 = threading.Thread(target=_call, args=("second",))
    t1.start()
    assert started.wait(timeout=2.0)
    t2.start()
    threading.Event().wait(0.05)
    release.set()
    t1.join(timeout=2.0)
    t2.join(timeout=2.0)

    assert len(typed) == 1 and typed[0] == ("a-1", "first")
    assert sorted(o for _, o in outcomes) == ["queued", "typed"]
    assert fresh_queue.pending_count(7) == 1
