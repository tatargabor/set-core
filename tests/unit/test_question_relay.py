"""The question relay's decisions — `set_orch.fleet.question_relay.relay`.

Driven with the hook's real input shape (measured on the runtime) and fakes for the
outbound, the clock and the configuration; the state directory is a real tmp_path tree,
because the waiting record and the answer files ARE the mechanism the fleet and the chat
bridge use.
"""

from __future__ import annotations

import copy
import json
import os
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest

from set_orch.fleet import question_relay as qr

REPO = Path(__file__).resolve().parents[2]
SESSION = "1bf7b969-5208-4020-9aae-850d27d41dae"
SECRET = "Should we drop the customers table?"


def hook_input(questions=None):
    return {
        "session_id": SESSION,
        "tool_use_id": "toolu_01ABC",
        "cwd": "/somewhere/project",
        "tool_name": "AskUserQuestion",
        "tool_input": {"questions": questions or [{
            "question": SECRET, "header": "Drop table",
            "options": [{"label": "Yes", "description": "d"}, {"label": "No", "description": "d"}],
            "multiSelect": False,
        }]},
    }


def config(**over):
    base = {qr.KEY_ENABLED: "true", qr.KEY_TARGET: "command",
            qr.KEY_COMMAND: "bridge be --json -", qr.KEY_AUDIENCE: "DEV"}
    base.update(over)
    store = {k: v for k, v in base.items() if v is not None}

    def get(key, project=None, default=None):
        return store.get(key, default)
    get.store = store
    return get


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


def answer(base: Path, envelope: dict, key: str, text: str):
    q = next(q for q in envelope["questions"] if q["key"] == key)
    d = Path(q["valasz_tar"])
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{q['id']}__{key}.json").write_text(json.dumps({"valasz": text}), encoding="utf-8")


def run_relay(tmp_path, get, *, run=None, post=None, on_sleep=None, inp=None, repull=None):
    clock = Clock()
    seen = {}

    def default_run(cmd, payload):
        seen["cmd"], seen["envelope"] = cmd, json.loads(payload)
        return 0

    def sleep(s):
        clock.sleep(s)
        if on_sleep:
            on_sleep(seen, clock)

    out = qr.relay(inp or hook_input(), get=get, run=run or default_run,
                   post=post or (lambda url, content: seen.setdefault("posts", []).append((url, content))),
                   project_name=lambda cwd: "proj", clock=clock, wall=lambda: 1000.0 + clock.t,
                   sleep=sleep, base=tmp_path, repull=repull)
    return out, seen, clock


def test_off_releases_without_running_anything(tmp_path):
    """AC-1."""
    ran = []
    out, _, _ = run_relay(tmp_path, config(**{qr.KEY_ENABLED: None}), run=lambda c, p: ran.append(1) or 0)
    assert out is None and ran == []
    assert not (tmp_path / "waiting").exists()


def test_other_tools_are_ignored(tmp_path):
    inp = hook_input()
    inp["tool_name"] = "Bash"
    out, seen, _ = run_relay(tmp_path, config(), inp=inp)
    assert out is None and "envelope" not in seen


def test_missing_audience_releases_and_is_named(tmp_path):
    """AC-2: the framework does not supply an audience."""
    get = config(**{qr.KEY_AUDIENCE: None})
    out, seen, _ = run_relay(tmp_path, get)
    assert out is None and "envelope" not in seen
    assert qr.readiness(get)["missing"] == [qr.KEY_AUDIENCE]


def test_unknown_target_is_not_ready(tmp_path):
    get = config(**{qr.KEY_TARGET: "carrier-pigeon"})
    assert qr.readiness(get)["missing"] == [qr.KEY_TARGET]
    assert run_relay(tmp_path, get)[0] is None


def test_envelope_shape(tmp_path):
    def on_sleep(seen, clock):
        answer(tmp_path, seen["envelope"], "Q1", "No")
    out, seen, _ = run_relay(tmp_path, config(), on_sleep=on_sleep)
    [q] = seen["envelope"]["questions"]
    assert q["key"] == "Q1" and q["id"].startswith("relay-1bf7b969-")
    assert q["optionsList"] == ["Yes", "No"]          # structured, never joined
    assert q["multi"] is False and q["audience"] == "DEV"
    assert q["question"] == SECRET
    assert q["source"] == "proj · 1bf7b969"
    assert Path(q["valasz_tar"]) == tmp_path / "answers"


