"""B-322: a tree that wires a base hook from its own `bin/` keeps that form on every deploy.

Measured 2026-12-05: set-core's own tree wired `"$CLAUDE_PROJECT_DIR/bin/set-hook-heavy-run"`
so the hook could not depend on `~/.local/bin`, but the deploy matched hooks by exact command
string, saw no bare `set-hook-heavy-run`, and appended one. The bare copy then exited 127 on
every Bash call until somebody re-ran the installer, and the gate ran twice once it resolved.
This holds the deploy to treating the project-bin form as the same hook."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]


def pbin(name: str) -> str:
    return f'"$CLAUDE_PROJECT_DIR/bin/{name}"'


PROJECT_BIN_BASE = {"hooks": {
    "PreToolUse": [
        {"matcher": "AskUserQuestion", "hooks": [{"type": "command", "command": pbin("set-hook-question-relay"), "timeout": 3600}]},
        {"matcher": "Bash", "hooks": [{"type": "command", "command": pbin("set-hook-heavy-run"), "timeout": 10},
                                      {"type": "command", "command": pbin("set-hook-disk-scan"), "timeout": 5}]},
        {"matcher": "Grep|Glob", "hooks": [{"type": "command", "command": pbin("set-hook-disk-scan"), "timeout": 5}]},
    ],
    "UserPromptSubmit": [{"matcher": "", "hooks": [{"type": "command", "command": pbin("set-hook-recall-correction"), "timeout": 5},
                                                       {"type": "command", "command": pbin("set-hook-rule-refresh"), "timeout": 5}]}],
    "PostToolUse": [{"matcher": "", "hooks": [{"type": "command", "command": pbin("set-hook-post-tool"), "timeout": 5}]}],
    "SessionStart": [{"matcher": "", "hooks": [{"type": "command", "command": pbin("set-hook-rule-refresh"), "timeout": 5}]}],
    "Stop": [{"matcher": "", "hooks": [{"type": "command", "command": pbin("set-hook-waveboard"), "timeout": 15},
                                       {"type": "command", "command": pbin("set-hook-wait-detect"), "timeout": 60},
                                       {"type": "command", "command": pbin("set-hook-handback"), "timeout": 10}]}],
}}


def commands(settings: Path) -> list:
    d = json.loads(settings.read_text())
    return [h["command"] for ev in d["hooks"].values() for e in ev for h in e.get("hooks", [])]


def deploy(tree: Path, tmp_path: Path):
    env = {"PATH": "/usr/bin:/bin", "HOME": str(tmp_path), "XDG_STATE_HOME": str(tmp_path / "state")}
    return subprocess.run(["bash", str(REPO / "bin" / "set-deploy-hooks"), "--quiet", str(tree)],
                          capture_output=True, text=True, env=env, timeout=60)


def _tree(tmp_path: Path, content: dict) -> Path:
    tree = tmp_path / "t"
    (tree / ".claude").mkdir(parents=True)
    settings = tree / ".claude" / "settings.json"
    settings.write_text(json.dumps(content, indent=2) + "\n")
    return settings


def test_a_project_bin_wired_tree_is_already_canonical(tmp_path):
    settings = _tree(tmp_path, PROJECT_BIN_BASE)
    before = settings.read_text()
    out = deploy(settings.parent.parent, tmp_path)
    assert out.returncode == 0, out.stderr
    assert settings.read_text() == before
    assert not any(c.startswith("set-hook-") for c in commands(settings))


def test_a_merge_keeps_the_project_bin_form_and_adds_no_bare_twin(tmp_path):
    # A retired hook forces the merge branch rather than the early return.
    content = json.loads(json.dumps(PROJECT_BIN_BASE))
    content["hooks"]["Stop"][0]["hooks"].append({"type": "command", "command": "set-hook-stop"})
    settings = _tree(tmp_path, content)
    out = deploy(settings.parent.parent, tmp_path)
    assert out.returncode == 0, out.stderr
    cmds = commands(settings)
    assert "set-hook-stop" not in cmds
    assert not any(c.startswith("set-hook-") for c in cmds), cmds
    assert cmds.count(pbin("set-hook-heavy-run")) == 1


GUARDED_POST_TOOL = "command -v set-hook-post-tool >/dev/null 2>&1 || exit 0; exec set-hook-post-tool"


def _old_two_in_project_bin_form(tmp_path):
    content = json.loads(json.dumps(PROJECT_BIN_BASE))
    content["hooks"]["PostToolUse"] = [{"matcher": "", "hooks": [
        {"type": "command", "command": "my-own"},
        {"type": "command", "command": pbin("set-hook-rule-refresh"), "timeout": 5},
        {"type": "command", "command": pbin("set-hook-read-run"), "timeout": 5}]}]
    return _tree(tmp_path, content)


def test_w1_a_tree_without_its_own_post_tool_program_gets_the_guarded_bare_command(tmp_path):
    """post-tool-hook-entry W1: the old two in project-bin form and NO bin/set-hook-post-tool in the tree.
    An unguarded project-bin command would exit 127 after every tool call and drop both hooks."""
    settings = _old_two_in_project_bin_form(tmp_path)
    assert not (settings.parent.parent / "bin" / "set-hook-post-tool").exists()
    assert deploy(settings.parent.parent, tmp_path).returncode == 0
    post = [h["command"] for e in json.loads(settings.read_text())["hooks"]["PostToolUse"] for h in e["hooks"]]
    assert post == ["my-own", GUARDED_POST_TOOL]
    # the resulting command line, run where the program is not on PATH, is a clean no-op
    proc = subprocess.run(["/bin/sh", "-c", post[-1]], capture_output=True, text=True, input="{}",
                          env={"PATH": "/nonexistent", "CLAUDE_PROJECT_DIR": str(settings.parent.parent)})
    assert proc.returncode == 0 and proc.stdout == "" and proc.stderr == ""
    again = settings.read_text()
    deploy(settings.parent.parent, tmp_path)
    assert settings.read_text() == again


def test_a_tree_with_its_own_post_tool_program_keeps_the_project_bin_form(tmp_path):
    """post-tool-hook-entry: the form the tree chose is kept when the program is really in its bin/."""
    settings = _old_two_in_project_bin_form(tmp_path)
    program = settings.parent.parent / "bin" / "set-hook-post-tool"
    program.parent.mkdir()
    program.write_text("#!/bin/sh\nexit 0\n")
    program.chmod(0o755)
    assert deploy(settings.parent.parent, tmp_path).returncode == 0
    post = [h["command"] for e in json.loads(settings.read_text())["hooks"]["PostToolUse"] for h in e["hooks"]]
    assert post == ["my-own", pbin("set-hook-post-tool")]
    again = settings.read_text()
    deploy(settings.parent.parent, tmp_path)
    assert settings.read_text() == again
