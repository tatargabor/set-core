"""read-run-nudge: a deep session running single read-only lookups is reminded once, at that moment.

Every test injects the clock, the state directory and `which`, and uses tmp_path for the project;
none touches the real home."""
from __future__ import annotations

import io
import json
import os
import stat
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "lib"))

from set_orch import read_run as rr  # noqa: E402

BIG = 200_000


@pytest.fixture
def world(tmp_path, monkeypatch):
    project = tmp_path / "proj"
    (project / ".claude").mkdir(parents=True)
    monkeypatch.setenv("SET_CONFIG_DIR", str(tmp_path / "cfg"))
    for key in list(os.environ):
        if key.startswith("SETCORE_READ_RUN"):
            monkeypatch.delenv(key)

    class W:
        pass
    w = W()
    w.project, w.state, w.tmp = project, tmp_path / "state", tmp_path
    w.clock = [1000.0]
    w.which = lambda name: None
    w.transcript = tmp_path / "t.jsonl"
    w.set_context = lambda n: w.transcript.write_text(
        json.dumps({"message": {"usage": {"input_tokens": 1, "cache_creation_input_tokens": 2,
                                          "cache_read_input_tokens": n - 3}}}) + "\n")
    w.set_context(BIG)

    def fire(tool="Read", command=None, session="s1", agent=None, advance=10.0, transcript=True):
        w.clock[0] += advance
        event = {"hook_event_name": "PostToolUse", "session_id": session, "cwd": str(project),
                 "tool_name": tool, "tool_input": {"command": command} if command is not None else {"file_path": "f"}}
        if transcript:
            event["transcript_path"] = str(w.transcript)
        if agent:
            event["agent_id"] = agent
        return rr.handle(event, env=dict(os.environ, CLAUDE_PROJECT_DIR=str(project), HOME=str(tmp_path / "home")),
                         directory=w.state, now=w.clock[0], which=w.which)
    w.fire = fire
    w.ledger = lambda: [json.loads(x) for x in (w.state / "ledger.jsonl").read_text().splitlines()] \
        if (w.state / "ledger.jsonl").exists() else []
    return w


def ctx(out):
    return out["hookSpecificOutput"]["additionalContext"]


# -- classification ----------------------------------------------------------------------------