def test_answered_on_the_channel(tmp_path):
    """AC-3: allow + the original input + answers keyed by question text."""
    def on_sleep(seen, clock):
        answer(tmp_path, seen["envelope"], "Q1", "No")
    out, seen, _ = run_relay(tmp_path, config(), on_sleep=on_sleep)
    hso = out["hookSpecificOutput"]
    assert hso["hookEventName"] == "PreToolUse" and hso["permissionDecision"] == "allow"
    assert hso["updatedInput"]["answers"] == {SECRET: "No"}
    assert hso["updatedInput"]["questions"] == hook_input()["tool_input"]["questions"]
    assert list((tmp_path / "answers").glob("*.json")) == []      # used answers are removed
    assert not (tmp_path / "waiting").exists() or list((tmp_path / "waiting").iterdir()) == []


def test_waits_for_every_question(tmp_path):
    """AC-4: one of two answers is not an answer."""
    qs = [{"question": "A?", "header": "a", "options": [{"label": "x"}]},
          {"question": "B?", "header": "b", "options": [{"label": "y"}]}]
    polls = []

    def on_sleep(seen, clock):
        polls.append(clock.t)
        if len(polls) == 1:
            answer(tmp_path, seen["envelope"], "Q1", "x")
        if len(polls) == 4:
            answer(tmp_path, seen["envelope"], "Q2", "y")
    out, _, _ = run_relay(tmp_path, config(), on_sleep=on_sleep, inp=hook_input(qs))
    assert len(polls) == 4
    assert out["hookSpecificOutput"]["updatedInput"]["answers"] == {"A?": "x", "B?": "y"}


def test_outbound_failure_releases_at_once(tmp_path):
    """AC-5."""
    out, _, clock = run_relay(tmp_path, config(), run=lambda c, p: 3)
    assert out is None and clock.t == 0
    assert not (tmp_path / "waiting").exists()


def test_outbound_that_cannot_start_releases(tmp_path):
    def boom(cmd, payload):
        raise FileNotFoundError(cmd)
    assert run_relay(tmp_path, config(), run=boom)[0] is None


def test_switch_off_while_waiting_releases(tmp_path):
    """AC-6."""
    get = config()

    def on_sleep(seen, clock):
        if clock.t >= 9:
            get.store[qr.KEY_ENABLED] = "false"
    out, _, clock = run_relay(tmp_path, get, on_sleep=on_sleep)
    assert out is None and clock.t == pytest.approx(9)


def test_release_from_the_fleet(tmp_path):
    """AC-7."""
    def on_sleep(seen, clock):
        assert qr.request_release(SESSION, tmp_path) is True
    out, _, clock = run_relay(tmp_path, config(), on_sleep=on_sleep)
    assert out is None and clock.t == pytest.approx(qr.POLL_S)
    assert list((tmp_path / "waiting").iterdir()) == []


def test_timeout_releases_and_a_late_answer_is_never_used(tmp_path):
    out, seen, clock = run_relay(tmp_path, config(**{qr.KEY_TIMEOUT: "30"}))
    assert out is None and 30 <= clock.t < 30 + qr.POLL_S + 0.001   # on time, not merely eventually
    answer(tmp_path, seen["envelope"], "Q1", "Yes")       # arrives after the release
    assert list((tmp_path / "waiting").iterdir()) == []   # nothing left that would read it


def test_a_timed_out_question_is_handed_straight_back_to_the_relay(tmp_path):
    """Measured 2026-11-26 20:34–20:41: three unanswered questions left the relay when the
    hook's own time ran out, and the panel showed nothing waiting. Only that release re-pulls."""
    pulled = []
    out, _, _ = run_relay(tmp_path, config(**{qr.KEY_TIMEOUT: "30"}), repull=pulled.append)
    assert out is None and pulled == [SESSION]
    assert qr.list_parked(tmp_path)[0]["session_id"] == SESSION      # parked first, then re-pulled


@pytest.mark.parametrize("how", ["switch-off", "fleet-release", "outbound-failed"])
def test_other_releases_are_not_re_pulled(tmp_path, how):
    pulled = []
    get = config()

    def on_sleep(seen, clock):
        if how == "switch-off":
            get.store[qr.KEY_ENABLED] = "false"
        else:
            qr.request_release(SESSION, tmp_path)
    out, _, _ = run_relay(tmp_path, get, on_sleep=on_sleep, repull=pulled.append,
                          run=(lambda c, p: 3) if how == "outbound-failed" else None)
    assert out is None and pulled == []


def test_a_failing_re_pull_still_releases(tmp_path):
    def boom(sid):
        raise RuntimeError("systemd-run missing")
    out, _, _ = run_relay(tmp_path, config(**{qr.KEY_TIMEOUT: "30"}), repull=boom)
    assert out is None


def test_timeout_cannot_exceed_the_hook_ceiling():
    assert qr.timeout_s(config(**{qr.KEY_TIMEOUT: "99999"})) == qr.DEFAULT_TIMEOUT_S
    assert qr.timeout_s(config(**{qr.KEY_TIMEOUT: "soon"})) == qr.DEFAULT_TIMEOUT_S


