"""post-tool-hook-entry: one process serves rule-refresh and read-run on PostToolUse.

Every test isolates HOME, the config dir and the state dir under tmp_path; none touches the real home.
The kill-switch tests run the real program in a subprocess and read `sys.modules` afterwards."""
from __future__ import annotations

import io
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
BIN = REPO / "bin" / "set-hook-post-tool"
sys.path.insert(0, str(REPO / "lib"))

from set_orch import post_tool as pt  # noqa: E402

EVENT = {"hook_event_name": "PostToolUse", "session_id": "s1", "tool_name": "Read", "tool_input": {"file_path": "f"}}


def out_of(text):
    return {"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": text}}


class Stub:
    def __init__(self, result=None, error=None):
        self.result, self.error, self.calls = result, error, 0

    def handle(self, event, env=None):
        self.calls += 1
        if self.error:
            raise self.error
        return self.result


@pytest.fixture
def world(tmp_path, monkeypatch):
    project = tmp_path / "proj"
    (project / ".claude" / "rules").mkdir(parents=True)
    (project / "CLAUDE.md").write_text("root rules\n")
    for key in list(os.environ):
        if key.startswith(("SETCORE_RULE_REFRESH", "SETCORE_READ_RUN")):
            monkeypatch.delenv(key)
    monkeypatch.setenv("SET_CONFIG_DIR", str(tmp_path / "cfg"))

    class W:
        pass
    w = W()
    w.project, w.tmp = project, tmp_path
    w.env = {k: v for k, v in os.environ.items() if not k.startswith(("SETCORE_", "XDG_"))}
    w.env.update(HOME=str(tmp_path / "home"), XDG_STATE_HOME=str(tmp_path / "state"), SET_CONFIG_DIR=str(tmp_path / "cfg"),
                 CLAUDE_PROJECT_DIR=str(project))
    return w


def stubs(monkeypatch, rule=None, run=None):
    table = {"rule-refresh": rule or Stub(), "read-run": run or Stub()}
    monkeypatch.setattr(pt, "_load", lambda label: table[label])
    return table


def test_both_speak_one_output_with_both_texts_rule_refresh_first(monkeypatch):
    stubs(monkeypatch, Stub(out_of("RULE TEXT")), Stub(out_of("RUN TEXT")))
    out = pt.run(dict(EVENT))
    assert out == out_of("RULE TEXT\n\nRUN TEXT")


def test_main_prints_exactly_one_json_line(monkeypatch):
    stubs(monkeypatch, Stub(out_of("A")), Stub(out_of("B")))
    buf = io.StringIO()
    assert pt.main(io.StringIO(json.dumps(EVENT)), buf) == 0
    lines = buf.getvalue().splitlines()
    assert len(lines) == 1 and json.loads(lines[0]) == out_of("A\n\nB")


def test_only_rule_refresh_speaks(monkeypatch):
    stubs(monkeypatch, Stub(out_of("RULE TEXT")), Stub(None))
    assert pt.run(dict(EVENT)) == out_of("RULE TEXT")


def test_only_read_run_speaks(monkeypatch):
    stubs(monkeypatch, Stub(None), Stub(out_of("RUN TEXT")))
    assert pt.run(dict(EVENT)) == out_of("RUN TEXT")


def test_neither_speaks_prints_nothing(monkeypatch):
    stubs(monkeypatch)
    buf = io.StringIO()
    assert pt.run(dict(EVENT)) is None
    assert pt.main(io.StringIO(json.dumps(EVENT)), buf) == 0 and buf.getvalue() == ""


@pytest.mark.parametrize("failing", ["rule-refresh", "read-run"])
def test_one_raising_does_not_stop_the_other(monkeypatch, capsys, failing):
    boom = Stub(error=RuntimeError("boom"))
    good = Stub(out_of("SURVIVOR"))
    stubs(monkeypatch, boom if failing == "rule-refresh" else good, good if failing == "rule-refresh" else boom)
    buf = io.StringIO()
    assert pt.main(io.StringIO(json.dumps(EVENT)), buf) == 0
    assert json.loads(buf.getvalue()) == out_of("SURVIVOR")
    assert good.calls == 1 and boom.calls == 1
    captured = capsys.readouterr()
    assert captured.out == "" and captured.err == ""  # the failure is logged, never printed


