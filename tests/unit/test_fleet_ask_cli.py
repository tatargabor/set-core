"""`set-fleet-ask`: resolve the desk, send as the asker, report — against a fake API and bus.

The properties a caller relies on: the request text goes to the bus and never to the
dashboard, a refusal sends nothing, a failed send is recorded as failed, and every failure
path exits non-zero with the reason.
"""

from __future__ import annotations

import io
import json
from types import SimpleNamespace

import pytest

from set_orch.fleet import ask_cli

MARKER = "ZZ-REQUEST-MARKER-ZZ"
SEAT = "alpha#aaaaaaaa"
SESSION = "aaaaaaaa-0000-4000-8000-000000000001"
DESK = {"project": "beta", "label": "beta-desk", "seat": "beta#0000dddd",
        "mandate_id": "m-1", "started": True, "pid": 900}


class Api:
    def __init__(self, resolve=(200, {"engagement_id": "e-1", "desk": DESK}), sent=(200, {}), listing=None):
        self.calls, self.resolve, self.sent, self.listing = [], resolve, sent, listing

    def __call__(self, method, path, body, timeout):
        self.calls.append((method, path, body))
        if path == "/api/fleet/desks/resolve":
            return self.resolve
        if path.endswith("/sent"):
            return self.sent
        if path.endswith("/failed"):
            return 200, {}
        if path.startswith("/api/fleet/engagements?"):
            return self.listing
        raise AssertionError(path)


class Bus:
    """`sac agents --json` and `sac send`, recorded."""

    def __init__(self, send_ok=True, seats=((SEAT, SESSION),), send_stdout=None):
        self.calls, self.send_ok, self.seats, self.send_stdout = [], send_ok, seats, send_stdout

    def __call__(self, argv, **kw):
        self.calls.append(list(argv))
        if argv[1] == "agents":
            return SimpleNamespace(returncode=0, stderr="", stdout=json.dumps({"agents": [
                {"agent": "alpha", "seats": [{"seat": s, "session": sid} for s, sid in self.seats]}]}))
        if argv[1] == "send":
            if not self.send_ok:
                return SimpleNamespace(returncode=1, stdout="", stderr="sac: send refused\nsac: no such seat")
            out = self.send_stdout if self.send_stdout is not None else json.dumps(
                {"ts": "2026-11-23T19:50:05.598+01:00", "room": "dm-alpha--beta", "wakes": [DESK["seat"]]})
            return SimpleNamespace(returncode=0, stdout=out, stderr="")
        raise AssertionError(argv)


def _ask(api, bus, **over):
    out, err = io.StringIO(), io.StringIO()
    args = dict(seat=SEAT, http=api, run=bus, out=out, err=err)
    args.update(over)
    code = ask_cli.ask("beta", f"please {MARKER} this", **args)
    return code, out.getvalue(), err.getvalue()


def test_a_request_is_resolved_sent_as_the_asker_and_reported():
    api, bus = Api(), Bus()
    code, out, _err = _ask(api, bus, subject="the export format")
    assert code == 0
    # 1. resolve — with the asker's seat and the subject, and WITHOUT the request text.
    method, path, body = api.calls[0]
    assert (method, path) == ("POST", "/api/fleet/desks/resolve")
    assert body == {"project": "beta", "requested_by": SEAT, "kind": "REQUEST", "subject": "the export format"}
    # 2. the bus send, addressed to the desk's SEAT (not the project name).
    assert bus.calls == [["sac", "send", "REQUEST", f"please {MARKER} this", "--to", "beta#0000dddd"]]
    # 3. the pointer goes back.
    assert api.calls[1] == ("POST", "/api/fleet/engagements/e-1/sent",
                            {"room": "dm-alpha--beta", "ts": "2026-11-23T19:50:05.598+01:00"})
    assert "e-1" in out and "beta#0000dddd" in out and "started for this request" in out


def test_the_request_text_never_reaches_the_dashboard():
    api, bus = Api(), Bus()
    _ask(api, bus, subject="short label")
    assert MARKER not in json.dumps(api.calls)


