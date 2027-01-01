"""fleet-parked-worker-wake: a parked fleet work agent that missed a bus entry is woken once.

Measured 2026-11-29 (register B-276): a work agent parked at 00:54 on `sac wait`; the notice it
waited for was written at 01:32 as a broadcast FACT, which wakes nobody; it slept until 07:23.
Each test holds one property the net relies on.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from set_orch.fleet import parked_wake as pw

NOW = 1_000_000.0
SEAT = "proj#aaaaaaaa"


def row(**over):
    r = {"population": "started-here", "terminal_label": "proj-worker", "seat": SEAT,
         "session_id": "aaaaaaaa-1111-2222-3333-444444444444",
         "mandate": {"id": "m-1", "kind": "work"}, "state": "quiet", "runtime_status": "shell",
         "last_movement_seconds": 6 * 3600.0, "last_human_input_seconds": 7 * 3600.0}
    r.update(over)
    return r


def bus(tmp_path, rooms, writes):
    """members.json + channel files; `writes` = [(room, writer, mtime)]."""
    root = tmp_path / "bus"
    (root / "channels").mkdir(parents=True)
    (root / "members.json").write_text(json.dumps({SEAT: {"rooms": rooms, "left": []}}))
    for room, writer, mtime in writes:
        d = root / "channels" / room
        d.mkdir(exist_ok=True)
        f = d / f"{writer}.md"
        f.write_text("## 2026-11-29T01:32:51+01:00 — FACT  [x]\nSECRET BODY TEXT\n")
        os.utime(f, (mtime, mtime))
    return root


def run(tmp_path, rows, root, now=NOW):
    typed = []
    w = pw.ParkedWake(rows=rows, type_line=lambda label, line: typed.append((label, line)),
                      root=root, state_path=tmp_path / "state.json", clock=lambda: now)
    return w.run(), typed


# -- the decision ---------------------------------------------------------------------------

def test_the_overnight_case_is_woken():
    """Parked 6 h; a foreign write 5.4 h ago, after the park."""
    assert pw.decide(row(), (NOW - 5.4 * 3600, "dm-a--b"), None, now=NOW) == "wake"


@pytest.mark.parametrize("over,why", [
    ({"population": "adopted"}, "not-fleet-held"),
    ({"terminal_label": None}, "not-fleet-held"),
    ({"mandate": {"kind": "desk"}}, "not-a-work-agent"),
    ({"mandate": None}, "not-a-work-agent"),
    ({"seat": None}, "no-seat"),
    ({"state": "working"}, "busy"),
    ({"runtime_status": "tool"}, "busy"),
    ({"last_movement_seconds": None}, "movement-unmeasured"),
    ({"last_movement_seconds": 20 * 60.0}, "not-parked-long"),
    ({"last_human_input_seconds": 60.0}, "operator-present"),
])
def test_who_is_never_woken(over, why):
    assert pw.decide(row(**over), (NOW - 3600, "r"), None, now=NOW) == why


def test_a_write_before_the_park_is_not_missed_mail():
    assert pw.decide(row(last_movement_seconds=3600.0), (NOW - 3700, "r"), None, now=NOW) == "nothing-new"


def test_the_bus_s_own_wake_gets_its_grace_first():
    assert pw.decide(row(), (NOW - 5 * 60, "r"), None, now=NOW) == "within-grace"


def test_one_wake_per_write_and_a_cooldown_between_wakes():
    written = NOW - 3600
    assert pw.decide(row(), (written, "r"), {"at": NOW - 7200, "written": written}, now=NOW) == "already-woken-for-this"
    assert pw.decide(row(), (written + 60, "r"), {"at": NOW - 600, "written": written}, now=NOW) == "cooldown"
    assert pw.decide(row(), (written + 60, "r"), {"at": NOW - 2 * 3600, "written": written}, now=NOW) == "wake"


# -- the pass --------------------------------------------------------------------------------

def test_the_pass_types_one_line_naming_rooms_only_and_records_it(tmp_path, caplog):
    root = bus(tmp_path, ["dm-a--b", "studio"],
               [("dm-a--b", "other#bbbbbbbb", NOW - 5.4 * 3600), ("studio", SEAT, NOW - 60)])
    caplog.set_level("DEBUG")
    out, typed = run(tmp_path, [row()], root)
    assert [r["outcome"] for r in out] == ["wake"]
    assert len(typed) == 1 and typed[0][0] == "proj-worker"
    line = typed[0][1]
    assert "dm-a--b" in line and "studio" not in line          # own writes are not missed mail
    assert "SECRET" not in line and "SECRET" not in caplog.text
    state = json.loads((tmp_path / "state.json").read_text())
    assert "SECRET" not in json.dumps(state)
    # the next pass does not wake again for the same write
    out, typed = run(tmp_path, [row()], root, now=NOW + 300)
    assert typed == [] and out[0]["outcome"] in ("already-woken-for-this", "cooldown")


def test_a_left_room_is_not_watched(tmp_path):
    root = bus(tmp_path, ["dm-a--b"], [("dm-a--b", "other#bbbbbbbb", NOW - 3600)])
    (root / "members.json").write_text(json.dumps({SEAT: {"rooms": ["dm-a--b"], "left": ["dm-a--b"]}}))
    out, typed = run(tmp_path, [row()], root)
    assert typed == [] and out[0]["outcome"] == "nothing-new"


def test_a_typing_failure_is_retried_next_pass(tmp_path):
    root = bus(tmp_path, ["r"], [("r", "other#bbbbbbbb", NOW - 3600)])

    def boom(label, line):
        raise OSError("owner restarting")

    w = pw.ParkedWake(rows=[row()], type_line=boom, root=root, state_path=tmp_path / "s.json", clock=lambda: NOW)
    assert w.run()[0]["outcome"] == "type-failed"
    assert not (tmp_path / "s.json").exists()


def test_a_terminal_with_automatic_answers_off_is_left_alone(tmp_path):
    root = bus(tmp_path, ["r"], [("r", "other#bbbbbbbb", NOW - 3600)])
    w = pw.ParkedWake(rows=[row()], type_line=lambda *a: pytest.fail("typed"), root=root,
                      state_path=tmp_path / "s.json", clock=lambda: NOW, off_here=lambda label: True)
    assert w.run()[0]["outcome"] == "off-here"


def test_gone_sessions_are_dropped_from_the_state(tmp_path):
    (tmp_path / "state.json").write_text(json.dumps({"gone-session": {"at": 1.0, "written": 1.0}}))
    root = bus(tmp_path, [], [])
    run(tmp_path, [row()], root)
    assert "gone-session" not in json.loads((tmp_path / "state.json").read_text())


def test_switched_off_in_local_config():
    assert pw.enabled(get=lambda key: None) is True
    assert pw.enabled(get=lambda key: "off") is False


# -- an `agy` agent: the bus has no doorbell for it (silent-worker-notice) --------------------

QUIET = "<!-- sac:quiet -->"
AGY = {"provider": {"provider": "agy"}, "cwd": "/w/proj", "last_movement_seconds": 600.0}


def agy_bus(tmp_path, head, *, age=300.0, seats=None, body="SECRET BODY TEXT"):
    from datetime import datetime, timezone
    root = bus(tmp_path, [], [("dm-x--proj", "x", NOW - age)])
    ts = datetime.fromtimestamp(NOW - age, timezone.utc).isoformat()
    f = root / "channels" / "dm-x--proj" / "x.md"
    f.write_text(f"## {ts} — REQUEST{head}\n{body} → {SEAT}\n" if body != QUIET else f"## {ts} — FACT{head}\n{QUIET}\nthanks\n")
    os.utime(f, (NOW - age, NOW - age))
    (root / "registry.json").write_text(json.dumps({"agents": {"proj": {
        "agent": "proj", "project": "/w/proj", "seats": seats or {"proj": {"session": None}}}}}))
    return root


@pytest.mark.parametrize("head", [f" → {SEAT}", " → proj", f" → other#1, {SEAT} (re: 2027-01-01T00:00:00+01:00)"])
def test_an_entry_addressed_to_an_idle_agy_agent_wakes_it_soon(tmp_path, head):
    out, typed = run(tmp_path, [row(**AGY)], agy_bus(tmp_path, head))
    assert out[0]["outcome"] == "wake"
    assert "addressed to you" in typed[0][1] and "dm-x--proj" in typed[0][1] and "SECRET" not in typed[0][1]


def test_an_unaddressed_entry_keeps_the_long_bounds(tmp_path):
    assert run(tmp_path, [row(**AGY)], agy_bus(tmp_path, ""))[1] == []


def test_a_claude_agent_is_left_to_the_bus_doorbell(tmp_path):
    claude = {**AGY, "provider": {"provider": "anthropic"}}
    assert run(tmp_path, [row(**claude)], agy_bus(tmp_path, f" → {SEAT}"))[1] == []


def test_an_entry_sent_to_wake_nobody_wakes_nobody(tmp_path):
    """A `--quiet` closer. Waking on it let two `agy` agents answer each other's thanks for ever."""
    assert run(tmp_path, [row(**AGY)], agy_bus(tmp_path, f" → {SEAT}", body=QUIET))[1] == []


