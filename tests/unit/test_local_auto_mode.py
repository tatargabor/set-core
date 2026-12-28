"""Auto Mode without the chat channel — change `local-auto-mode`.

The defect: every carrier returned before it read anything while `question_relay.enabled` was
false, so `auto_answer.enabled` did nothing at the desk. Each test here runs with the relay OFF
unless it says otherwise. The files are the real layout in a tmp tree; the clock, the outbound and
the decision are the test's.
"""

from __future__ import annotations

import importlib.machinery
import importlib.util
import io
import json
import os
from pathlib import Path

import pytest

from set_orch.fleet import auto_answer as aa
from set_orch.fleet import auto_answer_worker as aw
from set_orch.fleet import question_relay as qr
from set_orch.fleet import wait_detect as wd

REPO = Path(__file__).resolve().parents[2]
SID = "1bf7b969-5208-4020-9aae-850d27d41dae"
RELAY = {qr.KEY_ENABLED: "true", qr.KEY_TARGET: "command", qr.KEY_COMMAND: "bridge be", qr.KEY_AUDIENCE: "DEV"}
AUTO = {aa.KEY_ENABLED: "true"}


class Config(dict):
    def __call__(self, key, project=None, default=None):
        return self.get(key, default)


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def question(text="Which one?"):
    return {"session_id": SID, "tool_use_id": "toolu_1", "cwd": "/x/project", "tool_name": qr.TOOL,
            "tool_input": {"questions": [{"question": text, "header": "h", "multiSelect": False,
                                          "options": [{"label": "A"}, {"label": "B"}]}]}}


def ask(base, get, *, on_sleep=lambda env, clock: None, repull=None, opted_out=lambda s: None):
    clock, ran = Clock(), []

    def run(cmd, payload):
        ran.append((cmd, json.loads(payload)))
        return 0

    def sleep(s):
        clock.t += s
        on_sleep(ran[-1][1], clock)

    out = qr.relay(question(), get=get, run=run, project_name=lambda c: "p", clock=clock, wall=clock,
                   sleep=sleep, base=base, repull=repull, opted_out=opted_out)
    return out, ran, clock


def write_answer(env, text, **extra):
    q = env["questions"][0]
    qr._write_json(Path(q["valasz_tar"]) / f"{q['id']}__Q1.json", {"valasz": text, **extra})


# ---------------------------------------------------------------- the mode

@pytest.mark.parametrize("config,expected", [
    ({}, "off"), (AUTO, "local"), (RELAY, "relay"), ({**RELAY, **AUTO}, "relay"),
    ({**RELAY, **AUTO, qr.KEY_AUDIENCE: ""}, "local"), ({**RELAY, qr.KEY_AUDIENCE: ""}, "off"),
    ({**AUTO, qr.KEY_ENABLED: "false"}, "local"), ({aa.KEY_ENABLED: "off"}, "off"),
])
def test_the_mode(config, expected):
    assert qr.mode(Config(config)) == expected


def test_both_modules_name_one_switch():
    assert qr.KEY_AUTO == aa.KEY_ENABLED


# ---------------------------------------------------------------- questions

def test_a_question_goes_to_the_built_in_decider_and_to_no_configured_outbound(tmp_path):
    get = Config({**RELAY, **AUTO, qr.KEY_ENABLED: "false"})
    out, ran, _ = ask(tmp_path, get, on_sleep=lambda env, c: write_answer(env, "A", by="auto-answer", reason="r"))
    assert [os.path.basename(cmd.strip("'")) for cmd, _ in ran] == ["set-auto-answer"]
    assert out["hookSpecificOutput"]["updatedInput"]["answers"] == {"Which one?": "A [via auto-answer — r]"}
    assert not qr.waiting_path(SID, tmp_path).exists()


def test_the_waiting_record_says_local(tmp_path):
    seen = []
    ask(tmp_path, Config(AUTO), on_sleep=lambda env, c: (
        seen.append(json.loads(qr.waiting_path(SID, tmp_path).read_text())), write_answer(env, "A")))
    assert seen[0]["target"] == "local"


def test_an_agent_on_the_off_list_gets_its_picker_at_once(tmp_path):
    out, ran, clock = ask(tmp_path, Config(AUTO), opted_out=lambda s: f"session:{s}")
    assert out is None and ran == [] and clock.t == 1000.0


