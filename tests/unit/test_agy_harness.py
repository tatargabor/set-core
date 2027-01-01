"""Unit tests for the first-class Antigravity CLI (`agy`) harness."""

from __future__ import annotations

import asyncio
import importlib.machinery
import importlib.util
import json
import os
import sqlite3
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "lib"))

from set_orch.fleet import discovery, mandate, mandate_delivery, ownerd, purpose, state  # noqa: E402
from set_orch.fleet.ownerd import FEATURES, OwnerDaemon  # noqa: E402
from set_orch.providers import (  # noqa: E402
    HARNESS_AGY, HARNESS_CLAUDE, ConfigError, catalogue, config as prov_config, resolve,
)


def _load_script(name: str, rel_path: str):
    path = ROOT / rel_path
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(name, loader)
    assert spec is not None
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def _write_providers_file(tmp_path: Path, data: dict) -> Path:
    cfg_dir = tmp_path / "set-core"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    path = cfg_dir / "providers.json"
    path.write_text(json.dumps(data))
    os.chmod(path, 0o600)
    return path


def _sample_config_dict() -> dict:
    return {
        "version": 1,
        "default": {"provider": "anthropic", "model": "opus"},
        "providers": {
            "anthropic": {
                "models": ["opus", "sonnet"],
                "requires_credential": False,
                "credential": None,
                "default_model": "opus",
                "env": {},
                "args": [],
            },
            "glm": {
                "models": ["glm-5.3-flash"],
                "requires_credential": True,
                "credential": {"token": "secret-token-123456", "base_url": "https://api.z.ai/api/anthropic"},
                "default_model": "glm-5.3-flash",
                "env": {"CLAUDE_CODE_MAX_CONTEXT_TOKENS": "900000"},
                "args": ["--autocompact", "700k"],
            },
            "agy": {
                "harness": "agy",
                "models": ["gemini-4-neon-high", "claude-opus-5-5-high"],
                "requires_credential": False,
                "credential": None,
                "default_model": "gemini-4-neon-high",
                "env": {},
                "args": [],
            },
        },
        "projects": {},
    }


# --------------------------------------------------------------------------- #
# 1. Provider config & resolver
# --------------------------------------------------------------------------- #


def test_harness_defaults_to_claude_and_accepts_agy(tmp_path: Path):
    path = _write_providers_file(tmp_path, _sample_config_dict())
    cfg = prov_config.load(path)
    assert cfg.providers["anthropic"].harness == HARNESS_CLAUDE
    assert cfg.providers["agy"].harness == HARNESS_AGY
    assert cfg.providers["agy"].is_usable()


def test_unknown_harness_is_refused(tmp_path: Path):
    data = _sample_config_dict()
    data["providers"]["agy"]["harness"] = "mystery-cli"
    path = _write_providers_file(tmp_path, data)
    with pytest.raises(ConfigError, match="harness.*mystery-cli"):
        prov_config.load(path)


def test_model_aliases_refused_on_agy_harness(tmp_path: Path):
    data = _sample_config_dict()
    data["providers"]["agy"]["model_aliases"] = {"sonnet": "gemini-4-neon-high"}
    path = _write_providers_file(tmp_path, data)
    with pytest.raises(ConfigError, match="model_aliases"):
        prov_config.load(path)


def test_resolve_agy_carries_harness_and_omits_claude_settings(tmp_path: Path):
    path = _write_providers_file(tmp_path, _sample_config_dict())
    cfg = prov_config.load(path)
    plan = resolve(provider="agy", model="claude-opus-5-5-high", config=cfg)

    assert plan.harness == HARNESS_AGY
    assert plan.binary == "agy"
    assert plan.default_argv == ("agy", "--dangerously-skip-permissions")
    assert plan.resume_argv("conv-123") == ("agy", "--dangerously-skip-permissions", "--resume", "conv-123")
    assert "--settings" not in plan.args
    assert plan.launch_args(["agy", "--dangerously-skip-permissions"]) == ("--model", "claude-opus-5-5-high")
    assert "CLAUDE_CODE_MAX_CONTEXT_TOKENS" in plan.unset
    assert "CLAUDE_CODE_SUBAGENT_MODEL" in plan.unset
    assert "ANTHROPIC_BASE_URL" in plan.unset
    assert "agy CLI's own login" in plan.describe()


def test_catalogue_includes_harness(tmp_path: Path):
    path = _write_providers_file(tmp_path, _sample_config_dict())
    cfg = prov_config.load(path)
    cat = catalogue(cfg)
    by_name = {entry["name"]: entry for entry in cat["providers"]}
    assert by_name["anthropic"]["harness"] == "claude"
    assert by_name["agy"]["harness"] == "agy"


# --------------------------------------------------------------------------- #
# 2. bin/set-agy launcher
# --------------------------------------------------------------------------- #


