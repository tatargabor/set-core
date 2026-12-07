"""fleet-relay-teach routes: Details and Teach, through the route functions with the real state
layout in a tmp tree (`SET_QUESTION_RELAY_DIR`) and a real git repository as the project."""
from __future__ import annotations

import json
import os
import subprocess
import time

import pytest
from fastapi import HTTPException

from set_orch.fleet import auto_answer_worker as aw
from set_orch.fleet import question_relay as qr
from set_orch.fleet import relay_teach as rt

CID = "relay-47f1763f-0123456789ab"
SID = "47f1763f-c5c5-4f3a-9aae-850d27d41dae"


@pytest.fixture
def world(tmp_path, monkeypatch):
    for var, sub in (("SET_CONFIG_DIR", "cfg"), ("SET_QUESTION_RELAY_DIR", "state"), ("XDG_DATA_HOME", "data")):
        (tmp_path / sub).mkdir()
        monkeypatch.setenv(var, str(tmp_path / sub))
    for k in ("GIT_AUTHOR_NAME", "GIT_COMMITTER_NAME"):
        monkeypatch.setenv(k, "t")
    for k in ("GIT_AUTHOR_EMAIL", "GIT_COMMITTER_EMAIL"):
        monkeypatch.setenv(k, "t@t")
    monkeypatch.setattr(qr, "_hook_alive", lambda pid: True)
    proj = tmp_path / "proj"
    subprocess.run(["git", "init", "-q", "-b", "main", str(proj)], check=True)
    subprocess.run(["git", "-C", str(proj), "commit", "-q", "--allow-empty", "-m", "init"], check=True)
    return tmp_path


def wait(world, **over):
    rec = {"session_id": SID, "id": CID, "project": "proj", "cwd": str(world / "proj"), "questions": 1,
           "target": "command", "started": time.time() - 120, "pid": os.getpid(), **over}
    qr._write_json(qr.waiting_path(SID, world / "state"), rec)


def pending(world, outcome="no-decision", **q):
    aw._private_write(aw.pending_path(world / "state", CID), {
        "id": CID, "session_id": SID, "kind": "ask", "source": "proj · 47f1763f", "project": "proj",
        "cwd": str(world / "proj"), "created": time.time() - 100, "write_at": None, "state": "forwarded",
        "cancelled": False,
        "questions": [{"key": "Q1", "question": "Mehet élesbe a weboldal?", "options": ["Igen", "Még ne"],
                       "outcome": outcome, "reason": "abstained: the sources do not settle it", **q}]})


def test_detail_of_an_abstained_question(world):
    """AC-1 (the data half; the overlay is checked in the browser, task 4.4)."""
    from set_orch.api import fleet_relay_teach as api
    wait(world)
    pending(world)
    d = api.question_relay_detail(CID)
    assert d["kind"] == "question" and d["waits_for"] == "answer" and d["seconds"] >= 119
    q = d["decider"]["questions"][0]
    assert q["question"] == "Mehet élesbe a weboldal?" and q["options"] == ["Igen", "Még ne"]
    assert q["outcome"] == "no-decision" and "do not settle" in q["reason"]
    assert d["teach"]["allowed"] is True


def test_detail_carries_the_multi_flag_and_defaults_it_false(world):
    """B-273 (relay-board-multi-select): the board collects instead of one-click sending."""
    from set_orch.api import fleet_relay_teach as api
    wait(world)
    pending(world, multi=True)
    assert api.question_relay_detail(CID)["decider"]["questions"][0]["multi"] is True
    pending(world)  # a record written before the flag existed: absent reads as single-choice
    assert api.question_relay_detail(CID)["decider"]["questions"][0]["multi"] is False


def test_detail_without_a_decider_record_is_outline_only_and_not_teachable(world):
    """AC-2."""
    from set_orch.api import fleet_relay_teach as api
    wait(world)
    d = api.question_relay_detail(CID)
    assert d["decider"] is None and d["questions"] == 1
    assert d["teach"]["allowed"] is False and "no record" in d["teach"]["reason"]


