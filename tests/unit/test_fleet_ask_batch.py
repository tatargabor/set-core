"""fleet-ask-batch: a request that can wait is sent now and handed to a desk later, together.

Measured 2026-11-28 (openspec/changes/archive/2026-11-28-fleet-ask-fact/measurements.md, and fleet-ask-batch's
proposal): 110 cold desk starts in five days would have been at most 61 with one start per
project per day, and one notice fan-out into 14 rooms started 12 desks. Each test holds one
property the batch relies on; the fake bus directory uses the bus's own heading shapes.
"""

from __future__ import annotations

import io
import json
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from set_orch.fleet import ask_cli
from set_orch.fleet import engagement as eng_mod
from set_orch.fleet import takeover as tk
from set_orch.fleet.desk import Desk
from set_orch.fleet.mandate import MandateStore

from test_fleet_room_adoption import B, NOW, NOW_DT, iso, post, store, desk_row  # noqa: E402


def hold(s, project="beta", mode="daily", asker="alpha#aaaaaaaa", room=None, ts=None):
    rec = s.hold(asker=asker, project=project, mode=mode)
    if room:
        s.mark_sent(rec["id"], room=room, ts=ts)
    return s.get(rec["id"])


# -- the record ------------------------------------------------------------------------------

def test_a_batched_request_is_held_with_its_release_time(tmp_path):
    s = store(tmp_path)
    rec = hold(s, room="dm-alpha--beta", ts=iso(10))
    assert rec["state"] == "held" and rec["hold_mode"] == "daily"
    assert rec["hold_until"] == eng_mod.next_flush(NOW) and rec["hold_until"] > NOW
    assert rec["room"] == "dm-alpha--beta"          # sent: the pointer is kept, the state stays held


def test_held_requests_neither_fill_the_bound_nor_keep_a_desk_alive(tmp_path):
    s = store(tmp_path)
    for _ in range(eng_mod.max_open()):
        hold(s)
    assert s.live_asked_by("alpha#aaaaaaaa") == 0 and s.live_for_desk("beta") == 0
    s.open(asker="alpha#aaaaaaaa", project="beta")    # not refused: nothing held counts


def test_batching_is_not_refused_at_the_open_bound(tmp_path):
    s = store(tmp_path)
    for _ in range(eng_mod.max_open()):
        s.open(asker="alpha#aaaaaaaa", project="beta")
    assert hold(s)["state"] == "held"


def test_a_release_hold_waits_for_the_safety_bound(tmp_path):
    rec = hold(store(tmp_path), mode="release")
    assert rec["hold_until"] == NOW + eng_mod.RELEASE_HOLD_MAX_SECONDS


def test_flush_makes_only_that_project_due(tmp_path):
    s = store(tmp_path)
    a, b, other = hold(s), hold(s), hold(s, project="gamma")
    assert sorted(s.flush("beta")) == sorted([a["id"], b["id"]])
    assert s.get(a["id"])["hold_until"] == NOW and s.get(other["id"])["hold_until"] > NOW
    assert s.flush("nothing-here") == []


def test_the_flush_time_is_the_next_one(monkeypatch):
    monkeypatch.setattr(eng_mod.local_config, "get", lambda key: "09:00")
    morning = datetime(2026, 11, 28, 8, 0).timestamp()
    evening = datetime(2026, 11, 28, 19, 0).timestamp()
    assert datetime.fromtimestamp(eng_mod.next_flush(morning)) == datetime(2026, 11, 28, 9, 0)
    assert datetime.fromtimestamp(eng_mod.next_flush(evening)) == datetime(2026, 11, 29, 9, 0)
    monkeypatch.setattr(eng_mod.local_config, "get", lambda key: "25:00")
    with pytest.raises(ValueError):
        eng_mod.next_flush(morning)


def test_a_linked_reply_answers_a_held_request(tmp_path):
    s = store(tmp_path)
    ts = iso(600)
    post(tmp_path, "dm-alpha--beta", "alpha#aaaaaaaa", f"## {ts} — REQUEST → beta")
    rec = hold(s, room="dm-alpha--beta", ts=ts)
    post(tmp_path, "dm-alpha--beta", "beta#0000dddd", f"## {iso(60)} — ANSWER (re: {ts})")
    eng_mod.refresh(s, store_root=tmp_path)
    assert s.get(rec["id"])["state"] == "answered"


