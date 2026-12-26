"""fleet-work-agent-done — the done step, the work sweep's decision, and the
human-input measure they both depend on. Every rule is held in both directions."""

import json
import time

import pytest

from set_orch.fleet import mandate, mandate_cli, mandate_delivery, work_close
from set_orch.fleet import state as S


# --------------------------------------------------------------------------- #
# the done step
# --------------------------------------------------------------------------- #

@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    # The bus store is isolated too: the done step now reads it to decide quiet or waking.
    monkeypatch.setenv("SET_AGENT_COMM_DIR", str(tmp_path / "bus"))
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    store = mandate.MandateStore()
    calls = []
    monkeypatch.setattr(mandate_cli, "_post_to_requester",
                        lambda who, text, quiet=False: calls.append(("post", who, text, quiet)) or None)
    monkeypatch.setattr(mandate_cli, "_stop_label",
                        lambda label: calls.append(("stop", label, store.get(made_id[0])["ended"])) or None)
    made_id = [None]
    # The real measurement walks this test process's ancestors; a stub keeps the suite
    # independent of the session it runs in.
    monkeypatch.setattr(mandate_cli, "measure_running_commands", lambda *a, **k: (0, "", []))

    def make(**over):
        args = dict(kind="work", goal="answer three questions", project="p", cwd="/x/p",
                    label="p-1", unit="set-agent-p-1.scope", requested_by="other#abcd1234")
        args.update(over)
        rec = store.create(**args)
        made_id[0] = rec["id"]
        monkeypatch.setenv(mandate.ENV_MANDATE, rec["id"])
        return rec
    return store, calls, make


def test_done_posts_then_ends_then_stops(env):
    store, calls, make = env
    rec = make()
    assert mandate_cli.main(["done", "answered all three"]) == 0
    assert [c[0] for c in calls] == ["post", "stop"]
    assert calls[0][1] == "other#abcd1234" and "answered all three" in calls[0][2]
    # The mandate was ALREADY ended when the stop ran — the order the listing race needs.
    assert calls[1][2] and calls[1][2]["reason"] == "agent-done"
    assert store.get(rec["id"])["ended"]["reason"] == "agent-done"


# --- the done line goes quiet after the worker's own report (wake cost, 2026-11-30) ---

REQUESTER = "other#abcd1234"
WORKER_SESSION = "5eed1234-0000-4000-8000-000000000000"


def _bus(tmp_path, seats):
    """A bus store with a registry naming `seats` ({seat: session}) and nothing else."""
    root = tmp_path / "bus"
    (root / "channels").mkdir(parents=True, exist_ok=True)
    reg = {"agents": {"p": {"seats": {seat: {"session": sess} for seat, sess in seats.items()}}}}
    (root / "registry.json").write_text(json.dumps(reg))
    return root


def _write(root, room, seat, header, body="text"):
    d = root / "channels" / room
    d.mkdir(parents=True, exist_ok=True)
    with open(d / f"{seat}.md", "a") as f:
        f.write(f"{header}\n{body}\n\n")


def _ts(offset=0.0):
    from datetime import datetime
    return datetime.fromtimestamp(time.time() + offset).astimezone().isoformat(timespec="milliseconds")


def test_done_goes_quiet_when_the_worker_already_addressed_the_requester(env, tmp_path, monkeypatch):
    store, calls, make = env
    root = _bus(tmp_path, {"p#5eed1234": WORKER_SESSION})
    make(session_id=WORKER_SESSION)
    _write(root, "studio", "p#5eed1234", f"## {_ts(1)} — FACT → {REQUESTER}")
    assert mandate_cli.main(["done", "x"]) == 0
    assert calls[0][0] == "post" and calls[0][3] is True


def test_done_is_quiet_when_the_seat_is_found_through_the_own_session_env(env, tmp_path, monkeypatch):
    _store, calls, make = env
    root = _bus(tmp_path, {"p#5eed1234-2da": WORKER_SESSION})  # a grown seat name: looked up
    make()
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", WORKER_SESSION)
    _write(root, "r", "p#5eed1234-2da", f"## {_ts(1)} — ANSWER → x#11111111, {REQUESTER} (re: 2026-01-01T00:00:00.000+01:00)")
    assert mandate_cli.main(["done", "x"]) == 0
    assert calls[0][3] is True


@pytest.mark.parametrize("header", [
    "## {ts} — FACT",                                         # a broadcast names nobody
    "## {ts} — FACT → x#11111111",                            # somebody else
    "## {ts} — ANSWER → x#11111111 (re: other#abcd1234)",     # a back-reference is not an address
    "## {ts} — FACT → other#abcd12345",                       # a longer seat is not the requester
    "## {old} — FACT → other#abcd1234",                       # before the mandate began
    "## not-a-ts — FACT → other#abcd1234",                    # not an entry header
])
def test_done_keeps_waking_without_a_report_to_the_requester(env, tmp_path, header):
    _store, calls, make = env
    root = _bus(tmp_path, {"p#5eed1234": WORKER_SESSION})
    make(session_id=WORKER_SESSION)
    _write(root, "studio", "p#5eed1234", header.format(ts=_ts(1), old=_ts(-3600)))
    assert mandate_cli.main(["done", "x"]) == 0
    assert calls[0][3] is False