READ_ONLY = [
    "git log --oneline -5", "git status", "git diff HEAD~1", "git show abc", "cat x | grep y", "ls 2>/dev/null",
    "ls -la /tmp 2>&1", "sed -n 1,5p f", "grep -rn foo lib/", "head -20 f", "wc -l f", "curl -s http://x",
    "find . -name '*.py'", "ls > /dev/null", "echo hi >&2", "rg foo", "git log --grep=fix", "jq . x.json",
    "tail -n 5 f", "set-kb search words", "sac inbox", "stat f",
]
READ_ONLY += [
    "grep -rn docker lib/", "cat docker-compose.yml", 'grep "a > b" f', "echo a; ls", "cd d && git log -3",
    "git branch", "git branch --list 'feat*'", "git branch -a", 'grep "x|y" f | head -5', "git -C d log", "git --no-pager log",
    "FOO=1 git status", "curl -sL http://x", "curl -I http://x", "curl -X GET http://x", "find . -type f | wc -l",
    "ls $HOME", "git log | head 2>&1", "uniq f", "uniq -c f", "column -t f", "date +%s", "ps aux", "df -h", "uname -a", "id -u",
    "md5sum f", "sha256sum f", "zcat f.gz", "/bin/cat f", "/usr/bin/grep x f", "git remote -v", "git remote", "git worktree list",
    "git stash list", "git tag", "git tag -l 'v*'", "git tag --list", "git config --get user.name", "git branch --contains abc",
    "git branch --merged main", "sed -n '/error/p' f", "sed -n 1,5p f", "sed 's/one/two/' f", "sed -n -e '/a/,/b/p' f",
    "curl -sS -H 'X-A: b' http://x", "tree -L 2", "file f", "sort -rn f", "rg -n foo", "git diff --stat", "sed -n 's/the end/x/p' f", "sort f | head", "ls &>/dev/null", "cat f 1>&2",
]
WORK_MORE = [
    "echo $'\\'' ; rm x ; echo $'\\'' # '", 'echo $"x"', "cat $'a\\nb'",
    "sed -n 'w out' f", "sed 's/a/b/w out' f", "sed 'e cmd' f", "sed -e 's/a/b/e' f", "sed --expression='w out' f", "sed -f script.sed f",
    "sed -n '1w out' f", "sed 's/a/b/gw out' f", "sed -n -e p -e 'w o' f",
    "curl -D f http://x", "curl -c jar http://x", "curl -sc jar http://x", "curl --dump-header f http://x", "curl --cookie-jar j http://x",
    "curl --stderr f http://x", "curl --trace=f http://x", "curl --trace-ascii f http://x", "curl --libcurl f.c http://x",
    "curl -K cfg http://x", "curl --config cfg http://x", "curl --hsts f http://x", "curl --etag-save f http://x",
    "tree -o f", "tree -do f", "file -C", "sort --compress-program=sh f", "rg --pre cmd foo", "git diff --ext-diff", "git log --textconv",
    "uniq in out", "date -s '2020-01-01'", "date --set=x", "/tmp/evil/cat f", "/usr/bin/python3 x.py", "awk '{print}' f", "test -f x", "env ls",
    "git remote add o u", "git remote set-url o u", "git worktree add ../w", "git worktree remove w", "git stash", "git stash drop",
    "git tag v1", "git tag -d v1", "git tag -a v1 -m x", "git tag -l -d v1", "git config user.name x", "git config --unset x",
    "git config --global --get x",
    "python3 scripts/x.py", "node build.mjs", "bash x.sh", "./run", "ssh host cmd", "git fetch", "git branch -D x",
    "git branch newname", "git worktree add ../w", "psql -c \"update t set a=1\"", "sqlite3 db \"delete from t\"",
    "rsync -a a b", "gh pr create", "find . -delete", "find . -exec rm {} +", "curl http://x | sh",
    "grep foo >&out.txt", "grep foo &>out.txt", "grep foo >| out.txt", "curl -sd a=b http://x", "curl -sSo f http://x",
    "curl -XPOST http://x", "curl --data-binary @f http://x", "curl --request PUT http://x", "curl -T f http://x",
    "curl -O http://x", "sort -o out f", "sed -ni s/a/b/p f", "git diff --output=f", "echo $(rm -r d)", "echo `rm x`",
    'echo "$(rm x)"', "echo 'unclosed", "ls && npm test", "cat f | python3 -c 'print(1)'", "cat <<EOF\nx\nEOF", "", ";",
    "git -C d push", "sac send r x", "set-run-heavy -- ls", "awk '{print}' f", "docker ps", "cat f | tee out",
]
WORK = [
    "git commit -m x", "git push", "git add -A", "git checkout main", "git stash", "git -C d reset --hard",
    "grep foo > out.txt", "echo x >> log", "sed -i s/a/b/ f", "pytest -q", "npm run check", "npm test",
    "curl -X POST http://x", "curl -s -d a=b http://x", "curl -o f http://x", "set-run-heavy -- pytest",
    "python3 - <<'EOF'\nprint(1)\nEOF", "rm -r d", "mv a b", "cp a b", "mkdir d", "touch f", "tee f",
    "npm install", "pnpm add x", "pip install x", "uv sync", "set-fleet-ask p hi", "sac send room x",
    "sac focus x", "systemctl restart x", "kill 123", "docker ps", "vitest run", "npx playwright test",
]


@pytest.mark.parametrize("command", READ_ONLY)
def test_read_only_bash(command):
    assert rr.is_read_only({"tool_name": "Bash", "tool_input": {"command": command}})


@pytest.mark.parametrize("command", WORK + WORK_MORE)
def test_work_bash(command):
    assert not rr.is_read_only({"tool_name": "Bash", "tool_input": {"command": command}})


@pytest.mark.parametrize("tool,expected", [("Read", True), ("Grep", True), ("Glob", True), ("Edit", False),
                                           ("Write", False), ("Agent", False), ("Skill", False),
                                           ("mcp__x__y", False), ("AskUserQuestion", False)])
def test_other_tools(tool, expected):
    assert rr.is_read_only({"tool_name": tool, "tool_input": {}}) is expected


def test_bash_without_a_command_is_not_read_only():
    assert not rr.is_read_only({"tool_name": "Bash", "tool_input": {}})


@pytest.mark.parametrize("tool_input", ["ls", ["ls"], 5, None, {"command": ["ls"]}, {"command": None}])
def test_a_tool_input_that_is_not_a_command_dict_is_not_read_only(tool_input):
    assert rr.is_read_only({"tool_name": "Bash", "tool_input": tool_input}) is False
    assert rr.is_read_only({"tool_name": "Read", "tool_input": tool_input}) is True


def test_a_non_dict_tool_input_does_not_break_the_hook(world):
    for _ in range(3):
        world.clock[0] += 10
        out = rr.handle({"hook_event_name": "PostToolUse", "session_id": "s1", "cwd": str(world.project),
                         "tool_name": "Bash", "tool_input": "ls", "transcript_path": str(world.transcript)},
                        env={"CLAUDE_PROJECT_DIR": str(world.project)}, directory=world.state, now=world.clock[0])
        assert out is None
    assert rr.load_state(rr.state_path("s1", "", world.state))["run"] == 0


# -- firing ------------------------------------------------------------------------------------

def test_three_single_reads_at_a_large_context_fire_once(world):
    assert world.fire() is None and world.fire() is None
    out = world.fire()
    assert out["hookSpecificOutput"]["hookEventName"] == "PostToolUse"
    assert set(out) == {"hookSpecificOutput"} and set(out["hookSpecificOutput"]) == {"hookEventName", "additionalContext"}
    assert "3 calls" in ctx(out) and "200k tokens" in ctx(out) and "Carry on with the task." in ctx(out)
    assert world.fire() is None  # the counter reset and the cooldown holds


