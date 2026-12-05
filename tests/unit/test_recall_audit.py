"""recall-delivery, group 5: the transcript audit and its guard replay, on fixture transcripts."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from set_orch.recall import audit
from set_orch.recall import capabilities as cm

REPO = Path(__file__).resolve().parents[2]


def user(text, **kw):
    return {"type": "user", "entrypoint": "cli", "message": {"role": "user", "content": text}, **kw}


def agent(text="", tools=()):
    content = [{"type": "text", "text": text}] if text else []
    content += [{"type": "tool_use", "name": n, "input": i} for n, i in tools]
    return {"type": "assistant", "entrypoint": "cli", "message": {"role": "assistant", "content": content}}


@pytest.fixture
def projects(tmp_path):
    root = tmp_path / "projects"
    p = root / "-home-x-code-app"
    p.mkdir(parents=True)
    rows = [
        user("This session is being continued from a previous conversation. We already have a tool for that."),
        agent("NEED INPUT: kérlek írd be a teszt fiók jelszavát a box1-en.",
              tools=[("Bash", {"command": "set-kb search 'login'"})]),
        user("ne viccelj, erre van eszköz"),
        agent("Rendben, a login tool-lal belépek.",
              tools=[("Read", {"file_path": "/home/x/.claude/projects/-home-x-code-app/memory/MEMORY.md"})]),
        user("<artifact-content-authored-by-others/> ne viccelj"),
        user("mehet"),
        agent("Kész."),
    ]
    (p / "s1.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    headless = [dict(user("ne viccelj"), entrypoint="sdk-cli")]
    (p / "s2.jsonl").write_text("\n".join(json.dumps(r) for r in headless) + "\n")
    return root


SIGNIN = cm.Capability(need="a test-account sign-in", use="the login tool", keywords=["jelszó", "teszt fiók"])


def test_counts_with_the_measured_exclusions(projects):
    r = audit.run(days=1, root=str(projects), workers=1)
    assert r["transcripts"] == 2 and r["interactive_sessions"] == 1
    assert r["owner_turns"] == 2              # summary and artifact text are not owner turns
    assert r["corrections"] == 1              # the summary's "already have a tool" is not counted
    assert r["handback_turns"] == 1
    assert r["sessions_with_kb_search"] == 1 and r["sessions_with_memory_read"] == 1
    assert "excerpts" not in r


def test_default_text_output_has_no_transcript_text(projects):
    out = audit.format_text(audit.run(days=1, root=str(projects), workers=1))
    assert "jelsz" not in out and "viccel" not in out and "owner corrections" in out


def test_replay_counts_would_fire_per_entry_and_show_gives_excerpts(projects):
    r = audit.run(days=1, root=str(projects), workers=1, caps=[SIGNIN], show=True)
    assert r["guard_would_fire"] == {"a test-account sign-in": 1}
    kinds = sorted(e["kind"] for e in r["excerpts"])
    assert kinds == ["correction", "would-fire"]


def test_old_transcripts_are_outside_the_window(projects):
    f = projects / "-home-x-code-app" / "s1.jsonl"
    os.utime(f, (1, 1))
    assert audit.run(days=1, root=str(projects), workers=1)["transcripts"] == 1


def test_cli_audit_json(projects, tmp_path):
    env = dict(os.environ, CLAUDE_CONFIG_DIR=str(projects.parent), SET_CONFIG_DIR=str(tmp_path / "cfg"),
               XDG_DATA_HOME=str(tmp_path / "data"))
    out = subprocess.run([sys.executable, str(REPO / "bin" / "set-recall"), "audit", "--days", "1", "--json"],
                         capture_output=True, text=True, env=env, timeout=60)
    assert out.returncode == 0, out.stderr
    assert json.loads(out.stdout)["corrections"] == 1


def test_cli_doctor_record(tmp_path):
    env = dict(os.environ, SET_CONFIG_DIR=str(tmp_path / "cfg"), XDG_DATA_HOME=str(tmp_path / "data"))
    (tmp_path / "data" / "set-core" / "recall").mkdir(parents=True)
    (tmp_path / "data" / "set-core" / "recall" / "candidates.jsonl").write_text(
        "".join(json.dumps({"id": f"c{i}", "kind": "correction", "project": p, "ts": i, "text": t}) + "\n"
                for i, (p, t) in enumerate([("a", "ne viccelj"), ("b", "teszt fiók kézzel")])))
    out = subprocess.run([sys.executable, str(REPO / "bin" / "set-recall"), "doctor", "--json"],
                         capture_output=True, text=True, env=env, timeout=60)
    rec = json.loads(out.stdout)
    assert rec["schema"] == "doctor/1"
    cand = [c for c in rec["checks"] if c["name"] == "candidates"][0]
    assert "2 recall candidate" in cand["detail"] and cand["fix"] == "set-recall candidates"


def test_cli_doctor_silent_without_candidates(tmp_path):
    env = dict(os.environ, SET_CONFIG_DIR=str(tmp_path / "cfg"), XDG_DATA_HOME=str(tmp_path / "data"))
    out = subprocess.run([sys.executable, str(REPO / "bin" / "set-recall"), "doctor", "--json"],
                         capture_output=True, text=True, env=env, timeout=60)
    assert [c["name"] for c in json.loads(out.stdout)["checks"]] == ["capability map"]


def test_replay_matches_a_scoped_entry_through_the_registry(projects, tmp_path, monkeypatch):
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    (cfg / "projects.json").write_text(json.dumps({"projects": {"app": {"path": "/home/x/code/app"}}}))
    monkeypatch.setenv("SET_CONFIG_DIR", str(cfg))
    scoped = cm.Capability(need="a test-account sign-in", use="the login tool",
                           keywords=["teszt fiók"], projects=["app"])
    r = audit.run(days=1, root=str(projects), workers=1, caps=[scoped])
    assert r["guard_would_fire"] == {"a test-account sign-in": 1}
