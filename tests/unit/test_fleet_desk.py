"""The desk: one session that answers for a project, found or started — never guessed.

Every dependency of resolution is a callable, so these tests drive the DECISION and nothing
else: no owner, no bus, no registry. What must hold is what a requester relies on blind —
a working session is never handed a stranger's request, two requests never produce two desks,
and a start that would leave a silent agent behind is refused before it happens.
"""

from __future__ import annotations

import json
import subprocess
from types import SimpleNamespace

import pytest

from set_orch.fleet import desk as desk_mod
from set_orch.fleet import mandate
from set_orch.fleet.desk import DeskRefused, DeskResolver, LabelHeld, StartFailed
from set_orch.fleet.mandate import MandateStore

ROOT = "/x/beta"


class World:
    """A fake fleet: a registry, live agents, and an owner that starts on request."""

    def __init__(self, tmp_path):
        self.mandates = MandateStore(str(tmp_path / "state" / "fleet-mandates.json"))
        self.projects = [{"name": "beta", "root": ROOT, "archived": False}]
        self.agents = []
        self.inventory_readable = True
        self.starts = []
        self.start_error = None
        self.seat_after_polls = 0   # how many polls until a started desk has a seat
        self.enrolled = True
        self.trusted = True
        self.location_ok = True
        self.now = 0.0
        self.sleeps = 0
        self._pid = 5000
        self._env = {}              # pid -> mandate id (what the process carries)

    # dependencies -------------------------------------------------------------
    def live_agents(self):
        if not self.inventory_readable:
            return None
        for row in self.agents:
            if row.get("_seat_in", 0) > 0:
                row["_seat_in"] -= 1
                if row["_seat_in"] == 0:
                    row["seat"] = row["_future_seat"]
        return [dict(r) for r in self.agents]

    def start(self, **kw):
        self.starts.append(kw)
        if self.start_error is not None:
            raise self.start_error
        self._pid += 1
        pid = self._pid
        self._env[pid] = kw["mandate_id"]
        row = {"pid": pid, "population": "started-here", "terminal_label": kw["label"],
               "unit": f"set-agent-{kw['label']}.scope", "session_id": f"sess-{pid}",
               "seat": None, "state": "working"}
        if self.seat_after_polls == 0:
            row["seat"] = f"beta#{pid:08x}"
        elif self.seat_after_polls > 0:
            row["_seat_in"] = self.seat_after_polls
            row["_future_seat"] = f"beta#{pid:08x}"
        self.agents.append(row)
        return {"label": kw["label"], "pid": pid, "unit": row["unit"]}

    def add_agent(self, *, kind=None, project="beta", label="beta-1200", population="started-here",
                  seat="beta#0000aaaa", goal="do some work"):
        self._pid += 1
        pid = self._pid
        if kind:
            rec = self.mandates.create(kind=kind, goal=goal, project=project, cwd=ROOT, label=label,
                                       unit=f"set-agent-{label}.scope")
            self._env[pid] = rec["id"]
        self.agents.append({"pid": pid, "population": population, "terminal_label": label,
                            "unit": f"set-agent-{label}.scope", "session_id": f"sess-{pid}",
                            "seat": seat, "state": "working"})
        return pid

    def resolver(self, **over):
        args = dict(
            mandates=self.mandates, live_agents=self.live_agents, projects=lambda: self.projects,
            start=self.start, start_location_ok=lambda root: self.location_ok,
            enrolled=lambda project: self.enrolled, trusted=lambda root: self.trusted,
            clock=lambda: self.now, sleep=self._sleep, ready_timeout=60.0,
        )
        args.update(over)
        return DeskResolver(**args)

    def _sleep(self, seconds):
        self.sleeps += 1
        self.now += seconds


@pytest.fixture
def world(tmp_path, monkeypatch):
    w = World(tmp_path)
    # The join reads the id a process carries; here "the process" is the fake's table.
    monkeypatch.setattr(mandate, "mandate_id_of_pid", lambda pid, **kw: w._env.get(pid))
    monkeypatch.setattr(mandate.join, "__kwdefaults__",
                        {**mandate.join.__kwdefaults__, "env_reader": lambda pid: w._env.get(pid)})
    return w


# -- finding ---------------------------------------------------------------------------


def test_a_live_desk_is_returned_and_nothing_is_started(world):
    pid = world.add_agent(kind="desk", label="beta-desk", seat="beta#0000dddd",
                          goal="Answer requests")
    found = world.resolver().resolve("beta", requested_by="alpha#aaaaaaaa")
    assert found.seat == "beta#0000dddd" and found.pid == pid
    assert found.started is False and found.label == "beta-desk"
    assert world.starts == []


def test_working_sessions_of_the_project_are_never_returned(world):
    world.add_agent(kind="work", label="beta-1200", seat="beta#0000aaaa")
    world.add_agent(kind=None, label="beta-hand", population="foreign", seat="beta#0000bbbb")
    found = world.resolver().resolve("beta", requested_by="alpha#aaaaaaaa")
    # A desk was started; neither existing session was handed the request.
    assert found.started is True
    assert found.seat not in ("beta#0000aaaa", "beta#0000bbbb")
    assert len(world.starts) == 1


