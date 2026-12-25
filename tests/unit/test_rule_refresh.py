"""rule-refresh-hook: a changed always-loaded instruction file reaches a running session once.

Every test uses tmp_path for the project, the home and the state directory; none touches the real home."""
from __future__ import annotations

import io
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "lib"))

from set_orch import rule_refresh as rr  # noqa: E402


@pytest.fixture
def world(tmp_path, monkeypatch):
    project = tmp_path / "proj"
    (project / ".claude" / "rules").mkdir(parents=True)
    home = tmp_path / "home"
    (home / ".claude").mkdir(parents=True)
    state = tmp_path / "state"
    monkeypatch.setenv("SET_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.delenv("SETCORE_RULE_REFRESH", raising=False)
    (project / "CLAUDE.md").write_text("root rules\n")
    (project / ".claude" / "rules" / "a.md").write_text("The code word is ALPHA.\n")

    class W:
        pass
    w = W()
    w.project, w.home, w.state, w.tmp = project, home, state, tmp_path
    w.clock = [1000.0]
    w.ticks = 0

    def fire(name, session="s1", agent=None, advance=30.0):
        w.clock[0] += advance
        event = {"hook_event_name": name, "session_id": session, "cwd": str(project)}
        if agent:
            event["agent_id"] = agent
        return rr.handle(event, env={"CLAUDE_PROJECT_DIR": str(project), "HOME": str(home)},
                         home=str(home), directory=state, now=w.clock[0])
    w.fire = fire

    def write(path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        w.ticks += 1  # a distinct mtime per write, whatever the filesystem's clock granularity
        os.utime(path, ns=(1_700_000_000_000_000_000, 1_700_000_000_000_000_000 + w.ticks * 1_000_000_000))
    w.write = write
    return w


def ctx(out):
    return out["hookSpecificOutput"]["additionalContext"]


def test_session_start_records_a_baseline_and_prints_nothing(world):
    assert world.fire("SessionStart") is None
    path = rr.baseline_path("s1", "", world.state)
    data = json.loads(Path(path).read_text())
    labels = {e["label"] for e in data["files"].values()}
    assert labels == {"CLAUDE.md", os.path.join(".claude", "rules", "a.md")}
    entry = next(e for e in data["files"].values() if e["label"] == "CLAUDE.md")
    assert len(entry["hash"]) == 64 and "text" not in entry and "scan_at" not in data
    texts = json.loads(Path(rr._stem(path) + ".text").read_text())
    assert texts[str(world.project / "CLAUDE.md")] == "root rules\n"


def test_no_change_means_no_output(world):
    world.fire("SessionStart")
    assert world.fire("PostToolUse") is None
    assert world.fire("UserPromptSubmit") is None


def test_a_changed_rule_is_delivered_once(world):
    world.fire("SessionStart")
    world.write(world.project / ".claude" / "rules" / "a.md", "The code word is BRAVO.\n")
    out = world.fire("PostToolUse")
    assert out is not None
    text = ctx(out)
    assert "REPLACES" in text and ".claude/rules/a.md" in text and "BRAVO" in text
    assert world.fire("PostToolUse") is None
    assert world.fire("UserPromptSubmit") is None


def test_output_shape_per_event(world):
    world.fire("SessionStart")
    world.write(world.project / "CLAUDE.md", "root rules v2\n")
    out = world.fire("UserPromptSubmit")
    assert set(out) == {"hookSpecificOutput"}
    assert out["hookSpecificOutput"]["hookEventName"] == "UserPromptSubmit"
    world.write(world.project / "CLAUDE.md", "root rules v3\n")
    out = world.fire("PostToolUse")
    assert out["hookSpecificOutput"]["hookEventName"] == "PostToolUse"
    assert isinstance(out["hookSpecificOutput"]["additionalContext"], str)


def test_a_paths_scoped_rule_is_not_tracked(world):
    scoped = world.project / ".claude" / "rules" / "scoped.md"
    scoped.write_text("---\npaths:\n  - src/**\n---\nlazy\n")
    world.fire("SessionStart")
    data = json.loads(Path(rr.baseline_path("s1", "", world.state)).read_text())
    assert not any(e["label"].endswith("scoped.md") for e in data["files"].values())
    world.write(scoped, "---\npaths:\n  - src/**\n---\nlazy v2\n")
    assert world.fire("UserPromptSubmit") is None


def test_a_new_always_loaded_rule_is_delivered(world):
    world.fire("SessionStart")
    world.write(world.project / ".claude" / "rules" / "new.md", "Brand new rule.\n")
    out = world.fire("PostToolUse", advance=30)
    assert "new.md" in ctx(out) and "Brand new rule." in ctx(out)


def test_a_removed_rule_is_announced(world):
    world.fire("SessionStart")
    (world.project / ".claude" / "rules" / "a.md").unlink()
    out = world.fire("PostToolUse")
    assert "a.md" in ctx(out) and "removed" in ctx(out)
    assert world.fire("PostToolUse") is None


def test_the_user_level_file_is_tracked(world):
    world.write(world.home / ".claude" / "CLAUDE.md", "user v1\n")
    world.fire("SessionStart")
    world.write(world.home / ".claude" / "CLAUDE.md", "user v2\n")
    out = world.fire("PostToolUse")
    assert "~/.claude/CLAUDE.md" in ctx(out) and "user v2" in ctx(out)


def test_no_baseline_creates_one_silently(world):
    assert world.fire("PostToolUse") is None
    assert os.path.exists(rr.baseline_path("s1", "", world.state))
    world.write(world.project / "CLAUDE.md", "changed\n")
    assert "changed" in ctx(world.fire("PostToolUse"))


def test_a_small_edit_to_a_big_file_is_a_diff_and_a_rewrite_is_the_full_text(world):
    big = "".join(f"line {i}\n" for i in range(200))
    world.write(world.project / "CLAUDE.md", big)
    world.fire("SessionStart")
    world.write(world.project / "CLAUDE.md", big.replace("line 100\n", "line 100 EDITED\n"))
    text = ctx(world.fire("PostToolUse"))
    assert "```diff" in text and "+line 100 EDITED" in text and "line 150" not in text
    world.write(world.project / "CLAUDE.md", "x\n")
    text = ctx(world.fire("PostToolUse"))
    assert "Full current text" in text and "```diff" not in text


def test_the_delivered_text_is_capped_and_the_rest_is_listed(world):
    world.fire("SessionStart")
    for i in range(8):
        world.write(world.project / ".claude" / "rules" / f"big{i}.md", ("word " * 400) + "\n")
    text = ctx(world.fire("PostToolUse"))
    assert len(text) <= rr.MAX_DELIVERED_CHARS
    assert "re-read" in text and "big7.md" in text
    assert world.fire("PostToolUse") is None  # the listed ones count as delivered


def test_a_file_over_the_size_cap_is_not_shown(world):
    world.fire("SessionStart")
    world.write(world.project / "CLAUDE.md", "z" * (rr.MAX_FILE_BYTES + 10))
    assert "too large to show: re-read CLAUDE.md" in ctx(world.fire("PostToolUse"))


def test_a_corrupt_baseline_gives_no_output(world):
    world.fire("SessionStart")
    Path(rr.baseline_path("s1", "", world.state)).write_text("{not json")
    world.write(world.project / "CLAUDE.md", "changed\n")
    assert world.fire("PostToolUse") is None
    env = {**os.environ, "XDG_STATE_HOME": str(world.state.parent), "HOME": str(world.home),
           "CLAUDE_PROJECT_DIR": str(world.project)}
    proc = subprocess.run([str(REPO / "bin" / "set-hook-rule-refresh")], input="{not json",
                          capture_output=True, text=True, env=env, timeout=30)
    assert proc.returncode == 0 and proc.stdout == ""


def test_a_changed_file_is_delivered_to_a_subagent_as_a_re_read_notice(world):
    world.fire("SessionStart")
    world.fire("PostToolUse", agent="sub1")  # silent baseline, hashes only
    assert not os.path.exists(rr._stem(rr.baseline_path("s1", "sub1", world.state)) + ".text")
    world.write(world.project / "CLAUDE.md", "changed text\n")
    text = ctx(world.fire("PostToolUse", agent="sub1"))
    assert "re-read CLAUDE.md" in text and "changed text" not in text


def test_the_kill_switch_silences_the_hook(world, monkeypatch):
    world.fire("SessionStart")
    world.write(world.project / "CLAUDE.md", "changed\n")
    monkeypatch.setenv("SETCORE_RULE_REFRESH", "off")
    assert world.fire("PostToolUse") is None
    monkeypatch.delenv("SETCORE_RULE_REFRESH")
    assert world.fire("PostToolUse") is not None


def test_the_kill_switch_can_be_a_project_value(world):
    cfg = world.tmp / "cfg" / "projects"
    cfg.mkdir(parents=True)
    (cfg / "proj.json").write_text(json.dumps({"rule_refresh": "off"}))
    world.fire("SessionStart")
    world.write(world.project / "CLAUDE.md", "changed\n")
    assert world.fire("PostToolUse") is None


def test_two_sessions_keep_separate_baselines(world):
    world.fire("SessionStart", session="one")
    world.write(world.project / "CLAUDE.md", "changed\n")
    world.fire("SessionStart", session="two")
    assert world.fire("PostToolUse", session="one") is not None
    assert world.fire("PostToolUse", session="two") is None
    assert world.fire("PostToolUse", session="one") is None


def test_a_subagent_call_cannot_consume_the_parents_notice(world):
    world.fire("SessionStart")
    world.write(world.project / "CLAUDE.md", "changed\n")
    assert world.fire("PostToolUse", agent="sub1") is None  # silent baseline for the subagent
    assert "changed" in ctx(world.fire("PostToolUse"))      # the parent still gets it
    world.write(world.project / "CLAUDE.md", "changed again\n")
    assert "re-read CLAUDE.md" in ctx(world.fire("PostToolUse", agent="sub1"))
    assert "changed again" in ctx(world.fire("PostToolUse"))


def test_a_rule_gaining_paths_is_announced_as_no_longer_loaded(world):
    world.fire("SessionStart")
    world.write(world.project / ".claude" / "rules" / "a.md", "---\npaths:\n  - x/**\n---\nscoped\n")
    assert "removed" in ctx(world.fire("PostToolUse"))


def test_main_prints_the_json_and_exits_zero(world, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(world.state.parent))
    monkeypatch.setenv("HOME", str(world.home))
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(world.project))
    ev = lambda n: io.StringIO(json.dumps({"hook_event_name": n, "session_id": "m", "cwd": str(world.project)}))
    out = io.StringIO()
    assert rr.main(ev("SessionStart"), out) == 0
    told = json.loads(out.getvalue())["hookSpecificOutput"]
    assert told["hookEventName"] == "SessionStart" and "Which model does which work" in told["additionalContext"]
    out = io.StringIO()
    world.write(world.project / "CLAUDE.md", "changed\n")
    assert rr.main(ev("PostToolUse"), out) == 0
    assert json.loads(out.getvalue())["hookSpecificOutput"]["hookEventName"] == "PostToolUse"


# ── review items W1 W2 W3 S1 S3 S4 W4 ─────────────────────────────────────────────────────────────

def test_a_no_change_call_never_overwrites_a_delivery_made_meanwhile_w1(world, monkeypatch):
    """Call A loads the baseline, B edits and delivers, A finishes with 'nothing changed'. A used to
    save its stale copy over B's update, so the next call delivered the same change again."""
    world.fire("SessionStart")
    real = rr.quick_check
    state = {"armed": True}

    def racing(*args, **kwargs):
        result = real(*args, **kwargs)  # A's view: nothing changed, a listing is due
        if state["armed"]:
            state["armed"] = False
            world.write(world.project / "CLAUDE.md", "changed meanwhile\n")
            monkeypatch.setattr(rr, "quick_check", real)
            assert world.fire("PostToolUse", advance=0) is not None  # B delivers
        return result
    monkeypatch.setattr(rr, "quick_check", racing)
    world.fire("PostToolUse", advance=30)
    assert world.fire("PostToolUse") is None


def test_a_busy_lock_returns_without_waiting_and_the_next_call_delivers_w2(world):
    import fcntl
    world.fire("SessionStart")
    world.write(world.project / "CLAUDE.md", "changed\n")
    lock = open(rr._stem(rr.baseline_path("s1", "", world.state)) + ".lock", "a")
    fcntl.flock(lock, fcntl.LOCK_EX)
    try:
        assert world.fire("PostToolUse") is None
    finally:
        lock.close()
    assert "changed" in ctx(world.fire("PostToolUse"))


def test_state_files_are_private_w3(world):
    world.fire("SessionStart")
    assert (world.state.stat().st_mode & 0o777) == 0o700
    for f in world.state.iterdir():
        assert (f.stat().st_mode & 0o777) == 0o600, f.name


def test_a_symlink_leaving_the_project_is_not_tracked_w3(world):
    secret = world.tmp / "outside.md"
    secret.write_text("TOP SECRET TEXT\n")
    (world.project / ".claude" / "rules" / "link.md").symlink_to(secret)
    inside = world.project / "inside_target.txt"
    inside.write_text("inside\n")
    (world.project / ".claude" / "rules" / "ok.md").symlink_to(inside)
    world.fire("SessionStart")
    base = Path(rr.baseline_path("s1", "", world.state))
    labels = {e["label"] for e in json.loads(base.read_text())["files"].values()}
    assert not any(l.endswith("link.md") for l in labels) and any(l.endswith("ok.md") for l in labels)
    assert "TOP SECRET" not in Path(rr._stem(str(base)) + ".text").read_text()


def test_the_output_is_ascii_only_s1(world, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(world.state.parent))
    monkeypatch.setenv("HOME", str(world.home))
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(world.project))
    ev = lambda n: io.StringIO(json.dumps({"hook_event_name": n, "session_id": "u", "cwd": str(world.project)}))
    rr.main(ev("SessionStart"), io.StringIO())
    world.write(world.project / "CLAUDE.md", "k\u0151 \u2713 changed\n")
    out = io.StringIO()
    rr.main(ev("PostToolUse"), out)
    out.getvalue().encode("ascii")
    assert "k\u0151" in json.loads(out.getvalue())["hookSpecificOutput"]["additionalContext"]