# -- the fan-out -----------------------------------------------------------------------------

def fan(tmp_path, rooms, *, ago=200, step=5.0, seat="alpha#aaaaaaaa"):
    for i in range(rooms):
        post(tmp_path, f"dm-alpha--p{i:02d}", seat, f"## {iso(ago - i * step)} — REQUEST")


def test_a_fan_out_into_twelve_rooms_is_held(tmp_path):
    s = store(tmp_path)
    fan(tmp_path, 12)
    ids = eng_mod.adopt_room_requests(s, store_root=tmp_path, since=NOW - 3600, now=NOW)
    assert len(ids) == 12
    assert {s.get(i)["state"] for i in ids} == {"held"}
    assert {s.get(i)["hold_mode"] for i in ids} == {"fanout"}


def test_four_rooms_are_adopted_as_before(tmp_path):
    s = store(tmp_path)
    fan(tmp_path, 4)
    ids = eng_mod.adopt_room_requests(s, store_root=tmp_path, since=NOW - 3600, now=NOW)
    assert len(ids) == 4 and {s.get(i)["state"] for i in ids} == {"open"}


def test_rooms_spread_wider_than_the_window_are_not_a_fan_out(tmp_path):
    s = store(tmp_path)
    fan(tmp_path, 6, ago=3000, step=400.0)
    ids = eng_mod.adopt_room_requests(s, store_root=tmp_path, since=NOW - 7200, now=NOW)
    assert {s.get(i)["state"] for i in ids} == {"open"}


def test_a_fan_out_seen_late_holds_what_no_desk_has_yet(tmp_path):
    """The loop straddles the adoption age: the first round sees 3 adoptable, all 6 posted."""
    s = store(tmp_path)
    fan(tmp_path, 3, ago=200)
    for i in range(3, 6):
        post(tmp_path, f"dm-alpha--p{i:02d}", "alpha#aaaaaaaa", f"## {iso(30)} — REQUEST")
    first = eng_mod.adopt_room_requests(s, store_root=tmp_path, since=NOW - 3600, now=NOW)
    assert {s.get(i)["state"] for i in first} == {"held"}


# -- the round ---------------------------------------------------------------------------------

class Round:
    def __init__(self, tmp_path, now):
        self.now = now
        self.engagements = eng_mod.EngagementStore(str(tmp_path / "state" / "e.json"), clock=lambda: self.now)
        self.mandates = MandateStore(str(tmp_path / "m.json"))
        self.starts = []

    def run(self, rows):
        def start_desk(project, *, requested_by, takeover):
            self.starts.append(project)
            made = self.mandates.create(kind="desk", goal="Answer requests", project=project, cwd="/x",
                                        label=f"{project}-desk", takeover=takeover)
            return Desk(project=project, label=f"{project}-desk", seat=f"{project}#0000eeee",
                        mandate_id=made["id"], started=True)

        released = tk.release_held(self.engagements, rows, now=self.now)
        watch = tk.TakeoverWatch(
            engagements=self.engagements, mandates=self.mandates, rows=rows,
            cpu=lambda unit, pid: None, interrupt=lambda label, line: None, stop=lambda label: None,
            start_desk=start_desk, b=B, clock=lambda: self.now, seen=lambda *a: None)
        return released, watch.run()


def test_a_held_request_goes_to_a_live_desk_at_once_and_starts_nothing(tmp_path):
    r = Round(tmp_path, NOW)
    rec = hold(r.engagements, room="dm-alpha--beta", ts=iso(30))
    released, out = r.run([desk_row()])
    assert released == [rec["id"]] and out[0]["decision"] == tk.ASSIGN and r.starts == []
    assert r.engagements.get(rec["id"])["desk_seat"] == "beta#0000dddd"