def test_a_desk_of_another_project_is_not_this_project_s_desk(world):
    world.add_agent(kind="desk", project="gamma", label="gamma-desk", seat="gamma#0000dddd")
    found = world.resolver().resolve("beta", requested_by=None)
    assert found.started is True and found.seat != "gamma#0000dddd"


def test_an_agent_the_framework_does_not_hold_cannot_be_the_desk(world):
    pid = world.add_agent(kind="desk", label="beta-desk", population="orphaned", seat="beta#0000dddd")
    found = world.resolver().resolve("beta", requested_by=None)
    assert found.pid != pid and found.started is True


def test_an_ended_desk_mandate_is_not_a_desk(world):
    pid = world.add_agent(kind="desk", label="beta-desk", seat="beta#0000dddd")
    world.mandates.end(world._env[pid], "desk-quiet")
    world._env.pop(pid)  # the process is gone with its environment
    world.agents.clear()
    assert world.resolver().resolve("beta", requested_by=None).started is True


# -- starting --------------------------------------------------------------------------


def test_no_desk_live_starts_one_with_a_desk_mandate(world):
    found = world.resolver().resolve("beta", requested_by="alpha#aaaaaaaa")
    call = world.starts[0]
    assert call["label"] == "beta-desk" and call["cwd"] == ROOT
    assert call["mandate_kind"] == "desk" and call["requested_by"] == "alpha#aaaaaaaa"
    record = world.mandates.get(call["mandate_id"])
    assert record["kind"] == "desk" and record["project"] == "beta"
    assert record["requested_by"] == "alpha#aaaaaaaa"
    assert record["label"] == "beta-desk" and record["unit"] == "set-agent-beta-desk.scope"
    assert found.started is True and found.mandate_id == record["id"]


def test_the_desk_is_returned_only_once_it_has_a_seat(world):
    world.seat_after_polls = 3
    found = world.resolver().resolve("beta", requested_by=None)
    assert found.seat and world.sleeps >= 1


def test_a_desk_that_never_gets_a_seat_fails_as_not_ready(world):
    world.seat_after_polls = -1  # never
    with pytest.raises(DeskRefused) as err:
        world.resolver().resolve("beta", requested_by=None)
    assert err.value.reason == "desk-not-ready"
    assert world.now >= 60.0


def test_two_requests_at_once_lead_to_one_desk(world):
    """The second start is refused by the label invariant and resolves to the first desk."""
    first = world.resolver().resolve("beta", requested_by="alpha#aaaaaaaa")

    # The second resolver looked before the first desk was visible, then tried to start.
    seen = {"calls": 0}
    real = world.live_agents

    def blind_once():
        seen["calls"] += 1
        return [] if seen["calls"] == 1 else real()

    world.start_error = LabelHeld()
    second = world.resolver(live_agents=blind_once).resolve("beta", requested_by="gamma#cccccccc")
    assert second.seat == first.seat and second.started is False
    desks = [r for r in world.mandates.all().values() if r["kind"] == "desk"]
    assert len(desks) == 1, "the losing start left a second desk mandate behind"


def test_a_refused_start_leaves_no_mandate_behind(world):
    world.start_error = StartFailed("owner-unavailable", "the owner is down")
    with pytest.raises(DeskRefused) as err:
        world.resolver().resolve("beta", requested_by=None)
    assert err.value.reason == "owner-unavailable"
    assert world.mandates.all() == {}


def test_b358_start_failure_after_send_keeps_mandate_for_hourly_cap(world):
    """B-358: once the start line reached the owner, the owner finishes starting even
    if the client disconnects or cannot parse the reply, so the mandate stays recorded
    and counts toward the hourly cap."""
    world.start_error = StartFailed("owner-unavailable", "connection dropped after send", maybe_started=True)
    with pytest.raises(DeskRefused) as err:
        world.resolver().resolve("beta", requested_by="alpha#aaaaaaaa")
    assert err.value.reason == "owner-unavailable"
    desks = [r for r in world.mandates.all().values() if r["kind"] == "desk"]
    assert len(desks) == 1
    assert world.resolver()._recent_desk_starts() == 1