def test_set_agy_print_env(tmp_path: Path, monkeypatch, capsys):
    _write_providers_file(tmp_path, _sample_config_dict())
    monkeypatch.setenv("SET_CONFIG_DIR", str(tmp_path / "set-core"))
    mod = _load_script("set_agy_mod", "bin/set-agy")

    rc = mod.main(["--print-env", "--model", "claude-opus-5-5-high"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "# harness: agy (agy)" in out
    assert "claude-opus-5-5-high" in out


def test_set_agy_check_reports_missing_binary(tmp_path: Path, monkeypatch, capsys):
    _write_providers_file(tmp_path, _sample_config_dict())
    monkeypatch.setenv("SET_CONFIG_DIR", str(tmp_path / "set-core"))
    monkeypatch.setenv("PATH", str(tmp_path / "empty-bin"))
    mod = _load_script("set_agy_mod_missing", "bin/set-agy")

    with pytest.raises(SystemExit) as exc:
        mod.main(["--check"])
    assert exc.value.code == 1
    err = capsys.readouterr().err
    assert "not executable" in err


def test_set_agy_check_succeeds_on_valid_probe(tmp_path: Path, monkeypatch, capsys):
    _write_providers_file(tmp_path, _sample_config_dict())
    monkeypatch.setenv("SET_CONFIG_DIR", str(tmp_path / "set-core"))
    fake_bin_dir = tmp_path / "bin"
    fake_bin_dir.mkdir()
    fake_agy = fake_bin_dir / "agy"
    fake_agy.write_text('#!/bin/sh\necho \'{"status":"SUCCESS","response":"OK"}\'\n')
    os.chmod(fake_agy, 0o755)
    monkeypatch.setenv("PATH", f"{fake_bin_dir}:{os.environ.get('PATH', '')}")
    mod = _load_script("set_agy_mod_ok", "bin/set-agy")

    rc = mod.main(["--check", "--model=gemini-4-neon-high"])
    assert rc == 0
    err = capsys.readouterr().err
    assert "OK — the path is live" in err


def test_set_agy_execs_agy_binary(tmp_path: Path, monkeypatch):
    _write_providers_file(tmp_path, _sample_config_dict())
    monkeypatch.setenv("SET_CONFIG_DIR", str(tmp_path / "set-core"))
    mod = _load_script("set_agy_mod_exec", "bin/set-agy")

    called = {}

    def fake_execvpe(binary, argv, env):
        called["binary"] = binary
        called["argv"] = argv
        called["env"] = env

    monkeypatch.setattr(os, "execvpe", fake_execvpe)
    rc = mod.main(["--model", "claude-opus-5-5-high", "-p", "hi"])
    assert rc == 0
    assert called["binary"] == "agy"
    assert called["argv"] == ["agy", "--model", "claude-opus-5-5-high", "-p", "hi"]


# --------------------------------------------------------------------------- #
# 3. Fleet owner launch, recovery & API guard
# --------------------------------------------------------------------------- #


def test_ownerd_advertises_harness_selection_and_starts_agy(tmp_path: Path, monkeypatch):
    assert "harness-selection" in FEATURES
    _write_providers_file(tmp_path, _sample_config_dict())
    monkeypatch.setenv("SET_CONFIG_DIR", str(tmp_path / "set-core"))
    monkeypatch.setattr(ownerd.lean_start, "plan", lambda _p: (["--settings", '{"enabledPlugins":{"x":false}}'], 1, 0))
    monkeypatch.setattr(ownerd.provider_record, "record", lambda *a, **kw: None)

    captured = {}

    class _FakeOwner:
        def start(self, argv, **kwargs):
            captured["argv"] = list(argv)
            captured["kwargs"] = kwargs
            return SimpleNamespace(
                label=kwargs["label"], unit="set-agent-test.scope", pid=4242,
                cwd=kwargs["cwd"], master_fd=-1, population="started-here",
                resumed_session=None, requested_by=kwargs.get("requested_by"),
            )

    daemon = OwnerDaemon.__new__(OwnerDaemon)
    daemon.owner = _FakeOwner()
    daemon._attach_drain = lambda _a: None

    payload = asyncio.run(daemon._do_start({
        "label": "agy-1",
        "cwd": str(tmp_path),
        "provider": "agy",
        "model": "gemini-4-neon-high",
        "mandate_id": "m-1",
        "mandate_kind": "desk",
    }))

    assert captured["argv"][:2] == ["agy", "--dangerously-skip-permissions"]
    assert "--model" in captured["argv"] and "gemini-4-neon-high" in captured["argv"]
    assert "--settings" not in captured["argv"]
    assert "-i" in captured["argv"]
    assert captured["kwargs"]["env"][mandate.ENV_MANDATE] == "m-1"
    assert payload["harness"] == "agy"


def test_ownerd_recovers_agy_with_agy_resume_argv(tmp_path: Path, monkeypatch):
    _write_providers_file(tmp_path, _sample_config_dict())
    monkeypatch.setenv("SET_CONFIG_DIR", str(tmp_path / "set-core"))
    monkeypatch.setattr(
        ownerd.provider_record, "get",
        lambda _u: {"provider": "agy", "model": "claude-opus-5-5-high", "project": "demo"},
    )
    monkeypatch.setattr(ownerd.lean_start, "plan", lambda _p: (["--settings", '{"enabledPlugins":{"x":false}}'], 1, 0))

    captured = {}

    def fake_recover(_owner, **kwargs):
        captured.update(kwargs)
        return SimpleNamespace(
            label="agy-1", unit=kwargs["unit"], pid=5151, cwd=kwargs["cwd"],
            master_fd=-1, population="started-here", resumed_session=kwargs["session_id"],
            requested_by=None,
        )

    monkeypatch.setattr(ownerd, "recover", fake_recover)
    daemon = OwnerDaemon.__new__(OwnerDaemon)
    daemon.owner = MagicMock()
    daemon._attach_drain = lambda _a: None

    asyncio.run(daemon._do_recover({
        "unit": "set-agent-agy-1.scope",
        "session_id": "conv-abc",
        "cwd": str(tmp_path),
        "label": "agy-1",
    }))

    assert captured["resume_argv"] == [
        "agy", "--dangerously-skip-permissions", "--resume", "conv-abc",
        "--model", "claude-opus-5-5-high",
    ]


def test_fleet_api_refuses_agy_start_when_owner_lacks_harness_selection(tmp_path: Path, monkeypatch):
    from fastapi import HTTPException
    from set_orch.api import fleet as fleet_api

    _write_providers_file(tmp_path, _sample_config_dict())
    monkeypatch.setenv("SET_CONFIG_DIR", str(tmp_path / "set-core"))
    monkeypatch.setattr(fleet_api, "_start_location_verdict", lambda _c: (True, "ok"))
    monkeypatch.setattr(fleet_api, "_safe_registry", lambda: [])
    monkeypatch.setattr(fleet_api, "_project_for", lambda _c: None)
    monkeypatch.setattr(fleet_api, "_owner_carries_mandates", lambda: True)
    monkeypatch.setattr(fleet_api, "_owner_supports_harness", lambda: False)

    body = fleet_api.StartAgentBody(label="agy-test", cwd=str(tmp_path), provider="agy")
    with pytest.raises(HTTPException) as exc:
        fleet_api.fleet_start_agent(body)
    assert exc.value.status_code == 503
    assert "set-fleet-owner-restart" in exc.value.detail
    assert "agy" in exc.value.detail


# --------------------------------------------------------------------------- #
# 4. Discovery, purpose, session hook & transcript state
# --------------------------------------------------------------------------- #


def _make_fake_proc(tmp_path: Path, entries: dict[int, tuple[str, list[str], Path]]) -> str:
    proc = tmp_path / "proc"
    proc.mkdir()
    for pid, (comm, argv, cwd) in entries.items():
        pdir = proc / str(pid)
        pdir.mkdir()
        (pdir / "comm").write_text(comm + "\n")
        (pdir / "cmdline").write_bytes(b"\0".join(a.encode() for a in argv) + b"\0")
        os.symlink(str(cwd), str(pdir / "cwd"))
    return str(proc)


def test_discovery_finds_interactive_agy_and_skips_subcommands_and_oneshot(tmp_path: Path, monkeypatch):
    work = tmp_path / "work"
    work.mkdir()
    proc_root = _make_fake_proc(tmp_path, {
        101: ("agy", ["/usr/local/bin/agy", "--dangerously-skip-permissions", "--model", "gemini-4-neon-high"], work),
        102: ("agy", ["agy", "models"], work),
        103: ("agy", ["agy", "-p", "quick check"], work),
        104: ("claude", ["claude", "--dangerously-skip-permissions"], work),
        105: ("agy", ["agy", "--model", "gemini-4-neon-high", "--input-format", "stream-json", "--output-format", "stream-json"], work),
        106: ("agy", ["agy", "-p=quick"], work),
    })

    agy_records = tmp_path / "agy-sessions"
    agy_records.mkdir()
    transcript = tmp_path / "transcript.jsonl"
    transcript.write_text('{"type":"PLANNER_RESPONSE","status":"DONE","content":"Ready."}\n')
    (agy_records / "101.json").write_text(json.dumps({
        "pid": 101,
        "sessionId": "conv-101",
        "transcriptPath": str(transcript),
        "harness": "agy",
        "status": "idle",
    }))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    # Place agy-sessions under XDG_DATA_HOME/set-core/agy-sessions
    real_agy_dir = tmp_path / "set-core" / "agy-sessions"
    real_agy_dir.mkdir(parents=True)
    (real_agy_dir / "101.json").write_text((agy_records / "101.json").read_text())

    # Point SESSION_RECORD_DIR so _load_session_records picks up the extra agy dir too
    monkeypatch.setattr(discovery, "SESSION_RECORD_DIR", tmp_path / "claude-sessions")

    agents = discovery.discover_agents(
        proc_root=proc_root,
        record_dir=discovery.SESSION_RECORD_DIR,
        log_root=tmp_path / "no-logs",
    )
    by_pid = {a.pid: a for a in agents}
    assert set(by_pid) == {101, 104}
    assert by_pid[101].harness == "agy"
    assert by_pid[101].session_id == "conv-101"
    assert by_pid[101].session_log == str(transcript)
    assert by_pid[104].harness == "claude"

    assert discovery.is_agent_comm("agy")
    assert discovery.is_agent_comm("claude")
    assert not discovery.is_agent_comm("bash")


def test_purpose_recognises_agy_as_agent():
    fake_table = SimpleNamespace(rows={77: SimpleNamespace(comm="agy")})
    alive, is_agent = purpose._pid_state(77, table=fake_table)
    assert (alive, is_agent) == (True, True)


def test_state_reads_agy_transcript(tmp_path: Path):
    log = tmp_path / "transcript.jsonl"
    entries = [
        {
            "step_index": 0,
            "source": "USER_EXPLICIT",
            "type": "USER_INPUT",
            "status": "DONE",
            "created_at": "2026-12-09T22:00:00Z",
            "content": "<USER_REQUEST>\nFix the tests\n</USER_REQUEST>\n<ADDITIONAL_METADATA>...</ADDITIONAL_METADATA>",
        },
        {
            "step_index": 1,
            "source": "MODEL",
            "type": "PLANNER_RESPONSE",
            "status": "DONE",
            "created_at": "2026-12-09T22:00:10Z",
            "content": "All green now.\nALL DONE: ready to review.",
        },
    ]
    log.write_text("\n".join(json.dumps(e) for e in entries) + "\n")

    st = state.read_state(str(log), now=1796853620.0)
    assert st.state == state.QUIET
    assert st.excerpt_from == "agent"
    assert "All green now." in (st.excerpt or "")
    assert st.handover == state.HANDOVER_ALL_DONE
    assert st.last_human_input_age == pytest.approx(20.0, abs=1.0)
    assert state.who_has_the_floor(str(log)) == state.FLOOR_PERSON
    assert state.resumed_since(str(log), "2026-12-09T22:00:05Z") == state.RESUMED

    # Now append an open ask_question tool call -> ASKING
    entries.append({
        "step_index": 2,
        "source": "MODEL",
        "type": "PLANNER_RESPONSE",
        "status": "WAITING",
        "created_at": "2026-12-09T22:00:15Z",
        "tool_calls": [{"name": "ask_question", "args": {}}],
    })
    log.write_text("\n".join(json.dumps(e) for e in entries) + "\n")
    st2 = state.read_state(str(log), now=1796853620.0)
    assert st2.state == state.ASKING
    assert st2.tool == "ask_question"
    assert state.who_has_the_floor(str(log)) == state.FLOOR_AGENT


    # Historical backgrounded GENERIC RUNNING step followed by a completed final reply
    # must NOT keep the session pinned in `working` (agy never appends a second DONE
    # line with the same step_index; measured live 2026-12-10).
    bg_log = tmp_path / "bg_transcript.jsonl"
    bg_entries = [
        {
            "step_index": 0,
            "source": "USER_EXPLICIT",
            "type": "USER_INPUT",
            "status": "DONE",
            "created_at": "2026-12-10T09:00:00Z",
            "content": "<USER_REQUEST>\nRun checks\n</USER_REQUEST>",
        },
        {
            "step_index": 1,
            "source": "MODEL",
            "type": "GENERIC",
            "status": "RUNNING",
            "created_at": "2026-12-10T09:00:05Z",
            "content": "Tool is running as a background task with task id: conv/task-1",
        },
        {
            "step_index": 2,
            "source": "SYSTEM",
            "type": "SYSTEM_MESSAGE",
            "status": "DONE",
            "created_at": "2026-12-10T09:00:15Z",
            "content": 'Task id "conv/task-1" finished with result: ok',
        },
        {
            "step_index": 3,
            "source": "MODEL",
            "type": "PLANNER_RESPONSE",
            "status": "DONE",
            "created_at": "2026-12-10T09:00:20Z",
            "content": "Done — checks passed.",
        },
    ]
    bg_log.write_text("\n".join(json.dumps(e) for e in bg_entries) + "\n")
    st_bg = state.read_state(
        str(bg_log),
        now=1796893230.0,
        record={"status": "idle", "statusUpdatedAt": 1796893220000},
    )
    assert st_bg.state == state.QUIET
    assert st_bg.attention == state.ATTENTION_INPUT
    assert st_bg.declaration_ignored is None


def test_set_hook_agy_session_writes_record_and_injects_mandate(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude-cfg"))
    monkeypatch.setenv("SET_AGY_HOOK_PID", "9001")
    monkeypatch.setenv("SET_FLEET_LABEL", "agy-worker-1")

    store = mandate.MandateStore(path=str(tmp_path / "mandates.json"))
    store.create(
        mandate_id="m-agy-1",
        kind="work",
        goal="Implement agy harness",
        project="set-core",
        cwd=str(tmp_path),
        label="agy-worker-1",
    )
    monkeypatch.setenv("SET_FLEET_MANDATE", "m-agy-1")
    monkeypatch.setattr(mandate, "default_store_path", lambda: str(tmp_path / "mandates.json"))

    mod = _load_script("set_hook_agy_session_mod", "bin/set-hook-agy-session")

    out = mod.handle({
        "hookEventName": "SessionStart",
        "conversationId": "conv-9001",
        "transcriptPath": str(tmp_path / "transcript.jsonl"),
        "cwd": str(tmp_path),
    })
    assert "injectSteps" in out
    msg = out["injectSteps"][0]["systemMessage"]["systemMessage"]
    assert "Implement agy harness" in msg

    rec_path = tmp_path / "set-core" / "agy-sessions" / "9001.json"
    rec = json.loads(rec_path.read_text())
    assert rec["pid"] == 9001
    assert rec["sessionId"] == "conv-9001"
    assert rec["harness"] == "agy"
    assert rec["status"] == "idle"
    assert rec["name"] == "agy-worker-1"

    # PreToolUse with ask_question marks waiting and returns explicit allow (never `{}`)
    out2 = mod.handle({
        "hookEventName": "PreToolUse",
        "conversationId": "conv-9001",
        "toolCall": {"name": "ask_question", "args": {}},
    })
    assert out2 == {"decision": "allow"}
    rec2 = json.loads(rec_path.read_text())
    assert rec2["status"] == "waiting"
    assert rec2["waitingFor"] == "ask_question"

    # Guard env prevents auto-answer / classifier `agy -p` calls from writing records or spawning relays
    monkeypatch.setenv("SET_AUTO_ANSWER_WORKER", "1")
    out3 = mod.handle({"hookEventName": "Stop", "conversationId": "conv-9001", "terminationReason": "NO_TOOL_CALL"})
    assert out3 == {}


# --------------------------------------------------------------------------- #
# 5. Conversation UI, Roster resumability, Continuation, Auto-Answer & Relay
# --------------------------------------------------------------------------- #


def test_discovery_indexes_agy_logs_for_roster_resumability(tmp_path: Path, monkeypatch):
    agy_root = tmp_path / "brain"
    sid = "11111111-2222-3333-4444-555555555555"
    logs_dir = agy_root / sid / ".system_generated" / "logs"
    logs_dir.mkdir(parents=True)
    compact = logs_dir / "transcript.jsonl"
    compact.write_text('{"type":"PLANNER_RESPONSE","status":"DONE","content":"ok"}\n')

    monkeypatch.setattr(discovery, "SESSION_LOG_ROOT", tmp_path / "claude-projects")
    monkeypatch.setattr(discovery, "AGY_LOG_ROOT", agy_root)

    idx = discovery.session_log_index()
    assert idx[sid] == str(compact)
    assert discovery._session_log_for(sid) == str(compact)


def test_conversation_reads_agy_transcript(tmp_path: Path):
    from set_orch.fleet import conversation

    log = tmp_path / "transcript.jsonl"
    entries = [
        {
            "step_index": 0,
            "source": "USER_EXPLICIT",
            "type": "USER_INPUT",
            "status": "DONE",
            "created_at": "2026-12-10T09:00:00Z",
            "content": "<USER_REQUEST>\nCheck the build\n</USER_REQUEST>\n<ADDITIONAL_METADATA>...</ADDITIONAL_METADATA>",
        },
        {
            "step_index": 1,
            "source": "MODEL",
            "type": "PLANNER_RESPONSE",
            "status": "DONE",
            "created_at": "2026-12-10T09:00:05Z",
            "thinking": "Inspecting Makefile",
            "tool_calls": [{"name": "read_file", "args": {}}],
        },
        {
            "step_index": 2,
            "source": "MODEL",
            "type": "GENERIC",
            "status": "DONE",
            "created_at": "2026-12-10T09:00:06Z",
            "content": "Makefile contents...",
        },
        {
            "step_index": 3,
            "source": "MODEL",
            "type": "PLANNER_RESPONSE",
            "status": "DONE",
            "created_at": "2026-12-10T09:00:10Z",
            "content": "Build is green.",
        },
    ]
    log.write_text("\n".join(json.dumps(e) for e in entries) + "\n")

    conv = conversation.read_conversation(str(log))
    assert conv["total_read"] == 4
    assert conv["turns"][0]["role"] == "user"
    assert conv["turns"][0]["text"] == "Check the build"
    assert conv["turns"][1]["role"] == "assistant"
    assert conv["turns"][1]["thinking"] == "Inspecting Makefile"
    assert conv["turns"][1]["tools"][0]["name"] == "read_file"
    assert conv["turns"][2]["results"] == 1
    assert conv["turns"][3]["role"] == "assistant"
    assert conv["turns"][3]["text"] == "Build is green."


def test_continuation_and_auto_answer_understand_agy_transcript(tmp_path: Path):
    from set_orch.fleet import auto_answer as aa
    from set_orch.fleet import continuation as ct

    agy_dir = tmp_path / "antigravity-cli" / "brain" / "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee" / ".system_generated" / "logs"
    agy_dir.mkdir(parents=True)
    log = agy_dir / "transcript.jsonl"
    entries = [
        {
            "step_index": 0,
            "source": "USER_EXPLICIT",
            "type": "USER_INPUT",
            "status": "DONE",
            "created_at": "2026-12-10T09:00:00Z",
            "content": "<USER_REQUEST>\nWire agy into relay\n</USER_REQUEST>",
        },
        {
            "step_index": 1,
            "source": "MODEL",
            "type": "PLANNER_RESPONSE",
            "status": "DONE",
            "created_at": "2026-12-10T09:00:20Z",
            "model": "claude-opus-5-5-high",
            "content": "Relay wiring complete and tests green.",
        },
    ]
    log.write_text("\n".join(json.dumps(e) for e in entries) + "\n")

    assert ct.opening_prompt(log) == "Wire agy into relay"
    assert ct.last_assistant_message(log) == "Relay wiring complete and tests green."
    assert ct.moved_on(entries, 1796893210.0) is True
    assert ct.moved_on(entries, 1796893230.0) is False

    assert aa.transcript_model(log) == "claude-opus-5-5-high"
    turns = aa.operator_turns_dated(log, before=1796893300.0)
    assert len(turns) == 1 and turns[0][0] == "Wire agy into relay"

    text, usage = aa.result_text(json.dumps({
        "status": "SUCCESS",
        "response": '{"answers": []}',
        "usage": {"input_tokens": 100, "cache_read_tokens": 50, "output_tokens": 20},
    }))
    assert text == '{"answers": []}'
    assert usage["input_tokens"] == 100
    assert usage["cache_read_input_tokens"] == 50

    # NDJSON stream-json output from `agy --input-format stream-json --output-format stream-json`
    ndjson = "\n".join([
        json.dumps({"event": "init", "conversation_id": "c1"}),
        json.dumps({"event": "step_update", "step_update": {"step_type": "agent_response", "text_delta": "ok"}}),
        json.dumps({
            "event": "result",
            "result": {
                "status": "SUCCESS",
                "response": '{"answers": [{"key": "Q1", "choice": "Keep going"}]}',
                "usage": {"input_tokens": 200, "cache_read_tokens": 75, "output_tokens": 30},
            },
        }),
    ])
    stream_text, stream_usage = aa.result_text(ndjson)
    assert stream_text == '{"answers": [{"key": "Q1", "choice": "Keep going"}]}'
    assert stream_usage["input_tokens"] == 200
    assert stream_usage["cache_read_input_tokens"] == 75

    argv = ["agy", "--model", "gemini-4-neon-high", "--input-format", "stream-json", "--output-format", "stream-json"]

    # Verify run_bounded frames the prompt as a stream-json user event on stdin
    seen_stdin = {}
    def _fake_popen(cmd, **kwargs):
        seen_stdin["raw"] = kwargs["stdin"].read()
        kwargs["stdout"].write(ndjson + "\n")
        proc = MagicMock()
        proc.pid = 999999
        proc.returncode = 0
        proc.wait.return_value = 0
        return proc

    out, reason = aa.run_bounded(argv, "Decide Q1", cwd=str(tmp_path), env={}, timeout=10, popen=_fake_popen)
    assert reason == "ok" and out is not None
    framed = json.loads(seen_stdin["raw"].strip())
    assert framed == {"event": "user", "message": {"content": "Decide Q1"}}


def test_relay_backfill_run_agy_stop_posts_and_types_answer(tmp_path: Path):
    from set_orch.fleet import question_relay as qr
    from set_orch.fleet import relay_backfill as rb
    from set_orch.fleet import wait_detect as wd

    log = tmp_path / "transcript.jsonl"
    log.write_text("\n".join([
        json.dumps({
            "step_index": 0, "source": "USER_EXPLICIT", "type": "USER_INPUT",
            "status": "DONE", "created_at": "2026-12-10T09:00:00Z",
            "content": "<USER_REQUEST>\nFinish the integration\n</USER_REQUEST>",
        }),
        json.dumps({
            "step_index": 1, "source": "MODEL", "type": "PLANNER_RESPONSE",
            "status": "DONE", "created_at": "2026-12-10T09:00:10Z",
            "content": "Part 1 is done and tested.",
        }),
    ]) + "\n")

    base = tmp_path / "relay"
    turn = wd.turn_key({"session_id": "conv-agy-stop-1", "last_assistant_message": "Part 1 is done and tested."})
    vpath = wd.verdict_path("conv-agy-stop-1", base)
    vpath.parent.mkdir(parents=True, exist_ok=True)
    vpath.write_text(json.dumps({"turn": turn, "verdict": "DONE", "at": 1796893215.0}), encoding="utf-8")
    posted = []

    def fake_run(cmd, env_input, *, env=None, **kw):
        envelope = json.loads(env_input)
        posted.append(envelope)
        q0 = envelope["questions"][0]
        ans_dir = Path(q0["valasz_tar"])
        ans_dir.mkdir(parents=True, exist_ok=True)
        cid = q0["id"]
        key = q0.get("key", "Q1")
        (ans_dir / f"{cid}__{key}.json").write_text(json.dumps({"valasz": "→ Keep going toward the original goal"}))
        return 0

    cfg = {
        qr.KEY_ENABLED: True,
        qr.KEY_TARGET: "command",
        qr.KEY_COMMAND: "/bin/true",
        qr.KEY_AUDIENCE: "DEV",
    }
    typed = []
    world = rb.World(
        get=lambda k, **kw: cfg.get(k),
        run=fake_run,
        base=base,
        project_name=lambda _cwd: "set-core",
        wall=lambda: 1796893220.0,
    )

    outcome = rb.run_agy_stop(
        {
            "kind": rb.KIND_AGY_STOP,
            "session_id": "conv-agy-stop-1",
            "cwd": str(tmp_path),
            "transcript": str(log),
            "armed": 1796893215.0,
            "label": "agy-worker-1",
            "turn": turn,
        },
        world,
        suggester=lambda _msg: ("Part 1 done.", ["Commit the changes"], "Finish integration"),
        label_live=lambda _l: True,
        type_line=lambda label, line: typed.append((label, line)),
        sleep=lambda _s: None,
    )
    assert outcome == "typed"
    assert len(posted) == 1
    assert "Part 1 done." in posted[0]["questions"][0]["question"]
    assert len(typed) == 1
    assert typed[0][0] == "agy-worker-1"
    assert "Re-read the goal" in typed[0][1]


# --------------------------------------------------------------------------- #
# 6. .claude ecosystem bridge & sac agent bus (agy_ecosystem.py)
# --------------------------------------------------------------------------- #


def test_agy_ecosystem_collects_claude_md_rules_and_sac_env(tmp_path: Path):
    from set_orch.fleet import agy_ecosystem as eco

    proj = tmp_path / "aiplus-demo"
    (proj / ".git").mkdir(parents=True)
    (proj / "CLAUDE.md").write_text("# Demo Project\nAlways run unit tests.\n")
    rules = proj / ".claude" / "rules"
    rules.mkdir(parents=True)
    (rules / "always.md").write_text("Keep responses short.\n")
    (rules / "scoped.md").write_text("---\npaths:\n  - docs/release/**\n---\nRelease checklist.\n")
    agents_dir = proj / ".claude" / "agents"
    agents_dir.mkdir(parents=True)
    (agents_dir / "code-reviewer.md").write_text("# Reviewer\n")
    (proj / ".claude" / "settings.json").write_text(json.dumps({
        "hooks": {
            "SessionStart": [{
                "hooks": [{
                    "type": "command",
                    "command": "SET_AGENT_NAME=aiplus-demo SET_AGENT_ROOM=wpc-board,set sac hook session-start",
                }]
            }]
        }
    }))

    ctx = eco.collect_claude_context(str(proj), home=tmp_path / "home")
    assert ctx is not None
    assert "Always run unit tests." in ctx
    assert "Keep responses short." in ctx
    assert "Release checklist." not in ctx  # path-scoped -> pointer only, not inlined
    assert ".claude/rules/scoped.md" in ctx
    assert "docs/release/**" in ctx
    assert "code-reviewer" in ctx

    bus = eco.sac_bus_env(proj)
    assert bus == {"SET_AGENT_NAME": "aiplus-demo", "SET_AGENT_ROOM": "wpc-board,set"}

    # Native AGENTS.md skips CLAUDE.md duplication
    (proj / "AGENTS.md").write_text("# Native rules\n")
    ctx2 = eco.collect_claude_context(str(proj), home=tmp_path / "home")
    assert ctx2 is not None
    assert "Always run unit tests." not in ctx2
    assert "Keep responses short." in ctx2

    # Heartbeat rate-limiter
    hb_dir = tmp_path / "hb"
    assert eco.should_send_heartbeat(hb_dir, 1234, now=1000.0) is True
    assert eco.should_send_heartbeat(hb_dir, 1234, now=1005.0) is False


def test_agy_ecosystem_indexes_project_skills_and_chunks_messages(tmp_path: Path):
    from set_orch.fleet import agy_ecosystem as eco

    proj = tmp_path / "demo-proj"
    (proj / ".git").mkdir(parents=True)
    (proj / "CLAUDE.md").write_text("# Demo\n" + ("word " * 800) + "\n")

    skills = proj / ".claude" / "skills"
    (skills / "auto-clear").mkdir(parents=True)
    (skills / "auto-clear" / "SKILL.md").write_text(
        "---\n"
        "name: auto-clear\n"
        "description: >\n"
        "  Arm or switch off the automatic clear cycle.\n"
        "  Second line folded cleanly.\n"
        "---\n\n# Body\n"
    )
    (skills / "set" / "kb").mkdir(parents=True)
    (skills / "set" / "kb" / "SKILL.md").write_text(
        "---\nname: set:kb\ndescription: Search the project knowledge base.\n---\n"
    )
    # Skipped directories: hidden and backup copies
    (skills / ".trash" / "old").mkdir(parents=True)
    (skills / ".trash" / "old" / "SKILL.md").write_text("---\nname: trashed\ndescription: ignore\n---\n")
    (skills / "dd.bak-2026-08-09").mkdir(parents=True)
    (skills / "dd.bak-2026-08-09" / "SKILL.md").write_text("---\nname: dd-bak\ndescription: ignore\n---\n")

    ctx = eco.collect_claude_context(str(proj), home=tmp_path / "home")
    assert ctx is not None
    assert "`auto-clear`" in ctx
    assert "Arm or switch off the automatic clear cycle. Second line folded cleanly." in ctx
    assert "`set:kb`" in ctx
    assert "Search the project knowledge base." in ctx
    assert "trashed" not in ctx
    assert "dd-bak" not in ctx

    # Chunking keeps every step under the cap and retains the skills section intact
    msgs = eco.collect_claude_messages(str(proj), home=tmp_path / "home", max_chars=2500)
    assert len(msgs) >= 2
    assert any("`set:kb`" in m for m in msgs)
    assert any("`auto-clear`" in m for m in msgs)


def test_validate_global_skills_json_flags_non_absolute_paths(tmp_path: Path):
    from set_orch.fleet import agy_ecosystem as eco

    home = tmp_path / "home"
    cfg_dir = home / ".gemini" / "config"
    cfg_dir.mkdir(parents=True)
    real_skills = home / ".claude" / "skills"
    real_skills.mkdir(parents=True)

    (cfg_dir / "skills.json").write_text(json.dumps({
        "entries": [
            {"path": "~/.claude/skills"},
            {"path": ".claude/skills"},
            {"path": str(real_skills)},
            {"path": str(home / "does-not-exist")},
        ]
    }))

    issues = eco.validate_global_skills_json(home=home)
    assert len(issues) == 3
    assert any("~/.claude/skills" in i and "not absolute" in i for i in issues)
    assert any(".claude/skills" in i and "not absolute" in i for i in issues)
    assert any("does-not-exist" in i and "does not exist" in i for i in issues)

    (cfg_dir / "skills.json").write_text(json.dumps({
        "entries": [{"path": str(real_skills)}]
    }))
    assert eco.validate_global_skills_json(home=home) == []


# --------------------------------------------------------------------------- #
# 7. agy CLI status line (bin/set-agy-statusline)
# --------------------------------------------------------------------------- #


def test_set_agy_statusline_renders_tokens_seat_loop_and_persists_handoff(tmp_path: Path):
    import subprocess

    script = ROOT / "bin" / "set-agy-statusline"
    proj = tmp_path / "demo-repo"
    proj.mkdir()
    (proj / ".set").mkdir()
    (proj / ".set" / "loop-state.json").write_text(json.dumps({
        "status": "running",
        "current_iteration": 2,
        "max_iterations": 5,
    }))

    xdg_data = tmp_path / "xdg"
    comm_dir = xdg_data / "set-agent-comm"
    comm_dir.mkdir(parents=True)
    sid = "abcdef12-3456-7890-abcd-ef1234567890"
    (comm_dir / "registry.json").write_text(json.dumps({
        "agents": {
            "demo-repo": {
                "seats": {
                    "demo-repo#abcdef12": {"session": sid}
                }
            }
        }
    }))

    payload = {
        "cwd": str(proj),
        "session_id": sid,
        "model": {
            "id": "Gemini 4 Neon (High)",
            "display_name": "Gemini 4 Neon (High)",
            "effort": "high",
        },
        "workspace": {"current_dir": str(proj), "project_dir": str(proj)},
        "vcs": {"type": "git", "branch": "main"},
        "context_window": {
            "total_input_tokens": 88244,
            "total_output_tokens": 61074,
            "context_window_size": 1048576,
            "used_percentage": 14.24,
            "remaining_percentage": 85.76,
        },
        "subagents": [
            {"name": "w1", "role": "worker", "status": "running"},
            {"name": "w2", "role": "worker", "status": "completed"},
        ],
    }

    env = dict(os.environ, XDG_DATA_HOME=str(xdg_data))
    res = subprocess.run(
        [str(script)],
        input=json.dumps(payload),
        text=True,
        capture_output=True,
        env=env,
        check=False,
    )
    assert res.returncode == 0
    line = res.stdout.strip()
    assert "[demo-repo] demo-repo (main)" in line
    assert "Gemini 4 Neon (High)" in line
    assert "· high" not in line  # effort already in display_name
    assert "Ctx: 14% (149318/1048k)" in line
    assert "set-ralph: 2/5" in line
    assert "Agents: 1" in line
    assert f"⧉ {sid}" in line
    assert "💬 demo-repo#abcdef12" in line

    persisted = json.loads((proj / ".set" / "handoff" / ".context-tokens-abcdef12").read_text())
    assert persisted["totalInputTokens"] == 88244
    assert persisted["updatedAt"].endswith("Z")

    # Malformed or empty stdin exits 0 silently (never trips agy's 30-failure cutoff)
    bad = subprocess.run([str(script)], input="not-json", text=True, capture_output=True, env=env, check=False)
    assert bad.returncode == 0
    assert bad.stdout == ""

    # Fallback when context_window_size is 0 but tokens exist, and effort appended when absent
    small_payload = {
        "cwd": str(proj),
        "model": {"display_name": "gemini-4-neon", "effort": "high"},
        "context_window": {"total_input_tokens": 1200, "total_output_tokens": 300, "context_window_size": 0},
    }
    res2 = subprocess.run([str(script)], input=json.dumps(small_payload), text=True, capture_output=True, env=env, check=False)
    assert res2.returncode == 0
    assert "gemini-4-neon · high" in res2.stdout
    assert "Ctx: 1500 tok" in res2.stdout


def test_agy_statusline_syncs_pid_record_on_clear_and_resume(tmp_path: Path):
    import subprocess

    script = ROOT / "bin" / "set-agy-statusline"
    proj = tmp_path / "repo"
    proj.mkdir()
    xdg = tmp_path / "xdg"
    rec_dir = xdg / "set-core" / "agy-sessions"
    rec_dir.mkdir(parents=True)

    pid = 424242
    old_sid = "1111aaaa-0000-4000-8000-000000000001"
    new_sid = "2222bbbb-0000-4000-8000-000000000002"
    resumed_sid = "3333cccc-0000-4000-8000-000000000003"
    rec_file = rec_dir / f"{pid}.json"
    rec_file.write_text(json.dumps({
        "pid": pid,
        "sessionId": old_sid,
        "transcriptPath": "/old/transcript.jsonl",
        "cwd": str(proj),
        "harness": "agy",
        "status": "idle",
        "startedAt": 1700000000000,
        "updatedAt": 1700000001000,
    }))

    env = dict(os.environ, XDG_DATA_HOME=str(xdg), SET_AGY_STATUSLINE_PID=str(pid))

    # After /clear: total_input_tokens == 0 and new session_id -> sets clearedFrom
    clear_payload = {
        "cwd": str(proj),
        "session_id": new_sid,
        "model": {"display_name": "Gemini 4 Neon (High)"},
        "context_window": {"total_input_tokens": 0, "total_output_tokens": 0, "context_window_size": 1048576},
    }
    res = subprocess.run([str(script)], input=json.dumps(clear_payload), text=True, capture_output=True, env=env)
    assert res.returncode == 0
    rec = json.loads(rec_file.read_text())
    assert rec["sessionId"] == new_sid
    assert rec["clearedFrom"] == old_sid
    assert rec["startedAt"] == 1700000000000
    assert new_sid in rec["transcriptPath"]

    # After /resume into an existing non-empty session: total_input_tokens > 0 -> clears clearedFrom
    resume_payload = {
        "cwd": str(proj),
        "session_id": resumed_sid,
        "model": {"display_name": "Gemini 4 Neon (High)"},
        "context_window": {"total_input_tokens": 50000, "total_output_tokens": 1000, "context_window_size": 1048576},
    }
    res2 = subprocess.run([str(script)], input=json.dumps(resume_payload), text=True, capture_output=True, env=env)
    assert res2.returncode == 0
    rec2 = json.loads(rec_file.read_text())
    assert rec2["sessionId"] == resumed_sid
    assert "clearedFrom" not in rec2


def test_agy_session_hook_arms_handoff_and_reinjects_after_clear(tmp_path: Path, monkeypatch):
    import importlib.machinery
    import importlib.util
    import shutil
    import time

    hook_path = ROOT / "bin" / "set-hook-agy-session"
    loader = importlib.machinery.SourceFileLoader("set_hook_agy_session_mod", str(hook_path))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)

    xdg = tmp_path / "xdg"
    proj = tmp_path / "proj"
    hdir = proj / ".set" / "handoff"
    hdir.mkdir(parents=True)
    hooks_dir = proj / ".claude" / "hooks"
    hooks_dir.mkdir(parents=True)
    for fname in ("clear-gate.mjs", "handoff-arm.mjs", "handoff-reinject-clear.mjs"):
        shutil.copy2(ROOT / ".claude" / "hooks" / fname, hooks_dir / fname)
    monkeypatch.setenv("XDG_DATA_HOME", str(xdg))
    monkeypatch.setenv("SET_AGY_HOOK_PID", "555555")
    monkeypatch.delenv("SET_FLEET_MANDATE", raising=False)

    old_sid = "aaaa1111-0000-4000-8000-000000000001"
    new_sid = "bbbb2222-0000-4000-8000-000000000002"

    # 1. Fresh SessionStart does NOT inject any handoff
    fresh = mod.handle({
        "hookEventName": "SessionStart",
        "conversationId": old_sid,
        "cwd": str(proj),
        "transcriptPath": str(tmp_path / "t1.jsonl"),
    })
    assert "injectSteps" not in fresh or not any("Fresh context" in str(s) for s in fresh.get("injectSteps", []))

    # 2. Incomplete handoff write queues a warning for the next PreInvocation and does NOT arm
    sheet = hdir / "1210-abcd--agy-flow.md"
    sheet.write_text("# HANDOFF: agy-flow — 2026-12-10 · ID: 1210-abcd\n\n## 0. Start here\nonly zero\n")
    post_bad = mod.handle({
        "hookEventName": "PostToolUse",
        "conversationId": old_sid,
        "cwd": str(proj),
        "toolCall": {"name": "write_file", "args": {"Path": str(sheet)}},
    })
    assert post_bad == {}
    assert not (hdir / ".written-aaaa1111").exists()

    pre_warn = mod.handle({
        "hookEventName": "PreInvocation",
        "conversationId": old_sid,
        "cwd": str(proj),
        "invocationNum": 1,
    })
    assert pre_warn.get("injectSteps"), "incomplete handoff warning surfaced on next PreInvocation"
    assert "NOT armed" in pre_warn["injectSteps"][0]["systemMessage"]["systemMessage"]
    # Consumed once — second PreInvocation stays quiet
    assert mod.handle({
        "hookEventName": "PreInvocation",
        "conversationId": old_sid,
        "cwd": str(proj),
        "invocationNum": 2,
    }) == {}

    # 3. Complete handoff write arms .written-<session8>
    sheet.write_text("\n".join([
        "# HANDOFF: agy-flow — 2026-12-10T22:00:00+01:00   ·   ID: 1210-abcd",
        "## 0. Start here — probe commands", "none",
        "## 1. Open work — EVERY thread on this line", "none",
        "## 2. What was decided (and where it is written)", "none",
        "## 3. What is blocked — DECISION or WORK", "none",
        "## 4. What this round measured / changed", "none left",
        "## 5. Next steps, in order", "1. ship",
        "## 6. What NOT to touch", "no parallel thread",
        "## 7. What we learned about the METHOD", "nothing",
    ]) + "\n")
    mod.handle({
        "hookEventName": "PostToolUse",
        "conversationId": old_sid,
        "cwd": str(proj),
        "toolCall": {"name": "write_file", "args": {"Path": str(sheet)}},
    })
    assert (hdir / ".written-aaaa1111").is_file()

    # 4. Simulate /clear (statusline updates record with clearedFrom) -> next SessionStart reloads handoff!
    rec_file = xdg / "set-core" / "agy-sessions" / "555555.json"
    rec = json.loads(rec_file.read_text())
    rec["sessionId"] = new_sid
    rec["clearedFrom"] = old_sid
    rec["clearedAt"] = int(time.time() * 1000)
    rec_file.write_text(json.dumps(rec))

    reloaded = mod.handle({
        "hookEventName": "SessionStart",
        "conversationId": new_sid,
        "cwd": str(proj),
        "transcriptPath": str(tmp_path / "t2.jsonl"),
    })
    msgs = [s["systemMessage"]["systemMessage"] for s in reloaded.get("injectSteps", [])]
    assert any("1210-abcd--agy-flow.md" in m for m in msgs), f"expected handoff reload in {msgs}"
    # clearedFrom consumed on SessionStart
    rec_after = json.loads(rec_file.read_text())
    assert "clearedFrom" not in rec_after


# --- B-407: an agy agent that waits for the person ------------------------------------------
# Entry and row shapes recorded 2026-12-24 from live agy 1.6.4 sessions stopped at a question and
# at a permission prompt.

def _agy_reply(step, *names, status="DONE", at="2026-12-24T11:26:29Z"):
    return {"step_index": step, "source": "MODEL", "type": "PLANNER_RESPONSE", "status": status,
            "created_at": at, "tool_calls": [{"name": n, "args": {}} for n in names]}


def _agy_result(step, status="DONE", at="2026-12-24T11:26:34Z"):
    return {"step_index": step, "source": "MODEL", "type": "GENERIC", "status": status,
            "created_at": at, "content": "Command exited with code 0."}


def _open_names(*entries):
    calls, _ = state._outstanding_calls([json.dumps(e) for e in entries])
    return sorted(m["name"] for m in calls.values())


def _summary_db(path: Path, session_id: str, waiting: int, status: str, at: str) -> Path:
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE conversation_summaries (conversation_id text PRIMARY KEY, status text,"
               " has_waiting_steps numeric, last_modified_time datetime)")
    db.execute("INSERT INTO conversation_summaries VALUES (?,?,?,?)", (session_id, status, waiting, at))
    db.commit()
    db.close()
    return path


def _ms(iso: str) -> int:
    return int(datetime.fromisoformat(iso).timestamp() * 1000)


def test_an_open_agy_question_is_asking_though_its_reply_says_done(tmp_path: Path):
    log = tmp_path / "transcript.jsonl"
    log.write_text(json.dumps(_agy_reply(4, "ask_question")) + "\n")
    now = _ms("2026-12-24T11:30:00+00:00") / 1000
    st = state.read_state(str(log), now=now, record={"status": "busy"})
    assert (st.state, st.tool) == (state.ASKING, "ask_question")

    log.write_text("\n".join(json.dumps(e) for e in (_agy_reply(4, "ask_question"), _agy_result(5))) + "\n")
    assert state.read_state(str(log), now=now, record={"status": "idle"}).state != state.ASKING


def test_an_agy_call_is_open_until_the_step_that_answers_it():
    assert _open_names(_agy_reply(4, "read_file", "run_command")) == ["read_file", "run_command"]
    assert _open_names(_agy_reply(4, "read_file", "run_command"), _agy_result(5)) == ["run_command"]
    assert _open_names(_agy_reply(4, "run_command"), _agy_result(5, "CANCELED")) == []
    # A reply that failed or was cancelled made no call.
    assert _open_names(_agy_reply(4, "run_command", status="ERROR")) == []
    # A later reply means the earlier call is over; a command sent to the background is not.
    assert _open_names(_agy_reply(4, "read_file"), _agy_reply(7, "edit_file")) == ["edit_file"]
    assert _open_names(_agy_reply(4, "run_command"), _agy_result(5, "RUNNING"),
                       _agy_reply(6, "edit_file")) == ["edit_file", "generic"]


def test_an_agy_permission_prompt_is_asking(tmp_path: Path):
    log = tmp_path / "transcript.jsonl"
    log.write_text(json.dumps(_agy_reply(5, "run_command", at="2026-12-24T11:27:20Z")) + "\n")
    db = _summary_db(tmp_path / "s.db", "s1", 1, "CASCADE_RUN_STATUS_RUNNING",
                     "2026-12-24 11:27:26.156355209+00:00")
    hook = {"harness": "agy", "sessionId": "s1", "status": "busy",
            "statusUpdatedAt": _ms("2026-12-24T11:27:20.942+00:00")}
    record = discovery._with_agy_runtime_status(hook, db)
    assert record["status"] == "waiting" and hook["status"] == "busy"
    now = _ms("2026-12-24T11:30:26+00:00") / 1000
    st = state.read_state(str(log), now=now, record=record)
    assert (st.state, st.waiting_for, st.tool) == (state.ASKING, "permission prompt", "run_command")
    # The same open call without the runtime's mark is a running command.
    assert state.read_state(str(log), now=now, record=hook).state == state.WORKING


def test_a_prompt_beside_a_background_agy_command_names_the_call_that_waits(tmp_path: Path):
    log = tmp_path / "transcript.jsonl"
    entries = (_agy_reply(4, "run_command", at="2026-12-24T11:00:00Z"),
               _agy_result(5, "RUNNING", at="2026-12-24T11:00:10Z"),
               _agy_reply(6, "edit_file", at="2026-12-24T11:27:20Z"))
    log.write_text("\n".join(json.dumps(e) for e in entries) + "\n")
    now = _ms("2026-12-24T11:30:20+00:00") / 1000
    rec = {"harness": "agy", "status": "waiting", "waitingFor": "permission prompt",
           "statusUpdatedAt": _ms("2026-12-24T11:27:26+00:00")}
    st = state.read_state(str(log), now=now, record=rec)
    assert (st.state, st.tool, round(st.tool_elapsed)) == (state.ASKING, "edit_file", 180)
    # A stamp from before that call is not about it, however old the background command is.
    rec["statusUpdatedAt"] = _ms("2026-12-24T11:20:00+00:00")
    assert state.read_state(str(log), now=now, record=rec).state == state.WORKING


@pytest.mark.parametrize("tool", ["ask_question", "run_command"])
def test_an_agy_call_left_behind_by_a_killed_process_is_not_open(tmp_path: Path, tool: str):
    log = tmp_path / "transcript.jsonl"
    log.write_text(json.dumps(_agy_reply(4, tool, at="2026-12-24T11:27:20Z")) + "\n")
    now = _ms("2026-12-24T11:30:20+00:00") / 1000
    rec = {"harness": "agy", "status": "idle", "statusUpdatedAt": _ms("2026-12-24T11:29:00+00:00")}
    assert state.read_state(str(log), now=now, record=rec).state not in (state.ASKING, state.WORKING)
    # Idle from before the call says nothing about it.
    rec["statusUpdatedAt"] = _ms("2026-12-24T11:27:00+00:00")
    assert state.read_state(str(log), now=now, record=rec).state in (state.ASKING, state.WORKING)


def test_the_agy_summary_corrects_only_an_older_record(tmp_path: Path):
    changed = "2026-12-24 11:28:47.151155336+00:00"
    db = _summary_db(tmp_path / "idle.db", "s1", 0, "CASCADE_RUN_STATUS_IDLE", changed)
    before, after = _ms("2026-12-24T11:28:38+00:00"), _ms("2026-12-24T11:28:50+00:00")
    rec = {"harness": "agy", "sessionId": "s1", "status": "busy", "statusUpdatedAt": before}
    # A prompt refused with Esc runs no hook, so only the runtime's row ends the turn.
    assert discovery._with_agy_runtime_status(rec, db)["status"] == "idle"
    # A turn that began after the row was written is not ended by it.
    newer = {**rec, "statusUpdatedAt": after}
    assert discovery._with_agy_runtime_status(newer, db) is newer
    waiting = _summary_db(tmp_path / "wait.db", "s1", 1, "CASCADE_RUN_STATUS_RUNNING", changed)
    # A parallel call's hook writes `busy` after the prompt opened; the prompt is still open.
    assert discovery._with_agy_runtime_status(newer, waiting)["status"] == "waiting"
    # A session that went idle since then has no prompt open.
    idle = {**newer, "status": "idle"}
    assert discovery._with_agy_runtime_status(idle, waiting) is idle


def test_a_leftover_agy_waiting_mark_does_not_make_a_working_agent_ask(tmp_path: Path):
    log = tmp_path / "transcript.jsonl"
    now = _ms("2026-12-24T11:30:20+00:00") / 1000
    rec = {"harness": "agy", "status": "waiting", "waitingFor": "permission prompt",
           "statusUpdatedAt": _ms("2026-12-24T11:20:00+00:00")}
    answered = (_agy_reply(4, "run_command"), _agy_result(5))
    for entries in (answered, answered + (_agy_reply(6, "edit_file", at="2026-12-24T11:30:00Z"),)):
        log.write_text("\n".join(json.dumps(e) for e in entries) + "\n")
        assert state.read_state(str(log), now=now, record=rec).state not in (state.ASKING, state.WAITING)


def test_an_unreadable_agy_summary_leaves_the_record(tmp_path: Path):
    rec = {"harness": "agy", "sessionId": "s1", "status": "busy", "statusUpdatedAt": 1}
    garbage = tmp_path / "bad.db"
    garbage.write_text("not a database, and long enough to be read as one" * 40)
    empty = tmp_path / "empty.db"
    sqlite3.connect(empty).close()
    other = _summary_db(tmp_path / "other.db", "s2", 1, "X", "2026-12-24 11:28:47+00:00")
    for path in (tmp_path / "none.db", garbage, empty, other):
        assert discovery._with_agy_runtime_status(rec, path) is rec
    claude = {"sessionId": "s1", "status": "busy"}
    assert discovery._with_agy_runtime_status(claude, other) is claude


def test_b430_sac_bus_env_detects_portable_and_plugin_wired_hooks(tmp_path: Path):
    """B-430: projects using portable `sac hook` lines (no `SET_AGENT_NAME`) or an installed
    Claude plugin (`installed_plugins.json`) must still be recognised as bus-enrolled so Neon
    sessions obtain a bus seat at SessionStart."""
    from set_orch.fleet import agy_ecosystem as eco

    claude_dir = tmp_path / "claude-home"
    plugin_install = claude_dir / "plugins" / "cache" / "demo-kit" / "1.0.0"
    (plugin_install / "hooks").mkdir(parents=True)
    (plugin_install / "hooks" / "hooks.json").write_text(json.dumps({
        "hooks": {
            "SessionStart": [{
                "hooks": [{
                    "type": "command",
                    "command": 'S="$(command -v sac || echo "$HOME/.local/bin/sac")"; [ -x "$S" ] && "$S" hook session-start --from-plugin',
                }]
            }]
        }
    }))

    # 1. Portable hook in project settings (no SET_AGENT_NAME=...) -> {} (enrolled, not None)
    portable_proj = tmp_path / "portable-proj"
    (portable_proj / ".claude").mkdir(parents=True)
    (portable_proj / ".claude" / "settings.json").write_text(json.dumps({
        "hooks": {
            "SessionStart": [{
                "hooks": [{
                    "type": "command",
                    "command": 'S="$(command -v sac || echo "$HOME/.local/bin/sac")"; "$S" hook session-start',
                }]
            }]
        }
    }))
    assert eco.sac_bus_env(portable_proj, claude_dir=claude_dir) == {}

    # 2. Local-scoped plugin installed for a project -> {} (enrolled, not None)
    plugin_proj = tmp_path / "plugin-proj"
    (plugin_proj / ".git").mkdir(parents=True)
    (plugin_proj / ".claude").mkdir(parents=True)
    (plugin_proj / ".claude" / "settings.json").write_text(json.dumps({
        "enabledPlugins": {"demo-kit@demo": True},
    }))
    (claude_dir / "plugins" / "installed_plugins.json").write_text(json.dumps({
        "version": 2,
        "plugins": {
            "demo-kit@demo": [{
                "scope": "local",
                "projectPath": str(plugin_proj),
                "installPath": str(plugin_install),
            }]
        }
    }))
    assert eco.sac_bus_env(plugin_proj, claude_dir=claude_dir) == {}

    # 3. Git worktree of that plugin-wired project -> also enrolled
    wt_proj = tmp_path / "wt-branch"
    wt_proj.mkdir()
    wt_gitdir = plugin_proj / ".git" / "worktrees" / "wt-branch"
    wt_gitdir.mkdir(parents=True)
    (wt_proj / ".git").write_text(f"gitdir: {wt_gitdir}\n")
    assert eco.sac_bus_env(wt_proj, claude_dir=claude_dir) == {}

    # 4. Unrelated project without hooks or plugin -> None (not enrolled)
    plain_proj = tmp_path / "plain-proj"
    plain_proj.mkdir()
    assert eco.sac_bus_env(plain_proj, claude_dir=claude_dir) is None

    # 5. Explicitly disabled plugin in project settings -> None
    (plugin_proj / ".claude" / "settings.local.json").write_text(json.dumps({
        "enabledPlugins": {"demo-kit@demo": False},
    }))
    assert eco.sac_bus_env(plugin_proj, claude_dir=claude_dir) is None

    # 6. Broken project settings file fails closed (does not enrol via plugins)
    (plugin_proj / ".claude" / "settings.local.json").write_text("{broken json")
    assert eco.sac_bus_env(plugin_proj, claude_dir=claude_dir) is None

    # 7. Worktree inherits hooks from main checkout's settings.local.json
    main_settings_proj = tmp_path / "main-settings-proj"
    (main_settings_proj / ".claude").mkdir(parents=True)
    (main_settings_proj / ".claude" / "settings.local.json").write_text(json.dumps({
        "hooks": {
            "SessionStart": [{
                "hooks": [{"type": "command", "command": 'S="$(command -v sac)"; "$S" hook session-start'}]
            }]
        }
    }))
    wt2 = tmp_path / "wt-settings"
    wt2.mkdir()
    wt2_gitdir = main_settings_proj / ".git" / "worktrees" / "wt-settings"
    wt2_gitdir.mkdir(parents=True)
    (wt2 / ".git").write_text(f"gitdir: {wt2_gitdir}\n")
    assert eco.sac_bus_env(wt2, claude_dir=claude_dir) == {}

    # 8. User-scope plugin: enabled by default, disabled when user settings turn it off,
    #    and stale installPath does not crash or enrol.
    user_claude = tmp_path / "user-claude"
    (user_claude / "plugins").mkdir(parents=True)
    (user_claude / "plugins" / "installed_plugins.json").write_text(json.dumps({
        "version": 2,
        "plugins": {
            "user-kit@demo": [{"scope": "user", "installPath": str(plugin_install)}],
            "stale-kit@demo": [{"scope": "user", "installPath": str(tmp_path / "nonexistent")}],
        }
    }))
    assert eco.sac_bus_env(plain_proj, claude_dir=user_claude) == {}
    (user_claude / "settings.json").write_text(json.dumps({"enabledPlugins": {"user-kit@demo": False}}))
    assert eco.sac_bus_env(plain_proj, claude_dir=user_claude) is None


def test_b430_run_sac_hook_invokes_sac_when_plugin_wired(tmp_path: Path, monkeypatch):
    """B-430: `run_sac_hook` must invoke `sac hook session-start` even when `sac_bus_env`
    returns `{}` (empty env overrides for a plugin-wired or portable hook), and must not
    leak inherited `SET_AGENT_NAME`/`CLAUDE_PROJECT_DIR` from another project."""
    from set_orch.fleet import agy_ecosystem as eco

    claude_dir = tmp_path / "claude-home"
    plugin_install = claude_dir / "plugins" / "cache" / "demo-kit" / "1.0.0"
    (plugin_install / "hooks").mkdir(parents=True)
    (plugin_install / "hooks" / "hooks.json").write_text(json.dumps({
        "hooks": {
            "SessionStart": [{
                "hooks": [{
                    "type": "command",
                    "command": 'S="$(command -v sac || echo "$HOME/.local/bin/sac")"; [ -x "$S" ] && "$S" hook session-start --from-plugin',
                }]
            }]
        }
    }))
    proj = tmp_path / "plugin-only-proj"
    (proj / ".git").mkdir(parents=True)
    (claude_dir / "plugins" / "installed_plugins.json").write_text(json.dumps({
        "version": 2,
        "plugins": {
            "demo-kit@demo": [{
                "scope": "local",
                "projectPath": str(proj),
                "installPath": str(plugin_install),
            }]
        }
    }))

    # Fake `sac` binary that records stdin and env and prints a SessionStart additionalContext.
    log_file = tmp_path / "sac-call.json"
    fake_sac = tmp_path / "sac"
    fake_sac.write_text(
        "#!/usr/bin/env python3\n"
        "import json, os, sys\n"
        f"open({str(log_file)!r}, 'w').write(json.dumps({{'argv': sys.argv[1:], 'stdin': sys.stdin.read(), 'proj_dir': os.environ.get('CLAUDE_PROJECT_DIR'), 'agent_name': os.environ.get('SET_AGENT_NAME')}}))\n"
        "print(json.dumps({'hookSpecificOutput': {'additionalContext': '[bus] seat registered'}}))\n"
    )
    fake_sac.chmod(0o755)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(claude_dir))
    monkeypatch.setenv("SET_AGENT_NAME", "other-project")
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", "/some/other/project")
    monkeypatch.setattr(eco.shutil, "which", lambda name: str(fake_sac) if name == "sac" else None)

    ctx = eco.run_sac_hook("session-start", session_id="abc12345-0000", cwd=str(proj))
    assert ctx == "[bus] seat registered"
    recorded = json.loads(log_file.read_text())
    assert recorded["argv"] == ["hook", "session-start"]
    assert json.loads(recorded["stdin"])["session_id"] == "abc12345-0000"
    assert recorded["proj_dir"] == str(proj)
    assert recorded["agent_name"] is None


def test_b429_agy_statusline_creates_idle_record_for_resumed_session(tmp_path: Path):
    """B-429: a resumed `agy --resume <uuid>` runs no SessionStart hook before its first turn,
    and its statusLine payload has an empty `session_id`, so no `agy-sessions/<pid>.json` existed.
    `set-agy-statusline` must recover the resumed id from `/proc/<pid>/cmdline` and create an
    `idle` record (without clobbering an existing record or marking `-i` auto-starts idle)."""
    import subprocess

    script = ROOT / "bin" / "set-agy-statusline"
    proj = tmp_path / "repo"
    proj.mkdir()
    xdg = tmp_path / "xdg"
    proc = tmp_path / "proc"

    # 1. Resumed agy process (`--resume <uuid>`), empty session_id in statusline JSON, no record yet.
    pid = 515151
    resumed_sid = "4444dddd-0000-4000-8000-000000000004"
    (proc / str(pid)).mkdir(parents=True)
    (proc / str(pid) / "cmdline").write_bytes(
        b"/usr/local/bin/agy\x00--dangerously-skip-permissions\x00--resume\x00"
        + resumed_sid.encode() + b"\x00"
    )
    env = dict(
        os.environ,
        XDG_DATA_HOME=str(xdg),
        SET_AGY_STATUSLINE_PID=str(pid),
        SET_AGY_PROC_ROOT=str(proc),
        SET_FLEET_LABEL="demo-resumed",
    )
    payload = {
        "cwd": str(proj),
        "session_id": "",
        "model": {"display_name": "Gemini Neon (High)"},
        "context_window": {"total_input_tokens": 12000, "total_output_tokens": 500, "context_window_size": 1048576},
    }
    res = subprocess.run([str(script)], input=json.dumps(payload), text=True, capture_output=True, env=env)
    assert res.returncode == 0
    assert resumed_sid in res.stdout
    rec_file = xdg / "set-core" / "agy-sessions" / f"{pid}.json"
    assert rec_file.is_file()
    rec = json.loads(rec_file.read_text())
    assert rec["pid"] == pid
    assert rec["sessionId"] == resumed_sid
    assert rec["harness"] == "agy"
    assert rec["status"] == "idle"
    assert rec["cwd"] == str(proj)
    assert rec["name"] == "demo-resumed"

    # 2. Must NOT overwrite an existing `busy` record — even if the record now holds a
    #    newer post-/clear session id while cmdline still carries the old `--resume` id.
    rec["status"] = "busy"
    rec["sessionId"] = "6666ffff-0000-4000-8000-000000000006"
    rec_file.write_text(json.dumps(rec))
    res2 = subprocess.run([str(script)], input=json.dumps(payload), text=True, capture_output=True, env=env)
    assert res2.returncode == 0
    rec2 = json.loads(rec_file.read_text())
    assert rec2["status"] == "busy"
    assert rec2["sessionId"] == "6666ffff-0000-4000-8000-000000000006"

    # 3. `--resume=<uuid>` form works too.
    pid_eq = 515153
    eq_sid = "7777aaaa-0000-4000-8000-000000000007"
    (proc / str(pid_eq)).mkdir(parents=True)
    (proc / str(pid_eq) / "cmdline").write_bytes(
        b"/usr/local/bin/agy\x00--resume=" + eq_sid.encode() + b"\x00"
    )
    res_eq = subprocess.run(
        [str(script)], input=json.dumps(payload), text=True, capture_output=True,
        env=dict(env, SET_AGY_STATUSLINE_PID=str(pid_eq)),
    )
    assert res_eq.returncode == 0
    assert json.loads((xdg / "set-core" / "agy-sessions" / f"{pid_eq}.json").read_text())["sessionId"] == eq_sid

    # 4. Auto-starting `-i` / `--prompt-interactive` agy process must NOT be marked idle.
    for offset, flag in enumerate((b"-i", b"--prompt-interactive")):
        pid_auto = 515160 + offset
        (proc / str(pid_auto)).mkdir(parents=True)
        (proc / str(pid_auto) / "cmdline").write_bytes(
            b"/usr/local/bin/agy\x00--dangerously-skip-permissions\x00" + flag + b"\x00Begin working\x00"
        )
        env_auto = dict(env, SET_AGY_STATUSLINE_PID=str(pid_auto))
        payload_auto = {**payload, "session_id": "5555eeee-0000-4000-8000-000000000005"}
        res3 = subprocess.run([str(script)], input=json.dumps(payload_auto), text=True, capture_output=True, env=env_auto)
        assert res3.returncode == 0
        assert not (xdg / "set-core" / "agy-sessions" / f"{pid_auto}.json").exists()


def test_b388_set_hook_agy_session_prunes_dead_pid_records_on_session_start(tmp_path: Path, monkeypatch):
    """B-388: `agy-sessions/<pid>.json` records for dead PIDs or reused non-agy PIDs must be
    removed, while live `agy` PIDs (and PIDs whose `comm` is unreadable) are kept."""
    xdg = tmp_path / "xdg"
    rec_dir = xdg / "set-core" / "agy-sessions"
    rec_dir.mkdir(parents=True)
    proc = tmp_path / "proc"
    (proc / "9001").mkdir(parents=True)   # live: current session
    (proc / "9001" / "comm").write_text("agy\n")
    (proc / "9002").mkdir(parents=True)   # live: neighbour agy session
    (proc / "9002" / "comm").write_text("agy\n")
    (proc / "9004").mkdir(parents=True)   # reused PID: now running `sleep`, not `agy`
    (proc / "9004" / "comm").write_text("sleep\n")
    (proc / "9005").mkdir(parents=True)   # live PID with unreadable/missing comm -> keep
    # 9003 is absent from proc -> dead

    for pid_num in (9002, 9003, 9004, 9005):
        (rec_dir / f"{pid_num}.json").write_text(json.dumps({"pid": pid_num, "status": "idle"}))
        (rec_dir / f".hb-{pid_num}").write_text("")
    (rec_dir / ".arm-warn-9003.txt").write_text("warn")

    monkeypatch.setenv("XDG_DATA_HOME", str(xdg))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude-cfg"))
    monkeypatch.setenv("SET_AGY_HOOK_PID", "9001")
    monkeypatch.delenv("SET_FLEET_MANDATE", raising=False)

    mod = _load_script("set_hook_agy_session_b388", "bin/set-hook-agy-session")
    mod.handle(
        {
            "hookEventName": "SessionStart",
            "conversationId": "conv-9001",
            "cwd": str(tmp_path),
        },
        proc_root=str(proc),
    )

    assert (rec_dir / "9001.json").is_file()
    assert (rec_dir / "9002.json").is_file()
    assert (rec_dir / ".hb-9002").is_file()
    assert (rec_dir / "9005.json").is_file()
    assert not (rec_dir / "9003.json").exists()
    assert not (rec_dir / ".hb-9003").exists()
    assert not (rec_dir / ".arm-warn-9003.txt").exists()
    assert not (rec_dir / "9004.json").exists()
    assert not (rec_dir / ".hb-9004").exists()


def test_b430_run_sac_hook_exports_session_id_and_owner_pid(tmp_path: Path, monkeypatch):
    """B-430 (live finding 2026-12-26): `sac hook heartbeat` reads CLAUDE_CODE_SESSION_ID
    from env (not stdin) and `store.ownerPid()` only recognises `claude` ancestors unless
    SET_AGENT_OWNER_PID is exported; `set-hook-agy-session` must pass both."""
    from set_orch.fleet import agy_ecosystem as eco

    proj = tmp_path / "demo-proj"
    (proj / ".claude").mkdir(parents=True)
    (proj / ".claude" / "settings.json").write_text(json.dumps({
        "hooks": {"SessionStart": [{"hooks": [{"type": "command", "command": "sac hook session-start"}]}]}
    }))

    captured: list[dict] = []
    fake_sac = tmp_path / "sac"
    fake_sac.write_text("#!/bin/sh\nexit 0\n")
    fake_sac.chmod(0o755)
    monkeypatch.setattr(eco.shutil, "which", lambda name: str(fake_sac) if name == "sac" else None)

    def fake_run(cmd, **kw):
        captured.append({"cmd": cmd, "env": dict(kw["env"]), "input": kw["input"]})
        return eco.subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(eco.subprocess, "run", fake_run)

    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "inherited-parent-session")
    monkeypatch.setenv("SET_AGENT_OWNER_PID", "999999")
    monkeypatch.setenv("CLAUDE_CODE_MESSAGING_SOCKET", "/tmp/parent-claude.sock")

    eco.run_sac_hook(
        "heartbeat",
        session_id="93da9179-2c08-45b4-8814-f9f9eee7b4d9",
        cwd=str(proj),
        owner_pid=3654593,
        claude_dir=tmp_path / "empty-claude",
    )
    assert len(captured) == 1
    assert captured[0]["cmd"][-2:] == ["hook", "heartbeat"]
    assert captured[0]["env"]["CLAUDE_CODE_SESSION_ID"] == "93da9179-2c08-45b4-8814-f9f9eee7b4d9"
    assert captured[0]["env"]["SET_AGENT_OWNER_PID"] == "3654593"
    assert "CLAUDE_CODE_MESSAGING_SOCKET" not in captured[0]["env"]
    assert captured[0]["env"]["CLAUDE_PROJECT_DIR"] == str(proj)

    # owner_pid=None must force SET_AGENT_OWNER_PID="0" (not inherit parent PID or walk up to claude)
    eco.run_sac_hook(
        "session-start",
        session_id="aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
        cwd=str(proj),
        owner_pid=None,
        claude_dir=tmp_path / "empty-claude",
    )
    assert captured[1]["env"]["SET_AGENT_OWNER_PID"] == "0"
    assert "CLAUDE_CODE_MESSAGING_SOCKET" not in captured[1]["env"]

    # Verify set-hook-agy-session passes owner_pid=pid on SessionStart, PostToolUse, and Stop
    xdg = tmp_path / "xdg"
    proc = tmp_path / "proc"
    (proc / "4242").mkdir(parents=True)
    (proc / "4242" / "comm").write_text("agy\n")
    monkeypatch.setenv("XDG_DATA_HOME", str(xdg))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "empty-claude"))
    monkeypatch.setenv("SET_AGY_HOOK_PID", "4242")
    monkeypatch.delenv("SET_FLEET_MANDATE", raising=False)
    monkeypatch.delenv("SET_AUTO_ANSWER_WORKER", raising=False)
    monkeypatch.delenv("SET_WAIT_DETECT_CLASSIFIER", raising=False)

    seen_calls: list[tuple] = []
    monkeypatch.setattr(
        eco, "run_sac_hook",
        lambda hook, **kw: seen_calls.append((hook, kw.get("session_id"), kw.get("owner_pid"))) or None,
    )
    monkeypatch.setattr(
        eco, "run_sac_stop",
        lambda **kw: seen_calls.append(("stop", kw.get("session_id"), kw.get("owner_pid"))) or None,
    )
    mod = _load_script("set_hook_agy_session_b430_pid", "bin/set-hook-agy-session")
    monkeypatch.setattr(mod, "_maybe_launch_agy_relay", lambda *a, **kw: None)
    for event in ("SessionStart", "PostToolUse", "Stop"):
        mod.handle({"hookEventName": event, "conversationId": "conv-4242", "cwd": str(proj)}, proc_root=str(proc))
    assert seen_calls == [
        ("session-start", "conv-4242", 4242),
        ("heartbeat", "conv-4242", 4242),
        ("stop", "conv-4242", 4242),
    ]


