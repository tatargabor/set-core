"""The fleet routes — ordering, and what starting an agent refuses (tasks 5.8, 6.1).

**This file exists because its own absence was a defect.** `api/fleet.py`'s
docstring stated that "the unit test `test_fleet_api.py` fails if that ordering
is lost" while no such file existed — a guard asserted in prose and held by
nothing. The claim is now true.

The ordering it guards (finding CB-16) is not cosmetic: the dashboard serves 53
`/api/{project}/...` routes, FastAPI resolves in registration order, and a
wildcard registered first answers `/api/fleet/agents` as a project named
"fleet" — a 200 with the wrong body, which is worse than a 404.
"""

from __future__ import annotations

import json
import os

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from set_orch.api import fleet as fleet_api
from set_orch.api.fleet import StartAgentBody
from set_orch.fleet.owner_client import OwnerClientError, OwnerUnavailable


# --------------------------------------------------------------------------- #
# route ordering — CB-16
# --------------------------------------------------------------------------- #

def test_every_fleet_route_is_registered_before_the_project_wildcards():
    from set_orch.api import router

    paths = [(i, r.path) for i, r in enumerate(router.routes)]
    fleet = [i for i, p in paths if p.startswith("/api/fleet")]
    # NOT merely `"{project" in p` — 2026-08-21, when `/api/fleet/roster/{project}`
    # was added and this test failed on it. A fleet route that happens to take a
    # project NAME is not a project wildcard; the thing being guarded against is
    # the `/api/{project}/...` family, which would answer `/api/fleet/...` as a
    # project called "fleet". A substring test cannot tell those apart, and it
    # failed in the direction that reports a collision where there is none —
    # which invites moving a route to fix nothing.
    wildcards = [i for i, p in paths if "{project" in p and not p.startswith("/api/fleet")]

    assert fleet, "the fleet router is not mounted at all"
    assert wildcards, "no project wildcard found — this test would pass vacuously"
    assert max(fleet) < min(wildcards), (
        "a project wildcard is registered ahead of a fleet route; "
        "/api/fleet/... would be answered as a project named 'fleet'"
    )


def test_the_start_and_stop_routes_are_reachable_and_distinct():
    """A POST and a GET on the same path are one route in prose and two here.

    `methods` is read defensively because a WebSocket route has none — an earlier
    version of this test read it unconditionally and broke the moment the
    terminal stream was added, which is the whole-surface enumeration finding a
    shape it did not expect rather than a defect in the route.
    """
    from set_orch.api.fleet import router

    surface = {
        (tuple(sorted(getattr(r, "methods", None) or ["WEBSOCKET"])), r.path)
        for r in router.routes
    }
    assert (("POST",), "/api/fleet/agents") in surface
    assert (("GET",), "/api/fleet/agents") in surface
    assert (("POST",), "/api/fleet/agents/{label}/stop") in surface
    assert (("GET",), "/api/fleet/owner") in surface
    assert (("GET",), "/api/fleet/layout") in surface
    assert (("PUT",), "/api/fleet/layout") in surface
    assert (("WEBSOCKET",), "/ws/fleet/agents/{label}/terminal") in surface


def test_the_terminal_route_is_registered_before_the_project_ws_wildcard():
    """The same hazard as CB-16, one path family over: `server.py` includes the
    api router before the ws router, and `/ws/{project}/stream` would otherwise
    be a candidate for anything under `/ws/`. The shapes differ in depth today,
    so this is a guard against a future wildcard rather than a live bug — and it
    says so, because a test whose reason is not written down gets deleted as
    redundant.
    """
    from set_orch.server import create_app

    paths = [getattr(r, "path", "") for r in create_app().routes]
    terminal = [i for i, p in enumerate(paths) if p == "/ws/fleet/agents/{label}/terminal"]
    wildcards = [i for i, p in enumerate(paths) if p.startswith("/ws/") and "{project" in p]
    assert terminal, "the terminal route is not mounted on the app at all"
    assert wildcards, "no /ws wildcard found — this test would pass vacuously"
    assert max(terminal) < min(wildcards)


# --------------------------------------------------------------------------- #
# starting — what it refuses, and with which status
# --------------------------------------------------------------------------- #

def test_a_directory_that_does_not_exist_is_refused_before_the_owner_is_asked(monkeypatch):
    monkeypatch.setattr(
        fleet_api, "OwnerClient",
        lambda *a, **k: pytest.fail("the owner must not be asked about a bad path"),
    )
    with pytest.raises(HTTPException) as excinfo:
        fleet_api.fleet_start_agent(StartAgentBody(label="x", cwd="/no/such/place"))
    assert excinfo.value.status_code == 400


def test_a_real_directory_outside_every_known_project_is_still_refused(monkeypatch, tmp_path):
    """Not choosing here chooses the permissive option: an endpoint that takes
    any existing directory starts an agent anywhere on the machine, and nothing
    on the screen ever offers that.
    """
    monkeypatch.setattr(fleet_api, "_known_roots", lambda: set())
    monkeypatch.setattr(
        fleet_api, "OwnerClient",
        lambda *a, **k: pytest.fail("the owner must not be asked about an unknown root"),
    )
    with pytest.raises(HTTPException) as excinfo:
        fleet_api.fleet_start_agent(StartAgentBody(label="x", cwd=str(tmp_path)))
    assert excinfo.value.status_code == 400
    assert "not a project this screen knows" in excinfo.value.detail


def test_an_absent_owner_is_503_and_never_a_local_fallback(monkeypatch, tmp_path):
    """The 503 is the correct answer, not a degraded one. Starting the agent
    here instead would put it in the dashboard's control group, which is the
    defect (CB-1) the owner service exists to remove.
    """
    monkeypatch.setattr(fleet_api, "_known_roots", lambda: {os.path.realpath(str(tmp_path))})

    class _Down:
        def start(self, **kwargs):
            raise OwnerUnavailable("the agent owner is not running")

    monkeypatch.setattr(fleet_api, "OwnerClient", lambda *a, **k: _Down())
    with pytest.raises(HTTPException) as excinfo:
        fleet_api.fleet_start_agent(StartAgentBody(label="x", cwd=str(tmp_path)))
    assert excinfo.value.status_code == 503


def test_an_owner_that_refuses_is_409_not_503(monkeypatch, tmp_path):
    """"Already owned" and "not there" need different answers: one is the
    caller's problem to fix by choosing another label, the other is an operator's
    to fix by starting a service. Collapsing them sends the reader to the wrong
    remedy.
    """
    monkeypatch.setattr(fleet_api, "_known_roots", lambda: {os.path.realpath(str(tmp_path))})

    class _Refusing:
        def has_feature(self, name):
            return name == "harness-selection"      # see B-463: the harness is read from the machine

        def start(self, **kwargs):
            raise OwnerClientError("x is already owned here")

    monkeypatch.setattr(fleet_api, "OwnerClient", lambda *a, **k: _Refusing())
    with pytest.raises(HTTPException) as excinfo:
        fleet_api.fleet_start_agent(StartAgentBody(label="x", cwd=str(tmp_path)))
    assert excinfo.value.status_code == 409


def test_the_body_does_not_accept_a_command_to_run():
    """The socket takes an `argv`; this endpoint does not. An HTTP route that
    runs an arbitrary command list is a different thing from a button that
    starts an agent, and only the second one was asked for. Task 5.10 adds the
    engine's entry point as its own, separately-labelled act.
    """
    assert "argv" not in StartAgentBody.model_fields

    # ⚠ TIGHTENED 2026-08-29 (task 7.1). This used to assert that the extra was
    # silently DROPPED — `body = StartAgentBody(..., argv=[...])` succeeding and
    # `not hasattr(body, "argv")`. That is pydantic's default, and it is the
    # wrong guarantee: the caller got a 200 and an agent that ran without the
    # argv it sent, which reads exactly like the argv was honoured. The refusal
    # is now explicit and names the field.
    with pytest.raises(ValidationError) as exc:
        StartAgentBody(label="x", cwd="/tmp", argv=["rm", "-rf", "/"])  # type: ignore[call-arg]
    assert "argv" in str(exc.value)


# --------------------------------------------------------------------------- #
# the owner-availability route
# --------------------------------------------------------------------------- #

def test_an_unavailable_owner_answers_200_with_the_reason_not_an_error(monkeypatch):
    """The screen asks this to decide whether to OFFER a start. An error status
    here would make "cannot start" indistinguishable from "could not ask", and
    the screen would render a dead button in both cases.
    """
    class _Down:
        def health(self):
            raise OwnerUnavailable("not running; start it with systemctl --user start ...")

    monkeypatch.setattr(fleet_api, "OwnerClient", lambda *a, **k: _Down())
    answer = fleet_api.fleet_owner()
    assert answer["available"] is False
    assert "systemctl" in answer["reason"]


def test_an_available_owner_reports_how_many_agents_a_restart_would_end(monkeypatch):
    class _Up:
        def health(self):
            return {"ok": True, "pid": 42, "held": 3, "uptime_seconds": 9.0, "socket": "/s"}

    monkeypatch.setattr(fleet_api, "OwnerClient", lambda *a, **k: _Up())
    answer = fleet_api.fleet_owner()
    assert answer["available"] is True
    assert answer["held"] == 3


def test_stopping_something_that_is_not_running_is_404_not_a_reported_stop(monkeypatch):
    """Measured 2026-08-18 through the live route: it answered `{"gone": true}`
    with a 200 for a label that had never existed. A success for a no-op is the
    false-value class — the screen would confirm an agent was stopped when there
    had never been one.
    """
    class _Nothing:
        def stop(self, label):
            return {"label": label, "unit": "x", "found": False, "gone": True, "population": None}

    monkeypatch.setattr(fleet_api, "OwnerClient", lambda *a, **k: _Nothing())
    with pytest.raises(HTTPException) as excinfo:
        fleet_api.fleet_stop_agent("never-existed")
    assert excinfo.value.status_code == 404


