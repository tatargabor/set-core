"""recall-delivery 6.1: the recall hooks reach a tree that already held every earlier base hook.

Measured 2026-12-05: the deploy's "already canonical" check did not know the two new hooks, so
43 of 50 registered trees returned early and got nothing, while set-core itself (missing an
older hook) looked like a success. This holds the canonical check to the whole base set."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
PREVIOUS_BASE = {"hooks": {
    "PreToolUse": [
        {"matcher": "AskUserQuestion", "hooks": [{"type": "command", "command": "set-hook-question-relay", "timeout": 3600}]},
        {"matcher": "Bash", "hooks": [{"type": "command", "command": "set-hook-heavy-run", "timeout": 10},
                                      {"type": "command", "command": "set-hook-disk-scan", "timeout": 5}]},
        {"matcher": "Grep|Glob", "hooks": [{"type": "command", "command": "set-hook-disk-scan", "timeout": 5}]},
    ],
    "Stop": [{"matcher": "", "hooks": [{"type": "command", "command": "set-hook-waveboard", "timeout": 15},
                                       {"type": "command", "command": "set-hook-wait-detect", "timeout": 60}]}],
}}


GUARDED = "command -v set-hook-rule-refresh >/dev/null 2>&1 || exit 0; exec set-hook-rule-refresh"
GUARDED_READ_RUN = "command -v set-hook-read-run >/dev/null 2>&1 || exit 0; exec set-hook-read-run"
GUARDED_POST_TOOL = "command -v set-hook-post-tool >/dev/null 2>&1 || exit 0; exec set-hook-post-tool"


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
    """rule-refresh-hook: the canonical check knows the new hook, so an up-to-date tree is not skipped.
    Since post-tool-hook-entry the PostToolUse leg is the one set-hook-post-tool command."""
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
    for event in ("SessionStart", "UserPromptSubmit"):
        cmds = [h["command"] for e in data[event] for h in e["hooks"]]
        assert cmds.count(GUARDED) == 1, event
    post = [h["command"] for e in data["PostToolUse"] for h in e["hooks"]]
    assert post.count(GUARDED_POST_TOOL) == 1 and GUARDED not in post and GUARDED_READ_RUN not in post
    first = settings.read_text()
    deploy(tree, tmp_path)
    assert settings.read_text() == first


def test_the_deployed_command_is_a_no_op_where_the_program_is_missing_w6(tmp_path):
    tree = tmp_path / "t"
    (tree / ".claude").mkdir(parents=True)
    deploy(tree, tmp_path)
    data = json.loads((tree / ".claude" / "settings.json").read_text())["hooks"]
    cmd = next(h["command"] for e in data["SessionStart"] for h in e["hooks"] if "rule-refresh" in h["command"])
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
    assert cmds.count(GUARDED) == 2 and cmds.count(GUARDED_POST_TOOL) == 1 and "set-hook-rule-refresh" not in cmds


def test_set_cores_own_settings_shape_gets_no_twin_on_a_second_deploy_w7(tmp_path):
    src = json.loads((REPO / ".claude" / "settings.json").read_text())
    post = src["hooks"]["PostToolUse"]
    first_matcherless = next(e for e in post if not e.get("matcher"))
    assert any("set-hook-post-tool" in h["command"] for h in first_matcherless["hooks"])
    tree = tmp_path / "t"
    (tree / ".claude").mkdir(parents=True)
    settings = tree / ".claude" / "settings.json"
    src["hooks"]["Stop"][0]["hooks"].append({"type": "command", "command": "set-hook-stop"})  # force the merge
    settings.write_text(json.dumps(src))
    deploy(tree, tmp_path)
    cmds = commands(settings)
    assert sum("rule-refresh" in c for c in cmds) == 2  # SessionStart and UserPromptSubmit, no twin
    assert sum("post-tool" in c for c in cmds) == 1 and sum("read-run" in c for c in cmds) == 0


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
            kept = [h for h in entry["hooks"] if h["command"] not in (GUARDED, GUARDED_POST_TOOL)]
            original = base["hooks"][event][i]["hooks"]
            assert kept == original, (event, i)
        assert [e.get("matcher") for e in entries] == [e.get("matcher") for e in base["hooks"][event]]
    assert commands(settings).count(GUARDED) == 2
    assert commands(settings).count(GUARDED_POST_TOOL) == 1


def _fresh_tree(tmp_path):
    tree = tmp_path / "t"
    (tree / ".claude").mkdir(parents=True)
    return tree, tree / ".claude" / "settings.json"


def test_a_fresh_tree_gets_the_one_post_tool_command_and_neither_old_one(tmp_path):
    """post-tool-hook-entry: one PostToolUse command replaces the rule-refresh and read-run pair."""
    tree, settings = _fresh_tree(tmp_path)
    deploy(tree, tmp_path)
    post = [h["command"] for e in json.loads(settings.read_text())["hooks"]["PostToolUse"] for h in e["hooks"]]
    assert post == [GUARDED_POST_TOOL]


def test_a_tree_with_the_old_two_commands_is_migrated_to_exactly_one(tmp_path):
    """The two framework commands go, the one comes, in the same matcher-less entry; hand-authored hooks stay in place."""
    tree, settings = _fresh_tree(tmp_path)
    deploy(tree, tmp_path)
    data = json.loads(settings.read_text())
    data["hooks"]["PostToolUse"] = [
        {"hooks": [{"type": "command", "command": "my-first"},
                   {"type": "command", "command": GUARDED, "timeout": 5},
                   {"type": "command", "command": "my-middle"},
                   {"type": "command", "command": GUARDED_READ_RUN, "timeout": 5},
                   {"type": "command", "command": "my-last"}]},
        {"matcher": "Edit", "hooks": [{"type": "command", "command": "my-lint"}]}]
    settings.write_text(json.dumps(data))
    assert deploy(tree, tmp_path).returncode == 0
    after = json.loads(settings.read_text())["hooks"]["PostToolUse"]
    flat = [h["command"] for e in after for h in e["hooks"]]
    assert flat.count(GUARDED_POST_TOOL) == 1 and GUARDED not in flat and GUARDED_READ_RUN not in flat
    first = next(e for e in after if not e.get("matcher"))
    assert [h["command"] for h in first["hooks"] if h["command"] != GUARDED_POST_TOOL] == ["my-first", "my-middle", "my-last"]
    assert GUARDED_POST_TOOL in [h["command"] for h in first["hooks"]]  # the same matcher-less entry
    assert any(e.get("matcher") == "Edit" and [h["command"] for h in e["hooks"]] == ["my-lint"] for e in after)
    assert commands(settings).count(GUARDED) == 2  # only the SessionStart and UserPromptSubmit legs remain
    kept = settings.read_text()
    deploy(tree, tmp_path)
    assert settings.read_text() == kept  # the second run is a no-op


def test_a_hand_authored_post_tool_command_survives_a_fresh_deploy_in_place(tmp_path):
    tree, settings = _fresh_tree(tmp_path)
    base = json.loads(json.dumps(PREVIOUS_BASE))
    base["hooks"]["PostToolUse"] = [{"hooks": [{"type": "command", "command": "my-heartbeat"}]},
                                    {"matcher": "Edit", "hooks": [{"type": "command", "command": "my-lint"}]}]
    settings.write_text(json.dumps(base))
    deploy(tree, tmp_path)
    after = json.loads(settings.read_text())["hooks"]["PostToolUse"]
    assert [h["command"] for h in after[0]["hooks"]] == ["my-heartbeat", GUARDED_POST_TOOL]
    assert after[1] == {"matcher": "Edit", "hooks": [{"type": "command", "command": "my-lint"}]}
    first = settings.read_text()
    deploy(tree, tmp_path)
    assert settings.read_text() == first


def test_the_post_tool_command_is_a_no_op_where_the_program_is_missing(tmp_path):
    tree, settings = _fresh_tree(tmp_path)
    deploy(tree, tmp_path)
    cmd = next(c for c in commands(settings) if "post-tool" in c)
    assert cmd == GUARDED_POST_TOOL
    proc = subprocess.run(["/bin/sh", "-c", cmd], capture_output=True, text=True, env={"PATH": "/nonexistent"}, input="{}")
    assert proc.returncode == 0 and proc.stdout == "" and proc.stderr == ""


# -- post-tool-hook-entry: the migration's edge cases -------------------------------------------

def _migrate(tmp_path, post_tool_use, quiet=True):
    tree, settings = _fresh_tree(tmp_path)
    deploy(tree, tmp_path)
    data = json.loads(settings.read_text())
    data["hooks"]["PostToolUse"] = post_tool_use
    settings.write_text(json.dumps(data))
    if quiet:
        proc = deploy(tree, tmp_path)
    else:
        env = {"PATH": "/usr/bin:/bin", "HOME": str(tmp_path), "XDG_STATE_HOME": str(tmp_path / "state")}
        proc = subprocess.run(["bash", str(REPO / "bin" / "set-deploy-hooks"), str(tree)], capture_output=True, text=True,
                              env=env, timeout=60)
    assert proc.returncode == 0, proc.stderr
    after = json.loads(settings.read_text())["hooks"]["PostToolUse"]
    return tree, settings, after, proc


def _flat(entries):
    return [h["command"] for e in entries for h in e["hooks"]]


@pytest.mark.parametrize("old", [GUARDED, GUARDED_READ_RUN])
def test_only_one_old_command_present_is_replaced_by_the_one(tmp_path, old):
    _tree, settings, after, _ = _migrate(tmp_path, [{"hooks": [{"type": "command", "command": "mine"},
                                                               {"type": "command", "command": old, "timeout": 5}]}])
    assert _flat(after) == ["mine", GUARDED_POST_TOOL]
    first = settings.read_text()
    deploy(settings.parent.parent, tmp_path)
    assert settings.read_text() == first


def test_the_old_two_in_different_entries_are_both_removed_and_the_empty_entry_dropped(tmp_path):
    _t, _s, after, _ = _migrate(tmp_path, [
        {"hooks": [{"type": "command", "command": GUARDED, "timeout": 5}]},
        {"hooks": [{"type": "command", "command": "mine"}, {"type": "command", "command": GUARDED_READ_RUN, "timeout": 5}]}])
    assert _flat(after) == ["mine", GUARDED_POST_TOOL]
    assert len(after) == 1  # the entry that held only an old command is gone


def test_an_old_command_inside_an_entry_with_a_matcher_is_removed_and_said_so(tmp_path):
    _t, _s, after, proc = _migrate(tmp_path, [
        {"matcher": "Bash", "hooks": [{"type": "command", "command": "mine-bash"},
                                      {"type": "command", "command": GUARDED, "timeout": 5}]},
        {"hooks": [{"type": "command", "command": GUARDED_READ_RUN, "timeout": 5}]}], quiet=False)
    bash_entry = next(e for e in after if e.get("matcher") == "Bash")
    assert [h["command"] for h in bash_entry["hooks"]] == ["mine-bash"]
    matcherless = next(e for e in after if not e.get("matcher"))
    assert [h["command"] for h in matcherless["hooks"]] == [GUARDED_POST_TOOL]
    assert GUARDED_POST_TOOL not in [h["command"] for h in bash_entry["hooks"]]
    assert "entry with a matcher" in proc.stdout


def test_the_one_command_already_present_next_to_the_old_ones_is_not_duplicated(tmp_path):
    _t, _s, after, _ = _migrate(tmp_path, [{"hooks": [
        {"type": "command", "command": GUARDED_POST_TOOL, "timeout": 5},
        {"type": "command", "command": GUARDED, "timeout": 5},
        {"type": "command", "command": GUARDED_READ_RUN, "timeout": 5}]}])
    assert _flat(after) == [GUARDED_POST_TOOL]


def test_auto_clear_leaves_the_old_two_in_place(tmp_path):
    """--auto-clear merges only the handoff hooks: its desired set lacks the one command, so nothing is migrated."""
    tree, settings = _fresh_tree(tmp_path)
    old = {"hooks": {"PostToolUse": [{"hooks": [{"type": "command", "command": GUARDED, "timeout": 5},
                                                {"type": "command", "command": GUARDED_READ_RUN, "timeout": 5}]}]}}
    settings.write_text(json.dumps(old))
    env = {"PATH": "/usr/bin:/bin", "HOME": str(tmp_path), "XDG_STATE_HOME": str(tmp_path / "state")}
    proc = subprocess.run(["bash", str(REPO / "bin" / "set-deploy-hooks"), "--auto-clear", "--quiet", str(tree)],
                          capture_output=True, text=True, env=env, timeout=60)
    assert proc.returncode == 0, proc.stderr
    post = _flat(json.loads(settings.read_text())["hooks"]["PostToolUse"])
    assert GUARDED in post and GUARDED_READ_RUN in post and GUARDED_POST_TOOL not in post
    assert any("handoff-arm" in c for c in post)  # the arm hook was added, proving the merge ran
