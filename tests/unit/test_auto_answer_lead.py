"""A worker's question is read a second time from the conversation of the agent that gave it the work."""

import json
import os
import subprocess

import pytest

from set_orch.fleet import ask_cli
from set_orch.fleet import auto_answer as aa
from set_orch.fleet import auto_answer_worker as aw
from set_orch.fleet import question_relay as qr

WORKER, LEAD, CID = "aaaaaaaa-1", "bbbbbbbb-2", "relay-aaaaaaaa-1"
CONFIG = {aa.KEY_ENABLED: "true"}


def answered(tier="decided", outward=False):
    a = aa.Answer(key="Q1", choice="A", claimed_tier=tier, confidence=0.9, outward=outward,
                  references=[aa.Reference("operator", "take A", checked=True)], note="said so")
    a.tier = tier
    return aa.Decision({"Q1": a}, {}, "fork", ["second"])


def nothing():
    return aa.Decision({}, {"Q1": "abstained: only the owner knows"}, "fork", ["first"])


@pytest.fixture
def work(tmp_path, monkeypatch):
    monkeypatch.setattr(qr, "_hook_alive", lambda pid: True)
    (tmp_path / "answers").mkdir()
    subprocess.run(["git", "init", "-q", str(tmp_path / "repo")], check=True)
    subprocess.run(["git", "init", "-q", str(tmp_path / "other")], check=True)
    (tmp_path / "repo" / "sub").mkdir()
    repo = str(tmp_path / "repo")
    qr._write_json(qr.waiting_path(WORKER, tmp_path), {"session_id": WORKER, "id": CID, "pid": os.getpid(), "questions": 1})
    clock = [1000.0]

    def sleep(s):
        clock[0] += s

    def run(first, second=None, lead="repo/sub", text="A or B?", during=lambda: None, off=None, kind="ask"):
        lead = lead and {"session_id": LEAD, "label": "steer", "cwd": str(tmp_path / lead)}
        config = {**CONFIG, **({aa.KEY_OFF_AGENTS: json.dumps([f"session:{off}"])} if off else {})}
        asked = []

        def decide(envelope, *, session_id, cwd, **kw):
            asked.append((session_id, cwd))
            if session_id == WORKER:
                during()
            return first if session_id == WORKER else second() if callable(second) else second

        env = {"questions": [{"id": CID, "key": "Q1", "question": text, "optionsList": ["A", "B"], "multi": False,
                              "audience": "", "source": "p", "valasz_tar": str(tmp_path / "answers")}]}
        outcome = aw.work(json.dumps(env), {qr.ENV_KIND: kind, qr.ENV_SESSION: WORKER, qr.ENV_CWD: repo},
                          aw.World(get=lambda k, *a, default=None, **kw: config.get(k, default), decide=decide, sleep=sleep,
                                   wall=lambda: clock[0], log=tmp_path / "log.jsonl", lead_of=lambda s: lead))["Q1"]
        f = tmp_path / "answers" / f"{CID}__Q1.json"
        return outcome, asked, json.loads(f.read_text()) if f.exists() else None
    return run


def test_what_the_person_told_the_lead_answers_the_worker(work):
    outcome, asked, file = work(nothing(), answered())
    assert outcome == aw.OUT_WRITTEN and asked[1][0] == LEAD and asked[1][1].endswith("repo/sub")
    assert file["valasz"] == "A" and "from the conversation of its lead, steer" in file["reason"]


def test_the_lead_is_not_read_when_the_worker_s_own_conversation_settles_it(work):
    outcome, asked, _ = work(answered())
    assert outcome == aw.OUT_WRITTEN and [s for s, _ in asked] == [WORKER]


def from_file():
    d = answered()
    d.answers["Q1"].references = [aa.Reference("file", "take A", path=".claude/rules/auto-answer-taught.md",
                                               decision=True, checked=True)]
    return d


def sources_only():
    d = answered()
    d.method = "fallback"
    return d


@pytest.mark.parametrize("second,lead", [
    (nothing, "repo"), (lambda: 1 / 0, "repo"), (answered, None),
    (from_file, "repo"),      # what the lead's files say is not what the person said to it
    (lambda: answered("likely"), "repo"),   # it quotes the person, and calls it a guess itself
    (sources_only, "repo"),   # its conversation was not read at all
])
def test_without_an_answer_there_the_question_goes_on_to_the_person(work, second, lead):
    outcome, _, file = work(nothing(), second, lead)
    assert outcome == aw.OUT_NO_DECISION and file is None


@pytest.mark.parametrize("lead,off,read", [("other", None, 1), ("repo", LEAD, 1), ("repo", "somebody-else", 2)])
def test_a_lead_in_another_project_or_switched_off_is_not_read(work, lead, off, read):
    assert len(work(nothing(), answered(), lead, off=off)[1]) == read