def test_stopping_an_orphan_succeeds_and_the_answer_says_it_was_one(monkeypatch):
    class _Orphan:
        def stop(self, label):
            return {"label": label, "unit": "u", "found": True, "gone": True, "population": "foreign"}

    monkeypatch.setattr(fleet_api, "OwnerClient", lambda *a, **k: _Orphan())
    answer = fleet_api.fleet_stop_agent("stray")
    assert answer["gone"] is True
    assert answer["population"] == "foreign", "the surface must be able to say which act it performed"


# --------------------------------------------------------------------------- #
# reading one agent must not read the fleet — task 6.2
# --------------------------------------------------------------------------- #

def test_opening_one_log_does_not_enumerate_the_whole_fleet(monkeypatch):
    """Holds the pattern that was WRONG. This route used to call
    `discover_agents()` to find one pid, and `discover_agents` asks git for the
    project root and the branch of EVERY agent — two subprocesses each, ~44 on
    the machine this was measured on — while the surface polls an open log every
    5 seconds. Measured 2026-08-19: **202 ms for the fleet against 3.5 ms for one
    agent**.

    The cost is invisible from the outside: the endpoint answers correctly either
    way, so nothing fails and nothing looks slow until there are enough agents.
    A comment would not survive a refactor; this does.
    """
    class _Agent:
        pid, name, project_name, binding_confirmed = 4242, "a", "p", True
        session_log = record = None

    monkeypatch.setattr(
        fleet_api, "discover_agents",
        lambda *a, **k: pytest.fail("the per-agent route must not enumerate the fleet"),
    )
    monkeypatch.setattr(fleet_api, "discover_agent", lambda pid, **k: _Agent())
    monkeypatch.setattr(fleet_api, "read_conversation", lambda log, **k: {"turns": []})

    answer = fleet_api.fleet_agent_log(4242, limit=10)
    assert answer["pid"] == 4242


def test_the_state_route_also_stays_off_the_fleet_path(monkeypatch):
    class _Agent:
        pid, name, session_id, binding_confirmed, sources = 7, "a", "s", True, ["process"]
        sources_missing = ["session-record", "registry"]
        session_log = record = None

    monkeypatch.setattr(
        fleet_api, "discover_agents",
        lambda *a, **k: pytest.fail("the per-agent route must not enumerate the fleet"),
    )
    monkeypatch.setattr(fleet_api, "discover_agent", lambda pid, **k: _Agent())
    answer = fleet_api.fleet_agent_state(7)
    assert answer["pid"] == 7
    # `unknown` here is honest: no session log is bound, and the reason says so.
    assert answer["state"] == "unknown"
    assert answer["unknown_reason"]


def test_a_pid_that_is_not_an_agent_is_404_rather_than_someone_elses_log(monkeypatch):
    """A pid is reused. Answering with whatever log a stale pid maps to would
    serve one session's conversation under another's name.
    """
    monkeypatch.setattr(fleet_api, "discover_agent", lambda pid, **k: None)
    for route in (fleet_api.fleet_agent_state, lambda p: fleet_api.fleet_agent_log(p, limit=5)):
        with pytest.raises(HTTPException) as excinfo:
            route(999999)
        assert excinfo.value.status_code == 404


# --------------------------------------------------------------------------- #
# population is a carried fact — task 5.1
# --------------------------------------------------------------------------- #

class _Agent:
    def __init__(self, pid):
        self.pid = pid
        self.name = self.project_name = self.project_root = self.cwd = "x"
        self.branch = self.session_id = None
        # Added when the instruct route needed it. `_Agent` is a hand-written
        # stand-in for a dataclass — the drift the comment on `_State` warns
        # about, one class up — and this field was simply missing.
        self.session_log = None
        self.binding_confirmed = True
        self.sources = ["process"]
        self.sources_missing = ["session-record", "registry"]
        self.kind = "interactive"
        self.record = None


# The REAL dataclass, not a hand-written stand-in.
#
# It used to be a class listing the fields by hand, which is a second copy of
# `AgentState` — and it drifted the moment the dataclass gained a field: four
# tests failed with `AttributeError` on a product that was correct. A stand-in
# that must be maintained in step with the thing it stands in for is a
# maintenance burden pretending to be a test fixture.
def _State(**over):
    from set_orch.fleet.state import AgentState
    return AgentState(state="quiet", last_movement_age=1.0, **over)


def test_an_agent_the_owner_holds_is_started_here_and_names_its_terminal():
    payload = fleet_api._agent_payload(_Agent(7), _State(), {7: {"label": "mine"}})
    assert payload["population"] == "started-here"
    assert payload["terminal_label"] == "mine"


def test_an_agent_the_owner_does_not_hold_has_no_terminal():
    payload = fleet_api._agent_payload(_Agent(7), _State(), {})
    assert payload["population"] == "foreign"
    assert payload["terminal_label"] is None


def test_an_unreachable_owner_is_UNKNOWN_and_never_foreign():
    """The third value, and the reason this is not a boolean.

    `foreign` is a claim — "the framework did not start this, so there is no
    terminal and cannot be". When the owner is merely restarting that claim is
    false for every agent it was holding, and the screen would say "no terminal"
    about agents that have one. An empty answer and no answer are different
    facts; collapsing them is the false-absence class.
    """
    payload = fleet_api._agent_payload(_Agent(7), _State(), None)
    assert payload["population"] == "unknown"
    assert payload["terminal_label"] is None


def test_the_reason_a_terminal_is_unavailable_is_said_once_not_per_row(monkeypatch):
    """A screen that cannot offer a terminal anywhere has ONE cause. Naming it
    once is the difference between "there are no terminals" and "we could not
    ask" — and the second is not a fact about any agent.
    """
    monkeypatch.setattr(fleet_api, "_load_projects", lambda: [])
    monkeypatch.setattr(fleet_api, "discover_agents", lambda **k: [])
    monkeypatch.setattr(fleet_api, "discover_projects", lambda a, **k: [])
    monkeypatch.setattr(fleet_api, "_owned_by_pid", lambda: None)
    assert fleet_api.fleet_agents()["owner_reachable"] is False

    monkeypatch.setattr(fleet_api, "_owned_by_pid", lambda: {})
    assert fleet_api.fleet_agents()["owner_reachable"] is True


def test_the_session_record_never_reaches_the_payload(monkeypatch):
    """The confidentiality boundary is a PERSISTENCE boundary, and an API
    response is a place data leaves the machine from.

    `Agent.record` carries the runtime's session record verbatim — cwd, session
    name, and a messaging socket path — because `read_state` needs the declared
    status. None of that was asked for by the surface, and a payload that
    included it would be a leak nobody decided on: it would arrive through a
    field added for an unrelated reason.
    """
    class _WithRecord:
        pid, name, project_name, project_root, cwd = 7, "n", "p", "/r", "/r"
        branch = session_id = None
        binding_confirmed = True
        sources = ["process"]
        sources_missing = ["session-record", "registry"]
        kind = "interactive"
        # Added 2026-08-27 with the cache field. The `_State` comment above names
        # this exact drift: a hand-written stand-in gains an AttributeError the
        # moment the real dataclass gains a field, and the product is correct
        # while the test fails.
        session_log = None
        record = {
            "sessionId": "s", "cwd": "/home/someone/private-consumer",
            "messagingSocketPath": "/run/user/1000/cc-socks/7.sock",
            "name": "private-consumer-12", "status": "idle",
        }


    payload = fleet_api._agent_payload(_WithRecord(), _State(), {})
    assert "record" not in payload
    flattened = json.dumps(payload)
    for secret in ("private-consumer", "cc-socks", "messagingSocketPath"):
        assert secret not in flattened, f"{secret} reached the payload"


# --------------------------------------------------------------------------- #
# instruction and waiters — tasks 6.3 and 6.6
# --------------------------------------------------------------------------- #

from set_orch.fleet import instruct as fleet_instruct
from set_orch.api.fleet import InstructBody


def _seat(session="s-1"):
    return fleet_instruct.Seat(seat="proj#aaaa", agent="proj", session=session,
                               liveness="live")


def test_an_agent_with_no_seat_is_409_with_the_reason_not_a_generic_failure(monkeypatch):
    """4.4 — the reason travels in the body so the surface can put it where the
    input would be. A bare 500 or a 400 would render as "something broke"."""
    agent = _Agent(7)
    agent.session_id = "s-1"
    monkeypatch.setattr(fleet_api, "discover_agent", lambda pid, **k: agent)
    monkeypatch.setattr(fleet_instruct, "read_seats", lambda **k: {})
    with pytest.raises(HTTPException) as excinfo:
        fleet_api.fleet_instruct_agent(7, InstructBody(text="csináld"))
    assert excinfo.value.status_code == 409
    assert excinfo.value.detail["reason"] == fleet_instruct.NO_SEAT


def test_an_unreadable_bus_is_a_different_reason_from_an_unenrolled_agent(monkeypatch):
    """Per CLAUDE.md the answer to *not enrolled* is enrolment, never a second
    transport — so the surface must be able to tell the two apart."""
    agent = _Agent(7)
    agent.session_id = "s-1"
    monkeypatch.setattr(fleet_api, "discover_agent", lambda pid, **k: agent)
    monkeypatch.setattr(fleet_instruct, "read_seats", lambda **k: None)
    with pytest.raises(HTTPException) as excinfo:
        fleet_api.fleet_instruct_agent(7, InstructBody(text="csináld"))
    assert excinfo.value.detail["reason"] == fleet_instruct.BUS_UNREADABLE


def test_a_pid_that_is_not_an_agent_is_404_rather_than_someone_elses_agent(monkeypatch):
    """A pid is recycled. Instructing whatever session it now maps to would
    deliver one person's message to another's agent."""
    monkeypatch.setattr(fleet_api, "discover_agent", lambda pid, **k: None)
    with pytest.raises(HTTPException) as excinfo:
        fleet_api.fleet_instruct_agent(999999, InstructBody(text="x"))
    assert excinfo.value.status_code == 404