def test_below_the_context_floor_nothing_fires(world):
    world.set_context(1000)
    assert [world.fire() for _ in range(6)] == [None] * 6
    assert world.ledger() == []


def test_an_edit_in_between_resets_the_run(world):
    world.fire()
    world.fire()
    world.fire("Edit")
    assert world.fire() is None and world.fire() is None
    assert world.fire() is not None


def test_a_test_run_in_between_resets_the_run(world):
    world.fire()
    world.fire()
    world.fire("Bash", "pytest -q")
    assert world.fire() is None


def test_two_events_within_1_5_seconds_count_as_one_step(world):
    world.fire()
    world.fire()
    assert world.fire(advance=0.5) is None  # batched with the previous: still 2 steps
    assert world.fire(advance=0.5) is None
    assert world.fire() is not None  # a third separate step


def test_a_write_batched_with_reads_breaks_the_run(world):
    world.fire()
    world.fire()
    assert world.fire("Edit", advance=0.2) is None
    assert world.fire(advance=5) is None


def test_cooldown_holds_for_twelve_calls(world):
    for _ in range(3):
        out = world.fire()
    assert out is not None
    fired = [world.fire() is not None for _ in range(12)]
    assert fired[:11] == [False] * 11 and fired[11] is True  # the 12th call after the reminder may fire again


def test_the_threshold_is_configurable_by_env(world, monkeypatch):
    monkeypatch.setenv("SETCORE_READ_RUN_MIN_RUN", "2")
    world.fire()
    assert world.fire() is not None


def test_the_context_floor_is_configurable_by_env(world, monkeypatch):
    world.set_context(1000)
    monkeypatch.setenv("SETCORE_READ_RUN_MIN_CONTEXT_TOKENS", "1")
    world.fire()
    world.fire()
    assert world.fire() is not None


def test_the_project_config_file_sets_a_threshold(world):
    cfg = world.tmp / "cfg" / "projects"
    cfg.mkdir(parents=True)
    (cfg / "proj.json").write_text(json.dumps({"read_run.min_run": 2}))
    world.fire()
    assert world.fire() is not None


# -- context sources ---------------------------------------------------------------------------

def _snapshot(world, session, tokens, at):
    d = world.project / ".set" / "handoff"
    d.mkdir(parents=True)
    stamp = datetime.fromtimestamp(at, timezone.utc).isoformat().replace("+00:00", "Z")
    (d / f".context-tokens-{rr._session8(session)}").write_text(json.dumps({"updatedAt": stamp, "totalInputTokens": tokens}))


def test_the_fresh_snapshot_gives_the_context(world):
    world.set_context(1000)  # the transcript would say "small"
    _snapshot(world, "sess-1234-abcd", 300_000, 1000.0 + 25)
    world.fire(session="sess-1234-abcd")
    world.fire(session="sess-1234-abcd")
    out = world.fire(session="sess-1234-abcd")
    assert "300k tokens" in ctx(out)


def test_a_stale_snapshot_falls_back_to_the_transcript(world):
    _snapshot(world, "sess-1234-abcd", 1_000_000, 1000.0 - 500)
    world.fire(session="sess-1234-abcd")
    world.fire(session="sess-1234-abcd")
    assert "200k tokens" in ctx(world.fire(session="sess-1234-abcd"))


def test_the_transcript_tail_is_read_backwards_and_partial_first_line_ignored(world):
    filler = json.dumps({"type": "user", "text": "x" * 1000}) + "\n"
    old = json.dumps({"message": {"usage": {"input_tokens": 999_000}}}) + "\n"
    new = json.dumps({"message": {"usage": {"input_tokens": 10, "cache_read_input_tokens": 220_000}}}) + "\n"
    world.transcript.write_text(old + filler * 400 + new + filler)  # > 256 KB: `old` is outside the tail
    assert rr._tokens_from_transcript(str(world.transcript)) == 220_010


def test_no_context_source_means_no_reminder(world):
    assert [world.fire(transcript=False) for _ in range(5)] == [None] * 5
    world.transcript.write_text("not json\n")
    assert rr._tokens_from_transcript(str(world.transcript)) is None


def test_the_lookup_runs_only_when_the_run_reaches_the_threshold(world, monkeypatch):
    calls = []
    monkeypatch.setattr(rr, "context_tokens", lambda *a: calls.append(1) or BIG)
    world.fire()
    world.fire()
    assert calls == []
    world.fire()
    assert calls == [1]


