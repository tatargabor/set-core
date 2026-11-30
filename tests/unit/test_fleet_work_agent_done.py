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
    assert mandate_delivery.DONE_COMMAND in mandate_delivery.render_context(_record())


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
