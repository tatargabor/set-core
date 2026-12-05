"""recall-delivery, groups 2 and 3: correction capture, candidates, the handback guard.

The positives are the owner's measured corrections (B-313), with tool names generalised."""
from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from set_orch.recall import candidates as cd
from set_orch.recall import capabilities as cm
from set_orch.recall import hooks


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path / "run"))
    monkeypatch.setenv("SET_CONFIG_DIR", str(tmp_path / "cfg"))
    (tmp_path / "cfg").mkdir()
    (tmp_path / "run").mkdir()
    for k in ("SETCORE_RECALL_HANDBACK_GUARD", "SETCORE_RECALL_CORRECTION_HOOK"):
        monkeypatch.delenv(k, raising=False)
    return tmp_path


MEASURED_CORRECTIONS = [
    "box1 feletszed a klasszikus office lokal installba miért kellek én egy teszt fiókhoz?",
    "ne viccelj le tudod openrouter futtatni",
    "de nem akarom beallitani mert mashol is kell a valid email cim a login tool oldja meg az kellene",
    "itt nincs installálva a login tool? az megoldja",
    "nem nem ezt neked fel kell tudni hozni és még meg is valaszolni",
    "belépett de a login tool kellett volna belépjen ugye?",
    "old meg ne viccelj",
    "Why do you need me to sign in? We already have a tool for that.",
]
ORDINARY = [
    "mehet", "hogy állunk?", "csináld meg a 2.3-as taszkot", "nézd meg a logokat",
    "igen, írd meg a tesztet", "commit and push", "what does this function return?",
]


@pytest.mark.parametrize("text", MEASURED_CORRECTIONS)
def test_measured_corrections_are_recognised(text):
    assert cd.is_correction(text)


@pytest.mark.parametrize("text", ORDINARY)
def test_ordinary_prompts_are_not(text):
    assert cd.is_correction(text) is None


def test_extra_patterns_file_is_read(isolated):
    (isolated / "cfg" / "recall-patterns.txt").write_text("# mine\nvan erre egy gépünk\n")
    assert cd.is_correction("Van erre egy GÉPÜNK, nem?")


def transcript(tmp_path: Path, text: str) -> str:
    p = tmp_path / "t.jsonl"
    rows = [{"type": "user", "message": {"content": "x"}},
            {"type": "assistant", "message": {"content": [{"type": "text", "text": text}]}}]
    p.write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    return str(p)


def test_correction_event_adds_context_and_queues(isolated, caplog):
    tp = transcript(isolated, "NEED INPUT: type the test account password on the test machine")
    caplog.set_level("INFO")
    out = hooks.correction_event({"prompt": "miért kellek én egy teszt fiókhoz?", "cwd": str(isolated),
                                  "session_id": "s1", "transcript_path": tp})
    ctx = out["hookSpecificOutput"]["additionalContext"]
    assert out["hookSpecificOutput"]["hookEventName"] == "UserPromptSubmit"
    assert "This machine's own tools" in ctx and "set-kb search" in ctx
    q = cd.read_queue()
    assert len(q) == 1 and q[0]["kind"] == "correction" and q[0]["session"] == "s1"
    assert "test account password" in q[0]["prev"]
    logged = " ".join(r.getMessage() for r in caplog.records if "recall" in r.name)
    assert q[0]["id"] in logged and "teszt" not in logged and "password" not in logged


def test_ordinary_prompt_outputs_nothing(isolated):
    assert hooks.correction_event({"prompt": "mehet", "cwd": str(isolated)}) is None
    assert cd.read_queue() == []


def test_relay_and_harness_text_is_not_an_owner_correction(isolated):
    ev = {"prompt": "[fleet] Your question was answered: ne viccelj", "cwd": str(isolated)}
    assert hooks.correction_event(ev) is None


def test_correction_hook_switch(isolated, monkeypatch):
    monkeypatch.setenv("SETCORE_RECALL_CORRECTION_HOOK", "false")
    assert hooks.correction_event({"prompt": "ne viccelj", "cwd": str(isolated)}) is None


def decision(i, **kw):
    base = {"id": f"d{i}", "kind": "ask", "project": "p", "ts": time.time() + i, "question": f"q{i}",
            "outcome": "no-decision", "reason": "abstained", "human_answer": "use the store test account"}
    base.update(kw)
    return base


def test_collect_queues_hand_answers_once_and_skips_approvals(isolated):
    log = isolated / "decisions.jsonl"
    rows = [decision(1), decision(2, reason="outward step: send"), decision(3, reason="permission prompt"),
            decision(4, outcome="written"), decision(5, human_answer=None), decision(6, kind="continuation"),
            decision(7, project="not-registered"), decision(8, outcome="below-bar", reason="")]
    log.write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    reg = {"p": {"path": "/x"}}
    assert cd.collect(log, reg) == 2
    q = cd.read_queue()
    assert sorted(r["decision"] for r in q) == ["d1", "d8"]
    assert q[0]["answer"] == "use the store test account"
    assert cd.collect(log, reg) == 0


def test_recurring_correction_ranks_first(isolated):
    now = time.time()
    rows = [{"id": f"c{i}", "kind": "correction", "project": "p", "ts": now + i,
             "text": "miért kellek én a teszt fiók belépéshez, a login tool csinálja"} for i in range(3)]
    rows.append({"id": "c9", "kind": "correction", "project": "p", "ts": now + 10, "text": "ne viccelj, futtasd le a modellen"})
    gs = cd.groups(rows)
    assert gs[0].count == 3 and gs[1].count == 1