def test_b358_owner_client_sent_flag_distinguishes_pre_and_post_send_failures(monkeypatch):
    """B-358: failed connect, pre-flight health drop, and explicit refusal report sent=False;
    post-connect disconnect and unparseable reply report sent=True."""
    from set_orch.fleet.owner_client import OwnerClient, OwnerClientError, OwnerUnavailable

    class FakeSock:
        def __init__(self, reply=b"", send_exc=None):
            self.reply = reply
            self.send_exc = send_exc
            self.closed = False

        def sendall(self, data):
            if self.send_exc:
                raise self.send_exc

        def recv(self, n):
            out, self.reply = self.reply, b""
            return out

        def close(self):
            self.closed = True

    # 1. Failed connect -> sent=False
    c = OwnerClient("/nonexistent/socket/b358.sock")
    with pytest.raises(OwnerUnavailable) as err:
        c.request("start", {"label": "x"})
    assert err.value.sent is False

    # 2. EOF after send -> sent=True
    monkeypatch.setattr(c, "_connect", lambda: FakeSock(reply=b""))
    with pytest.raises(OwnerUnavailable) as err:
        c.request("start", {"label": "x"})
    assert err.value.sent is True

    # 3. Unparseable reply (invalid JSON or non-object JSON) -> kind="unparseable-response", sent=True
    for bad in (b"not-json\n", b"[1, 2]\n"):
        monkeypatch.setattr(c, "_connect", lambda b=bad: FakeSock(reply=b))
        with pytest.raises(OwnerClientError) as err:
            c.request("start", {"label": "x"})
        assert err.value.kind == "unparseable-response" and err.value.sent is True

    # 4. Explicit refusal -> sent=False
    monkeypatch.setattr(c, "_connect", lambda: FakeSock(reply=b'{"id":"1","ok":false,"error":"held"}\n'))
    with pytest.raises(OwnerClientError) as err:
        c.request("start", {"label": "x"})
    assert err.value.sent is False

    # 5. Pre-flight health drop in start() -> sent=False (start itself was never sent)
    monkeypatch.setattr(c, "_connect", lambda: FakeSock(reply=b""))
    with pytest.raises(OwnerUnavailable) as err:
        c.start(label="beta-desk", cwd="/tmp", provider="anthropic")
    assert err.value.sent is False


# -- refusals, all before any start ----------------------------------------------------


@pytest.mark.parametrize("setup,reason", [
    (lambda w: w.projects.clear(), "unknown-project"),
    (lambda w: w.projects[0].update(archived=True), "archived"),
    (lambda w: setattr(w, "location_ok", False), "start-location"),
    (lambda w: setattr(w, "enrolled", False), "not-on-bus"),
    (lambda w: setattr(w, "enrolled", None), "unmeasured"),
    (lambda w: setattr(w, "trusted", False), "not-trusted"),
    (lambda w: setattr(w, "trusted", None), "unmeasured"),
    (lambda w: setattr(w, "inventory_readable", False), "unmeasured"),
])
def test_a_request_that_cannot_have_a_desk_is_refused_and_nothing_is_started(world, setup, reason):
    setup(world)
    with pytest.raises(DeskRefused) as err:
        world.resolver().resolve("beta", requested_by="alpha#aaaaaaaa")
    assert err.value.reason == reason
    assert reason in desk_mod.REFUSALS
    assert world.starts == [] and world.mandates.all() == {}


# -- the owner's brake: automatic desk starts off ---------------------------------------


@pytest.mark.parametrize("value", ["off", "OFF", "false", "0", "no"])
def test_with_autostart_off_no_desk_is_started_and_the_refusal_says_why(world, monkeypatch, value):
    """Measured 2026-12-07: 14 desks started in four minutes for requests 13 to 18 hours old."""
    monkeypatch.setenv(desk_mod.local_config.env_key(desk_mod.CONFIG_AUTOSTART), value)
    with pytest.raises(DeskRefused) as err:
        world.resolver().resolve("beta", requested_by="alpha#aaaaaaaa")
    assert err.value.reason == "autostart-off" and err.value.reason in desk_mod.REFUSALS
    assert "fleet_desk_autostart" in err.value.detail and "owner" in err.value.detail
    assert world.starts == [] and world.mandates.all() == {}


def test_with_autostart_off_a_live_desk_is_still_found(world, monkeypatch):
    monkeypatch.setenv(desk_mod.local_config.env_key(desk_mod.CONFIG_AUTOSTART), "off")
    world.add_agent(kind="desk", label="beta-desk", seat="beta#0000dddd", goal="Answer requests")
    found = world.resolver().resolve("beta", requested_by="alpha#aaaaaaaa")
    assert found.seat == "beta#0000dddd" and found.started is False and world.starts == []


@pytest.mark.parametrize("value", [None, "on", "true", ""])
def test_autostart_is_on_unless_it_is_switched_off(monkeypatch, value):
    key = desk_mod.local_config.env_key(desk_mod.CONFIG_AUTOSTART)
    monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(desk_mod.local_config, "get", lambda k: value)
    assert desk_mod.autostart_enabled() is True


# -- the bounded mode (fleet-desk-autostart-bounds) --------------------------------------


def _bounded(monkeypatch, cap=None):
    monkeypatch.setenv(desk_mod.local_config.env_key(desk_mod.CONFIG_AUTOSTART), "bounded")
    if cap is not None:
        monkeypatch.setenv(desk_mod.local_config.env_key(desk_mod.CONFIG_AUTOSTART_MAX), str(cap))


def _started_desks(world, n):
    for i in range(n):
        world.mandates.create(kind="desk", goal="Answer requests", project=f"p{i}", cwd=ROOT,
                              label=f"p{i}-desk", source="start")


@pytest.mark.parametrize("value, mode", [(None, "bounded"), ("", "bounded"), ("bounded", "bounded"),
                                          ("onn", "bounded"), ("on", "on"), ("TRUE", "on"), ("off", "off"), ("0", "off")])