def test_the_route_carries_the_outcome_and_never_infers_it_from_the_200(monkeypatch):
    """6.3 — a 200 means the send was made and answered, not that it arrived."""
    agent = _Agent(7)
    agent.session_id = "s-1"
    monkeypatch.setattr(fleet_api, "discover_agent", lambda pid, **k: agent)
    monkeypatch.setattr(fleet_instruct, "read_seats", lambda **k: {"s-1": _seat()})
    monkeypatch.setattr(fleet_instruct, "live_waiters", lambda **k: [])
    monkeypatch.setattr(fleet_api, "read_state", lambda *a, **k: _State())
    monkeypatch.setattr(fleet_instruct, "send_instruction",
                        lambda *a, **k: fleet_instruct.DeliveryReport(
                            outcome=fleet_instruct.SITS_UNREAD, accepted=True,
                            seat="proj#aaaa", wakes=["proj#aaaa"]))
    out = fleet_api.fleet_instruct_agent(7, InstructBody(text="csináld"))
    assert out["accepted"] is True
    assert out["outcome"] == fleet_instruct.SITS_UNREAD
    assert out["delivered_to_agent"] is False
    assert out["waiters_here"] == 0


def test_a_refusal_from_the_bus_is_409_and_is_not_retried_as_a_broadcast(monkeypatch):
    agent = _Agent(7)
    agent.session_id = "s-1"
    sends = []
    monkeypatch.setattr(fleet_api, "discover_agent", lambda pid, **k: agent)
    monkeypatch.setattr(fleet_instruct, "read_seats", lambda **k: {"s-1": _seat()})
    monkeypatch.setattr(fleet_instruct, "live_waiters", lambda **k: [])
    monkeypatch.setattr(fleet_api, "read_state", lambda *a, **k: _State())

    def _send(*a, **k):
        sends.append(k)
        return fleet_instruct.DeliveryReport(
            outcome=fleet_instruct.REFUSED, seat="proj#aaaa", reason="nobody is called that")

    monkeypatch.setattr(fleet_instruct, "send_instruction", _send)
    with pytest.raises(HTTPException) as excinfo:
        fleet_api.fleet_instruct_agent(7, InstructBody(text="csináld"))
    assert excinfo.value.status_code == 409
    assert len(sends) == 1, "the route retried after a refusal"


def test_an_empty_instruction_is_refused_before_the_bus_is_touched(monkeypatch):
    agent = _Agent(7)
    agent.session_id = "s-1"
    asked = []
    monkeypatch.setattr(fleet_api, "discover_agent", lambda pid, **k: agent)
    monkeypatch.setattr(fleet_instruct, "read_seats", lambda **k: asked.append(1) or {})
    with pytest.raises(HTTPException) as excinfo:
        fleet_api.fleet_instruct_agent(7, InstructBody(text="   "))
    assert excinfo.value.status_code == 400
    assert asked == []


def test_a_send_never_uses_the_cached_roster(monkeypatch):
    """The cache exists so a POLL does not spawn a process per tile. An outcome
    depends on who is live at this instant, and a ten-second-old answer to that
    is exactly the stale measurement this screen exists to avoid."""
    agent = _Agent(7)
    agent.session_id = "s-1"
    used = []
    monkeypatch.setattr(fleet_api, "discover_agent", lambda pid, **k: agent)
    monkeypatch.setattr(fleet_instruct, "seats_cached",
                        lambda *a, **k: used.append("cached") or {"s-1": _seat()})
    monkeypatch.setattr(fleet_instruct, "read_seats",
                        lambda **k: used.append("fresh") or {"s-1": _seat()})
    monkeypatch.setattr(fleet_instruct, "live_waiters", lambda **k: [])
    monkeypatch.setattr(fleet_api, "read_state", lambda *a, **k: _State())
    monkeypatch.setattr(fleet_instruct, "send_instruction",
                        lambda *a, **k: fleet_instruct.DeliveryReport(
                            outcome=fleet_instruct.SITS_UNREAD, accepted=True))
    fleet_api.fleet_instruct_agent(7, InstructBody(text="x"))
    assert used == ["fresh"]


def test_the_listing_carries_why_an_agent_cannot_be_instructed():
    agent = _Agent(7)
    agent.session_id = "s-1"
    payload = fleet_api._agent_payload(agent, _State(), {}, {})
    assert payload["instructable"] is False
    assert payload["reason"] == fleet_instruct.NO_SEAT
    assert payload["seat"] is None


def test_the_listing_names_the_seat_where_there_is_one():
    agent = _Agent(7)
    agent.session_id = "s-1"
    payload = fleet_api._agent_payload(agent, _State(), {}, {"s-1": _seat()})
    assert payload["instructable"] is True and payload["seat"] == "proj#aaaa"


# --- waiters ---------------------------------------------------------------- #


def _waiter(pid, session):
    return fleet_instruct.Waiter(pid=pid, session=session, cwd="/x")


def test_an_unreadable_process_table_is_not_an_empty_waiter_list(monkeypatch):
    """"No waiters" invites installing one; "we could not look" does not."""
    monkeypatch.setattr(fleet_instruct, "live_waiters", lambda **k: None)
    out = fleet_api.fleet_waiters()
    assert out["measured"] is False and out["orphaned_count"] == 0
    assert out["reason"]


def test_undeterminable_liveness_orphans_nothing_and_says_so(monkeypatch):
    monkeypatch.setattr(fleet_instruct, "live_waiters",
                        lambda **k: [_waiter(1, "a"), _waiter(2, "b")])
    monkeypatch.setattr(fleet_api, "live_session_ids", lambda **k: None)
    out = fleet_api.fleet_waiters()
    assert out["measured"] is False
    assert out["orphaned"] == [] and all(not r["removable"] for r in out["waiters"])


def test_the_three_statuses_are_kept_apart(monkeypatch):
    """`orphaned` may be removed, `live` must not be, and `undeterminable` is a
    waiter whose session cannot be read — listed, never offered."""
    monkeypatch.setattr(fleet_instruct, "live_waiters",
                        lambda **k: [_waiter(1, "halott"), _waiter(2, "elo"), _waiter(3, None)])
    monkeypatch.setattr(fleet_api, "live_session_ids", lambda **k: {"elo"})
    out = fleet_api.fleet_waiters()
    by_pid = {r["pid"]: r for r in out["waiters"]}
    assert by_pid[1]["status"] == "orphaned" and by_pid[1]["removable"] is True
    assert by_pid[2]["status"] == "live" and by_pid[2]["removable"] is False
    assert by_pid[3]["status"] == "undeterminable" and by_pid[3]["removable"] is False
    assert out["orphaned"] == [1]


def test_a_refused_removal_is_409_carrying_its_reason(monkeypatch):
    monkeypatch.setattr(fleet_api, "live_session_ids", lambda **k: {"elo"})
    monkeypatch.setattr(fleet_instruct, "remove_waiter",
                        lambda pid, **k: {"removed": False, "pid": pid, "reason": "its session is alive"})
    with pytest.raises(HTTPException) as excinfo:
        fleet_api.fleet_remove_waiter(2)
    assert excinfo.value.status_code == 409
    assert "alive" in excinfo.value.detail["reason"]


def test_there_is_no_bulk_remove_route():
    """A cleanup that takes a list is one mistaken list away from killing live
    waiters, and a killed live waiter is invisible."""
    from set_orch.api import router
    removes = [r.path for r in router.routes if "waiter" in r.path and "remove" in r.path]
    assert removes == ["/api/fleet/waiters/{pid}/remove"]
    assert not any(r.path.endswith("/waiters/remove") for r in router.routes)


# --------------------------------------------------------------------------- #
# 3.4 / 3.5 in the payload — declared, never merged into measured
# --------------------------------------------------------------------------- #


def _seat_with(**over):
    base = dict(seat="proj#aaaa", agent="proj", session="s-1", liveness="live")
    base.update(over)
    return fleet_instruct.Seat(**base)


def test_an_unreadable_bus_is_not_an_agent_that_declared_nothing():
    """Two different sentences: "it says nothing about itself" and "we could not
    find out". Only the first is a fact about the agent."""
    agent = _Agent(7); agent.session_id = "s-1"
    silent = fleet_api._agent_payload(agent, _State(), {}, None)["declared"]
    nothing = fleet_api._agent_payload(agent, _State(), {}, {})["declared"]
    assert silent["known"] is False and nothing["known"] is True
    assert silent["phase"] is None and nothing["phase"] is None


def test_blocked_and_working_are_both_reported():
    """3.5 — the pair the surface exists to show."""
    agent = _Agent(7); agent.session_id = "s-1"
    seats = {"s-1": _seat_with(phase="blocked", focus_text="egy válaszra várok")}
    payload = fleet_api._agent_payload(agent, _StateOf("working", tool="Bash"), {}, seats)
    assert payload["state"] == "working"
    assert payload["declared"]["blocked"] is True
    assert payload["declared"]["phase"] == "blocked"


def test_a_waiting_agent_that_declared_nothing_is_not_blocked():
    agent = _Agent(7); agent.session_id = "s-1"
    payload = fleet_api._agent_payload(agent, _StateOf("waiting"), {}, {"s-1": _seat_with()})
    assert payload["state"] == "waiting"
    assert payload["declared"]["blocked"] is False and payload["declared"]["phase"] is None


def test_the_declaration_never_reaches_a_log_record(caplog):
    """CONFIDENTIALITY — measured on the live roster: one project's focus named a
    partner company and an unpaid invoice. Shown at request time, never written."""
    import logging
    agent = _Agent(7); agent.session_id = "s-1"
    marker = "Saltex Kft kifizetetlen szamlai"
    seats = {"s-1": _seat_with(focus_text=marker, focus_files=("knowledge/tetelek.md",))}
    with caplog.at_level(logging.DEBUG):
        payload = fleet_api._agent_payload(agent, _State(), {}, seats)
    assert payload["declared"]["focus"] == marker     # it REACHED the reader…
    blob = " ".join(r.getMessage() for r in caplog.records) + " ".join(
        str(r.args) for r in caplog.records)
    assert marker not in blob                          # …and nowhere else
    assert "tetelek.md" not in blob