def test_waiting_record_lifecycle_without_text(tmp_path):
    """AC-8: the record exists while waiting, holds no question text, and goes away."""
    snapshots = []

    def on_sleep(seen, clock):
        snapshots.append(qr.list_waiting(tmp_path))
        if len(snapshots) == 2:
            answer(tmp_path, seen["envelope"], "Q1", "Yes")
    run_relay(tmp_path, config(), on_sleep=on_sleep)
    [rec] = snapshots[0]
    assert rec["session_id"] == SESSION and rec["questions"] == 1 and rec["project"] == "proj"
    raw = (tmp_path / "waiting").glob("*")
    assert list(raw) == []
    assert SECRET not in json.dumps(snapshots) and "Yes" not in json.dumps(snapshots)


def test_log_lines_carry_no_question_text(tmp_path, caplog):
    caplog.set_level("DEBUG", logger="set_orch.fleet.question_relay")
    run_relay(tmp_path, config(**{qr.KEY_TIMEOUT: "6"}))
    run_relay(tmp_path, config(), run=lambda c, p: 1)
    assert caplog.records and SECRET not in caplog.text


def test_webhook_minimal_notifies_and_releases(tmp_path):
    """AC-9: project, agent and header only."""
    get = config(**{qr.KEY_TARGET: "webhook", qr.KEY_WEBHOOK: "https://hook.example/x",
                    qr.KEY_COMMAND: None, qr.KEY_AUDIENCE: None})
    out, seen, clock = run_relay(tmp_path, get)
    assert out is None and clock.t == 0
    [(url, content)] = seen["posts"]
    assert url == "https://hook.example/x"
    assert "proj" in content and "1bf7b969" in content and "Drop table" in content
    assert SECRET not in content and "Yes" not in content


def test_webhook_full_carries_the_text(tmp_path):
    get = config(**{qr.KEY_TARGET: "webhook", qr.KEY_WEBHOOK: "https://hook.example/x",
                    qr.KEY_DETAIL: "full"})
    _, seen, _ = run_relay(tmp_path, get)
    assert SECRET in seen["posts"][0][1] and "Yes" in seen["posts"][0][1]


def test_webhook_failure_still_releases(tmp_path):
    get = config(**{qr.KEY_TARGET: "webhook", qr.KEY_WEBHOOK: "https://hook.example/x"})

    def bad_post(url, content):
        raise OSError("down")
    assert run_relay(tmp_path, get, post=bad_post)[0] is None


def test_set_enabled_refuses_when_not_ready(monkeypatch):
    """AC-11: turning on an incomplete relay is refused, naming the key."""
    written = []
    monkeypatch.setattr(qr.local_config, "set_value", lambda k, v, project=None: written.append((k, v)))
    with pytest.raises(ValueError, match=qr.KEY_AUDIENCE):
        qr.set_enabled(True, get=config(**{qr.KEY_AUDIENCE: None}))
    assert written == []
    qr.set_enabled(True, get=config())
    assert written == [(qr.KEY_ENABLED, True)]