def test_b433_run_sac_stop_translates_block_to_agy_continue(tmp_path: Path, monkeypatch):
    """B-433: `run_sac_stop` translates `sac hook stop`'s `decision: block` into `agy`'s
    `Stop` hook contract (`decision: continue` + `reason`), passes `last_assistant_message`,
    forces `SET_AGENT_TRIAGE=off` even when inherited, and returns `None` on timeout."""
    from set_orch.fleet import agy_ecosystem as eco

    proj = tmp_path / "demo-proj"
    (proj / ".claude").mkdir(parents=True)
    (proj / ".claude" / "settings.json").write_text(json.dumps({
        "hooks": {"SessionStart": [{"hooks": [{"type": "command", "command": "sac hook session-start"}]}]}
    }))
    fake_sac = tmp_path / "sac"
    fake_sac.write_text("#!/bin/sh\nexit 0\n")
    fake_sac.chmod(0o755)
    monkeypatch.setattr(eco.shutil, "which", lambda name: str(fake_sac) if name == "sac" else None)
    monkeypatch.setenv("SET_AGENT_TRIAGE", "on")

    captured: list[dict] = []
    responses = iter([
        json.dumps({"decision": "block", "reason": "[set-agent-comm] 1 unread REQUEST in dm-a--b"}),
        json.dumps({"decision": "block"}),
        "{}",
        "TIMEOUT",
    ])

    def fake_run(cmd, **kw):
        captured.append({"cmd": cmd, "env": dict(kw["env"]), "input": json.loads(kw["input"])})
        nxt = next(responses)
        if nxt == "TIMEOUT":
            raise eco.subprocess.TimeoutExpired(cmd, kw.get("timeout", 8.5))
        return eco.subprocess.CompletedProcess(cmd, 0, nxt, "")

    monkeypatch.setattr(eco.subprocess, "run", fake_run)

    res1 = eco.run_sac_stop(
        session_id="conv-stop-1",
        cwd=str(proj),
        owner_pid=7001,
        last_assistant_message="Finished the step.",
        claude_dir=tmp_path / "empty-claude",
    )
    assert res1 == {
        "decision": "continue",
        "reason": "[set-agent-comm] 1 unread REQUEST in dm-a--b",
    }
    assert captured[0]["cmd"][-2:] == ["hook", "stop"]
    assert captured[0]["input"]["last_assistant_message"] == "Finished the step."
    assert captured[0]["env"]["SET_AGENT_OWNER_PID"] == "7001"
    assert captured[0]["env"]["SET_AGENT_TRIAGE"] == "off"

    # Block without reason omits empty reason key
    res2 = eco.run_sac_stop(
        session_id="conv-stop-1",
        cwd=str(proj),
        owner_pid=7001,
        claude_dir=tmp_path / "empty-claude",
    )
    assert res2 == {"decision": "continue"}
    assert "last_assistant_message" not in captured[1]["input"]

    # Non-block returns None
    res3 = eco.run_sac_stop(
        session_id="conv-stop-1",
        cwd=str(proj),
        owner_pid=7001,
        claude_dir=tmp_path / "empty-claude",
    )
    assert res3 is None

    # Subprocess timeout returns None (fails open without raising)
    res4 = eco.run_sac_stop(
        session_id="conv-stop-1",
        cwd=str(proj),
        owner_pid=7001,
        claude_dir=tmp_path / "empty-claude",
    )
    assert res4 is None


