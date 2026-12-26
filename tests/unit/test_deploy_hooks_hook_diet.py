"""hook-diet: the three skill-tracking hooks are no longer deployed, and every deploy strips them.

`set-hook-skill`, `set-hook-activity` and `set-hook-stop` spawned a process on every prompt,
Skill call and Stop; the only readers of what they wrote are orchestration-era routes and the
git-bus MCP tools. Measured 2026-11-23: the fleet reads neither `.set/activity.json` nor
`.set/agents/*.skill`.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
DEPLOY = REPO / "bin" / "set-deploy-hooks"
RETIRED = {"set-hook-skill", "set-hook-activity", "set-hook-stop", ".claude/hooks/activity-track.sh"}

pytestmark = pytest.mark.skipif(shutil.which("jq") is None, reason="set-deploy-hooks requires jq")


def _commands(settings: Path) -> list[str]:
    data = json.loads(settings.read_text())
    return [h.get("command", "") for entries in data.get("hooks", {}).values()
            for e in entries for h in e.get("hooks", [])]


def _deploy(proj: Path, state: Path | None = None) -> subprocess.CompletedProcess:
    # HOME/XDG_STATE_HOME in a sandbox: no run of the script may touch the real home.
    state = Path(state or tempfile.mkdtemp(prefix="hook-diet-state-"))
    env = dict(os.environ, HOME=str(state), XDG_STATE_HOME=str(state))
    return subprocess.run([str(DEPLOY), str(proj)], check=True, capture_output=True, text=True,
                          timeout=60, env=env)


def test_a_fresh_project_gets_none_of_the_retired_hooks(tmp_path):
    out = _deploy(tmp_path)
    cmds = _commands(tmp_path / ".claude" / "settings.json")
    assert not RETIRED & set(cmds)
    assert "set-hook-waveboard" in cmds and "set-hook-question-relay" in cmds
    assert "settings backup:" not in out.stdout, "nothing existed to back up"


def test_an_old_project_is_stripped_and_keeps_its_own_hooks(tmp_path):
    (tmp_path / ".claude").mkdir()
    settings = tmp_path / ".claude" / "settings.json"
    settings.write_text(json.dumps({"hooks": {
        "UserPromptSubmit": [{"matcher": "", "hooks": [
            {"type": "command", "command": "set-hook-skill", "timeout": 5},
            {"type": "command", "command": "own-prompt-hook"}]}],
        "PreToolUse": [
            {"matcher": "Skill", "hooks": [{"type": "command", "command": "set-hook-activity", "timeout": 5}]},
            {"matcher": "Bash", "hooks": [{"type": "command", "command": ".claude/hooks/activity-track.sh"},
                                          {"type": "command", "command": "own-firewall"}]},
            {"matcher": "AskUserQuestion", "hooks": [{"type": "command", "command": "set-hook-question-relay"}]}],
        "Stop": [{"matcher": "", "hooks": [
            {"type": "command", "command": "set-hook-stop", "timeout": 5},
            {"type": "command", "command": "set-hook-waveboard", "timeout": 15},
            {"type": "command", "command": "set-hook-wait-detect", "timeout": 60}]}],
    }}))
    out = _deploy(tmp_path)
    cmds = _commands(settings)
    assert not RETIRED & set(cmds), cmds
    assert {"own-prompt-hook", "own-firewall", "set-hook-waveboard"} <= set(cmds)
    # The Skill entry held only a retired hook, so the whole entry is gone.
    pre = json.loads(settings.read_text())["hooks"]["PreToolUse"]
    assert [e["matcher"] for e in pre] == ["Bash", "AskUserQuestion", "Grep|Glob"]
    assert "retired skill-tracking" in out.stdout


def test_a_canonical_project_with_a_retired_hook_is_not_left_alone(tmp_path):
    # Every base hook present: the early "already canonical" return must not skip the strip.
    _deploy(tmp_path)
    settings = tmp_path / ".claude" / "settings.json"
    data = json.loads(settings.read_text())
    data["hooks"]["Stop"][0]["hooks"].insert(0, {"type": "command", "command": "set-hook-stop"})
    settings.write_text(json.dumps(data))
    _deploy(tmp_path)
    assert "set-hook-stop" not in _commands(settings)


def test_a_second_run_is_a_no_op(tmp_path):
    _deploy(tmp_path)
    settings = tmp_path / ".claude" / "settings.json"
    before = settings.read_text()
    _deploy(tmp_path)
    assert settings.read_text() == before


def test_an_updated_settings_file_is_backed_up_outside_the_tree(tmp_path):
    """The base branch's backup lands outside the tree and holds the PRE-merge content."""
    (tmp_path / ".claude").mkdir()
    settings = tmp_path / ".claude" / "settings.json"
    pre = json.dumps({"hooks": {"UserPromptSubmit": [{"matcher": "", "hooks": [
        {"type": "command", "command": "own-prompt-hook"}]}]}})
    settings.write_text(pre)
    state = Path(tempfile.mkdtemp(prefix="hook-diet-state-"))
    out = _deploy(tmp_path, state=state).stdout
    assert not list(tmp_path.rglob("*.bak")), "no backup may sit in the project tree"
    [line] = [l for l in out.splitlines() if "settings backup:" in l]
    path = Path(line.split("settings backup:", 1)[1].strip())
    assert path.is_file() and path.read_text() == pre, "the backup holds the PRE-merge content"
    key = str(tmp_path).replace("/", "-").lstrip("-")
    assert path.parent == state / "set-core" / "settings-backup" / key
    assert re.fullmatch(r"settings\.json\.\d{8}T\d{6}Z", path.name), path.name