def test_a_question_is_sent_as_a_question():
    api, bus = Api(), Bus()
    _ask(api, bus, kind="QUESTION")
    assert api.calls[0][2]["kind"] == "QUESTION" and bus.calls[0][2] == "QUESTION"


def test_a_long_subject_is_cut_and_flattened():
    api, bus = Api(), Bus()
    _ask(api, bus, subject="line one\nline two " + "x" * 200)
    subject = api.calls[0][2]["subject"]
    assert "\n" not in subject and len(subject) <= ask_cli.SUBJECT_MAX


@pytest.mark.parametrize("status,payload,expect", [
    (409, {"detail": {"reason": "not-on-bus", "detail": "beta is not enrolled", "engagement_id": "e-9"}}, "not-on-bus"),
    (409, {"detail": {"reason": "archived", "detail": "beta is archived"}}, "archived"),
    (0, {"detail": "the dashboard could not be reached"}, "could not be reached"),
])
def test_a_refused_resolution_sends_nothing_and_says_why(status, payload, expect):
    api, bus = Api(resolve=(status, payload)), Bus()
    code, out, err = _ask(api, bus)
    assert code == 1 and expect in err and out == ""
    assert bus.calls == [] and len(api.calls) == 1


def test_the_bound_lists_what_is_open():
    api = Api(resolve=(429, {"detail": {"reason": "bound", "detail": "5 open; the bound is 5", "open": [
        {"id": "e-3", "project": "gamma", "state": "open", "age_seconds": 120.4, "subject": "old one"}]}}))
    code, _out, err = _ask(api, Bus())
    assert code == 1 and "bound" in err and "e-3" in err and "gamma" in err and "old one" in err


@pytest.mark.parametrize("bus", [
    Bus(send_ok=False),
    Bus(send_stdout="not json"),
    Bus(send_stdout=json.dumps({"ts": "x"})),          # no room: not a pointer
])
def test_a_send_the_bus_did_not_make_fails_the_engagement(bus):
    api = Api()
    code, out, err = _ask(api, bus)
    assert code == 1 and out == "" and "not sent" in err
    assert api.calls[1] == ("POST", "/api/fleet/engagements/e-1/failed", {"reason": "send-failed"})
    assert not any(path.endswith("/sent") for _m, path, _b in api.calls)


def test_a_request_on_the_bus_is_a_success_even_if_the_record_lags():
    api = Api(sent=(500, {"detail": "boom"}))
    code, out, err = _ask(api, Bus())
    assert code == 0 and "e-1" in out and "not recorded as open" in err


def test_the_asker_s_seat_is_found_by_its_session_id():
    bus = Bus(seats=(("alpha#bbbbbbbb", "other-session"), (SEAT, SESSION)))
    assert ask_cli.own_seat(SESSION, run=bus) == SEAT
    assert ask_cli.own_seat("no-such-session", run=bus) is None
    assert ask_cli.own_seat(None, run=bus) is None

    def missing(argv, **kw):
        raise FileNotFoundError("sac")

    assert ask_cli.own_seat(SESSION, run=missing) is None


def test_a_session_with_no_seat_is_told_to_enrol_and_nothing_is_asked(monkeypatch, capsys):
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "no-such-session")
    api, bus = Api(), Bus()
    assert ask_cli.main(["beta", "please"], http=api, run=bus) == 3
    assert api.calls == [] and "no seat on the bus" in capsys.readouterr().err


def test_main_asks_with_the_looked_up_seat(monkeypatch, capsys):
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SESSION)
    api, bus = Api(), Bus()
    assert ask_cli.main(["beta", "please do it", "--question"], http=api, run=bus) == 0
    assert api.calls[0][2]["requested_by"] == SEAT and api.calls[0][2]["kind"] == "QUESTION"


@pytest.mark.parametrize("argv", [[], ["beta"], ["beta", "   "]])
def test_usage_errors_ask_nothing(monkeypatch, argv, capsys):
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SESSION)
    api = Api()
    assert ask_cli.main(argv, http=api, run=Bus()) == 2
    assert api.calls == []


