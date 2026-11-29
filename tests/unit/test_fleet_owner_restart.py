"""owner-restart-wake: snapshot, busy refusal, one restore, wake at the idle prompt, report."""

from __future__ import annotations

import json
import types

import pytest

from set_orch.fleet import owner_restart as orr

PROJECTS = [{"name": "alpha", "path": "/w/alpha"}, {"name": "alpha-sub", "path": "/w/alpha/sub"}]


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


def _row(label, sid, pid, status="idle", project="alpha"):
    return {"label": label, "pid": pid, "cwd": f"/w/{project}", "project": project,
            "session_id": sid, "status": status, "restorable": True, "reason": None}


# ── snapshot ──────────────────────────────────────────────────────────────────────────────

def test_a_cleared_session_is_snapshotted_as_its_current_conversation():
    """AC-1: the owner says it resumed A; the native record says the conversation is now B."""
    agents = [{"label": "a1", "pid": 11, "cwd": "/w/alpha", "resumed_session": "A"}]
    rows = orr.snapshot(agents, {11: {"sessionId": "B", "status": "idle"}}, PROJECTS)
    assert rows[0]["session_id"] == "B" and rows[0]["restorable"]


def test_without_a_record_the_resumed_session_is_the_fallback():
    agents = [{"label": "a1", "pid": 11, "cwd": "/w/alpha", "resumed_session": "A"}]
    assert orr.snapshot(agents, {}, PROJECTS)[0]["session_id"] == "A"


def test_an_agent_with_no_known_session_is_listed_not_restorable():
    """AC-2"""
    rows = orr.snapshot([{"label": "x", "pid": 12, "cwd": "/w/alpha"}], {}, PROJECTS)
    assert rows[0]["restorable"] is False and "no session id" in rows[0]["reason"]


def test_a_directory_outside_every_project_is_not_restorable():
    rows = orr.snapshot([{"label": "x", "pid": 12, "cwd": "/elsewhere"}],
                        {12: {"sessionId": "S"}}, PROJECTS)
    assert rows[0]["restorable"] is False and "no registered project" in rows[0]["reason"]


def test_the_longest_project_path_wins():
    assert orr.project_for("/w/alpha/sub/x", PROJECTS) == "alpha-sub"
    assert orr.project_for("/w/alphabet", PROJECTS) is None


# ── busy refusal ──────────────────────────────────────────────────────────────────────────

def test_busy_lists_sessions_off_their_prompt_and_unknown_counts_as_busy():
    rows = [_row("a", "A", 1, "idle"), _row("b", "B", 2, "shell"), _row("c", "C", 3, "busy"),
            _row("d", "D", 4, None)]
    assert [r["label"] for r in orr.busy(rows)] == ["c", "d"]


def test_the_caller_does_not_block_its_own_restart():
    """AC-10"""
    rows = [_row("me", "M", 77, "busy"), _row("b", "B", 2, "idle")]
    assert orr.busy(rows, caller_pid=77) == []
    assert orr.caller_pid({"CLAUDE_PID": "77"}) == 77 and orr.caller_pid({}) is None


class FakeOwner:
    def __init__(self, agents):
        self.agents = agents

    def list_agents(self):
        return self.agents


def _plan_env(monkeypatch, statuses, *, launched):
    agents = [{"label": f"s{i}", "pid": 100 + i, "cwd": "/w/alpha"} for i in range(len(statuses))]
    records = {100 + i: {"sessionId": f"S{i}", "status": st} for i, st in enumerate(statuses)}
    import set_orch.fleet.owner_client as oc
    monkeypatch.setattr(oc, "OwnerClient", lambda: FakeOwner(agents))
    monkeypatch.setattr(orr.discovery, "_load_session_records", lambda d: records)
    monkeypatch.setattr(orr.project_registry, "load_projects", lambda: PROJECTS)
    monkeypatch.setattr(orr.shutil, "which", lambda name: "/usr/bin/" + name)
    monkeypatch.delenv("CLAUDE_PID", raising=False)

    def fake_run(cmd, **kw):
        launched.append(cmd)
        return types.SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(orr.subprocess, "run", fake_run)


def test_a_busy_session_refuses_the_restart(monkeypatch, tmp_path, capsys):
    """AC-3: non-zero, the busy one named, nothing launched."""
    launched = []
    _plan_env(monkeypatch, ["idle", "busy"], launched=launched)
    monkeypatch.setattr(orr, "STATE_DIR", tmp_path)
    assert orr.main([]) == 4
    assert launched == [] and "s1" in capsys.readouterr().err
    assert list(tmp_path.iterdir()) == []


def test_force_proceeds_past_a_busy_session(monkeypatch, tmp_path):
    launched = []
    _plan_env(monkeypatch, ["busy"], launched=launched)
    monkeypatch.setattr(orr, "STATE_DIR", tmp_path)
    assert orr.main(["--force"]) == 0 and len(launched) == 1


def test_a_dry_run_changes_nothing(monkeypatch, tmp_path):
    """AC-4"""
    launched = []
    _plan_env(monkeypatch, ["idle"], launched=launched)
    monkeypatch.setattr(orr, "STATE_DIR", tmp_path)
    assert orr.main(["--dry-run"]) == 0
    assert launched == [] and list(tmp_path.iterdir()) == []