def test_a_low_context_is_not_looked_up_again_until_the_skip_window_has_passed(world, monkeypatch):
    calls = []
    monkeypatch.setattr(rr, "context_tokens", lambda *a: calls.append(1) or 10)
    for _ in range(12):  # lookup at call 3, then SKIP_LOOKUP_CALLS (10) calls without one
        world.fire()
    assert len(calls) == 1
    world.fire()  # call 13: the window has passed
    assert len(calls) == 2
    assert rr.SKIP_LOOKUP_CALLS == 10


def test_a_missing_or_oversized_transcript_gives_no_reminder_and_no_crash(world):
    assert rr._tokens_from_transcript(str(world.tmp / "nope.jsonl")) is None
    assert rr._tokens_from_transcript("") is None and rr._tokens_from_transcript(None) is None
    line = json.dumps({"message": {"usage": {"input_tokens": BIG}}, "pad": "x" * (rr.TAIL_BYTES + 10)})
    world.transcript.write_text(line + "\n")  # one line longer than the tail: its start is cut off
    assert rr._tokens_from_transcript(str(world.transcript)) is None
    assert [world.fire() for _ in range(4)] == [None] * 4
    (world.tmp / "empty.jsonl").write_text("")
    assert rr._tokens_from_transcript(str(world.tmp / "empty.jsonl")) is None


# -- the text ----------------------------------------------------------------------------------

def test_check_runner_is_named_only_when_its_agent_file_exists(world):
    world.fire()
    world.fire()
    assert "`sonnet` Explore" in ctx(world.fire())
    (world.project / ".claude" / "agents").mkdir()
    (world.project / ".claude" / "agents" / "check-runner.md").write_text("x")
    for _ in range(12):
        world.fire("Edit")
    world.fire()
    world.fire()
    assert "`check-runner`" in ctx(world.fire())


def test_the_glm_line_appears_only_when_the_tool_is_on_path(world):
    assert "set-glm-read" not in rr.reminder_text(3, BIG, str(world.project), which=lambda n: None)
    assert "set-glm-read" in rr.reminder_text(3, BIG, str(world.project), which=lambda n: "/x/" + n)


def test_the_reminder_is_short_and_does_not_tell_the_agent_to_stop(world):
    text = rr.reminder_text(12, 999_999, str(world.project), which=lambda n: "/x")
    assert len(text) < 600
    assert "ask the user" not in text.lower() and "stop" not in text.lower()


# -- kill switch, isolation, robustness --------------------------------------------------------

def test_the_env_kill_switch(world, monkeypatch):
    monkeypatch.setenv("SETCORE_READ_RUN", "off")
    assert [world.fire() for _ in range(5)] == [None] * 5
    assert world.ledger() == []


def test_the_project_kill_switch(world):
    cfg = world.tmp / "cfg" / "projects"
    cfg.mkdir(parents=True)
    (cfg / "proj.json").write_text(json.dumps({"read_run": "off"}))
    assert [world.fire() for _ in range(5)] == [None] * 5


def _machine_config(world, data):
    (world.tmp / "cfg").mkdir(exist_ok=True)
    (world.tmp / "cfg" / "config.json").write_text(data if isinstance(data, str) else json.dumps(data))


@pytest.mark.parametrize("word", ["off", "OFF", " Off ", "0", "false", "False", "no", "NO"])
def test_the_machine_config_kill_switch_and_its_spellings_write_nothing(world, word):
    _machine_config(world, {"read_run": word})
    assert [world.fire() for _ in range(5)] == [None] * 5
    assert not world.state.exists()  # no state dir, no lock, no ledger


def test_json_false_and_zero_in_the_config_also_switch_it_off(world):
    for value in (False, 0):
        _machine_config(world, {"read_run": value})
        assert rr.settings(str(world.project)) is None


def test_other_values_leave_it_on(world):
    for value in ("on", "yes", "1", True, ""):
        _machine_config(world, {"read_run": value})
        assert rr.settings(str(world.project)) is not None, value


def test_a_project_value_overrides_the_machine_value_both_ways(world):
    (world.tmp / "cfg" / "projects").mkdir(parents=True)
    _machine_config(world, {"read_run": "off"})
    (world.tmp / "cfg" / "projects" / "proj.json").write_text(json.dumps({"read_run": "on"}))
    assert rr.settings(str(world.project)) is not None
    _machine_config(world, {"read_run": "on"})
    (world.tmp / "cfg" / "projects" / "proj.json").write_text(json.dumps({"read_run": "off"}))
    assert rr.settings(str(world.project)) is None


@pytest.mark.parametrize("content", ["{not json", "[]", '"off"', "\xff\xfe"])
def test_a_machine_config_that_exists_but_cannot_be_read_disables_the_hook(world, content):
    (world.tmp / "cfg").mkdir(exist_ok=True)
    (world.tmp / "cfg" / "config.json").write_bytes(content.encode("latin-1"))
    assert rr.settings(str(world.project)) is None  # fail closed
    assert [world.fire() for _ in range(5)] == [None] * 5
    assert not world.state.exists()