def test_detail_of_a_permission_prompt_says_why_it_cannot_be_taught(world):
    """AC-5."""
    from set_orch.api import fleet_relay_teach as api
    wait(world, kind="permission")
    pending(world)
    d = api.question_relay_detail(CID)
    assert d["teach"]["allowed"] is False and "permission prompt" in d["teach"]["reason"]
    with pytest.raises(HTTPException) as e:
        api.question_relay_teach(CID, api.TeachBody(answer="Allow"))
    assert e.value.status_code == 409


def test_detail_of_a_call_that_is_not_waiting_is_404(world):
    from set_orch.api import fleet_relay_teach as api
    with pytest.raises(HTTPException) as e:
        api.question_relay_detail(CID)
    assert e.value.status_code == 404


def test_teach_answers_and_commits(world):
    """AC-3 through the route."""
    from set_orch.api import fleet_relay_teach as api
    wait(world)
    pending(world, choice="Igen", tier="likely")
    assert api.question_relay_detail(CID)["teach"]["prefill"] == "Igen"
    res = api.question_relay_teach(CID, api.TeachBody(answer="Igen", explanation="ha le van ellenőrizve"))
    assert res["answered"] and res["written"] and res["commit"]["sha"] and res["commit"]["branch"] == "main"
    ans = qr.answer_file(world / "state" / "answers", CID, "Q1")
    assert json.loads(ans.read_text())["valasz"] == "Igen"
    body = (world / "proj" / rt.RULES_REL).read_text()
    assert "Mehet élesbe a weboldal?" in body and "ha le van ellenőrizve" in body


def test_the_route_is_registered_before_the_project_families():
    """CB-16: a /api/fleet/... route registered after /api/{project}/... is answered as a project."""
    from set_orch.api import router
    paths = [getattr(r, "path", "") for r in router.routes]
    i = paths.index("/api/fleet/question-relay/{call_id}/detail")
    j = next(k for k, p in enumerate(paths) if p.startswith("/api/{project}"))
    assert i < j


# --------------------------------------------------------------------------- fleet-relay-answer-own

def answers_written(world, n):
    return [json.loads(qr.answer_file(world / "state" / "answers", CID, f"Q{i}").read_text())["valasz"]
            if qr.answer_file(world / "state" / "answers", CID, f"Q{i}").exists() else None
            for i in range(1, n + 1)]


def test_an_own_answer_differs_from_the_proposal(world, caplog):
    """own-answer AC-1: the text goes to the store verbatim; the log carries no text."""
    from set_orch.api import fleet_relay_teach as api
    caplog.set_level("INFO")
    wait(world)
    pending(world, outcome="excluded", choice="Igen, draftold (Recommended)")
    text = "Nem — és ne küldd minden beszélgetés után"
    assert api.question_relay_answer(CID, api.AnswerBody(answers=[text])) == {"answered": True, "count": 1, "teach": None}
    assert answers_written(world, 1) == [text]
    assert text not in caplog.text


def test_a_two_question_call_is_answered_in_order(world):
    """own-answer AC-2."""
    from set_orch.api import fleet_relay_teach as api
    wait(world, questions=2)
    api.question_relay_answer(CID, api.AnswerBody(answers=["első", "második"]))
    assert answers_written(world, 2) == ["első", "második"]


@pytest.mark.parametrize("answers,why", [([""], "every question needs an answer"),
                                         (["a", "b"], "1 question(s) and 2 answer(s)")])
def test_an_empty_or_miscounted_answer_writes_nothing(world, answers, why):
    """own-answer AC-3 (the route's half; the screen disables send)."""
    from set_orch.api import fleet_relay_teach as api
    wait(world)
    with pytest.raises(HTTPException) as refused:
        api.question_relay_answer(CID, api.AnswerBody(answers=answers))
    assert refused.value.status_code == 409 and why in refused.value.detail
    assert answers_written(world, 2) == [None, None]


def test_a_call_that_ended_is_not_answered(world):
    """own-answer AC-4."""
    from set_orch.api import fleet_relay_teach as api
    with pytest.raises(HTTPException) as gone:
        api.question_relay_answer(CID, api.AnswerBody(answers=["x"]))
    assert gone.value.status_code == 404 and "no longer waiting" in gone.value.detail
    wait(world)
    qr.request_release(SID, world / "state")
    with pytest.raises(HTTPException) as released:
        api.question_relay_answer(CID, api.AnswerBody(answers=["x"]))
    assert released.value.status_code == 409 and "handed back" in released.value.detail