def _StateOf(state, **over):
    """`_State` fixes `state="quiet"`; these tests need another one.

    A separate helper rather than a parameter on `_State`, because that fixture
    is used by a dozen tests whose point is that the state is quiet — widening
    it would put a default in their path.
    """
    from set_orch.fleet.state import AgentState
    return AgentState(state=state, last_movement_age=1.0, **over)


# --------------------------------------------------------------------------- #
# 3.9 in the payload — purpose from the engine's record, never invented
# --------------------------------------------------------------------------- #


def _purpose(pid, **over):
    from set_orch.fleet.purpose import Progress, Purpose
    base = dict(change="c", unit_id="u1", group="g1", pid=pid, status="running",
                progress=Progress(done=2, total=5, measured=True))
    base.update(over)
    return Purpose(**base)


def test_an_agent_with_no_recorded_run_reports_no_purpose():
    """Design §8.1 — where the engine is absent the absence is stated, not filled."""
    agent = _Agent(7); agent.session_id = "s-1"
    assert fleet_api._agent_payload(agent, _State(), {}, {}, [])["purpose"] is None
    assert fleet_api._agent_payload(agent, _State(), {}, {}, None)["purpose"] is None


def test_the_purpose_is_joined_on_the_pid_the_engine_recorded():
    agent = _Agent(7); agent.session_id = "s-1"
    payload = fleet_api._agent_payload(agent, _State(), {}, {}, [_purpose(7)])
    assert payload["purpose"]["change"] == "c" and payload["purpose"]["group"] == "g1"
    assert payload["purpose"]["progress"]["done"] == 2


def test_another_agents_run_does_not_leak_onto_this_tile():
    agent = _Agent(7); agent.session_id = "s-1"
    assert fleet_api._agent_payload(agent, _State(), {}, {}, [_purpose(9)])["purpose"] is None


def test_a_stale_record_is_never_shown_as_this_agents_purpose():
    """A record whose process is gone must not lend its purpose to whatever now
    holds that pid — that is one project's work under another's agent."""
    agent = _Agent(7); agent.session_id = "s-1"
    stale = _purpose(7, status="stale")
    assert fleet_api._agent_payload(agent, _State(), {}, {}, [stale])["purpose"] is None


# --------------------------------------------------------------------------- #
# 5.10 / 9.16 — exactly ONE path starts a work unit
# --------------------------------------------------------------------------- #

from set_orch.api.fleet import StartUnitBody


def test_the_unit_route_runs_the_engines_command_and_never_spawns_an_agent(monkeypatch, tmp_path):
    """5.10 — a run started outside the engine is absent from the engine's state,
    which is the source the rest of this screen reads."""
    seen = {}
    monkeypatch.setattr(fleet_api, "_known_roots", lambda: {str(tmp_path)})
    monkeypatch.setattr(fleet_api.OwnerClient, "start",
                        lambda self, **kw: seen.update(kw) or {"label": kw["label"], "pid": 5})
    out = fleet_api.fleet_start_unit(StartUnitBody(
        change="fleet-view", cwd=str(tmp_path), seat="set-core#aaaa", limit=3))
    argv = seen["argv"]
    assert argv[0] == fleet_api.ENGINE_COMMAND
    assert fleet_api.ENGINE_RUN in argv
    assert "--seat" in argv and "set-core#aaaa" in argv
    assert "--limit" in argv and "3" in argv
    assert out["kind"] == "work-unit" and out["change"] == "fleet-view"


def test_the_unit_route_builds_the_argv_and_takes_none(tmp_path):
    """No parameter through which a second start path could be smuggled in."""
    fields = set(StartUnitBody.model_fields)
    assert "argv" not in fields and "command" not in fields and "label" not in fields


def test_the_engine_subcommand_this_route_names_is_the_one_that_starts_a_unit():
    """9.16 — asserted against the ENGINE's own parser, not against a string.

    The engine marks its start command `starts_a_unit=True` precisely so a
    caller can check rather than assume. A test that only checked our constant
    spelled `run` would pass on a build where the engine renamed it.
    """
    from set_workcycle.cli import build_parser
    import argparse
    parser = build_parser()
    subs = [a for a in parser._actions if isinstance(a, argparse._SubParsersAction)]
    assert len(subs) == 1
    starting = [name for name, sp in subs[0].choices.items()
                if getattr(sp.get_default("starts_a_unit"), "__bool__", lambda: False)()]
    assert starting == [fleet_api.ENGINE_RUN], starting


def test_exactly_one_surface_route_starts_a_work_unit(monkeypatch, tmp_path):
    """9.16 — enumerate the START paths and DRIVE each one; do not read the source.

    A source scan for the engine's name is a substring test wearing a
    guarantee: it passes on a route that merely mentions the constant and fails
    on one that reaches it through a variable. So each starter is actually
    called against a fake owner, and what is asserted is the argv it handed over
    — the thing the owner would really execute.

    Two starters are expected, not one. The bare-session route is deliberately
    still here (5.8), so "only one start route" would be wrong in the other
    direction; what must be unique is the one that starts a WORK UNIT.
    """
    import inspect
    from set_orch.api import fleet as mod

    calls = []
    monkeypatch.setattr(mod, "_known_roots", lambda: {str(tmp_path)})
    monkeypatch.setattr(mod.OwnerClient, "start",
                        lambda self, **kw: calls.append(kw) or {"label": kw["label"], "pid": 1})
    # The unit route asks the owner whether it carries mandates; that question went to the live
    # owner's socket, and a host without one answered 503 (measured 2026-12-05 in a docker run).
    monkeypatch.setattr(mod, "_owner_carries_mandates", lambda: True)

    starters = [name for name, fn in vars(mod).items()
                if name.startswith("fleet_") and callable(fn)
                and "OwnerClient().start(" in (inspect.getsource(fn) if inspect.isfunction(fn) else "")]
    assert sorted(starters) == ["fleet_start_agent", "fleet_start_unit"], starters

    mod.fleet_start_agent(StartAgentBody(label="bare", cwd=str(tmp_path)))
    mod.fleet_start_unit(StartUnitBody(change="c", cwd=str(tmp_path), seat="p#1"))

    engine_starts = [c for c in calls
                     if (c.get("argv") or [None])[0] == mod.ENGINE_COMMAND]
    assert len(calls) == 2, calls
    assert len(engine_starts) == 1, calls
    # …and the bare one hands over NO argv at all, so it cannot become a second
    # way to run the engine by passing one in.
    bare = [c for c in calls if c not in engine_starts]
    assert bare[0].get("argv") is None


def test_a_directory_outside_every_known_project_cannot_start_a_unit(monkeypatch, tmp_path):
    monkeypatch.setattr(fleet_api, "_known_roots", lambda: set())
    monkeypatch.setattr(fleet_api.OwnerClient, "start",
                        lambda self, **kw: pytest.fail("the owner was asked"))
    with pytest.raises(HTTPException) as excinfo:
        fleet_api.fleet_start_unit(StartUnitBody(change="c", cwd=str(tmp_path), seat="s#1"))
    assert excinfo.value.status_code == 400


def test_an_absent_owner_is_503_with_no_local_fallback(monkeypatch, tmp_path):
    """Starting it here would rebuild CB-1: the dashboard restarts on every
    deploy and would take every agent it started with it."""
    monkeypatch.setattr(fleet_api, "_known_roots", lambda: {str(tmp_path)})
    def _down(self, **kw):
        raise OwnerUnavailable("no owner")
    monkeypatch.setattr(fleet_api.OwnerClient, "start", _down)
    with pytest.raises(HTTPException) as excinfo:
        fleet_api.fleet_start_unit(StartUnitBody(change="c", cwd=str(tmp_path), seat="s#1"))
    assert excinfo.value.status_code == 503


def test_the_label_tells_a_unit_run_from_a_bare_session(monkeypatch, tmp_path):
    """The terminal column, the stop action and recovery all key on the label."""
    seen = {}
    monkeypatch.setattr(fleet_api, "_known_roots", lambda: {str(tmp_path)})
    monkeypatch.setattr(fleet_api.OwnerClient, "start",
                        lambda self, **kw: seen.update(kw) or {"label": kw["label"]})
    fleet_api.fleet_start_unit(StartUnitBody(change="c", cwd=str(tmp_path), seat="p#1"))
    assert seen["label"].startswith("unit-")
    assert "#" not in seen["label"] and "/" not in seen["label"]


# --------------------------------------------------------------------------- #
# 5.5 — the terminal does not survive the owner, and `foreign` would be a lie
# --------------------------------------------------------------------------- #


def test_an_agent_the_framework_started_is_orphaned_not_foreign(monkeypatch):
    """5.5 — after the owner restarts, its scope is still there and the pty is not.

    Reporting this `foreign` says the framework did not start it. It did; it lost
    the handle. And `foreign` hides the one control that helps, because recovery
    is possible exactly here and impossible for a genuinely foreign session.
    """
    monkeypatch.setattr(fleet_api.fleet_scopes, "scope_of",
                        lambda pid: "set-agent-mine.scope")
    payload = fleet_api._agent_payload(_Agent(7), _State(), {})
    assert payload["population"] == "orphaned"
    assert payload["scope"] == "set-agent-mine.scope"
    assert payload["terminal_label"] is None, "an orphan has no terminal to attach to"


def test_a_session_in_no_framework_scope_is_still_foreign(monkeypatch):
    monkeypatch.setattr(fleet_api.fleet_scopes, "scope_of", lambda pid: None)
    payload = fleet_api._agent_payload(_Agent(7), _State(), {})
    assert payload["population"] == "foreign" and payload["scope"] is None


def test_an_unreachable_owner_is_still_unknown_and_the_cgroup_is_not_consulted(monkeypatch):
    """`unknown` must not become `orphaned`: the owner being unreachable is not
    evidence about whether it holds this pty, and a scope says nothing about that."""
    asked = []
    monkeypatch.setattr(fleet_api.fleet_scopes, "scope_of",
                        lambda pid: asked.append(pid) or "set-agent-x.scope")
    payload = fleet_api._agent_payload(_Agent(7), _State(), None)
    assert payload["population"] == "unknown" and asked == []


