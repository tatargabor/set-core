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


# -- sending --------------------------------------------------------------------------- #

FREE = {"pid": 7, "session_id": "s", "population": "started-here", "terminal_label": "a-1", "state": "quiet", "attention": "input",
        "runtime_status": "idle", "last_human_input_seconds": 900.0, "instructable": True}


@pytest.fixture
def send(monkeypatch):
    from set_orch.api import fleet_capture as api
    done = []
    monkeypatch.setattr(api.takeover, "owner_type", lambda label, line: done.append(("typed", label, line)))
    monkeypatch.setattr(api.fleet_api, "fleet_instruct_agent", lambda pid, body: done.append(("bus", pid, body.text)) or {"outcome": "x"})

    def run(text="do X", session="s", **over):
        monkeypatch.setattr(api.fleet_api, "fleet_agents_route", lambda **k: {"projects": [{"agents": [{**FREE, **over}]}]})
        try:
            api.fleet_capture_send(api.SendBody(pid=7, session_id=session, text=text))
        except api.HTTPException as exc:
            return done, exc.detail["reason"]
        return done, None
    return run


def test_a_lead_at_a_free_prompt_gets_the_owners_words_in_its_terminal(send):
    assert send(instructable=False) == ([("typed", "a-1", "do X")], None)


@pytest.mark.parametrize("over", [{"state": "working"}, {"state": "asking"}, {"attention": "prompt"}, {"runtime_status": None},
                                  {"last_human_input_seconds": 5.0}, {"terminal_label": None}, {"population": "elsewhere"}])
def test_nothing_is_typed_where_it_could_answer_a_question_or_run_into_a_line(send, over):
    assert send(**over) == ([("bus", 7, "do X")], None)
    done, reason = send(**over, instructable=False)
    assert len(done) == 1 and "Open its terminal" in reason


def test_a_finished_turn_that_asks_for_a_line_gets_one(send):
    assert send(attention="prompt", handover="need_input") == ([("typed", "a-1", "do X")], None)


def test_nothing_is_typed_behind_a_half_written_line(send):
    drafts.feed("a-1", b"do not pu")
    try:
        assert send() == ([("bus", 7, "do X")], None)
    finally:
        drafts.feed("a-1", b"\r")
    assert send()[0][-1][0] == "typed"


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