def test_another_sessions_report_does_not_silence_this_ones_done_line(env, tmp_path):
    _store, calls, make = env
    root = _bus(tmp_path, {"p#5eed1234": WORKER_SESSION, "p#99999999": "9999-other"})
    make(session_id=WORKER_SESSION)
    _write(root, "studio", "p#99999999", f"## {_ts(1)} — FACT → {REQUESTER}")
    assert mandate_cli.main(["done", "x"]) == 0
    assert calls[0][3] is False


def test_an_unreadable_bus_keeps_the_done_line_waking(env, tmp_path):
    _store, calls, make = env
    (tmp_path / "bus").mkdir()
    (tmp_path / "bus" / "registry.json").write_text("{not json")
    make(session_id=WORKER_SESSION)
    assert mandate_cli.main(["done", "x"]) == 0
    assert calls[0][3] is False


@pytest.mark.parametrize("quiet", [True, False])
def test_post_passes_quiet_to_the_bus_only_when_asked(monkeypatch, quiet):
    seen = []

    class Done:
        returncode, stdout, stderr = 0, "", ""

    monkeypatch.setattr(mandate_cli, "_sac_bin", lambda: "sac")
    monkeypatch.setattr(mandate_cli, "_pair_room", lambda sac, who: "dm-room")
    monkeypatch.setattr(mandate_cli.subprocess, "run", lambda argv, **kw: seen.append(argv) or Done())
    assert mandate_cli._post_to_requester(REQUESTER, "[done] x", quiet=quiet) is None
    assert seen[0][:6] == ["sac", "send", "dm-room", "FACT", "[done] x", "--to"]
    assert ("--quiet" in seen[0]) is quiet


def test_a_failed_post_ends_nothing_and_stops_nothing(env, monkeypatch):
    store, calls, make = env
    rec = make()
    monkeypatch.setattr(mandate_cli, "_post_to_requester", lambda who, text, quiet=False: "bus down")
    assert mandate_cli.main(["done", "x"]) == 1
    assert calls == []
    assert store.get(rec["id"])["ended"] is None


@pytest.mark.parametrize("over", [dict(kind="desk"), dict(requested_by=None)])
def test_only_an_agent_requested_work_mandate_can_be_done(env, over):
    store, calls, make = env
    rec = make(**over)
    assert mandate_cli.main(["done", "x"]) == 2
    assert calls == [] and store.get(rec["id"])["ended"] is None


def test_no_mandate_in_the_environment_is_refused(env, monkeypatch):
    _store, calls, _make = env
    monkeypatch.delenv(mandate.ENV_MANDATE, raising=False)
    assert mandate_cli.main(["done", "x"]) == 2
    assert calls == []


def test_agent_done_is_an_end_reason_and_not_a_fulfilment(env):
    store, _calls, make = env
    rec = make()
    store.end(rec["id"], "agent-done")
    public = mandate.public(store.get(rec["id"]))
    assert public["ended"]["reason"] == "agent-done"
    assert not any("fulfil" in k for k in public)


# --------------------------------------------------------------------------- #
# delivery
# --------------------------------------------------------------------------- #

def _record(**over):
    rec = dict(id="m-1", kind="work", goal="g", project="p", requested_by="other#1")
    rec.update(over)
    return rec


def test_an_agent_requested_work_mandate_is_told_how_to_end():
    text = mandate_delivery.render_context(_record())
    assert mandate_delivery.DONE_COMMAND in text
    assert "WHOLE order" in text and "no background work" in text
    assert f"{mandate_delivery.DONE_COMMAND} --partial" in text
    assert "keeps this session open" in text


@pytest.mark.parametrize("over", [dict(requested_by=None), dict(kind="desk")])
def test_others_are_not_told_to_end_themselves(over):
    assert mandate_delivery.DONE_COMMAND not in mandate_delivery.render_context(_record(**over))


# --------------------------------------------------------------------------- #
# the work sweep's decision
# --------------------------------------------------------------------------- #

NOW = 1_000_000.0
BOUND = 2 * 3600.0


def _row(**over):
    row = {
        "population": "started-here", "terminal_label": "p-1", "state": "quiet",
        "attention": "background", "tool": None, "runtime_status": "shell",
        "last_movement_seconds": 3 * 3600.0,
        # The brief: human input right at the start, 4 h ago.
        "last_human_input_seconds": 4 * 3600.0 - 5,
        "mandate": {"id": "m-1", "kind": "work", "requested_by": "other#1",
                    "ended": None, "declared_at": NOW - 4 * 3600.0},
    }
    for k, v in over.items():
        row[k] = v
    return row


def test_answered_then_forgotten_is_stopped():
    assert work_close.decision(_row(), bound=BOUND, now=NOW) == (work_close.STOP, "work-idle")