def test_the_mode_is_bounded_unless_a_known_word_says_otherwise(monkeypatch, value, mode):
    monkeypatch.delenv(desk_mod.local_config.env_key(desk_mod.CONFIG_AUTOSTART), raising=False)
    monkeypatch.setattr(desk_mod.local_config, "get", lambda k: value)
    monkeypatch.setattr(desk_mod.local_config, "machine_file_state", lambda: "ok")
    assert desk_mod.autostart_mode() == mode
    assert desk_mod.takeover_may_start() is (mode == "on")
    assert desk_mod.autostart_enabled() is (mode != "off")


@pytest.mark.parametrize("state, mode, cap", [("unreadable", "off", 0), ("absent", "bounded", 3), ("ok", "bounded", 3)])
def test_a_damaged_config_file_means_off_and_a_missing_one_means_the_default(monkeypatch, state, mode, cap):
    """B-357: an unreadable file read as "unset", so an `off` written in it became `bounded`."""
    for key in (desk_mod.CONFIG_AUTOSTART, desk_mod.CONFIG_AUTOSTART_MAX):
        monkeypatch.delenv(desk_mod.local_config.env_key(key), raising=False)
    monkeypatch.setattr(desk_mod.local_config, "get", lambda k: None)
    monkeypatch.setattr(desk_mod.local_config, "machine_file_state", lambda: state)
    assert desk_mod.autostart_mode() == mode
    assert desk_mod.autostart_max_per_hour() == cap
    assert desk_mod.takeover_may_start() is False


def test_a_value_that_was_read_outranks_a_damaged_file(monkeypatch):
    """The environment is read before the file: a mode that WAS read is not overruled by the file's state."""
    monkeypatch.setattr(desk_mod.local_config, "machine_file_state", lambda: "unreadable")
    monkeypatch.setenv(desk_mod.local_config.env_key(desk_mod.CONFIG_AUTOSTART), "bounded")
    monkeypatch.setenv(desk_mod.local_config.env_key(desk_mod.CONFIG_AUTOSTART_MAX), "2")
    assert desk_mod.autostart_mode() == "bounded" and desk_mod.autostart_max_per_hour() == 2


def test_with_a_damaged_config_file_no_desk_starts_and_the_refusal_names_the_file(world, monkeypatch):
    for key in (desk_mod.CONFIG_AUTOSTART, desk_mod.CONFIG_AUTOSTART_MAX):
        monkeypatch.delenv(desk_mod.local_config.env_key(key), raising=False)
    monkeypatch.setattr(desk_mod.local_config, "machine_file_state", lambda: "unreadable")
    monkeypatch.setattr(desk_mod.local_config, "_read_value", lambda path, key: None)
    with pytest.raises(DeskRefused) as err:
        world.resolver().resolve("beta", requested_by="alpha#aaaaaaaa")
    assert err.value.reason == "autostart-off"
    assert "config.json" in err.value.detail and "cannot be read" in err.value.detail
    assert world.starts == [] and world.mandates.all() == {}


def test_bounded_a_request_made_now_starts_a_desk_below_the_cap(world, monkeypatch):
    _bounded(monkeypatch)
    _started_desks(world, 2)
    found = world.resolver().resolve("beta", requested_by="alpha#aaaaaaaa")
    assert found.started is True and len(world.starts) == 1


def test_bounded_at_the_cap_nothing_starts_and_the_refusal_says_what_to_do(world, monkeypatch):
    """Measured 2026-12-07: one notice sent to many projects woke dozens of agents (the owner's count)."""
    _bounded(monkeypatch)
    _started_desks(world, 3)
    with pytest.raises(DeskRefused) as err:
        world.resolver().resolve("beta", requested_by="alpha#aaaaaaaa")
    assert err.value.reason == "autostart-cap" and err.value.reason in desk_mod.REFUSALS
    assert "--batch" in err.value.detail and "3" in err.value.detail
    assert world.starts == [] and len(world.mandates.all()) == 3


def test_bounded_starts_older_than_an_hour_do_not_count(world, monkeypatch):
    import time as _time
    _bounded(monkeypatch)
    _started_desks(world, 5)
    found = world.resolver(wall=lambda: _time.time() + 3601).resolve("beta", requested_by="alpha#aaaaaaaa")
    assert found.started is True


def test_bounded_work_agents_and_declared_mandates_do_not_count(world, monkeypatch):
    _bounded(monkeypatch)
    for i in range(5):
        world.mandates.create(kind="work", goal="do work", project=f"w{i}", cwd=ROOT, label=f"w{i}-1")
        # A desk the owner started by hand and declared: a desk, but not a start of the fleet's.
        world.mandates.create(kind="desk", goal="Answer requests", project=f"d{i}", cwd=ROOT,
                              label=f"d{i}-desk", source="declared")
    assert world.resolver().resolve("beta", requested_by="alpha#aaaaaaaa").started is True