def test_a_handler_that_fails_to_load_is_isolated_too(monkeypatch):
    def load(label):
        if label == "rule-refresh":
            raise ImportError("gone")
        return Stub(out_of("RUN TEXT"))
    monkeypatch.setattr(pt, "_load", load)
    assert pt.run(dict(EVENT)) == out_of("RUN TEXT")


def test_a_malformed_handler_output_is_isolated(monkeypatch):
    stubs(monkeypatch, Stub({"unexpected": 1}), Stub(out_of("RUN TEXT")))
    assert pt.run(dict(EVENT)) == out_of("RUN TEXT")


def test_a_disabled_handler_is_not_called_or_loaded(monkeypatch):
    table = stubs(monkeypatch, Stub(out_of("RULE")), Stub(out_of("RUN")))
    assert pt.run(dict(EVENT), rule_refresh=False) == out_of("RUN")
    assert table["rule-refresh"].calls == 0


def test_other_events_print_nothing(monkeypatch):
    table = stubs(monkeypatch, Stub(out_of("RULE")), Stub(out_of("RUN")))
    assert pt.run(dict(EVENT, hook_event_name="SessionStart")) is None
    assert table["rule-refresh"].calls == 0


# -- the real program ----------------------------------------------------------------------------

def run_program(w, event=None, extra_env=None, raw=None):
    env = dict(w.env, **(extra_env or {}))
    text = raw if raw is not None else json.dumps(event or dict(EVENT, cwd=str(w.project)))
    return subprocess.run([str(BIN)], input=text, capture_output=True, text=True, env=env, timeout=60)


PROBE = ("import runpy, sys, json\n"
         "sys.argv = [%r]\n"
         "try:\n    runpy.run_path(%r, run_name='__main__')\nexcept SystemExit:\n    pass\n"
         "print('PROBE ' + json.dumps(sorted(m for m in ('_post_tool', '_rule_refresh', '_read_run') if m in sys.modules)))\n"
         % (str(BIN), str(BIN)))


def loaded(w, extra_env=None, config=None):
    """Which hook modules the real program imported for one event."""
    if config is not None:
        cfg = w.tmp / "cfg"
        cfg.mkdir(exist_ok=True)
        (cfg / "config.json").write_text(json.dumps(config))
    env = dict(w.env, **(extra_env or {}))
    proc = subprocess.run([sys.executable, "-c", PROBE], input=json.dumps(dict(EVENT, cwd=str(w.project))),
                          capture_output=True, text=True, env=env, timeout=60)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout.splitlines()[-1].removeprefix("PROBE "))


def test_the_control_both_enabled_imports_both(world):
    # the assertions below can fail: with both hooks on, the probe does see both modules
    assert loaded(world) == ["_post_tool", "_read_run", "_rule_refresh"]


def test_rule_refresh_off_does_not_import_it(world):
    assert loaded(world, {"SETCORE_RULE_REFRESH": "off"}) == ["_post_tool", "_read_run"]
    assert loaded(world, config={"rule_refresh": "off"}) == ["_post_tool", "_read_run"]


def test_read_run_off_does_not_import_it(world):
    assert loaded(world, {"SETCORE_READ_RUN": "off"}) == ["_post_tool", "_rule_refresh"]
    assert loaded(world, config={"read_run": "0"}) == ["_post_tool", "_rule_refresh"]


def test_read_run_fails_closed_on_an_unreadable_config_and_rule_refresh_does_not(world):
    cfg = world.tmp / "cfg"
    cfg.mkdir()
    (cfg / "config.json").write_text("{bad")
    assert loaded(world) == ["_post_tool", "_rule_refresh"]


def test_both_off_imports_nothing_and_creates_no_state(world):
    got = loaded(world, {"SETCORE_RULE_REFRESH": "off", "SETCORE_READ_RUN": "off"})
    assert got == []
    assert not (world.tmp / "state").exists()
    proc = run_program(world, extra_env={"SETCORE_RULE_REFRESH": "off", "SETCORE_READ_RUN": "off"})
    assert proc.returncode == 0 and proc.stdout == "" and proc.stderr == ""
    assert not (world.tmp / "state").exists()