def test_a_held_request_that_is_not_due_stays_held(tmp_path):
    r = Round(tmp_path, NOW)
    rec = hold(r.engagements, room="dm-alpha--beta", ts=iso(30))
    released, out = r.run([])
    assert released == [] and out == [] and r.engagements.get(rec["id"])["state"] == "held"


def test_three_due_requests_for_one_project_make_one_start(tmp_path):
    r = Round(tmp_path, NOW)
    ids = [hold(r.engagements, room="dm-alpha--beta", ts=iso(3000 + i))["id"] for i in range(3)]
    other = hold(r.engagements, project="gamma", room="dm-alpha--gamma", ts=iso(3000))["id"]
    r.engagements.flush("beta")
    r.now = NOW + 1
    released, out = r.run([])
    assert sorted(released) == sorted(ids) and r.starts == ["beta"]
    assert {r.engagements.get(i)["desk_seat"] for i in ids} == {"beta#0000eeee"}
    assert r.engagements.get(other)["state"] == "held"


# -- the command -------------------------------------------------------------------------------

SEAT = "alpha#aaaaaaaa"


class Api:
    def __init__(self):
        self.calls = []

    def __call__(self, method, path, body, timeout):
        self.calls.append((method, path, body))
        if path == "/api/fleet/engagements/hold":
            return 200, {"engagement_id": "e-9", "engagement": {"hold_until": NOW + 3600}}
        if path.endswith("/sent") or path.endswith("/withdraw"):
            return 200, {}
        if path == "/api/fleet/engagements/flush":
            return 200, {"project": body["project"], "released": ["e-1", "e-2"]}
        raise AssertionError(f"unexpected dashboard call {method} {path}")


def bus(ok=True):
    calls = []

    def run(argv, **kw):
        calls.append(list(argv))
        if not ok:
            return SimpleNamespace(returncode=1, stdout="", stderr="sac: no such project")
        return SimpleNamespace(returncode=0, stderr="", stdout=json.dumps(
            {"ts": "2026-11-28T20:00:00.000+01:00", "room": "dm-alpha--beta"}))
    run.calls = calls
    return run


def test_batch_holds_sends_to_the_project_and_never_resolves():
    api, run, out = Api(), bus(), io.StringIO()
    code = ask_cli.batch("beta", "update the page", seat=SEAT, http=api, run=run, out=out, err=io.StringIO())
    assert code == 0
    assert [c[1] for c in api.calls] == ["/api/fleet/engagements/hold", "/api/fleet/engagements/e-9/sent"]
    assert api.calls[0][2] == {"project": "beta", "requested_by": SEAT, "kind": "REQUEST", "mode": "daily"}
    argv = run.calls[0]
    assert argv[:3] == ["sac", "send", "FACT"] and argv[-3:] == ["--to", "beta", "--quiet"]
    assert argv[3].endswith("\nupdate the page") and "engagement e-9" in argv[3]
    assert "No desk was started" in out.getvalue()


def test_a_refused_batch_send_withdraws_the_hold():
    api, err = Api(), io.StringIO()
    assert ask_cli.batch("beta", "x", seat=SEAT, http=api, run=bus(ok=False), out=io.StringIO(), err=err) == 1
    assert api.calls[-1][1] == "/api/fleet/engagements/e-9/withdraw" and "no such project" in err.getvalue()


def test_flush_reports_what_it_released(capsys):
    assert ask_cli.main(["--flush", "beta"], http=Api(), run=bus()) == 0
    assert "2 held request(s) for beta are due now" in capsys.readouterr().out


def test_batch_and_fact_together_is_a_usage_error(monkeypatch, capsys):
    api, run = Api(), bus()
    assert ask_cli.main(["beta", "x", "--fact", "--batch"], http=api, run=run) == 2
    assert api.calls == [] and run.calls == []