def test_the_survival_claim_is_narrower_than_the_scope_suggests():
    """Measured both ways: pty-attached + owner killed → scope inactive, process
    gone. So the framework may claim a web-service restart and nothing more."""
    payload = fleet_api._agent_payload(_Agent(7), _State(), {7: {"label": "mine"}})
    assert payload["survives"] == "web-service-restart"
    assert "owner" not in payload["survives"]


# --------------------------------------------------------------------------- #
# 7.18 — descendants, and what the count cannot see
# --------------------------------------------------------------------------- #


def test_descendants_come_from_what_was_recorded_at_start_time():
    """The process tree cannot answer this: measured, 0 of 23 live agents had an
    agent ancestor, and an agent this surface starts has the OWNER as its parent."""
    a, b = _Agent(7), _Agent(9)
    index = fleet_api._descendants_index([a, b], {9: {"requested_by": "proj#aaaa"}})
    assert index == {"proj#aaaa": [9]}


def test_the_count_says_it_only_sees_live_children_even_when_it_is_zero():
    """Zero is exactly when a reader takes a number for completeness. An agent
    started with `claude -p` that has exited leaves no process to count."""
    agent = _Agent(7); agent.session_id = "s-1"
    payload = fleet_api._agent_payload(agent, _State(), {}, {"s-1": _seat_with()}, [], {})
    d = payload["descendants"]
    assert d["known"] is True and d["live"] == 0
    assert d["live_only"] is True and "already exited" in d["reason"]


def test_a_descendant_is_named_so_the_surface_can_offer_a_way_in():
    agent = _Agent(7); agent.session_id = "s-1"
    payload = fleet_api._agent_payload(
        agent, _State(), {}, {"s-1": _seat_with()}, [], {"proj#aaaa": [11, 12]})
    assert payload["descendants"]["live"] == 2
    assert payload["descendants"]["pids"] == [11, 12]


def test_an_agent_with_no_seat_reports_unknown_rather_than_zero():
    """Without a seat there is no key to look this agent up by, and a zero would
    say *nothing runs under it* about an agent that may have started five."""
    agent = _Agent(7); agent.session_id = "s-1"
    d = fleet_api._agent_payload(agent, _State(), {}, {}, [], {})["descendants"]
    assert d["known"] is False and d["live"] == 0


def test_lineage_does_not_stop_at_the_project_boundary(monkeypatch):
    """The index is built once for the whole fleet. A per-project one would
    report a lineage that ends where the project does, which is not where it ends."""
    import inspect
    src = inspect.getsource(fleet_api.fleet_agents)
    before_loop = src.split("for project in projects:")[0]
    assert "_descendants_index(" in before_loop, \
        "the index is built inside the per-project loop"


def test_a_project_only_the_messaging_registry_knows_survives_the_listing(monkeypatch):
    """A filter can undo a source, and this one did — silently, after the union.

    Measured 2026-08-19: the listing dropped every project that had no live agent
    and no registry entry. That condition named ONE source, which was harmless
    while there were two and every entry had an agent or a registration; the
    third source broke it without a word, and **8 real projects** passed the
    union and then vanished one loop later. The whole point of a union is that a
    later step cannot quietly narrow it.
    """
    from set_orch.fleet.discovery import ProjectEntry
    monkeypatch.setattr(fleet_api, "discover_agents", lambda **k: [])
    monkeypatch.setattr(fleet_api, "_safe_registry", lambda: [])
    monkeypatch.setattr(fleet_api, "_load_projects", lambda: [])
    monkeypatch.setattr(fleet_api, "_safe_messaging", lambda: [])
    monkeypatch.setattr(
        fleet_api, "discover_projects",
        lambda a, **k: [ProjectEntry(root="/repo/only-messaging", name="only-messaging",
                                     sources=["messaging"])],
    )
    names = [p["name"] for p in fleet_api.fleet_agents()["projects"]]
    assert names == ["only-messaging"], (
        f"the listing dropped a project a source had supplied; got {names!r}"
    )


# --------------------------------------------------------------------------- #
# the parent seat on the payload — task 6.1's remaining half
#
# 2.5 measured the reason this cannot rest on the process tree: **0 of 23** live
# agents had an agent ancestor, and an agent this surface starts has the OWNER —
# a plain python process — as its parent with systemd above it. So the walk is
# the fallback and the record is the answer, not the other way round.
# --------------------------------------------------------------------------- #

def test_a_recorded_parent_seat_is_preferred_over_the_process_walk(monkeypatch):
    """The record wins, and the walk is never consulted when it exists.

    Not a preference: the relation exists only at the moment of the act. If the
    walk ran first it would answer `None` for exactly the agents whose parent is
    known — a false absence produced by asking the source that cannot know.
    """
    monkeypatch.setattr(fleet_api, "parent_seat",
                        lambda pid: pytest.fail("the walk was consulted despite a record"))
    payload = fleet_api._agent_payload(
        _Agent(7), _State(), {7: {"label": "child", "requested_by": "set-core#abc123"}}
    )
    assert payload["parent"] == {"seat": "set-core#abc123", "source": "recorded"}


def test_without_a_record_the_walk_answers_and_its_silence_is_not_a_parent(monkeypatch):
    """The other direction, both halves.

    A walk that finds an agent ancestor reports it; a walk that finds none
    reports `None` rather than a seat nobody is in. A positive-only test passes
    on a build that invents a parent from the nearest process.
    """
    monkeypatch.setattr(fleet_api, "parent_seat", lambda pid: {"seat": "other#1", "source": "ancestry"})
    assert fleet_api._agent_payload(_Agent(7), _State(), {})["parent"] == {
        "seat": "other#1", "source": "ancestry"
    }
    monkeypatch.setattr(fleet_api, "parent_seat", lambda pid: None)
    assert fleet_api._agent_payload(_Agent(7), _State(), {})["parent"] is None


def test_the_source_of_a_parent_binding_travels_with_it(monkeypatch):
    """A recorded binding and a guessed one are different claims, and a screen
    that renders both as "parent" has flattened a measurement into an inference.
    The field exists so the surface can say which it is holding.
    """
    monkeypatch.setattr(fleet_api, "parent_seat", lambda pid: {"seat": "other#1", "source": "ancestry"})
    walked = fleet_api._agent_payload(_Agent(7), _State(), {})["parent"]
    recorded = fleet_api._agent_payload(
        _Agent(7), _State(), {7: {"requested_by": "set-core#abc123"}}
    )["parent"]
    assert walked["source"] != recorded["source"]
    assert recorded["source"] == "recorded"


# --------------------------------------------------------------------------- #
# the install route — fleet-view 6.5 / module-install-writer 5.1
#
# The most dangerous action this screen can take: everything else reads, this
# writes into a repository the framework does not own. The tests below are about
# the two things the ROUTE decides — which targets it will accept, and whether
# the installer's report survives the trip — because everything else that makes
# an install safe lives underneath it and is tested there.
# --------------------------------------------------------------------------- #

def _install_stubs(monkeypatch, project_name="proj", root="/repo/proj"):
    from set_orch.fleet.discovery import ProjectEntry
    monkeypatch.setattr(fleet_api, "discover_agents", lambda **k: [])
    monkeypatch.setattr(fleet_api, "_safe_registry", lambda: [])
    monkeypatch.setattr(fleet_api, "_safe_messaging", lambda: [])
    monkeypatch.setattr(
        fleet_api, "discover_projects",
        lambda a, **k: [ProjectEntry(root=root, name=project_name, sources=["registry"])],
    )


def test_a_project_the_screen_never_listed_is_refused(monkeypatch):
    """Refused rather than resolved from the filesystem.

    Accepting any path that exists would let this endpoint write into a directory
    nothing on the screen ever offered — and the screen is the only thing that made
    the target legible to whoever clicked.
    """
    _install_stubs(monkeypatch)
    with pytest.raises(fleet_api.HTTPException) as excinfo:
        fleet_api.fleet_install_module("not-listed", fleet_api.InstallBody(module="starter"))
    assert excinfo.value.status_code == 404


def test_a_listed_project_whose_directory_is_gone_is_refused_before_the_installer(monkeypatch):
    """Listed and absent are different, and the difference matters here: a listing is
    a memory, and this route is about to write."""
    _install_stubs(monkeypatch, root="/definitely/not/here")
    monkeypatch.setattr(fleet_api, "install_module" if hasattr(fleet_api, "install_module") else "logger",
                        fleet_api.logger)   # nothing to patch; the check must come first
    with pytest.raises(fleet_api.HTTPException) as excinfo:
        fleet_api.fleet_install_module("proj", fleet_api.InstallBody(module="starter"))
    assert excinfo.value.status_code == 409
    assert "not readable" in str(excinfo.value.detail)


def test_the_default_is_a_dry_run(monkeypatch):
    """The default IS the decision. A route whose default writes turns "I clicked it to
    see what it does" into a destructive act, and every other write into a consumer tree
    in this framework is approached through a preview first."""
    assert fleet_api.InstallBody(module="starter").dry_run is True


def test_the_installers_report_reaches_the_caller_whole(monkeypatch, tmp_path):
    """Written, skipped WITH REASONS, and `changed_nothing` as its own field.

    A route that returned only a success flag would re-create one layer up exactly the
    silence the installer's contract forbids — an install that left six files alone
    because the project edited them is a good outcome and a misleading screen.
    """
    from set_orch.module_install import InstallReport
    _install_stubs(monkeypatch, root=str(tmp_path))

    report = InstallReport(module="starter")
    report.wrote("a.md")
    report.skip("rules/r.md", "protected")
    monkeypatch.setattr(fleet_api, "_safe_messaging", lambda: [])
    import set_orch.module_install as mi
    monkeypatch.setattr(mi, "resolve_module", lambda name, **k: object())
    monkeypatch.setattr(mi, "install_module", lambda decl, root, **k: report)

    body = fleet_api.fleet_install_module("proj", fleet_api.InstallBody(module="starter"))
    assert body["written"] == ["a.md"]
    assert body["skipped"] == [{"path": "rules/r.md", "reason": "protected"}]
    assert body["changed_nothing"] is False
    assert any("protected" in line for line in body["lines"])