def test_an_unreadable_project_file_disables_the_hook_even_when_the_machine_file_is_fine(world):
    (world.tmp / "cfg" / "projects").mkdir(parents=True)
    _machine_config(world, {})
    (world.tmp / "cfg" / "projects" / "proj.json").write_text("{broken")
    assert rr.settings(str(world.project)) is None


def test_a_missing_config_leaves_the_defaults(world):
    assert rr.settings(str(world.project)) == rr.DEFAULTS


def _run_wrapper(world, extra_env=None, session="w"):
    env = {k: v for k, v in os.environ.items() if not k.startswith("SETCORE_READ_RUN")}
    env.update(XDG_STATE_HOME=str(world.tmp / "xdg"), CLAUDE_PROJECT_DIR=str(world.project),
               SET_CONFIG_DIR=str(world.tmp / "cfg"), HOME=str(world.tmp / "home"))
    env.update(extra_env or {})
    return subprocess.run([str(REPO / "bin" / "set-hook-read-run")], capture_output=True, text=True, env=env,
                          input=json.dumps({"hook_event_name": "PostToolUse", "session_id": session,
                                            "cwd": str(world.project), "tool_name": "Read", "tool_input": {}}))


WRAPPER_CASES = [  # (machine file, project file, expected: the hook is off)
    ({"read_run": "off"}, None, True), ({"read_run": "0"}, None, True), ({"read_run": False}, None, True),
    ({"read_run": "no"}, None, True), ({"read_run": "on"}, None, False), ({}, None, False), (None, None, False),
    ({"read_run": "off"}, {"read_run": "on"}, False), ({"read_run": "on"}, {"read_run": "off"}, True),
    ("{bad", None, True), (None, "{bad", True), ({}, "[]", True), ({"read_run": "on"}, "{bad", True),
]


@pytest.mark.parametrize("machine,project,off", WRAPPER_CASES)
def test_the_wrapper_and_the_module_agree_on_the_kill_switch(world, machine, project, off):
    cfg = world.tmp / "cfg"
    (cfg / "projects").mkdir(parents=True)
    for name, data in (("config.json", machine), ("projects/proj.json", project)):
        if data is not None:
            (cfg / name).write_text(data if isinstance(data, str) else json.dumps(data))
    proc = _run_wrapper(world)
    assert proc.returncode == 0 and proc.stdout == "" and proc.stderr == ""
    assert (rr.settings(str(world.project)) is None) is off
    assert (not (world.tmp / "xdg").exists()) is off  # off: the module never ran, so no state dir


def test_the_wrapper_env_switch_wins_over_the_files_and_runs_before_the_module(world):
    _machine_config(world, {"read_run": "on"})
    assert not (_run_wrapper(world, {"SETCORE_READ_RUN": "off"}).stdout or (world.tmp / "xdg").exists())
    _machine_config(world, {"read_run": "off"})
    _run_wrapper(world, {"SETCORE_READ_RUN": "on"})
    assert (world.tmp / "xdg" / "set-core" / "read-run" / "w.json").exists()


def test_the_wrapper_finds_the_project_from_cwd_when_the_env_has_none(world):
    (world.tmp / "cfg" / "projects").mkdir(parents=True)
    (world.tmp / "cfg" / "projects" / "proj.json").write_text(json.dumps({"read_run": "off"}))
    proc = _run_wrapper(world, {"CLAUDE_PROJECT_DIR": ""})
    assert proc.returncode == 0 and not (world.tmp / "xdg").exists()


def _wrapper_main(world, monkeypatch, config):
    """Run the wrapper's main() in-process and report whether it tried to load the module."""
    import importlib.machinery
    import importlib.util

    loader = importlib.machinery.SourceFileLoader("_wrapper_under_test", str(REPO / "bin" / "set-hook-read-run"))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    wrapper = importlib.util.module_from_spec(spec)
    loader.exec_module(wrapper)
    (world.tmp / "cfg").mkdir(exist_ok=True)
    if config is not None:
        (world.tmp / "cfg" / "config.json").write_text(config)
    loads = []
    real = importlib.util.spec_from_file_location
    monkeypatch.setattr(importlib.util, "spec_from_file_location", lambda *a, **k: loads.append(a) or real(*a, **k))
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(world.project))
    monkeypatch.setenv("XDG_STATE_HOME", str(world.tmp / "xdg"))
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({"hook_event_name": "PostToolUse", "session_id": "q",
                                                                "cwd": str(world.project), "tool_name": "Read", "tool_input": {}})))
    assert wrapper.main() == 0
    return loads


def test_the_wrapper_does_not_load_the_module_when_the_switch_is_off_or_the_config_is_unreadable(world, monkeypatch):
    assert _wrapper_main(world, monkeypatch, '{"read_run": "off"}') == []
    assert _wrapper_main(world, monkeypatch, "{broken") == []  # fail closed in the wrapper itself
    assert len(_wrapper_main(world, monkeypatch, '{"read_run": "on"}')) == 1