@pytest.mark.parametrize("bad", [["Allow it"], ["allow"], ["yes"], ["Allow", "Deny"], [""], []])
def test_a_permission_prompt_gets_no_free_text(world, bad):
    """own-answer AC-5: anything but the two fixed answers is refused and nothing is written."""
    from set_orch.api import fleet_relay_teach as api
    wait(world, kind="permission")
    with pytest.raises(HTTPException) as refused:
        api.question_relay_answer(CID, api.AnswerBody(answers=bad))
    assert refused.value.status_code == 409 and "Allow or Deny" in refused.value.detail
    assert answers_written(world, 1) == [None]


@pytest.mark.parametrize("button", ["Allow", "Deny", " Deny "])
def test_a_permission_prompt_takes_the_board_buttons(world, button):
    """fleet-relay-permission-buttons (owner, 2026-11-27: „akarok egy gombot hogy megnyomjam"):
    the board's Allow / Deny reaches the relay's answer store verbatim, and the hook's
    fail-closed reader turns it into the same decision the channel would."""
    from set_orch.api import fleet_relay_teach as api
    wait(world, kind="permission")
    res = api.question_relay_answer(CID, api.AnswerBody(answers=[button]))
    assert res == {"answered": True, "count": 1, "teach": None}
    assert answers_written(world, 1) == [button.strip()]
    behavior = qr.permission_output(button.strip())["hookSpecificOutput"]["decision"]["behavior"]
    assert behavior == button.strip().lower()


def test_a_permission_prompt_is_never_taught(world):
    """Even with the right answer, a teach item is refused: a permission is never a rule."""
    from set_orch.api import fleet_relay_teach as api
    wait(world, kind="permission")
    with pytest.raises(HTTPException) as refused:
        api.question_relay_answer(CID, api.AnswerBody(answers=["Allow"],
                                                      teach=[api.TeachItem(index=0, explanation="")]))
    assert refused.value.status_code == 409
    assert answers_written(world, 1) == [None]


def _two_question_pending(world):
    aw._private_write(aw.pending_path(world / "state", CID), {
        "id": CID, "session_id": SID, "kind": "ask", "source": "proj · 47f1763f", "project": "proj",
        "cwd": str(world / "proj"), "created": time.time() - 100, "write_at": None, "state": "forwarded",
        "cancelled": False, "questions": [
            {"key": "Q1", "question": "Működik a teszt user?", "options": ["Nem tudom", "Ugyanaz"],
             "outcome": "no-decision", "reason": "abstained"},
            {"key": "Q2", "question": "Mehet élesre?", "options": ["Igen", "Csak olvas"],
             "outcome": "no-decision", "reason": "abstained"}]})


def test_a_several_question_call_is_taught_question_by_question(world):
    """fleet-relay-board (owner, 2026-11-26: „itt első kérdésre akarnék teach-et"): only the
    ticked question becomes a rule; every answer is delivered; one commit."""
    from set_orch.api import fleet_relay_teach as api
    wait(world, questions=2)
    _two_question_pending(world)
    assert api.question_relay_detail(CID)["teach"]["allowed"] is True
    res = api.question_relay_answer(CID, api.AnswerBody(
        answers=["Nem tudom — kérdezd meg a GLS-t", "Csak olvas"],
        teach=[api.TeachItem(index=0, explanation="amíg nincs teszt user")]))
    assert res["answered"] and res["teach"]["written"] and res["teach"]["commit"]["sha"]
    assert answers_written(world, 2) == ["Nem tudom — kérdezd meg a GLS-t", "Csak olvas"]
    body = (world / "proj" / rt.RULES_REL).read_text()
    assert "Működik a teszt user?" in body and "amíg nincs teszt user" in body
    assert "Mehet élesre?" not in body


