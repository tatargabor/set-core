"""Unit tests for `set-fleet-start`, `bin/set-control --help`, and `agy` mandate tracking."""

from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "lib"))

from set_orch.api.fleet import StartAgentBody  # noqa: E402
from set_orch.fleet import mandate, start_cli  # noqa: E402


def _load_script(name: str, rel_path: str):
    path = ROOT / rel_path
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(name, loader)
    assert spec is not None
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


# --------------------------------------------------------------------------- #
# 1. set-fleet-start body construction & StartAgentBody schema validation
# --------------------------------------------------------------------------- #


def test_start_body_inside_agy_leaves_the_model_to_the_kind_and_validates(tmp_path: Path):
    args = start_cli._parse_args([
        "proj-worker",
        "--goal", "Fix audio sync and answer comments",
        "--cwd", str(tmp_path),
        "--path", "src/audio.py",
        "--change", "audio-sync",
        "--done-when", "tests green",
        "--kind", "fix",
    ])
    env = {"ANTIGRAVITY_AGENT": "1", "SET_FLEET_LABEL": "proj-main"}
    body = start_cli.start_body(args, environ=env)

    # Must match the route's extra="forbid" Pydantic schema verbatim.
    parsed = StartAgentBody.model_validate(body)
    assert parsed.label == "proj-worker"
    assert (parsed.kind, parsed.provider) == ("fix", None)
    assert parsed.requested_by == "proj-main"
    assert parsed.mandate is not None
    assert parsed.mandate.goal == "Fix audio sync and answer comments"
    assert parsed.mandate.paths == ["src/audio.py"]
    assert parsed.mandate.change == "audio-sync"
    assert parsed.mandate.done_when == "tests green"


def test_start_body_provider_default_overrides_agy_inheritance(tmp_path: Path):
    args = start_cli._parse_args([
        "proj-claude", "--goal", "Run review", "--cwd", str(tmp_path),
        "--provider", "default",
    ])
    env = {"ANTIGRAVITY_AGENT": "1", "SET_FLEET_LABEL": "proj-main"}
    body = start_cli.start_body(args, environ=env)
    parsed = StartAgentBody.model_validate(body)
    assert parsed.provider is None


def test_start_body_explicit_provider_and_model(tmp_path: Path):
    args = start_cli._parse_args([
        "proj-opus", "--goal", "Deep audit", "--cwd", str(tmp_path),
        "--provider", "anthropic", "--model", "opus-5-6",
    ])
    env = {"ANTIGRAVITY_AGENT": "1", "SET_FLEET_LABEL": "proj-main"}
    body = start_cli.start_body(args, environ=env)
    parsed = StartAgentBody.model_validate(body)
    assert parsed.provider == "anthropic"
    assert parsed.model == "opus-5-6"