def test_a_moved_project_rebaselines_silently_s3(world, tmp_path):
    world.fire("SessionStart")
    other = tmp_path / "other"
    (other / ".claude").mkdir(parents=True)
    (other / "CLAUDE.md").write_text("other root\n")
    event = {"hook_event_name": "PostToolUse", "session_id": "s1", "cwd": str(other)}
    out = rr.handle(event, env={"CLAUDE_PROJECT_DIR": str(other)}, home=str(world.home),
                    directory=world.state, now=5000.0)
    assert out is None  # not "every old file removed, every new file added"
    assert json.loads(Path(rr.baseline_path("s1", "", world.state)).read_text())["project"] == str(other)


def test_the_agents_own_edit_is_not_echoed_back_s4(world):
    world.fire("SessionStart")
    rule = world.project / ".claude" / "rules" / "a.md"
    world.write(rule, "The code word is CHARLIE.\n")
    world.write(world.project / "CLAUDE.md", "someone else edited this\n")
    world.clock[0] += 30
    event = {"hook_event_name": "PostToolUse", "session_id": "s1", "cwd": str(world.project),
             "tool_name": "Edit", "tool_input": {"file_path": str(rule)}}
    out = rr.handle(event, env={"CLAUDE_PROJECT_DIR": str(world.project)}, home=str(world.home),
                    directory=world.state, now=world.clock[0])
    text = ctx(out)
    assert "someone else edited" in text and "CHARLIE" not in text  # only the other file
    assert world.fire("PostToolUse") is None  # and the own edit is now part of the baseline
    world.write(rule, "The code word is DELTA.\n")
    assert "DELTA" in ctx(world.fire("PostToolUse"))  # a later change by anyone is delivered