def test_the_list_shows_state_age_and_the_waiting_mark(monkeypatch, capsys):
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SESSION)
    api = Api(listing=(200, {"measured": False, "engagements": [
        {"id": "e-1", "state": "open", "project": "beta", "age_seconds": 3700.2, "waiting": True, "subject": "export"},
        {"id": "e-2", "state": "unmeasured", "project": "gamma", "age_seconds": 12, "waiting": False, "subject": None},
    ]}))
    assert ask_cli.main(["--list"], http=api, run=Bus()) == 0
    out = capsys.readouterr().out
    assert "e-1" in out and "waiting" in out and "3700" in out and "export" in out
    assert "e-2" in out and "unmeasured" in out and "could not be read" in out
    assert api.calls[0][1] == "/api/fleet/engagements?asker=alpha%23aaaaaaaa"


class SharedRoomsBus(Bus):
    """The bus as measured when a session asks its OWN project's desk: a send without a room
    is refused because both seats share every project room."""

    def __init__(self, dm_ok=True):
        super().__init__()
        self.dm_ok = dm_ok

    def __call__(self, argv, **kw):
        if argv[1] == "dm":
            self.calls.append(list(argv))
            if not self.dm_ok:
                return SimpleNamespace(returncode=1, stdout="", stderr="sac: no")
            return SimpleNamespace(returncode=0, stderr="", stdout=json.dumps(
                {"room": "dm-alpha-0000dddd-alpha-aaaaaaaa", "with": DESK["seat"]}))
        if argv[1] == "send" and argv[2] in ("REQUEST", "QUESTION"):
            self.calls.append(list(argv))
            return SimpleNamespace(returncode=1, stdout="", stderr=(
                "sac: You are in several rooms (a, b), so `room` is required — x"))
        if argv[1] == "send":
            self.calls.append(list(argv))
            return SimpleNamespace(returncode=0, stderr="", stdout=json.dumps(
                {"ts": "2026-11-24T11:20:00.000+01:00", "room": argv[2], "wakes": [DESK["seat"]]}))
        return super().__call__(argv, **kw)


def test_asking_one_s_own_project_falls_back_to_a_room_of_two():
    api, bus = Api(), SharedRoomsBus()
    code, out, err = _ask(api, bus)
    assert code == 0, err
    assert ["sac", "dm", DESK["seat"]] == [bus.calls[1][0].rsplit("/", 1)[-1]] + bus.calls[1][1:]
    assert bus.calls[2][1:4] == ["send", "dm-alpha-0000dddd-alpha-aaaaaaaa", "REQUEST"]
    assert bus.calls[2][-2:] == ["--to", DESK["seat"]]
    assert ("POST", "/api/fleet/engagements/e-1/sent",
            {"room": "dm-alpha-0000dddd-alpha-aaaaaaaa", "ts": "2026-11-24T11:20:00.000+01:00"}) in api.calls


def test_no_room_of_two_still_fails_the_engagement():
    api = Api()
    code, out, err = _ask(api, SharedRoomsBus(dm_ok=False))
    assert code == 1 and "room` is required" in err
    assert ("POST", "/api/fleet/engagements/e-1/failed", {"reason": "send-failed"}) in api.calls


# ── fleet-ask-fact: a message that asks for nothing starts nothing (B-259) ──────────────────

class NoApi:
    """Any dashboard call is the defect: resolution is what starts a desk."""

    def __init__(self):
        self.calls = []

    def __call__(self, method, path, body, timeout):
        self.calls.append((method, path, body))
        raise AssertionError(f"--fact reached the dashboard: {method} {path}")


def _tell(bus, **over):
    out, err = io.StringIO(), io.StringIO()
    args = dict(seat=SEAT, run=bus, out=out, err=err)
    args.update(over)
    code = ask_cli.tell("beta", f"done {MARKER}, thanks", **args)
    return code, out.getvalue(), err.getvalue()


def test_a_fact_is_sent_as_a_fact_to_the_project_by_name_and_reports_where():
    bus = Bus()
    code, out, err = _tell(bus)
    assert code == 0, err
    assert bus.calls == [["sac", "send", "FACT", f"done {MARKER}, thanks", "--to", "beta"]]
    assert "dm-alpha--beta" in out and "no desk was started" in out


