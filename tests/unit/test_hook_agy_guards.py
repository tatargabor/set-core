"""`set-hook-agy-guards`: the Claude command guards, answered in agy's protocol (change work-routing)."""

import ast
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
HOOK = ROOT / "bin" / "set-hook-agy-guards"
SESSION_HOOK = ROOT / "bin" / "set-hook-agy-session"

FAKE_DEVKIT = """
import fs from "node:fs";
const c = JSON.parse(fs.readFileSync(0, "utf8")).tool_input.command;
const say = (d) => process.stdout.write(JSON.stringify(
  { hookSpecificOutput: { permissionDecision: d, permissionDecisionReason: "guard-reason" } }));
if (c.includes("--force")) say("ask");
else if (c.includes("--denied")) say("deny");
else if (c.includes("--crash")) process.exit(3);
else if (c.includes("--slow")) setTimeout(() => {}, 20000);
"""


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout


def wire(repo: Path, program: str) -> None:
    (repo / ".claude").mkdir(exist_ok=True)
    (repo / ".claude" / "settings.json").write_text(json.dumps({"hooks": {"PreToolUse": [
        {"matcher": "Bash", "hooks": [{"type": "command", "command": program}]}]}}))


@pytest.fixture
def box(tmp_path):
    """A repository, a home with a fake devkit guard, and nothing of the real machine."""
    home, repo = tmp_path / "home", tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q")
    git(repo, "config", "user.email", "t@example.com")
    git(repo, "config", "user.name", "t")
    (repo / "seed").write_text("seed\n")
    git(repo, "add", "seed")
    git(repo, "commit", "-qm", "seed")
    kit = home / "kit"
    (kit / "hooks").mkdir(parents=True)
    (kit / "hooks" / "bash-guard.mjs").write_text(FAKE_DEVKIT)
    plugins = home / ".claude" / "plugins"
    plugins.mkdir(parents=True)
    (plugins / "installed_plugins.json").write_text(json.dumps({"plugins": {"aiplus-devkit@x": [
        {"installPath": str(kit), "version": "1.0.0", "projectPath": "/elsewhere"}]}}))
    env = {**os.environ, "HOME": str(home), "XDG_DATA_HOME": str(home / "data"),
           "SET_CHECKOUT_GUARD_STATE_DIR": str(tmp_path)}
    return {"home": home, "repo": repo, "env": env, "plugins": plugins}


def call(box, command, *, event="PreToolUse", conversation="c1", tool="run_command", args=None, env=None):
    payload = {"hookEventName": event, "conversationId": conversation, "cwd": str(box["repo"]),
               "toolCall": {"name": tool, "args": {"CommandLine": command, **(args or {})}}}
    res = subprocess.run([str(HOOK)], input=json.dumps(payload), capture_output=True, text=True, timeout=40,
                         env={**box["env"], **(env or {})})
    assert res.returncode == 0, res.stderr
    return res.stdout


def refusal(out: str) -> str:
    answer = json.loads(out)
    assert answer["decision"] == "deny"
    return answer["reason"]


def next_step(box, conversation="c1") -> str:
    """What the session hook tells the model at its next step."""
    payload = {"hookEventName": "PreInvocation", "conversationId": conversation, "cwd": str(box["repo"]),
               "invocationNum": 3}
    res = subprocess.run([str(SESSION_HOOK)], input=json.dumps(payload), capture_output=True, text=True, timeout=40,
                         env={**box["env"], "SET_AGY_HOOK_PID": str(os.getpid())})
    steps = json.loads(res.stdout).get("injectSteps") or []
    return " ".join(s["systemMessage"]["systemMessage"] for s in steps)


needs_node = pytest.mark.skipif(not shutil.which("node"), reason="the devkit guard needs node")


def test_an_ordinary_command_prints_nothing(box):
    assert call(box, "ls -la && git status") == ""


def test_another_tool_is_not_this_hooks_business(box):
    (box["repo"] / "theirs").write_text("x\n")
    assert call(box, "git add -A", tool="view_file") == ""


def test_a_sweeping_add_is_refused_with_the_checkout_guards_reason(box):
    (box["repo"] / "theirs").write_text("x\n")
    assert "git add" in refusal(call(box, "git add -A"))


def test_a_commit_that_would_carry_foreign_staged_work_is_refused(box):
    (box["repo"] / "theirs").write_text("x\n")
    git(box["repo"], "add", "theirs")
    assert "theirs" in refusal(call(box, "git commit -m mine"))


def test_a_sessions_own_staged_file_is_its_own(box):
    (box["repo"] / "mine").write_text("x\n")
    assert call(box, "git add mine") == ""
    git(box["repo"], "add", "mine")
    assert call(box, "git add mine", event="PostToolUse") == ""
    assert call(box, "git commit -m mine") == ""
    assert "mine" in refusal(call(box, "git commit -m mine", conversation="c2"))


def test_the_commands_own_folder_is_used(box, tmp_path):
    (box["repo"] / "sub").mkdir()
    (box["repo"] / "theirs").write_text("x\n")
    git(box["repo"], "add", "theirs")
    outside = {**box, "repo": tmp_path}
    assert call(outside, "git commit -m mine") == ""
    assert "theirs" in refusal(call(outside, "git commit -m mine", args={"Cwd": str(box["repo"] / "sub")}))


@needs_node
def test_a_question_becomes_a_refusal_that_names_the_owner(box):
    reason = refusal(call(box, "git push --force"))
    assert "guard-reason" in reason and "owner" in reason


@needs_node
def test_a_deny_on_stdout_is_a_refusal(box):
    assert refusal(call(box, "x --denied")) == "guard-reason"