def test_a_dead_worker_gives_the_question_back_within_150_seconds_and_pulls_nothing_in(tmp_path):
    pulled = []
    out, _, clock = ask(tmp_path, Config(AUTO), repull=pulled.append)
    assert out is None and pulled == [] and clock.t - 1000.0 <= 150 + qr.POLL_S


def test_the_relay_switched_off_while_waiting_releases_although_auto_mode_is_on(tmp_path):
    get = Config({**RELAY, **AUTO})
    out, _, clock = ask(tmp_path, get, on_sleep=lambda env, c: get.update({qr.KEY_ENABLED: "false"}))
    assert out is None and clock.t - 1000.0 <= 2 * qr.POLL_S


def test_the_relay_switched_on_while_waiting_hands_the_question_to_it(tmp_path):
    """The switch-on's pull-in has run by then, and could not see a question a hook was holding."""
    get, pulled = Config({**RELAY, **AUTO, qr.KEY_ENABLED: "false"}), []
    out, _, clock = ask(tmp_path, get, repull=pulled.append,
                        on_sleep=lambda env, c: get.update({qr.KEY_ENABLED: "true"}))
    assert out is None and pulled == [SID] and clock.t - 1000.0 <= 2 * qr.POLL_S
    assert [p["session_id"] for p in qr.list_parked(tmp_path)] == [SID]


def test_auto_mode_switched_off_while_waiting_releases(tmp_path):
    get = Config(AUTO)
    out, _, clock = ask(tmp_path, get, on_sleep=lambda env, c: get.update({aa.KEY_ENABLED: "false"}))
    assert out is None and clock.t - 1000.0 <= 2 * qr.POLL_S


# ---------------------------------------------------------------- the worker

def work(base, get, decision, during=lambda: None, on_sleep=lambda: None):
    clock, forwarded, bounds = Clock(), [], []
    cid = "relay-1bf7b969-0123456789ab"
    env = {"questions": [{"id": cid, "key": "Q1", "question": "Which one?", "optionsList": ["A", "B"], "multi": False,
                          "audience": "", "source": "p", "valasz_tar": str(base / "answers")}]}
    qr._write_json(qr.waiting_path(SID, base), {"session_id": SID, "id": cid, "pid": os.getpid(), "questions": 1})
    (base / "answers").mkdir(exist_ok=True)

    def sleep(s):
        clock.t += s
        on_sleep()
        if qr.release_path(SID, base).exists() or qr.answer_file(base / "answers", cid, "Q1").exists():
            qr.waiting_path(SID, base).unlink(missing_ok=True)

    def decide(*a, get=None, **k):
        bounds.append(aa.decide_timeout_s(get))
        during()
        return decision

    outcome = aw.work(json.dumps(env), {qr.ENV_KIND: "ask", qr.ENV_SESSION: SID, qr.ENV_CWD: str(base)}, aw.World(
        get=get, decide=decide, run=lambda *a, **k: forwarded.append(a) or 0, wall=clock, sleep=sleep,
        log=base / "log.jsonl", lead_of=lambda s: None))
    return outcome["Q1"], forwarded, clock.t - 1000.0, bounds


def decided():
    a = aa.Answer(key="Q1", choice="A", claimed_tier="decided", confidence=0.95, outward=False,
                  references=[aa.Reference("operator", "take A", checked=True)])
    a.tier = "decided"
    return aa.Decision({"Q1": a}, {}, "fork", [])


@pytest.fixture
def live(monkeypatch):
    monkeypatch.setattr(qr, "_hook_alive", lambda pid: True)


FORWARD = {**AUTO, aa.KEY_FORWARD: "bridge be", aa.KEY_WINDOW: "60"}


def test_an_allowed_answer_is_written_after_the_short_window_and_nothing_is_forwarded(tmp_path, live):
    outcome, forwarded, took, bounds = work(tmp_path, Config(FORWARD), decided())
    assert (outcome, forwarded) == (aw.OUT_WRITTEN, []) and 10 <= took < 20 and bounds == [45.0]


def test_an_answer_the_decider_may_not_give_is_released_at_once(tmp_path, live):
    outcome, forwarded, took, _ = work(tmp_path, Config(FORWARD), aa.Decision({}, {"Q1": "abstained"}, "fork", []))
    assert (outcome, forwarded) == (aw.OUT_NO_DECISION, []) and took < 2
    assert qr.release_path(SID, tmp_path).exists()


def test_with_the_relay_on_the_configured_window_and_forward_stand(tmp_path, live):
    outcome, forwarded, took, bounds = work(tmp_path, Config({**RELAY, **FORWARD}), decided())
    assert outcome == aw.OUT_WRITTEN and len(forwarded) == 1 and took >= 60 and bounds == [120.0]