def test_start_body_model_alone_resolves_its_provider_even_inside_agy(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(start_cli, "_provider_for_model", lambda m: "anthropic" if m == "opus-5-6" else None)
    args = start_cli._parse_args([
        "proj-opus", "--goal", "Deep audit", "--cwd", str(tmp_path),
        "--model", "opus-5-6",
    ])
    env = {"ANTIGRAVITY_AGENT": "1", "SET_FLEET_LABEL": "proj-main"}
    body = start_cli.start_body(args, environ=env)
    parsed = StartAgentBody.model_validate(body)
    assert parsed.provider == "anthropic"
    assert parsed.model == "opus-5-6"


def test_start_body_bare_omits_requester_and_mandate(tmp_path: Path):
    args = start_cli._parse_args(["proj-empty", "--cwd", str(tmp_path), "--bare"])
    env = {"ANTIGRAVITY_AGENT": "1", "SET_FLEET_LABEL": "proj-main"}
    body = start_cli.start_body(args, environ=env)
    parsed = StartAgentBody.model_validate(body)
    assert parsed.requested_by is None
    assert parsed.mandate is None
    assert parsed.provider is None


def test_start_cli_refuses_peer_start_without_goal(tmp_path: Path, monkeypatch, capsys):
    monkeypatch.setenv("SET_FLEET_LABEL", "proj-main")
    rc = start_cli.main(["proj-worker", "--cwd", str(tmp_path)])
    assert rc == 2
    assert "--goal" in capsys.readouterr().err


def test_start_cli_refuses_peer_start_without_title(tmp_path: Path, monkeypatch, capsys):
    monkeypatch.setenv("SET_FLEET_LABEL", "proj-main")
    monkeypatch.setattr(start_cli.urllib.request, "urlopen", lambda *a, **k: pytest.fail("nothing may be sent"))
    assert start_cli.main(["proj-worker", "--goal", "Do work", "--cwd", str(tmp_path)]) == 2
    assert "--title" in capsys.readouterr().err


def test_title_and_work_travel_with_the_start(tmp_path: Path):
    args = start_cli._parse_args(["w", "--goal", "g", "--title", " Backup ", "--work", "R53", "--cwd", str(tmp_path)])
    body = start_cli.start_body(args, environ={"SET_FLEET_LABEL": "proj-main"})
    assert (body["title"], body["work"]) == ("Backup", "R53")
    StartAgentBody.model_validate(body)
    bare = start_cli._parse_args(["w", "--bare", "--cwd", str(tmp_path)])
    assert "title" not in start_cli.start_body(bare, environ={})


def test_start_cli_posts_and_prints_summary(tmp_path: Path, monkeypatch, capsys):
    monkeypatch.setenv("ANTIGRAVITY_AGENT", "1")
    monkeypatch.setenv("SET_FLEET_LABEL", "proj-main")
    captured = {}

    class _Resp:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return json.dumps({
                "label": "proj-worker",
                "pid": 98765,
                "harness": "agy",
                "mandate": {"id": "m-abc123"},
            }).encode()

    def fake_urlopen(req, timeout=30):
        captured["url"] = req.full_url
        captured["body"] = json.loads(req.data.decode())
        return _Resp()

    monkeypatch.setattr(start_cli.urllib.request, "urlopen", fake_urlopen)
    rc = start_cli.main(["proj-worker", "--goal", "Do work", "--title", "Work", "--kind", "fix",
                         "--cwd", str(tmp_path)])
    assert rc == 0
    assert captured["url"].endswith("/api/fleet/agents")
    assert captured["body"]["kind"] == "fix" and "provider" not in captured["body"]
    out = capsys.readouterr().out
    assert "started proj-worker" in out
    assert "m-abc123" in out


# --------------------------------------------------------------------------- #
# 2. bin/set-control --help must print usage and exit 0 (never launch GUI)
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("flag", ["-h", "--help"])
def test_set_control_help_exits_zero_without_launching_gui(flag: str):
    res = subprocess.run(
        [str(ROOT / "bin" / "set-control"), flag],
        capture_output=True, text=True, timeout=10, check=False,
    )
    assert res.returncode == 0
    assert "Usage: set-control" in res.stdout
    assert "set-fleet-start" in res.stdout


# --------------------------------------------------------------------------- #
# 3. bin/set-hook-agy-session records observe_session and mark_delivered
# --------------------------------------------------------------------------- #


def test_agy_session_start_marks_mandate_delivered_and_observes_session(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    store = mandate.MandateStore()
    rec = store.create(
        mandate_id="m-agy-test", kind="work", goal="Check audio sync",
        project="demo", cwd=str(tmp_path), label="demo-worker",
        requested_by="demo-main", source="start", carrier=True,
    )
    assert rec["delivered"] is False
    assert rec["session_ids"] == []

    monkeypatch.setenv("SET_FLEET_MANDATE", "m-agy-test")
    monkeypatch.setenv("SET_FLEET_LABEL", "demo-worker")
    monkeypatch.setenv("SET_AGY_HOOK_PID", "424242")

    mod = _load_script("set_hook_agy_session_mod", "bin/set-hook-agy-session")
    out = mod.handle({
        "hookEventName": "SessionStart",
        "conversationId": "conv-agy-999",
        "cwd": str(tmp_path),
    })

    injected = [
        s["systemMessage"]["systemMessage"]
        for s in out.get("injectSteps", [])
        if isinstance(s, dict) and isinstance(s.get("systemMessage"), dict)
    ]
    assert any("Check audio sync" in msg for msg in injected)

    updated = store.get("m-agy-test")
    assert updated is not None
    assert updated["delivered"] is True
    assert "conv-agy-999" in updated["session_ids"]