@pytest.mark.parametrize("theirs", [{"cwd": "/w/proj", "seat": None}, {"cwd": "/w/tree", "seat": "proj#bbbbbbbb"}])
def test_the_bare_project_name_is_not_this_agent_when_others_answer_to_it(tmp_path, theirs):
    other = row(**{**AGY, "session_id": "bbbb", "terminal_label": "b", "mandate": None,
                   "provider": {"provider": "anthropic"}, **theirs})
    assert run(tmp_path, [row(**AGY), other], agy_bus(tmp_path, " → proj"))[1] == []


def test_a_seat_that_is_the_bare_name_is_woken_by_it_beside_a_sibling(tmp_path):
    other = row(**{**AGY, "session_id": "bbbb", "terminal_label": "b", "mandate": None,
                   "provider": {"provider": "anthropic"}, "seat": None})
    assert len(run(tmp_path, [row(**{**AGY, "seat": None}), other], agy_bus(tmp_path, " → proj"))[1]) == 1


@pytest.mark.parametrize("position,woken", [(None, True), (700.0, True), (300.0, False)])
def test_an_unread_entry_from_before_the_park_wakes_and_a_read_one_does_not(tmp_path, position, woken):
    """It arrived during the last turn: written 300 s ago, parked 200 s ago."""
    from datetime import datetime, timezone
    root = agy_bus(tmp_path, f" → {SEAT}")
    at = {} if position is None else {"x": datetime.fromtimestamp(NOW - position, timezone.utc).isoformat()}
    (root / "cursors.json").write_text(json.dumps({f"dm-x--proj::{SEAT}": at, "dm-x--proj::other": {"x": "2099-01-01"}}))
    mine = row(**{**AGY, "last_movement_seconds": 200.0,
                  "mandate": {"id": "m-1", "kind": "work", "declared_at": NOW - 5000}})
    assert bool(run(tmp_path, [mine], root)[1]) is woken


def test_a_seat_without_a_session_is_found_by_its_folder(tmp_path):
    out, typed = run(tmp_path, [row(seat=None, **AGY)], agy_bus(tmp_path, " → proj"))
    assert out[0]["outcome"] == "wake" and len(typed) == 1


def test_two_agents_that_share_a_sessionless_seat_are_both_left_alone(tmp_path):
    """The old worker must not go back to work beside the one that replaced it."""
    rows = [row(seat=None, **AGY), row(seat=None, session_id="bbbb", terminal_label="b", **AGY)]
    out, typed = run(tmp_path, rows, agy_bus(tmp_path, " → proj"))
    assert typed == [] and {r["outcome"] for r in out} == {"no-seat"}