@pytest.mark.parametrize("over, why", [
    (dict(last_movement_seconds=600.0), "recent-movement"),
    (dict(last_movement_seconds=None), "movement-unmeasured"),
    (dict(last_human_input_seconds=1800.0), "operator-took-over"),
    (dict(state="asking"), "state-asking"),
    (dict(state="unknown"), "state-unknown"),
    (dict(attention="prompt"), "attention-prompt"),
    (dict(tool="Bash"), "busy"),
    (dict(population="foreign"), "not-a-work-agent"),
])
def test_every_reason_to_keep(over, why):
    assert work_close.decision(_row(**over), bound=BOUND, now=NOW) == (work_close.KEEP, why)


@pytest.mark.parametrize("mandate_over", [dict(kind="desk"), dict(requested_by=None),
                                          dict(ended={"reason": "stopped"})])
def test_only_open_agent_requested_work_mandates_are_swept(mandate_over):
    row = _row()
    row["mandate"] = {**row["mandate"], **mandate_over}
    assert work_close.decision(row, bound=BOUND, now=NOW)[0] == work_close.KEEP


# --------------------------------------------------------------------------- #
# the human-input measure (the root of B-205: harness turns read as a person)
# --------------------------------------------------------------------------- #

def _line(**entry):
    base = {"type": "user", "timestamp": "2026-11-23T18:00:00.000Z",
            "message": {"role": "user", "content": "hello"}}
    base.update(entry)
    return json.dumps(base)


def test_a_person_counts():
    assert S._human_entry_epoch(_line(origin={"kind": "human"})) is not None
    assert S._human_entry_epoch(_line()) is not None  # an older runtime: no origin field


@pytest.mark.parametrize("entry", [
    dict(origin={"kind": "task-notification", "producer": "session-task"}),
    dict(isMeta=True),
])
def test_harness_turns_do_not_count(entry):
    assert S._human_entry_epoch(_line(**entry)) is None


# --------------------------------------------------------------------------- #
# B-207 — the done line reaches a requester that shares several rooms
# B-208 — the command the mandate names is installed
# --------------------------------------------------------------------------- #

FAKE_SAC = r'''#!/usr/bin/env python3
"""A channel that refuses an un-roomed send, the way sac does when two seats share
several rooms, and opens a room of two on `dm`. Every call is logged."""
import json, os, sys
args = sys.argv[1:]
with open(os.environ["FAKE_SAC_LOG"], "a") as fh:
    fh.write(json.dumps(args) + "\n")
if args[0] == "dm":
    if os.environ.get("FAKE_SAC_DM") == "refuse":
        sys.stderr.write("dm: refused\n"); sys.exit(1)
    print(json.dumps({"room": "dm-pair-room", "with": args[1], "created": True}))
    sys.exit(0)
if args[0] == "send":
    if args[1] in ("FACT", "REQUEST", "QUESTION", "ANSWER"):
        sys.stderr.write("You are in several rooms (a, b), so `room` is required\n"); sys.exit(1)
    print(json.dumps({"room": args[1], "wakes": []})); sys.exit(0)
sys.exit(2)
'''


@pytest.fixture
def fake_sac(tmp_path, monkeypatch):
    sac = tmp_path / "sac"
    sac.write_text(FAKE_SAC)
    sac.chmod(0o755)
    log = tmp_path / "sac.log"
    monkeypatch.setenv("FAKE_SAC_LOG", str(log))
    monkeypatch.setattr(mandate_cli, "_sac_bin", lambda: str(sac))
    return lambda: [json.loads(line) for line in log.read_text().splitlines()]


def test_the_done_line_goes_to_the_room_of_two_when_rooms_are_shared(fake_sac):
    assert mandate_cli._post_to_requester("set-core#abcd1234", "[done] x") is None
    calls = fake_sac()
    assert calls[0] == ["dm", "set-core#abcd1234"]
    assert calls[1] == ["send", "dm-pair-room", "FACT", "[done] x", "--to", "set-core#abcd1234"]


def test_a_refused_dm_falls_back_to_the_plain_send_and_carries_its_refusal(fake_sac, monkeypatch):
    monkeypatch.setenv("FAKE_SAC_DM", "refuse")
    why = mandate_cli._post_to_requester("set-core#abcd1234", "[done] x")
    assert why and "room" in why
    assert fake_sac()[-1] == ["send", "FACT", "[done] x", "--to", "set-core#abcd1234"]


def test_a_requester_that_is_not_a_seat_opens_no_room(fake_sac):
    mandate_cli._post_to_requester("some-project", "[done] x")
    assert [c[0] for c in fake_sac()] == ["send"]


def test_the_done_command_the_mandate_names_is_in_the_install_list():
    import pathlib
    import re
    root = pathlib.Path(__file__).resolve().parents[2]
    listed = re.search(r"local scripts=\(([^)]*)\)", (root / "install.sh").read_text()).group(1).split()
    tool = mandate_delivery.DONE_COMMAND.split()[0]
    assert (root / "bin" / tool).exists()
    assert tool in listed
    assert "set-fleet-ask" in listed


# --------------------------------------------------------------------------- #
# the done step measures first (mandate-done-open-work, B-348)
# --------------------------------------------------------------------------- #