def test_bounded_two_requests_at_once_cannot_both_pass_the_cap(world, monkeypatch):
    """Review finding 2026-12-07: the count and the record that makes a start countable shared no
    lock, and the slow prechecks ran between them, so requests sent at once all read the same count."""
    import threading
    _bounded(monkeypatch, cap=1)
    world.projects.append({"name": "gamma", "root": ROOT, "archived": False})
    both_counted = threading.Barrier(2, timeout=10)

    def enrolled(project):
        both_counted.wait()      # both requests are past the first count (0) before either records a start
        return True

    outcomes = {}

    def ask(project):
        try:
            found = world.resolver(enrolled=enrolled).resolve(project, requested_by="alpha#aaaaaaaa")
            outcomes[project] = "started" if found.started else "found"
        except DeskRefused as exc:
            outcomes[project] = exc.reason

    threads = [threading.Thread(target=ask, args=(name,)) for name in ("beta", "gamma")]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=20)
    assert sorted(outcomes.values()) == ["autostart-cap", "started"], outcomes
    assert len(world.starts) == 1


def test_bounded_the_cap_is_configurable_and_zero_starts_nothing(world, monkeypatch):
    _bounded(monkeypatch, cap=0)
    with pytest.raises(DeskRefused) as err:
        world.resolver().resolve("beta", requested_by="alpha#aaaaaaaa")
    assert err.value.reason == "autostart-cap" and world.starts == []


def test_bounded_a_live_desk_is_found_whatever_the_count(world, monkeypatch):
    _bounded(monkeypatch)
    _started_desks(world, 9)
    world.add_agent(kind="desk", label="beta-desk", seat="beta#0000dddd", goal="Answer requests")
    assert world.resolver().resolve("beta", requested_by="alpha#aaaaaaaa").started is False


def test_bounded_a_takeover_never_starts_a_desk_through_the_resolver(world, monkeypatch):
    _bounded(monkeypatch)
    with pytest.raises(DeskRefused) as err:
        world.resolver().resolve("beta", requested_by="alpha#aaaaaaaa", takeover={"engagement_id": "e-1"})
    assert err.value.reason == "autostart-off" and world.starts == []


def _exempt(monkeypatch, value):
    monkeypatch.setenv(desk_mod.local_config.env_key(desk_mod.CONFIG_AUTOSTART_EXEMPT), value)


def test_an_exempt_project_starts_past_the_cap(world, monkeypatch):
    _bounded(monkeypatch)
    _exempt(monkeypatch, "other, beta")
    _started_desks(world, 3)
    found = world.resolver().resolve("beta", requested_by="alpha#aaaaaaaa")
    assert found.started is True and len(world.starts) == 1


def test_exempt_starts_do_not_use_up_the_others_room(world, monkeypatch):
    _bounded(monkeypatch)
    _exempt(monkeypatch, "p0")
    _started_desks(world, 3)          # p0 is exempt, so two count
    found = world.resolver().resolve("beta", requested_by="alpha#aaaaaaaa")
    assert found.started is True


def test_an_exemption_of_another_project_lifts_nothing(world, monkeypatch):
    _bounded(monkeypatch)
    _exempt(monkeypatch, "bet,beta-two")
    _started_desks(world, 3)
    with pytest.raises(DeskRefused) as err:
        world.resolver().resolve("beta", requested_by="alpha#aaaaaaaa")
    assert err.value.reason == "autostart-cap" and world.starts == []


def test_off_still_stops_an_exempt_project(world, monkeypatch):
    monkeypatch.setenv(desk_mod.local_config.env_key(desk_mod.CONFIG_AUTOSTART), "off")
    _exempt(monkeypatch, "beta")
    with pytest.raises(DeskRefused) as err:
        world.resolver().resolve("beta", requested_by="alpha#aaaaaaaa")
    assert err.value.reason == "autostart-off" and world.starts == []


@pytest.mark.parametrize("raw, names", [
    (None, set()), (True, set()), (3, set()), ({"beta": 1}, set()), ("", set()),
    (["beta", " gamma ", 4, ""], {"beta", "gamma"}), ("beta, gamma", {"beta", "gamma"}),
    ('["beta", "gamma"]', {"beta", "gamma"}), ('["beta", ', set()),
])
def test_the_exempt_list_reads_a_list_or_a_string_and_nothing_else(monkeypatch, raw, names):
    monkeypatch.setattr(desk_mod.local_config, "get", lambda key, *a, **kw: raw)
    assert desk_mod.autostart_exempt() == names


def test_on_is_unbounded(world, monkeypatch):
    monkeypatch.setenv(desk_mod.local_config.env_key(desk_mod.CONFIG_AUTOSTART), "on")
    _started_desks(world, 9)
    assert world.resolver().resolve("beta", requested_by="alpha#aaaaaaaa",
                                    takeover={"engagement_id": "e-1"}).started is True


def test_a_live_desk_is_used_even_if_the_prechecks_would_refuse_a_start(world):
    """Enrolment and trust gate a START. A desk that is already up and seated is the proof."""
    world.add_agent(kind="desk", label="beta-desk", seat="beta#0000dddd")
    world.enrolled = None
    world.trusted = None
    assert world.resolver().resolve("beta", requested_by=None).seat == "beta#0000dddd"


# -- the two outside measurements ------------------------------------------------------