def test_b433_set_hook_agy_session_stop_forwards_continue_and_guards_loops(tmp_path: Path, monkeypatch):
    """B-433: `set-hook-agy-session` keeps the record busy while `run_sac_stop` runs,
    forwards a continue decision without launching the relay, flips to idle when allowed or
    on error, extracts closing `PLANNER_RESPONSE` across boundaries and tail truncation, and
    skips `run_sac_stop` on continuation/error/max-invocations/canceled/oneshot stops."""
    from set_orch.fleet import agy_ecosystem as eco

    proj = tmp_path / "demo-proj"
    proj.mkdir()
    xdg = tmp_path / "xdg"
    proc = tmp_path / "proc"
    (proc / "8100").mkdir(parents=True)
    (proc / "8100" / "comm").write_text("agy\n")
    (proc / "8100" / "cmdline").write_bytes(b"agy\x00--dangerously-skip-permissions\x00")
    (proc / "8101").mkdir(parents=True)
    (proc / "8101" / "comm").write_text("agy\n")
    (proc / "8101" / "cmdline").write_bytes(b"agy\x00-p\x00one-shot\x00")

    transcript = tmp_path / "transcript.jsonl"
    transcript.write_text("\n".join([
        json.dumps({"type": "PLANNER_RESPONSE", "content": "Old turn NEED INPUT: stale"}),
        json.dumps({"type": "USER_INPUT", "source": "USER_EXPLICIT", "content": "Next step"}),
        json.dumps({"type": "PLANNER_RESPONSE", "content": "Tool call turn", "tool_calls": [{"name": "read_file"}]}),
        json.dumps({"type": "PLANNER_RESPONSE", "content": "All checked.\nALL DONE: ready."}),
    ]) + "\n")

    monkeypatch.setenv("XDG_DATA_HOME", str(xdg))
    monkeypatch.setenv("SET_AGY_HOOK_PID", "8100")
    monkeypatch.delenv("SET_AUTO_ANSWER_WORKER", raising=False)
    monkeypatch.delenv("SET_WAIT_DETECT_CLASSIFIER", raising=False)

    mod = _load_script("set_hook_agy_session_b433", "bin/set-hook-agy-session")
    relay_calls: list[dict] = []
    monkeypatch.setattr(mod, "_maybe_launch_agy_relay", lambda payload, **kw: relay_calls.append(dict(payload)))

    stop_calls: list[dict] = []
    statuses_during_check: list[str] = []
    rec_path = xdg / "set-core" / "agy-sessions" / "8100.json"
    next_decision: list[object] = [
        {"decision": "continue", "reason": "[set-agent-comm] unread REQUEST"},
        None,
        RuntimeError("boom"),
        None,
    ]

    def fake_run_sac_stop(**kw):
        stop_calls.append(dict(kw))
        statuses_during_check.append(json.loads(rec_path.read_text())["status"])
        action = next_decision.pop(0)
        if isinstance(action, Exception):
            raise action
        return action

    monkeypatch.setattr(eco, "run_sac_stop", fake_run_sac_stop)

    # 1. Blocking stop: record stays busy DURING and AFTER check, returns continue+reason, no relay
    out = mod.handle(
        {
            "hookEventName": "Stop",
            "conversationId": "conv-8100",
            "cwd": str(proj),
            "transcriptPath": str(transcript),
            "terminationReason": "NO_TOOL_CALL",
            "continuationActive": False,
        },
        proc_root=str(proc),
    )
    assert out == {"decision": "continue", "reason": "[set-agent-comm] unread REQUEST"}
    assert relay_calls == []
    assert len(stop_calls) == 1
    assert statuses_during_check[-1] == "busy"
    assert stop_calls[0]["last_assistant_message"] == "All checked.\nALL DONE: ready."
    assert json.loads(rec_path.read_text())["status"] == "busy"

    # 2. Non-blocking stop: busy during check, flips to idle after, launches relay
    out2 = mod.handle(
        {
            "hookEventName": "Stop",
            "conversationId": "conv-8100",
            "cwd": str(proj),
            "transcriptPath": str(transcript),
            "terminationReason": "NO_TOOL_CALL",
            "continuationActive": False,
        },
        proc_root=str(proc),
    )
    assert out2 == {}
    assert statuses_during_check[-1] == "busy"
    assert len(relay_calls) == 1
    assert json.loads(rec_path.read_text())["status"] == "idle"

    # 3. Exception from run_sac_stop: returns {}, flips to idle, still launches relay
    out3 = mod.handle(
        {
            "hookEventName": "Stop",
            "conversationId": "conv-8100",
            "cwd": str(proj),
            "terminationReason": "NO_TOOL_CALL",
            "continuationActive": False,
        },
        proc_root=str(proc),
    )
    assert out3 == {}
    assert len(relay_calls) == 2
    assert json.loads(rec_path.read_text())["status"] == "idle"

    # 4. Empty terminationReason runs run_sac_stop
    out4 = mod.handle(
        {
            "hookEventName": "Stop",
            "conversationId": "conv-8100",
            "cwd": str(proj),
            "terminationReason": "",
            "continuationActive": False,
        },
        proc_root=str(proc),
    )
    assert out4 == {}
    assert len(stop_calls) == 4

    # 5. Guards: continuationActive, USER_CANCELED, ERROR, MAX_INVOCATIONS, and oneshot -p skip
    before = len(stop_calls)
    for extra in (
        {"terminationReason": "NO_TOOL_CALL", "continuationActive": True},
        {"terminationReason": "USER_CANCELED", "continuationActive": False},
        {"terminationReason": "ERROR", "continuationActive": False},
        {"terminationReason": "MAX_INVOCATIONS", "continuationActive": False},
    ):
        assert mod.handle(
            {"hookEventName": "Stop", "conversationId": "conv-8100", "cwd": str(proj), **extra},
            proc_root=str(proc),
        ) == {}
    monkeypatch.setenv("SET_AGY_HOOK_PID", "8101")
    assert mod.handle(
        {
            "hookEventName": "Stop",
            "conversationId": "conv-8101",
            "cwd": str(proj),
            "terminationReason": "NO_TOOL_CALL",
            "continuationActive": False,
        },
        proc_root=str(proc),
    ) == {}
    assert len(stop_calls) == before

    # 6. Transcript boundary checks: SYSTEM_MESSAGE (separating old turn vs trailing), GENERIC,
    #    and 256 KB tail truncation with a partial leading line.
    sys_tr = tmp_path / "sys_transcript.jsonl"
    sys_tr.write_text("\n".join([
        json.dumps({"type": "PLANNER_RESPONSE", "content": "Old ALL DONE: must not leak"}),
        json.dumps({"type": "SYSTEM_MESSAGE", "content": "Background task finished"}),
        json.dumps({"type": "PLANNER_RESPONSE", "content": "New turn reply"}),
        json.dumps({"type": "SYSTEM_MESSAGE", "content": "Trailing metadata"}),
    ]) + "\n")
    assert mod._last_agy_assistant_message(str(sys_tr)) == "New turn reply"

    gen_tr = tmp_path / "gen_transcript.jsonl"
    gen_tr.write_text("\n".join([
        json.dumps({"type": "PLANNER_RESPONSE", "content": "Before tool"}),
        json.dumps({"type": "GENERIC", "content": "tool result"}),
        json.dumps({"type": "PLANNER_RESPONSE", "content": "After tool"}),
    ]) + "\n")
    assert mod._last_agy_assistant_message(str(gen_tr)) == "After tool"

    big_tr = tmp_path / "big_transcript.jsonl"
    pad = json.dumps({"type": "PLANNER_RESPONSE", "content": "x" * 2000}) + "\n"
    big_tr.write_text(pad * 160 + json.dumps({"type": "PLANNER_RESPONSE", "content": "Final tail reply"}) + "\n")
    assert big_tr.stat().st_size > 256 * 1024
    last_big = mod._last_agy_assistant_message(str(big_tr))
    assert last_big is not None and last_big.endswith("Final tail reply")
    assert len(last_big) < 256 * 1024