def test_an_answer_without_teach_writes_no_rule(world):
    from set_orch.api import fleet_relay_teach as api
    wait(world, questions=2)
    _two_question_pending(world)
    res = api.question_relay_answer(CID, api.AnswerBody(answers=["a", "b"]))
    assert res["teach"] is None and not (world / "proj" / rt.RULES_REL).exists()


def test_teaching_a_question_that_does_not_exist_writes_nothing(world):
    from set_orch.api import fleet_relay_teach as api
    wait(world, questions=2)
    _two_question_pending(world)
    with pytest.raises(HTTPException) as e:
        api.question_relay_answer(CID, api.AnswerBody(answers=["a", "b"], teach=[api.TeachItem(index=5)]))
    assert e.value.status_code == 422
    assert answers_written(world, 2) == [None, None] or not (world / "state" / "answers").exists()


def test_the_single_call_teach_route_still_refuses_several_questions(world):
    from set_orch.api import fleet_relay_teach as api
    wait(world, questions=2)
    _two_question_pending(world)
    res = api.question_relay_teach(CID, api.TeachBody(answer="x"))
    assert res["answered"] is False and "several questions" in res["answer_reason"]


def test_detail_shows_every_citation_with_its_class_line_and_verdict(world):
    """relay-decider-citations: a failed reference is returned too, marked; the note travels."""
    from set_orch.api import fleet_relay_teach as api
    (world / "proj" / "CLAUDE.md").write_text("intro\nreleases wait for the owner's yes\nend\n")
    wait(world)
    pending(world, outcome="excluded", choice="Még ne", tier="decided", note="the owner decides releases",
            references=[{"kind": "decision", "path": "CLAUDE.md", "quote": "releases wait for the owner's yes",
                         "decision": True, "checked": True},
                        {"kind": "operator", "quote": "ship it today please", "checked": False,
                         "reason": "not in an operator turn before the question"}])
    d = api.question_relay_detail(CID)
    assert d["root"] == str(world / "proj")
    q = d["decider"]["questions"][0]
    assert q["note"] == "the owner decides releases"
    first, second = q["references"]
    assert first["source"] == "decision" and first["path"] == "CLAUDE.md" and first["line"] == 2
    assert first["in_tree"] is True and first["checked"] is True
    assert second["source"] == "operator" and second["checked"] is False


# --------------------------------------------------------------------------- relay-permission-remember

NPM = {"toolName": "Bash", "ruleContent": "npm test"}


def remember(world, tool="Bash", rules=None):
    """The hook's sidecar for a waiting permission prompt (what `permission()` writes)."""
    qr.write_remember(CID, tool, [NPM] if rules is None else rules, world / "state")


def answer_written(world):
    path = qr.answer_file(world / "state" / "answers", CID, "Q1")
    return json.loads(path.read_text()) if path.exists() else None


def allow(rules):
    from set_orch.api import fleet_relay_teach as api
    return api.AnswerBody(answers=["Allow"], remember=api.RememberBody(rules=rules))


def test_detail_of_a_permission_prompt_carries_the_kept_rules(world):
    """The data half: the detail's remember_rules is what fills the panel's input."""
    from set_orch.api import fleet_relay_teach as api
    wait(world, kind="permission")
    remember(world)
    assert api.question_relay_detail(CID)["remember_rules"] == [NPM]


def test_detail_of_a_permission_prompt_without_kept_rules(world):
    """The data half: no kept rule reads as an empty list; an ordinary question has no field."""
    from set_orch.api import fleet_relay_teach as api
    wait(world, kind="permission")
    assert api.question_relay_detail(CID)["remember_rules"] == []
    wait(world)  # an ordinary question
    assert "remember_rules" not in api.question_relay_detail(CID)


def test_the_suggestion_as_it_came(world):
    """The kept rule unchanged is written with the answer."""
    from set_orch.api import fleet_relay_teach as api
    wait(world, kind="permission")
    remember(world)
    assert api.question_relay_answer(CID, allow([NPM]))["answered"] is True
    assert answer_written(world) == {"valasz": "Allow", "remember": {"rules": [NPM]}, "via": qr.REMEMBER_VIA}