@needs_node
def test_the_projects_own_devkit_version_is_preferred(box):
    other = box["home"] / "kit2"
    (other / "hooks").mkdir(parents=True)
    (other / "hooks" / "bash-guard.mjs").write_text("")
    entries = [{"installPath": str(box["home"] / "kit"), "version": "1.0.0", "projectPath": str(box["repo"])},
               {"installPath": str(other), "version": "9.0.0", "projectPath": "/elsewhere"}]
    (box["plugins"] / "installed_plugins.json").write_text(json.dumps({"plugins": {"aiplus-devkit@x": entries}}))
    assert "guard-reason" in refusal(call(box, "git push --force"))


def test_the_leak_hook_runs_only_where_the_project_wired_it(box):
    guard = box["home"] / "x-hook-leakscan"
    guard.write_text("#!/bin/sh\necho leak-found >&2\nexit 2\n")
    guard.chmod(0o755)
    env = {"PATH": f"{box['home']}:{os.environ['PATH']}"}
    assert call(box, "git push", env=env) == ""
    wire(box["repo"], "x-hook-leakscan")
    assert refusal(call(box, "git push", env=env)) == "leak-found"


def test_the_fail_closed_gate_script_is_run_as_wired(box):
    text = (ROOT / "bin" / "set-leakscan").read_text()
    wire(box["repo"], ast.literal_eval(re.search(r"CLAUDE_GATE_COMMAND = (.+)", text).group(1)))
    gate = box["repo"] / ".claude" / "hooks" / "set-leakscan-gate"
    gate.parent.mkdir()
    gate.write_text("echo gate-refused >&2\nexit 2\n")
    assert refusal(call(box, "git push")) == "gate-refused"


@pytest.mark.parametrize("settings", ['{"hooks": {},}', '{"hooks": {"PreToolUse": [{"hooks": 5}]}}'])
def test_an_unreadable_settings_file_is_told_and_the_others_still_decide(box, settings):
    wire(box["repo"], "x")
    (box["repo"] / ".claude" / "settings.json").write_text(settings)
    (box["repo"] / "theirs").write_text("x\n")
    assert "git add" in refusal(call(box, "git add -A"))
    assert "leak scan: its configuration cannot be used" in next_step(box)


def test_a_devkit_without_its_guard_is_told(box):
    (box["home"] / "kit" / "hooks" / "bash-guard.mjs").unlink()
    assert call(box, "ls") == ""
    assert "irreversible commands: its configuration" in next_step(box)


def test_a_guard_that_prints_broken_text_does_not_drop_a_refusal(box):
    wire(box["repo"], "printf '\\377' >&2; exit 2 # leakscan")
    assert refusal(call(box, "git push"))


def test_a_second_kind_of_failure_is_told_too(box):
    wire(box["repo"], "exit 9 # leakscan")
    call(box, "ls")
    assert "exit code 9" in next_step(box)
    wire(box["repo"], "exit 8 # leakscan")
    call(box, "ls")
    assert "exit code 8" in next_step(box)


@needs_node
def test_a_crashed_guard_is_told_once_and_the_others_still_decide(box):
    (box["repo"] / "theirs").write_text("x\n")
    assert "git add" in refusal(call(box, "git add -A; x --crash"))
    told = next_step(box)
    assert "NOT checked" in told and "irreversible commands" in told
    assert call(box, "ls --crash") == ""
    assert next_step(box) == ""
    log = (box["home"] / "data" / "set-core" / "agy-sessions" / "guards.log").read_text()
    assert log.count("exit code 3") == 2


@needs_node
def test_a_slow_guard_lets_the_command_run_and_says_so(box):
    assert call(box, "x --slow", env={"SET_AGY_GUARD_TIMEOUT_S": "1"}) == ""
    assert "no answer in 1 s" in next_step(box)


def test_a_missing_guard_is_reported(box):
    wire(box["repo"], "gone-hook-leakscan")
    assert call(box, "git push") == ""
    assert "leak scan: ended with exit code 127" in next_step(box)


def test_broken_input_does_not_stop_work(box):
    res = subprocess.run([str(HOOK)], input="{", capture_output=True, text=True, timeout=20, env=box["env"])
    assert (res.returncode, res.stdout) == (0, "")


def test_the_installer_wires_both_events_and_keeps_foreign_entries(box):
    config = box["home"] / ".gemini" / "config"
    config.mkdir(parents=True)
    (config / "hooks.json").write_text(json.dumps({"somebody-elses": {"Stop": []}}))
    text = (ROOT / "install.sh").read_text()
    body = text[text.index("install_agy_guard_hooks() {"):]
    body = body[:body.index("\nPY\n}\n") + 6]
    subprocess.run(["bash", "-c", f"warn() {{ echo \"$1\" >&2; }}\n{body}\ninstall_agy_guard_hooks"], check=True,
                   env={**box["env"], "INSTALL_DIR": "/bin-dir"})
    data = json.loads((config / "hooks.json").read_text())
    assert "somebody-elses" in data and "set-core-disk-scan" in data
    disk_matcher = set(data["set-core-disk-scan"]["PreToolUse"][0]["matcher"].split("|"))
    assert {"run_command", "find_by_name", "find", "grep_search", "grep", "glob", "search_directory"} <= disk_matcher
    session = data["set-core-fleet-session"]
    assert (session["PreToolUse"][0]["matcher"], session["PreToolUse"][0]["hooks"][0]["timeout"]) == ("ask_question", 3600)
    assert session["Stop"][0]["timeout"] >= 60 and {"SessionStart", "PreInvocation", "PostToolUse"} <= set(session)
    guards = data["set-core-command-guards"]
    for event in ("PreToolUse", "PostToolUse"):
        assert guards[event][0]["matcher"] == "run_command"
        assert guards[event][0]["hooks"][0]["command"] == "/bin-dir/set-hook-agy-guards"