@pytest.mark.parametrize("start,change", [
    (FORWARD, {aa.KEY_ENABLED: "false"}),                                             # Auto Mode off
    ({**RELAY, **FORWARD, qr.KEY_ENABLED: "false"}, {qr.KEY_ENABLED: "true"}),        # the hook hands it over
    ({**RELAY, **FORWARD}, {qr.KEY_ENABLED: "false"}),                                # the relay off
])
def test_a_switch_during_the_decision_never_posts_the_question(tmp_path, live, start, change):
    get = Config(start)
    _, forwarded, _, _ = work(tmp_path, get, aa.Decision({}, {"Q1": "abstained"}, "fork", []),
                              during=lambda: get.update(change))
    assert forwarded == []


@pytest.mark.parametrize("decision,when", [
    (lambda: aa.Decision({}, {"Q1": "abstained"}, "fork", []), "during"),
    (lambda: decided(), "during"), (lambda: decided(), "on_sleep")])
def test_a_question_the_relay_took_over_is_neither_released_nor_answered_by_the_old_worker(tmp_path, live, decision, when):
    get = Config({**RELAY, **FORWARD, qr.KEY_ENABLED: "false"})
    outcome, forwarded, _, _ = work(tmp_path, get, decision(), **{when: lambda: get.update({qr.KEY_ENABLED: "true"})})
    assert outcome == aw.OUT_RELEASED and forwarded == []
    assert not qr.release_path(SID, tmp_path).exists() and not list((tmp_path / "answers").glob("*.json"))


def test_a_cancelled_local_answer_gives_the_picker_back_at_once(tmp_path, live):
    outcome, _, took, _ = work(tmp_path, Config(FORWARD), decided(),
                               on_sleep=lambda: aw.cancel("relay-1bf7b969-0123456789ab", tmp_path))
    assert outcome == aw.OUT_CANCELLED and took < 5 and qr.release_path(SID, tmp_path).exists()


def test_the_outbound_posts_nothing_while_the_relay_is_off(tmp_path):
    ran = []
    for config in ({aa.KEY_FORWARD: "bridge be"}, FORWARD):
        aw.outbound("not json", get=Config(config), environ={}, run=lambda *a, **k: ran.append(a) or 0,
                    spawn=lambda *a: ran.append(a))
    assert ran == []


def test_a_shorter_configured_window_stays_shorter():
    assert aa.window_s(aa.desk_getter(Config({**AUTO, aa.KEY_WINDOW: "3"}))) == 3.0


# ---------------------------------------------------------------- permissions

def permit(base, get, *, verdict=lambda *a, **k: None, on_sleep=lambda: None, why=None, off=None):
    clock, ran = Clock(), []
    inp = {"session_id": SID, "cwd": "/x", "hook_event_name": "PermissionRequest", "tool_name": "Bash",
           "tool_input": {"command": "git status"}}
    if why:
        qr.store_ask_reason({**inp, "reason": why}, base, wall=clock)

    def sleep(s):
        clock.t += s
        on_sleep()

    return qr.permission(inp, get=get, run=lambda *a, **k: ran.append(a) or 0, project_name=lambda c: "p", clock=clock,
                         wall=clock, sleep=sleep, read_entries=lambda p: [], base=base, verdict=verdict, opted_out=lambda s: off), ran


def test_the_verdict_pass_allows_without_any_outbound_and_sees_the_gates_reason(tmp_path):
    seen = []

    def allow(record, tool, command, why, *, base, **kw):
        seen.append((record["target"], command, why["reason"]))
        qr._write_json(base / "answers" / f"{record['id']}__Q1.json", {"valasz": "Allow", "by": "permission-verdict"})

    out, ran = permit(tmp_path, Config({**RELAY, **AUTO, qr.KEY_ENABLED: "false"}), verdict=allow, why="a gate said so")
    assert out["hookSpecificOutput"]["decision"] == {"behavior": "allow"} and ran == []
    assert seen == [("local", "git status", "a gate said so")]


def test_a_prompt_left_to_the_human_can_be_answered_from_the_dashboard(tmp_path, live):
    out, ran = permit(tmp_path, Config(AUTO), on_sleep=lambda: qr.deliver_answer(SID, "Deny", tmp_path))
    assert out["hookSpecificOutput"]["decision"]["behavior"] == "deny" and ran == []