def test_b440_large_always_on_rules_survive_and_chunk_under_system_message_cap(tmp_path: Path):
    """B-440: a 44 KB single rule + 90 KB combined rules must not be truncated or demoted,
    and every emitted SessionStart systemMessage must stay within MAX_SYSTEM_MESSAGE_CHARS."""
    from set_orch.fleet import agy_ecosystem as eco

    proj = tmp_path / "proj"
    rules = proj / ".claude" / "rules"
    rules.mkdir(parents=True)
    (proj / ".git").mkdir()

    # 44 KB single always-on rule (exceeds old 12 KB single cap and 30 KB step cap)
    big_lines = [f"Rule line {i:04d}: " + ("a" * 70) for i in range(520)]
    big_tail = "TAIL_MARKER_44K_RULE_END"
    (rules / "01-working-rules.md").write_text("\n".join(big_lines) + "\n" + big_tail + "\n")
    assert (rules / "01-working-rules.md").stat().st_size > 44_000

    # Additional always-on rules pushing total past old 36 KB cap (~88 KB total)
    second_tail = "TAIL_MARKER_SECOND_RULE"
    (rules / "02-extra-a.md").write_text(("b" * 79 + "\n") * 280 + second_tail + "\n")
    third_tail = "TAIL_MARKER_THIRD_RULE"
    (rules / "03-extra-b.md").write_text(("c" * 79 + "\n") * 280 + third_tail + "\n")

    msgs = eco.collect_claude_messages(str(proj), home=tmp_path / "home")
    assert len(msgs) >= 4
    for msg in msgs:
        assert len(msg.encode("utf-8")) <= eco.MAX_SYSTEM_MESSAGE_CHARS
    joined = "\n".join(msgs)
    for line in big_lines:
        assert line in joined
    assert big_tail in joined
    assert second_tail in joined
    assert third_tail in joined
    assert "truncated; read" not in joined
    assert "over inline budget" not in joined

    # Also verify a single unbroken line (and multi-byte UTF-8) splits under the byte cap without loss
    long_line_proj = tmp_path / "longline"
    (long_line_proj / ".claude" / "rules").mkdir(parents=True)
    (long_line_proj / ".git").mkdir()
    (long_line_proj / ".claude" / "rules" / "long.md").write_text("X" * 5000 + "END_LONG_LINE")
    small_msgs = eco.collect_claude_messages(str(long_line_proj), home=tmp_path / "home", max_chars=1000)
    assert all(len(m.encode("utf-8")) <= 1000 for m in small_msgs)
    small_joined = "".join(small_msgs)
    assert small_joined.count("X") == 5000
    assert "END_LONG_LINE" in small_joined

    utf8_proj = tmp_path / "utf8"
    (utf8_proj / ".claude" / "rules").mkdir(parents=True)
    (utf8_proj / ".git").mkdir()
    (utf8_proj / ".claude" / "rules" / "box.md").write_text("─" * 1500 + "\nŰÁÉÓÖŐÚÜŰ_TAIL")
    utf8_msgs = eco.collect_claude_messages(str(utf8_proj), home=tmp_path / "home", max_chars=1000)
    assert all(len(m.encode("utf-8")) <= 1000 for m in utf8_msgs)
    utf8_joined = "".join(utf8_msgs)
    assert utf8_joined.count("─") == 1500
    assert "ŰÁÉÓÖŐÚÜŰ_TAIL" in utf8_joined

    # Verify the raised caps still bound runaway files (> MAX_SINGLE_RULE_CHARS)
    huge_proj = tmp_path / "huge"
    (huge_proj / ".claude" / "rules").mkdir(parents=True)
    (huge_proj / ".git").mkdir()
    (huge_proj / ".claude" / "rules" / "huge.md").write_text("z" * (eco.MAX_SINGLE_RULE_CHARS + 500))
    huge_msgs = eco.collect_claude_messages(str(huge_proj), home=tmp_path / "home")
    assert all(len(m.encode("utf-8")) <= eco.MAX_SYSTEM_MESSAGE_CHARS for m in huge_msgs)
    assert "truncated; read `.claude/rules/huge.md`" in "\n".join(huge_msgs)