def test_a_run_that_changed_nothing_says_so_in_its_own_field(monkeypatch, tmp_path):
    """Not derivable from an empty list by the caller. `len(written) == 0` is exactly the
    check that reads as success, and a second copy of the rule is a second place to get
    it wrong."""
    from set_orch.module_install import InstallReport
    _install_stubs(monkeypatch, root=str(tmp_path))
    report = InstallReport(module="starter")
    report.skip("a.md", "protected")
    import set_orch.module_install as mi
    monkeypatch.setattr(mi, "resolve_module", lambda name, **k: object())
    monkeypatch.setattr(mi, "install_module", lambda decl, root, **k: report)

    body = fleet_api.fleet_install_module("proj", fleet_api.InstallBody(module="starter"))
    assert body["changed_nothing"] is True
    assert body["written"] == []


def test_a_refusal_is_a_conflict_not_a_bad_request(monkeypatch, tmp_path):
    """409, not 400. The request is well-formed and the project is real; what is wrong is
    the STATE — a missing requirement, an ambiguous name, a module that does not ship
    here. That distinction is what tells a reader whether to fix their click or fix their
    project."""
    from set_orch.module_install import InstallRefused
    _install_stubs(monkeypatch, root=str(tmp_path))
    import set_orch.module_install as mi

    def _refuse(name, **k):
        raise InstallRefused("module 'beta' requires 'alpha', which this project does not have")
    monkeypatch.setattr(mi, "resolve_module", _refuse)

    with pytest.raises(fleet_api.HTTPException) as excinfo:
        fleet_api.fleet_install_module("proj", fleet_api.InstallBody(module="beta"))
    assert excinfo.value.status_code == 409
    assert "alpha" in str(excinfo.value.detail)


# --------------------------------------------------------------------------- #
# docking is per project (2026-08-20)
# --------------------------------------------------------------------------- #

def test_a_docking_write_without_a_project_is_refused_with_400(tmp_path, monkeypatch):
    """The missing project IS the defect this shape removes.

    Docking used to be stored screen-wide, so a terminal docked in one project
    took the same edge in every other project — where nothing could render in it
    and the band could only report that this project has no such agent. A body
    that may omit the project is how that comes back, so it is refused here as
    well as in the store.
    """
    from set_orch.api.fleet import DocksBody, fleet_put_docks

    path = str(tmp_path / "fleet-layout.json")
    monkeypatch.setattr(fleet_api.fleet_layout, "default_layout_path", lambda: path)
    with pytest.raises(HTTPException) as exc:
        fleet_put_docks(DocksBody(project="   ", docks=[{"kind": "agent", "id": "a", "edge": "right"}]))
    assert exc.value.status_code == 400
    assert not os.path.exists(path), "a refused write must not have written anything"


def test_a_docking_write_names_the_project_it_stored_for(tmp_path, monkeypatch):
    from set_orch.api.fleet import DocksBody, fleet_put_docks

    path = str(tmp_path / "fleet-layout.json")
    monkeypatch.setattr(fleet_api.fleet_layout, "default_layout_path", lambda: path)
    answer = fleet_put_docks(DocksBody(project="alpha", docks=[{"kind": "agent", "id": "a-1", "edge": "right"}]))
    assert answer["project"] == "alpha"
    assert [d["id"] for d in answer["docks"]] == ["a-1"]
    with open(path, encoding="utf-8") as handle:
        assert list(json.load(handle)["docks"]) == ["alpha"]


def test_a_bare_substring_check_would_have_misread_a_fleet_route_as_a_wildcard():
    """Holds the pattern that was WRONG, so a later "simplification" back to it
    fails instead of looking identical and quietly guarding the wrong thing.

    The corrected figure is the cheap half of that finding; the refuted pattern
    is the durable half.
    """
    from set_orch.api import router

    paths = [r.path for r in router.routes]
    naive = [p for p in paths if "{project" in p]
    assert any(p.startswith("/api/fleet") for p in naive), (
        "no fleet route takes a {project} parameter any more — this test is now "
        "vacuous and should be re-aimed rather than deleted"
    )
    real = [p for p in naive if not p.startswith("/api/fleet")]
    assert len(real) < len(naive), "the narrowing removed nothing, so it is not a narrowing"


# --------------------------------------------------------------------------- #
# rename — the route, and the two documents that name an agent by its label
# --------------------------------------------------------------------------- #

class _RenamingOwner:
    def __init__(self, pid=4242):
        self.asked = []
        self._pid = pid

    def rename(self, label, new_label):
        self.asked.append((label, new_label))
        return {"label": new_label, "pid": self._pid, "unit": f"set-agent-{label}.scope"}


class _RenamedIdentity:
    def __init__(self, session_id="sid-1", project_name="proj"):
        self.session_id, self.project_name = session_id, project_name


def test_a_rename_carries_the_record_and_the_layout(monkeypatch, tmp_path):
    """The rename is three writes, and the two after the owner are corrections to
    documents that would otherwise name something nothing holds.
    """
    owner = _RenamingOwner()
    monkeypatch.setattr(fleet_api, "OwnerClient", lambda *a, **k: owner)
    monkeypatch.setattr(fleet_api, "discover_agent", lambda pid: _RenamedIdentity())

    roster_path = tmp_path / "roster.json"
    roster_path.write_text(json.dumps({"version": 1, "projects": {"proj": {"sid-1": {
        "session_id": "sid-1", "label": "old", "cwd": "/tmp", "project": "proj",
        "kind": "interactive", "first_seen": 1.0, "last_seen": 2.0}}}}))
    layout_path = tmp_path / "layout.json"
    layout_path.write_text(json.dumps({
        "version": 3, "groups": [], "parked": [], "ungrouped_order": [],
        "splits": {"dock:agent:old": 480},
        "docks": {"proj": [{"kind": "agent", "id": "old", "edge": "right"}]},
        "docks_legacy": []}))
    monkeypatch.setattr(fleet_api.roster, "default_roster_path", lambda: str(roster_path))
    monkeypatch.setattr(fleet_api.fleet_layout, "default_layout_path", lambda: str(layout_path))

    answer = fleet_api.fleet_rename_agent("old", fleet_api.RenameAgentBody(new_label="new"))

    assert owner.asked == [("old", "new")]
    assert answer["renamed_from"] == "old" and answer["agent"]["label"] == "new"
    assert answer["carried"] == {"record": 1, "docked": 1, "splits": 1, "agent_order": 0}

    stored = json.loads(roster_path.read_text())
    assert stored["projects"]["proj"]["sid-1"]["label"] == "new"
    laid = json.loads(layout_path.read_text())
    assert laid["docks"]["proj"] == [{"kind": "agent", "id": "new", "edge": "right"}]
    assert laid["splits"] == {"dock:agent:new": 480}, (
        "the width is keyed on the label too; a panel that moves but silently "
        "resizes reads as the screen deciding"
    )


def test_a_rename_the_owner_refuses_is_a_409_and_writes_nothing(monkeypatch, tmp_path):
    class _Refusing:
        def rename(self, label, new_label):
            raise OwnerClientError("new is already held here (pid 9)")

    monkeypatch.setattr(fleet_api, "OwnerClient", lambda *a, **k: _Refusing())
    monkeypatch.setattr(fleet_api, "discover_agent",
                        lambda pid: pytest.fail("a refused rename must resolve nothing"))
    monkeypatch.setattr(fleet_api.roster, "relabel",
                        lambda *a, **k: pytest.fail("a refused rename must not write the record"))
    monkeypatch.setattr(fleet_api.fleet_layout, "relabel_dock",
                        lambda *a, **k: pytest.fail("a refused rename must not write the layout"))
    with pytest.raises(HTTPException) as excinfo:
        fleet_api.fleet_rename_agent("one", fleet_api.RenameAgentBody(new_label="new"))
    assert excinfo.value.status_code == 409
    assert "already held" in str(excinfo.value.detail)


def test_an_unreachable_owner_is_503_rather_than_a_rename_that_did_not_happen(monkeypatch):
    class _Down:
        def rename(self, label, new_label):
            raise OwnerUnavailable("the agent owner is not running")

    monkeypatch.setattr(fleet_api, "OwnerClient", lambda *a, **k: _Down())
    with pytest.raises(HTTPException) as excinfo:
        fleet_api.fleet_rename_agent("one", fleet_api.RenameAgentBody(new_label="new"))
    assert excinfo.value.status_code == 503


def test_a_rename_that_happened_is_not_reported_as_a_failure_by_a_later_write(monkeypatch):
    """The agent HAS been renamed by then. Answering with an error would tell the
    reader the opposite of what is true, and invite a retry of a done act.
    """
    monkeypatch.setattr(fleet_api, "OwnerClient", lambda *a, **k: _RenamingOwner())
    monkeypatch.setattr(fleet_api, "discover_agent", lambda pid: _RenamedIdentity())
    monkeypatch.setattr(fleet_api.roster, "relabel",
                        lambda *a, **k: (_ for _ in ()).throw(OSError("read-only file system")))
    monkeypatch.setattr(fleet_api.fleet_layout, "relabel_dock",
                        lambda *a, **k: (_ for _ in ()).throw(OSError("read-only file system")))

    answer = fleet_api.fleet_rename_agent("old", fleet_api.RenameAgentBody(new_label="new"))

    assert answer["agent"]["label"] == "new"
    assert answer["carried"] == {"record": 0, "docked": 0, "splits": 0}, (
        "what did NOT get carried must be visible, not implied by silence"
    )


def test_an_agent_with_no_session_id_renames_and_says_the_record_kept_the_old_name(monkeypatch):
    monkeypatch.setattr(fleet_api, "OwnerClient", lambda *a, **k: _RenamingOwner())
    monkeypatch.setattr(fleet_api, "discover_agent", lambda pid: _RenamedIdentity(session_id=None))
    monkeypatch.setattr(fleet_api.roster, "relabel",
                        lambda *a, **k: pytest.fail("there is no session to relabel"))
    monkeypatch.setattr(fleet_api.fleet_layout, "relabel_dock", lambda *a, **k: {"docked": 0, "splits": 0})

    answer = fleet_api.fleet_rename_agent("old", fleet_api.RenameAgentBody(new_label="new"))
    assert answer["carried"]["record"] == 0