def test_a_fact_carries_the_link_it_closes():
    bus = Bus()
    code, _out, err = _tell(bus, re_ts="2026-11-28T19:04:29.000+01:00")
    assert code == 0, err
    assert bus.calls[0][-3:] == ["--re", "2026-11-28T19:04:29.000+01:00", "--quiet"]


def test_a_fact_without_a_link_keeps_the_bus_s_waking_rule_unless_asked():
    bus = Bus()
    _tell(bus)
    assert "--quiet" not in bus.calls[0]
    bus = Bus()
    _tell(bus, quiet=True)
    assert bus.calls[0][-1] == "--quiet"


def test_a_refused_fact_fails_with_the_bus_reason():
    code, _out, err = _tell(Bus(send_ok=False))
    assert code == 1 and "no such seat" in err


def test_main_fact_never_calls_the_dashboard(monkeypatch, capsys):
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SESSION)
    api, bus = NoApi(), Bus()
    assert ask_cli.main(["beta", "done, thanks", "--fact"], http=api, run=bus) == 0
    assert api.calls == []
    assert [c[1:3] for c in bus.calls if c[1] == "send"] == [["send", "FACT"]]


@pytest.mark.parametrize("extra", [["--question"], ["--subject", "x"]])
def test_fact_refuses_the_asking_flags_and_sends_nothing(monkeypatch, extra, capsys):
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SESSION)
    api, bus = NoApi(), Bus()
    assert ask_cli.main(["beta", "done", "--fact", *extra], http=api, run=bus) == 2
    assert bus.calls == [] and api.calls == []


def test_re_without_fact_is_a_usage_error(monkeypatch, capsys):
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SESSION)
    api, bus = NoApi(), Bus()
    assert ask_cli.main(["beta", "x", "--re", "2026-11-28T19:04:29.000+01:00"], http=api, run=bus) == 2
    assert bus.calls == [] and api.calls == []


# ── B-260: a cleared session keeps its seat, under a new session id ─────────────────────────

class SelfBus(Bus):
    """The bus names the caller's seat itself (`self`), as it does by the owning window."""

    def __call__(self, argv, **kw):
        if argv[1] == "agents":
            self.calls.append(list(argv))
            return SimpleNamespace(returncode=0, stderr="", stdout=json.dumps({
                "self": SEAT, "agents": [{"agent": "alpha", "seats": [{"seat": SEAT, "session": SESSION}]}]}))
        return super().__call__(argv, **kw)


def test_the_bus_s_own_answer_names_the_seat_after_a_clear():
    assert ask_cli.own_seat("cleared-0000-new-session-id", run=SelfBus()) == SEAT


def test_without_self_a_different_session_id_finds_no_seat():
    assert ask_cli.own_seat("cleared-0000-new-session-id", run=Bus()) is None


def test_a_fact_from_a_session_with_no_seat_still_goes_out(monkeypatch, capsys):
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "cleared-0000-new-session-id")
    api, bus = NoApi(), Bus()
    assert ask_cli.main(["beta", "done, thanks", "--fact"], http=api, run=bus) == 0
    assert [c[1] for c in bus.calls] == ["send"] and api.calls == []


def test_a_request_from_a_cleared_session_uses_the_bus_s_self(monkeypatch, capsys):
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "cleared-0000-new-session-id")
    api, bus = Api(), SelfBus()
    assert ask_cli.main(["beta", "please do it"], http=api, run=bus) == 0
    assert api.calls[0][2]["requested_by"] == SEAT


# ── B-262: a call from outside the tree finds the seat from the session's own root ─────────

class CwdBus(Bus):
    """`sac` names the caller from its cwd: only a call run in `root` gets `self`."""

    def __init__(self, root, **kw):
        super().__init__(**kw)
        self.root = root
        self.cwds = []

    def __call__(self, argv, **kw):
        if argv[1] == "agents":
            self.cwds.append(kw.get("cwd"))
            payload = {"agents": []}
            if kw.get("cwd") == self.root:
                payload["self"] = SEAT
            return SimpleNamespace(returncode=0, stderr="", stdout=json.dumps(payload))
        return super().__call__(argv, **kw)