def _change(tmp_path, tasks, name="c1"):
    f = tmp_path / "proj" / "openspec" / "changes" / name / "tasks.md"
    f.parent.mkdir(parents=True)
    f.write_text(tasks)
    return dict(cwd=str(tmp_path / "proj"), scope={"paths": [], "change": name})


def _wrapped(command):
    """A tool shell's command line as read from /proc on a live session (2026-12-06): the
    wrapper ends `&& eval '<command>' && pwd -P >| <cwd file>`, a `'` written as `'"'"'`."""
    quoted = command.replace("'", "'\"'\"'")
    return ("/bin/bash -c source ~/.claude/shell-snapshots/snapshot-bash-1-x.sh 2>/dev/null || true"
            " && { 'eval' 'case x in esac' 2>/dev/null || :; }"
            f" && eval '{quoted}' && pwd -P >| /tmp/claude-ab12-cwd")


#: The real measurement, taken at import: the `env` fixture replaces the module's name.
_REAL_MEASURE = mandate_cli.measure_running_commands


def _session_with(monkeypatch, *commands):
    """The done step counts for real, over an injected process table: a session (pid 10)
    whose tool shells run `commands`; the step itself is pid 20 under its own shell 5."""
    kids = {10: [(11 + i, _wrapped(c)) for i, c in enumerate(commands)] + [(5, _wrapped("done"))]}
    monkeypatch.setattr(mandate_cli, "measure_running_commands",
                        lambda: _REAL_MEASURE(20, **_procs(kids, {20: 5, 5: 10}, {10})))


def _assert_nothing_happened(store, calls, rec):
    assert calls == []                                  # no post, no stop
    assert store.get(rec["id"])["ended"] is None        # still open


def test_unticked_tasks_refuse_and_name_them(env, tmp_path, capsys):
    store, calls, make = env
    rec = make(**_change(tmp_path, "- [x] a\n- [ ] write the thing\n"))
    assert mandate_cli.main(["done", "x"]) == 3
    err = capsys.readouterr().err
    assert "1 task(s) unticked in change c1" in err and "write the thing" in err
    assert err.count("--partial") == 1
    _assert_nothing_happened(store, calls, rec)


def test_at_most_five_tasks_are_named_each_cut(env, tmp_path, capsys):
    store, calls, make = env
    make(**_change(tmp_path, "".join(f"- [ ] t{i} " + "y" * 300 + "\n" for i in range(8))))
    assert mandate_cli.main(["done", "x"]) == 3
    err = capsys.readouterr().err
    assert "8 task(s) unticked" in err
    named = [ln for ln in err.splitlines() if ln.startswith("    - [ ]")]
    assert len(named) == 5 and all(len(ln.strip()) <= 160 for ln in named)


def test_the_refusal_comes_before_the_post(env, tmp_path, monkeypatch):
    store, calls, make = env
    make(**_change(tmp_path, "- [ ] a\n"))
    order = []
    monkeypatch.setattr(mandate_cli, "_post_to_requester",
                        lambda *a, **k: order.append("post") or None)
    monkeypatch.setattr(mandate_cli.mandate.MandateStore, "end",
                        lambda *a, **k: order.append("end"))
    assert mandate_cli.main(["done", "x"]) == 3
    assert order == []


def test_every_task_ticked_posts_ends_and_stops_as_before(env, tmp_path):
    store, calls, make = env
    rec = make(**_change(tmp_path, "- [x] a\n- [x] b\n"))
    assert mandate_cli.main(["done", "x"]) == 0
    assert [c[0] for c in calls] == ["post", "stop"]
    assert store.get(rec["id"])["ended"]["reason"] == "agent-done"


def test_a_running_command_refuses(env, monkeypatch, capsys):
    store, calls, make = env
    rec = make()
    monkeypatch.setattr(mandate_cli, "measure_running_commands", lambda *a, **k: (2, "", [(77, _wrapped("cd web && pnpm dev --port 1")), (78, "sleep 9")]))
    assert mandate_cli.main(["done", "x"]) == 3
    err = capsys.readouterr().err
    assert "2 other command(s)" in err
    assert "pid 77: cd web && pnpm dev --port 1\n" in err and "pid 78: sleep 9" in err
    assert "run the done step alone" in err
    _assert_nothing_happened(store, calls, rec)


def test_no_change_declared_says_so_and_goes_on(env, capsys):
    store, calls, make = env
    rec = make()
    assert mandate_cli.main(["done", "x"]) == 0
    out = capsys.readouterr().out
    assert "open work was not measured (not-declared; no change is declared" in out
    assert [c[0] for c in calls] == ["post", "stop"]


def test_session_process_not_found_says_so_and_tasks_decide_alone(env, monkeypatch, capsys):
    store, calls, make = env
    make()
    monkeypatch.setattr(mandate_cli, "measure_running_commands",
                        lambda *a, **k: (None, mandate_cli.NO_SESSION, []))
    assert mandate_cli.main(["done", "x"]) == 0
    assert "background work was not measured (the process of the calling session" in capsys.readouterr().out
    assert [c[0] for c in calls] == ["post", "stop"]