def test_an_agent_on_the_off_list_gets_no_automatic_allow_at_the_desk(tmp_path):
    calls = []
    out, _ = permit(tmp_path, Config(AUTO), verdict=lambda *a, **k: calls.append(a), off="label:x")
    assert out is None and calls == []


def test_a_continuation_is_never_handed_over_in_local_mode(tmp_path):
    ran = []
    assert qr.hand_over_one({"session_id": SID, "cwd": "/x"}, qr.KIND_CONTINUATION, "next?", [], get=Config(AUTO),
                            run=lambda *a, **k: ran.append(a) or 0, project_name=lambda c: "p", wall=Clock(),
                            base=tmp_path) is None
    assert ran == [] and not qr.waiting_path(SID, tmp_path).exists()


# ---------------------------------------------------------------- the wait detector

def stop(**over):
    return {"session_id": SID, "cwd": "/x", "last_assistant_message": "Shall I take A or B?", **over}


def test_a_prose_wait_at_the_desk_is_asked_again_without_claiming_the_owner_is_away(tmp_path):
    out = wd.decide(stop(), get=Config(AUTO), classifier=lambda m: "WAITING", env={}, base=tmp_path)
    assert out == {"decision": "block", "reason": wd.LOCAL_REASON} and "away" not in wd.LOCAL_REASON
    out = wd.decide(stop(), get=Config({**RELAY, **AUTO}), classifier=lambda m: "WAITING", env={}, base=tmp_path)
    assert out["reason"] == wd.REASON


@pytest.mark.parametrize("config,off", [({}, None), (AUTO, "session:x")])
def test_both_off_or_an_agent_on_the_off_list_runs_no_classifier(tmp_path, config, off):
    assert wd.decide(stop(), get=Config(config), classifier=lambda m: pytest.fail("ran"), env={}, base=tmp_path,
                     opted_out=lambda s: off) is None


# ---------------------------------------------------------------- the status the header reads

def test_the_status_carries_the_mode_and_an_expired_away_time(tmp_path):
    st = aw.status(Config({**AUTO, aa.KEY_AWAY_UNTIL: "2026-12-05T08:00:00"}), tmp_path, now=1_800_000_000.0)
    assert st["mode"] == "local" and st["window_s"] == 10.0
    assert st["away"] == {"until": "2026-12-05T08:00:00", "active": False}
    assert aw.status(Config({}), tmp_path)["away"] is None


# ---------------------------------------------------------------- the Claude Code carriers

@pytest.mark.parametrize("name", ["question-relay", "permission-relay", "wait-detect", "notify-relay"])
def test_no_carrier_reads_the_relay_switch_by_itself(name):
    text = (REPO / "bin" / f"set-hook-{name}").read_text()
    assert "qr.mode() == qr.MODE_OFF" in text
    # The one-way notification itself stays relay-only.
    assert text.count('readiness()["enabled"]') == (1 if name == "notify-relay" else 0)


# ---------------------------------------------------------------- agy