def test_the_listing_records_the_labels_it_already_fetched(monkeypatch):
    """AC-13 at the wiring level, and the ordering that makes it possible: the
    record cannot be written before the owner has been asked what it holds.
    """
    seen = {}

    def _fake_record(agents, *, labels=None, **kw):
        seen["labels"] = labels
        return {"added": 0, "updated": 0, "skipped": 0, "pruned": 0}

    monkeypatch.setattr(fleet_api.roster, "record", _fake_record)
    fleet_api._record_roster([], {11: {"label": "chosen", "pid": 11}, 12: {"pid": 12}})
    assert seen["labels"] == {11: "chosen"}, "an owned agent with no label contributes none"


def test_an_unreachable_owner_is_not_flattened_into_holding_nothing(monkeypatch):
    """`None` and `{}` are different facts, and only one of them means an agent
    has no framework name. Flattening would let one dead socket erase every
    recorded label on the next poll.
    """
    seen = {}
    monkeypatch.setattr(fleet_api.roster, "record",
                        lambda agents, *, labels=None, **kw: seen.update(labels=labels))
    fleet_api._record_roster([], None)
    assert seen["labels"] is None


# --------------------------------------------------------------------------- #
# one identity per agent — AC-11's precondition, and the collision measured on
# 2026-08-21
# --------------------------------------------------------------------------- #

class _Discovered:
    def __init__(self, pid, name, session_id=None):
        self.pid, self.name, self.session_id = pid, name, session_id
        self.project_name = self.project_root = self.cwd = "/p"
        self.branch = self.session_log = self.record = None
        self.binding_confirmed, self.sources, self.kind = True, [], "interactive"
        self.sources_missing = []


def test_a_held_agent_is_called_what_the_framework_calls_it():
    payload = fleet_api._agent_payload(
        _Discovered(11, "proj-c6"), _State(), {11: {"label": "the-name-a-person-chose"}},
    )
    assert payload["name"] == "the-name-a-person-chose"
    assert payload["terminal_label"] == "the-name-a-person-chose"
    assert payload["runtime_name"] == "proj-c6", "the runtime's name is kept, under a name that says whose it is"


def test_an_agent_the_framework_does_not_hold_keeps_the_runtime_name(monkeypatch):
    monkeypatch.setattr(fleet_api.fleet_scopes, "scope_of", lambda pid: None)
    payload = fleet_api._agent_payload(_Discovered(12, "proj-ab"), _State(), {})
    assert payload["population"] == "foreign"
    assert payload["name"] == "proj-ab", "it is the only name there is"


def test_an_unaskable_owner_does_not_leave_an_agent_nameless(monkeypatch):
    payload = fleet_api._agent_payload(_Discovered(13, "proj-de"), _State(), None)
    assert payload["population"] == "unknown"
    assert payload["name"] == "proj-de"


def test_no_agents_displayed_name_can_be_another_agents_terminal_label(monkeypatch):
    """The collision measured 2026-08-21: pid 54272 was NAMED `set-core-33`
    while pid 43704's terminal LABEL was `set-core-33`. Two agents, one string,
    and every control keys on the label — so a person clicking the name they can
    see acts on the other agent.
    """
    monkeypatch.setattr(fleet_api.fleet_scopes, "scope_of", lambda pid: None)
    owned = {43704: {"label": "set-core-33"}}
    payloads = [
        fleet_api._agent_payload(_Discovered(43704, "set-core-30"), _State(), owned),
        fleet_api._agent_payload(_Discovered(54272, "set-core-33"), _State(), owned),
    ]
    labels = {p["terminal_label"] for p in payloads if p["terminal_label"]}
    payloads = [fleet_api._disambiguate(p, labels) for p in payloads]
    clashing = [p["pid"] for p in payloads if p["name"] in labels and p["terminal_label"] != p["name"]]
    assert clashing == [], f"agents {clashing} are displayed under another agent's terminal label"
    # Moved, not hidden: an agent with no name is worse than one with an awkward
    # name, and the pid is the one thing that cannot collide.
    foreign = next(p for p in payloads if p["pid"] == 54272)
    assert foreign["name"] == "set-core-33 (pid 54272)" and foreign["name_collides"] is True
    assert next(p for p in payloads if p["pid"] == 43704)["name"] == "set-core-33"


# --------------------------------------------------------------------------- #
# the cache field — present when measured, ABSENT when not
# --------------------------------------------------------------------------- #
#
# The absent case is the one that matters. A seat with no transcript rendered as
# a zero-token expired cache reads as "cold, cheap to restart", which is the
# opposite of "never measured" — and nothing about it looks wrong on screen.


def _agent_with_transcript(tmp_path, *, tokens=141_403, minutes_ago=5):
    """An agent whose session_log is a real transcript with one usage record."""
    import json as _json
    from datetime import datetime, timedelta, timezone

    when = datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)
    log = tmp_path / "session.jsonl"
    log.write_text(_json.dumps({
        "timestamp": when.isoformat().replace("+00:00", "Z"),
        "type": "assistant",
        "message": {
            "model": "claude-opus-5",
            "usage": {
                "cache_read_input_tokens": tokens - 1_403,
                "cache_creation_input_tokens": 1_403,
                "cache_creation": {"ephemeral_1h_input_tokens": 1_403,
                                   "ephemeral_5m_input_tokens": 0},
            },
        },
    }) + "\n", encoding="utf-8")
    agent = _Agent(7)
    agent.session_log = str(log)
    return agent


def test_a_measured_seat_carries_its_cache_state(tmp_path):
    payload = fleet_api._agent_payload(_agent_with_transcript(tmp_path), _State(), {})
    cache = payload["cache"]
    assert cache["tokens"] == 141_403
    assert cache["ttl_seconds"] == 3600
    assert cache["model"] == "claude-opus-5"
    assert cache["rewrite_usd"] == pytest.approx(1.414, abs=1e-3)
    assert cache["cold"] is False
    assert 0.0 < cache["cooled"] < 1.0


def test_an_unmeasured_seat_omits_the_KEY_not_just_the_value(tmp_path):
    """`"cache" not in payload`, never `payload["cache"] is None`.

    An omitted key cannot be mistaken for a measured emptiness by a consumer
    that forgot the convention — and there is no convention to forget.
    """
    payload = fleet_api._agent_payload(_Agent(7), _State(), {})
    assert "cache" not in payload


def test_an_expired_cache_is_cold_and_still_carries_its_price(tmp_path):
    """The price is what the tab shows once it is cold, so it must survive
    expiry rather than being dropped with the countdown."""
    agent = _agent_with_transcript(tmp_path, minutes_ago=180)
    cache = fleet_api._agent_payload(agent, _State(), {})["cache"]
    assert cache["cold"] is True
    assert cache["cooled"] == 1.0
    assert cache["seconds_remaining"] == 0.0
    assert cache["rewrite_usd"] > 0


def test_both_payload_builders_report_the_same_cache(tmp_path):
    """The list payload and the single-agent route build their bodies
    separately. Two computations of one fact is two chances to disagree, which
    is why both call the same helper — asserted, because 'they call the same
    helper' is exactly the kind of claim that stops being true.

    The helper is now `_cache_and_context_payload`, which carries the context
    fill alongside the cache. The guarantee is UNCHANGED in kind and wider in
    scope: the two marks share an input, so reading it twice would let them
    describe different requests. Hence the second assertion — one read, not two.
    """
    import inspect

    source = inspect.getsource(fleet_api)
    assert source.count("**_cache_and_context_payload(agent),") == 2
    # The shared helper reads the transcript exactly once. Without this, the
    # rename above could be satisfied by a helper that calls `_cache_payload`
    # twice, which is the disagreement this test exists to prevent.
    assert source.count("cache_block = _cache_payload(agent)") == 1


# --------------------------------------------------------------------------- #
# The attention axis in the envelope — `fleet-input-attention`
# --------------------------------------------------------------------------- #

def test_the_agent_payload_carries_the_attention_axis():
    payload = fleet_api._agent_payload(
        _Agent(7),
        _State(attention="input", input_wait_seconds=240.0, runtime_status="idle"),
        {},
    )
    assert payload["attention"] == "input"
    assert payload["input_wait_seconds"] == 240.0
    assert payload["runtime_status"] == "idle"
    assert payload["background_running"] is False


def test_an_unmeasured_agent_carries_a_null_duration_rather_than_a_zero():
    """A zero would sort with the fresh waits and colour with the calm ones. The
    key is present and null, which is the shape that lets the surface tell "not
    waiting" from "we could not look"."""
    payload = fleet_api._agent_payload(_Agent(7), _State(), {})
    assert payload["attention"] == "unmeasured"
    assert payload["input_wait_seconds"] is None
    assert "input_wait_seconds" in payload


def test_the_attention_tally_counts_every_class_and_names_what_it_could_not():
    states = {
        1: _State(attention="working"),
        2: _State(attention="input", input_wait_seconds=20.0),
        3: _State(attention="input", input_wait_seconds=400.0),
        4: _State(attention="background"),
        5: _State(attention="hibernating"),   # a class no bucket counts
    }
    tally = fleet_api._attention_tally(states)
    assert tally["working"] == 1 and tally["input"] == 2 and tally["background"] == 1
    assert tally["unbucketed"] == 1
    # The MAXIMUM, not an average: one busy agent must not vouch for a fleet
    # whose others have stopped.
    assert tally["worst_input_wait_seconds"] == 400.0


def test_the_worst_wait_is_absent_when_nobody_is_waiting():
    tally = fleet_api._attention_tally({1: _State(attention="working")})
    assert tally["worst_input_wait_seconds"] is None


# --------------------------------------------------------------------------- #
# The origin the engine records — work-cycle-run-visibility §2
# --------------------------------------------------------------------------- #