def _doctor(payload, returncode=0):
    return lambda argv, **kw: SimpleNamespace(returncode=returncode, stdout=json.dumps(payload))


def test_enrolment_is_read_from_the_bus_doctor_s_hooks():
    wired = {"projects": [{"project": "beta", "hooks": {"session-start": ["settings.json:portable"]},
                           "verdict": "warn"}]}
    bare = {"projects": [{"project": "beta", "hooks": {}, "verdict": "off"}]}
    other = {"projects": [{"project": "beta-tools", "hooks": {"session-start": ["x"]}}]}
    assert desk_mod.enrolled_on_bus("beta", runner=_doctor(wired)) is True   # a warn verdict is not "off"
    assert desk_mod.enrolled_on_bus("beta", runner=_doctor(bare)) is False
    assert desk_mod.enrolled_on_bus("beta", runner=_doctor(other)) is False  # a neighbour's hooks are not ours


def test_b368_stale_bus_doctor_path_falls_back_to_registered_tree_session_start_hook(tmp_path, monkeypatch, world):
    """B-368: when sac doctor's row for a project points to a missing path (e.g. deleted scratch
    copy) with empty hooks, enrolled_on_bus checks the project's registered tree before refusing,
    matching the verbatim portable `sac install` hook and wired end-to-end through DeskResolver."""
    portable_cmd = (
        'S="$(command -v sac || echo "$HOME/.local/bin/sac")"; '
        'if [ -x "$S" ]; then SET_AGENT_NAME=beta SET_AGENT_ROOM=set "$S" hook session-start; '
        'else echo missing; fi'
    )
    real_tree = tmp_path / "beta"
    (real_tree / ".claude").mkdir(parents=True)
    (real_tree / ".claude" / "settings.json").write_text(json.dumps({
        "hooks": {"SessionStart": [{"matcher": "", "hooks": [
            {"type": "command", "command": portable_cmd},
        ]}]},
    }))
    stale_row = {"projects": [{
        "project": "beta",
        "path": str(tmp_path / "deleted-scratch-copy"),
        "hooks": {"session-start": []},
        "verdict": "off",
    }]}
    assert desk_mod.enrolled_on_bus("beta", runner=_doctor(stale_row), root=str(real_tree)) is True

    # Malformed `"hooks"` (non-dict) must not crash.
    bad_tree = tmp_path / "beta-bad"
    (bad_tree / ".claude").mkdir(parents=True)
    (bad_tree / ".claude" / "settings.json").write_text(json.dumps({"hooks": ["not-a-dict"]}))
    assert desk_mod.enrolled_on_bus("beta", runner=_doctor(stale_row), root=str(bad_tree)) is False

    # If the registered tree itself has no session-start hook, still False.
    bare_tree = tmp_path / "beta-bare"
    (bare_tree / ".claude").mkdir(parents=True)
    (bare_tree / ".claude" / "settings.json").write_text(json.dumps({"hooks": {}}))
    assert desk_mod.enrolled_on_bus("beta", runner=_doctor(stale_row), root=str(bare_tree)) is False

    # If the doctor's path DOES exist (not stale), trust the doctor's empty hook list.
    live_bare = tmp_path / "live-bare"
    live_bare.mkdir()
    live_row = {"projects": [{
        "project": "beta",
        "path": str(live_bare),
        "hooks": {"session-start": []},
        "verdict": "off",
    }]}
    assert desk_mod.enrolled_on_bus("beta", runner=_doctor(live_row), root=str(real_tree)) is False

    # End-to-end through DeskResolver using the real enrolled_on_bus (proving root=root is passed).
    monkeypatch.setattr(desk_mod.subprocess, "run", _doctor(stale_row))
    world.projects = [{"name": "beta", "root": str(real_tree), "archived": False}]
    resolver = world.resolver(enrolled=desk_mod.enrolled_on_bus)
    desk = resolver.resolve("beta", requested_by="alpha")
    assert desk.project == "beta" and desk.started is True


def test_enrolment_is_unmeasured_when_the_doctor_cannot_answer():
    def missing(argv, **kw):
        raise FileNotFoundError("sac")

    def slow(argv, **kw):
        raise subprocess.TimeoutExpired(argv, 20)

    assert desk_mod.enrolled_on_bus("beta", runner=missing) is None
    assert desk_mod.enrolled_on_bus("beta", runner=slow) is None
    assert desk_mod.enrolled_on_bus("beta", runner=_doctor({}, returncode=1)) is None
    assert desk_mod.enrolled_on_bus("beta", runner=lambda a, **k: SimpleNamespace(returncode=0, stdout="not json")) is None


def test_trust_is_read_from_the_runtime_s_record(tmp_path):
    record = tmp_path / "claude.json"
    record.write_text(json.dumps({"projects": {
        "/x/beta": {"hasTrustDialogAccepted": True},
        "/x/gamma": {"hasTrustDialogAccepted": False},
    }}))
    assert desk_mod.trusted_by_runtime("/x/beta", record_path=str(record)) is True
    assert desk_mod.trusted_by_runtime("/x/gamma", record_path=str(record)) is False
    assert desk_mod.trusted_by_runtime("/x/never-opened", record_path=str(record)) is False
    assert desk_mod.trusted_by_runtime("/x/beta", record_path=str(tmp_path / "missing.json")) is None
    record.write_text("{ truncated")
    assert desk_mod.trusted_by_runtime("/x/beta", record_path=str(record)) is None