def test_the_lead_is_not_read_when_the_person_answered_meanwhile(work, tmp_path):
    outcome, asked, _ = work(nothing(), answered(), during=lambda: qr.waiting_path(WORKER, tmp_path).unlink())
    assert len(asked) == 1


@pytest.mark.parametrize("kind", ["permission", "continuation"])
def test_only_a_question_goes_to_the_lead(work, kind):
    assert len(work(nothing(), answered(), kind=kind)[1]) == 1


def test_a_guess_below_the_bar_does_not_keep_the_lead_from_being_read(work):
    weak = answered("likely")
    weak.answers["Q1"].confidence, weak.answers["Q1"].references = 0.3, []
    outcome, asked, _ = work(weak, answered())
    assert len(asked) == 2 and outcome == aw.OUT_WRITTEN


def test_a_worktree_is_the_same_project(work, tmp_path):
    git = ["git", "-C", str(tmp_path / "repo"), "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "x"], check=True)
    subprocess.run([*git, "worktree", "add", "-q", str(tmp_path / "wt")], check=True, capture_output=True)
    assert len(work(nothing(), answered(), "wt")[1]) == 2


def test_an_outward_step_stays_with_the_person_whoever_answers_it(work):
    outcome, _, file = work(nothing(), answered(outward=True))
    assert outcome == aw.OUT_EXCLUDED and file is None


def test_a_question_marked_for_the_person_is_read_by_nobody(work):
    assert work(nothing(), answered(), text="[no-auto] A or B?")[1] == []


def view(*agents):
    return 200, {"groups": [{"agents": list(agents)}]}


def agent(pid, session, starter=None, **over):
    return {"pid": pid, "session_id": session, "label": f"l{pid}", "cwd": f"/{pid}", "desk": False,
            "started_by": {"pid": starter} if starter else None, **over}


@pytest.mark.parametrize("answer,expected", [
    (view(agent(1, LEAD), agent(2, WORKER, 1)), {"session_id": LEAD, "label": "l1", "cwd": "/1"}),
    (view(agent(1, LEAD), agent(2, WORKER)), None),
    (view(agent(1, LEAD), agent(2, WORKER, 1, desk=True)), None),
    (view(agent(1, LEAD, desk=True), agent(2, WORKER, 1)), None),
    (view(agent(2, WORKER, 1)), None),
    (view(agent(1, LEAD)), None),
    ((0, {"detail": "down"}), None),
])
def test_who_the_lead_is(monkeypatch, answer, expected):
    monkeypatch.setattr(ask_cli, "_http", lambda *a: answer)
    assert aw.lead_of(WORKER) == expected


def test_a_compaction_s_summary_is_not_what_the_person_said(tmp_path):
    """Measured 2026-12-28: in 10 of 12 transcripts the summary, which the model writes, counted as a typed turn."""
    log = tmp_path / "t.jsonl"
    turn = {"type": "user", "timestamp": "2026-12-01T10:00:00Z", "message": {"role": "user", "content": "take A"}}
    summary = {**turn, "isCompactSummary": True, "message": {"role": "user", "content": "The person probably wants B"}}
    log.write_text(json.dumps(turn) + "\n" + json.dumps(summary) + "\n")
    assert aa.operator_turns(log, 2e9) == ["take A"]
    from set_orch.fleet import state
    assert state._human_entry_epoch(json.dumps(turn)) and state._human_entry_epoch(json.dumps(summary)) is None


def test_a_line_the_framework_typed_is_not_what_the_person_said(tmp_path):
    from set_orch.fleet import continuation, mandate_delivery, owner_restart
    lines = [mandate_delivery.OPENING_WORK, mandate_delivery.OPENING_DESK, owner_restart.WAKE_LINE,
             continuation.instruction("take B", by="auto-answer"),
             f"<pasted_content id=\"1\">\n{owner_restart.WAKE_LINE}\n</pasted_content>"]
    claude, agy = tmp_path / "c.jsonl", tmp_path / "a.jsonl"
    claude.write_text("".join(json.dumps({"type": "user", "timestamp": "2026-12-01T10:00:00Z", "origin": {"kind": "human"},
                                          "message": {"role": "user", "content": t}}) + "\n" for t in [*lines, "take A"]))
    agy.write_text("".join(json.dumps({"type": "USER_INPUT", "source": "USER_EXPLICIT", "created_at": "2026-12-01T10:00:00Z",
                                       "content": f"<USER_REQUEST>{t}</USER_REQUEST>"}) + "\n" for t in [*lines, "take A"]))
    assert aa.operator_turns(claude, 2e9) == ["take A"] == aa.operator_turns(agy, 2e9)
    # The owner's own answer from the channel still counts.
    claude.write_text(json.dumps({"type": "user", "timestamp": "2026-12-01T10:00:00Z",
                                  "message": {"role": "user", "content": continuation.instruction("take C")}}) + "\n")
    assert "take C" in aa.operator_turns(claude, 2e9)