@pytest.mark.parametrize("raw", ["{not json", "", "[]", "null"])
def test_garbage_stdin_prints_nothing_and_exits_zero(world, raw):
    proc = run_program(world, raw=raw)
    assert proc.returncode == 0 and proc.stdout == "" and proc.stderr == ""


def test_stdin_that_is_not_utf8_prints_nothing_and_exits_zero(world):
    proc = subprocess.run([str(BIN)], input=b"\xff\xfe\x00{", capture_output=True, env=world.env, timeout=60)
    assert proc.returncode == 0 and proc.stdout == b"" and proc.stderr == b""


def test_the_real_modules_deliver_a_changed_rule_through_the_one_program(world):
    start = {"hook_event_name": "SessionStart", "session_id": "s1", "cwd": str(world.project)}
    old = subprocess.run([str(REPO / "bin" / "set-hook-rule-refresh")], input=json.dumps(start), capture_output=True,
                         text=True, env=world.env, timeout=60)
    assert old.returncode == 0 and old.stdout == ""
    assert run_program(world).stdout == ""  # nothing changed, nothing printed
    (world.project / "CLAUDE.md").write_text("root rules, changed\n")
    os.utime(world.project / "CLAUDE.md", (1_800_000_000, 1_800_000_000))
    proc = run_program(world)
    assert proc.returncode == 0 and proc.stderr == ""
    out = json.loads(proc.stdout)
    assert out["hookSpecificOutput"]["hookEventName"] == "PostToolUse"
    assert "root rules, changed" in out["hookSpecificOutput"]["additionalContext"]
    assert len(proc.stdout.splitlines()) == 1
    assert run_program(world).stdout == ""  # delivered once


def test_a_failing_handler_is_logged_through_the_module_logger_and_nothing_is_printed(monkeypatch, caplog, capsys):
    stubs(monkeypatch, Stub(error=RuntimeError("boom")), Stub(out_of("RUN")))
    with caplog.at_level("WARNING"):
        assert pt.run(dict(EVENT)) == out_of("RUN")
    assert any("rule-refresh handler failed open" in r.getMessage() and "boom" in r.getMessage() for r in caplog.records)
    assert capsys.readouterr() == ("", "")


def test_the_happy_path_does_not_import_logging(world):
    probe = ("import runpy, sys\nsys.argv = [%r]\n"
             "try:\n    runpy.run_path(%r, run_name='__main__')\nexcept SystemExit:\n    pass\n"
             "print('PROBE', 'logging' in sys.modules)\n" % (str(BIN), str(BIN)))
    env = dict(world.env)
    proc = subprocess.run([sys.executable, "-S", "-c", probe], input=json.dumps(dict(EVENT, cwd=str(world.project))),
                          capture_output=True, text=True, env=env, timeout=60)
    assert proc.stdout.splitlines()[-1] == "PROBE False", proc.stderr
    control = subprocess.run([sys.executable, "-S", "-c", "import logging, sys; print('logging' in sys.modules)"],
                             capture_output=True, text=True, check=True).stdout
    assert control.strip() == "True"  # the probe can see the module when there is one


# -- review follow-ups ---------------------------------------------------------------------------

def test_w2_the_joined_text_over_the_cap_drops_the_read_run_text_and_keeps_the_rule_text_whole(monkeypatch):
    rule = "R" * pt.MAX_CHARS  # what rule_refresh.render may produce at most
    stubs(monkeypatch, Stub(out_of(rule)), Stub(out_of("N" * 600)))
    out = pt.run(dict(EVENT))
    assert out == out_of(rule)
    assert len(out["hookSpecificOutput"]["additionalContext"]) <= 10_000
    # under the cap both stay
    stubs(monkeypatch, Stub(out_of("R" * 8000)), Stub(out_of("N" * 600)))
    assert pt.run(dict(EVENT)) == out_of("R" * 8000 + "\n\n" + "N" * 600)


def test_the_cap_matches_the_rule_refresh_bound():
    from set_orch import rule_refresh
    assert pt.MAX_CHARS == rule_refresh.MAX_DELIVERED_CHARS < 10_000