def test_the_wrapper_is_executable_with_mode_755():
    assert stat.S_IMODE((REPO / "bin" / "set-hook-read-run").stat().st_mode) == 0o755


def test_the_module_does_not_import_shutil_or_local_config_at_load():
    probe = ("import sys, json; sys.path.insert(0, %r); import set_orch.read_run; "
             "print(json.dumps({'loaded': 'set_orch.read_run' in sys.modules, 'shutil': 'shutil' in sys.modules, "
             "'local_config': any('local_config' in m for m in sys.modules)}))" % str(REPO / "lib"))
    got = json.loads(subprocess.run([sys.executable, "-S", "-c", probe], capture_output=True, text=True, check=True).stdout)
    assert got == {"loaded": True, "shutil": False, "local_config": False}
    # the probe can see a module when there is one: the same check after an explicit import says True
    control = subprocess.run([sys.executable, "-S", "-c", "import sys, shutil; print('shutil' in sys.modules)"],
                             capture_output=True, text=True, check=True).stdout
    assert control.strip() == "True"


def test_a_project_path_with_a_trailing_slash_still_finds_its_own_config_file(world):
    (world.tmp / "cfg" / "projects").mkdir(parents=True)
    (world.tmp / "cfg" / "projects" / "proj.json").write_text(json.dumps({"read_run": "off"}))
    assert rr.settings(str(world.project) + "/") is None
    assert rr.project_name(str(world.project) + "//") == "proj"
    assert _run_wrapper(world, {"CLAUDE_PROJECT_DIR": str(world.project) + "/"}).returncode == 0
    assert not (world.tmp / "xdg").exists()  # the wrapper found the per-project switch too


def test_handle_reads_its_config_from_the_env_it_is_given(world, monkeypatch):
    cfg = world.tmp / "elsewhere"
    cfg.mkdir()
    (cfg / "config.json").write_text(json.dumps({"read_run": "off"}))
    event = {"hook_event_name": "PostToolUse", "session_id": "s1", "cwd": str(world.project), "tool_name": "Read", "tool_input": {}}
    assert rr.handle(event, env={"CLAUDE_PROJECT_DIR": str(world.project), "SET_CONFIG_DIR": str(cfg)},
                     directory=world.state, now=5.0) is None
    assert not world.state.exists()  # switched off by the PASSED env, not by os.environ


def test_a_lock_is_pruned_only_after_its_state_file_is_stale(world):
    world.state.mkdir(parents=True)
    now = 10_000_000.0
    day = 24 * 3600

    def make(name, age):
        f = world.state / name
        f.write_text("{}")
        os.utime(f, (now - age, now - age))
    make("a--x.lock", 3 * day)      # an agent lock older than 24 h, its state file fresh
    make("a--x.json", 100)
    make("b.lock", 20 * day)        # a session lock older than 14 days, its state file fresh
    make("b.json", 100)
    make("c.lock", 20 * day)        # both stale
    make("c.json", 20 * day)
    make("d.lock", 20 * day)        # an orphan lock
    rr._prune_stale(str(world.state), now)
    assert sorted(p.name for p in world.state.iterdir()) == ["a--x.json", "a--x.lock", "b.json", "b.lock"]


def test_state_is_separate_per_agent_id_and_agents_never_fire(world):
    world.fire()
    world.fire()
    for _ in range(5):
        assert world.fire(agent="a1") is None
    assert world.fire() is not None  # the main session's own run was untouched
    assert rr.load_state(rr.state_path("s1", "a1", world.state))["run"] == 5


# -- the subagent bound ------------------------------------------------------------------------

def _agent_context(world, agent, n):
    path = world.tmp / "t" / "subagents" / f"agent-{agent}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"message": {"usage": {"input_tokens": 1, "cache_creation_input_tokens": 2,
                                                      "cache_read_input_tokens": n - 3}}}) + "\n")


def test_a_subagent_past_the_bound_is_told_to_hand_back(world):
    """Measured 2026-12-07: 36 subagent runs that grew past 200k were 63 % of a day's subagent spend."""
    _agent_context(world, "a1", 250_000)
    text = ctx(world.fire("Edit", agent="a1"))
    assert "subagent" in text and "250k" in text and "return your report" in text
    assert world.ledger()[-1] == {"at": int(world.clock[0]), "project": "proj", "agent_bound": 250_000, "notice": 1}


def test_a_subagent_below_the_bound_is_told_nothing_and_is_looked_at_again_later(world):
    _agent_context(world, "a1", 120_000)
    assert [world.fire("Edit", agent="a1") for _ in range(5)] == [None] * 5
    _agent_context(world, "a1", 210_000)          # it grew; the next lookup is the 6th call
    assert world.fire("Edit", agent="a1") is not None


def test_the_subagent_s_own_context_decides_not_the_parent_s(world):
    world.set_context(900_000)                    # the parent is huge
    _agent_context(world, "a1", 50_000)
    assert world.fire("Edit", agent="a1") is None
    assert world.fire("Edit", agent="a2") is None  # no transcript for a2: unknown is no notice