def test_the_run_is_handed_to_a_unit_outside_the_caller(monkeypatch, tmp_path):
    """AC-5: the remaining steps run in a transient user unit, from a durable snapshot."""
    launched = []
    _plan_env(monkeypatch, ["idle", "idle"], launched=launched)
    monkeypatch.setattr(orr, "STATE_DIR", tmp_path)
    assert orr.main([]) == 0
    (cmd,) = launched
    assert cmd[:3] == ["systemd-run", "--user", "--unit"] and cmd[-2] == "_run"
    snap = json.loads(open(cmd[-1]).read())
    assert [r["session_id"] for r in snap["rows"]] == ["S0", "S1"]


# ── the run phase ─────────────────────────────────────────────────────────────────────────

def _run(rows, *, restore_answer, records_seq, clock=None, typed=None, restart_ok=True):
    clock = clock or Clock()
    typed = [] if typed is None else typed
    sent = []
    seq = list(records_seq)

    def restore(project, keys):
        sent.append((project, list(keys)))
        return restore_answer(project, keys)

    def read_records():
        return seq.pop(0) if len(seq) > 1 else seq[0]

    report = orr.run_phase(rows, restart=lambda: restart_ok, healthy=lambda: True, restore=restore,
                           read_records=read_records, type_line=lambda l, s: typed.append((l, s)),
                           pid_alive=lambda p: False, bounds=(10, 10, 30), clock=clock,
                           sleep=clock.sleep)
    return report, sent, typed


def _started(project, keys):
    return 200, {"started": [{"key": k, "session_id": k, "pid": 500 + i, "label_used": f"L{k}"}
                             for i, k in enumerate(keys)], "skipped": [], "failed": []}


def test_only_the_snapshot_keys_are_restored_once_per_project():
    """AC-6"""
    rows = [_row("a", "A", 1), _row("b", "B", 2), _row("c", "C", 3, project="beta")]
    _report, sent, _typed = _run(rows, restore_answer=_started,
                                 records_seq=[{500: {"status": "idle"}, 501: {"status": "idle"}}])
    assert sorted(sent) == [("alpha", ["A", "B"]), ("beta", ["C"])]


def test_a_restored_session_at_an_idle_prompt_is_woken_once():
    """AC-7: one line, into the label the restore used, outcome woken."""
    rows = [_row("a", "A", 1)]
    report, _sent, typed = _run(rows, restore_answer=_started,
                                records_seq=[{500: {"status": "busy"}}, {500: {"status": "idle"}}])
    assert typed == [("LA", orr.WAKE_LINE)]
    assert report["sessions"][0]["outcome"] == orr.WOKEN and report["partial"] is False


def test_a_session_that_never_goes_idle_is_left_alone():
    """AC-8"""
    rows = [_row("a", "A", 1)]
    report, _sent, typed = _run(rows, restore_answer=_started, records_seq=[{500: {"status": "busy"}}])
    assert typed == [] and report["sessions"][0]["outcome"] == orr.NOT_IDLE


def test_a_partial_restart_reads_as_partial():
    """AC-9: one woken, one skipped by the restore with its reason."""
    rows = [_row("a", "A", 1), _row("b", "B", 2)]

    def answer(project, keys):
        return 200, {"started": [{"key": "A", "session_id": "A", "pid": 500, "label_used": "LA"}],
                     "skipped": [{"key": "B", "session_id": "B", "reason": "bound to a live process"}],
                     "failed": []}

    report, _sent, _typed = _run(rows, restore_answer=answer, records_seq=[{500: {"status": "idle"}}])
    by = {s["label"]: s for s in report["sessions"]}
    assert by["a"]["outcome"] == orr.WOKEN
    assert by["b"]["outcome"] == orr.NOT_STARTED and "live process" in by["b"]["reason"]
    assert report["partial"] is True


def test_an_unreachable_restore_marks_every_key_not_started():
    rows = [_row("a", "A", 1)]
    report, _s, typed = _run(rows, restore_answer=lambda p, k: (0, {"detail": "unreachable"}),
                             records_seq=[{}])
    assert typed == [] and report["sessions"][0]["outcome"] == orr.NOT_STARTED
    assert "HTTP 0" in report["sessions"][0]["reason"]


def test_a_failed_owner_restart_restores_nothing():
    rows = [_row("a", "A", 1)]
    report, sent, typed = _run(rows, restore_answer=_started, records_seq=[{}], restart_ok=False)
    assert sent == [] and typed == [] and report["partial"] and report["error"]


def test_the_report_is_durable_and_status_reads_it(tmp_path, monkeypatch, capsys):
    report = {"sessions": [{"label": "a", "outcome": orr.WOKEN}], "partial": False}
    orr.write_report(report, "20261129-1200", state_dir=tmp_path)
    assert orr.latest_report(tmp_path) == report
    monkeypatch.setattr(orr, "STATE_DIR", tmp_path)
    assert orr.main(["--status"]) == 0 and "woken" in capsys.readouterr().out