def test_an_edited_rule_for_the_same_tool(world):
    from set_orch.api import fleet_relay_teach as api
    wait(world, kind="permission")
    remember(world)
    rule = {"toolName": "Bash", "ruleContent": "cat > /tmp/*"}
    api.question_relay_answer(CID, allow([rule]))
    assert answer_written(world)["remember"] == {"rules": [rule]}


def test_a_rule_for_another_tool(world):
    """A rule naming another tool than the prompt's is refused, nothing written."""
    from set_orch.api import fleet_relay_teach as api
    wait(world, kind="permission")
    remember(world)
    with pytest.raises(HTTPException) as refused:
        api.question_relay_answer(CID, allow([{"toolName": "Write", "ruleContent": "/etc/*"}]))
    assert refused.value.status_code == 422 and refused.value.detail == "rule-tool"
    assert answer_written(world) is None


@pytest.mark.parametrize("rule", [{"toolName": "Bash", "ruleContent": ""},
                                  {"toolName": "Bash", "ruleContent": "*"},
                                  {"toolName": "Bash", "ruleContent": " : ** : "},
                                  {"toolName": "Bash"}])
def test_a_rule_that_allows_every_bash_command(world, rule):
    """`Bash`, `Bash()` and `Bash(*)` — none a kept rule — are refused."""
    from set_orch.api import fleet_relay_teach as api
    wait(world, kind="permission")
    remember(world)
    with pytest.raises(HTTPException) as refused:
        api.question_relay_answer(CID, allow([rule]))
    assert refused.value.status_code == 422 and refused.value.detail == "rule-too-broad"
    assert answer_written(world) is None


def test_a_rule_with_deny(world):
    from set_orch.api import fleet_relay_teach as api
    wait(world, kind="permission")
    remember(world)
    with pytest.raises(HTTPException) as refused:
        api.question_relay_answer(CID, api.AnswerBody(
            answers=["Deny"], remember=api.RememberBody(rules=[NPM])))
    assert refused.value.status_code == 422 and refused.value.detail == "rule-not-allow"
    assert answer_written(world) is None


def test_a_rule_on_an_ordinary_question(world):
    from set_orch.api import fleet_relay_teach as api
    wait(world)
    remember(world)
    with pytest.raises(HTTPException) as refused:
        api.question_relay_answer(CID, allow([NPM]))
    assert refused.value.status_code == 422 and refused.value.detail == "rule-not-permission"
    assert answer_written(world) is None


@pytest.mark.parametrize("rules,count_word", [([], "rule-count"),
                                             ([NPM] * 9, "rule-count"),
                                             ([{"toolName": "Bad Tool", "ruleContent": "x"}], "rule-shape"),
                                             ([{"toolName": "Bash", "ruleContent": 5}], "rule-shape"),
                                             (["Bash(npm test)"], "rule-shape"),
                                             ([{"toolName": "B", "ruleContent": "x" * 2001}], "rule-shape")])
def test_a_rule_out_of_shape_or_count_is_refused(world, rules, count_word):
    """The fixed reason words of the shared check; a 422 writes no answer file."""
    from set_orch.api import fleet_relay_teach as api
    wait(world, kind="permission")
    remember(world)
    with pytest.raises(HTTPException) as refused:
        api.question_relay_answer(CID, allow(rules))
    assert refused.value.status_code == 422 and refused.value.detail == count_word
    assert answer_written(world) is None


def test_the_hook_reads_what_the_route_wrote(world):
    """The route's answer file, read back the way the hook's `wait_one` reads it."""
    from set_orch.api import fleet_relay_teach as api
    wait(world, kind="permission")
    remember(world)
    api.question_relay_answer(CID, allow([NPM]))
    got = qr.read_answer(world / "state" / "answers", CID, "Q1")
    assert got["rules"] == [NPM] and got["by"] is None and got["via"] == qr.REMEMBER_VIA
    assert qr.check_rules(got["rules"], "Bash", [NPM]) is None


# --------------------------------------------------------------------------- remember: the review round