def _record(tmp_path, cwd):
    records = tmp_path / "sessions"
    records.mkdir()
    (records / "4242.json").write_text(json.dumps({"pid": 4242, "cwd": str(cwd)}))
    return str(records)


def test_outside_the_tree_the_seat_is_found_from_the_session_root(tmp_path, monkeypatch):
    root = tmp_path / "project"
    root.mkdir()
    elsewhere = tmp_path / "scratch"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    bus = CwdBus(str(root))
    seat, outside = ask_cli.find_seat("cleared-id", run=bus, env={"CLAUDE_PID": "4242"},
                                      record_dir=_record(tmp_path, root))
    assert seat == SEAT and outside is None
    assert bus.cwds == [None, str(root)]


def test_outside_the_tree_with_no_seat_anywhere_names_the_root_not_enrolment(tmp_path, monkeypatch):
    root = tmp_path / "project"
    root.mkdir()
    elsewhere = tmp_path / "scratch"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    seat, outside = ask_cli.find_seat("cleared-id", run=CwdBus("/nowhere"),
                                      env={"CLAUDE_PID": "4242"},
                                      record_dir=_record(tmp_path, root))
    assert seat is None and outside == str(root)


def test_inside_the_root_there_is_no_second_lookup(tmp_path, monkeypatch):
    """Negative control: in the root itself a miss is a real miss — one call, enrol advice."""
    root = tmp_path / "project"
    root.mkdir()
    monkeypatch.chdir(root)
    bus = CwdBus("/nowhere")
    seat, outside = ask_cli.find_seat("x", run=bus, env={"CLAUDE_PID": "4242"},
                                      record_dir=_record(tmp_path, root))
    assert (seat, outside) == (None, None) and bus.cwds == [None]


def test_no_session_record_means_no_root():
    assert ask_cli.session_root(env={}) is None
    assert ask_cli.session_root(env={"CLAUDE_PID": "not-a-pid"}) is None


@pytest.fixture(autouse=True)
def _no_real_session_record(monkeypatch):
    """The suite runs inside an agent session; its real `CLAUDE_PID` must not reach the
    machine's own session records through `session_root()`."""
    monkeypatch.delenv("CLAUDE_PID", raising=False)


# -- B-311: an answer read before a /clear is invisible in `sac inbox` afterwards ----------

ANSWERED = {"id": "e-9", "state": "answered", "kind": "REQUEST", "project": "beta",
            "age_seconds": 7186, "waiting": False, "subject": "box2", "desk_seat": "beta#dddddddd",
            "room": "dm-alpha--beta", "ts": "2026-12-05T20:03:04.418+01:00",
            "answer_ts": "2026-12-05T20:09:29.920+01:00"}


def test_the_list_points_an_answered_row_at_its_answer(monkeypatch, capsys):
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SESSION)
    api = Api(listing=(200, {"measured": True, "engagements": [ANSWERED]}))
    assert ask_cli.main(["--list"], http=api, run=Bus()) == 0
    out = capsys.readouterr().out
    assert "e-9" in out and "2026-12-05T20:09:29.920+01:00" in out and "--show e-9" in out


def test_show_prints_the_answer_text_from_the_room(tmp_path, capsys):
    room = tmp_path / "channels" / "dm-alpha--beta"
    room.mkdir(parents=True)
    (room / "beta#dddddddd.md").write_text(
        "## 2026-12-05T19:00:00.000+01:00 — FACT\nolder entry\n\n"
        "## 2026-12-05T20:09:29.920+01:00 — ANSWER (re: 2026-12-05T20:03:04.418+01:00)\n"
        "Started on box2; the connector is listed.\n\n"
        "## 2026-12-05T21:00:00.000+01:00 — FACT\nlater entry\n")
    (room / "alpha#aaaaaaaa.md").write_text("## 2026-12-05T20:03:04.418+01:00 — REQUEST → beta\nplease\n")
    api = Api(listing=(200, {"measured": True, "engagements": [ANSWERED]}))
    out = io.StringIO()
    assert ask_cli.show_own("alpha#aaaaaaaa", "e-9", http=api, out=out, store_root=tmp_path) == 0
    text = out.getvalue()
    assert "OVER" in text and "the connector is listed" in text
    assert "older entry" not in text and "later entry" not in text and "please" not in text