def test_deploy_adds_the_relay_entry_once(tmp_path):
    """AC-13."""
    root = Path(__file__).resolve().parents[2]
    (tmp_path / ".claude").mkdir()
    (tmp_path / ".claude" / "settings.json").write_text(json.dumps(
        {"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "own-guard"}]}]}}))
    for _ in range(2):
        subprocess.run([str(root / "bin" / "set-deploy-hooks"), "--quiet", str(tmp_path)], check=True)
    pre = json.loads((tmp_path / ".claude" / "settings.json").read_text())["hooks"]["PreToolUse"]
    relay = [h for e in pre if e.get("matcher") == "AskUserQuestion" for h in e["hooks"]
             if h["command"] == "set-hook-question-relay"]
    assert len(relay) == 1 and relay[0]["timeout"] == 3600
    assert any(h["command"] == "own-guard" for e in pre for h in e["hooks"])


def test_hook_script_is_silent_when_off(tmp_path):
    """The carrier: off → exit 0, nothing on stdout."""
    root = Path(__file__).resolve().parents[2]
    env = {"PATH": "/usr/bin:/bin", "HOME": str(tmp_path), "SET_CONFIG_DIR": str(tmp_path / "cfg")}
    res = subprocess.run([str(root / "bin" / "set-hook-question-relay")], input=json.dumps(hook_input()),
                         capture_output=True, text=True, env=env)
    assert res.returncode == 0 and res.stdout == ""


def test_hook_script_answers_end_to_end(tmp_path):
    """The carrier, on: a fake outbound that answers at once; stdout is the answer JSON."""
    root = Path(__file__).resolve().parents[2]
    fake = tmp_path / "fake-bridge"
    fake.write_text("#!/usr/bin/env python3\nimport json,sys,os\n"
                    "e=json.load(sys.stdin)\n"
                    "for q in e['questions']:\n"
                    "    os.makedirs(q['valasz_tar'],exist_ok=True)\n"
                    "    open(os.path.join(q['valasz_tar'],q['id']+'__'+q['key']+'.json'),'w').write(json.dumps({'valasz':'No'}))\n")
    fake.chmod(0o755)
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    (cfg / "config.json").write_text(json.dumps({qr.KEY_ENABLED: "true", qr.KEY_TARGET: "command",
                                                 qr.KEY_COMMAND: str(fake), qr.KEY_AUDIENCE: "DEV"}))
    env = {"PATH": "/usr/bin:/bin", "HOME": str(tmp_path), "SET_CONFIG_DIR": str(cfg),
           "SET_QUESTION_RELAY_DIR": str(tmp_path / "state")}
    res = subprocess.run([str(root / "bin" / "set-hook-question-relay")], input=json.dumps(hook_input()),
                         capture_output=True, text=True, env=env, timeout=30)
    assert res.returncode == 0
    assert json.loads(res.stdout)["hookSpecificOutput"]["updatedInput"]["answers"] == {SECRET: "No"}
    assert SECRET not in (tmp_path / "state" / "relay.log").read_text()


def test_api_toggle_and_release(tmp_path, monkeypatch):
    """AC-10 / AC-11 / AC-12 at the route: on is refused while not ready, waiting is counted,
    and a release reaches the record the hook polls."""
    from fastapi import HTTPException
    from set_orch.api import fleet as api

    cfg = tmp_path / "cfg"
    cfg.mkdir()
    monkeypatch.setenv("SET_CONFIG_DIR", str(cfg))
    monkeypatch.setenv("SET_QUESTION_RELAY_DIR", str(tmp_path / "state"))
    (cfg / "config.json").write_text(json.dumps({qr.KEY_TARGET: "command", qr.KEY_COMMAND: "x"}))

    with pytest.raises(HTTPException) as refused:
        api.fleet_question_relay_toggle(api.RelayToggleBody(enabled=True))
    assert refused.value.status_code == 409 and qr.KEY_AUDIENCE in refused.value.detail
    assert api.fleet_question_relay()["enabled"] is False

    qr.local_config.set_value(qr.KEY_AUDIENCE, "DEV")
    assert api.fleet_question_relay_toggle(api.RelayToggleBody(enabled=True))["enabled"] is True

    for sid in ("aaaaaaaa-1", "bbbbbbbb-2"):
        qr._write_json(qr.waiting_path(sid), {"session_id": sid, "project": "p", "questions": 1,
                                              "target": "command", "started": 0})
    payload = api.fleet_question_relay()
    assert len(payload["waiting"]) == 2 and payload["waiting"][0]["seconds"] > 0

    assert api.fleet_question_relay_release("aaaaaaaa-1")["waiting"][0]["release_requested"] is True
    with pytest.raises(HTTPException) as missing:
        api.fleet_question_relay_release("nobody")
    assert missing.value.status_code == 404


def test_a_bridge_that_leaves_a_child_running_does_not_block_the_hand_off(tmp_path):
    """Measured on the first live run: a pipe held by the bridge's background child made
    the hand-off wait for the child, so nothing ever waited in the fleet's record."""
    bridge = tmp_path / "bridge"
    bridge.write_text("#!/bin/sh\ncat >/dev/null\n(sleep 5) &\nexit 0\n")
    bridge.chmod(0o755)
    import time as _t
    t0 = _t.monotonic()
    assert qr._run_command(str(bridge), "{}") == 0
    assert _t.monotonic() - t0 < 3


def test_a_record_whose_hook_is_gone_is_dropped(tmp_path):
    """B-159: a killed hook never reaches its `finally:`; its record must not stay counted."""
    dead = subprocess.Popen(["true"])
    dead.wait()
    qr._write_json(qr.waiting_path("dead-1", tmp_path), {"session_id": "dead-1", "pid": dead.pid,
                                                        "questions": 1, "started": 0})
    qr._write_json(qr.waiting_path("old-2", tmp_path), {"session_id": "old-2", "questions": 1, "started": 0})
    listed = [r["session_id"] for r in qr.list_waiting(tmp_path)]
    assert listed == ["old-2"]                       # no pid → trusted, as before the fix
    assert not qr.waiting_path("dead-1", tmp_path).exists()


def test_a_carrier_the_reader_was_not_built_with_is_kept(tmp_path):
    """B-192: the reader (set-web) is long-lived; a carrier shipped after it started must
    not have its record removed as orphaned — that closed every continuation post."""
    live = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(10)", "set-hook-some-future-relay"])
    reused = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(10)", "unrelated"])
    try:
        qr._write_json(qr.waiting_path("new-1", tmp_path), {"session_id": "new-1", "pid": live.pid,
                                                           "questions": 1, "started": 0})
        qr._write_json(qr.waiting_path("reuse-2", tmp_path), {"session_id": "reuse-2", "pid": reused.pid,
                                                             "questions": 1, "started": 0})
        assert [r["session_id"] for r in qr.list_waiting(tmp_path)] == ["new-1"]
        assert not qr.waiting_path("reuse-2", tmp_path).exists()   # a reused pid still drops
    finally:
        for p in (live, reused):
            p.kill()
            p.wait()


def test_the_waiting_record_names_the_hook_pid(tmp_path):
    seen = []

    def on_sleep(s, clock):
        seen.append(json.loads(qr.waiting_path(SESSION, tmp_path).read_text()))
        answer(tmp_path, s["envelope"], "Q1", "Yes")
    run_relay(tmp_path, config(), on_sleep=on_sleep)
    import os as _os
    assert seen and seen[0]["pid"] == _os.getpid()


# --------------------------------------------------------------------------- parking (fleet-relay-backfill)

def test_a_question_left_to_the_terminal_is_parked(tmp_path):
    """Off → the call is parked, private, with what a switch-on needs to pull it in."""
    out, _, _ = run_relay(tmp_path, config(**{qr.KEY_ENABLED: None}))
    assert out is None
    (rec,) = qr.list_parked(tmp_path)
    inp = hook_input()
    assert rec["session_id"] == inp["session_id"] and rec["tool_use_id"] == inp["tool_use_id"]
    assert rec["tool_input"] == inp["tool_input"]
    assert stat.S_IMODE(qr.parked_path(inp["session_id"], tmp_path).stat().st_mode) == 0o600


def test_a_question_released_when_the_switch_goes_off_is_parked(tmp_path):
    """The live case of 2026-11-24: the switch went off while questions waited."""
    get = config()

    def on_sleep(seen, clock):
        if clock.t >= 9:
            get.store[qr.KEY_ENABLED] = "false"
    run_relay(tmp_path, get, on_sleep=on_sleep)
    assert len(qr.list_parked(tmp_path)) == 1


def test_a_relayed_question_removes_the_sessions_parked_one(tmp_path):
    run_relay(tmp_path, config(**{qr.KEY_ENABLED: None}))
    assert qr.list_parked(tmp_path)

    def on_sleep(seen, clock):
        answer(tmp_path, seen["envelope"], "Q1", "TEAL")
    out, _, _ = run_relay(tmp_path, config(), on_sleep=on_sleep)
    assert out is not None and qr.list_parked(tmp_path) == []


def test_the_real_hook_parks_while_off(tmp_path):
    """The bin's own off path (it returns before calling relay()) parks too."""
    (tmp_path / "cfg").mkdir()
    env = {**os.environ, "SET_CONFIG_DIR": str(tmp_path / "cfg"), "SET_QUESTION_RELAY_DIR": str(tmp_path / "state")}
    proc = subprocess.run([sys.executable, str(REPO / "bin" / "set-hook-question-relay")],
                          input=json.dumps(hook_input()), text=True, capture_output=True, env=env, timeout=60)
    assert proc.returncode == 0 and proc.stdout == ""
    assert len(qr.list_parked(tmp_path / "state")) == 1


def test_b418_collect_sources_marks_auto_answer_by_field_and_preserves_operator_answers(tmp_path):
    """B-418: `collect_sources` surfaces `by: auto-answer` so `answer_output` marks decider
    answers with `[via auto-answer]`, while `forras` takes precedence and operator answers stay verbatim."""
    ans_dir = tmp_path / "answers"
    ans_dir.mkdir()
    cid = "cid-b418"
    qr._write_json(qr.answer_file(ans_dir, cid, "Q1"), {"valasz": "TEAL", "by": "auto-answer"})
    qr._write_json(qr.answer_file(ans_dir, cid, "Q2"), {"valasz": "Yes", "forras": "discord"})
    qr._write_json(qr.answer_file(ans_dir, cid, "Q3"), {"valasz": "Manual"})

    sources = qr.collect_sources(ans_dir, cid, 3)
    assert sources == ["auto-answer", "discord", None]

    tool_input = {
        "questions": [
            {"question": "Colour?", "options": []},
            {"question": "Ship?", "options": []},
            {"question": "Note?", "options": []},
        ]
    }
    out = qr.answer_output(tool_input, ["TEAL", "Yes", "Manual"], sources)
    delivered = out["hookSpecificOutput"]["updatedInput"]["answers"]
    assert delivered["Colour?"] == "TEAL [via auto-answer]"
    assert delivered["Ship?"] == "Yes [via discord]"
    assert delivered["Note?"] == "Manual"

    # Pulled-in backfill path carries the same provenance marks (B-418)
    from set_orch.fleet import relay_backfill as rb
    line = rb.answer_line(tool_input, ["TEAL", "Yes", "Manual"], sources)
    assert "TEAL [via auto-answer]" in line
    assert "Yes [via discord]" in line
    assert "Manual [via" not in line


def test_b346_deliver_answer_refuses_mismatched_call_id_across_all_three_callers(tmp_path, monkeypatch):
    """B-346: replacing the waiting record between a caller's read and write must write nothing
    for the new call — verified directly and across relay_teach, auto_answer_worker, and api/now."""
    from set_orch.fleet import auto_answer_worker as aw
    from set_orch.fleet import relay_teach as rt
    from set_orch.api import now as now_api

    sid = "sess-b346"
    cid_a = "relay-sessb346-aaaaaaaa"
    cid_b = "relay-sessb346-bbbbbbbb"
    ans_dir = tmp_path / "answers"

    # Initial waiting record for call A, replaced by call B before delivery
    waiting_a = {"id": cid_a, "session_id": sid, "questions": 1, "kind": "question"}
    waiting_b = {"id": cid_b, "session_id": sid, "questions": 1, "kind": "question"}
    qr._write_json(qr.waiting_path(sid, tmp_path), waiting_b)

    # 1) Direct deliver_answer with stale call_id A
    why = qr.deliver_answer(sid, "Use option A", tmp_path, call_id=cid_a)
    assert why == "the agent has moved on to another question"
    assert not qr.answer_file(ans_dir, cid_b, "Q1").exists()

    # 2) relay_teach.teach passes call_id A while waiting record is now B
    res = rt.teach(cid_a, "Use option A", "because", question="Q?", cwd=str(tmp_path),
                   waiting=waiting_a, base=tmp_path)
    assert res.answered is False
    assert "moved on" in res.answer_reason
    assert not qr.answer_file(ans_dir, cid_b, "Q1").exists()

    # 3) auto_answer_worker.send_proposal races between its read and deliver_answer
    aw._private_write(aw.pending_path(tmp_path, cid_a), {
        "id": cid_a, "session_id": sid, "state": "proposed",
        "questions": [{"key": "Q1", "choice": "Use option A"}],
    })
    reads = iter([waiting_a, waiting_b, waiting_b])
    monkeypatch.setattr(qr, "waiting_record", lambda s, b=None: next(reads))
    why_prop = aw.send_proposal(cid_a, base=tmp_path)
    assert why_prop == "the agent has moved on to another question"
    assert not qr.answer_file(ans_dir, cid_b, "Q1").exists()

    # 4) api/now.py passes body.callId to qr.deliver_answer
    seen_calls = []
    monkeypatch.setattr(now_api.qr, "deliver_answer",
                        lambda s, t, base=None, call_id=None: seen_calls.append((s, t, call_id)) or "the agent has moved on to another question")
    item = now_api._framework_item({"id": "fw-1", "session_id": sid, "source": "agent"}, {sid: waiting_a})
    assert item["callId"] == cid_a
    body = now_api.ActBody(id="fw-1", source="agent", action="answer", sessionId=sid, callId=cid_a, text="Yes")
    monkeypatch.setattr(now_api.oq, "find_publisher", lambda *a, **k: type("P", (), {"state": "missing", "accepts_actions": False, "reason": None})())
    monkeypatch.setattr(now_api, "_registered", lambda: {})
    monkeypatch.setattr(now_api, "_finish", lambda b, act, n, closes=False, **k: {"delivered": act.delivered, "reason": act.reason})
    out = now_api.post_act(body)
    assert out["delivered"] is False
    assert seen_calls == [(sid, "Yes", cid_a)]


def test_b362_reason_travels_in_delivered_text_and_stays_excluded_from_human_input(tmp_path):
    """B-362: an auto-answer file with `by: auto-answer` and `reason` delivers both who answered
    and why to the session, while state._human_entry_epoch and auto_answer still exclude it."""
    from set_orch.fleet import auto_answer as aa
    from set_orch.fleet import relay_backfill as rb
    from set_orch.fleet import state as st

    ans_dir = tmp_path / "answers"
    ans_dir.mkdir()
    cid = "cid-b362"
    qr._write_json(qr.answer_file(ans_dir, cid, "Q1"), {
        "valasz": "TEAL",
        "by": "auto-answer",
        "reason": "decided; matched quote [notes.md]",
    })
    sources = qr.collect_sources(ans_dir, cid, 1)
    assert sources == ["auto-answer — decided; matched quote (notes.md)"]

    tool_input = {"questions": [{"question": "Colour?", "options": []}]}
    delivered = qr.answer_output(tool_input, ["TEAL"], sources)["hookSpecificOutput"]["updatedInput"]["answers"]["Colour?"]
    assert delivered == "TEAL [via auto-answer — decided; matched quote (notes.md)]"
    assert qr.is_auto_answer_text(delivered) is True
    assert qr.is_auto_answer_text("TEAL [via discord]") is False
    assert qr.is_auto_answer_text("TEAL") is False

    # Backfill line carries the same provenance + reason
    line = rb.answer_line(tool_input, ["TEAL"], sources)
    assert delivered in line
    assert st._is_human_backfill_answer(line) is False

    # State human-input detector and auto_answer operator-turn extractor both ignore it
    tur_entry = json.dumps({
        "type": "user",
        "timestamp": "2026-12-26T10:00:00.000Z",
        "toolUseResult": {"questions": [{"question": "Colour?"}], "answers": {"Colour?": delivered}},
        "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "tu-1", "content": f'The user answered: "Colour?"="{delivered}"'}]},
    })
    assert st._human_entry_epoch(tur_entry) is None
    assert aa._answers_in_result(f'The user answered: "Colour?"="{delivered}".') == []

    # WARNING 3: ASCII quotes inside reason must not break legacy tool_result parsing (no toolUseResult)
    qr._write_json(qr.answer_file(ans_dir, "cid-quote", "Q1"), {
        "valasz": "TEAL",
        "by": "auto-answer",
        "reason": 'decided; rationale: he said "yes". Tests pass',
    })
    q_sources = qr.collect_sources(ans_dir, "cid-quote", 1)
    q_delivered = qr.answer_output(tool_input, ["TEAL"], q_sources)["hookSpecificOutput"]["updatedInput"]["answers"]["Colour?"]
    assert '"' not in q_delivered
    legacy_entry = json.dumps({
        "type": "user",
        "timestamp": "2026-12-26T10:01:00.000Z",
        "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "tu-2", "content": f'The user answered: "Colour?"="{q_delivered}".'}]},
    })
    assert st._human_entry_epoch(legacy_entry) is None
    assert aa._answers_in_result(f'The user answered: "Colour?"="{q_delivered}".') == []

    # CRITICAL 1: pulled-in [fleet] auto-answer backfill line (plain or <pasted_content>-wrapped,
    # and even containing '— continue with' inside the rationale) must never count as an operator turn
    tricky_line = rb.answer_line(
        tool_input,
        ["TEAL"],
        ["auto-answer — decided; rationale: rebase — continue with the tests"],
    )
    assert st._is_human_backfill_answer(tricky_line) is False
    wrapped_auto = f"<pasted_content>{tricky_line}</pasted_content>"
    wrapped_with_below = f"<pasted_content>{tricky_line}</pasted_content>\nActually use NAVY"
    human_line = rb.answer_line(tool_input, ["CORAL"], [None])
    transcript = tmp_path / "session.jsonl"
    transcript.write_text("\n".join([
        json.dumps({"type": "user", "timestamp": "2026-12-26T10:02:00.000Z", "message": {"role": "user", "content": line}}),
        json.dumps({"type": "user", "timestamp": "2026-12-26T10:02:10.000Z", "message": {"role": "user", "content": wrapped_auto}}),
        json.dumps({"type": "user", "timestamp": "2026-12-26T10:02:20.000Z", "message": {"role": "user", "content": wrapped_with_below}}),
        json.dumps({"type": "user", "timestamp": "2026-12-26T10:03:00.000Z", "message": {"role": "user", "content": human_line}}),
    ]) + "\n", encoding="utf-8")
    turns = [t for t, _ in aa.operator_turns_dated(transcript, before=9999999999.0)]
    assert turns == ["Actually use NAVY", "CORAL"]


def test_b287_identical_reask_after_hook_deny_reuses_channel_answer_without_second_handover(tmp_path, monkeypatch):
    """B-287: replay ONLY when the transcript positively proves a PreToolUse hook denied the
    previous call; never replay when the transcript is missing/empty/evicted, when the prior
    call succeeded, when the error was not a PreToolUse hook denial, when header/descriptions
    differ, or when the cache file cannot be unlinked (0600 perms, single-consumer)."""
    transcript = tmp_path / "sess.jsonl"
    handovers = []

    def fake_run(cmd, payload):
        handovers.append(json.loads(payload))
        return 0

    def on_sleep(seen, clock):
        answer(tmp_path, handovers[-1], "Q1", "Option B")

    inp1 = {**hook_input(), "tool_use_id": "tu-deny-1", "transcript_path": str(transcript)}
    out1, _, _ = run_relay(tmp_path, config(), run=fake_run, on_sleep=on_sleep, inp=inp1)
    assert len(handovers) == 1
    assert out1["hookSpecificOutput"]["updatedInput"]["answers"] == {SECRET: "Option B"}

    # Cache file must be written with mode 0600 (private).
    recent_files = list((tmp_path / "recent").glob("*.json"))
    assert len(recent_files) == 1
    assert (recent_files[0].stat().st_mode & 0o777) == 0o600

    # Without a tool_result in the transcript (missing/empty/evicted), MUST NOT replay.
    inp_no_res = {**hook_input(), "tool_use_id": "tu-nores-1", "transcript_path": str(transcript)}
    out_no_res, _, _ = run_relay(tmp_path, config(), run=fake_run, on_sleep=on_sleep, inp=inp_no_res)
    assert len(handovers) == 2, "missing tool_result must trigger a normal second hand-over"
    assert out_no_res["hookSpecificOutput"]["updatedInput"]["answers"] == {SECRET: "Option B"}

    # Non-hook error (e.g. user refusal) must NOT replay.
    transcript.write_text(json.dumps({
        "type": "user",
        "message": {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": "tu-nores-1", "is_error": True,
             "content": "The user doesn't want to proceed with this tool use."},
        ]},
    }) + "\n", encoding="utf-8")
    inp_nonhook = {**hook_input(), "tool_use_id": "tu-nonhook-2", "transcript_path": str(transcript)}
    run_relay(tmp_path, config(), run=fake_run, on_sleep=on_sleep, inp=inp_nonhook)
    assert len(handovers) == 3, "non-hook error must trigger a normal hand-over"

    # Simulate another PreToolUse hook denying tu-nonhook-2 in the transcript.
    with transcript.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({
            "type": "user",
            "message": {"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": "tu-nonhook-2", "is_error": True,
                 "content": "PreToolUse:AskUserQuestion hook error: search kb first"},
            ]},
        }) + "\n")

    # Different header or option description produces a different key and must NOT replay.
    other_header = copy.deepcopy(hook_input())
    other_header["tool_input"]["questions"][0]["header"] = "Different decision"
    assert qr._reask_key(other_header["tool_input"]) != qr._reask_key(hook_input()["tool_input"])
    other_desc = copy.deepcopy(hook_input())
    other_desc["tool_input"]["questions"][0]["options"][0]["description"] = "Different consequence"
    assert qr._reask_key(other_desc["tool_input"]) != qr._reask_key(hook_input()["tool_input"])

    # Identical re-ask reuses the stored answer without a second hand-over.
    inp2 = {**hook_input(), "tool_use_id": "tu-reask-3", "transcript_path": str(transcript)}
    out2, _, _ = run_relay(tmp_path, config(), run=fake_run, on_sleep=on_sleep, inp=inp2)
    assert len(handovers) == 3, "re-ask after PreToolUse hook deny must not hand over again"
    assert out2["hookSpecificOutput"]["updatedInput"]["answers"] == {SECRET: "Option B"}
    # Cache was consumed: a second call cannot replay the same entry again.
    assert list((tmp_path / "recent").glob("*.json")) == []

    # Failed unlink must NOT replay the answer.
    qr._save_recent_answer("sess-1", qr._reask_key(hook_input()["tool_input"]), "tu-nonhook-2",
                           ["Option B"], [None], tmp_path, time.time())
    orig_unlink = Path.unlink

    def fail_unlink(self, *a, **k):
        if self.parent.name == "recent":
            raise PermissionError("cannot unlink")
        return orig_unlink(self, *a, **k)

    monkeypatch.setattr(Path, "unlink", fail_unlink)
    assert qr._take_recent_answer("sess-1", qr._reask_key(hook_input()["tool_input"]),
                                   str(transcript), tmp_path, time.time()) is None
    monkeypatch.setattr(Path, "unlink", orig_unlink)

    # Negative control: when the transcript shows the previous call SUCCEEDED (is_error=False),
    # a later identical question is handed over normally.
    inp3 = {**hook_input(), "tool_use_id": "tu-ok-4", "transcript_path": str(transcript)}
    out3, _, _ = run_relay(tmp_path, config(), run=fake_run, on_sleep=on_sleep, inp=inp3)
    assert len(handovers) == 4
    assert out3["hookSpecificOutput"]["updatedInput"]["answers"] == {SECRET: "Option B"}
    with transcript.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({
            "type": "user",
            "message": {"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": "tu-ok-4", "is_error": False,
                 "content": "answered ok"},
            ]},
        }) + "\n")
    inp4 = {**hook_input(), "tool_use_id": "tu-later-5", "transcript_path": str(transcript)}
    out4, _, _ = run_relay(tmp_path, config(), run=fake_run, on_sleep=on_sleep, inp=inp4)
    assert len(handovers) == 5, "a normal follow-up after a succeeded call must still hand over"
    assert out4["hookSpecificOutput"]["updatedInput"]["answers"] == {SECRET: "Option B"}