def test_a_released_hold_gets_a_desk_even_if_a_live_session_read_it(tmp_path):
    """A mandate-bound session that read the quiet entry is not taken for the request's owner."""
    r = Round(tmp_path, NOW)
    rec = hold(r.engagements, room="dm-alpha--beta", ts=iso(3000))
    r.engagements.flush("beta")
    r.now = NOW + 1
    tk.release_held(r.engagements, [], now=r.now)
    watch = tk.TakeoverWatch(
        engagements=r.engagements, mandates=r.mandates, rows=[],
        cpu=lambda unit, pid: None, interrupt=lambda label, line: None, stop=lambda label: None,
        start_desk=lambda project, *, requested_by, takeover: Desk(
            project=project, label="beta-desk", seat="beta#0000eeee", mandate_id="m-x", started=True),
        b=B, clock=lambda: r.now, seen=lambda *a: "beta#0000aaaa")
    out = watch.run()
    assert out[0]["decision"] == tk.START and r.engagements.get(rec["id"])["desk_seat"] == "beta#0000eeee"


def test_a_request_held_overnight_is_not_past_the_ceiling_when_its_desk_starts_on_it(tmp_path):
    """B-280, measured 2026-11-29: sent 23:13, held until a 07:30 flush, interrupted as
    "past-ceiling" 90 s after its desk took it, because the desk clock ran from the send."""
    r = Round(tmp_path, NOW - 8 * 3600)
    rec = hold(r.engagements, room="dm-alpha--beta", ts=iso(30))
    assert r.engagements.get(rec["id"])["sent_at"] == NOW - 8 * 3600
    r.now = NOW
    r.engagements.flush("beta")
    released, out = r.run([desk_row()])
    assert released == [rec["id"]] and out[0]["decision"] == tk.ASSIGN
    assert r.engagements.get(rec["id"])["released_at"] == NOW
    r.now = NOW + 90
    _, out = r.run([desk_row(last_movement_seconds=3.0)])
    assert out[0]["decision"] == tk.NONE, out
    # the ceiling still applies, counted from the release
    r.now = NOW + B.ceiling_seconds + 60
    _, out = r.run([desk_row(last_movement_seconds=3.0)])
    assert (out[0]["decision"], out[0]["why"]) == (tk.INTERRUPT, "past-ceiling")


def test_b359_six_unclaimed_released_batched_requests_do_not_block_direct_request(tmp_path, monkeypatch):
    """B-359: in bounded/off mode, released batched requests with no live desk stay unclaimed open;
    six of them must not fill the asker's open-request bound (5) and block a direct request."""
    monkeypatch.setattr(tk, "takeover_may_start", lambda: False)
    r = Round(tmp_path, NOW)
    ids = []
    for i in range(6):
        rec = hold(r.engagements, project=f"proj-{i}", room=f"dm-alpha--proj-{i}", ts=iso(100 + i))
        r.engagements.flush(f"proj-{i}")
        ids.append(rec["id"])
    r.now = NOW + 1
    released, out = r.run([])
    assert len(released) == 6 and len(out) == 6
    assert all(r.engagements.get(eid)["state"] == "open" for eid in ids)
    assert all(o["decision"] == tk.NONE and o["why"] == "autostart-off" for o in out)

    # Direct request to a live desk (default limit 5) MUST still succeed
    direct = r.engagements.open(asker="alpha#aaaaaaaa", project="gamma", limit=5)
    assert direct["state"] == "resolving"

    # Once a desk claims 4 of those released requests (plus the 1 direct = 5), the 6th hits bound
    for eid in ids[:4]:
        r.engagements.assign_desk(eid, label="desk-x", seat="proj#1111aaaa", mandate_id="m-1")
    with pytest.raises(eng_mod.EngagementError) as err:
        r.engagements.open(asker="alpha#aaaaaaaa", project="delta", limit=5)
    assert err.value.kind == "bound"


def test_b359_unclaimed_room_adopted_requests_also_do_not_block_direct_request(tmp_path):
    """WARNING review fix: room-adopted requests with no desk yet (source='room', hold_mode=None)
    also do not fill the asker's open-request bound until a desk claims them."""
    es = store(tmp_path, NOW)
    for i in range(6):
        es.adopt(asker="alpha#aaaaaaaa", project=f"proj-{i}", room=f"dm-alpha--proj-{i}",
                 ts=iso(200 + i), kind="REQUEST", sent_at=NOW)
    direct = es.open(asker="alpha#aaaaaaaa", project="gamma", limit=5)
    assert direct["state"] == "resolving"