@pytest.fixture
def agy(tmp_path, monkeypatch):
    for key in ("SET_AUTO_ANSWER_WORKER", "SET_WAIT_DETECT_CLASSIFIER", "SET_FLEET_MANDATE", "SET_FLEET_LABEL"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("SET_QUESTION_RELAY_DIR", str(tmp_path / "relay"))
    monkeypatch.setenv("SET_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("SET_AGY_HOOK_PID", "9001")
    monkeypatch.setattr(qr, "mode", lambda *a: qr.MODE_LOCAL)
    monkeypatch.setattr(aa, "agent_off", lambda *a, **k: None)
    monkeypatch.setattr("set_orch.fleet.agy_ecosystem.run_sac_stop", lambda **k: None)
    loader = importlib.machinery.SourceFileLoader("agy_hook_local", str(REPO / "bin" / "set-hook-agy-session"))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(mod)
    monkeypatch.setattr(mod.signal, "signal", lambda *a: None)
    mod.record = lambda: json.loads((tmp_path / "data" / "set-core" / "agy-sessions" / "9001.json").read_text())
    return mod


def agy_question():
    return {"hookEventName": "PreToolUse", "conversationId": "conv-1", "cwd": "/x", "toolCall": {
        "id": "call_1", "name": "ask_question",
        "args": {"questions": [{"question": "Colour?", "options": ["Red", "Blue"], "is_multi_select": True}]}}}


def test_an_answered_agy_question_is_refused_with_the_answer(agy, monkeypatch):
    seen = []

    def relay(inp, **kw):
        seen.append((inp, agy.record()["status"], kw))
        return qr.answer_output(inp["tool_input"], ["Blue"], ["auto-answer — r"])

    monkeypatch.setattr(qr, "relay", relay)
    out = agy.handle(agy_question(), proc_root="/nonexistent")
    assert out["decision"] == "deny" and '"Colour?" -> Blue [via auto-answer — r]' in out["reason"]
    inp, status, kw = seen[0]
    assert inp["tool_input"]["questions"] == [{"question": "Colour?", "header": "", "multiSelect": True,
                                               "options": [{"label": "Red"}, {"label": "Blue"}]}]
    assert (inp["tool_name"], inp["session_id"], inp["tool_use_id"], status, kw) == (qr.TOOL, "conv-1", "call_1", "busy", {})


def test_a_released_agy_question_shows_the_picker_needs_the_person_and_is_not_parked(agy, monkeypatch):
    monkeypatch.setattr(qr, "_relay", lambda *a, **k: None)
    assert agy.handle(agy_question(), proc_root="/nonexistent") == {"decision": "allow"}
    assert (agy.record()["status"], agy.record()["waitingFor"]) == ("waiting", "ask_question")
    assert qr.list_parked() == []


def test_a_failing_relay_shows_the_picker(agy, monkeypatch):
    monkeypatch.setattr(qr, "relay", lambda *a, **k: 1 / 0)
    assert agy.handle(agy_question(), proc_root="/nonexistent") == {"decision": "allow"}


def test_the_decision_for_an_agy_session_starts_no_agy_and_may_only_read(tmp_path):
    log = tmp_path / "transcript.jsonl"
    log.write_text(json.dumps({"step_index": 0, "source": "USER_EXPLICIT", "type": "USER_INPUT", "status": "DONE",
                               "created_at": "2026-12-10T09:00:00Z", "content": "<USER_REQUEST>use the blue one</USER_REQUEST>"}) + "\n")
    launch = aa.Launch(argv=["agy", "--model", "gemini-4-neon-high"], env={"K": "V"}, unset=("U",), provider="agy",
                       model="gemini-4-neon-high", source="record", harness="agy")
    ran = []

    def runner(argv, prompt, **kw):
        ran.append((argv, prompt, kw))
        return None, "stub"

    decision = aa.decide({"questions": [{"id": "r", "key": "Q1", "question": "Colour?", "optionsList": ["Red", "Blue"]}]},
                         kind="ask", session_id="conv-1", cwd=str(tmp_path), asked_at=2e9, get=Config(AUTO),
                         kb=lambda q, c: ([], "kb: none"), launch_of=lambda s, t: launch, transcript=lambda s: log,
                         runner=runner, written=lambda s: [])
    argv, prompt, kw = ran[0]
    assert argv[:3] == ["claude", "--model", "sonnet"] and argv[argv.index("--tools") + 1] == "Read"
    assert "--resume" not in argv and (kw["env"], kw["unset"]) == ({}, ()) and "blue" in prompt
    assert decision.launch.startswith("anthropic/sonnet")


def test_an_early_line_of_the_person_reaches_the_decision_about_a_long_agy_session(tmp_path):
    log = tmp_path / "transcript.jsonl"
    entry = lambda i, kind, text: json.dumps({  # noqa: E731
        "step_index": i, "source": "USER_EXPLICIT" if kind == "USER_INPUT" else "MODEL", "type": kind, "status": "DONE",
        "created_at": "2026-12-10T09:00:00Z", "content": text})
    log.write_text("\n".join([entry(0, "USER_INPUT", "<USER_REQUEST>always the blue one</USER_REQUEST>"),
                              *[entry(i, "PLANNER_RESPONSE", f"step {i}") for i in range(1, 60)]]) + "\n")
    launch = aa.Launch(argv=["agy"], env={}, unset=(), provider="agy", model="m", source="record", harness="agy")
    prompts = []
    aa.decide({"questions": [{"id": "r", "key": "Q1", "question": "Colour?", "optionsList": ["Red", "Blue"]}]}, kind="ask",
              session_id="conv-1", cwd=str(tmp_path), asked_at=2e9, get=Config(AUTO), kb=lambda q, c: ([], ""),
              launch_of=lambda s, t: launch, transcript=lambda s: log, written=lambda s: [],
              runner=lambda argv, prompt, **kw: prompts.append(prompt) or (None, "stub"))
    assert "typed in this session, oldest first:\nalways the blue one" in prompts[0]


def test_a_crash_in_the_agy_hook_shows_the_picker(agy, monkeypatch, capsys):
    monkeypatch.setattr(agy, "handle", lambda payload: 1 / 0)
    monkeypatch.setattr(agy.sys, "stdin", io.StringIO(json.dumps(agy_question())))
    assert agy.main() == 0 and json.loads(capsys.readouterr().out) == {"decision": "allow"}


def agy_stop(tmp_path, **over):
    log = tmp_path / "transcript.jsonl"
    log.write_text(json.dumps({"type": "PLANNER_RESPONSE", "status": "DONE", "content": "Shall I take A or B?"}) + "\n")
    return {"hookEventName": "Stop", "conversationId": "conv-1", "cwd": str(tmp_path), "transcriptPath": str(log),
            "terminationReason": "NO_TOOL_CALL", "fullyIdle": True, "continuationActive": False, **over}


def test_an_agy_turn_that_waits_in_prose_is_continued_once(agy, tmp_path, monkeypatch):
    monkeypatch.setattr(wd, "classify", lambda m, get=None: "WAITING")
    out = agy.handle(agy_stop(tmp_path), proc_root="/nonexistent")
    assert out["decision"] == "continue" and "ask_question" in out["reason"] and "AskUserQuestion" not in out["reason"]
    assert agy.handle(agy_stop(tmp_path, continuationActive=True), proc_root="/nonexistent") == {}


@pytest.mark.parametrize("over", [{"fullyIdle": False}, {"terminationReason": "USER_CANCELED"}])
def test_background_work_and_a_cancelled_turn_are_not_a_wait(agy, tmp_path, monkeypatch, over):
    calls = []
    monkeypatch.setattr(wd, "classify", lambda *a: calls.append(a))
    assert agy.handle(agy_stop(tmp_path, **over), proc_root="/nonexistent") == {} and calls == []


@pytest.mark.parametrize("late,expected", [
    ([], ["agy"]),                                                    # work inside the process
    ([("node sac.mjs wait --once", 500)], ["watch"]),
    ([("node sac.mjs wait --once", 500), ("bash -c make test", 40)], ["watch", "work"]),
])
def test_the_inbox_watch_alone_does_not_silence_the_detector(agy, tmp_path, late, expected):
    """A session with a standing `sac wait` is never `fullyIdle`."""
    proc, hz = tmp_path / "proc", os.sysconf("SC_CLK_TCK")
    for pid, ppid, age, cmd in [(9001, 1, 0, "agy"), (9002, 9001, 1, "node mcp.js"),
                                *[(9100 + i, 9001, age, cmd) for i, (cmd, age) in enumerate(late)]]:
        (proc / str(pid)).mkdir(parents=True)
        fields = ["S", str(ppid), *["0"] * 17, str(1000 + age * hz), "0"]
        (proc / str(pid) / "stat").write_text(f"{pid} (a b) " + " ".join(fields))
        (proc / str(pid) / "cmdline").write_bytes(cmd.replace(" ", "\0").encode())
    tasks = agy._background_tasks({"fullyIdle": False}, 9001, str(proc))
    kind = lambda t: t["type"] if t["type"] == "agy" else "watch" if "sac" in t["command"] else "work"  # noqa: E731
    assert sorted(map(kind, tasks)) == expected
    assert bool(wd.own_background_work({"background_tasks": tasks})) == (expected != ["watch"])
    assert agy._background_tasks({"fullyIdle": True}, 9001, str(proc)) == []


def test_a_one_shot_agy_run_is_left_alone(agy, tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(agy, "_is_oneshot_pid", lambda *a: True)
    monkeypatch.setattr(wd, "decide", lambda *a, **k: calls.append(a))
    monkeypatch.setattr(qr, "relay", lambda *a, **k: calls.append(a))
    assert agy.handle(agy_stop(tmp_path), proc_root="/nonexistent") == {}
    assert agy.handle(agy_question(), proc_root="/nonexistent") == {"decision": "allow"}
    assert calls == []


def test_a_turn_the_bus_continues_is_not_judged_by_the_detector(agy, monkeypatch):
    monkeypatch.setattr("set_orch.fleet.agy_ecosystem.run_sac_stop", lambda **k: {"decision": "continue", "reason": "mail"})
    asked = []
    monkeypatch.setattr(agy, "_detect_wait", lambda *a, **k: asked.append(1))
    out = agy.handle({"hookEventName": "Stop", "conversationId": "conv-1", "cwd": "/x", "terminationReason": "NO_TOOL_CALL",
                      "fullyIdle": True}, proc_root="/nonexistent")
    assert out == {"decision": "continue", "reason": "mail"} and asked == []


@pytest.mark.parametrize("verdict,same_turn,expected_launches", [
    ("SELF", True, 0),
    ("SKIPPED", True, 0),
    ("WAITING", True, 0),
    ("DONE", False, 0),
    (None, True, 0),
    ("DONE", True, 1),
])
def test_agy_relay_only_launches_on_matching_done_verdict(
    agy, tmp_path, monkeypatch, verdict, same_turn, expected_launches,
):
    from set_orch.fleet import relay_backfill as rb

    transcript = tmp_path / "transcript.jsonl"
    msg = "Background script running, waiting for it."
    transcript.write_text(json.dumps({"type": "PLANNER_RESPONSE", "content": msg}) + "\n", encoding="utf-8")
    base = tmp_path / "relay"
    monkeypatch.setenv("SET_QUESTION_RELAY_DIR", str(base))
    monkeypatch.setenv("SET_FLEET_LABEL", "agy-test-1")
    monkeypatch.setattr(qr, "readiness", lambda *a, **k: {"enabled": True, "ready": True, "target": "command"})
    monkeypatch.setattr(qr.local_config, "get", lambda *a, **k: None)

    turn = wd.turn_key({"session_id": "conv-verdict", "last_assistant_message": msg})
    if verdict is not None:
        vpath = wd.verdict_path("conv-verdict", base)
        vpath.parent.mkdir(parents=True, exist_ok=True)
        vpath.write_text(json.dumps({
            "turn": turn if same_turn else "msg-stale0000000000",
            "verdict": verdict,
            "at": 1000.0,
        }), encoding="utf-8")

    launched = []
    monkeypatch.setattr(rb, "launch_carrier", lambda job: launched.append(job))
    agy._maybe_launch_agy_relay(
        {"conversationId": "conv-verdict", "transcriptPath": str(transcript), "terminationReason": "NO_TOOL_CALL"},
        pid=None, cwd=str(tmp_path),
    )
    assert len(launched) == expected_launches
    if expected_launches:
        assert launched[0]["turn"] == turn


@pytest.mark.parametrize("verdict,pass_turn,same_turn,expected_outcome", [
    ("SELF", True, True, "verdict SELF"),
    ("SKIPPED", True, True, "verdict SKIPPED"),
    ("WAITING", True, True, "verdict WAITING"),
    ("DONE", False, True, "no-verdict"),
    ("DONE", True, False, "no-verdict"),
    (None, True, True, "no-verdict"),
])
def test_run_agy_stop_fails_closed_without_matching_done_verdict(
    tmp_path, verdict, pass_turn, same_turn, expected_outcome,
):
    from set_orch.fleet import relay_backfill as rb

    log = tmp_path / "transcript.jsonl"
    msg = "Waiting for background task-99 to finish."
    log.write_text(json.dumps({"type": "PLANNER_RESPONSE", "created_at": "2026-12-28T12:00:00Z", "content": msg}) + "\n")
    base = tmp_path / "relay"
    turn = wd.turn_key({"session_id": "conv-self-1", "last_assistant_message": msg})
    if verdict is not None:
        vpath = wd.verdict_path("conv-self-1", base)
        vpath.parent.mkdir(parents=True, exist_ok=True)
        vpath.write_text(
            json.dumps({"turn": turn if same_turn else "msg-stale0000000000", "verdict": verdict, "at": 1000.0}),
            encoding="utf-8",
        )

    called = []
    cfg = {qr.KEY_ENABLED: True, qr.KEY_TARGET: "command", qr.KEY_COMMAND: "/bin/true", qr.KEY_AUDIENCE: "DEV"}
    world = rb.World(get=lambda k, **kw: cfg.get(k), run=lambda *a, **k: called.append("run") or 1,
                     base=base, project_name=lambda _c: "set-core", wall=lambda: 1798462000.0)
    job = {
        "kind": rb.KIND_AGY_STOP, "session_id": "conv-self-1", "cwd": str(tmp_path),
        "transcript": str(log), "armed": 1798461990.0, "label": "agy-self-1",
    }
    if pass_turn:
        job["turn"] = turn
    clock = Clock()
    outcome = rb.run_agy_stop(
        job,
        world,
        suggester=lambda _m: called.append("suggest") or ("sum", [], ""),
        clock=clock,
        label_live=lambda _l: True,
        type_line=lambda *a: called.append("type"),
        sleep=lambda s: setattr(clock, "t", clock.t + s),
    )
    assert outcome == expected_outcome
    assert called == []


def test_run_agy_stop_yields_when_awaiting_clear(tmp_path, monkeypatch):
    from set_orch.fleet import relay_backfill as rb

    log = tmp_path / "transcript.jsonl"
    msg = "Handoff written; ready for automatic clear."
    log.write_text(json.dumps({"type": "PLANNER_RESPONSE", "created_at": "2026-12-28T12:00:00Z", "content": msg}) + "\n")
    base = tmp_path / "relay"
    turn = wd.turn_key({"session_id": "conv-clear-1", "last_assistant_message": msg})
    vpath = wd.verdict_path("conv-clear-1", base)
    vpath.parent.mkdir(parents=True, exist_ok=True)
    vpath.write_text(json.dumps({"turn": turn, "verdict": "DONE", "at": 1000.0}), encoding="utf-8")
    monkeypatch.setattr(wd, "awaiting_clear", lambda *a, **k: "armed at 250k")

    called = []
    cfg = {qr.KEY_ENABLED: True, qr.KEY_TARGET: "command", qr.KEY_COMMAND: "/bin/true", qr.KEY_AUDIENCE: "DEV"}
    world = rb.World(get=lambda k, **kw: cfg.get(k), run=lambda *a, **k: called.append("run") or 1,
                     base=base, project_name=lambda _c: "set-core", wall=lambda: 1798462000.0)
    clock = Clock()
    outcome = rb.run_agy_stop(
        {"kind": rb.KIND_AGY_STOP, "session_id": "conv-clear-1", "cwd": str(tmp_path),
         "transcript": str(log), "armed": 1798461990.0, "label": "agy-clear-1", "turn": turn},
        world,
        suggester=lambda _m: called.append("suggest") or ("sum", [], ""),
        clock=clock,
        label_live=lambda _l: True,
        type_line=lambda *a: called.append("type"),
        sleep=lambda s: setattr(clock, "t", clock.t + s),
    )
    assert outcome == "awaiting-clear"
    assert called == []


@pytest.mark.parametrize("classified,expected_launches", [
    ("SELF", 0),
    ("DONE", 1),
])
def test_agy_handle_stop_multi_entry_turn_matches_verdict_and_gates_carrier(
    agy, tmp_path, monkeypatch, classified, expected_launches,
):
    from set_orch.fleet import relay_backfill as rb

    log = tmp_path / "transcript.jsonl"
    log.write_text("\n".join([
        json.dumps({"type": "USER_INPUT", "content": "Run the suite and report."}),
        json.dumps({"type": "PLANNER_RESPONSE", "status": "DONE", "content": "Started the suite."}),
        json.dumps({"type": "PLANNER_RESPONSE", "status": "DONE", "content": "All checks are settled."}),
    ]) + "\n", encoding="utf-8")
    base = tmp_path / "relay"
    monkeypatch.setenv("SET_QUESTION_RELAY_DIR", str(base))
    monkeypatch.setenv("SET_FLEET_LABEL", "agy-multi-1")
    monkeypatch.setattr("set_orch.fleet.agy_ecosystem.run_sac_stop", lambda **k: None)
    monkeypatch.setattr(qr, "mode", lambda *a, **k: qr.MODE_RELAY)
    monkeypatch.setattr(qr, "readiness", lambda *a, **k: {"enabled": True, "ready": True, "target": "command"})
    monkeypatch.setattr(qr.local_config, "get", lambda *a, **k: None)
    monkeypatch.setattr(wd, "classify", lambda m, get=None: classified)

    launched = []
    monkeypatch.setattr(rb, "launch_carrier", lambda job: launched.append(job))
    out = agy.handle({
        "hookEventName": "Stop",
        "conversationId": "conv-multi-1",
        "cwd": str(tmp_path),
        "transcriptPath": str(log),
        "terminationReason": "NO_TOOL_CALL",
        "fullyIdle": True,
        "continuationActive": False,
    }, proc_root="/nonexistent")
    assert out == {}
    assert len(launched) == expected_launches
    if expected_launches:
        expected_turn = wd.turn_key({
            "session_id": "conv-multi-1",
            "last_assistant_message": "Started the suite.\nAll checks are settled.",
        })
        assert launched[0]["turn"] == expected_turn
        assert wd.read_verdict("conv-multi-1", base)["turn"] == expected_turn