@pytest.mark.parametrize("why", ["process tree too large",
                                 "reading the process table failed (OSError)"])
def test_a_session_whose_commands_cannot_be_counted_refuses(env, monkeypatch, capsys, why):
    """A session process WAS found and its tree could not be read. Heavy work is what a large
    tree looks like, so this is not "nothing running"."""
    store, calls, make = env
    rec = make()
    monkeypatch.setattr(mandate_cli, "measure_running_commands", lambda *a, **k: (None, why, []))
    assert mandate_cli.main(["done", "x"]) == 3
    assert f"background work could not be measured ({why}); nothing was ended" in capsys.readouterr().err
    _assert_nothing_happened(store, calls, rec)


def test_the_real_walk_says_no_session_with_the_word_the_done_step_compares():
    r = mandate_cli.measure_running_commands(20, **_procs({}, {20: 12, 12: 1}, set()))
    assert r == (None, mandate_cli.NO_SESSION, [])


def test_a_failing_open_work_measurement_refuses(env, monkeypatch, capsys):
    store, calls, make = env
    rec = make()
    from set_orch.fleet import close_record
    monkeypatch.setattr(close_record, "open_work", lambda m: 1 / 0)
    assert mandate_cli.main(["done", "x"]) == 3
    assert "could not be measured (error-ZeroDivisionError); nothing was ended" in capsys.readouterr().err
    _assert_nothing_happened(store, calls, rec)


def test_any_other_unmeasured_reason_refuses(env, monkeypatch, capsys):
    store, calls, make = env
    rec = make()
    from set_orch.fleet import close_record
    monkeypatch.setattr(close_record, "open_work", lambda m: {"unmeasured": "something-new"})
    assert mandate_cli.main(["done", "x"]) == 3
    _assert_nothing_happened(store, calls, rec)


def test_a_non_utf8_tasks_file_still_counts_and_refuses(env, tmp_path, capsys):
    store, calls, make = env
    kw = _change(tmp_path, "")
    (tmp_path / "proj" / "openspec" / "changes" / "c1" / "tasks.md").write_bytes(
        b"- [x] caf\xe9\n- [ ] one \xff\xfe\n- [ ] two\n")
    rec = make(**kw)
    assert mandate_cli.main(["done", "x"]) == 3
    assert "2 task(s) unticked in change c1" in capsys.readouterr().err
    _assert_nothing_happened(store, calls, rec)


@pytest.mark.parametrize("name", ["../../x", "a/b", "a\\b", "..", "a..b", "  "])
def test_a_change_name_that_climbs_is_never_read(env, tmp_path, name):
    from set_orch.fleet import close_record
    outside = tmp_path / "x"
    outside.mkdir()
    (outside / "tasks.md").write_text("- [ ] secret\n")
    (tmp_path / "proj" / "openspec" / "changes").mkdir(parents=True)
    m = {"cwd": str(tmp_path / "proj"), "scope": {"change": name}}
    assert close_record.open_work(m) == {"unmeasured": "unsafe-change-name"}
    assert close_record.unticked_lines(m) == []


def test_a_climbing_change_name_refuses_and_is_never_read(env, tmp_path, capsys):
    """Its own word, not "not found": a name the step will not read says nothing about the work."""
    store, calls, make = env
    (tmp_path / "x").mkdir()
    (tmp_path / "x" / "tasks.md").write_text("- [ ] secret\n")
    (tmp_path / "proj" / "openspec" / "changes").mkdir(parents=True)
    rec = make(cwd=str(tmp_path / "proj"), scope={"paths": [], "change": "../../x"})
    assert mandate_cli.main(["done", "x"]) == 3
    cap = capsys.readouterr()
    assert "could not be measured (unsafe-change-name)" in cap.err
    assert "--change <name>" in cap.err and "--partial" in cap.err
    assert "secret" not in cap.err + cap.out
    _assert_nothing_happened(store, calls, rec)


def test_a_tasks_file_that_is_there_and_unreadable_refuses(env, tmp_path, capsys):
    from set_orch.fleet import close_record
    store, calls, make = env
    (tmp_path / "proj" / "openspec" / "changes" / "c1" / "tasks.md").mkdir(parents=True)
    rec = make(cwd=str(tmp_path / "proj"), scope={"paths": [], "change": "c1"})
    assert close_record.open_work(rec) == {"unmeasured": "change-unreadable"}
    assert mandate_cli.main(["done", "x"]) == 3
    assert "could not be measured (change-unreadable)" in capsys.readouterr().err
    _assert_nothing_happened(store, calls, rec)


def test_a_change_that_is_not_there_goes_on_announced(env, tmp_path, capsys):
    store, calls, make = env
    (tmp_path / "proj" / "openspec" / "changes").mkdir(parents=True)
    (tmp_path / "proj" / "openspec" / "changes" / "afile").write_text("x")
    for name in ("gone", "afile"):          # no folder; a FILE where the folder would be
        make(cwd=str(tmp_path / "proj"), scope={"paths": [], "change": name})
        assert mandate_cli.main(["done", "x"]) == 0
        assert "open work was not measured (change-not-found)" in capsys.readouterr().out