@pytest.mark.parametrize("exc", [SystemExit(3), KeyboardInterrupt()])
def test_a_handler_raising_a_base_exception_does_not_stop_the_other_or_the_exit_status(monkeypatch, exc):
    stubs(monkeypatch, Stub(error=exc), Stub(out_of("SURVIVOR")))
    buf = io.StringIO()
    assert pt.main(io.StringIO(json.dumps(EVENT)), buf) == 0
    assert json.loads(buf.getvalue()) == out_of("SURVIVOR")


def broken_state(w):
    """XDG_STATE_HOME below a regular file: both handlers fail when they create their state dir."""
    blocker = w.tmp / "blocker"
    blocker.write_text("not a directory")
    return {"XDG_STATE_HOME": str(blocker / "state")}


def test_w3_with_debug_the_reason_goes_to_stderr_and_without_it_nothing_does(world):
    quiet = run_program(world, extra_env=broken_state(world))
    assert quiet.returncode == 0 and quiet.stdout == "" and quiet.stderr == ""  # the NullHandler holds
    loud = run_program(world, extra_env=dict(broken_state(world), SET_LOG_LEVEL="DEBUG"))
    assert loud.returncode == 0 and loud.stdout == ""
    assert "rule-refresh handler failed open" in loud.stderr and "read-run handler failed open" in loud.stderr


def test_w3_the_program_itself_reports_a_failure_with_debug_only(world):
    quiet = subprocess.run([str(BIN)], input=b"\xff\xfe", capture_output=True, env=world.env, timeout=60)
    assert quiet.returncode == 0 and quiet.stderr == b""
    loud = subprocess.run([str(BIN)], input=b"\xff\xfe", capture_output=True, env=dict(world.env, SET_LOG_LEVEL="DEBUG"), timeout=60)
    assert loud.returncode == 0 and b"post-tool failed open" in loud.stderr


# -- parity of the program's switch check with each module's own rule ----------------------------

def _wrapper_enabled():
    from importlib.machinery import SourceFileLoader
    from importlib.util import module_from_spec, spec_from_loader

    loader = SourceFileLoader("_post_tool_program", str(BIN))
    module = module_from_spec(spec_from_loader("_post_tool_program", loader))
    loader.exec_module(module)
    return module._enabled


ABSENT = object()
VALUES = [ABSENT, "off", "OFF ", "on", "0", "false", "no", False, "", 0, None]
RAW = ["{bad", "[]"]


def _write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    if value is ABSENT:
        return
    if isinstance(value, str) and value in RAW:
        path.write_text(value)
    else:
        path.write_text(json.dumps({"rule_refresh": value, "read_run": value}))


def _expected(world):
    from set_orch import read_run, rule_refresh

    return (not rule_refresh._disabled(str(world.project)),
            read_run.settings(str(world.project)) is not None)


@pytest.mark.parametrize("project_value", VALUES + RAW, ids=repr)
@pytest.mark.parametrize("machine_value", VALUES + RAW, ids=repr)
def test_the_program_decides_like_each_module_on_the_same_config_files(world, monkeypatch, machine_value, project_value):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(world.project))
    cfg = world.tmp / "cfg"
    _write(cfg / "config.json", machine_value)
    _write(cfg / "projects" / "proj.json", project_value)
    assert _wrapper_enabled()({"cwd": str(world.project)}) == _expected(world)


@pytest.mark.parametrize("run_env", [None, "off", "0", "on", "", " NO "], ids=repr)
@pytest.mark.parametrize("rule_env", [None, "off", " OFF", "on", "0", ""], ids=repr)
def test_the_program_decides_like_each_module_for_the_environment_switches(world, monkeypatch, rule_env, run_env):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(world.project))
    for name, value in (("SETCORE_RULE_REFRESH", rule_env), ("SETCORE_READ_RUN", run_env)):
        if value is not None:
            monkeypatch.setenv(name, value)
    assert _wrapper_enabled()({"cwd": str(world.project)}) == _expected(world)


def test_the_program_decides_like_each_module_for_a_project_path_with_a_trailing_slash(world, monkeypatch):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(world.project) + "/")
    _write(world.tmp / "cfg" / "projects" / "proj.json", "off")
    got = _wrapper_enabled()({})
    from set_orch import read_run, rule_refresh
    assert got == (not rule_refresh._disabled(str(world.project) + "/"), read_run.settings(str(world.project) + "/") is not None)