# -- the quiet sweep -------------------------------------------------------------------


QUIET = {"state": "quiet", "last_movement_seconds": 4000}


def test_a_desk_with_nothing_open_and_measured_quiet_is_stopped():
    assert desk_mod.sweep_decision(QUIET, live_engagements=0, quiet_after=1800) == ("stop", "desk-quiet")


def test_a_desk_with_an_open_engagement_is_kept():
    assert desk_mod.sweep_decision(QUIET, live_engagements=1, quiet_after=1800)[0] == "keep"


@pytest.mark.parametrize("row,engagements,why", [
    (QUIET, None, "engagements-unmeasured"),
    ({"state": None, "last_movement_seconds": 4000}, 0, "state-unmeasured"),
    ({"state": "unknown", "last_movement_seconds": 4000}, 0, "state-unmeasured"),
    ({"state": "quiet", "last_movement_seconds": None}, 0, "movement-unmeasured"),
    ({"state": "quiet"}, 0, "movement-unmeasured"),
    ({"state": "quiet", "last_movement_seconds": True}, 0, "movement-unmeasured"),
])
def test_anything_unmeasured_keeps_the_desk(row, engagements, why):
    assert desk_mod.sweep_decision(row, live_engagements=engagements, quiet_after=1800) == ("keep", why)


@pytest.mark.parametrize("extra,why", [
    ({"background_running": True}, "background-running"),
    ({"handover": "waiting_on"}, "declared-waiting"),
    ({"subagent_movement_seconds": 400.0}, "subagent-running"),
])
def test_a_quiet_desk_with_work_of_its_own_is_kept_and_counts_down_nothing(extra, why):
    """B-394: stopping it kills the background work with it."""
    row = {**QUIET, **extra}
    assert desk_mod.sweep_decision(row, live_engagements=0, quiet_after=300) == ("keep", why)
    assert desk_mod.close_forecast(row, live_engagements=0, quiet_after=300) is None


@pytest.mark.parametrize("extra", [
    {"background_running": False, "handover": "all_done"},
    {"subagent_movement_seconds": 3000.0},
    {"subagent_movement_seconds": None},
])
def test_a_finished_desk_is_still_stopped(extra):
    assert desk_mod.sweep_decision({**QUIET, **extra}, live_engagements=0, quiet_after=300)[0] == "stop"


@pytest.mark.parametrize("row", [
    {"state": "working", "last_movement_seconds": 4000},
    {"state": "asking", "last_movement_seconds": 4000},
    {"state": "quiet", "last_movement_seconds": 1800},
    {"state": "quiet", "last_movement_seconds": 10},
])
def test_a_busy_or_recently_moved_desk_is_kept(row):
    assert desk_mod.sweep_decision(row, live_engagements=0, quiet_after=1800)[0] == "keep"


# -- the close forecast (task 10.2, 10.5) ----------------------------------------------


def test_a_quiet_desk_with_nothing_open_carries_the_remaining_seconds():
    row = {"state": "quiet", "last_movement_seconds": 120}
    assert desk_mod.close_forecast(row, live_engagements=0, quiet_after=300) == {
        "closes_in_seconds": 180.0, "bound_seconds": 300.0}


def test_a_desk_with_an_open_engagement_carries_no_countdown():
    row = {"state": "quiet", "last_movement_seconds": 120}
    assert desk_mod.close_forecast(row, live_engagements=1, quiet_after=300) is None


def test_a_desk_past_the_bound_forecasts_zero_never_negative():
    row = {"state": "quiet", "last_movement_seconds": 4000}
    assert desk_mod.close_forecast(row, live_engagements=0, quiet_after=300)["closes_in_seconds"] == 0.0


ROWS = [
    {"state": "quiet", "last_movement_seconds": 4000},
    {"state": "quiet", "last_movement_seconds": 10},
    {"state": "quiet", "last_movement_seconds": 1800},
    {"state": "working", "last_movement_seconds": 4000},
    {"state": "asking", "last_movement_seconds": 4000},
    {"state": None, "last_movement_seconds": 4000},
    {"state": "unknown", "last_movement_seconds": 4000},
    {"state": "quiet", "last_movement_seconds": None},
    {"state": "quiet"},
    {"state": "quiet", "last_movement_seconds": True},
]


@pytest.mark.parametrize("row", ROWS)
@pytest.mark.parametrize("engagements", [None, 0, 1])
def test_the_forecast_agrees_with_the_sweep(row, engagements):
    """A forecast exists exactly when the sweep is kept by nothing but time — and reaches
    zero exactly when the sweep stops."""
    decision, why = desk_mod.sweep_decision(row, live_engagements=engagements, quiet_after=1800)
    forecast = desk_mod.close_forecast(row, live_engagements=engagements, quiet_after=1800)
    if decision == "stop":
        assert forecast is not None and forecast["closes_in_seconds"] == 0.0
    elif why == "recent-movement":
        assert forecast is not None
    else:
        assert forecast is None, why