def test_b336_dry_run_plans_hook_additions_removals_and_up_to_date_without_writing(tmp_path):
    """B-336: set-deploy-hooks --dry-run and set-project init --dry-run report exact hook
    additions/removals (or up to date) while leaving .claude/settings.json untouched."""
    import hashlib

    state = tmp_path / "state"
    proj = tmp_path / "proj"
    proj.mkdir()
    env = dict(os.environ, HOME=str(state), XDG_STATE_HOME=str(state), SET_CONFIG_DIR=str(state / "cfg"))

    # 1) No settings.json yet -> dry-run reports "would create" + commands, creates nothing
    res = subprocess.run([str(DEPLOY), "--dry-run", str(proj)], check=True, capture_output=True, text=True, env=env)
    assert "would create" in res.stdout
    assert "set-hook-question-relay" in res.stdout
    assert not (proj / ".claude").exists()

    # 2) Partial settings.json with a missing framework hook and a retired hook
    (proj / ".claude").mkdir()
    settings = proj / ".claude" / "settings.json"
    settings.write_text(json.dumps({"hooks": {
        "Stop": [{"matcher": "", "hooks": [{"type": "command", "command": "set-hook-stop"}]}],
    }}))
    before_sha = hashlib.sha256(settings.read_bytes()).hexdigest()

    res2 = subprocess.run([str(DEPLOY), "--dry-run", str(proj)], check=True, capture_output=True, text=True, env=env)
    assert "would add" in res2.stdout and "set-hook-waveboard" in res2.stdout
    assert "would remove" in res2.stdout and "set-hook-stop" in res2.stdout
    assert hashlib.sha256(settings.read_bytes()).hexdigest() == before_sha
    assert not (state / "set-core" / "settings-backup").exists()

    # 3) Through `set-project init --dry-run` on a git repo with the same partial settings.json
    subprocess.run(["git", "-C", str(proj), "init", "-q"], check=True)
    res_init = subprocess.run([str(REPO / "bin" / "set-project"), "init", "--dry-run"],
                              cwd=str(proj), capture_output=True, text=True, env=env, timeout=60)
    assert res_init.returncode == 0, res_init.stderr
    assert "would add" in res_init.stdout and "set-hook-waveboard" in res_init.stdout
    assert hashlib.sha256(settings.read_bytes()).hexdigest() == before_sha

    # 4) Custom timeout on an existing framework hook is reported as "would change"
    settings.write_text(json.dumps({"hooks": {
        "Stop": [{"matcher": "", "hooks": [
            {"type": "command", "command": "set-hook-waveboard", "timeout": 99},
        ]}],
    }}))
    res_chg = subprocess.run([str(DEPLOY), "--dry-run", str(proj)], check=True, capture_output=True, text=True, env=env)
    assert "would change Stop: set-hook-waveboard" in res_chg.stdout

    # 5) Empty (0-byte) settings.json is treated like missing in both dry-run and real deploy
    settings.write_text("")
    res_empty = subprocess.run([str(DEPLOY), "--dry-run", str(proj)], check=True, capture_output=True, text=True, env=env)
    assert "would create" in res_empty.stdout
    assert settings.read_text() == ""

    # 6) Invalid JSON in settings.json warns and finishes init --dry-run summary (no set -e abort)
    settings.write_text("{not valid json")
    res_bad = subprocess.run([str(REPO / "bin" / "set-project"), "init", "--dry-run"],
                             cwd=str(proj), capture_output=True, text=True, env=env, timeout=60)
    assert res_bad.returncode == 0, res_bad.stderr
    combined_bad = res_bad.stdout + res_bad.stderr
    assert "Failed to plan hooks" in combined_bad
    assert "with warnings" in combined_bad
    assert settings.read_text() == "{not valid json"

    # 7) After real deploy (over an empty file too), dry-run reports up to date and leaves checksum unchanged
    settings.write_text("")
    _deploy(proj, state=state)
    canon_sha = hashlib.sha256(settings.read_bytes()).hexdigest()
    res3 = subprocess.run([str(DEPLOY), "--dry-run", str(proj)], check=True, capture_output=True, text=True, env=env)
    assert "up to date" in res3.stdout
    assert hashlib.sha256(settings.read_bytes()).hexdigest() == canon_sha