def test_b438_superseded_agy_conversation_is_isolated_and_told_to_stop(tmp_path: Path, monkeypatch):
    """B-438: after /clear on the same agy PID, a zombie wakeup of the cleared conversation
    must not overwrite <pid>.json, must not re-arm handoff, must not run Stop continuations,
    and must receive a stop-and-cancel instruction on PreInvocation."""
    import importlib.machinery
    import importlib.util
    import shutil
    import subprocess

    statusline = ROOT / "bin" / "set-agy-statusline"
    hook_path = ROOT / "bin" / "set-hook-agy-session"
    loader = importlib.machinery.SourceFileLoader("set_hook_agy_b438_mod", str(hook_path))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)

    xdg = tmp_path / "xdg"
    proj = tmp_path / "proj"
    hdir = proj / ".set" / "handoff"
    hdir.mkdir(parents=True)
    hooks_dir = proj / ".claude" / "hooks"
    hooks_dir.mkdir(parents=True)
    for fname in ("clear-gate.mjs", "handoff-arm.mjs", "handoff-reinject-clear.mjs"):
        shutil.copy2(ROOT / ".claude" / "hooks" / fname, hooks_dir / fname)

    pid = 777438
    old_sid = "1111aaaa-0000-4000-8000-000000000001"
    new_sid = "2222bbbb-0000-4000-8000-000000000002"
    monkeypatch.setenv("XDG_DATA_HOME", str(xdg))
    monkeypatch.setenv("SET_AGY_HOOK_PID", str(pid))
    monkeypatch.delenv("SET_FLEET_MANDATE", raising=False)

    # 1. Original session starts and writes <pid>.json
    mod.handle({
        "hookEventName": "SessionStart",
        "conversationId": old_sid,
        "cwd": str(proj),
        "transcriptPath": str(tmp_path / "t1.jsonl"),
    })
    rec_file = xdg / "set-core" / "agy-sessions" / f"{pid}.json"
    assert json.loads(rec_file.read_text())["sessionId"] == old_sid

    # 2. /clear updates statusline with total_input_tokens == 0 -> records supersededSessions
    env = dict(os.environ, XDG_DATA_HOME=str(xdg), SET_AGY_STATUSLINE_PID=str(pid))
    clear_payload = {
        "cwd": str(proj),
        "session_id": new_sid,
        "model": {"display_name": "Gemini 4 Neon (High)"},
        "context_window": {"total_input_tokens": 0, "total_output_tokens": 0, "context_window_size": 1048576},
    }
    res = subprocess.run([str(statusline)], input=json.dumps(clear_payload), text=True, capture_output=True, env=env)
    assert res.returncode == 0
    rec_after_clear = json.loads(rec_file.read_text())
    assert rec_after_clear["sessionId"] == new_sid
    assert old_sid in rec_after_clear.get("supersededSessions", [])

    # 3. Successor SessionStart consumes clearedFrom while retaining supersededSessions
    mod.handle({
        "hookEventName": "SessionStart",
        "conversationId": new_sid,
        "cwd": str(proj),
        "transcriptPath": str(tmp_path / "t2.jsonl"),
    })
    rec_after_start = json.loads(rec_file.read_text())
    assert rec_after_start["sessionId"] == new_sid
    assert old_sid in rec_after_start.get("supersededSessions", [])

    # 4. Zombie old_sid wakes up on a surviving timer inside the same PID:
    # (a) PreInvocation injects stop-and-cancel notice and does NOT overwrite <pid>.json
    zombie_pre = mod.handle({
        "hookEventName": "PreInvocation",
        "conversationId": old_sid,
        "cwd": str(proj),
        "transcriptPath": str(tmp_path / "t1.jsonl"),
        "invocationNum": 5,
    })
    msgs = [s["systemMessage"]["systemMessage"] for s in zombie_pre.get("injectSteps", [])]
    assert any("superseded by /clear" in m and new_sid in m for m in msgs), msgs
    assert json.loads(rec_file.read_text())["sessionId"] == new_sid

    # (b) PostToolUse editing a handoff does NOT arm .written-<old_sid> and does NOT overwrite <pid>.json
    sheet = hdir / "1228-beef--zombie-test.md"
    sheet.write_text("\n".join([
        "# HANDOFF: zombie-test — 2026-12-28T15:20:00+01:00   ·   ID: 1228-beef",
        "## 0. Start here — probe commands", "none",
        "## 1. Open work — EVERY thread on this line", "none",
        "## 2. What was decided (and where it is written)", "none",
        "## 3. What is blocked — DECISION or WORK", "none",
        "## 4. What this round measured / changed", "none left",
        "## 5. Next steps, in order", "1. ship",
        "## 6. What NOT to touch", "no parallel thread",
        "## 7. What we learned about the METHOD", "nothing",
    ]) + "\n")
    zombie_post = mod.handle({
        "hookEventName": "PostToolUse",
        "conversationId": old_sid,
        "cwd": str(proj),
        "toolCall": {"name": "write_file", "args": {"Path": str(sheet)}},
    })
    assert zombie_post == {}
    assert not (hdir / ".written-1111aaaa").exists()
    assert json.loads(rec_file.read_text())["sessionId"] == new_sid

    # (c) Stop does NOT run sac stop / wait_detect / relay and does NOT overwrite <pid>.json
    from set_orch.fleet import agy_ecosystem as eco
    called = []
    monkeypatch.setattr(eco, "run_sac_stop", lambda *a, **k: called.append("sac_stop") or {"decision": "continue"})
    monkeypatch.setattr(mod, "_detect_wait", lambda *a, **k: called.append("wait") or {"decision": "continue"})
    monkeypatch.setattr(mod, "_maybe_launch_agy_relay", lambda *a, **k: called.append("relay"))
    zombie_stop = mod.handle({
        "hookEventName": "Stop",
        "conversationId": old_sid,
        "cwd": str(proj),
        "transcriptPath": str(tmp_path / "t1.jsonl"),
    })
    assert zombie_stop == {}
    assert called == []
    assert json.loads(rec_file.read_text())["sessionId"] == new_sid

    # (d) PreToolUse denies ask_question (so a zombie cannot open a picker) and allows other tools
    zombie_ask = mod.handle({
        "hookEventName": "PreToolUse",
        "conversationId": old_sid,
        "cwd": str(proj),
        "toolCall": {"name": "ask_question", "args": {}},
    })
    assert zombie_ask["decision"] == "deny"
    assert "superseded by /clear" in zombie_ask["reason"]
    assert mod.handle({
        "hookEventName": "PreToolUse",
        "conversationId": old_sid,
        "cwd": str(proj),
        "toolCall": {"name": "manage_task", "args": {}},
    }) == {"decision": "allow"}

    # 5. Explicit /resume back to old_sid (total_input_tokens > 0) clears old_sid from supersededSessions
    resume_payload = {
        "cwd": str(proj),
        "session_id": old_sid,
        "model": {"display_name": "Gemini 4 Neon (High)"},
        "context_window": {"total_input_tokens": 200000, "total_output_tokens": 2000, "context_window_size": 1048576},
    }
    res2 = subprocess.run([str(statusline)], input=json.dumps(resume_payload), text=True, capture_output=True, env=env)
    assert res2.returncode == 0
    rec_resumed = json.loads(rec_file.read_text())
    assert rec_resumed["sessionId"] == old_sid
    assert old_sid not in rec_resumed.get("supersededSessions", [])
    resumed_pre = mod.handle({
        "hookEventName": "PreInvocation",
        "conversationId": old_sid,
        "cwd": str(proj),
        "invocationNum": 6,
    })
    assert "injectSteps" not in resumed_pre

    # 6. SessionStart(third_sid) WITHOUT prior statusline step still marks predecessor superseded (W5)
    third_sid = "3333cccc-0000-4000-8000-000000000003"
    mod.handle({
        "hookEventName": "SessionStart",
        "conversationId": third_sid,
        "cwd": str(proj),
        "transcriptPath": str(tmp_path / "t3.jsonl"),
    })
    rec_third = json.loads(rec_file.read_text())
    assert rec_third["sessionId"] == third_sid
    assert old_sid in rec_third.get("supersededSessions", [])

    # 7. Late Stop write after an interleaved /clear does NOT clobber the new session (W1)
    def simulate_clear_mid_stop(*a, **k):
        interleaved = json.loads(rec_file.read_text())
        interleaved["sessionId"] = "4444dddd-0000-4000-8000-000000000004"
        interleaved["supersededSessions"] = [old_sid, third_sid]
        rec_file.write_text(json.dumps(interleaved))
        return None

    monkeypatch.setattr(eco, "run_sac_stop", simulate_clear_mid_stop)
    monkeypatch.setattr(mod, "_detect_wait", lambda *a, **k: None)
    monkeypatch.setattr(mod, "_maybe_launch_agy_relay", lambda *a, **k: None)
    mod.handle({
        "hookEventName": "Stop",
        "conversationId": third_sid,
        "cwd": str(proj),
        "transcriptPath": str(tmp_path / "t3.jsonl"),
    })
    rec_after_late = json.loads(rec_file.read_text())
    assert rec_after_late["sessionId"] == "4444dddd-0000-4000-8000-000000000004"
    assert third_sid in rec_after_late["supersededSessions"]


