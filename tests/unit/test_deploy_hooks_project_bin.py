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
        {"matcher": "Bash", "hooks": [{"type": "command", "command": pbin("set-hook-heavy-run"), "timeout": 10}]},
    ],
    "UserPromptSubmit": [{"matcher": "", "hooks": [{"type": "command", "command": pbin("set-hook-recall-correction"), "timeout": 5},
                                                       {"type": "command", "command": pbin("set-hook-rule-refresh"), "timeout": 5}]}],
    "PostToolUse": [{"matcher": "", "hooks": [{"type": "command", "command": pbin("set-hook-rule-refresh"), "timeout": 5},
                                              {"type": "command", "command": pbin("set-hook-read-run"), "timeout": 5}]}],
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