# --- running_commands, with injected readers (the shape was measured live) ---

SHELL = "/bin/bash -c source ~/.claude/shell-snapshots/snapshot-bash-1-x.sh && sleep 120"


def _procs(children, parents, records):
    return dict(parent_of=lambda p: parents.get(p), children_of=lambda p: children.get(p, []),
                has_record=lambda p: p in records)


def test_running_commands_counts_descendants_not_mcp_nor_own_ancestors():
    kids = {10: [(11, SHELL), (12, SHELL), (13, "node devauth.mjs serve"), (15, "sleep 5")],
            13: [(30, SHELL)],                       # behind an intermediary: still counted
            11: [(31, "sleep 120")]}
    # the step runs in pid 12 (a tool shell, an ancestor of the step at pid 20)
    count, why, found = mandate_cli.measure_running_commands(
        20, **_procs(kids, {20: 12, 12: 10}, {10}))
    assert (count, why) == (2, "") and sorted(p for p, _ in found) == [11, 30]


def test_the_inbox_waiter_is_not_counted_a_sleep_is():
    waiter = "/bin/bash -c source ~/.claude/shell-snapshots/snapshot-bash-1-x.sh && sac wait --room r"
    waiter2 = "/bin/bash -c source ~/.claude/shell-snapshots/snapshot-zsh-1-x.sh && node sac.mjs wait"
    nap = "/bin/bash -c source ~/.claude/shell-snapshots/snapshot-bash-1-x.sh && sleep 9"
    other = "/bin/bash -c source ~/.claude/shell-snapshots/snapshot-bash-1-x.sh && echo sacred waiting"
    kids = {10: [(11, waiter), (12, waiter2), (13, nap), (14, other)]}
    count, _why, found = mandate_cli.measure_running_commands(20, **_procs(kids, {20: 5, 5: 10}, {10}))
    assert count == 2 and sorted(p for p, _ in found) == [13, 14]


@pytest.mark.parametrize("command", [
    "sac wait --once",
    "SET_AGENT_NAME=p SET_AGENT_ROOM=a,b /opt/node/25.6.1/bin/node /src/set-agent-comm/bin/sac.mjs wait --once",
    "node '/src/bin/sac.mjs' wait",
    "sac wait --once 2>&1",
    "sac wait --once >/dev/null 2>&1",
])
def test_the_waiter_alone_in_a_real_wrapper_is_not_counted(command):
    kids = {10: [(11, _wrapped(command))]}
    assert mandate_cli.running_commands(20, **_procs(kids, {20: 5, 5: 10}, {10})) == 0


@pytest.mark.parametrize("command", [
    "npm run dev & sac wait",
    "sleep 3000; sac wait --once",
    "sac wait --once && pnpm build",
    "sac wait --once | tee log",
    "sac wait --once > /tmp/out.txt",
    "sac wait --once 2>&1; pnpm dev",
    "echo sac wait",
    "sac waiting",
    "sac send room FACT 'wait'",
    "pnpm dev",
])
def test_a_waiter_beside_other_work_is_counted(command):
    """The exclusion reads the WHOLE command the agent ran, not a substring of the wrapper."""
    kids = {10: [(11, _wrapped(command))]}
    assert mandate_cli.running_commands(20, **_procs(kids, {20: 5, 5: 10}, {10})) == 1


def test_the_done_step_goes_on_when_only_the_inbox_waiter_runs(env, monkeypatch):
    store, calls, make = env
    rec = make()
    _session_with(monkeypatch, "SET_AGENT_NAME=p node /src/bin/sac.mjs wait --once")
    assert mandate_cli.main(["done", "x"]) == 0
    assert [c[0] for c in calls] == ["post", "stop"]
    assert store.get(rec["id"])["ended"]["reason"] == "agent-done"


def test_the_done_step_refuses_a_waiter_started_beside_other_work(env, monkeypatch, capsys):
    store, calls, make = env
    rec = make()
    _session_with(monkeypatch, "sac wait --once", "pnpm dev & sac wait --once")
    assert mandate_cli.main(["done", "x"]) == 3
    err = capsys.readouterr().err
    assert "1 other command(s)" in err and "pid 12: pnpm dev & sac wait --once\n" in err
    _assert_nothing_happened(store, calls, rec)


def test_a_zsh_snapshot_shell_is_a_tool_shell():
    assert mandate_cli._is_tool_shell("/bin/zsh -c source ~/.claude/shell-snapshots/snapshot-zsh-1-x.sh && ls")
    assert not mandate_cli._is_tool_shell("sleep 120")
    assert not mandate_cli._is_tool_shell("")