def test_the_engine_is_told_who_asked_not_which_surface_relayed_it(monkeypatch):
    """The finding this task exists for.

    Measured 2026-08-29: the route passed the literal `fleet-surface` as
    `--started-by` for every run, so the engine's own record could never answer
    *which agent started this*. The requester travelled to the OWNER instead,
    where it lives only as long as that process does.
    """
    import set_orch.api.fleet as mod

    seen = {}

    class _Owner:
        def start(self, **kw):
            seen.update(kw)
            return {"label": kw["label"], "pid": 1}

    monkeypatch.setattr(mod, "_known_roots", lambda: {"/tmp"})
    monkeypatch.setattr(mod, "OwnerClient", lambda: _Owner())
    monkeypatch.setattr(mod.os.path, "realpath", lambda p: "/tmp")
    monkeypatch.setattr(mod.os.path, "isdir", lambda p: True)

    mod.fleet_start_unit(mod.StartUnitBody(
        change="c", cwd="/tmp", seat="set-core#abc", requested_by="set-core#deadbeef"))
    argv = seen["argv"]
    assert argv[argv.index("--started-by") + 1] == "set-core#deadbeef"
    assert "fleet-surface" not in argv

    # …and with nobody identified, naming the mechanism is the honest answer.
    # Inventing a seat here would be worse than saying which surface asked.
    seen.clear()
    mod.fleet_start_unit(mod.StartUnitBody(change="c", cwd="/tmp", seat="set-core#abc"))
    argv = seen["argv"]
    assert argv[argv.index("--started-by") + 1] == "fleet-surface"


# --------------------------------------------------------------------------- #
# The work-cycle read surface — work-cycle-run-visibility §5
# --------------------------------------------------------------------------- #

def test_the_stream_terminator_matches_the_engine_s_own():
    """SECOND COPY across the D10 seam, guarded rather than promised.

    A renamed terminator would make every finished recording read as truncated —
    silently, because a missing marker and an unfinished run look the same.
    """
    import set_orch.api.fleet as mod
    from set_workcycle.runner import StreamSink

    assert mod._STREAM_TERMINATOR == StreamSink.TERMINATOR


def _wc_tree(tmp_path, runs=None, stream=None):
    import json as _json
    from set_orch.fleet import purpose as fp

    d = tmp_path / fp.RUN_STATE_REL / "demo"
    d.mkdir(parents=True)
    for name, rec in (runs or {}).items():
        (d / f"{name}.json").write_text(_json.dumps(rec))
    if stream is not None:
        (d / "u1.stream.jsonl").write_text(stream)
    return tmp_path


def test_a_missing_engine_does_not_empty_the_screen(tmp_path, monkeypatch):
    """The rule this endpoint exists to keep: a missing capability is not missing data."""
    import set_orch.api.fleet as mod
    from set_orch.fleet import workcycle_plan as wcp

    root = _wc_tree(tmp_path, runs={"u1": {"unit_id": "u1", "change": "demo", "pid": 0}})
    wcp.clear_cache()
    monkeypatch.setattr(wcp, "_run", lambda argv: (_ for _ in ()).throw(FileNotFoundError()))

    got = mod.fleet_work_cycle(cwd=str(root))
    assert got["engine"]["available"] is False
    assert "not installed" in got["engine"]["reason"]
    # `adopted` is UNKNOWN, never False — nobody measured the project.
    assert got["adopted"] is None
    # …and the recorded run is still there.
    assert [r["unit_id"] for r in got["runs"]] == ["u1"]


def test_changes_are_listed_with_the_engine_s_own_reason_when_not_runnable(tmp_path, monkeypatch):
    import json as _json
    import set_orch.api.fleet as mod
    from set_orch.fleet import workcycle_plan as wcp

    root = _wc_tree(tmp_path)
    wcp.clear_cache()

    def fake(argv):
        if "--change" not in argv:
            return 0, _json.dumps({"adopted": True, "changes_dir": "openspec/changes",
                                   "changes": ["demo"]}), ""
        return 1, _json.dumps({"adopted": True, "selected": None,
                               "reasons": {"2": "blocked by 1 [declared]"}}), ""

    monkeypatch.setattr(wcp, "_run", fake)
    got = mod.fleet_work_cycle(cwd=str(root))
    assert got["adopted"] is True
    one = got["changes"][0]
    assert one["change"] == "demo"
    assert one["runnable"] is False
    assert one["reasons"] == {"2": "blocked by 1 [declared]"}


def test_a_recording_says_whether_it_is_complete(tmp_path):
    import set_orch.api.fleet as mod
    from set_workcycle.runner import StreamSink

    root = _wc_tree(
        tmp_path, runs={"u1": {"unit_id": "u1", "change": "demo"}},
        stream='{"type":"a"}\n{"type":"' + StreamSink.TERMINATOR + '","events":1}\n')
    got = mod.fleet_work_cycle_stream(cwd=str(root), change="demo", unit_id="u1")
    assert got["kind"] == "recording"
    assert got["complete"] is True
    assert got["total"] == 1
    assert [e["type"] for e in got["events"]] == ["a"]


def test_a_truncated_recording_is_not_reported_as_complete(tmp_path):
    import set_orch.api.fleet as mod

    root = _wc_tree(tmp_path, runs={"u1": {"unit_id": "u1", "change": "demo"}},
                    stream='{"type":"a"}\n{"type":"b"}\n')
    got = mod.fleet_work_cycle_stream(cwd=str(root), change="demo", unit_id="u1")
    assert got["complete"] is False
    assert got["total"] == 2


def test_no_stream_at_all_is_its_own_answer(tmp_path):
    import set_orch.api.fleet as mod
    from fastapi import HTTPException

    root = _wc_tree(tmp_path, runs={"u1": {"unit_id": "u1", "change": "demo"}})
    with pytest.raises(HTTPException) as exc:
        mod.fleet_work_cycle_stream(cwd=str(root), change="demo", unit_id="u1")
    assert exc.value.status_code == 404
    assert exc.value.detail["error"] == "no-stream"


def test_a_unit_id_cannot_reach_outside_the_project(tmp_path):
    import set_orch.api.fleet as mod
    from fastapi import HTTPException

    root = _wc_tree(tmp_path, runs={"u1": {"unit_id": "u1", "change": "demo"}})
    # ⚠ Enough `..` to actually LEAVE. Written with two first, and it did not
    # escape — `set/runtime/work-cycle/../../x` lands back inside the project —
    # so the test passed the containment check and failed on a 404, proving
    # nothing about the guard. A traversal test has to traverse.
    with pytest.raises(HTTPException) as exc:
        mod.fleet_work_cycle_stream(cwd=str(root), change="../../../../../../etc",
                                    unit_id="passwd")
    assert exc.value.status_code == 400
    assert "not in this project" in exc.value.detail

    # And the near miss stays a near miss: a name with `..` that resolves back
    # inside is not refused, it simply has no stream.
    with pytest.raises(HTTPException) as exc2:
        mod.fleet_work_cycle_stream(cwd=str(root), change="../../inside", unit_id="x")
    assert exc2.value.status_code == 404


def test_a_repeating_forecast_failure_warns_once_per_window_b310(caplog):
    """B-310: 5 444 identical warnings in six hours evicted the incident's start from the journal."""
    import logging as _logging
    from set_orch.api import fleet as _f
    _f._forecast_warned.clear()
    with caplog.at_level(_logging.DEBUG, logger=_f.logger.name):
        for t in (0, 1, 2, 3):
            _f._forecast_failed("ImportError", now=t)
        _f._forecast_failed("OSError", now=4)          # another class is news at once
        _f._forecast_failed("ImportError", now=301)    # the window passed: warn, with the count
    warns = [r.getMessage() for r in caplog.records
             if r.levelname == "WARNING" and "forecast not computed" in r.getMessage()]
    assert warns == [
        "fleet api: desk close forecast not computed (ImportError)",
        "fleet api: desk close forecast not computed (OSError)",
        "fleet api: desk close forecast not computed (ImportError); 3 more since the last warning",
    ]


def test_mutating_fleet_routes_and_ws_reject_foreign_origin_b448():
    """B-448: every mutating /api/fleet/* route and /ws/fleet/* WebSocket refuses foreign Origin."""
    import re
    from fastapi.testclient import TestClient
    from starlette.websockets import WebSocketDisconnect
    from set_orch.server import create_app

    app = create_app()
    client = TestClient(app)
    foreign = {"Origin": "https://evil.example"}

    def _fill(path: str) -> str:
        return re.sub(r"\{([^}:]+)(?::[^}]+)?\}", lambda m: "999999" if m.group(1) == "pid" else "dummy", path)

    checked_http = 0
    checked_ws = 0
    for route in app.routes:
        path = getattr(route, "path", "") or ""
        methods = getattr(route, "methods", None)
        if methods is not None and (path == "/api/fleet" or path.startswith("/api/fleet/")):
            for method in sorted(methods - {"GET", "HEAD", "OPTIONS"}):
                resp = client.request(method, _fill(path), json={}, headers=foreign)
                assert resp.status_code == 403, f"{method} {path} returned {resp.status_code} instead of 403"
                checked_http += 1
        elif methods is None and (path == "/ws/fleet" or path.startswith("/ws/fleet/")):
            with pytest.raises(WebSocketDisconnect) as exc:
                with client.websocket_connect(_fill(path), headers=foreign):
                    pass
            assert exc.value.code == 1008, f"WS {path} closed with {exc.value.code} instead of 1008"
            checked_ws += 1

    assert checked_http >= 40, f"expected >=40 mutating /api/fleet/* routes, found {checked_http}"
    assert checked_ws >= 1, f"expected >=1 /ws/fleet/* WebSocket routes, found {checked_ws}"

    # Local dev origin (localhost -> 127.0.0.1) passes origin check, and headerless CLI calls pass.
    assert client.post(
        "/api/fleet/agents",
        json={},
        headers={"Origin": "http://localhost:5173", "Host": "127.0.0.1:7400"},
    ).status_code == 422
    assert client.post("/api/fleet/agents", json={}).status_code == 422
    # Safe GET routes are not blocked by the fleet same-origin middleware.
    assert client.get("/api/fleet/owner", headers=foreign).status_code != 403