def test_show_of_an_open_request_says_the_wait_is_open(capsys):
    api = Api(listing=(200, {"measured": True, "engagements": [dict(ANSWERED, state="open", answer_ts=None)]}))
    out = io.StringIO()
    assert ask_cli.show_own("alpha#aaaaaaaa", "e-9", http=api, out=out) == 0
    assert "still open" in out.getvalue()


def test_show_of_someone_else_s_engagement_fails(capsys):
    api = Api(listing=(200, {"measured": True, "engagements": []}))
    err = io.StringIO()
    assert ask_cli.show_own("alpha#aaaaaaaa", "e-9", http=api, out=io.StringIO(), err=err) == 1
    assert "not an engagement" in err.getvalue()


def test_from_sets_the_bus_identity_of_a_session_less_caller(monkeypatch, capsys):
    """Measured 2026-12-05: a timer passed --from, sac still took it for the project itself."""
    import os
    monkeypatch.delenv("SET_AGENT_NAME", raising=False)
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    seen = {}

    class EnvBus(Bus):
        def __call__(self, argv, **kw):
            seen.setdefault("name", os.environ.get("SET_AGENT_NAME"))
            return super().__call__(argv, **kw)

    ask_cli.main(["beta", "please", "--from", "watcher"], http=Api(), run=EnvBus())
    assert seen["name"] == "watcher"


def test_from_keeps_an_identity_already_set(monkeypatch, capsys):
    import os
    monkeypatch.setenv("SET_AGENT_NAME", "explicit")
    ask_cli.main(["beta", "please", "--from", "watcher#aaaaaaaa"], http=Api(), run=Bus())
    assert os.environ["SET_AGENT_NAME"] == "explicit"


def test_a_project_room_without_the_desk_s_seat_falls_back_to_a_room_of_two():
    """B-380: measured 2026-12-08, three asks in a row were refused and the desk got nothing."""
    class EmptyRoomBus(SharedRoomsBus):
        def __call__(self, cmd, **kw):
            done = super().__call__(cmd, **kw)
            if done.returncode != 0:
                done.stderr = f'send: nobody in "dm-x--alpha" is called \'{DESK["seat"]}\' — the room has: (nobody yet)'
            return done

    api, bus = Api(), EmptyRoomBus()
    code, out, err = _ask(api, bus)
    assert code == 0, err
    assert bus.calls[1][1] == "dm" and bus.calls[2][-2:] == ["--to", DESK["seat"]]