@pytest.mark.parametrize("tool,rule", [
    ("Write", {"toolName": "Write", "ruleContent": ""}),
    ("Write", {"toolName": "Write"}),
    ("Write", {"toolName": "Write", "ruleContent": "*"}),
    ("Edit", {"toolName": "Edit", "ruleContent": "**"}),
    ("Read", {"toolName": "Read", "ruleContent": " : "})])
def test_a_rule_that_covers_every_call_of_any_tool(world, tool, rule):
    """C: the breadth refusal is not Bash-only."""
    from set_orch.api import fleet_relay_teach as api
    wait(world, kind="permission")
    remember(world, tool=tool, rules=[])
    with pytest.raises(HTTPException) as refused:
        api.question_relay_answer(CID, allow([rule]))
    assert refused.value.status_code == 422 and refused.value.detail == "rule-too-broad"
    assert answer_written(world) is None


def test_an_edited_rule_with_a_line_break_is_refused(world):
    from set_orch.api import fleet_relay_teach as api
    wait(world, kind="permission")
    remember(world)
    with pytest.raises(HTTPException) as refused:
        api.question_relay_answer(CID, allow([{"toolName": "Bash", "ruleContent": "echo a\nrm b"}]))
    assert refused.value.status_code == 422 and refused.value.detail == "rule-shape"
    assert answer_written(world) is None


def test_a_kept_rule_with_a_line_break_is_sent_as_it_came(world):
    from set_orch.api import fleet_relay_teach as api
    kept = {"toolName": "Bash", "ruleContent": "echo a\nrm b"}
    wait(world, kind="permission")
    remember(world, rules=[kept])
    api.question_relay_answer(CID, allow([kept]))
    assert answer_written(world)["remember"] == {"rules": [kept]}


@pytest.mark.parametrize("sidecar", ["absent", "no-tool", "unreadable"])
def test_a_rule_the_route_cannot_check_is_refused(world, sidecar):
    """D: without the prompt's tool name nothing is written and the panel hears rule-unavailable."""
    from set_orch.api import fleet_relay_teach as api
    wait(world, kind="permission")
    if sidecar == "no-tool":
        qr.write_remember(CID, "", [NPM], world / "state")
    elif sidecar == "unreadable":
        path = qr.remember_path(CID, world / "state")
        path.parent.mkdir(parents=True)
        path.write_text("not json")
    with pytest.raises(HTTPException) as refused:
        api.question_relay_answer(CID, allow([NPM]))
    assert refused.value.status_code == 422 and refused.value.detail == "rule-unavailable"
    assert answer_written(world) is None


def test_a_tampered_sidecar_does_not_break_the_route(world):
    """E: odd values in the sidecar are dropped on read; the route answers, never a 500."""
    from set_orch.api import fleet_relay_teach as api
    wait(world, kind="permission")
    path = qr.remember_path(CID, world / "state")
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"tool": ["x"], "rules": [
        {"toolName": {"a": 1}}, 5, {"toolName": "Bash", "ruleContent": "npm test"}]}))
    with pytest.raises(HTTPException) as refused:
        api.question_relay_answer(CID, allow([NPM]))
    assert refused.value.detail == "rule-unavailable"  # the tool in the sidecar is not a string: unchecked
    path.write_text(json.dumps({"tool": "Bash", "rules": [
        {"toolName": {"a": 1}}, 5, {"toolName": "Bash", "ruleContent": "npm test"}]}))
    assert api.question_relay_detail(CID)["remember_rules"] == [NPM]
    assert api.question_relay_answer(CID, allow([NPM]))["answered"] is True
    assert qr.check_rules([NPM], "Bash", [{"toolName": {"a": 1}}, 5, [1]]) is None


def test_the_answer_file_carries_the_routes_mark_and_is_private(world):
    from set_orch.api import fleet_relay_teach as api
    wait(world, kind="permission")
    remember(world)
    api.question_relay_answer(CID, allow([NPM]))
    path = qr.answer_file(world / "state" / "answers", CID, "Q1")
    assert json.loads(path.read_text())["via"] == "fleet-api"
    assert path.stat().st_mode & 0o777 == 0o600


# --------------------------------------------------------------------------- remember: review round 2