def test_same_text_in_two_projects_is_two_groups(isolated):
    rows = [{"id": "a", "kind": "correction", "project": "p", "ts": 1, "text": "teszt fiók belépés"},
            {"id": "b", "kind": "correction", "project": "q", "ts": 2, "text": "teszt fiók belépés"}]
    assert len(cd.groups(rows)) == 2


def test_accept_capability_appends_and_leaves_the_list(isolated):
    for i in range(2):
        cd._append({"id": f"c{i}", "kind": "correction", "project": "p", "ts": i, "text": "teszt fiók belépés kézzel"})
    g = cd.groups()[0]
    path = cd.accept_capability(g, "a test-account sign-in", "the login tool", keywords=["jelszó"], regenerate=False)
    assert cm.load(path)[0].use == "the login tool"
    assert cd.groups() == []
    assert [x.state for x in cd.groups(include_decided=True)] == ["accepted"]


def test_dismiss_keeps_the_record(isolated):
    cd._append({"id": "c1", "kind": "correction", "project": "p", "ts": 1, "text": "ne viccelj"})
    g = cd.groups()[0]
    cd.record_decision("dismiss", g)
    assert cd.groups() == [] and cd.waiting_count() == 0
    assert any(r.get("id") == "c1" for r in cd.read_queue())
    assert cd.groups(include_decided=True)[0].state == "dismissed"


def test_a_new_similar_correction_reopens_a_dismissed_group(isolated):
    cd._append({"id": "c1", "kind": "correction", "project": "p", "ts": 1, "text": "teszt fiók belépés"})
    cd.record_decision("dismiss", cd.groups()[0])
    cd._append({"id": "c2", "kind": "correction", "project": "p", "ts": 2, "text": "teszt fiók belépés megint"})
    assert cd.waiting_count() == 1


# ------------------------------------------------------------------ handback guard

SIGNIN = cm.Capability(need="a test-account sign-in or password", use="the login tool",
                       how="call it", keywords=["password", "jelszó", "teszt fiók"])
MAIL = cm.Capability(need="sending an email", use="the mail desk", keywords=["email"])


def stop(text: str, session: str = "s1", **kw) -> dict:
    ev = {"last_assistant_message": text, "session_id": session, "cwd": "/nowhere"}
    ev.update(kw)
    return ev


def test_covered_handback_blocks_with_the_entry():
    out = hooks.handback_event(stop("NEED INPUT: type the password for the test account on box1"), [SIGNIN, MAIL])
    assert out["decision"] == "block"
    assert "the login tool" in out["reason"] and "the mail desk" not in out["reason"]


def test_hungarian_handback_without_diacritics_matches():
    out = hooks.handback_event(stop("Beirod a jelszot a box1-en? Kerem a teszt fiok kodjat."), [SIGNIN])
    assert out and out["decision"] == "block"


def test_uncovered_handback_allows():
    assert hooks.handback_event(stop("NEED INPUT: which of the two designs do you prefer?"), [SIGNIN]) is None


def test_keyword_without_handback_allows():
    assert hooks.handback_event(stop("Stored the password in the login tool; done."), [SIGNIN]) is None


def test_second_stop_after_a_block_allows():
    text = "NEED INPUT: type the password"
    assert hooks.handback_event(stop(text), [SIGNIN])
    assert hooks.handback_event(stop(text, stop_hook_active=True), [SIGNIN]) is None
    assert hooks.handback_event(stop(text), [SIGNIN]) is None          # once per entry per session
    assert hooks.handback_event(stop(text, session="s2"), [SIGNIN])     # a new session gets it again


def test_guard_switch_off_reads_nothing(monkeypatch):
    monkeypatch.setenv("SETCORE_RECALL_HANDBACK_GUARD", "false")
    called = []
    monkeypatch.setattr(cd, "last_assistant_text", lambda *a: called.append(1) or "")
    assert hooks.handback_event({"session_id": "s", "transcript_path": "/x"}, [SIGNIN]) is None
    assert called == []


def test_scoped_entry_only_guards_its_project(monkeypatch):
    scoped = cm.Capability(need="n", use="u", keywords=["password"], projects=["other"])
    assert hooks.handback_event(stop("NEED INPUT: type the password"), [scoped]) is None


def test_guard_reads_the_transcript_when_the_event_has_no_text(isolated):
    tp = transcript(isolated, "NEED INPUT: kérem a jelszót")
    out = hooks.handback_event({"session_id": "s9", "transcript_path": tp, "cwd": str(isolated)}, [SIGNIN])
    assert out and out["decision"] == "block"


def test_accept_capability_regenerates_every_role_rule(isolated):
    import subprocess
    from set_orch import project_roles as pr

    app = isolated / "app"
    app.mkdir()
    subprocess.run(["git", "init", "-q", str(app)], check=True)
    (isolated / "cfg" / "projects.json").write_text(json.dumps({"projects": {"app": {"path": str(app)}}}))
    assert pr.registry_file() == isolated / "cfg" / "projects.json"
    cd._append({"id": "c1", "kind": "correction", "project": "app", "ts": 1, "text": "teszt fiók belépés kézzel"})
    cd.accept_capability(cd.groups()[0], "a test-account sign-in", "the login tool")
    assert "**a test-account sign-in** → the login tool" in (app / pr.RULE_REL).read_text()
    assert cd.groups(include_decided=True)[0].state == "accepted"
