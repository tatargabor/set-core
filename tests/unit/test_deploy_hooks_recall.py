"""recall-delivery 6.1: the recall hooks reach a tree that already held every earlier base hook.

Measured 2026-12-05: the deploy's "already canonical" check did not know the two new hooks, so
43 of 50 registered trees returned early and got nothing, while set-core itself (missing an
older hook) looked like a success. This holds the canonical check to the whole base set."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
PREVIOUS_BASE = {"hooks": {
    "PreToolUse": [
        {"matcher": "AskUserQuestion", "hooks": [{"type": "command", "command": "set-hook-question-relay", "timeout": 3600}]},
        {"matcher": "Bash", "hooks": [{"type": "command", "command": "set-hook-heavy-run", "timeout": 10}]},
    ],
    "Stop": [{"matcher": "", "hooks": [{"type": "command", "command": "set-hook-waveboard", "timeout": 15},
                                       {"type": "command", "command": "set-hook-wait-detect", "timeout": 60}]}],
}}


def commands(settings: Path) -> list:
    d = json.loads(settings.read_text())
    return [h["command"] for ev in d["hooks"].values() for e in ev for h in e.get("hooks", [])]


def deploy(tree: Path, tmp_path: Path):
    env = {"PATH": "/usr/bin:/bin", "HOME": str(tmp_path), "XDG_STATE_HOME": str(tmp_path / "state")}
    return subprocess.run(["bash", str(REPO / "bin" / "set-deploy-hooks"), "--quiet", str(tree)],
                          capture_output=True, text=True, env=env, timeout=60)


def test_a_tree_canonical_before_recall_gets_both_new_hooks(tmp_path):
    tree = tmp_path / "t"
    (tree / ".claude").mkdir(parents=True)
    settings = tree / ".claude" / "settings.json"
    settings.write_text(json.dumps(PREVIOUS_BASE))
    out = deploy(tree, tmp_path)
    assert out.returncode == 0, out.stderr
    cmds = commands(settings)
    assert "set-hook-recall-correction" in cmds and "set-hook-handback" in cmds


def test_a_second_deploy_changes_nothing(tmp_path):
    tree = tmp_path / "t"
    (tree / ".claude").mkdir(parents=True)
    settings = tree / ".claude" / "settings.json"
    settings.write_text(json.dumps(PREVIOUS_BASE))
    deploy(tree, tmp_path)
    first = settings.read_text()
    deploy(tree, tmp_path)
    assert settings.read_text() == first
    assert commands(settings).count("set-hook-handback") == 1