def test_command_text_is_the_agents_own_command_and_cut():
    # the command itself holds `&&` and a quote: neither the wrapper's cwd link nor the last
    # `&&` link of the command is what the agent is shown
    assert mandate_cli._command_text(_wrapped("cd web && echo 'a b' && pnpm dev")) \
        == "cd web && echo 'a b' && pnpm dev"
    assert "pwd -P" not in mandate_cli._command_text(_wrapped("true"))
    assert mandate_cli._command_text(_wrapped("z" * 300)) == "z" * 100
    assert mandate_cli._inner_command(_wrapped("a\nb")) == "a\nb"
    # an unrecognised wrapper: the tail, never an exception
    assert mandate_cli._inner_command("bash -c source x && a && b") is None
    assert mandate_cli._command_text("sleep " + "9" * 300) == ("sleep " + "9" * 300)[-100:].strip()


def test_running_commands_none_when_no_session_record():
    r = mandate_cli.measure_running_commands(20, **_procs({}, {20: 12, 12: 1}, set()))
    assert r[0] is None and "not found" in r[1]


def test_running_commands_none_when_a_reader_raises():
    def boom(_p):
        raise OSError("gone")
    r = mandate_cli.measure_running_commands(20, parent_of=boom, children_of=boom,
                                             has_record=lambda p: False)
    assert r[0] is None


def test_running_commands_zero_when_only_own_shell():
    kids = {10: [(12, SHELL)]}
    assert mandate_cli.running_commands(20, **_procs(kids, {20: 12, 12: 10}, {10})) == 0


def test_the_hop_cap_and_the_pid_one_break():
    # a parent chain that never ends: the walk stops at the cap and says "not found"
    r = mandate_cli.measure_running_commands(
        100, parent_of=lambda p: p + 1, children_of=lambda p: [], has_record=lambda p: False)
    assert r[0] is None and "not found" in r[1]
    seen = []
    r = mandate_cli.measure_running_commands(
        100, parent_of=lambda p: seen.append(p) or 1, children_of=lambda p: [],
        has_record=lambda p: p == 1)
    assert r[0] is None and seen == [100]       # pid 1 is never asked for a record


def test_a_process_tree_that_is_too_deep_or_too_big_is_not_measured():
    deep = mandate_cli.measure_running_commands(
        20, parent_of=lambda p: 10, has_record=lambda p: p == 10,
        children_of=lambda p: [(p + 1000, "x")])
    assert deep[0] is None and "too large" in deep[1]
    wide = mandate_cli.measure_running_commands(
        20, parent_of=lambda p: 10, has_record=lambda p: p == 10,
        children_of=lambda p: [(i, "x") for i in range(6000)] if p == 10 else [])
    assert wide[0] is None and "too large" in wide[1]


# --- the default readers on the real /proc ---

def test_proc_parent_of_this_process_is_its_parent():
    import os
    assert mandate_cli._proc_parent(os.getpid()) == os.getppid()


def test_the_stat_parser_survives_a_comm_with_a_space_and_a_paren():
    assert mandate_cli._parse_stat_ppid("42 (a b) c)d) S 7 42 42 0 -1") == 7
    assert mandate_cli._parse_stat_ppid("garbage") is None


def test_the_default_reader_finds_a_spawned_tool_shell_under_this_process():
    import os
    import subprocess
    proc = subprocess.Popen(["bash", "-c",
                             "source /dev/null && : shell-snapshots/snapshot-bash-test && sleep 5 && true"])
    try:
        found = []
        for _ in range(100):      # the child's command line is empty until its exec finishes
            found = [c for c in mandate_cli._proc_children(os.getpid())
                     if c[0] == proc.pid and c[1]]
            if found:
                break
            time.sleep(0.02)
        assert found and mandate_cli._is_tool_shell(found[0][1])
        count, _why, items = mandate_cli.measure_running_commands(
            os.getpid(), has_record=lambda p: p == os.getppid())
        assert proc.pid in [p for p, _ in items]
    finally:
        proc.kill()
        proc.wait()


# --- --partial ---

def test_partial_posts_waking_keeps_the_line_and_ends_nothing(env, capsys, monkeypatch):
    store, calls, make = env
    rec = make()
    assert mandate_cli.main(["done", "--partial", "first screen out; three left"]) == 0
    assert calls == [("post", "other#abcd1234",
                      f"[partial] p-1 (mandate {rec['id']}): first screen out; three left", False)]
    kept = store.get(rec["id"])
    assert kept["ended"] is None
    assert [p["line"] for p in kept["partials"]] == ["first screen out; three left"]
    assert isinstance(kept["partials"][0]["at"], float)
    assert "stays open and this session goes on" in capsys.readouterr().out


def test_partial_ignores_open_work(env, tmp_path):
    store, calls, make = env
    make(**_change(tmp_path, "- [ ] a\n"))
    assert mandate_cli.main(["done", "--partial", "half"]) == 0


def test_partial_post_failure_keeps_nothing(env, monkeypatch, capsys):
    store, calls, make = env
    rec = make()
    monkeypatch.setattr(mandate_cli, "_post_to_requester", lambda *a, **k: "bus down")
    assert mandate_cli.main(["done", "--partial", "half"]) == 1
    assert "bus down" in capsys.readouterr().err
    assert store.get(rec["id"])["partials"] == [] and store.get(rec["id"])["ended"] is None