def test_the_hand_back_notice_repeats_only_after_25_more_calls(world):
    _agent_context(world, "a1", 300_000)
    got = [world.fire("Edit", agent="a1") is not None for _ in range(27)]
    assert got == [True] + [False] * 24 + [True, False]
    assert [r["notice"] for r in world.ledger() if "agent_bound" in r] == [1, 2]


@pytest.mark.parametrize("value", ["0", "off"])
def test_the_subagent_bound_can_be_switched_off(world, monkeypatch, value):
    monkeypatch.setenv("SETCORE_READ_RUN_AGENT_BOUND_TOKENS", value)
    _agent_context(world, "a1", 400_000)
    assert [world.fire("Edit", agent="a1") for _ in range(3)] == [None] * 3


def test_the_main_session_never_gets_the_hand_back_notice(world, monkeypatch):
    """B-361: even if agent_transcript() resolved to a large transcript on a main-session event,
    the `if agent and out is None:` guard must still keep main sessions from getting the subagent notice."""
    world.set_context(400_000)
    monkeypatch.setattr(rr, "agent_transcript", lambda ev: str(world.transcript))
    assert [world.fire("Edit") for _ in range(8)] == [None] * 8


def test_an_agent_id_that_is_not_a_plain_name_derives_no_path(world):
    assert rr.agent_transcript({"transcript_path": "/x/t.jsonl", "agent_id": "../../etc"}) is None
    assert rr.agent_transcript({"transcript_path": "/x/t.jsonl", "agent_id": "a1"}) == "/x/t/subagents/agent-a1.jsonl"
    assert rr.agent_transcript({"transcript_path": "/x/s/subagents/agent-a9.jsonl"}) == "/x/s/subagents/agent-a9.jsonl"


def test_an_agent_event_never_reaches_the_context_lookup(world, monkeypatch):
    calls = []
    monkeypatch.setattr(rr, "context_tokens", lambda *a: calls.append(1) or BIG)
    for _ in range(6):
        assert world.fire(agent="a1") is None
    assert calls == []
    assert rr.load_state(rr.state_path("s1", "a1", world.state))["run"] == 6


def test_an_event_from_a_subagent_transcript_without_agent_id_is_an_agent_too(world, monkeypatch):
    calls = []
    monkeypatch.setattr(rr, "context_tokens", lambda *a: calls.append(1) or BIG)
    sub = world.tmp / "proj-x" / "s1" / "subagents" / "agent-abc.jsonl"
    sub.parent.mkdir(parents=True)
    sub.write_text("")
    world.transcript = sub
    for _ in range(6):
        assert world.fire() is None
    assert calls == []
    assert not Path(rr.state_path("s1", "", world.state)).exists()  # the parent's state was not touched
    assert rr.load_state(rr.state_path("s1", "sub-agent-abc", world.state))["run"] == 6


def test_an_agent_id_that_is_not_a_string_is_still_an_agent(world):
    event = {"hook_event_name": "PostToolUse", "session_id": "s1", "cwd": str(world.project), "tool_name": "Read",
             "tool_input": {}, "agent_id": 7}
    assert rr.handle(event, env={"CLAUDE_PROJECT_DIR": str(world.project)}, directory=world.state, now=5.0) is None
    assert Path(rr.state_path("s1", "7", world.state)).exists()


def test_a_busy_lock_is_retried_so_a_write_event_is_not_dropped(world, monkeypatch):
    import fcntl

    world.fire()
    world.fire()  # run == 2
    lock_path = rr.state_path("s1", "", world.state)[:-5] + ".lock"
    holder = open(lock_path, "a")
    fcntl.flock(holder, fcntl.LOCK_EX)
    monkeypatch.setattr(rr, "LOCK_STEP_SECONDS", 0.01)  # a window of ~150 ms: the 5 ms release cannot miss it on a loaded box
    threading.Timer(0.005, lambda: (fcntl.flock(holder, fcntl.LOCK_UN), holder.close())).start()
    world.fire("Edit")  # the lock frees after ~5 ms, inside the retry window
    assert rr.load_state(rr.state_path("s1", "", world.state))["run"] == 0  # the write was counted and reset the run


def test_a_lock_busy_beyond_the_window_drops_the_event_quickly_and_silently(world):
    import fcntl

    world.fire()
    world.fire()
    holder = open(rr.state_path("s1", "", world.state)[:-5] + ".lock", "a")
    fcntl.flock(holder, fcntl.LOCK_EX)
    try:
        started = time.monotonic()
        assert world.fire("Edit") is None
        assert time.monotonic() - started < 0.5
    finally:
        holder.close()
    assert rr.load_state(rr.state_path("s1", "", world.state))["run"] == 2  # not counted


def test_a_clock_that_goes_backwards_counts_a_new_step(world):
    world.fire()
    world.fire()
    assert world.fire(advance=-5) is not None  # negative difference is never "batched": a third step