def test_a_rule_never_lands_on_the_prompt_that_took_the_session_meanwhile(world, monkeypatch):
    """The route checks call A's rules; the session moves to prompt B before the write.

    Nothing may be written for B: the operator never saw it, and an Allow + rule there would
    store a standing permission for a command nobody read.
    """
    from set_orch.api import fleet_relay_teach as api
    wait(world, kind="permission")
    remember(world)
    other = "relay-47f1763f-ffffffffffff"
    real_check = qr.check_rules

    def check_then_the_session_moves_on(*args, **kwargs):
        verdict = real_check(*args, **kwargs)
        wait(world, kind="permission", id=other)  # the same session, its next prompt
        return verdict

    monkeypatch.setattr(qr, "check_rules", check_then_the_session_moves_on)
    with pytest.raises(HTTPException) as refused:
        api.question_relay_answer(CID, allow([NPM]))
    assert refused.value.status_code == 409
    assert answer_written(world) is None
    assert not qr.answer_file(world / "state" / "answers", other, "Q1").exists()


def test_a_plain_allow_does_not_land_on_another_prompt_either(world, monkeypatch):
    from set_orch.api import fleet_relay_teach as api
    from set_orch.fleet import relay_teach as rt
    wait(world, kind="permission")
    other = "relay-47f1763f-ffffffffffff"
    seen = rt.find_waiting(CID, world / "state")
    wait(world, kind="permission", id=other)
    monkeypatch.setattr(rt, "find_waiting", lambda call_id, base=None: seen)
    with pytest.raises(HTTPException) as refused:
        api.question_relay_answer(CID, api.AnswerBody(answers=["Allow"]))
    assert refused.value.status_code == 409
    assert not qr.answer_file(world / "state" / "answers", other, "Q1").exists()


# --------------------------------------------------------------------------- remember: derived rules

DERIVED = {"toolName": "Bash", "ruleContent": "./dt.sh act:*"}


def remember_derived(world, tool="Bash", rules=None):
    qr.write_remember(CID, tool, [DERIVED] if rules is None else rules, world / "state", derived=True)


def test_detail_marks_derived_rules(world):
    from set_orch.api import fleet_relay_teach as api
    wait(world, kind="permission")
    remember_derived(world)
    detail = api.question_relay_detail(CID)
    assert detail["remember_rules"] == [DERIVED] and detail["remember_derived"] is True
    remember(world)
    assert api.question_relay_detail(CID)["remember_derived"] is False


def test_an_unedited_derived_rule_is_accepted(world):
    from set_orch.api import fleet_relay_teach as api
    wait(world, kind="permission")
    remember_derived(world)
    api.question_relay_answer(CID, allow([DERIVED]))
    assert answer_written(world)["remember"] == {"rules": [DERIVED]}


@pytest.mark.parametrize("rule,word", [
    ({"toolName": "Bash", "ruleContent": "*"}, "rule-too-broad"),
    ({"toolName": "Bash", "ruleContent": ""}, "rule-too-broad"),
    ({"toolName": "Write", "ruleContent": "/etc/*"}, "rule-tool"),
])
def test_a_too_broad_rule_is_still_refused_beside_a_derived_one(world, rule, word):
    from set_orch.api import fleet_relay_teach as api
    wait(world, kind="permission")
    remember_derived(world)
    with pytest.raises(HTTPException) as refused:
        api.question_relay_answer(CID, allow([rule]))
    assert refused.value.status_code == 422 and refused.value.detail == word
    assert answer_written(world) is None


def test_a_derived_rule_has_no_suggestions_privilege(world):
    """A derived entry that is too broad (only a tampered sidecar holds one) is NOT waved through
    as a kept suggestion would be: derived rules get the full check."""
    from set_orch.api import fleet_relay_teach as api
    wait(world, kind="permission")
    broad = {"toolName": "Bash", "ruleContent": "*"}
    remember_derived(world, rules=[broad])
    with pytest.raises(HTTPException) as refused:
        api.question_relay_answer(CID, allow([broad]))
    assert refused.value.detail == "rule-too-broad"
    remember(world, rules=[broad])  # a Claude Code suggestion: as before, passes as it came
    assert api.question_relay_answer(CID, allow([broad]))["answered"] is True
