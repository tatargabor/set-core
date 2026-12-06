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


GUARDED = "command -v set-hook-rule-refresh >/dev/null 2>&1 || exit 0; exec set-hook-rule-refresh"
GUARDED_READ_RUN = "command -v set-hook-read-run >/dev/null 2>&1 || exit 0; exec set-hook-read-run"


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


def test_a_tree_canonical_before_rule_refresh_gets_it_on_three_events(tmp_path):
    """rule-refresh-hook: the canonical check knows the new hook, so an up-to-date tree is not skipped."""
    base = json.loads(json.dumps(PREVIOUS_BASE))
    base["hooks"]["UserPromptSubmit"] = [{"matcher": "", "hooks": [
        {"type": "command", "command": "set-hook-recall-correction", "timeout": 5}]}]
    base["hooks"]["Stop"][0]["hooks"].append({"type": "command", "command": "set-hook-handback", "timeout": 10})
    tree = tmp_path / "t"
    (tree / ".claude").mkdir(parents=True)
    settings = tree / ".claude" / "settings.json"
    settings.write_text(json.dumps(base))
    assert deploy(tree, tmp_path).returncode == 0
    data = json.loads(settings.read_text())["hooks"]
    for event in ("SessionStart", "PostToolUse", "UserPromptSubmit"):
        cmds = [h["command"] for e in data[event] for h in e["hooks"]]
        assert cmds.count(GUARDED) == 1, event
    first = settings.read_text()
    deploy(tree, tmp_path)
    assert settings.read_text() == first


def test_the_deployed_command_is_a_no_op_where_the_program_is_missing_w6(tmp_path):
    tree = tmp_path / "t"
    (tree / ".claude").mkdir(parents=True)
    deploy(tree, tmp_path)
    data = json.loads((tree / ".claude" / "settings.json").read_text())["hooks"]
    cmd = next(h["command"] for e in data["PostToolUse"] for h in e["hooks"] if "rule-refresh" in h["command"])
    assert cmd == GUARDED
    proc = subprocess.run(["/bin/sh", "-c", cmd], capture_output=True, text=True, env={"PATH": "/nonexistent"}, input="{}")
    assert proc.returncode == 0 and proc.stdout == "" and proc.stderr == ""


def test_the_guarded_form_counts_as_present_and_is_not_re_added_w6(tmp_path):
    tree = tmp_path / "t"
    (tree / ".claude").mkdir(parents=True)
    deploy(tree, tmp_path)
    settings = tree / ".claude" / "settings.json"
    first = settings.read_text()
    deploy(tree, tmp_path)
    assert settings.read_text() == first
    # a merge forced by a retired hook must not append a bare twin next to the guarded command
    d = json.loads(first)
    d["hooks"]["Stop"][0]["hooks"].append({"type": "command", "command": "set-hook-stop"})
    settings.write_text(json.dumps(d))
    deploy(tree, tmp_path)
    cmds = commands(settings)
    assert cmds.count(GUARDED) == 3 and "set-hook-rule-refresh" not in cmds


def test_set_cores_own_settings_shape_gets_no_twin_on_a_second_deploy_w7(tmp_path):
    src = json.loads((REPO / ".claude" / "settings.json").read_text())
    post = src["hooks"]["PostToolUse"]
    first_matcherless = next(e for e in post if not e.get("matcher"))
    assert any("set-hook-rule-refresh" in h["command"] for h in first_matcherless["hooks"])
    tree = tmp_path / "t"
    (tree / ".claude").mkdir(parents=True)
    settings = tree / ".claude" / "settings.json"
    src["hooks"]["Stop"][0]["hooks"].append({"type": "command", "command": "set-hook-stop"})  # force the merge
    settings.write_text(json.dumps(src))
    deploy(tree, tmp_path)
    cmds = commands(settings)
    assert sum("rule-refresh" in c for c in cmds) == 3  # one per event, no twin


def test_a_deploy_on_a_hand_authored_tree_only_adds_this_hooks_command_w8(tmp_path):
    base = json.loads(json.dumps(PREVIOUS_BASE))
    base["hooks"]["UserPromptSubmit"] = [{"matcher": "", "hooks": [
        {"type": "command", "command": "my-own-prompt-hook"},
        {"type": "command", "command": "set-hook-recall-correction", "timeout": 5}]}]
    base["hooks"]["Stop"][0]["hooks"].append({"type": "command", "command": "set-hook-handback", "timeout": 10})
    base["hooks"]["PostToolUse"] = [{"matcher": "Edit", "hooks": [{"type": "command", "command": "my-lint"}]},
                                    {"hooks": [{"type": "command", "command": "my-heartbeat"}]}]
    base["hooks"]["SessionStart"] = [{"hooks": [{"type": "command", "command": "my-start"}]}]
    tree = tmp_path / "t"
    (tree / ".claude").mkdir(parents=True)
    settings = tree / ".claude" / "settings.json"
    settings.write_text(json.dumps(base))
    deploy(tree, tmp_path)
    after = json.loads(settings.read_text())
    for event, entries in after["hooks"].items():
        for i, entry in enumerate(entries):
            kept = [h for h in entry["hooks"] if h["command"] not in (GUARDED, GUARDED_READ_RUN)]
            original = base["hooks"][event][i]["hooks"]
            assert kept == original, (event, i)
        assert [e.get("matcher") for e in entries] == [e.get("matcher") for e in base["hooks"][event]]
    assert commands(settings).count(GUARDED) == 3
    assert commands(settings).count(GUARDED_READ_RUN) == 1


def test_a_tree_canonical_before_read_run_gets_it_once_on_post_tool_use(tmp_path):
    """read-run-nudge: the canonical check knows the new hook; no twin on a redeploy; hand-authored entries untouched."""
    tree = tmp_path / "t"
    (tree / ".claude").mkdir(parents=True)
    settings = tree / ".claude" / "settings.json"
    deploy(tree, tmp_path)
    data = json.loads(settings.read_text())
    for entry in data["hooks"]["PostToolUse"]:
        entry["hooks"] = [h for h in entry["hooks"] if h["command"] != GUARDED_READ_RUN]
    data["hooks"]["PostToolUse"].append({"matcher": "Edit", "hooks": [{"type": "command", "command": "my-lint"}]})
    settings.write_text(json.dumps(data))
    assert deploy(tree, tmp_path).returncode == 0
    after = json.loads(settings.read_text())["hooks"]["PostToolUse"]
    assert [h["command"] for e in after for h in e["hooks"]].count(GUARDED_READ_RUN) == 1
    first_matcherless = next(e for e in after if not e.get("matcher"))
    assert [h["command"] for h in first_matcherless["hooks"]].count(GUARDED_READ_RUN) == 1  # placement, not only a count
    assert any(e.get("matcher") == "Edit" and [h["command"] for h in e["hooks"]] == ["my-lint"] for e in after)
    first = settings.read_text()
    deploy(tree, tmp_path)
    assert settings.read_text() == first


def test_the_read_run_command_is_a_no_op_where_the_program_is_missing(tmp_path):
    tree = tmp_path / "t"
    (tree / ".claude").mkdir(parents=True)
    deploy(tree, tmp_path)
    cmd = next(c for c in commands(tree / ".claude" / "settings.json") if "read-run" in c)
    assert cmd == GUARDED_READ_RUN
    proc = subprocess.run(["/bin/sh", "-c", cmd], capture_output=True, text=True, env={"PATH": "/nonexistent"}, input="{}")
    assert proc.returncode == 0 and proc.stdout == "" and proc.stderr == ""