def test_partial_on_an_ended_mandate_does_not_claim_it_stays_open(env, monkeypatch, capsys):
    store, calls, make = env
    rec = make()
    monkeypatch.setattr(mandate.MandateStore, "add_partial", lambda self, i, line: "ended")
    assert mandate_cli.main(["done", "--partial", "half"]) == 0
    cap = capsys.readouterr()
    assert "was not kept on the mandate (ended)" in cap.err
    assert "stays open" not in cap.out + cap.err


def test_a_store_that_cannot_keep_the_partial_line_says_so_and_does_not_raise(env, monkeypatch, capsys):
    store, calls, make = env
    rec = make()

    def boom(self, i, line):
        raise OSError("disk full")
    monkeypatch.setattr(mandate.MandateStore, "add_partial", boom)
    assert mandate_cli.main(["done", "--partial", "half"]) == 0
    cap = capsys.readouterr()
    assert "was not kept on the mandate (the mandate store could not be written: OSError)" in cap.err
    assert "stays open" not in cap.out + cap.err
    assert [c[0] for c in calls] == ["post"] and store.get(rec["id"])["ended"] is None


def test_add_partial_says_why_not(env):
    store, calls, make = env
    rec = make()
    assert store.add_partial("m-nope", "x") == "not-found"
    assert store.add_partial(rec["id"], "  ") == "empty"
    assert store.add_partial(rec["id"], "x") is None
    store.end(rec["id"], "agent-done")
    assert store.add_partial(rec["id"], "y") == "ended"


@pytest.mark.parametrize("line", ["", "   "])
def test_partial_empty_line_is_refused(env, line):
    store, calls, make = env
    rec = make()
    assert mandate_cli.main(["done", "--partial", line]) == 2
    _assert_nothing_happened(store, calls, rec)


@pytest.mark.parametrize("over", [dict(kind="desk"), dict(requested_by=None)])
def test_partial_has_the_same_eligibility_as_done(env, over):
    store, calls, make = env
    make(**over)
    assert mandate_cli.main(["done", "--partial", "half"]) == 2
    assert calls == []


def test_partials_are_capped_in_count_and_length(env):
    store, calls, make = env
    rec = make()
    for i in range(55):
        store.add_partial(rec["id"], f"{i} " + "z" * 600)
    kept = store.get(rec["id"])["partials"]
    assert len(kept) == 50 and kept[0]["line"].startswith("5 ") and len(kept[0]["line"]) == 500


def test_b302_done_refuses_unverified_claim_that_findings_were_sent(env, tmp_path, capsys):
    """B-302: when the bus is measured and the agent never addressed its requester, a done line
    claiming results were delivered elsewhere is refused (exit 3) without posting, ending, or
    stopping; ordinary descriptions, negated wording, and unmeasured bus reads pass through;
    once the agent addresses its requester on the bus, the same done line succeeds."""
    store, calls, make = env
    root = _bus(tmp_path, {"p#5eed1234": WORKER_SESSION})
    rec = make(session_id=WORKER_SESSION)

    for claimed in (
        "GO, 5 minor findings sent to requester on the bus",
        "reported to set-core#abcd1234",
        "results are in the room",
        "posted findings in the dm",
        "bug report sent to requester",
        "error report sent on the bus",
        "crash analysis posted to the room",
    ):
        rc = mandate_cli.main(["done", claimed])
        assert rc == 3, claimed
        err = capsys.readouterr().err
        assert "no bus message" in err and "--partial" in err
        assert calls == [] and store.get(rec["id"])["ended"] is None

    # Non-claims and negated wording must NOT be falsely refused.
    for safe in (
        "fixed the mail being sent twice",
        "findings NOT sent; nothing to report",
        "fixed routing on the bus",
        "fixed bug reported to set-core",
    ):
        assert mandate_cli._claims_sent_elsewhere(safe) is False, safe

    # Unreadable bus store (missing channels/ or unreadable registry) -> measured=False,
    # so it must NOT refuse claiming "no bus message was found".
    (root / "registry.json").unlink()
    ts_val, measured = mandate_cli._check_already_reported(rec, REQUESTER)
    assert ts_val is None and measured is False
    # Restore registry, drop channels/ -> still unmeasured
    _bus(tmp_path, {"p#5eed1234": WORKER_SESSION})
    (root / "channels").rmdir()
    ts_val, measured = mandate_cli._check_already_reported(rec, REQUESTER)
    assert ts_val is None and measured is False

    # Restore bus store and write a real addressed entry -> done succeeds quietly.
    root = _bus(tmp_path, {"p#5eed1234": WORKER_SESSION})
    _write(root, "dm-p--other", "p#5eed1234", f"## {_ts(1)} — ANSWER → {REQUESTER}")
    rc2 = mandate_cli.main(["done", "GO, 5 minor findings sent to requester on the bus"])
    assert rc2 == 0
    assert [c[0] for c in calls] == ["post", "stop"]
    assert calls[0][3] is True  # quiet, because already reported
    assert store.get(rec["id"])["ended"]["reason"] == "agent-done"