# --------------------------------------------------------------------------- #
# B-467 — a headless `agy -p` a worker runs is not the worker
# --------------------------------------------------------------------------- #

def _fake_proc(root: Path, tree: dict[int, tuple[str, int, list[str]]]) -> Path:
    for pid, (comm, ppid, argv) in tree.items():
        d = root / str(pid)
        d.mkdir(parents=True)
        (d / "comm").write_text(comm + "\n")
        (d / "stat").write_text(f"{pid} ({comm}) S {ppid} 1 1 0 -1 0\n")
        (d / "cmdline").write_bytes(b"\0".join(a.encode() for a in argv) + b"\0")
    (root / "self").mkdir()
    return root


def test_b467_a_nested_headless_call_leaves_its_callers_record_and_mandate_alone(tmp_path: Path, monkeypatch):
    """Measured 2027-01-01: a worker ran 20 `agy -p` picture calls. Each wrote the WORKER's record,
    so the worker was told it was superseded by /clear, cancelled its tasks and went silent."""
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude-cfg"))
    monkeypatch.delenv("SET_AGY_HOOK_PID", raising=False)
    monkeypatch.setenv("SET_FLEET_LABEL", "worker")
    monkeypatch.setenv("SET_FLEET_MANDATE", "m-1")
    monkeypatch.setattr(mandate, "default_store_path", lambda: str(tmp_path / "mandates.json"))
    store = mandate.MandateStore(path=str(tmp_path / "mandates.json"))
    store.create(mandate_id="m-1", kind="work", goal="THE WORKER'S GOAL", project="p", cwd=str(tmp_path), label="worker")
    mod = _load_script("set_hook_agy_session_b467", "bin/set-hook-agy-session")
    from set_orch.fleet import agy_ecosystem as eco
    hooks: list[tuple] = []
    monkeypatch.setattr(eco, "run_sac_hook", lambda name, **k: hooks.append((name, k["session_id"])))

    def event(proc, name, sid, parent):
        monkeypatch.setattr(mod.os, "getppid", lambda: parent)
        return mod.handle({"hookEventName": name, "conversationId": sid, "cwd": str(tmp_path)}, proc_root=str(proc))

    worker_argv = ["agy", "--model", "m", "-i", "begin"]
    alone = _fake_proc(tmp_path / "p1", {100: ("agy", 1, worker_argv), 101: ("bash", 100, ["bash"])})
    assert "THE WORKER'S GOAL" in json.dumps(event(alone, "SessionStart", "worker-sid", 101))
    nested = _fake_proc(tmp_path / "p2", {
        100: ("agy", 1, worker_argv), 101: ("bash", 100, ["bash"]),
        200: ("agy", 101, ["agy", "-p", "look"]), 201: ("bash", 200, ["bash"])})
    out = event(nested, "SessionStart", "child-sid", 201)
    event(nested, "PostToolUse", "child-sid", 201)

    records = tmp_path / "xdg" / "set-core" / "agy-sessions"
    worker = json.loads((records / "100.json").read_text())
    child = json.loads((records / "200.json").read_text())
    assert worker["sessionId"] == "worker-sid" and "supersededSessions" not in worker
    assert child["sessionId"] == "child-sid" and "name" not in child
    assert "THE WORKER'S GOAL" not in json.dumps(out)
    assert store.get("m-1")["session_ids"] == ["worker-sid"]
    assert [sid for _, sid in hooks] == ["worker-sid"]
    # The worker's next step is not told to stop.
    assert "superseded" not in json.dumps(event(nested, "PreInvocation", "worker-sid", 101))