def test_b338_batch_and_direct_ask_succeed_when_dm_room_has_nobody_yet():
    """B-338: safeguard for older `sac` versions where a newly opened pair room
    reports `(nobody yet)` — both `--batch` and a direct request fall back through
    `sac dm` and drop `--to` inside the empty two-party `dm-` room instead of refusing."""
    import io
    import types

    class BrandNewPairBus:
        def __init__(self, room_name):
            self.room_name = room_name
            self.calls = []

        def __call__(self, cmd, **kw):
            self.calls.append(cmd)
            if cmd[1] == "dm":
                return types.SimpleNamespace(returncode=0, stdout=json.dumps({"room": self.room_name}), stderr="")
            if cmd[1] == "send" and "--to" in cmd:
                target = cmd[cmd.index("--to") + 1]
                return types.SimpleNamespace(
                    returncode=1, stdout="",
                    stderr=f'sac: send: nobody in "{self.room_name}" is called \'{target}\' — the room has: (nobody yet).',
                )
            return types.SimpleNamespace(
                returncode=0,
                stdout=json.dumps({"room": cmd[2], "ts": "2026-12-26T18:00:00.000+01:00"}),
                stderr="",
            )

    class BatchApi:
        def __init__(self):
            self.calls = []

        def __call__(self, method, path, body, timeout):
            self.calls.append((method, path, body))
            if path == "/api/fleet/engagements/hold":
                return 200, {"engagement_id": "e-newproj0001", "engagement": {"hold_until": 1800000000.0}}
            return 200, {"ok": True}

    batch_api, batch_bus = BatchApi(), BrandNewPairBus("dm-alpha--gamma")
    out, err = io.StringIO(), io.StringIO()
    code = ask_cli.batch("gamma", "please update", seat="alpha#aaaaaaaa", http=batch_api, run=batch_bus, out=out, err=err)
    assert code == 0, err.getvalue()
    assert "e-newproj0001" in out.getvalue()
    assert batch_bus.calls[1][:3] == ["sac", "dm", "gamma"]
    assert batch_bus.calls[-1][:4] == ["sac", "send", "dm-alpha--gamma", "FACT"]
    assert "--to" not in batch_bus.calls[-1] and "--quiet" in batch_bus.calls[-1]

    direct_api, direct_bus = Api(), BrandNewPairBus("dm-alpha-aaaaaaaa--beta-0000dddd")
    code2, out2, err2 = _ask(direct_api, direct_bus)
    assert code2 == 0, err2
    assert direct_bus.calls[1][:3] == ["sac", "dm", DESK["seat"]]
    assert direct_bus.calls[-1][:4] == ["sac", "send", "dm-alpha-aaaaaaaa--beta-0000dddd", "REQUEST"]
    assert "--to" not in direct_bus.calls[-1]


def test_b338_populated_dm_room_missing_target_does_not_drop_to():
    """Only an empty `(nobody yet)` room of two drops `--to`; if the room already has
    other members and refuses the target seat, the send must stay refused loudly."""
    import types

    class PopulatedRoomBus:
        def __init__(self):
            self.calls = []

        def __call__(self, cmd, **kw):
            self.calls.append(cmd)
            if cmd[1] == "dm":
                return types.SimpleNamespace(returncode=0, stdout=json.dumps({"room": "dm-alpha--beta"}), stderr="")
            return types.SimpleNamespace(
                returncode=1, stdout="",
                stderr=f'sac: send: nobody in "dm-alpha--beta" is called \'{DESK["seat"]}\' — the room has: beta#11111111.',
            )

    api, bus = Api(), PopulatedRoomBus()
    code, _out, err = _ask(api, bus)
    assert code == 1 and "refused the send" in err
    assert all("--to" in c for c in bus.calls if c[1] == "send")


def test_an_agy_caller_asks_from_its_seat_without_a_session(tmp_path, monkeypatch):
    """B-469: `agy` puts no session id into its commands, so the bus knows the caller by its bare name."""
    (tmp_path / "registry.json").write_text(json.dumps({"agents": {
        "alpha": {"agent": "alpha", "project": "/w/alpha", "seats": {"alpha": {"session": None}}},
        "gamma": {"agent": "gamma", "project": "/w/gamma", "seats": {"gamma#1": {"session": "1"}}}}}))
    monkeypatch.setenv("SET_AGENT_COMM_DIR", str(tmp_path))

    def bus(name):
        return lambda argv, **kw: SimpleNamespace(returncode=0, stderr="", stdout=json.dumps(
            {"self": name, "agents": []}))
    assert ask_cli.own_seat(None, run=bus("alpha")) == "alpha"
    assert ask_cli.own_seat(None, run=bus("gamma")) is None
    # A session that is known and has no seat is still refused: the bare seat is somebody else's.
    assert ask_cli.own_seat(SESSION, run=bus("alpha")) is None


def test_options_may_stand_between_the_project_and_the_text(monkeypatch):
    """B-471: argparse gave the text up as "unrecognized arguments"."""
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SESSION)
    api = Api()
    assert ask_cli.main(["beta", "--subject", "s", "please do it", "--question"], http=api, run=Bus()) == 0
    assert api.calls[0][2]["kind"] == "QUESTION" and api.calls[0][2]["subject"] == "s"