def test_the_default_bound_is_five_minutes(monkeypatch):
    monkeypatch.setattr(desk_mod.local_config, "get", lambda key: None)
    assert desk_mod.quiet_seconds() == 300.0


def test_b393_cleared_desk_resolves_to_live_seat_under_earlier_mandate_session(tmp_path):
    """B-393: a desk that went through `/clear` has a new `session_id` while its bus seat is
    still keyed by an earlier id in the mandate's `session_ids`. The fleet payload resolves that
    seat, so `DeskResolver` delivers to the live desk without timing out `desk-not-ready`."""
    from set_orch.api import fleet as fleet_api
    from set_orch.fleet import discovery, instruct, state as state_mod

    proj = tmp_path / "beta"
    proj.mkdir()
    store = mandate.MandateStore(str(tmp_path / "mandates.json"))
    rec = store.create(
        kind="desk", goal="Answer requests", project="beta", cwd=str(proj),
        label="beta-desk", requested_by="alpha#1111", source="start",
        unit="set-agent-beta-desk.scope", session_id="s-before-clear",
    )
    store.observe_session(rec["id"], "s-after-clear")

    agent = discovery.Agent(
        pid=4242, cwd=str(proj), project_root=str(proj), project_name="beta",
        session_id="s-after-clear", kind="interactive", harness="claude",
        sources=["process", "session-record"],
    )
    agent_state = state_mod.AgentState(state="quiet", last_movement_age=5.0)
    owned = {4242: {"label": "beta-desk", "unit": "set-agent-beta-desk.scope"}}
    live_seat = instruct.Seat(
        seat="beta#before01", agent="beta", session="s-before-clear",
        liveness="live", focus_text="answering",
    )
    row = fleet_api._agent_payload(
        agent, agent_state, owned=owned, seats={"s-before-clear": live_seat},
        mandates=store.all(),
    )
    assert row["seat"] == "beta#before01"
    assert row["instructable"] is True
    assert row["declared"]["focus"] == "answering"

    started_calls = []
    resolver = desk_mod.DeskResolver(
        mandates=store,
        live_agents=lambda: [row],
        projects=lambda: [{"name": "beta", "root": str(proj), "archived": False}],
        start=lambda **kw: started_calls.append(kw) or {},
        start_location_ok=lambda _r: True,
        enrolled=lambda _p: True,
        trusted=lambda _r: True,
        ready_timeout=5.0,
    )
    found = resolver.resolve("beta", requested_by="alpha#1111")
    assert found.seat == "beta#before01"
    assert found.started is False
    assert started_calls == []


def test_b393_instruct_route_resolves_cleared_session_via_mandate(tmp_path, monkeypatch):
    """B-393: POST /api/fleet/agents/{pid}/instruct must also resolve a cleared session's seat
    from its mandate's `session_ids`, matching what the listing reports."""
    from set_orch.api import fleet as fleet_api
    from set_orch.fleet import discovery, instruct, state as state_mod

    proj = tmp_path / "beta"
    proj.mkdir()
    store = mandate.MandateStore(str(tmp_path / "mandates.json"))
    rec = store.create(
        kind="desk", goal="Answer requests", project="beta", cwd=str(proj),
        label="beta-desk", requested_by="alpha#1111", source="start",
        unit="set-agent-beta-desk.scope", session_id="s-before",
    )
    store.observe_session(rec["id"], "s-after")

    agent = discovery.Agent(
        pid=4242, cwd=str(proj), project_root=str(proj), project_name="beta",
        session_id="s-after", kind="interactive", harness="claude",
        sources=["process", "session-record"],
    )
    live_seat = instruct.Seat(seat="beta#before01", agent="beta", session="s-before", liveness="live")
    sent_to = []

    monkeypatch.setattr(fleet_api, "discover_agent", lambda pid: agent if pid == 4242 else None)
    monkeypatch.setattr(fleet_api.fleet_instruct, "read_seats", lambda: {"s-before": live_seat})
    monkeypatch.setattr(fleet_api, "_mandates_for_listing", lambda: store.all())
    monkeypatch.setattr(fleet_api, "_owned_by_pid", lambda: {4242: {"unit": "set-agent-beta-desk.scope"}})
    monkeypatch.setattr(fleet_api, "read_state", lambda *_a, **_kw: state_mod.AgentState(state="quiet"))
    monkeypatch.setattr(fleet_api.fleet_instruct, "live_waiters", lambda: {})

    def fake_send(seat, text, *, kind, state, waiters):
        sent_to.append((seat.seat, text))
        return instruct.DeliveryReport(
            seat=seat.seat, accepted=True, outcome=instruct.SITS_UNREAD,
            waiters=0,
        )

    monkeypatch.setattr(fleet_api.fleet_instruct, "send_instruction", fake_send)

    res = fleet_api.fleet_instruct_agent(4242, fleet_api.InstructBody(text="ping", kind="FACT"))
    assert sent_to == [("beta#before01", "ping")]
    assert res["seat"] == "beta#before01"