def test_b467_the_statusline_of_a_nested_agy_writes_its_own_record(tmp_path: Path):
    """The walk is bash, so it is run as it stands on a made-up process tree."""
    text = (ROOT / "bin" / "set-agy-statusline").read_text()
    walk = text[text.index('if [ -z "$agy_pid" ]; then'):text.index('resumed_sid=""')]
    proc = tmp_path / "proc"
    script = f'proc_root="{proc}"\nagy_pid=""\nmkdir -p "$proc_root/$$"\n' \
             'echo bash > "$proc_root/$$/comm"; echo "$$ (bash) S 200 1" > "$proc_root/$$/stat"\n' \
             f'{walk}\necho "$agy_pid"\n'
    _fake_proc(proc, {100: ("agy", 1, ["agy"]), 200: ("agy", 100, ["agy"])})
    out = subprocess.run(["bash", "-c", script], capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "200"


@pytest.mark.parametrize("flag", ["-p", "--print", "--prompt", "-p=look", "--prompt=look"])
def test_b467_every_headless_form_is_recognised(tmp_path: Path, flag):
    mod = _load_script("set_hook_agy_session_b467b", "bin/set-hook-agy-session")
    proc = _fake_proc(tmp_path / "proc", {7: ("agy", 1, ["agy", flag]), 8: ("agy", 1, ["agy", "-i", "x", "--project=p"])})
    assert mod._is_oneshot_pid(7, str(proc)) and not mod._is_oneshot_pid(8, str(proc))


# --------------------------------------------------------------------------- #
# B-474 — a native subagent is not a /clear of its parent
# --------------------------------------------------------------------------- #

def test_b474_a_native_subagent_leaves_its_parents_record_mandate_and_seat_alone(tmp_path: Path, monkeypatch):
    """Measured 2027-01-02: an agent called `invoke_subagent`. The subagent runs in the same process,
    so its SessionStart was read as a /clear and the parent was told to cancel its work and stop."""
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude-cfg"))
    monkeypatch.setenv("SET_AGY_HOOK_PID", "100")
    monkeypatch.setenv("SET_FLEET_LABEL", "worker")
    monkeypatch.setenv("SET_FLEET_MANDATE", "m-1")
    monkeypatch.setattr(mandate, "default_store_path", lambda: str(tmp_path / "mandates.json"))
    store = mandate.MandateStore(path=str(tmp_path / "mandates.json"))
    store.create(mandate_id="m-1", kind="work", goal="THE PARENT'S GOAL", project="p", cwd=str(tmp_path), label="worker")
    mod = _load_script("set_hook_agy_session_b474", "bin/set-hook-agy-session")
    from set_orch.fleet import agy_ecosystem as eco
    bus: list[tuple] = []
    monkeypatch.setattr(eco, "run_sac_hook", lambda name, **k: bus.append((name, k["session_id"])))
    monkeypatch.setattr(eco, "run_sac_stop", lambda **k: bus.append(("stop", k["session_id"])))
    monkeypatch.setattr(eco, "run_handoff_arm", lambda p, **k: bus.append(("arm", p["conversationId"])))
    monkeypatch.setattr(eco, "collect_claude_messages", lambda cwd: ["THE PROJECT'S RULES"])
    monkeypatch.setattr(mod, "_detect_wait", lambda p, **k: bus.append(("wait", p["conversationId"])))
    monkeypatch.setattr(mod, "_maybe_launch_agy_relay", lambda p, **k: bus.append(("relay", p["conversationId"])))
    proc = _fake_proc(tmp_path / "proc", {100: ("agy", 1, ["agy", "-i", "begin"])})
    record_file = tmp_path / "xdg" / "set-core" / "agy-sessions" / "100.json"

    def event(name, sid, **more):
        return mod.handle({"hookEventName": name, "conversationId": sid, "rootConversationId": "parent-sid",
                           "cwd": str(tmp_path), **more}, proc_root=str(proc))

    def record():
        return json.loads(record_file.read_text())

    assert "THE PARENT'S GOAL" in json.dumps(event("SessionStart", "parent-sid"))
    event("PreInvocation", "parent-sid")
    before = record()
    bus.clear()

    started = json.dumps(event("SessionStart", "child-sid"))
    assert "THE PROJECT'S RULES" in started and "THE PARENT'S GOAL" not in started
    assert record() == before
    # The parent's next step, the one that was told to stop.
    assert event("PreInvocation", "parent-sid") == {}
    warning = tmp_path / "xdg" / "set-core" / "agy-sessions" / ".arm-warn-100.txt"
    warning.write_text("FOR THE PARENT")
    assert event("PreInvocation", "child-sid") == {} and warning.exists()
    warning.unlink()
    event("PostToolUse", "child-sid")
    assert event("PreToolUse", "child-sid", toolCall={"name": "run_command"}) == {"decision": "allow"}
    assert event("Stop", "child-sid", terminationReason="NO_TOOL_CALL") == {}
    assert bus == []
    assert store.get("m-1")["session_ids"] == ["parent-sid"]
    after = record()
    assert after["sessionId"] == "parent-sid" and after["status"] == "busy" and after["name"] == "worker"
    assert "supersededSessions" not in after


def test_b474_a_parent_that_waits_for_its_subagent_reads_as_busy(tmp_path: Path):
    db_path = tmp_path / "s.db"
    db = sqlite3.connect(db_path)
    db.execute("CREATE TABLE conversation_summaries (conversation_id text PRIMARY KEY, status text, killed numeric,"
               " has_waiting_steps numeric, last_modified_time datetime, spawner_conversation_id text)")
    running, idle = "CASCADE_RUN_STATUS_RUNNING", "CASCADE_RUN_STATUS_IDLE"
    at = "2027-01-02 00:28:00.5+00:00"
    db.executemany("INSERT INTO conversation_summaries VALUES (?,?,?,0,?,?)", [
        ("waits", idle, 0, at, ""), ("c1", idle, 0, at, "waits"), ("c2", running, 0, at, "waits"),
        ("done", idle, 0, at, ""), ("c3", idle, 0, at, "done"), ("c4", running, 1, at, "done"),
        ("deep", idle, 0, at, ""), ("c5", idle, 0, at, "deep"), ("c6", running, 0, at, "c5"),
        ("own", running, 0, at, "")])
    db.commit()
    db.close()

    def status(sid, started="2027-01-02T00:20:00+00:00"):
        rec = {"harness": "agy", "sessionId": sid, "status": "idle", "startedAt": _ms(started),
               "statusUpdatedAt": _ms("2027-01-02T00:29:00+00:00")}
        return discovery._with_agy_runtime_status(rec, db_path)["status"]

    assert status("waits") == "busy"   # one child ended, the other is at work
    assert status("done") == "idle"    # ended, and killed
    assert status("deep") == "busy"    # the subagent waits for a subagent of its own
    # A killed process leaves the row at RUNNING; the parent resumed in a new one is not busy.
    assert status("waits", started="2027-01-02T00:28:30+00:00") == "idle"
    assert status("own") == "idle"     # no subagent: its own row does not make it one
    claude = {"harness": "claude", "sessionId": "waits", "status": "idle"}
    assert discovery._with_agy_runtime_status(claude, db_path) is claude


def test_b474_a_real_clear_still_supersedes_and_an_old_subagent_cannot_touch_the_new_record(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude-cfg"))
    monkeypatch.setenv("SET_AGY_HOOK_PID", "100")
    monkeypatch.delenv("SET_FLEET_MANDATE", raising=False)
    mod = _load_script("set_hook_agy_session_b474b", "bin/set-hook-agy-session")
    from set_orch.fleet import agy_ecosystem as eco
    monkeypatch.setattr(eco, "run_sac_hook", lambda name, **k: None)
    proc = _fake_proc(tmp_path / "proc", {100: ("agy", 1, ["agy", "-i", "begin"])})
    record_file = tmp_path / "xdg" / "set-core" / "agy-sessions" / "100.json"

    def event(name, sid, root):
        return mod.handle({"hookEventName": name, "conversationId": sid, "rootConversationId": root,
                           "cwd": str(tmp_path)}, proc_root=str(proc))

    event("SessionStart", "first", "first")
    event("SessionStart", "second", "second")
    record = json.loads(record_file.read_text())
    assert record["sessionId"] == "second" and record["supersededSessions"] == ["first"]
    assert "superseded by /clear" in json.dumps(event("PreInvocation", "first", "first"))
    event("PostToolUse", "child-of-first", "first")
    assert json.loads(record_file.read_text()) == record