def test_nan_and_inf_in_a_foreign_state_file_read_as_fresh(world):
    path = Path(rr.state_path("s1", "", world.state))
    path.parent.mkdir(parents=True)
    path.write_text('{"run": NaN, "last_at": Infinity, "calls_since": -Infinity, "skip": 1e999, "window": 3, "singles": 1}')
    st = rr.load_state(str(path))
    fresh = rr._fresh_state()
    assert (st["run"], st["last_at"], st["calls_since"], st["skip"]) == (fresh["run"], fresh["last_at"],
                                                                         fresh["calls_since"], fresh["skip"])
    assert (st["window"], st["singles"]) == (3, 1)


def test_the_state_is_saved_even_when_the_ledger_cannot_be_written(world, monkeypatch):
    def broken(*a, **k):
        raise OSError("disk full")
    monkeypatch.setattr(rr, "_ledger", broken)
    world.fire()
    world.fire()
    assert world.fire() is not None  # the reminder still goes out
    st = rr.load_state(rr.state_path("s1", "", world.state))
    assert st["calls_since"] == 0 and st["window"] == rr.WINDOW_CALLS  # so the next call does not repeat it
    assert world.fire() is None


def test_two_sessions_do_not_share_a_run(world):
    world.fire(session="a")
    world.fire(session="a")
    assert world.fire(session="b") is None


def test_corrupt_state_gives_no_output(world):
    world.fire()
    Path(rr.state_path("s1", "", world.state)).write_text("{not json")
    assert world.fire() is None
    json.loads(Path(rr.state_path("s1", "", world.state)).read_text())  # rewritten valid


def test_main_exits_zero_and_prints_nothing_on_garbage():
    assert rr.main(io.StringIO("not json"), io.StringIO()) == 0
    out = io.StringIO()
    assert rr.main(io.StringIO("[]"), out) == 0 and out.getvalue() == ""


def test_state_files_are_private(world):
    for _ in range(3):
        world.fire()
    assert stat.S_IMODE(world.state.stat().st_mode) == 0o700
    for f in world.state.iterdir():
        assert stat.S_IMODE(f.stat().st_mode) == 0o600, f.name


def test_main_output_is_ascii_json(world, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(world.tmp / "xdg"))
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(world.project))
    out = io.StringIO()
    for i in range(3):
        out = io.StringIO()
        monkeypatch.setattr(rr.time, "time", lambda i=i: 5000.0 + 10 * i)
        rr.main(io.StringIO(json.dumps({"hook_event_name": "PostToolUse", "session_id": "m", "cwd": str(world.project),
                                        "tool_name": "Read", "tool_input": {}, "transcript_path": str(world.transcript)})), out)
    out.getvalue().encode("ascii")
    assert json.loads(out.getvalue())["hookSpecificOutput"]["hookEventName"] == "PostToolUse"


# -- ledger ------------------------------------------------------------------------------------

def test_the_ledger_lines_have_exactly_the_documented_keys(world):
    for _ in range(3):
        world.fire()
    world.fire()  # one single read inside the window; the window closes after 12 calls
    for _ in range(11):
        world.fire("Edit")
    lines = world.ledger()
    assert set(lines[0]) == {"at", "project", "run", "context"} and lines[0]["run"] == 3 and lines[0]["context"] == BIG
    assert lines[0]["project"] == "proj"
    assert set(lines[1]) == {"at", "project", "followup_single_reads", "of"}
    assert lines[1]["followup_single_reads"] == 1 and lines[1]["of"] == 12
    assert len(lines) == 2
    assert stat.S_IMODE((world.state / "ledger.jsonl").stat().st_mode) == 0o600


# -- the program -------------------------------------------------------------------------------

def test_the_program_runs_and_prints_nothing_on_the_ordinary_path(world):
    env = {k: v for k, v in os.environ.items() if not k.startswith("SETCORE_READ_RUN")}
    env.update(XDG_STATE_HOME=str(world.tmp / "xdg"), CLAUDE_PROJECT_DIR=str(world.project),
               SET_CONFIG_DIR=str(world.tmp / "cfg"))
    proc = subprocess.run([str(REPO / "bin" / "set-hook-read-run")], input=json.dumps(
        {"hook_event_name": "PostToolUse", "session_id": "p", "cwd": str(world.project), "tool_name": "Read", "tool_input": {}}),
        capture_output=True, text=True, env=env)
    assert proc.returncode == 0 and proc.stdout == "" and proc.stderr == ""
    assert (world.tmp / "xdg" / "set-core" / "read-run" / "p.json").exists()


def test_the_batch_window_is_configurable_by_env(world, monkeypatch):
    monkeypatch.setenv("SETCORE_READ_RUN_BATCH_SECONDS", "0.2")
    world.fire()
    world.fire(advance=1.0)  # 1 s apart: separate steps under a 0.2 s window
    assert world.fire(advance=1.0) is not None
