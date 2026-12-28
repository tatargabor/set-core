"""Fleet API — the agent sessions running on this machine.

    GET  /api/fleet/agents             — every live agent, its project, and its measured state
    GET  /api/fleet/agents/{pid}/state — one agent's measured state, without the fleet
    GET  /api/fleet/agents/{pid}/log   — the raw conversation of one agent (design §5.8)
    GET  /api/fleet/owner              — whether an agent can be started at all
    POST /api/fleet/agents             — start one BARE session, through the agent owner (5.8)
    POST /api/fleet/units              — start a WORK UNIT, through the engine's one command (5.10)
    POST /api/fleet/agents/{label}/stop — stop one this framework started
    POST /api/fleet/agents/{pid}/instruct — address one instruction, and say what became of it
    GET  /api/fleet/waiters            — waiter processes, and which of them are orphaned
    GET  /api/fleet/waiting-on-you     — what waits on the owner, four sources measured apart
    POST /api/fleet/waiters/{pid}/remove — stop ONE named orphan; no bulk form exists
    GET  /api/fleet/layout             — the hand-made arrangement, joined to what exists
    PUT  /api/fleet/layout             — replace it, refusing a stale write
    WS   /ws/fleet/agents/{label}/terminal — the terminal, both directions (5.3, 6.4)

⚠ Route ordering matters and is not cosmetic (finding CB-16). The dashboard
already serves a large `/api/{project}/...` family, and FastAPI resolves routes
in registration order, so a wildcard registered first would swallow
`/api/fleet/...` and answer it as a project named "fleet". This router is
therefore included **before** the project routers in `api/__init__.py`, and the
unit test `test_fleet_api.py` fails if that ordering is lost.

Nothing derived from a session's *content* is returned or logged — only its
identity, its project, and a state derived from structure (which tool is
outstanding, how long the log has been quiet). The confidentiality boundary in
CLAUDE.md is a persistence boundary, and this endpoint persists nothing at all.
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
import logging
import os
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict

from ..fleet import discover_agents, discover_projects, read_state
from ..fleet.awaiting import awaiting_for
from ..fleet.discovery import (
    discover_agent, live_session_ids, parent_seat, read_messaging_projects,
    unbound_agy_live,
    resolve_project,
)
from ..fleet import scopes as fleet_scopes
from ..fleet import tmux_view as fleet_tmux_view
from ..fleet import trust_prompt as fleet_trust_prompt
from ..fleet import close_record
from ..fleet import mandate as fleet_mandate
from ..fleet import cards as fleet_cards
from ..fleet import requester as fleet_requester
from ..fleet import work_close
from ..fleet import desk as fleet_desk
from ..fleet import engagement as fleet_engagement
from ..fleet import drafts as fleet_drafts
from ..fleet import instruct as fleet_instruct
from ..fleet import channels as fleet_channels_mod
from ..fleet import purpose as fleet_purpose
from ..fleet import stage as fleet_stage
from ..fleet import capabilities as fleet_caps
from ..fleet.conversation import read_conversation
from ..fleet.cache_heat import read_cache_heat
from ..fleet.context_fill import context_payload
from ..fleet import workcycle_plan as wc_plan
from ..fleet import layout as fleet_layout
from ..fleet import state as attention_state
from ..fleet import roster
from ..fleet import restore as fleet_restore
from ..fleet.discovery import live_session_ids as fleet_live_session_ids
from ..fleet.layout import LayoutConflict
from .. import routing
from ..providers import config as providers_config
from ..providers.resolver import resolve as providers_resolve
from ..providers.errors import ProviderError
from ..fleet.owner_client import (
    OwnerClient, OwnerClientError, OwnerStream, OwnerUnavailable,
)
from .helpers import _load_projects, list_worktree_locations
from .project_status import _cached_query
from ..project_status import resolve_status_config as _status_config

logger = logging.getLogger(__name__)

#: Bumped by every request on this router that is not a read. The polled listing keeps the
#: number it STARTED under and is not reused once the number moved: an answer computed before
#: a start, a stop or a rename must not be served after it (review of 3230e3e1, 2026-12-07).
_listing_generation = 0
_SAFE_METHODS = ("GET", "HEAD", "OPTIONS")


def _fleet_changed() -> None:
    global _listing_generation
    _listing_generation += 1


class _ChangeNotingRoute(APIRoute):
    """Marks the fleet as changed before AND after a request that is not a read.

    Before, so a listing that starts while the handler runs is not reused afterwards; after and
    before the response leaves, so the caller's own next poll cannot be answered from the past.
    """

    def get_route_handler(self):
        handler = super().get_route_handler()

        async def noting(request: Request):
            if request.method in _SAFE_METHODS:
                return await handler(request)
            _fleet_changed()
            try:
                return await handler(request)
            finally:
                _fleet_changed()

        return noting


router = APIRouter(route_class=_ChangeNotingRoute)


def _owned_by_pid() -> Optional[Dict[int, Dict[str, Any]]]:
    """What the owner is holding, keyed by pid — or None when it cannot be asked.

    `None` is the important value and it is not the same as `{}`. An empty
    mapping means the owner answered and holds nothing; `None` means nobody
    answered, and the difference decides what the surface may say. Reporting
    every agent as `foreign` because the owner is down would be true by accident
    and false as a claim — the framework may well have started one.
    """
    try:
        return {a["pid"]: a for a in OwnerClient().list_agents() if a.get("pid")}
    except OwnerClientError as exc:
        logger.debug("fleet api: the owner could not be asked what it holds: %s", exc)
        return None


def _descendants_index(agents, owned) -> Dict[str, List[int]]:
    """seat → the pids started BY that seat, from what was recorded at start time.

    Built from `requested_by`, which the owner records in the act of starting —
    the only moment the relation exists. The process tree cannot answer it:
    measured, **0 of 23** live agents had an agent ancestor, and an agent this
    surface starts has the OWNER (a plain python process) as its parent with
    systemd above it, so no walk will ever find which agent asked for it.
    """
    index: Dict[str, List[int]] = {}
    for a in agents:
        who = (owned or {}).get(a.pid, {}).get("requested_by")
        if who:
            index.setdefault(str(who), []).append(a.pid)
    return index


def _context_payload(cache_block: Dict[str, Any]) -> Dict[str, Any]:
    """How full this seat's context window is — a SIBLING of `cache`, not a field on it.

    `cache` answers "what does a keystroke cost here" and drives the cache-heat
    marks. Context fill is a different question that happens to share an input,
    and overloading `cache` would couple two marks that must be able to change
    independently.

    Unlike `_cache_payload`, this always returns its key: an agent that could not
    be measured has to be COUNTABLE on the header, and an absent key cannot be
    counted — it looks exactly like an agent that is not there.
    """
    return context_payload(cache_block.get("cache"))


def _cache_and_context_payload(agent) -> Dict[str, Any]:
    """Both marks, from ONE read of the transcript.

    They share an input, so they are produced together: reading the cache twice
    would let the two marks describe different requests, and every payload that
    carries one carries the other.
    """
    cache_block = _cache_payload(agent)
    return {**cache_block, **_context_payload(cache_block)}


def _cache_payload(agent) -> Dict[str, Any]:
    """The seat's prompt-cache state, or nothing at all.

    Returns a dict to be splatted into a payload, so an unmeasured seat omits
    the key rather than carrying a null: a consumer of this API can then tell
    "not measured" from "measured as empty" without a convention to remember.

    `cooled` and `cold` are computed HERE rather than on the surface. They are a
    function of the clock, and a browser's clock is not this machine's — a tab
    computing its own expiry from a timestamp would be able to disagree with the
    ordering PM mode does from the same record.
    """
    heat = read_cache_heat(agent.session_log)
    if heat is None:
        return {}
    return {"cache": {
        "started_at": heat.started_at.isoformat(),
        "tokens": heat.tokens,
        "ttl_seconds": heat.ttl_seconds,
        "model": heat.model,
        # None when the model is not in the price table. The surface shows the
        # token count instead — never a figure derived from another model.
        "rewrite_usd": heat.rewrite_usd,
        "seconds_remaining": round(heat.seconds_remaining(), 1),
        "cooled": round(heat.cooled_fraction(), 4),
        "cold": heat.is_cold(),
    }}


#: "The caller did not ask about mandates" — distinct from None, which means the
#: store was asked and could not be read. A payload built without the question
#: carries neither a mandate nor a reason for its absence.
_MANDATES_NOT_ASKED = object()


def _mandates_for_listing() -> Optional[Dict[str, Dict[str, Any]]]:
    """Every mandate record, read once per listing — or None when the store is unreadable."""
    try:
        return fleet_mandate.MandateStore().all()
    except fleet_mandate.MandateStoreUnreadable:
        return None
    except OSError as exc:
        logger.warning("fleet api: the mandate store could not be read (%s)", type(exc).__name__)
        return None


#: mandate id -> when a listing last held its agent. In memory: after a restart it is unknown.
_MANDATE_SEEN: Dict[str, float] = {}


def _settle_mandates(grouped: List[Dict[str, Any]],
                     mandates: Optional[Dict[str, Dict[str, Any]]],
                     read_at: Optional[float] = None) -> None:
    """The two writes a listing owes the mandate store, made only when something changed.

    A session id the record does not list yet is appended, and a started mandate whose
    agent is no longer in the listing is ended. Both are decided from the records already
    in memory, so an unchanged fleet costs the store nothing — this route is polled.
    """
    if mandates is None:
        return
    alive: Dict[str, Optional[str]] = {}
    taken: Dict[str, float] = {}
    now = time.time()
    for group in grouped:
        for row in group.get("agents") or []:
            held = row.get("mandate")
            if held:
                alive[held["id"]] = row.get("session_id")
                typed_at = work_close.typed_after_brief(row, now)
                if typed_at is not None and not mandates[held["id"]].get("operator_at"):
                    taken[held["id"]] = typed_at
    try:
        store = fleet_mandate.MandateStore()
        for mandate_id, typed_at in taken.items():
            store.mark_operator(mandate_id, typed_at)
        for mandate_id, session_id in alive.items():
            if session_id and session_id not in mandates[mandate_id]["session_ids"]:
                store.observe_session(mandate_id, session_id)
        gone = [r for r in mandates.values()
                if r["ended"] is None and r["source"] == "start" and r["id"] not in alive]
        if gone:
            # The unit is measured before a mandate is ended: a listing that missed a live
            # agent is a gap, not an absence (fleet-engagement-takeover, measurements M0).
            store.end_missing(alive.keys(), unit_alive=fleet_mandate.unit_alive,
                              closing_for=lambda record, at: close_record.build(
                                  "ended", mandate=record, now=at,
                                  alive_at=_MANDATE_SEEN.get(record["id"])))
        # Kept for an agent that is missing and not ended: a gap in one listing is not its end.
        for known in list(_MANDATE_SEEN):  # listings run in parallel threads
            if known not in mandates or mandates[known].get("ended"):
                _MANDATE_SEEN.pop(known, None)
        for held_id in alive:
            _MANDATE_SEEN[held_id] = max(read_at or now, _MANDATE_SEEN.get(held_id, 0.0))
    except Exception as exc:  # noqa: BLE001 — a listing must not fail on its bookkeeping
        logger.warning("fleet api: the mandate store was not updated (%s)", type(exc).__name__)


#: fleet-close-record: the fleet-started agents with no mandate seen in the last listing.
_GONE_WATCH = close_record.GoneWatch()


def _settle_unmandated(grouped: List[Dict[str, Any]], read_at: Optional[float] = None) -> None:
    """Record a closing record for every agent with no mandate that is measured gone."""
    try:
        rows = [row for group in grouped for row in (group.get("agents") or [])]
        from ..fleet import scopes
        gone = _GONE_WATCH.observe(rows, unit_alive=fleet_mandate.unit_alive,
                                   unit_of=scopes.unit_name, now=read_at)
        if not gone:
            return
        seats = close_record._read_seats()
        store = close_record.CloseStore()
        for info in gone:
            if info["reason"] == "gone":
                cause = close_record.measure_cause(unit=info["unit"],
                                                   agent_started_at=info.get("first_seen"),
                                                   alive_at=info.get("last_seen"),
                                                   ended_at=time.time())
            else:
                # Closed on request (stopped, idle-close): the request IS the cause.
                cause = close_record.value({"cause": f"closed-on-request:{info['reason']}"})
            record = close_record.build(info["reason"], session_id=info["session_id"],
                                        seats=seats, engagements=None, cause=cause)
            try:
                store.add(label=info["label"], project=info["project"], cwd=info["cwd"],
                          record=record)
            except Exception as exc:  # noqa: BLE001 — hand it back, so the next round retries
                logger.warning("fleet api: close of %s not written (%s); retried next round",
                               info["label"], type(exc).__name__)
                _GONE_WATCH.requeue(info)
    except Exception as exc:  # noqa: BLE001 — a listing must not fail on its bookkeeping
        logger.warning("fleet api: closes of agents with no mandate not recorded (%s)",
                       type(exc).__name__)


#: B-310: a broken process logged this warning 5 444 times in six hours (every listing), and with
#: the discovery line it evicted the start of the incident from the journal. One WARNING per
#: exception class per window; the repeats go to DEBUG and are counted into the next WARNING.
FORECAST_WARN_WINDOW_S = 300.0
_forecast_warned: Dict[str, List[float]] = {}  # class -> [last warning at, repeats since]


def _forecast_failed(cls: str, now: Optional[float] = None) -> None:
    now = time.monotonic() if now is None else now
    last = _forecast_warned.get(cls)
    if last is not None and now - last[0] < FORECAST_WARN_WINDOW_S:
        last[1] += 1
        logger.debug("fleet api: desk close forecast not computed (%s), repeat", cls)
        return
    repeats = int(last[1]) if last else 0
    _forecast_warned[cls] = [now, 0]
    logger.warning("fleet api: desk close forecast not computed (%s)%s", cls,
                   f"; {repeats} more since the last warning" if repeats else "")


def _attach_desk_forecasts(grouped: List[Dict[str, Any]]) -> None:
    """`desk_close` on each framework-held desk row: when the quiet sweep will stop it.

    The same decision the sweep makes (`fleet_desk.close_forecast`), so the countdown the tile
    shows cannot disagree with what happens. The engagement store is read once, and only when
    a desk row exists; an open engagement whose reply the bus already links is settled first,
    as the sweep does, or a desk that has answered would show no countdown until the sweep's
    next round. Anything unreadable leaves the rows without a forecast — never a countdown
    that is not going to run out.
    """
    desks = [row for group in grouped for row in group.get("agents") or []
             if (row.get("mandate") or {}).get("kind") == "desk"
             and row.get("population") == "started-here"]
    if not desks:
        return
    try:
        quiet_after = fleet_desk.quiet_seconds()
        store = fleet_engagement.EngagementStore()
        if store.list(state="open"):
            fleet_engagement.refresh(store)
    except Exception as exc:  # noqa: BLE001 — a listing must not fail on a forecast
        _forecast_failed(type(exc).__name__)
        return
    for row in desks:
        try:
            live = store.live_for_desk(str(row["mandate"].get("project")))
            asking = store.live_asked_by(row.get("seat"))
        except Exception:  # noqa: BLE001
            live, asking = None, None
        row["desk_close"] = fleet_desk.close_forecast(row, live_engagements=live, quiet_after=quiet_after,
                                                      asking=asking)


def _terminal_population(
    pid: int, owned: Optional[Dict[int, Dict[str, Any]]],
) -> tuple:
    """(population, terminal_label, scope, tmux_row) for one agent pid.

    Separated from `_agent_payload` so the decision can be tested on its own —
    it is the one that decides whether the screen offers a recovery that STOPS
    a scope, so it is the one that has to be held by a test.
    """
    # Three values, not two, and the third is why this is not a boolean. A
    # terminal exists only for a process the framework started and still holds
    # (task 5.2), so:
    #   started-here  the owner holds this pty; it can be typed into
    #   foreign       nobody here holds it; there is no terminal and cannot be
    #   unknown       the owner could not be asked, so we do not know which
    # Collapsing `unknown` into `foreign` would let the screen say "no terminal"
    # about an agent that has one, whenever the owner is merely restarting.
    if owned is None:
        population, terminal_label, scope = "unknown", None, None
    elif pid in owned:
        population, terminal_label = "started-here", owned[pid].get("label")
        scope = None
    else:
        # FOUR values, and the fourth is task 5.5. Measured: a pty-attached
        # agent dies with its pty holder, so an agent this framework started
        # cannot outlive its owner — but the OWNER can be restarted while a
        # scope it started is still there, and after that the agent is no longer
        # in `owned`. Reporting it `foreign` then is a false value: it says the
        # framework did not start it, when the framework did and merely lost the
        # handle. A pty master cannot be reacquired from outside, so the
        # terminal is genuinely gone — but recovery (5.11) is possible, and this
        # is exactly where it is offered.
        #
        # Asked of the PROCESS's own cgroup rather than of anything we wrote
        # down: a record of what we started is a record of our intent, and after
        # a crash the two differ precisely when it matters.
        scope = fleet_scopes.scope_of(pid)
        # A scope the owner HOLDS RIGHT NOW is not an orphan's. Measured
        # 2026-11-23: a held agent ran `tmux new-session -d …` to start a child
        # agent; the tmux server forks inside the caller's cgroup, so the child
        # sat in the PARENT's scope and was reported `orphaned` — and the offered
        # recovery stops that scope, which kills the live parent along with it.
        # The direction is the destructive one, so the held-unit check comes
        # first: such a child is somebody else's process inside our scope, which
        # is `foreign` as far as a terminal is concerned.
        held_units = {str(a.get("unit")) for a in owned.values() if a.get("unit")}
        if scope and scope in held_units:
            logger.debug(
                "fleet api: pid %s sits in held scope %s — a child of a held agent, not an orphan",
                pid, scope,
            )
            scope = None
        population = "orphaned" if scope else "foreign"
        terminal_label = None

    # A foreign agent inside tmux can still be WATCHED: the owner can hold a
    # viewer (`tmux attach-session`) on a pty of its own. The population stays
    # `foreign` — that is a statement about who started the agent, and a viewer
    # does not change it. See `fleet/tmux_view.py` for what is measured.
    tmux_row = None
    if population == "foreign":
        pane = fleet_tmux_view.pane_of(pid)
        if pane is not None:
            tmux_row = {"pane": pane.pane, "viewer": None}
            held_viewers = {
                str(a.get("label")) for a in (owned or {}).values()
                if str(a.get("label") or "").startswith(fleet_tmux_view.VIEWER_PREFIX)
            }
            # The session name costs a subprocess, so it is asked only when a
            # viewer is held at all — the common case is none.
            if held_viewers:
                session = fleet_tmux_view.session_of(pane)
                label = fleet_tmux_view.viewer_label(session) if session else None
                if label in held_viewers:
                    tmux_row["viewer"] = label
                    terminal_label = label

    return population, terminal_label, scope, tmux_row


def _agent_payload(agent, state, owned: Optional[Dict[int, Dict[str, Any]]] = None,
                   seats: Optional[Dict[str, Any]] = None,
                   purposes: Optional[List[Any]] = None,
                   descendants: Optional[Dict[str, List[int]]] = None,
                   declared: Optional[tuple] = None,
                   mandates: Any = _MANDATES_NOT_ASKED,
                   trust_prompt: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    population, terminal_label, scope, tmux_row = _terminal_population(agent.pid, owned)

    held = (owned or {}).get(agent.pid, {})
    requested_by = held.get("requested_by")
    # 7.5 / 6.9. Three fields, and `recorded` is the one that carries the
    # meaning: `provider: null` with `recorded: false` is a GAP — nobody wrote
    # down what this agent runs on — while the machine default in that slot
    # would be a claim about whose account is being billed. Only an owner that
    # HOLDS the agent can answer at all, so an orphan or a foreign agent is
    # unrecorded here too, and says so rather than guessing.
    provider_row = {
        "recorded": bool(held.get("provider_recorded")),
        "provider": held.get("provider"),
        "model": held.get("model"),
        "provenance": held.get("provenance") or {},
        "kind": held.get("kind"),
        "effort": held.get("effort"),
    }
    parent = (
        {"seat": requested_by, "source": "recorded"} if requested_by
        else parent_seat(agent.pid)
    )
    # WHY this agent exists — the mandate record, joined to the running process.
    # `mandates` is None when the store could not be read, and that is reported
    # as `unmeasured`: an unreadable store is not evidence that nobody declared
    # a goal. Nothing is derived from the label, the transcript or the focus.
    mandate_row = fleet_mandate.payload_for(
        None if mandates is _MANDATES_NOT_ASKED else mandates,
        pid=agent.pid, unit=held.get("unit") or scope,
        session_id=agent.session_id, started_here=population == "started-here",
    ) if mandates is not _MANDATES_NOT_ASKED else {"mandate": None, "absent": None, "record": None}
    mandate_record = mandate_row["record"]
    # The owner forgets who asked when it restarts; the mandate does not. Read
    # from the record only when the owner has nothing — and still a CLAIM: the
    # framework never verified it.
    if not requested_by and mandate_record and mandate_record.get("requested_by"):
        parent = {"seat": mandate_record["requested_by"], "source": "recorded"}
    prior_session_ids = tuple(mandate_record.get("session_ids") or ()) if mandate_record else ()
    return {
        "pid": agent.pid,
        "provider": provider_row,
        # ONE identity per agent, and which one depends on who named it.
        #
        # For an agent the framework holds, that is the framework's label — the
        # name a person chose and the name every control on this screen keys on:
        # the terminal socket, the stop and rename routes, the dock, the record.
        # `agent.name` is the runtime's own `nameSource: "derived"` string, which
        # is regenerated on every resume, and showing it here is how one agent's
        # displayed name came to be another agent's terminal label on 2026-08-21.
        #
        # For an agent the framework does NOT hold, the runtime's name is the
        # only name there is, and it is the right one to show.
        #
        # `unknown` — the owner could not be asked — keeps the runtime's name
        # rather than blanking: not knowing who holds an agent is not a reason to
        # stop being able to refer to it.
        "name": (terminal_label if population == "started-here" else None) or agent.name,
        # Kept, and deliberately under a name that says whose it is. It is what
        # the runtime calls the session, which is worth having in a diagnosis and
        # is never what a held agent is called.
        "runtime_name": agent.name,
        "project": agent.project_name,
        "project_root": agent.project_root,
        "cwd": agent.cwd,
        "branch": agent.branch,
        "session_id": agent.session_id,
        # A binding that came from a record, not a guess. The surface shows an
        # unconfirmed binding as a guess; there is currently no guessing path.
        "binding_confirmed": agent.binding_confirmed,
        # What it costs to type into this seat right now.
        #
        # OPTIONAL, and its absence is a measurement rather than a default: a
        # session with no transcript, no usage record, or an unreadable one has
        # no cache state, and rendering that as a zero-token expired cache would
        # read as "cold, cheap to restart" — the opposite of "never measured".
        # So the key is omitted entirely and the surface says so.
        #
        # ⚠ Computed per request and written down nowhere. Sizes and costs
        # derived from a consumer's session are that consumer's data, and
        # CLAUDE.md's boundary is persistence, not naming.
        **_cache_and_context_payload(agent),
        "sources": agent.sources,
        # Which sources were asked and did not know. A shorter `sources` list is
        # only meaningful against the set that was consulted: without this,
        # "known to one source" and "known to one of three" render identically,
        # and the second is the one worth looking at.
        "sources_missing": agent.sources_missing,
        "kind": agent.kind,
        "harness": getattr(agent, "harness", "claude"),
        "state": state.state,
        "tool": state.tool,
        "tool_elapsed_seconds": state.tool_elapsed,
        "other_tools": state.other_tools,
        "last_movement_seconds": state.last_movement_age,
        # Present only when the state could not be determined. Its absence is
        # meaningful: it means the state IS determined.
        "unknown_reason": state.reason,
        # What the agent says it is waiting for, verbatim from the runtime's
        # record. Present only for `waiting`; the log cannot produce this.
        "waiting_for": state.waiting_for,
        # Present when a framework-held terminal with no session log yet is
        # waiting on a startup folder-trust prompt (B-451).
        "trust_prompt": trust_prompt,
        # Set when the record declared a state the log contradicts. Carried
        # rather than dropped: a contradiction the surface cannot see is one
        # nobody will ever fix.
        "declaration_ignored": state.declaration_ignored,
        # The ATTENTION axis — is a person needed here, and since when.
        #
        # A second axis beside `state`, not a replacement: `state` says what the
        # session is stopped ON (measured from the log), this says whether its
        # loop is RUNNING (measured from the runtime's record). A client that
        # has not learned this field keeps rendering `state` correctly.
        #
        # `attention` is never absent — an agent nothing could be read for is
        # `unmeasured`, which is a value and not a gap. `input_wait_seconds` IS
        # null whenever nobody is waiting or the record carried no stamp: a zero
        # would place a genuinely long wait in the calmest band.
        "attention": state.attention,
        "input_wait_seconds": state.input_wait_seconds,
        # The record's status verbatim, so the surface can show what was read
        # when the derived class surprises somebody.
        "runtime_status": state.runtime_status,
        # A backgrounded command is running. NOT a reason to stay silent: the
        # prompt is free either way, so a person is still needed — see the
        # correction on `ATTENTION_BACKGROUND`.
        "background_running": state.background_running,
        "subagent_movement_seconds": state.subagent_movement_age,
        # When a PERSON last wrote into this session, in seconds.
        #
        # A different question from how long the agent has been waiting, and the
        # one that separates *the agent I am working with* from *the one I let
        # go*. `null` means the bounded tail held no human entry — NOT "never",
        # and the surface must not render it as neglect.
        "last_human_input_seconds": state.last_human_input_age,
        "last_prompt_submitted_at": getattr(state, "last_prompt_submitted_at", None),
        # How long this transcript has existed: what a reader falls back on when it holds
        # no person at all, which is every session just after a `/clear`.
        "session_age_seconds": getattr(state, "session_age", None),
        # The hand-over the agent declared at the end of its finished turn —
        # `need_input` (which also raised `attention` to `prompt`), `all_done`,
        # or null. The class only; the line stays session content.
        "handover": state.handover,
        "handover_text": getattr(state, "handover_text", None),
        # The last thing said in this session — task 7.3, so the tile answers
        # "what is going on" without being opened.
        #
        # ⚠ Read at request time and never written down: this is verbatim
        # content from a session that may be running in a consumer project, and
        # CLAUDE.md's boundary is persistence, not display. It must not reach a
        # log line, a cache, a memory or a committed artifact.
        "excerpt": state.excerpt,
        "excerpt_from": state.excerpt_from,
        "said_at": getattr(state, "said_at", None),
        # Which population this agent belongs to, as a CARRIED fact rather than
        # something the surface infers (task 5.1). A terminal is attachable only
        # for `started-here`, and only under the label named here.
        "population": population,
        "terminal_label": terminal_label,
        # Present only for a `foreign` agent measured to run inside a tmux pane:
        # `viewer` is the label of the owner-held `tmux attach` terminal when one
        # exists (then `terminal_label` names it too), null when none is held yet.
        "tmux": tmux_row,
        # The scope this agent runs in, when the framework started it and no
        # longer holds it. Present ONLY for `orphaned`: it is what `recover`
        # must stop before resuming, and that ordering is load-bearing —
        # resuming first reproduces the design §6.1 silent fork.
        "scope": scope,
        # The scope unit, held or orphaned. Named after the label the agent was STARTED
        # under, so it is what still identifies it after a rename (`requester.py`).
        "unit": held.get("unit") or scope,
        "process_started_at": fleet_requester.process_started_at(agent.pid),
        # ⚠ What the framework may CLAIM about survival, carried in the
        # payload rather than left to the surface to remember. The transient
        # scope protects against a **cgroup kill** — a restart of the web
        # service — and NOT against losing a tty: measured both ways, and
        # pty-attached with the owner killed leaves the scope inactive and the
        # process gone. A surface that promises more than this word is
        # promising something that was measured not to happen.
        "survives": "web-service-restart",
        # Who started this agent, and WHICH KIND of answer it is. The recorded
        # one wins when present because it is the only one that can answer for a
        # framework-started agent at all — measured: those have the owner, a
        # plain python process, as their parent. `source` is carried so the
        # surface can mark the recorded one as a claim and the ancestry one as
        # measured; they answer different questions and can disagree.
        "parent": parent,
        # The mandate, or the reason there is none (`not-started-here`,
        # `not-declared`, `unmeasured`). Never both, and never a goal that was
        # not recorded as one.
        "mandate": mandate_row["mandate"],
        "mandate_absent": mandate_row["absent"],
        # Task 4.4 — whether this agent can be addressed at all, and WHY NOT
        # when it cannot. The reason travels with the row so the surface can put
        # it where the input would be, rather than dropping the agent (which
        # hides running work) or showing an input that silently goes nowhere
        # (which is worse). Three distinct reasons, and only one is about the
        # agent: no bus on the machine, a bus that could not be asked, or a bus
        # that was asked and does not know this session.
        **fleet_instruct.instructability(
            agent.session_id, seats, fallback_session_ids=prior_session_ids,
        ).as_dict(),
        # Tasks 3.4 and 3.5 — what the agent SAID, kept apart from what was
        # measured. Three rules are load-bearing here and each is a defect this
        # repository has already paid for:
        #
        #  · `phase` is null unless the agent declared one. None is not a phase;
        #    a guessed one is wrong exactly when the situation is unusual, which
        #    is when somebody opened this screen.
        #  · `blocked` does NOT contradict `state`. An agent can be measured
        #    working and declare itself blocked at the same moment — working a
        #    detour while an answer is outstanding — and that pair is the case
        #    worth surfacing. Folding them into one field makes it unsayable.
        #  · `declared_at` travels with it, because a declaration does not
        #    expire on its own and its AGE is what lets a reader weigh it.
        #
        # ⚠ CONFIDENTIALITY. `focus` is a sentence an agent wrote about work that
        # may be a consumer's — measured on the live roster, one named a partner
        # company and an unpaid invoice, and `focus_files` are that project's own
        # paths. Read at request time, shown, and never written down.
        # Task 7.18 — the same relation as `parent`, downwards. A COUNT and the
        # pids, so the surface can offer a way in rather than only a number.
        #
        # ⚠ It counts only what it can see, and says so rather than letting the
        # number imply completeness. An agent started with `claude -p` that has
        # already exited leaves no process and no session record, so it is
        # absent from this count — the same false-absence class as 7.14, and the
        # reason `live_only` travels with the figure instead of a bare integer.
        "descendants": _descendants_payload(
            agent, seats, descendants, fallback_session_ids=prior_session_ids,
        ),
        "declared": _declared_payload(
            agent.session_id, seats, fallback_session_ids=prior_session_ids,
        ),
        # Task 3.9 — what this agent is working TOWARDS, read from the engine's
        # own record and joined on the pid the engine wrote. `None` where there
        # is no record: on a machine with no engine that is every agent, and the
        # surface states the absence rather than drawing an empty field.
        "purpose": (purposes and
                    (lambda p: p.as_dict() if p else None)(
                        fleet_purpose.purpose_for_pid(purposes, agent.pid))) or None,
        # Where this agent sits in its work's FLOW — the derived OpenSpec
        # lifecycle, or the project's declared one, joined through the agent's
        # own session. An unresolvable case is a NAMED gap on the field, never
        # a fabricated stage and never a silently absent key that would read
        # as "nothing running". Read per request from the project's tree and
        # the contract's answer; nothing here is written down.
        "stage": fleet_stage.resolve_stage(
            agent.project_root, purposes, agent.pid, agent.session_id,
            agent.session_log, declared=declared,
        ).as_dict(),
    }


def _declared_stage_axis(project_root: Optional[str]) -> Optional[tuple]:
    """The project's declared flow, from its own contract answers — or `None`.

    Asked per project per poll, but answered through the contract's own
    short-lived cache, so a declared command's subprocess does not re-run
    inside the TTL. Every failure mode is `None`, which the stage resolver
    reads as "use the derived flow" — a broken or absent contract must never
    blank the fleet's stages, and must never take the fleet endpoint down.
    Logs a shape, never a value: what a project declares is its own vocabulary.

    The ask is LAZY, and two measurements from 2026-09-06 (B-139) are why:

    - **The walk stops at the first declarer.** `declared_axis_from_results`
      returns the first answer that declares a stage order, so asking the
      commands after it buys nothing. Queries run in declaration order, each
      answer is checked as it lands, and the walk returns the moment one
      declares — the winner is by construction the same answer the batch call
      used to pick.
    - **A catalogue that declares nothing is not re-walked every cycle.** A
      project whose every command answers without declaring an axis — measured:
      15 commands, 39 s of subprocess work per 30 s cache window, axis `None`
      every time — used to pay that every cycle for a value that never arrives.
      The empty verdict is remembered here for
      `AXIS_ABSENT_RESCAN_SECONDS` (in memory, like everything on this path —
      the verdict names no domain value) and the catalogue is re-walked only
      after that, so a project adding a declaration is picked up, late by at
      most the rescan window.
    """
    if not project_root:
        return None
    deadline = _AXIS_ABSENT.get(project_root)
    if deadline is not None:
        if deadline > time.monotonic():
            return None
        _AXIS_ABSENT.pop(project_root, None)  # window over — re-walk once
    try:
        cfg = _status_config(project_root)
    except Exception as exc:  # a broken registry of one project must not blank the rest
        logger.debug("fleet stage: contract config unreadable (%s)", type(exc).__name__)
        return None
    if cfg is None or not cfg.commands:
        return None
    for name in cfg.commands:
        if name in cfg.on_demand:
            continue  # too expensive to ask automatically — by the project's own word
        try:
            result = _cached_query(Path(project_root), name, cfg, False)
        except Exception as exc:
            logger.debug("fleet stage: contract answer failed (%s)", type(exc).__name__)
            continue
        axis = fleet_stage.declared_axis_from_results([result])
        if axis is not None:
            _AXIS_ABSENT.pop(project_root, None)
            return axis
    _AXIS_ABSENT[project_root] = time.monotonic() + AXIS_ABSENT_RESCAN_SECONDS
    return None


#: What the framework installs, read once per process. It is derived from THIS
#: checkout's own template sources, so it changes only when the deployed code
#: changes — re-deriving it per project per poll would walk the manifests 41
#: times for an answer that cannot differ between them.
#: project root → monotonic deadline, while the whole declared catalogue has been
#: walked and answered WITHOUT declaring a stage axis. In memory only, like every
#: other derived value on this path. See `_declared_stage_axis` for the measurement.
_AXIS_ABSENT: Dict[str, float] = {}
AXIS_ABSENT_RESCAN_SECONDS = 900.0

_FRAMEWORK_CAPS: List[Any] = []


def _framework_caps() -> List[Any]:
    if not _FRAMEWORK_CAPS:
        _FRAMEWORK_CAPS.extend(fleet_caps.framework_capabilities())
    return _FRAMEWORK_CAPS


def _descendants_payload(agent, seats, index, *, fallback_session_ids=()) -> Dict[str, Any]:
    """Who runs under this agent, and what this answer cannot see.

    `known` is false when the roster could not be read: without a seat there is
    no key to look this agent up by, and a `0` in that state would say *nothing
    runs under it* about an agent that may have started five.
    """
    seat = fleet_instruct.seat_for(
        agent.session_id, seats, fallback_session_ids=fallback_session_ids,
    )
    if seat is None or index is None:
        return {"known": False, "live": 0, "pids": [], "live_only": True,
                "reason": "this agent has no seat, so nothing can be looked up by it"}
    pids = sorted(index.get(seat.seat, []))
    return {
        "known": True,
        "live": len(pids),
        "pids": pids,
        # Stated with the number, always — including when it is zero, which is
        # exactly when a reader is most likely to take it for completeness.
        "live_only": True,
        "reason": "counted from RECORDED starts that are still running; a child "
                  "that has already exited is not here",
    }


def _settle_cards(grouped: List[Dict[str, Any]]) -> None:
    """Keep each card on its agent: a `/clear` brings a new session, a resume a new unit."""
    try:
        fleet_cards.CardStore().observe(
            (row.get("unit"), row.get("session_id"), row.get("terminal_label"))
            for group in grouped for row in group.get("agents") or []
            if row.get("population") == "started-here")
    except Exception as exc:  # noqa: BLE001 — a listing must not fail on its bookkeeping
        logger.warning("fleet api: the cards were not updated (%s)", type(exc).__name__)


def _attach_lineage(grouped: List[Dict[str, Any]],
                    mandates: Optional[Dict[str, Dict[str, Any]]]) -> None:
    """Say which agent each recorded requester IS today, and count downwards by the same join.

    `parent` stays what the start said, word for word. `started_by` is the answer to "and who
    is that now": live, ended, or unresolved. Joined over the whole listing, because the
    requester may sit in another project — and after a `/clear` or a rename the recorded name
    matches no row by itself (B-401, B-403).
    """
    rows = [row for group in grouped for row in group.get("agents") or []]
    directory = fleet_requester.Directory(
        fleet_requester.live_from_listing({"projects": grouped}), mandates,
        fleet_requester.recorded_sessions())
    children: Dict[int, List[int]] = {}
    for row in rows:
        parent = row.get("parent") or {}
        if parent.get("source") != "recorded" or parent.get("seat") in (None, "", fleet_requester.OPERATOR):
            row["started_by"] = None
            continue
        # The mandate says when the request was made; without one, the process does.
        since = (row.get("mandate") or {}).get("declared_at") or row.get("process_started_at")
        found = directory.resolve(parent["seat"], since)
        if found["pid"] == row["pid"]:  # a record cannot make an agent its own requester
            found = {"state": fleet_requester.UNRESOLVED, "pid": None, "label": None}
        row["started_by"] = {"ref": parent["seat"], **found}
        if found["pid"] is not None:
            children.setdefault(found["pid"], []).append(row["pid"])
    for row in rows:
        pids = children.get(row["pid"])
        if pids:
            row["descendants"] = {**row["descendants"], "known": True, "live": len(pids),
                                  "pids": sorted(pids),
                                  "reason": "counted from RECORDED starts that are still running; "
                                            "a child that has already exited is not here"}


def _declared_payload(session_id, seats, *, fallback_session_ids=()) -> Dict[str, Any]:
    """What the agent declared about itself, or a stated absence.

    `known` is false when the bus could not be asked at all. That is not the
    same as an agent that declared nothing, and the two must not render alike:
    one is "this agent says nothing about itself", the other is "we could not
    find out", and only the first is a fact about the agent.
    """
    if seats is None:
        return {"known": False, "focus": None, "phase": None,
                "blocked": False, "files": [], "declared_at": None}
    seat = fleet_instruct.seat_for(session_id, seats, fallback_session_ids=fallback_session_ids)
    if seat is None:
        return {"known": True, "focus": None, "phase": None,
                "blocked": False, "files": [], "declared_at": None}
    return {
        "known": True,
        "focus": seat.focus_text,
        "phase": seat.phase,
        "blocked": seat.declared_blocked,
        "files": list(seat.focus_files),
        "declared_at": seat.focus_at,
    }


#: Every state the envelope counts. A LIST rather than a chain of `elif`s,
#: because the defect this replaced was structural: the counters were an
#: if/else-if with no final branch, so a state nobody had thought of was
#: counted nowhere while `agents` still included it. Adding to this tuple is
#: how a new state joins; forgetting to shows up as `unbucketed`, not as
#: silence. `tests/unit/test_fleet_state_tally.py` holds the arithmetic.
STATE_BUCKETS = ("working", "unknown", "waiting", "asking", "quiet")

#: The attention classes the envelope counts. Same discipline as `STATE_BUCKETS`
#: — a list plus an `unbucketed` counter, so a class added to the measurement
#: layer shows up as uncounted rather than disappearing from the header.
ATTENTION_BUCKETS = attention_state.ATTENTION_CLASSES


def _state_tally(states: Dict[Any, Any]) -> Dict[str, int]:
    """How many agents are in each state, plus how many are in none of them.

    Counted from the DATA. `unbucketed` is the whole reason this is a function:
    it is the number that makes a missing bucket visible instead of turning an
    agent into a gap in the header — false absence, failing toward a calm
    screen, which is the direction this codebase treats as expensive.
    """
    counts = {name: 0 for name in STATE_BUCKETS}
    unbucketed = 0
    for st in states.values():
        if st.state in counts:
            counts[st.state] += 1
        else:
            unbucketed += 1
    counts["unbucketed"] = unbucketed
    return counts


def _attention_tally(states: Dict[Any, Any]) -> Dict[str, int]:
    """How many agents need a person, and how long the longest has been waiting.

    `worst_input_wait_seconds` is the MAXIMUM rather than an average: one busy
    agent must not vouch for a fleet whose others have stopped, and a mean of a
    four-minute wait and a five-second one is a number nobody is waiting.
    """
    counts = {name: 0 for name in ATTENTION_BUCKETS}
    unbucketed = 0
    worst: Any = None
    parked = 0
    for st in states.values():
        if st.attention in counts:
            counts[st.attention] += 1
        else:
            unbucketed += 1
        wait = st.input_wait_seconds
        if wait is None:
            continue
        # `background` is a WAITING class — the prompt is free, the person is
        # needed, a command the agent launched is still running. It counts here
        # exactly like `input`.
        # A parked wait is counted, never summed into the live ones. It is a
        # different fact — nobody is coming for it — and letting it into `worst`
        # is exactly what made the oldest session own the row forever.
        if wait >= attention_state.INPUT_WAIT_PARKED_SECONDS:
            parked += 1
            continue
        if worst is None or wait > worst:
            worst = wait
    counts["unbucketed"] = unbucketed
    counts["parked"] = parked
    #: The longest LIVE wait — parked ones excluded by construction.
    counts["worst_input_wait_seconds"] = worst
    return counts


def _disambiguate(payload: Dict[str, Any], held_labels: set) -> Dict[str, Any]:
    """One agent, one name — checked against the rest of the fleet.

    Only a name this framework did NOT choose can collide this way: a held
    agent's name IS its label, and the owner refuses a duplicate label. So the
    one that moves is the runtime's, and it moves by carrying its pid rather
    than by being hidden — an agent with no name at all is worse than one with
    an awkward name.
    """
    if payload.get("terminal_label") or payload.get("name") not in held_labels:
        return payload
    payload["name_collides"] = True
    payload["name"] = f'{payload["name"]} (pid {payload["pid"]})'
    return payload


def _record_roster(agents, owned: Optional[Dict[int, Dict[str, Any]]]) -> None:
    """Write what discovery just saw into the durable roster.

    **Here rather than inside `discovery`,** which is a read of process state:
    making it write to disk would give a query a side effect and fire on every
    internal call, tests included. This route is the one place a full discovery
    answer already exists per request.

    **And the failure is swallowed with respect to discovery's answer.** The
    screen must not go blank because a record could not be saved — a roster is
    for the next boot, the agent list is for now, and the second must not be
    lost to protect the first. `roster.record` raises on purpose so this
    decision lives at the call site rather than being made for every caller.
    """
    labels = (
        None if owned is None
        else {pid: str(a["label"]) for pid, a in owned.items() if a.get("label")}
    )
    # The session the FRAMEWORK started each agent on, from the SAME answer the
    # labels came from — one round trip, two facts. Without it the roster keyed
    # an agent the framework had resumed as having no session at all, and said
    # so in a reason line, while this very mapping held the answer. Measured
    # 2026-08-27: `resumed_session` was present for that pid and dropped here.
    sessions = (
        None if owned is None
        else {pid: str(a["resumed_session"]) for pid, a in owned.items()
              if a.get("resumed_session")}
    )
    if labels is None:
        # NOT flattened to an empty mapping. "The holder could not be asked" and
        # "the holder holds nothing" are different facts, and only the second one
        # means an agent has no framework name. Flattening them would let one
        # unreachable socket erase every recorded label — the names this record
        # exists to keep. `sessions` carries the same distinction for the same
        # reason, and is `None` in the same breath.
        logger.warning("fleet api: recording the roster without labels; the owner could not be asked")
    try:
        roster.record(agents, labels=labels, sessions=sessions)
    except Exception as exc:
        logger.warning("fleet api: roster not recorded (%s); the agent list is unaffected", exc)


#: The listing is polled by every open dashboard tab, and one computation is seconds of CPU
#: on a machine with many projects (measured 2026-12-07: 2.5 s for 152 projects, with no
#: cache and no limit on how many ran at once; the service sat at 116-163 % CPU and one
#: answer took 24 s, so the fleet page showed "Looking for agents…" and no question relay).
#: The ROUTE shares one computation between the callers that arrive while it runs and reuses
#: its answer for this long. The function below stays uncached: the desk resolver and the
#: takeover watch call it directly and must read the fleet as it is.
CONFIG_LISTING_CACHE = "fleet_listing_cache_s"
DEFAULT_LISTING_CACHE_S = 2.0
#: How long one project's servable checkouts are reused (`_servable_checkouts`): a
#: `git worktree list` and a verdict per worktree, per project, was 1.9 s of the 2.5 s.
CONFIG_CHECKOUTS_CACHE = "fleet_checkouts_cache_s"
DEFAULT_CHECKOUTS_CACHE_S = 30.0

_listing_lock = threading.Lock()
_listing_cache: Dict[bool, tuple] = {}
_checkouts_cache: Dict[str, tuple] = {}


def _cache_seconds(key: str, default: float) -> float:
    """A cache window from local config; unreadable or negative reads as the default, `0` disables."""
    from .. import local_config
    raw = local_config.get(key)
    try:
        value = default if raw is None else float(str(raw).strip())
    except (TypeError, ValueError):
        value = default
    return value if value >= 0 else default


#: How long a poll waits for a computation that is running before it stops waiting. A
#: computation that hangs must not take every worker thread with it.
LISTING_LOCK_WAIT_S = 20.0


def _listing_hit(key: bool, ttl: float) -> Optional[Dict[str, Any]]:
    """The stored answer, if it is inside the window and nothing changed the fleet since it started."""
    hit = _listing_cache.get(key)
    if hit is None or hit[1] != _listing_generation or time.monotonic() - hit[0] >= ttl:
        return None
    return hit[2]


@router.get("/api/fleet/agents")
def fleet_agents_route(include_oneshot: bool = Query(False), fresh: bool = Query(False)) -> Dict[str, Any]:
    """The polled listing: one computation at a time, its answer reused for a short window.

    `fresh=1` computes now and waits for nobody: for a caller that ACTS on the answer (the idle
    close stops agents by it), where a two-second-old "idle" is the wrong side to err on.
    """
    key = include_oneshot is True
    ttl = _cache_seconds(CONFIG_LISTING_CACHE, DEFAULT_LISTING_CACHE_S)
    if ttl <= 0 or fresh is True:
        return fleet_agents(include_oneshot=key)
    hit = _listing_hit(key, ttl)
    if hit is not None:
        return hit
    if not _listing_lock.acquire(timeout=LISTING_LOCK_WAIT_S):
        last = _listing_cache.get(key)
        logger.warning("fleet api: the agent listing has been computing for over %.0f s; answering %s",
                       LISTING_LOCK_WAIT_S, "with the last listing" if last is not None else "with a second computation")
        return last[2] if last is not None else fleet_agents(include_oneshot=key)
    try:
        # Whoever waited here gets the answer computed while it waited, not a second run.
        hit = _listing_hit(key, ttl)
        if hit is not None:
            return hit
        generation = _listing_generation
        started = time.monotonic()
        payload = fleet_agents(include_oneshot=key)
        done = time.monotonic()
        _listing_cache[key] = (done, generation, payload)
        if done - started > 5.0:
            logger.warning("fleet api: the agent listing took %.1f s to compute", done - started)
        return payload
    finally:
        _listing_lock.release()


def fleet_agents(include_oneshot: bool = Query(False)) -> Dict[str, Any]:
    """Every live agent session, grouped by project.

    `include_oneshot` surfaces the framework's own short-lived subprocesses,
    which are excluded by default: they run with a project as their working
    directory and would otherwise appear as sessions that finished their turn
    (finding CB-8).
    """
    try:
        registered = _load_projects()
    except Exception as exc:  # a missing registry must not empty the fleet
        logger.warning("fleet api: project registry unreadable: %s", exc)
        registered = []

    # When the agents were seen alive, which is not when this answer is finished: under memory
    # pressure the two lie far apart, and a kill in between would look survived (B-411).
    read_at = time.time()
    agents = discover_agents(include_oneshot=include_oneshot)
    projects = discover_projects(agents, registered=registered,
                                 messaging=_safe_messaging())

    states = {agent.pid: read_state(agent.session_log, record=agent.record) for agent in agents}
    attention_state.prune_human_cache(agent.session_log for agent in agents)
    by_pid = {agent.pid: agent for agent in agents}
    # Asked once for the whole listing, not once per agent: it is one socket
    # round trip and the answer is the same for every row.
    owned = _owned_by_pid()
    # B-451: detect framework-held agents sitting at a startup folder-trust prompt
    # before SessionStart (no session log yet, state=unknown) so they surface in
    # `asking` / `need` / `waiting-on-you` with one-click Fleet approval.
    trust_prompts: Dict[int, Dict[str, Any]] = {}
    if owned:
        for agent in agents:
            if agent.session_log is not None or states[agent.pid].state != "unknown":
                continue
            held = owned.get(agent.pid)
            label = str(held.get("label") or "") if isinstance(held, dict) else ""
            if not label or fleet_trust_prompt.was_recently_answered(label, agent.pid):
                continue
            detected = fleet_trust_prompt.detect_trust_prompt(label)
            if detected:
                trust_prompts[agent.pid] = {
                    "label": label,
                    # Prefer the authoritative process cwd over a possibly line-wrapped TUI path (S1).
                    "folder": agent.cwd or detected.get("folder") or "",
                    "harness": detected.get("harness") or getattr(agent, "harness", "claude"),
                    "prompt": detected.get("prompt") or "Do you trust this folder?",
                }
                states[agent.pid] = dataclasses.replace(
                    states[agent.pid],
                    state="asking",
                    attention=attention_state.ATTENTION_PROMPT,
                    waiting_for="trust prompt",
                    reason=None,
                )
    # Read once for the whole listing, like `owned`: one file, one answer.
    mandates = _mandates_for_listing()
    # After `owned`, and deliberately: the record stores the name the FRAMEWORK
    # holds, so it cannot be written before the framework has been asked what it
    # holds. The same answer serves both, rather than a second round trip.
    _record_roster(agents, owned)
    # Asked once for the whole listing, like `owned`, and reused for a few
    # seconds beyond that — `sac agents --json` starts a node process, measured
    # at 0.07 s against 0.098 s for this whole listing, and this endpoint is
    # polled. The window is stated in `instruct.SEATS_MAX_AGE`: a session that
    # enrols during it reads as not-instructable for up to ten seconds, which is
    # a bounded false absence in the direction that offers no control rather
    # than one that fails. A SEND never uses this cache.
    seats = fleet_instruct.seats_cached()
    # Built ONCE for the whole fleet: a descendant may sit in another project,
    # so a per-project index would report a lineage that stops at the project
    # boundary — which is not where lineage stops.
    descendants = _descendants_index(agents, owned)

    # A collision is a property of the SET, so it cannot be settled inside a
    # per-agent payload. Measured 2026-08-21: pid 54272 was NAMED `set-core-33`
    # by the runtime while pid 43704's terminal LABEL was `set-core-33` — two
    # agents, one string, and every control on this screen keys on the label. A
    # person clicking the name they can see would act on the other agent.
    #
    # The framework cannot stop the runtime from deriving a name; it can refuse
    # to present two agents under one. So a name that belongs to another agent's
    # terminal is shown WITH the pid, which is the one thing that cannot collide.
    held_labels = {str(a["label"]) for a in (owned or {}).values() if a.get("label")}

    grouped: List[Dict[str, Any]] = []
    # Built directly from `projects` above instead of calling `_known_roots()`,
    # which would run a second full `discover_agents` + `session_log_index` +
    # `discover_projects` pass for every listing poll (B-387). Every `project`
    # checked below is already in `projects`, so its realpath is in `known`.
    known = {os.path.realpath(project.root) for project in projects if project.root}
    for project in projects:
        members = [by_pid[pid] for pid in project.agent_pids if pid in by_pid]
        # Every entry here came from a source that named it, so the question is
        # not whether to trust it — it is whether the entry is a leftover with no
        # source at all, which would be a bug upstream. Naming ONE source here
        # was safe while there were two and every entry had a live agent or a
        # registration; the third source broke that silently. Measured
        # 2026-08-19: this line discarded **8 projects** the messaging registry
        # had just supplied, and discarded them after they had passed the union
        # — a filter can undo a source, and this one did it without a word.
        if not members and not project.sources:
            continue
        purposes = fleet_purpose.read_purposes(project.root) if project.root else []
        # The project's declared flow, asked ONCE for the project — the answer
        # is the same for every agent under it, and the cache it rides on is
        # per project too. Only when the project HAS agents: the axis joins
        # through an agent's stage (`_agent_payload` below), so a project with
        # nobody in it has no reader for the answer. Measured 2026-09-06
        # (B-139): the listing walked 49 projects against 7 live agents, and
        # the contract ask was the dominant cost of the endpoint.
        declared = _declared_stage_axis(project.root) if members else None
        grouped.append({
            "name": project.name,
            "root": project.root,
            "sources": project.sources,
            "archived": project.archived,
            "agents": [_disambiguate(
                           _agent_payload(a, states[a.pid], owned, seats, purposes,
                                          descendants, declared=declared,
                                          mandates=mandates,
                                          trust_prompt=trust_prompts.get(a.pid)),
                           held_labels)
                       for a in members],
            # Task 7.14. What is waiting for a HUMAN here, independent of who is
            # running — the case an agent-centric screen gets wrong by
            # construction. Carried even when its total is zero, because the KEY
            # is what lets the surface tell "nothing awaits" from "this was
            # never measured"; `source_missing` inside it says which.
            "awaiting": awaiting_for(project.name, project_root=project.root).as_dict(),
            # Task 3.9 at the project level. Read once per project rather than
            # once per agent — the records are per project, and a stale one
            # belongs on the screen even when nothing is running under it.
            "runs": [p.as_dict() for p in purposes],
            # Task 2.6 — what this project has wired in. Four states, and
            # `unknown` is one of them: a tree we cannot read must not read as
            # "not connected", which invites installing into it.
            "capabilities": (fleet_caps.report_for_project(
                project.root, capabilities=_framework_caps()).as_dict()
                if project.root else None),
            # WHERE THE FRAMEWORK MAY READ for this project — the root and its
            # non-prunable worktrees. The terminal's link recogniser needs it to
            # tell an internal reference from one only the desktop can open, and
            # it must not ask the server per path: an endpoint answering "is
            # there a file at X" for any path on the machine is the oracle
            # `files.py:_DENIED` exists to refuse.
            "checkouts": _servable_checkouts(project.root, known),
        })

    _attach_lineage(grouped, mandates)
    _settle_cards(grouped)
    _settle_mandates(grouped, mandates, read_at)
    _settle_unmandated(grouped, read_at)
    _attach_desk_forecasts(grouped)

    tally = _state_tally(states)
    working, unknown, waiting = tally["working"], tally["unknown"], tally["waiting"]
    asking, quiet, unbucketed = tally["asking"], tally["quiet"], tally["unbucketed"]
    if unbucketed:
        logger.warning(
            "fleet: %d agent(s) hold a state no bucket counts: %s",
            unbucketed, sorted({s.state for s in states.values()} - set(STATE_BUCKETS)),
        )

    attention = _attention_tally(states)
    if attention["unbucketed"]:
        logger.warning(
            "fleet: %d agent(s) hold an attention class no bucket counts: %s",
            attention["unbucketed"],
            sorted({s.attention for s in states.values()} - set(ATTENTION_BUCKETS)),
        )

    awaiting_total = sum(g["awaiting"]["total"] for g in grouped)
    awaiting_unmeasured = sum(1 for g in grouped if g["awaiting"]["source_missing"])

    return {
        "agents": len(agents),
        "working": working,
        "unknown": unknown,
        "waiting": waiting,
        "asking": asking,
        "quiet": quiet,
        # Zero unless a state exists that no bucket counts. Carried rather than
        # merely logged, because the screen is where somebody would notice.
        "unbucketed": unbucketed,
        "awaiting": awaiting_total,
        # How many projects could not be measured at all. A zero `awaiting`
        # next to a non-zero here means "nothing found where we looked", which
        # is a different sentence from "nothing is waiting".
        "awaiting_unmeasured": awaiting_unmeasured,
        "projects": grouped,
        # Why a quiet agent may in fact be mid-turn. Measured 2026-08-18: the
        # runtime flushes a turn's entries to the session log in batches, and a
        # log was observed ~25s stale while its session was actively working.
        # The surface must not present `quiet` as "nothing is happening".
        "quiet_means": "no outstanding tool call as of the session log's last flush",
        # The ATTENTION axis, counted the same way `state` is: one key per
        # class plus an `unbucketed` counter, and the LONGEST input wait in the
        # fleet so the header can carry what the project rows escalate.
        "attention": attention,
        # The two numbers that decide the escalation, sent rather than duplicated
        # in the client. The client still does the arithmetic every render — a
        # wait grows between polls, and a tone resolved at fetch time would sit
        # stale on screen for exactly as long as the poll interval, which on a
        # three-minute threshold is where it matters most.
        "input_wait_thresholds": {
            "amber_seconds": attention_state.INPUT_WAIT_AMBER_SECONDS,
            "red_seconds": attention_state.INPUT_WAIT_RED_SECONDS,
            # Past this, a wait is ABANDONED rather than urgent, and goes cold
            # instead of louder. Without it the oldest session owns the loudest
            # mark permanently, and the wait the reader is actually working with
            # never surfaces.
            "parked_seconds": attention_state.INPUT_WAIT_PARKED_SECONDS,
        },
        # Said once at the top rather than repeated as a reason on every row: a
        # screen that cannot offer a terminal ANYWHERE has one cause, and naming
        # it once is the difference between "no terminals" and "we could not ask".
        "owner_reachable": owned is not None,
        # The same sentence for the bus: a screen where NO tile can be
        # instructed has one cause, and naming it once is the difference
        # between "these agents are not enrolled" and "we could not ask".
        # Per CLAUDE.md the answer to the first is enrolment, never a second
        # transport, so the surface must be able to tell them apart.
        "bus_reachable": seats is not None,
        "instructable": sum(
            1 for g in grouped for a in g["agents"] if a.get("instructable")),
        # The framework account's home, for `~/` in terminal output. Sent rather
        # than guessed in the browser: a wrong guess produces a link to a file
        # belonging to somebody else's account, and it produces it silently.
        "home": os.path.expanduser("~"),
    }


@router.get("/api/fleet/channels")
def fleet_channel_graph() -> Dict[str, Any]:
    """The channel graph between live agents, for the fleet wire view.

    Derivation lives in `fleet/channels.py` (pure, store-root-parameterised);
    this route is the adapter that feeds it the live roster and the resolved
    store root. Reads topology only — sender, addressee, recency — and a
    message body never crosses it, so nothing here logs payload content
    either: the log line names counts, never rooms or seats.
    """
    agents = discover_agents()
    # The SAME cached roster the listing uses — one bus question serves both
    # endpoints inside the cache window, not one per poll each.
    seats = fleet_instruct.seats_cached()
    live = [
        fleet_channels_mod.LiveAgent(
            pid=agent.pid,
            session_id=agent.session_id,
            project_root=agent.project_root,
            name=agent.name,
        )
        for agent in agents
    ]
    graph = fleet_channels_mod.derive_channel_graph(
        seats, fleet_channels_mod.resolve_store_root(), live, now=time.time())
    logger.debug(
        "fleet channels: %d nodes, %d edges, sourceAvailable=%s",
        len(graph["nodes"]), len(graph["edges"]), graph["sourceAvailable"])
    return graph


@router.get("/api/fleet/agents/{pid}/log")
def fleet_agent_log(pid: int, limit: int = Query(60, ge=1, le=500)) -> Dict[str, Any]:
    """The raw conversation of one agent — design §5.8.

    The full parse lives here rather than in the listing path, and runs only
    because someone opened a tile (task 6.2). The agent is re-discovered by pid
    rather than trusted from the caller: a pid is reused, and answering with
    whatever log a stale pid maps to would serve one session's conversation
    under another's name.

    ⚠ It used to re-discover the WHOLE FLEET to find one pid, and the surface
    polls an open log every 5 seconds. `discover_agents()` asks git for the
    project root and the branch of every agent — two subprocesses each — so one
    log view cost ~44 of them. Measured 2026-08-19: **202 ms for the fleet
    against 3.5 ms for one agent, 58x**. Task 6.2's rule read the other way
    round: reading one log must not list every agent.
    """
    agent = discover_agent(pid)
    if agent is None:
        raise HTTPException(status_code=404, detail=f"no live agent with pid {pid}")

    payload = read_conversation(agent.session_log, limit=limit)
    payload["pid"] = agent.pid
    payload["name"] = agent.name
    payload["project"] = agent.project_name
    payload["binding_confirmed"] = agent.binding_confirmed
    return payload


# --------------------------------------------------------------------------- #
# Starting and stopping — through the owner, never from this process (task 5.8)
# --------------------------------------------------------------------------- #

class MandateBody(BaseModel):
    """Why the agent is being started. Typed, like everything else on this route.

    The goal is the only required part. It is written into the mandate record by
    this process and reaches the agent through the session-start hook — it never
    travels to the owner, and never becomes part of a command line.
    """

    model_config = ConfigDict(extra="forbid")

    goal: Optional[str] = None
    #: Paths the work is expected to stay within, and an optional change name.
    paths: List[str] = []
    change: Optional[str] = None
    #: What closes it, in the requester's words.
    done_when: Optional[str] = None


class StartAgentBody(BaseModel):
    """What the screen may ask for.

    ⚠ `extra="forbid"`, and it is the difference between a rule and a wish.
    Pydantic's default is to IGNORE an unknown field, so a body carrying `argv`
    or `env` was accepted with a 200 and the extra silently dropped — which reads
    to whoever sent it exactly like it was honoured. The spec says such a request
    is rejected as malformed, and "quietly ignored" is not that: a caller
    building a start with an environment mapping gets a 422 that names the field
    instead of an agent running without it.

    Narrower than what the owner's socket accepts, on purpose. The socket takes
    an `argv`; this endpoint does not, because an HTTP route that runs an
    arbitrary command list is a different thing from a button that starts an
    agent, and only the second one was asked for. Task 5.10 will add the engine's
    entry point as its own, separately-labelled act — that is where a second kind
    of start belongs, not in a free-form parameter here.
    """

    model_config = ConfigDict(extra="forbid")

    label: str
    cwd: str
    rows: int = 40
    cols: int = 120
    #: Who asked, as a seat identity. Optional and recorded verbatim — the
    #: framework does not verify it, and the surface must present it as a claim
    #: rather than as a measured relation. `operator` is the person at the screen: the agent then
    #: begins on its goal at once, as one started by an agent does, and has no starter.
    requested_by: Optional[str] = None
    #: The provider and the model, as NAMES drawn from the declared catalogue.
    #: Deliberately not a credential, an endpoint or an environment mapping: the
    #: names are resolved behind the owner's socket, so nothing secret crosses
    #: this route, this process, or any log between them. A surface that could
    #: send an endpoint could point a named provider somewhere else while the
    #: record still said the provider's name — a false value about who pays.
    provider: Optional[str] = None
    model: Optional[str] = None
    #: The kind of work, whose route gives provider, model and effort (`set-route show`). A named provider or model
    #: wins over the route; a start that names nothing is `coordinate`.
    kind: Optional[str] = None
    #: A few words saying what it does, and the work it is part of (`fleet/cards.py`).
    title: Optional[str] = None
    work: Optional[str] = None
    #: Why this agent is being started. Required when `requested_by` names an
    #: agent; a start by the person at the screen may leave it out, and the agent
    #: then has no mandate — recorded as such, never filled with a placeholder.
    mandate: Optional[MandateBody] = None


def _safe_registry() -> List[Dict[str, Any]]:
    """The registered projects, or none. A missing registry must not empty the fleet."""
    try:
        return _load_projects()
    except Exception as exc:
        logger.warning("fleet api: project registry unreadable: %s", exc)
        return []


def _safe_messaging() -> List[Dict[str, Any]]:
    """The messaging registry's projects, or none — the union's third source.

    Measured 2026-08-19: **8 of 49** roots were known only here, every one of them
    a directory that exists. Without this the screen calls itself an inventory
    and silently stops a sixth of the way short.
    """
    try:
        return read_messaging_projects()
    except Exception as exc:                      # never empty the fleet for it
        logger.warning("fleet api: messaging registry unreadable: %s", type(exc).__name__)
        return []


#: Owner refusal kinds the caller cannot fix by retrying, and the status each
#: gets. Everything else stays a 409 — "somebody else holds it" — which is the
#: right answer for a label already taken and the wrong one for a machine whose
#: provider configuration is broken.
#:
#: The split is by WHOSE act fixes it: a name the catalogue does not declare is
#: the request's (400); an unreadable configuration, a missing credential, an
#: unexecutable command or a framework defect is not (503, with the reason).
_KIND_STATUS = {
    "unknown-provider": 400,
    "unknown-model": 400,
    "provider-config": 503,
    "command-not-resolvable": 503,
    "environment-not-delivered": 503,
    "owner-too-old": 503,
}


def _project_for(cwd: str) -> Optional[str]:
    """The project name a provider override would be keyed on, or `None`.

    Through git, exactly as the fleet's own discovery resolves it, so every
    worktree of one repository selects the same override — a per-project
    credential that applied in the main checkout and not in a worktree would
    bill two halves of one piece of work to two accounts.

    ⚠ `None` for a directory that is not in a repository, rather than the
    basename. A guessed name that happens to match a declared override would
    silently select somebody's credential; a name that matches nothing is
    indistinguishable from no name at all, so the guess can only do harm.
    """
    try:
        _root, name = resolve_project(cwd)
    except Exception as exc:                      # never fail a start for this
        logger.warning("fleet api: could not resolve a project for a start: %s",
                       type(exc).__name__)
        return None
    return name


def _known_roots() -> set:
    """Directories the screen can actually see an agent in.

    A start is refused outside this set. Not because a local dashboard is
    exposed, but because *not* choosing here chooses the permissive option
    silently: an endpoint that accepts any existing directory runs an agent
    anywhere on the machine, and nothing on the screen ever offers that.

    ## Built from the SAME union the list is, and that is the whole point

    This used to enumerate its own two sources — the registry, and the roots of
    discovered agents — which was a second definition of *what this screen
    knows*. It was correct while the list had those same two sources, and it
    went wrong silently the moment a third arrived.

    Measured 2026-08-19, on a report that a project visible on screen refused to
    start an agent: **49 projects served, 39 roots known here, 10 refused** — 9
    of them supplied only by the messaging registry, and 1 by a live process
    whose root this enumeration missed. The screen offered a start control on
    every one of them.

    This is the defect the union's own filter already had, thirty lines below,
    and the note there says why it recurs: *a filter can undo a source.* Fixing
    that one and leaving this one is the same class again — **completing a set
    means auditing everything downstream of it**, because any later step that
    re-states the set is a copy that drifted the moment the set changed. So the
    guard now asks the list rather than rebuilding it, and a fourth source
    cannot reintroduce this.

    ⚠ Archived projects are IN, and that is measured rather than reasoned.
    `discover_projects`'s own docstring says an archived project *"is excluded by
    every other surface in this framework, so it is excluded here too"* — and the
    code below it carries the flag without ever filtering on it. Measured
    2026-08-19 on the live server: **19 of the 49 projects served are archived**,
    and the screen shows every one. Believing that sentence and filtering here
    would have re-created the very divergence this function was just repaired
    for, in the other direction: a project on screen, with a start control, that
    the guard refuses. The rule is *what the screen shows*, so the guard follows
    the list wherever it goes and never decides on its own what ought to be in
    it.
    """
    roots = set()
    for project in discover_projects(discover_agents(include_oneshot=True),
                                     registered=_safe_registry(),
                                     messaging=_safe_messaging()):
        if project.root:
            roots.add(os.path.realpath(project.root))
    return roots


#: Why a start was refused, in the words the caller sees. Keyed by the verdict
#: `_start_location_verdict` returns, so the reason class that is logged and the
#: sentence that is shown cannot drift apart.
_START_REFUSALS = {
    "unknown": "{cwd} is not a project this screen knows, nor a worktree of one; "
               "register it first",
    "prunable": "{cwd} is a worktree git reports as prunable — its directory is gone, "
                "so nothing can run there",
}


def _worktree_owner_root(cwd: str) -> Optional[str]:
    """The repository whose worktree list could contain `cwd`, in one git call.

    A worktree's `.git` is a file pointing at the main repository, and
    `--git-common-dir` resolves it. Asking here — rather than running
    `git worktree list` in each of the roots until one matches — keeps the start
    path O(1) instead of O(projects); measured 2026-08-19 the screen serves 49.

    Returns None when `cwd` is not inside a git repository at all. This does NOT
    decide anything: the answer is only used to pick which root's worktree list
    to consult, and membership in that list is what actually grants a start.
    """
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
            cwd=cwd, capture_output=True, text=True, timeout=5,
        )
    except (subprocess.TimeoutExpired, FileNotFoundError, OSError) as exc:
        logger.warning("fleet api: git could not be asked about %s: %s", cwd, type(exc).__name__)
        return None
    if result.returncode != 0:
        return None
    common = result.stdout.strip()
    if not common:
        return None
    # `<root>/.git` for an ordinary checkout; a bare repository answers with the
    # repository directory itself, whose parent is not a working tree — such a
    # root simply will not be in `_known_roots()`, which refuses it correctly.
    root = os.path.dirname(common) if os.path.basename(common) == ".git" else common
    return os.path.realpath(root)


def _start_location_verdict(
    cwd: str,
    roots: Optional[set] = None,
    owner_root: Optional[str] = None,
    locations: Optional[List[Dict[str, Any]]] = None,
) -> tuple:
    """Whether an agent may be started in `cwd`, and which rule decided it.

    Two rules, and the second is deliberately not a prefix test:

      - `cwd` IS a known project root — unchanged from before this function existed.
      - `cwd` is a non-prunable worktree that `git worktree list` reports for one
        of those roots.

    Accepting anything *under* a known root would read as a small loosening and is
    not one: it would make `node_modules` a place to run an agent, and it would
    stop matching what the start form offers. It would also be too narrow at the
    same time — `set-new` puts worktrees in `../<project>-<id>/`, outside the root.
    Membership in an enumerated list, never a prefix.

    Returns `(allowed, reason)` where reason is `root`, `worktree`, `prunable` or
    `unknown`. The reason is returned rather than logged here so that the caller
    logs one line for the decision it actually took.

    ## The three optional arguments are values the caller ALREADY HOLDS

    Each one replaces a lookup this function would otherwise repeat, and none of
    them changes the rule — which is the point. A caller asking about one
    location passes nothing and pays for everything, exactly as before. A caller
    asking about a project's whole set of worktrees has already run the process
    scan and the `git worktree list`, and re-running both per location cost a
    measured **0.19 s → 0.50 s** on the fleet payload, on a machine with 53
    projects and 47 worktrees.

    They are arguments rather than a cache on purpose: a cache would answer a
    question about the fleet from a snapshot taken at an unrelated moment, and
    nothing at the call site would say so.
    """
    if roots is None:
        roots = _known_roots()
    if cwd in roots:
        return True, "root"
    if owner_root is None:
        owner_root = _worktree_owner_root(cwd)
    if owner_root is None or owner_root not in roots:
        return False, "unknown"
    if locations is None:
        locations = list_worktree_locations(Path(owner_root))
    for location in locations:
        if os.path.realpath(location["path"]) != cwd:
            continue
        if location["prunable"]:
            return False, "prunable"
        return True, "worktree"
    # Inside a known repository, but not one of its working trees — an ordinary
    # subdirectory. Refused, and this is the case a prefix test would have let in.
    return False, "unknown"


def _servable_checkouts(root: str, roots: set) -> List[str]:
    """Every checkout of ONE project the file endpoints will serve.

    The project root, and each non-prunable worktree of it — which is exactly
    the set `_known_root` in `files.py` accepts, because both ask
    `_start_location_verdict`. DERIVED by calling that function rather than by
    re-stating its rule here, and the difference is not stylistic: this
    repository has already paid, on a live report, for two enumerations of *what
    this screen knows* drifting apart. A second list would be that same bet
    taken again, and it would look correct in review right up to the day the
    verdict gains a case.

    The browser is told these ROOTS and never a listing of them: one consumer
    checkout lists 30 121 files, and there are dozens of projects. A few dozen
    strings answer the only question the recogniser has — *is this absolute path
    inside something the endpoints would serve* — and the endpoint remains the
    guard for everything else.

    A location git reports but that the verdict refuses (a prunable worktree) is
    left OUT, and the reason it is safe to filter here is that the caller is not
    showing this list to anybody: it routes a click. The place that shows
    locations to a reader — `fleet_project_worktrees` — deliberately returns the
    prunable ones so it can say why one is missing.
    """
    if not root:
        return []
    real = os.path.realpath(root)
    ttl = _cache_seconds(CONFIG_CHECKOUTS_CACHE, DEFAULT_CHECKOUTS_CACHE_S)
    if ttl <= 0:
        return _servable_checkouts_read(real, roots)[0]
    hit = _checkouts_cache.get(real)
    now = time.monotonic()
    if hit is not None and now - hit[0] < ttl:
        return list(hit[1])
    found, complete = _servable_checkouts_read(real, roots)
    if complete:
        # Keyed on the root alone: `roots` is the registry's set and is the same for every
        # caller of one listing, so a de-registered project stays listed for up to the window.
        if len(_checkouts_cache) > 4096:      # roots that no longer exist must not pile up
            _checkouts_cache.clear()
        _checkouts_cache[real] = (now, list(found))
    return found


def _servable_checkouts_read(real: str, roots: set) -> tuple:
    """`_servable_checkouts` without its cache: `(checkouts, complete)`.

    `complete` is False when git could not be asked, or answered nothing for a directory that IS
    a repository (a timeout reads as an empty listing). Such an answer is returned and never
    kept: on a saturated machine it would hide a project's worktrees for the whole window.
    """
    found: List[str] = []
    if _start_location_verdict(real, roots)[0]:
        found.append(real)
    try:
        locations = list_worktree_locations(Path(real))
    except Exception as exc:                      # never lose a project for it
        logger.warning("fleet api: worktrees unreadable for %s: %s", real, type(exc).__name__)
        return found, False
    complete = bool(locations) or not os.path.exists(os.path.join(real, ".git"))
    for location in locations:
        candidate = os.path.realpath(location.get("path") or "")
        if not candidate or candidate in found:
            continue
        # The owner and its location list are what we just resolved, so the
        # verdict is asked to DECIDE rather than to look anything up again.
        if _start_location_verdict(candidate, roots, real, locations)[0]:
            found.append(candidate)
    return found, complete


@router.get("/api/fleet/projects/{name}/worktrees")
def fleet_project_worktrees(name: str) -> Dict[str, Any]:
    """Where an agent may be started for one project: its checkout and worktrees.

    The start form asks this when it opens, and the start guard resolves the same
    list at request time. Two readers, one source — the screen cannot offer a
    location the endpoint would refuse.

    Prunable entries are RETURNED, carrying `prunable: true`, rather than filtered
    out here. The caller that renders the list wants to be able to say why one is
    missing, and a filter downstream of a source is indistinguishable from a
    source that found nothing.
    """
    target = None
    for project in discover_projects(discover_agents(include_oneshot=False),
                                     registered=_safe_registry(),
                                     messaging=_safe_messaging()):
        if project.name == name:
            target = project
            break
    if target is None or not target.root:
        raise HTTPException(status_code=404, detail=f"no project named {name!r} is listed")
    root = os.path.realpath(target.root)
    if not os.path.isdir(root):
        raise HTTPException(
            status_code=409,
            detail=f"{name} is listed but its directory is not readable",
        )
    locations = list_worktree_locations(Path(root))
    if not locations:
        # Not a git repository, or git could not answer. The project root is still
        # a place an agent runs, so the answer is that one location rather than an
        # empty list — an empty list would read as "nowhere to start".
        locations = [{"path": root, "branch": "", "is_main": True, "prunable": False}]
    return {"project": name, "root": root, "locations": locations}


@router.get("/api/fleet/owner")
def fleet_owner() -> Dict[str, Any]:
    """Whether an agent can be started at all, and if not, what to run.

    The screen asks this before it offers a start. A button that is present and
    fails is worse than one that is absent with a reason next to it — and the
    reason here is always the same repair, so withholding it would be a choice
    to make the reader guess.
    """
    try:
        health = OwnerClient().health()
    except OwnerUnavailable as exc:
        return {"available": False, "reason": str(exc)}
    except OwnerClientError as exc:
        return {"available": False, "reason": str(exc)}
    return {"available": True, **health}


@router.get("/api/fleet/providers")
def fleet_providers(project: Optional[str] = None) -> Dict[str, Any]:
    """The declared catalogue — names, models, and whether a credential is set.

    **What this route may NOT return, and the reason is the whole design.** No
    token, no endpoint carrying one, no header. A surface needs to know *which*
    providers exist and *whether* each is usable; it never needs the secret, and
    a route that returns one puts it in the browser, in the network log, and in
    whatever the browser caches.

    So the credential appears here as a BOOLEAN and nothing else. The boolean is
    `configured`, and it is not the same question as `requires_credential`:

    - `requires_credential: true, configured: false` → declared, not yet set up.
      A start on it will be refused, and the screen can say so before the click.
    - `requires_credential: false` → the CLI's own login answers for it, and
      `configured` says nothing about a credential this file holds.

    Collapsing those two into one flag is the false-absence class: a provider
    that works through a login would be shown as "not configured" and the reader
    would go looking for a key nobody needs.

    A configuration that cannot be read answers 503 with the file named. It is an
    operator's file, not the caller's mistake, and an empty catalogue would read
    as "this machine declares no providers" — a false zero.
    """
    try:
        cfg = providers_config.load()
    except ProviderError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    # What a start naming NOTHING would actually resolve to for this project.
    #
    # ⚠ Computed HERE, by the same resolver the start uses, rather than
    # re-derived by the screen. Found by looking at the running dashboard: the
    # screen's own preview said `anthropic · opus (machine default)` for a
    # project whose override sends it to `glm` — a confident, plausible, wrong
    # statement about which account the start would spend against, in the one
    # place this whole change exists to make visible. A client that models
    # precedence models it from what it can SEE, and it cannot see the
    # override; the only fix that stays fixed is not to model it there.
    #
    # `None` when it cannot be resolved — an incomplete configuration must not
    # stop the catalogue from being listed, and a gap here is rendered as one.
    resolved: Optional[Dict[str, Any]] = None
    try:
        root = next((str(p.get("path")) for p in _safe_registry() if project and p.get("name") == project), None)
        route = routing.resolve(routing.COORDINATE, project, root)
        resolved = {"provider": route.chosen.provider, "model": route.chosen.model, "effort": route.chosen.effort,
                    "kind": route.kind, "provenance": {"provider": route.layer, "model": route.layer}}
    except (ProviderError, routing.RoutingError) as exc:
        logger.info("fleet api: no resolvable default for %s: %s", project or "-", exc)

    return {
        "project": project,
        "resolved": resolved,
        "default_provider": cfg.default_provider,
        "default_model": cfg.default_model,
        "providers": [
            {
                "name": p.name,
                "harness": p.harness,
                "models": list(p.models),
                "default_model": p.default_model,
                "requires_credential": p.requires_credential,
                "configured": p.credential is not None,
                "usable": p.is_usable(),
            }
            for p in (cfg.providers[n] for n in cfg.provider_names())
        ],
    }


@router.get("/api/fleet/models/upstream")
def fleet_models_upstream(refresh: bool = False) -> Dict[str, Any]:
    """Does Anthropic list a model set-core does not ship, or does this machine's
    catalogue lack a shipped name? Advice only — see `providers.upstream`.

    A sync route, so it runs in the thread pool: a cold cache costs one fetch with
    a 10 s timeout and never blocks the event loop. `unknown` is a 200 with a
    reason, not an error — the check ran and could not measure, which the screen
    must be able to say.
    """
    from ..providers import upstream
    return upstream.check(refresh=refresh).to_dict()


@router.post("/api/fleet/agents")
def fleet_start_agent(body: StartAgentBody) -> Dict[str, Any]:
    """Start an agent through the owner service.

    This process never forks the agent itself. The dashboard runs with
    `KillMode=control-group` and restarts on every deploy, so an agent started
    here would join its control group and die with it (finding CB-1) — the
    defect the owner service exists to remove. A `503` when the owner is down is
    therefore the correct answer and not a degraded one: there is no local
    fallback that would not reintroduce the bug.
    """
    cwd = os.path.realpath(os.path.expanduser(body.cwd))
    if not os.path.isdir(cwd):
        raise HTTPException(status_code=400, detail=f"no such directory: {body.cwd}")
    allowed, why = _start_location_verdict(cwd)
    if not allowed:
        logger.info("fleet api: refused a start in %s (%s)", cwd, why)
        raise HTTPException(status_code=400, detail=_START_REFUSALS[why].format(cwd=cwd))

    goal = ((body.mandate.goal if body.mandate else None) or "").strip()
    # An agent starts a peer FOR something, and that something is exactly what
    # was being lost. A person may want only a terminal; making them type a goal
    # would produce a placeholder, and a placeholder goal is a false value.
    if body.requested_by and not goal:
        logger.info("fleet api: refused a start requested by an agent with no goal (%s)", body.label)
        raise HTTPException(
            status_code=400,
            detail="a start requested by an agent needs a goal: send `mandate.goal` "
                   "saying what the new agent is for")
    # A desk's label is its address; only desk resolution may take it.
    reserved = fleet_mandate.reserved_desk_project(
        body.label, [p.get("name") for p in _safe_registry() if p.get("name")])
    if reserved:
        raise HTTPException(
            status_code=400,
            detail=f"{body.label} is the label of {reserved}'s desk and cannot be used for another agent")

    project = _project_for(cwd)
    # An owner older than the mandate parameter would drop it silently. With a
    # goal that is a refusal (the agent would never be told); without one the
    # start goes ahead exactly as it did before, with no carrier.
    try:
        carrier = _owner_carries_mandates()
    except OwnerUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if goal and not carrier:
        raise HTTPException(
            status_code=503,
            detail="the agent owner service is older than this request and cannot carry a "
                   "mandate; restart it with set-fleet-owner-restart (it restores the held agents) "
                   "and try again")

    # An owner predating harness-selection would silently launch `claude` with an `agy`
    # model name rather than `agy`. Check before creating a mandate or asking the owner.
    try:
        choice = routing.choose_start(body.kind, body.provider, body.model, project=project, root=cwd)
    except (routing.RoutingError, ProviderError) as exc:
        logger.info("fleet api: refused %s, no route for kind %s", body.label, body.kind or routing.COORDINATE)
        raise HTTPException(status_code=400, detail=f"no route for this start: {exc}") from exc
    resolved_harness = _resolved_harness_for(provider=choice.provider, model=choice.model, project=project)
    if resolved_harness != providers_config.HARNESS_CLAUDE and not _owner_supports_harness():
        raise HTTPException(
            status_code=503,
            detail=f"the agent owner service is older than this request and cannot launch harness "
                   f"{resolved_harness!r}; restart it with set-fleet-owner-restart (it restores "
                   "the held agents) and try again")

    # EVERY framework start gets an id, goal or not: a mandate declared later
    # takes that id and is found by the agent's own session-start hook.
    mandate_id = fleet_mandate.new_id() if carrier else None
    record = None
    store = fleet_mandate.MandateStore()
    if goal:
        try:
            record = store.create(
                mandate_id=mandate_id, kind="work", goal=goal,
                scope={"paths": list(body.mandate.paths), "change": body.mandate.change},
                done_when=body.mandate.done_when,
                requested_by=None if body.requested_by == fleet_requester.OPERATOR else body.requested_by,
                project=project, cwd=cwd, label=body.label, source="start", carrier=True,
            )
        except (fleet_mandate.MandateStoreUnreadable, OSError) as exc:
            raise HTTPException(
                status_code=503,
                detail=f"the mandate store could not be written ({type(exc).__name__}); "
                       "the agent was not started") from exc
    try:
        agent = OwnerClient().start(
            label=body.label, cwd=cwd, rows=body.rows, cols=body.cols,
            requested_by=body.requested_by,
            provider=choice.provider, model=choice.model,
            effort=choice.effort, kind=choice.kind,
            project=project,
            # Sent only when there is something to send: a start without a
            # carrier is byte-for-byte the request it was before mandates existed.
            **({"mandate_id": mandate_id, "mandate_kind": "work"} if mandate_id else {}),
        )
    except (OwnerUnavailable, OwnerClientError) as exc:
        # Remove the mandate only when the start certainly did not reach the owner (B-358).
        if record is not None:
            if not getattr(exc, "sent", False):
                try:
                    store.remove(record["id"])
                except Exception as gone:  # noqa: BLE001
                    logger.warning("fleet api: mandate %s of a refused start was not removed (%s)",
                                   record["id"], type(gone).__name__)
            else:
                logger.warning(
                    "fleet api: start failed after send; keeping mandate %s (B-358)",
                    record["id"],
                )
        if isinstance(exc, OwnerUnavailable):
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        # The owner refused — a label already held, a scope already running. A
        # refusal is the caller's answer, not a server fault. The one exception
        # is a command the child cannot execute: nothing is held and retrying
        # changes nothing, so it answers like an unavailable owner instead.
        kind = getattr(exc, "kind", None)
        if kind in _KIND_STATUS:
            raise HTTPException(status_code=_KIND_STATUS[kind], detail=str(exc)) from exc
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if record is not None and agent.get("unit"):
        try:
            store.update(record["id"], unit=agent["unit"])
        except Exception as exc:  # noqa: BLE001 — the agent IS running
            logger.warning("fleet api: mandate %s has no unit recorded (%s)",
                           record["id"], type(exc).__name__)
    logger.info(
        "fleet api: started agent %s in %s (%s, pid %s, mandate %s)",
        agent["label"], cwd, why, agent.get("pid"),
        record["id"] if record else ("none declared" if mandate_id else "no carrier"),
    )
    if agent.get("unit"):
        try:
            fleet_cards.CardStore().begin(unit=agent["unit"], label=agent["label"],
                                          fields={"title": body.title, "work": body.work})
        except Exception as exc:  # noqa: BLE001 — the agent IS running
            logger.warning("fleet api: the card of %s was not written (%s)",
                           agent["label"], type(exc).__name__)
    agent["mandate"] = fleet_mandate.public(record)
    agent["mandate_absent"] = None if record else {"reason": fleet_mandate.ABSENT_NOT_DECLARED}
    return agent


class TmuxViewBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rows: int = 40
    cols: int = 120


@router.post("/api/fleet/agents/{pid}/tmux-view")
def fleet_tmux_view_start(pid: int, body: Optional[TmuxViewBody] = None) -> Dict[str, Any]:
    """Open a VIEWER on a foreign agent that runs inside tmux.

    The owner starts `tmux attach-session` on a pty it holds, and the answer's
    `label` is opened like any other held terminal. Nothing about the agent
    changes: it is not adopted, resumed or moved, and stopping the viewer
    detaches one tmux client.

    Everything is re-derived from the pid here — the browser names an agent, it
    never supplies a socket, a target or an argv. And the pid must be a live
    agent discovery knows: this route is not a way to attach to arbitrary tmux
    sessions on the machine.

    Idempotent: a viewer already held for the pane's session is returned, not
    started twice.
    """
    body = body or TmuxViewBody()
    agent = discover_agent(pid)
    if agent is None:
        raise HTTPException(status_code=404, detail=f"no live agent with pid {pid}")
    pane = fleet_tmux_view.pane_of(pid)
    if pane is None:
        raise HTTPException(
            status_code=409,
            detail=f"pid {pid} does not run inside a tmux pane this machine can reach",
        )
    session = fleet_tmux_view.session_of(pane)
    argv = fleet_tmux_view.viewer_argv(pane)
    if session is None or argv is None:
        raise HTTPException(
            status_code=409,
            detail=f"the tmux server {pane.server_pid} does not answer for pane {pane.pane}",
        )
    label = fleet_tmux_view.viewer_label(session)
    client = OwnerClient()
    try:
        held = {str(a.get("label")) for a in client.list_agents()}
        if label in held:
            logger.info("fleet api: tmux viewer %s already held for pid %s", label, pid)
            return {"label": label, "pid": pid, "pane": pane.pane, "started": False}
        started = client.start(
            label=label, cwd=agent.cwd or os.path.expanduser("~"), argv=argv,
            rows=body.rows, cols=body.cols,
        )
    except OwnerUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except OwnerClientError as exc:
        kind = getattr(exc, "kind", None)
        if kind in _KIND_STATUS:
            raise HTTPException(status_code=_KIND_STATUS[kind], detail=str(exc)) from exc
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    logger.info(
        "fleet api: started tmux viewer %s for pid %s (server %s, pane %s, viewer pid %s)",
        label, pid, pane.server_pid, pane.pane, started.get("pid"),
    )
    return {"label": label, "pid": pid, "pane": pane.pane, "started": True}


def _owner_has_feature(feature: str) -> bool:
    """Whether the owner on the other end advertises `feature`."""
    ask = getattr(OwnerClient(), "has_feature", None)
    if not callable(ask):
        return False
    try:
        return bool(ask(feature))
    except OwnerUnavailable:
        raise
    except OwnerClientError:
        return False


def _owner_carries_mandates() -> bool:
    """Whether the owner on the other end understands the mandate parameter.

    A client that cannot be asked at all is treated as one that cannot carry it: the
    start then goes out exactly as it always did. An owner that is DOWN is not that
    case and is raised, because the start is about to fail for the same reason.
    """
    return _owner_has_feature("mandate")


def _owner_supports_harness() -> bool:
    """Whether the owner on the other end understands non-claude harnesses."""
    return _owner_has_feature("harness-selection")


def _resolved_harness_for(
    *, provider: Optional[str], model: Optional[str], project: Optional[str],
) -> str:
    """The harness this start would resolve to, or `'claude'` when not resolvable here.

    A provider configuration fault is left to the owner's own resolution path (so error
    classification stays in one place); only a cleanly resolved non-claude harness triggers
    the owner-capability guard.
    """
    if not (provider or model or project):
        return providers_config.HARNESS_CLAUDE
    try:
        return providers_resolve(project=project, provider=provider, model=model).harness
    except ProviderError:
        return providers_config.HARNESS_CLAUDE


def _closing_of(label: str, reason: str) -> Optional[Dict[str, Any]]:
    """The closing record for the open mandate under a label, built BEFORE its stop.

    An agent with no mandate gets none here; the listing's gone-watch records it under
    `reason` instead of `gone`, because this close was asked for. Never raises.
    """
    _GONE_WATCH.expect(label, reason)
    try:
        held = fleet_mandate.open_by_label(fleet_mandate.MandateStore().all(), label)
    except Exception as exc:  # noqa: BLE001
        logger.warning("fleet api: the mandate of %s could not be read (%s)", label,
                       type(exc).__name__)
        # The end may still succeed on a later read; it must not end without a record.
        return close_record.failed_record(reason, "mandate-unreadable")
    if held is None:
        return None
    return close_record.build(reason, mandate=held)


def _end_mandate_of(label: str, reason: str,
                    closing: Optional[Dict[str, Any]] = None) -> None:
    """End the open mandate recorded under a label. Never fails the act that called it."""
    try:
        store = fleet_mandate.MandateStore()
        held = fleet_mandate.open_by_label(store.all(), label)
        if held is not None:
            store.end(held["id"], reason, closing=closing)
    except Exception as exc:  # noqa: BLE001 — the agent IS stopped
        logger.warning("fleet api: the mandate of %s was not ended (%s)", label, type(exc).__name__)


class TrustApproveBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["allow", "deny"] = "allow"


def _verify_trust_target_unstarted(label: str) -> Optional[int]:
    """Confirm `label` is a held interactive agent with no session log yet and `state == 'unknown'`."""
    held_list = OwnerClient().list_agents()
    held = next((a for a in held_list if a.get("label") == label), None)
    if not isinstance(held, dict) or not isinstance(held.get("pid"), int):
        raise fleet_trust_prompt.TrustPromptGone("no held terminal with that label")
    pid = int(held["pid"])
    agent = discover_agent(pid)
    if agent is None:
        raise fleet_trust_prompt.TrustPromptGone("agent process is not running")
    if agent.session_log is not None:
        raise fleet_trust_prompt.TrustPromptGone("agent session has already started")
    st = read_state(agent.session_log, record=agent.record)
    if st.state != "unknown":
        raise fleet_trust_prompt.TrustPromptGone("agent is no longer at startup trust prompt")
    return pid


@router.post("/api/fleet/agents/{label}/trust-approve")
def fleet_trust_approve_agent(label: str, body: Optional[TrustApproveBody] = None) -> Dict[str, Any]:
    """Deliver an explicit operator decision (`allow` or `deny`) to an active startup trust prompt (B-451)."""
    req = body or TrustApproveBody()
    try:
        return fleet_trust_prompt.approve_trust_prompt(
            label,
            req.decision,
            verify_unstarted=lambda: _verify_trust_target_unstarted(label),
        )
    except fleet_trust_prompt.TrustPromptGone as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except OwnerUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except OwnerClientError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/api/fleet/agents/{label}/stop")
def fleet_stop_agent(label: str, reason: str = "stopped") -> Dict[str, Any]:
    """Stop an agent the framework started. Never a consequence of closing a view.

    Addressed by label rather than by pid: the pid is what the *scope* currently
    holds and a pid is reused, while the label is what the framework named.

    The owner answers with what it actually FOUND, and the three cases are
    different acts rather than shades of one: an agent it holds, an **orphan**
    (a framework scope whose terminal died with a previous owner — stopping that
    is the first half of recovery), and nothing at all, which is a 404. A session
    the framework never started has no scope of this name, so it cannot be
    reached through this route in any of the three.

    ⚠ An earlier version of this docstring said the owner "refuses anything it
    does not hold". It did not — measured 2026-08-18, stopping a label that had
    never existed answered `{"gone": true}` with a 200. The prose was the only
    place the guarantee existed, which is the same defect this module's route
    ordering had.
    """
    # fleet-close-record: the idle sweep says it is the closer, so the record says so too.
    # The mandate itself ends `stopped` either way — `idle-close` is not a mandate reason.
    if reason not in ("stopped", "idle-close"):
        raise HTTPException(status_code=400, detail=f"unknown stop reason {reason!r}")
    closing = _closing_of(label, reason)
    try:
        result = OwnerClient().stop(label)
    except OwnerUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except OwnerClientError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    # A stop that stopped nothing is a 404, never a success: the screen would
    # otherwise confirm that an agent had been stopped when there had never
    # been one.
    if not result.get("found"):
        raise HTTPException(status_code=404, detail=f"no agent named {label} is running")

    logger.info(
        "fleet api: stopped agent %s (%s, gone=%s)",
        label, result.get("population"), result.get("gone"),
    )
    _end_mandate_of(label, "stopped", closing)
    return result


# --------------------------------------------------------------------------- #
# The arrangement — groups, order, parked (D-2, decided 2026-08-19)
# --------------------------------------------------------------------------- #

class LayoutBody(BaseModel):
    """A whole arrangement, replaced at once.

    Whole-document rather than per-move, because a drag is not one edit: moving a
    project changes the position of everything after it, and a per-move API would
    have to describe that as a sequence the client could interleave wrongly.
    `base_version` is what makes replacing safe — see the route.
    """

    groups: List[Dict[str, Any]] = []
    parked: List[str] = []
    #: The unassigned block's order. A preference, not a membership: a name here
    #: that later joins a group is dropped rather than tracked in two places.
    ungrouped_order: List[str] = []
    #: Where the draggable dividers sit, or `None` to leave them as they are.
    #:
    #: `None` rather than `{}` because the project column posts groups and says
    #: nothing about dividers, and "I am not mentioning these" must not mean
    #: "delete these". Dividers are normally written through their own route,
    #: which does not bump the version this body's `base_version` guards.
    splits: Optional[Dict[str, Any]] = None
    #: Which views are docked where, keyed by PROJECT (2026-08-20), or `None` to
    #: leave them as they are — the same omission rule as `splits`, and for the
    #: same reason. A flat list is refused rather than accepted and re-keyed:
    #: it is the shape that made docking screen-wide, and silently adopting it
    #: would put a dock in a project nobody chose.
    docks: Optional[Dict[str, List[Dict[str, Any]]]] = None
    base_version: Optional[int] = None


class RenameAgentBody(BaseModel):
    """The new name, and nothing else.

    Deliberately not a general "update the agent" body: a rename is the only
    property of a held agent this framework may change from outside, and a route
    that took a bag of fields would be a different thing wearing this one's name.
    """

    new_label: str


@router.post("/api/fleet/agents/{label}/rename")
def fleet_rename_agent(label: str, body: RenameAgentBody) -> Dict[str, Any]:
    """Give a running agent a different name. It keeps running.

    Addressed by label like `stop`, for the same reason: a pid is reused, a label
    is what the framework named.

    Three writes, and the order is what makes a half-done rename harmless. The
    owner's map first — it is the only one that can refuse, and until it succeeds
    nothing has happened. Then the durable record and the layout, both of which
    are corrections to documents that would otherwise name something that no
    longer exists. Neither of the two is allowed to fail the request: the agent
    HAS been renamed at that point, and answering with an error would tell the
    reader the opposite of what is true. They are reported instead.
    """
    # A desk's label is its address on the bus and the invariant that keeps a
    # project to one desk. So a desk is not renamed, and nothing else may take a
    # registered project's desk label.
    held_mandate = None
    try:
        held_mandate = fleet_mandate.open_by_label(fleet_mandate.MandateStore().all(), label)
    except Exception as exc:  # noqa: BLE001 — an unreadable store must not block a rename
        logger.warning("fleet api: rename %s: the mandate store could not be read (%s)",
                       label, type(exc).__name__)
    if held_mandate is not None and held_mandate["kind"] == "desk":
        raise HTTPException(status_code=400,
                            detail=f"{label} is a project's desk; its label is its address and cannot be changed")
    reserved = fleet_mandate.reserved_desk_project(
        body.new_label, [p.get("name") for p in _safe_registry() if p.get("name")])
    if reserved:
        raise HTTPException(
            status_code=400,
            detail=f"{body.new_label} is the label of {reserved}'s desk and cannot be given to another agent")
    try:
        agent = OwnerClient().rename(label, body.new_label)
    except OwnerUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except OwnerClientError as exc:
        # A refusal — not held, name taken, nameless. 409, like every other
        # owner refusal on this surface; the message is the owner's own.
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    new_label = str(agent.get("label") or body.new_label)
    carried: Dict[str, Any] = {"record": 0, "docked": 0, "splits": 0}
    if held_mandate is not None:
        try:
            fleet_mandate.MandateStore().update(held_mandate["id"], label=new_label)
            carried["mandate"] = 1
        except Exception as exc:  # noqa: BLE001 — never fail a done rename
            logger.warning("fleet api: rename %s -> %s: the mandate keeps the old label (%s)",
                           label, new_label, type(exc).__name__)
    session_id, project = None, None
    try:
        pid = agent.get("pid")
        found = discover_agent(int(pid)) if pid else None
        if found is not None:
            session_id, project = found.session_id, found.project_name
    except Exception as exc:                       # never fail a done rename
        logger.warning("fleet api: rename %s -> %s: cannot resolve the session (%s)",
                       label, new_label, type(exc).__name__)

    if session_id:
        try:
            carried["record"] = roster.relabel(str(session_id), new_label, project=project)
        except Exception as exc:
            logger.warning("fleet api: rename %s -> %s: the record was not updated (%s)",
                           label, new_label, type(exc).__name__)
    else:
        logger.warning(
            "fleet api: rename %s -> %s: no session id, so the record keeps the old name "
            "and a restore would bring it back under it", label, new_label,
        )

    try:
        carried.update(fleet_layout.relabel_dock("agent", label, new_label))
        # The hand-made tab order is keyed by the same identity, so it needs the
        # same carry. Without it a renamed agent keeps its old key in the stored
        # list and drops to the end of the strip — the reader's arrangement
        # changing for a reason that is nowhere on screen.
        carried["agent_order"] = fleet_layout.relabel_agent_order(label, new_label)
    except Exception as exc:
        logger.warning("fleet api: rename %s -> %s: the layout was not updated (%s)",
                       label, new_label, type(exc).__name__)

    logger.info("fleet api: renamed agent %s to %s (pid %s); carried %s",
                label, new_label, agent.get("pid"), carried)
    return {"agent": agent, "renamed_from": label, "carried": carried}


@router.get("/api/fleet/layout")
def fleet_get_layout() -> Dict[str, Any]:
    """The stored arrangement, JOINED to what discovery actually found.

    The join is the point, and it is what keeps a hand-made arrangement from
    quietly becoming the inventory. A project the user arranged that no longer
    runs anywhere comes back under `missing` rather than simply not rendering; a
    project that exists but was never arranged comes back under `ungrouped`
    rather than falling out of the screen. Neither silence would look like an
    error to anyone.
    """
    stored = fleet_layout.load()
    names = [p.name for p in discover_projects(discover_agents(include_oneshot=False),
                                               registered=_safe_registry(),
                                               messaging=_safe_messaging())]
    return fleet_layout.apply_to(stored, names)


class WiresBody(BaseModel):
    shown: bool


@router.put("/api/fleet/layout/wires")
def fleet_put_wires(body: WiresBody) -> Dict[str, Any]:
    """Store the wire view's shown/hidden choice — nothing else moves."""
    try:
        shown = fleet_layout.save_wires(body.shown)
    except OSError as exc:
        logger.error("fleet api: cannot store wires_shown: %s", exc)
        raise HTTPException(status_code=500,
                            detail=f"cannot store wires_shown: {exc}") from exc
    return {"wires_shown": shown}


@router.put("/api/fleet/layout")
def fleet_put_layout(body: LayoutBody) -> Dict[str, Any]:
    """Replace the arrangement, refusing a write based on a version you no longer hold.

    Optimistic concurrency rather than last-write-wins, because what is being
    overwritten is hand-made and two dashboard tabs are ordinary. The loser of a
    silent race would find an arrangement they never made, with no event to
    explain it and no way back — so a stale write is a 409 the client can
    resolve, not a success nobody notices.
    """
    try:
        saved = fleet_layout.save(
            {"groups": body.groups, "parked": body.parked,
             "ungrouped_order": body.ungrouped_order, "splits": body.splits,
             "docks": body.docks},
            base_version=body.base_version,
        )
    except LayoutConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except OSError as exc:
        logger.error("fleet api: cannot write the arrangement: %s", exc)
        raise HTTPException(status_code=500, detail=f"cannot write the arrangement: {exc}") from exc

    names = [p.name for p in discover_projects(discover_agents(include_oneshot=False),
                                               registered=_safe_registry(),
                                               messaging=_safe_messaging())]
    return fleet_layout.apply_to(saved, names)


# --------------------------------------------------------------------------- #
# the roster — what was here before the machine went down
# --------------------------------------------------------------------------- #

@router.get("/api/fleet/roster")
def fleet_roster_projects() -> Dict[str, Any]:
    """Every project with a recorded list, newest first.

    Its own route rather than a field on the agent listing, because this is what
    the EMPTY screen needs: after a reboot no project holds an agent, so the
    column offers nothing to click and a per-project read would need a name
    nobody can supply.
    """
    live = fleet_live_session_ids()
    listed = roster.projects(live_session_ids=live)
    if live is None:
        for item in listed:
            item["running"] = None
    return {"projects": listed, "liveness_known": live is not None}


@router.get("/api/fleet/roster/{project}")
def fleet_roster(project: str) -> Dict[str, Any]:
    """One project's recorded list, with resumability measured NOW.

    `record_exists` is carried rather than inferred from an empty list: "never
    recorded" and "recorded and empty" are different states, and the screen says
    different things about them.

    **`running` is added HERE and not in `roster.read()`**, which deliberately
    consults nothing a reboot destroys — that is the property the whole module
    exists for. This layer may ask, and must: found by looking at the running
    screen 2026-08-21, the control read "Restore 7 agents" for a project whose
    seven sessions were all alive, so it promised an act that would have skipped
    every one of them. Resumable is about the transcript; restorable is about
    the transcript AND nobody being on it.

    `liveness_known` is false when it could not be asked, and then `running` is
    `None` on every entry rather than `False` — a gap is not a zero, and a zero
    here is the number the surface would subtract.
    """
    answer = roster.read(project)
    live = fleet_live_session_ids()
    for entry in answer["entries"]:
        entry["running"] = None if live is None else (entry.get("session_id") in live)
    answer["liveness_known"] = live is not None
    return answer


class RestoreBody(BaseModel):
    """Which recorded entries to bring back — or, absent, all of them.

    Still no `argv`, for the reason recorded on `StartAgentBody`: an HTTP route
    running an arbitrary command list is a different thing from a button that
    starts an agent. What this body adds is a *selection*, which the route
    deliberately did not have when it shipped — and the three states of that
    selection are not interchangeable:

    - the body absent entirely, or `keys` absent → the whole recorded list, which
      is exactly what this route has always done;
    - `keys` present and empty → nothing;
    - `keys` present and populated → those entries.

    A list of strings, and nothing else: a value of another shape is refused with
    a 422 rather than coerced, because a coerced key silently names no entry and
    a restore that quietly attempts fewer entries than it was asked for reads
    like one that attempted them all.
    """

    keys: Optional[List[str]] = None


@router.post("/api/fleet/roster/{project}/restore")
def fleet_roster_restore(project: str, body: Optional[RestoreBody] = None) -> Dict[str, Any]:
    """Bring back the recorded list for one project — all of it, or a selection.

    The known-roots guard is passed in from here rather than resolved in the
    fleet layer, which is domain-free and must not read the project registry.
    Passing it is not optional: `POST /api/fleet/agents` refuses a cwd outside
    that set, and a second route that admits what the first refuses is the guard
    being deleted one caller at a time.
    """
    try:
        return fleet_restore.restore(project,
                                     keys=body.keys if body is not None else None,
                                     known_roots=_known_roots(),
                                     mandates=fleet_mandate.MandateStore())
    except OwnerUnavailable as exc:
        # Nothing was attempted, so this is one answer about the request rather
        # than N answers about N entries.
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.get("/api/fleet/roster/{project}/{key:path}/peek")
def fleet_roster_peek(project: str, key: str,
                      limit: int = Query(6, ge=1, le=60)) -> Dict[str, Any]:
    """The last turns of a RECORDED session — read, never resumed.

    The question this answers is the one a person has in front of a list where
    six entries carry the same label and differ only by an age: *which
    conversation was this*. The answer is on disk, in the transcript that entry
    would be resumed from, and reading its end costs a tail read (B-80).

    **Addressed by the roster key rather than by a pid**, because a pid is
    exactly what a recorded entry does not have — that is the condition the
    roster exists for. `{key:path}` for the reason the forget route below
    already gives: an entry with no session id is keyed on a synthetic name
    containing a slash, and those must be addressable in order to be REFUSED
    with a reason rather than being silently unreachable.

    **Two failures, deliberately different answers.** A key the record does not
    hold is a 404 — that entry is not in the record, which is a bug or a race
    with a forget. A recorded entry whose transcript is gone is a 200 carrying a
    `problem`, because that is information about the agent, and it is the same
    fact `not_resumable_reason` already states on the same entry.

    ⚠ Nothing here is cached or written down. The framework may READ a project's
    data at runtime and must persist none of it — so this reads on request and
    returns, and every diagnostic names the file and the failure kind rather
    than a line of content.
    """
    entries = {str(e.get("key")): e for e in roster.read(project)["entries"]}
    entry = entries.get(key)
    if entry is None:
        raise HTTPException(status_code=404,
                            detail=f"no entry {key} recorded for {project}")

    if not entry.get("session_log"):
        # Not an empty conversation, and the sentence comes from the ENTRY
        # rather than being written a second time here. `roster.read()` has
        # already decided why this entry cannot be resumed — no session id was
        # ever recorded, or the transcript for the one that was is gone — and a
        # second phrasing of the same fact would drift from the one the row
        # beside it is showing.
        payload: Dict[str, Any] = {
            "turns": [],
            "problem": entry.get("not_resumable_reason") or "there is nothing recorded to read",
        }
    else:
        payload = read_conversation(entry.get("session_log"), limit=limit)

    payload["key"] = key
    payload["project"] = project
    payload["label"] = entry.get("label")
    payload["last_seen"] = entry.get("last_seen")
    # Stated with the turns, always: a bounded read of a long conversation must
    # not be able to read as the whole of it.
    payload["limit"] = limit
    return payload


@router.delete("/api/fleet/roster/{project}/{key:path}")
def fleet_roster_forget(project: str, key: str) -> Dict[str, Any]:
    """Drop one entry from a project's record.

    A `key:path` because an entry with no session id is keyed on a synthetic
    name containing a slash, and a route that could not address it would leave
    exactly the entries a user most wants gone — the ones the runtime never
    named — unremovable.
    """
    if not roster.forget(project, key):
        raise HTTPException(status_code=404, detail=f"no entry {key} recorded for {project}")
    return {"project": project, "forgotten": key}


@router.get("/api/fleet/agents/{pid}/state")
def fleet_agent_state(pid: int) -> Dict[str, Any]:
    """One agent's measured state, without touching the rest of the fleet (task 6.2).

    The listing endpoint already carries state for every agent, and that is the
    right shape for a list. This exists for the other motion: a tile that is open
    and refreshing, which would otherwise re-measure 22 agents to redraw one.

    `unknown_reason` is present only when the state could NOT be determined, and
    its absence is meaningful — it means the state IS determined. A state field
    that always carries a reason string teaches the reader to ignore it.
    """
    agent = discover_agent(pid)
    if agent is None:
        raise HTTPException(status_code=404, detail=f"no live agent with pid {pid}")

    state = read_state(agent.session_log, record=agent.record)
    return {
        "pid": agent.pid,
        "name": agent.name,
        "session_id": agent.session_id,
        "binding_confirmed": agent.binding_confirmed,
        # Same field as the list payload, from the same helper — two payloads
        # computing this separately is two chances to disagree.
        **_cache_and_context_payload(agent),
        "sources": agent.sources,
        # Which sources were asked and did not know. A shorter `sources` list is
        # only meaningful against the set that was consulted: without this,
        # "known to one source" and "known to one of three" render identically,
        # and the second is the one worth looking at.
        "sources_missing": agent.sources_missing,
        "state": state.state,
        "tool": state.tool,
        "tool_elapsed_seconds": state.tool_elapsed,
        "other_tools": state.other_tools,
        "last_movement_seconds": state.last_movement_age,
        "unknown_reason": state.reason,
        "waiting_for": state.waiting_for,
        "declaration_ignored": state.declaration_ignored,
        # The attention axis, same fields and same meanings as the listing.
        "attention": state.attention,
        "input_wait_seconds": state.input_wait_seconds,
        "runtime_status": state.runtime_status,
        "background_running": state.background_running,
        "subagent_movement_seconds": state.subagent_movement_age,
        "last_human_input_seconds": state.last_human_input_age,
        "last_prompt_submitted_at": getattr(state, "last_prompt_submitted_at", None),
        "handover": state.handover,
        # Repeated from the listing on purpose: a caller polling this endpoint
        # alone would otherwise have no way to learn that a quiet agent may be
        # mid-turn, and would present `quiet` as "nothing is happening".
        "quiet_means": "no outstanding tool call as of the session log's last flush",
    }


# --------------------------------------------------------------------------- #
# Starting a WORK UNIT — through the engine's one command (task 5.10)
# --------------------------------------------------------------------------- #

#: The engine's command entry point, invoked as a command and never imported.
#: `set_orch` may not import `set_workcycle` (engine design D10), and this is the
#: interface that exists for exactly this purpose: the engine's contract names
#: the framework's surface as a caller and says there is no second mechanism.
ENGINE_COMMAND = "set-work-cycle"

#: ⚠ SECOND COPY of `set_workcycle.runner.StreamSink.TERMINATOR` — `set_orch` may
#: not import the engine (D10). `tests/unit/test_fleet_api.py` imports both and
#: fails when they diverge; without it a renamed terminator would make every
#: finished recording read as truncated, silently.
_STREAM_TERMINATOR = "__stream_end__"

#: The one subcommand that starts a unit. Named here so the argv this route
#: builds is checkable; `tests/unit/test_fleet_api.py` asserts against the
#: engine's own parser, where `run` carries `starts_a_unit=True`.
ENGINE_RUN = "run"


class StartUnitBody(BaseModel):
    """What the screen may ask the ENGINE for.

    Deliberately not a superset of `StartAgentBody`. This route does not take a
    label, an argv or a command: it builds the engine's argv itself, so there is
    no parameter through which a second start path could be smuggled in.
    """

    change: str
    cwd: str
    #: The agent session this unit belongs to. The engine refuses a project name
    #: here, and that refusal is carried through rather than pre-empted — its
    #: wording is the engine's to own.
    seat: str
    limit: Optional[int] = None
    model: Optional[str] = None
    rows: int = 40
    cols: int = 120
    requested_by: Optional[str] = None


@router.get("/api/fleet/work-cycle")
def fleet_work_cycle(cwd: str) -> Dict[str, Any]:
    """What the engine can drive in this project, and what its runs came to.

    Two sources, deliberately not one. **Records** are read straight off disk —
    that is what the engine's contract promises, and it means this renders with
    nothing running, which is the case a reader most needs. **What is runnable**
    is asked of the engine, because resolving it needs the task file parsed and
    the dependency graph walked, and `set_orch` may not import the engine (D10).

    An engine that is not installed is an ANSWER here, not an empty screen:
    `plan.available` is false with the reason, and the recorded runs still render.
    Turning a missing capability into missing data is the failure this avoids.
    """
    root = os.path.realpath(os.path.expanduser(cwd))
    if not os.path.isdir(root):
        raise HTTPException(status_code=400, detail=f"no such directory: {cwd}")

    tree = wc_plan.read_plan(root, "")
    runs = [p.as_dict() for p in fleet_purpose.read_purposes(root)]

    changes: List[Dict[str, Any]] = []
    listed = tree.payload.get("changes")
    if listed is None and tree.available:
        # The engine ran and could not list them. Said, not shown as none — the
        # two are different answers and only one of them is about the project.
        changes = []
    for name in (listed or []):
        one = wc_plan.read_plan(root, name)
        changes.append({
            "change": name,
            "runnable": one.runnable,
            "selected": one.selected,
            "reasons": one.payload.get("reasons") or {},
            "available": one.available,
            "reason": one.reason,
            "runs": [r for r in runs if r.get("change") == name],
        })

    return {
        "project_root": root,
        # `adopted` is None when the engine could not be asked at all — never
        # False, which would say something about the project that nobody measured.
        "adopted": tree.adopted,
        # The engine's own `missing` when it answered, its refusal otherwise —
        # never the raw payload, which is how this first rendered.
        "not_adopted_reason": ("" if tree.adopted
                               else str(tree.payload.get("missing") or tree.reason)),
        "engine": {"available": tree.available, "reason": tree.reason},
        "changes_dir": tree.payload.get("changes_dir"),
        "changes_listed": listed is not None,
        "changes_error": tree.payload.get("changes_error", ""),
        "changes": changes,
        # Every run, including those whose change the listing did not reach. A run
        # that exists must not vanish because its change could not be enumerated.
        "runs": runs,
    }


@router.get("/api/fleet/work-cycle/stream")
def fleet_work_cycle_stream(cwd: str, change: str, unit_id: str,
                            limit: int = 2000) -> Dict[str, Any]:
    """A finished run's own stream, read back from the project's runtime area.

    A RECORDING, and it says so: a reader shown terminal-looking output with no
    marker will take it for a live session, which is the false-value shape this
    screen keeps having to design against.
    """
    root = os.path.realpath(os.path.expanduser(cwd))
    rel = os.path.join(fleet_purpose.RUN_STATE_REL, change, f"{unit_id}.stream.jsonl")
    path = os.path.realpath(os.path.join(root, rel))
    if not path.startswith(root + os.sep):
        raise HTTPException(status_code=400, detail="that unit is not in this project")
    if not os.path.isfile(path):
        # 404 with the distinction ON it: no stream file means no session was
        # started for this unit, which is not the same as a session that said
        # nothing (an existing file holding only a terminator).
        raise HTTPException(status_code=404, detail={
            "error": "no-stream",
            "detail": "no session stream was recorded for this unit",
        })

    events: List[Dict[str, Any]] = []
    complete = False
    total = 0
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    payload = json.loads(line)
                except ValueError:
                    continue
                if isinstance(payload, dict) and payload.get("type") == _STREAM_TERMINATOR:
                    complete = True
                    continue
                total += 1
                if len(events) < limit:
                    events.append(payload)
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"could not read the stream: {exc}")

    return {
        "kind": "recording",
        "change": change, "unit_id": unit_id,
        "events": events,
        "total": total,
        "truncated": total > len(events),
        # ⚠ False here means the run did not finish writing — killed, or still
        # running. It is NOT "we could not tell", and the screen must not render
        # a truncated recording as a complete one.
        "complete": complete,
    }


@router.post("/api/fleet/units")
def fleet_start_unit(body: StartUnitBody) -> Dict[str, Any]:
    """Start one work unit by RUNNING the engine's command under an owned pty.

    Not by spawning an agent and hoping. A run started outside the engine is
    absent from the engine's recorded state — which is the source the rest of
    this screen reads (task 3.9) — so the surface would have started something
    it then could not describe. That is why the engine's contract says any
    caller uses this entry point and no second mechanism exists, and why this
    route builds the argv rather than accepting one.

    The pty is the framework's, exactly as for a bare session: the difference is
    WHAT runs inside it, not who owns it. The label says which of the two this
    is, because a screen that cannot tell a work unit from a hand-started shell
    cannot report either honestly.
    """
    # The SAME two refusals as the bare start, deliberately reusing the same
    # check rather than a second one: a directory this screen may start a unit
    # in and one it may start a session in are the same set, and two checks that
    # are meant to agree drift.
    root = os.path.realpath(os.path.expanduser(body.cwd))
    if not os.path.isdir(root):
        raise HTTPException(status_code=400, detail=f"no such directory: {body.cwd}")
    if root not in _known_roots():
        raise HTTPException(
            status_code=400,
            detail=f"{root} is not a project this screen knows; register it first",
        )

    # ⚠ The REQUESTER, not this surface. Until 2026-08-29 this was the literal
    # "fleet-surface" for every run the screen started, while the seat that
    # actually asked travelled only to the owner as `requested_by` — which lives
    # exactly as long as the owner process does. So the engine's record answered
    # *what started this* and never *who*, which is the question somebody has
    # when they find a run they did not start. The literal survives as a fallback
    # for a caller that identified nobody: there the surface really is the only
    # true answer, and inventing a seat would be worse than naming the mechanism.
    argv = [ENGINE_COMMAND, "--tree", root, "--change", body.change, ENGINE_RUN,
            "--seat", body.seat,
            "--started-by", body.requested_by or "fleet-surface"]
    if body.limit is not None:
        argv += ["--limit", str(body.limit)]
    if body.model:
        argv += ["--model", body.model]

    # A label that says what it is. `unit-` is not decoration: the terminal
    # column, the stop action and the recovery path all key on the label, and a
    # unit run and a bare shell need to be distinguishable there without asking
    # anything else.
    label = f"unit-{body.change}-{body.seat}".replace("/", "-").replace("#", "-")
    try:
        result = OwnerClient().start(
            label=label, cwd=root, argv=argv, rows=body.rows, cols=body.cols,
            requested_by=body.requested_by,
        )
    except OwnerUnavailable as exc:
        # 503 and no local fallback, for the same reason as the bare start:
        # starting it in this process rebuilds finding CB-1, where a dashboard
        # restart took every agent it had started with it.
        raise HTTPException(status_code=503, detail=str(exc))
    except OwnerClientError as exc:
        # A command the child cannot execute is not a conflict — nothing is held,
        # nothing is racing, and retrying changes nothing. It joins the owner-down
        # family because the repair is the same SHAPE: something on this machine
        # has to be fixed before any start can work, and the screen already has a
        # place to say so instead of offering a control that fails when used.
        if getattr(exc, "kind", None) == "command-not-resolvable":
            raise HTTPException(status_code=503, detail=str(exc))
        raise HTTPException(status_code=409, detail=str(exc))

    result["kind"] = "work-unit"
    result["change"] = body.change
    result["engine_argv"] = argv
    logger.info("fleet api: work unit started for change=%s seat=%s label=%s",
                body.change, body.seat, label)
    return result


# --------------------------------------------------------------------------- #
# Instruction (tasks 6.3, 6.6) — the write half
# --------------------------------------------------------------------------- #


class InstructBody(BaseModel):
    """One instruction, to one session.

    No recipient field: the address is the pid in the path, resolved here to a
    seat. Letting the caller name a seat would make the route a general-purpose
    bus client, and a mistyped seat would then be a message to the wrong agent
    rather than a 404 about a pid that is not running.
    """

    text: str
    #: `REQUEST` by default — see `instruct.send_instruction`. A caller may send
    #: a `QUESTION`; a `FACT` is allowed and will correctly report that it woke
    #: nobody, which is the honest outcome rather than a refusal.
    kind: str = "REQUEST"


@router.post("/api/fleet/agents/{pid}/instruct")
def fleet_instruct_agent(pid: int, body: InstructBody) -> Dict[str, Any]:
    """Send one instruction, and report what the CHANNEL says became of it.

    The outcome is carried verbatim from the bus and is never inferred from the
    fact that this route returned 200. That distinction is the whole point of
    task 6.3: an HTTP 200 here means *the send was made and answered*, which is
    compatible with the message reaching nobody — so the body carries `accepted`
    and `outcome` as two separate fields and `delivered_to_agent` as a third.

    The agent is re-discovered by pid rather than trusted from the caller, for
    the same reason the log route does it: a pid is reused, and instructing
    whatever session a stale pid now maps to would deliver one person's message
    to another's agent.

    A **fresh** roster is read here rather than the cached one the listing uses.
    The cache exists so a poll does not spawn a process per tile; an outcome
    depends on who is live at this instant, and a ten-second-old answer to that
    question is exactly the kind of stale measurement this screen exists to
    avoid.
    """
    agent = discover_agent(pid)
    if agent is None:
        raise HTTPException(status_code=404, detail=f"no live agent with pid {pid}")
    if not (body.text or "").strip():
        raise HTTPException(status_code=400, detail="an empty instruction is not sent")

    seats = fleet_instruct.read_seats()
    mandates = _mandates_for_listing()
    prior_session_ids: tuple = ()
    if mandates:
        owned = _owned_by_pid()
        held = (owned or {}).get(agent.pid, {})
        unit = held.get("unit") or fleet_scopes.scope_of(agent.pid)
        mandate_record = fleet_mandate.join(
            mandates, pid=agent.pid, unit=unit, session_id=agent.session_id,
        )
        if mandate_record:
            prior_session_ids = tuple(mandate_record.get("session_ids") or ())
    can = fleet_instruct.instructability(
        agent.session_id, seats, fallback_session_ids=prior_session_ids,
    )
    if not can.instructable:
        # 409 rather than 400 or 503: the request is well formed and the service
        # is up — this agent simply has no address. The reason travels in the
        # body so the surface can put it where the input would be (task 4.4),
        # rather than rendering a generic failure.
        raise HTTPException(status_code=409, detail={
            "error": "not-instructable", "reason": can.reason, "pid": pid,
            "session_id": agent.session_id,
        })

    state = read_state(agent.session_log, record=agent.record)
    waiters = fleet_instruct.live_waiters()
    report = fleet_instruct.send_instruction(
        can.seat, body.text, kind=body.kind, state=state.state, waiters=waiters)

    payload = report.as_dict()
    payload["pid"] = pid
    payload["session_id"] = agent.session_id
    # How many waiters this session has, next to the outcome. Measured: one
    # session owned four at once, so this is a count and not a flag — and a zero
    # here is the remedy the surface offers (task 7.7), not a failure.
    payload["waiters_here"] = report.waiters
    if report.outcome == fleet_instruct.REFUSED:
        # The bus refused. Reported as a 409 with the channel's own words rather
        # than retried without the address: an unresolvable addressee is exactly
        # when a broadcast is most tempting and most wrong.
        raise HTTPException(status_code=409, detail=payload)
    return payload


@router.get("/api/fleet/waiters")
def fleet_waiters() -> Dict[str, Any]:
    """Every waiter process, and which of them have no session left.

    Shown next to the agents reported as having no waiter, because the offer to
    *install* one is exactly the moment somebody is adding to the pile.

    Three values where a boolean would do, and the third is why: `orphaned` is
    what may be removed, `live` is what must not be, and `undeterminable` is a
    waiter whose session cannot be read — treated as live, listed, and never
    offered. Collapsing the third into either of the others is the only way to
    get this wrong, and one direction of that mistake kills a live waiter.
    """
    waiters = fleet_instruct.live_waiters()
    if waiters is None:
        # The process table could not be read — `/proc` on Linux, `ps` on macOS.
        # Not an empty list: "no waiters" is an invitation to install one, and
        # "we could not look" is not. Named by what it means rather than by one
        # platform's mechanism, since the reader now has two.
        return {"measured": False, "reason": "the process table could not be read",
                "waiters": [], "orphaned": [], "orphaned_count": 0}

    live = live_session_ids()
    agy_unbound = unbound_agy_live()
    orphans = {w.pid for w in fleet_instruct.orphaned_waiters(waiters, live, agy_unbound_live=agy_unbound)}
    rows = []
    for w in waiters:
        if not w.session_known:
            status = "undeterminable"
        elif w.pid in orphans:
            status = "orphaned"
        else:
            status = "live"
        rows.append({"pid": w.pid, "session_id": w.session, "cwd": w.cwd,
                     "rooms": list(w.rooms), "status": status,
                     "removable": status == "orphaned"})
    return {
        # False when session liveness could not be determined at all — in which
        # case nothing is orphaned, by rule, and the surface must say why rather
        # than showing a clean list.
        "measured": live is not None,
        "reason": None if live is not None else "session liveness could not be determined",
        "waiters": rows,
        "orphaned": sorted(orphans),
        "orphaned_count": len(orphans),
    }


@router.post("/api/fleet/waiters/{pid}/remove")
def fleet_remove_waiter(pid: int) -> Dict[str, Any]:
    """Stop ONE named waiter. There is deliberately no bulk form of this route.

    A cleanup endpoint that takes a list is one mistaken list away from killing
    live waiters, and a killed live waiter is invisible: the agent it belonged to
    merely looks quiet, and the next instruction sent to it sits unread.

    The pid is re-resolved to a waiter identity inside `remove_waiter` rather
    than trusted from a candidate list the caller read seconds ago — pids are
    recycled, and a stale candidate list is how a cleanup aims at something else.
    Every refusal is a 409 carrying its reason, because "its session is alive" is
    information for the reader, not an error to swallow.
    """
    result = fleet_instruct.remove_waiter(
        pid, live_sessions=live_session_ids(), agy_unbound_live=unbound_agy_live(),
    )
    if not result.get("removed"):
        raise HTTPException(status_code=409, detail=result)
    return result


# --------------------------------------------------------------------------- #
# The terminal, both directions (tasks 5.3 and 6.4)
# --------------------------------------------------------------------------- #

class DocksBody(BaseModel):
    """Which view instances ONE PROJECT has docked, and to which edge.

    `project` is required and has no default. Docking used to be screen-wide,
    and a body that can omit the project is the shape that produced that —
    see `fleet_put_docks`.
    """

    project: str
    docks: List[Dict[str, Any]] = []


@router.put("/api/fleet/layout/docks")
def fleet_put_docks(body: DocksBody) -> Dict[str, Any]:
    """Store the docking of views alone, leaving the arrangement untouched.

    Its own route for the same reason the divider positions have one: the
    whole-document PUT is guarded by `base_version`, and docking a view is not
    an edit to the hand-made arrangement that guard protects.

    Note what this route does NOT carry: the SIZE of a docked view. That is a
    divider position and goes through the divider route, because a docked view's
    edge is a divider like any other. Two stores for one edge is how a screen
    ends up rendering a width nobody set.

    **It carries the PROJECT, and refuses a body without one (2026-08-20).**
    Docking was stored screen-wide, so a terminal docked in one project occupied
    the same edge in every other project — where nothing could render in it, and
    the band could only report that this project has no such agent. A dock's
    identity is an agent's terminal label, and a label belongs to a project;
    the project was the missing half of the key, not a scoping preference.
    """
    project = (body.project or "").strip()
    if not project:
        raise HTTPException(status_code=400, detail="docking needs the project it belongs to")
    try:
        stored = fleet_layout.save_docks(body.docks, project=project)
    except OSError as exc:
        logger.error("fleet api: cannot write the docking: %s", exc)
        raise HTTPException(status_code=500, detail=f"cannot write the docking: {exc}") from exc
    return {"project": project, "docks": stored}


class AgentOrderBody(BaseModel):
    """One project's hand-made agent order: the keys, in the order they sit in.

    `project` is required and has no default, for the reason `DocksBody` states:
    an order is a fact about ONE project's agents, and a body that can omit the
    project is the shape that made docking screen-wide.
    """

    project: str
    order: List[str] = []


@router.put("/api/fleet/layout/agent-order")
def fleet_put_agent_order(body: AgentOrderBody) -> Dict[str, Any]:
    """Store the order of a project's agents, leaving the arrangement untouched.

    Its own route for the same reason docking and the divider positions have
    one: the whole-document PUT is guarded by `base_version`, and dragging a tab
    is not an edit to the hand-made project arrangement that guard protects.
    Putting it there would force a choice between bumping the version — so the
    reader's next group edit conflicts with their own dragging — and skipping the
    guard on the very route that exists to guard.

    The keys are the client's: a terminal label, a name, or `pid:<n>`. This layer
    stores a sequence of strings and never asks what they name, which is also why
    it cannot prune the ones that are not running.
    """
    project = (body.project or "").strip()
    if not project:
        raise HTTPException(status_code=400, detail="an agent order needs the project it belongs to")
    try:
        stored = fleet_layout.save_agent_order(body.order, project=project)
    except OSError as exc:
        logger.error("fleet api: cannot write the agent order: %s", exc)
        raise HTTPException(status_code=500, detail=f"cannot write the agent order: {exc}") from exc
    return {"project": project, "order": stored}


class SplitsBody(BaseModel):
    """Where the draggable dividers sit, in CSS pixels, keyed by divider."""

    splits: Dict[str, Any] = {}


@router.put("/api/fleet/layout/splits")
def fleet_put_splits(body: SplitsBody) -> Dict[str, Any]:
    """Store the divider positions alone, leaving the arrangement untouched.

    A separate route rather than a field on the whole-document PUT, for a reason
    that is about failure rather than tidiness: that PUT is guarded by
    `base_version`, and a drag of an edge would have to either bump the version —
    making the next group edit in the same tab conflict with the user's own
    dragging — or skip the guard, which would put an unguarded write on the route
    that protects the hand-made arrangement.

    Last-write-wins here is the deliberate choice: what is lost in a race is one
    number, re-dragged in a second.
    """
    try:
        stored = fleet_layout.save_splits(body.splits)
    except OSError as exc:
        logger.error("fleet api: cannot write the divider positions: %s", exc)
        raise HTTPException(status_code=500, detail=f"cannot write the divider positions: {exc}") from exc
    return {"splits": stored}


def _release_held_question(label: str) -> None:
    """B-214: the person is at this terminal, so a question held on the relay comes back to it."""
    from ..fleet import question_relay as qr
    try:
        pid = next((a.get("pid") for a in OwnerClient().list_agents() if a.get("label") == label), None)
        if pid:
            qr.release_on_terminal_enter(int(pid))
    except Exception as exc:  # noqa: BLE001 — typing must never fail on this
        logger.warning("fleet terminal: held-question check on %s failed (%s)", label, type(exc).__name__)


@router.websocket("/ws/fleet/agents/{label}/terminal")
async def fleet_terminal(websocket: WebSocket, label: str) -> None:
    """Relay one framework-owned terminal to a browser, in both directions.

    **Wire shape, and the split is deliberate.** Terminal bytes travel as BINARY
    frames in both directions; control travels as JSON text. Terminal output is
    not text — a read can end mid-UTF-8, which is ordinary on a pty — so carrying
    it as a string would force a lossy decode at the boundary, silently, in the
    direction that looks like data. Control messages are structured and rare, so
    they pay for JSON without anyone noticing.

        server → browser   binary  raw terminal output
                           text    {"event": "attached"|"ended", ...}
        browser → server   binary  keystrokes, verbatim
                           text    {"resize": {"rows": n, "cols": n}}

    **Nothing is persisted** (task 5.3): bytes pass through and are not written
    down, cached, or logged. The diagnostics below name the stream and the
    failure kind only — never a byte of what crossed it.

    **This is not the agent's lifetime.** Closing the view detaches; it never
    stops the agent (task 5.4). The owner keeps holding the pty, and another
    viewer — or the same one, later — attaches to the same terminal and is sent
    the buffered tail so its first screen is the screen as it already is.
    """
    await websocket.accept()
    stream = OwnerStream(label)
    try:
        ack = await stream.open()
    except OwnerUnavailable as exc:
        # Said out loud rather than closed silently: a terminal that opens onto
        # nothing is a black rectangle the reader has no way to interpret.
        await websocket.send_json({"event": "unavailable", "reason": str(exc)})
        await websocket.close(code=1011)
        return
    except OwnerClientError as exc:
        await websocket.send_json({"event": "refused", "reason": str(exc)})
        await websocket.close(code=1008)
        return

    await websocket.send_json({"event": "attached", **ack})
    logger.info(
        "fleet terminal: a browser attached to %s (%s replayed bytes, truncated=%s)",
        label, ack.get("replayed_bytes"), ack.get("replay_truncated"),
    )

    async def to_browser() -> None:
        async for data, replay in stream.frames():
            del replay          # the replay marker was already reported in `attached`
            await websocket.send_bytes(data)

    async def to_agent() -> None:
        while True:
            message = await websocket.receive()
            if message.get("type") == "websocket.disconnect":
                return
            if (payload := message.get("bytes")) is not None:
                fleet_drafts.feed(label, payload)
                await stream.write(payload)
                if b"\r" in payload:
                    # B-214: Enter in this terminal hands a relay-held question back here.
                    await asyncio.to_thread(_release_held_question, label)
                continue
            text = message.get("text")
            if not text:
                continue
            try:
                control = json.loads(text)
            except ValueError:
                logger.warning("fleet terminal: unparseable control message on %s", label)
                continue
            if size := control.get("resize"):
                await stream.resize(int(size["rows"]), int(size["cols"]))

    pump_out = asyncio.create_task(to_browser())
    pump_in = asyncio.create_task(to_agent())
    try:
        # Either direction ending ends the session: a terminal that can still
        # type but shows nothing, or shows output but cannot type, is worse than
        # one that closed — it looks like it is working.
        done, pending = await asyncio.wait(
            {pump_out, pump_in}, return_when=asyncio.FIRST_COMPLETED
        )
        for task in pending:
            task.cancel()
        for task in done:
            # A task cancelled by a server shutdown has no exception to read: asking for it
            # raises CancelledError, which surfaced as six "Exception in ASGI application"
            # tracebacks on every set-web restart with terminals open.
            if task.cancelled():
                continue
            if (exc := task.exception()) is not None and not isinstance(exc, WebSocketDisconnect):
                logger.warning("fleet terminal: %s relay ended: %s", label, type(exc).__name__)
    except WebSocketDisconnect:
        pass
    finally:
        await stream.close()
        logger.info("fleet terminal: a browser detached from %s", label)


# --------------------------------------------------------------------------- #
# installing a module into a project — task 6.5
#
# The most dangerous action this screen can take. Everything else here reads;
# this WRITES into a repository the framework does not own. What makes it safe
# is not this route: it is the machinery underneath — the hash ledger, the
# `protected` and `once` rules, committed deletions read as intent, tombstones,
# the ownership checks, and a `dry_run` that is honest about its blast radius.
# This route's only jobs are to refuse a target the screen never showed, and to
# hand the installer's report back UNCHANGED.
# --------------------------------------------------------------------------- #

class InstallBody(BaseModel):
    module: str
    dry_run: bool = True


@router.post("/api/fleet/projects/{name}/install")
def fleet_install_module(name: str, body: InstallBody) -> Dict[str, Any]:
    """Install one module into one project, and return what the installer said it did.

    `dry_run` defaults to **True**, and that default is the decision. A preview is
    the documented way to approach every other write into a consumer tree
    (`set-project init --dry-run`), and a route whose default writes would make
    "I clicked it to see what it does" a destructive act.

    The report is returned as the installer produced it — every file written, every
    file skipped with its reason, and `changed_nothing` stated in its own right. This
    route does not summarise, reorder or interpret it. A surface that runs an installer
    and renders "done" has re-created one layer up exactly the silence the installer's
    contract forbids: an install that left six files alone because the project had
    edited them is a *good* outcome and a *misleading* screen unless the screen says it.
    """
    from ..module_install import InstallRefused, install_module, resolve_module

    target = None
    for project in discover_projects(discover_agents(include_oneshot=False),
                                     registered=_safe_registry(),
                                     messaging=_safe_messaging()):
        if project.name == name:
            target = project
            break
    if target is None or not target.root:
        # A project the screen never listed. Refused rather than resolved from the
        # filesystem: accepting any path that exists would let this endpoint write
        # into a directory nothing on the screen ever offered.
        raise HTTPException(status_code=404, detail=f"no project named {name!r} is listed")
    if not os.path.isdir(target.root):
        raise HTTPException(
            status_code=409,
            detail=f"{name} is listed but its directory is not readable; refusing to install",
        )

    try:
        decl = resolve_module(body.module)
        report = install_module(decl, target.root, dry_run=body.dry_run)
    except InstallRefused as exc:
        # 409, not 400: the request is well-formed and the project is real. What is
        # wrong is the state — a missing requirement, an ambiguous name, a module that
        # does not ship here — and that distinction is what tells a reader whether to
        # fix their click or fix their project.
        logger.info("fleet api: install refused (%s into %s): %s", body.module, name, exc)
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        logger.error("fleet api: install of %s failed: %s", body.module, exc)
        raise HTTPException(status_code=500, detail=f"install failed: {exc}") from exc

    return {
        "module": report.module,
        "project": name,
        "dry_run": body.dry_run,
        "written": list(report.written),
        "skipped": [{"path": s.path, "reason": s.reason} for s in report.skipped],
        # Stated as its own field rather than left to be derived from an empty list.
        # A caller that computes it from `written` is a second copy of the rule, and
        # `len(written) == 0` is exactly the check that reads as success.
        "changed_nothing": report.changed_nothing,
        "lines": report.as_lines(),
    }


# --------------------------------------------------------------------------- #
# Wave boards — every known project's boards, summarised for the header
# --------------------------------------------------------------------------- #

@router.get("/api/fleet/waveboards")
def fleet_waveboards() -> Dict[str, Any]:
    """One summary per `docs/waveboard/*.json` in every project the list knows.

    The registry and the messaging registry only, without agent discovery: the
    names match the project column, and a board read does not pay for a process
    walk. Read-only; see `fleet/waveboards.py` for what is and is not returned.
    """
    from ..fleet.waveboards import read_waveboards

    projects = discover_projects([], registered=_safe_registry(), messaging=_safe_messaging())
    return {"boards": read_waveboards(projects)}


# --------------------------------------------------------------------------- #
# Waiting on you — the owner's queue (change fleet-waiting-on-you)
# --------------------------------------------------------------------------- #

@router.get("/api/fleet/waiting-on-you")
def fleet_waiting_on_you() -> Dict[str, Any]:
    """Everything waiting on the owner, as one answer another surface can read.

    Four sources, each with its own count and measured flag; the total sums the
    measured ones only. Item titles are read now and returned — never logged or
    stored (the aggregator logs counts and source names only).
    """
    from ..fleet.waiting import build_queue

    return build_queue()


# --------------------------------------------------------------------------- #
# Question relay — the switch, its readiness, and what waits on the channel
# --------------------------------------------------------------------------- #

def _relay_payload() -> Dict[str, Any]:
    from ..fleet import question_relay as qr

    state = qr.readiness()
    now = time.time()
    waiting = []
    proposals: Dict[Any, Dict[str, Any]] = {}
    try:
        from ..fleet import auto_answer_worker as aw
        proposals = aw.verdict_view(now)
    except Exception as exc:  # a broken pending store must not hide the waiting list
        logger.warning("fleet api: auto-answer pending read failed: %s", type(exc).__name__)
    # Whether the decider is expected to look at a call at all (fleet-relay-board, row
    # status): without this a call with no verdict yet cannot be told apart from one the
    # decider will never read, and "decider reading" would be a guess.
    auto_enabled, decide_bound = False, None
    try:
        from ..fleet import auto_answer as aa
        auto_enabled, decide_bound = aa.enabled(), aa.decide_timeout_s()
    except Exception as exc:
        logger.warning("fleet api: auto-answer switch read failed: %s", type(exc).__name__)
        aa = None  # type: ignore[assignment]
    labels: Dict[str, Optional[str]] = {}

    def _auto_off(session_id: str) -> Optional[str]:
        if not auto_enabled:
            return "off"
        if aa is None or not session_id:
            return None
        try:
            def resolve(sid: str) -> Optional[str]:
                if sid not in labels:
                    labels[sid] = aa.label_of_session(sid)
                return labels[sid]
            return "agent" if aa.agent_off(session_id, resolve_label=resolve) else None
        except Exception as exc:  # the status degrades to "your answer"-side, never hides a row
            logger.warning("fleet api: auto-answer off-list read failed: %s", type(exc).__name__)
            return None

    for rec in qr.list_waiting():
        started = rec.get("started")
        auto_off = _auto_off(str(rec.get("session_id") or ""))
        waiting.append({
            "id": rec.get("id"),
            "session_id": rec.get("session_id"),
            "project": rec.get("project"),
            "questions": rec.get("questions"),
            # question (no kind) | permission | continuation — additive; the header still
            # counts all three, because each one is a blocking point waiting on the channel.
            "kind": rec.get("kind") or "question",
            "target": rec.get("target"),
            "seconds": (now - started) if isinstance(started, (int, float)) else None,
            "release_requested": bool(rec.get("release_requested")),
            # fleet-auto-answer: the decider's verdict on this call — a proposal that will be
            # written unless a human answers (`seconds_left`), or why it will not be.
            "auto_answer": proposals.get(rec.get("id")),
            # Whether the decider reads this call: False with `auto_off` "off" (the machine's
            # switch) or "agent" (this agent is on the off list).
            "auto_on": auto_off is None,
            "auto_off": auto_off,
        })
    try:
        unwired = qr.unwired_projects()
    except Exception as exc:  # the header must still render the switch and the waiting list
        logger.warning("fleet api: unwired-project scan failed: %s", type(exc).__name__)
        unwired = []
    return {**state, "waiting": waiting, "unwired": unwired, "decide_timeout_s": decide_bound}


@router.get("/api/fleet/question-relay")
def fleet_question_relay() -> Dict[str, Any]:
    """Whether agents' blocking questions go to the chat channel, and which are waiting there.

    Read from the machine's local config and the relay's own waiting records — the hook
    that does the relaying is a separate process in every session, so the switch has to be
    a file it can read, and the waiting state has to be one it writes.
    """
    return _relay_payload()


class RelayToggleBody(BaseModel):
    enabled: bool


@router.post("/api/fleet/question-relay")
def fleet_question_relay_toggle(body: RelayToggleBody) -> Dict[str, Any]:
    """Turn the relay on or off. On is refused, naming the missing keys, while not ready."""
    from ..fleet import question_relay as qr

    try:
        qr.set_enabled(body.enabled)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    logger.info("fleet api: question relay %s", "on" if body.enabled else "off")
    payload = _relay_payload()
    if body.enabled:
        # A switch-on reaches the questions already open (fleet-relay-backfill): the hook of
        # a question asked while the switch was off has returned, so nothing else will.
        from ..fleet import relay_backfill as rb
        from ..fleet import auto_answer as aa
        payload["backfill"] = rb.pull_in("relay-on", decide_waiting=aa.enabled())
    return payload


@router.post("/api/fleet/question-relay/release/{session_id}")
def fleet_question_relay_release(session_id: str) -> Dict[str, Any]:
    """Hand one waiting question back to its terminal; the hook lets go within one poll."""
    from ..fleet import question_relay as qr

    if not qr.request_release(session_id):
        raise HTTPException(status_code=404, detail="no question is waiting for that session")
    return _relay_payload()


# --------------------------------------------------------------------------- #
# Automatic answers — the switch, the pending proposals, the decision log
# --------------------------------------------------------------------------- #

class AutoAnswerToggleBody(BaseModel):
    enabled: bool


@router.get("/api/fleet/auto-answer")
def fleet_auto_answer() -> Dict[str, Any]:
    """The switch, whether the relay is wired to the decider, and the live proposals."""
    from ..fleet import auto_answer_worker as aw

    return aw.status()


@router.post("/api/fleet/auto-answer")
def fleet_auto_answer_toggle(body: AutoAnswerToggleBody) -> Dict[str, Any]:
    """Turn automatic answering on or off (machine-local config, read by every decision)."""
    from ..fleet import auto_answer_worker as aw

    aw.set_enabled(body.enabled)
    logger.info("fleet api: auto answer %s", "on" if body.enabled else "off")
    payload = aw.status()
    if body.enabled:
        # The questions already open reach the decider too (fleet-relay-backfill): those in
        # fleet terminals are pulled in, those already on the channel are decided, not re-posted.
        from ..fleet import relay_backfill as rb
        payload["backfill"] = rb.pull_in("auto-answer-on", decide_waiting=True)
    return payload


class AutoAnswerAgentBody(BaseModel):
    label: Optional[str] = None
    session: Optional[str] = None
    off: bool


@router.post("/api/fleet/auto-answer/agent")
def fleet_auto_answer_agent(body: AutoAnswerAgentBody) -> Dict[str, Any]:
    """Turn automatic answers off (or back on) for ONE agent — by its fleet terminal label, or
    by session id for a session outside the fleet (fleet-auto-answer-session-off)."""
    from ..fleet import auto_answer as aa
    from ..fleet import auto_answer_worker as aw

    if bool(body.label) == bool(body.session):
        raise HTTPException(status_code=422, detail="name the agent by label or by session, one of them")
    entry = f"label:{body.label}" if body.label else f"session:{body.session}"
    try:
        aa.set_agent_off(entry, body.off)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return aw.status()


@router.get("/api/fleet/auto-answer/decisions")
def fleet_auto_answer_decisions(limit: int = 30) -> Dict[str, Any]:
    """The newest decision-log records, newest first. Read on request, never cached (D13)."""
    from ..fleet import auto_answer_worker as aw

    limit = max(1, min(int(limit), 200))
    return {"decisions": aw.read_log(limit)}


@router.post("/api/fleet/auto-answer/{call_id}/send")
def fleet_auto_answer_send(call_id: str) -> Dict[str, Any]:
    """Send the decider's proposal as the operator's own answer, now (the person's act, so
    no exclusion, bar or window applies). 409 with the reason when it cannot be sent."""
    from ..fleet import auto_answer_worker as aw

    why = aw.send_proposal(call_id)
    if why is not None:
        raise HTTPException(status_code=409, detail=why)
    return aw.status()


@router.post("/api/fleet/auto-answer/{call_id}/cancel")
def fleet_auto_answer_cancel(call_id: str) -> Dict[str, Any]:
    """Cancel a pending proposal. The question keeps waiting for a human answer; the
    worker re-reads the record before it writes and logs the outcome `cancelled`."""
    from ..fleet import auto_answer_worker as aw

    if not aw.cancel(call_id):
        raise HTTPException(status_code=404, detail="no pending automatic answer with that id")
    return aw.status()


# --------------------------------------------------------------------------- #
# PM mode — one agent at a time, chosen for the reader
# --------------------------------------------------------------------------- #

@router.get("/api/fleet/pm")
def fleet_pm(seconds_since_input: Optional[float] = Query(None)) -> Dict[str, Any]:
    """What PM mode is presenting, and everything the frame around it shows.

    `seconds_since_input` is supplied by the browser because that is where the
    fact lives — the keystroke went into a terminal the client holds. It decides
    only whether a pending switch may be offered; the decision itself is made
    server-side, so a client that forgets to send it cannot silently disable the
    guard for everyone.

    Running a cycle here rather than on a timer keeps the cost tied to somebody
    actually looking: the mode is off by default, and off means no invocation.
    """
    from ..fleet.pm import session as pm_session

    # Started, never awaited: a cycle makes a model call and the browser polls
    # this. The snapshot returned is whatever the last completed cycle left,
    # and `cycling` says one is in flight — a surface that froze while deciding
    # what to show would be worse than one that shows the previous answer.
    if pm_session.due():
        pm_session.cycle_in_background()
    return pm_session.snapshot(seconds_since_input=seconds_since_input)


class PmToggleBody(BaseModel):
    enabled: bool


@router.post("/api/fleet/pm")
def fleet_pm_toggle(body: PmToggleBody) -> Dict[str, Any]:
    """Turn the mode on or off. Touches NO agent either way.

    It is a way of looking at the fleet, not a way of operating it — a toggle
    that also acted on agents would be one nobody dares press to find out what
    it does.
    """
    from ..fleet.pm import session as pm_session

    if body.enabled:
        pm_session.enable()
        pm_session.cycle_in_background()
    else:
        pm_session.disable()
    return pm_session.snapshot()


@router.post("/api/fleet/pm/advance")
def fleet_pm_advance() -> Dict[str, Any]:
    """Move on IF the presented agent resumed, and report whether it did.

    `advanced: false` is an ordinary answer, not an error: it is what an
    unanswered question, an interrupt, or an unreadable log all produce, and the
    screen stays where it is.
    """
    from ..fleet.pm import session as pm_session

    advanced = pm_session.advance()
    payload = pm_session.snapshot()
    payload["advanced"] = advanced
    return payload


@router.post("/api/fleet/pm/defer")
def fleet_pm_defer() -> Dict[str, Any]:
    """Set the presented item aside. It stays queued, demoted, and counted."""
    from ..fleet.pm import session as pm_session

    pm_session.queue.defer()
    return pm_session.snapshot()


@router.post("/api/fleet/pm/dismiss/{pid}")
def fleet_pm_dismiss(pid: int) -> Dict[str, Any]:
    """Drop an item without answering it. Counted, never silently forgotten."""
    from ..fleet.pm import session as pm_session

    pm_session.queue.dismiss(pid)
    return pm_session.snapshot()


@router.post("/api/fleet/pm/refuse/{pid}")
def fleet_pm_refuse(pid: int) -> Dict[str, Any]:
    """Decline THIS interruption while THIS item is on screen.

    Scoped to the presented item on purpose: refusing once must not silence the
    same offer forever, only while the reader is still on what they were on.
    """
    from ..fleet.pm import session as pm_session

    pm_session.queue.refuse(pid)
    return pm_session.snapshot()


@router.post("/api/fleet/pm/present/{pid}")
def fleet_pm_present(pid: int) -> Dict[str, Any]:
    """Put a specific queued item on screen — the switch a countdown performs."""
    from ..fleet.pm import session as pm_session

    pm_session.queue.present(pid)
    return pm_session.snapshot()


@router.post("/api/fleet/pm/back")
def fleet_pm_back() -> Dict[str, Any]:
    """One step back through what was presented. Marks nothing dealt with."""
    from ..fleet.pm import session as pm_session

    pm_session.queue.back()
    return pm_session.snapshot()


@router.post("/api/fleet/pm/forward")
def fleet_pm_forward() -> Dict[str, Any]:
    """One step forward, bounded by the queue's own position."""
    from ..fleet.pm import session as pm_session

    pm_session.queue.forward()
    return pm_session.snapshot()


# --------------------------------------------------------------------------- #
# Auto-close of long-idle agents (openspec change fleet-idle-close)
# --------------------------------------------------------------------------- #

class IdleCloseBody(BaseModel):
    """Either field, or both. An absent field is left as it is."""

    model_config = ConfigDict(extra="forbid")
    enabled: Optional[bool] = None
    hours: Optional[float] = None


IDLE_CLOSE_MIN_HOURS = 6.0
IDLE_CLOSE_MAX_HOURS = 24.0 * 30


def _idle_close_status() -> Dict[str, Any]:
    from ..fleet import idle_close

    try:
        threshold_h = idle_close.threshold_hours()
        threshold_error = None
    except ValueError as exc:
        threshold_h, threshold_error = idle_close.DEFAULT_HOURS, str(exc)
    listing = fleet_agents(include_oneshot=False)
    answer = idle_close.status(
        idle_close.across_clears(idle_close.listed_agents(listing)),
        threshold_s=threshold_h * 3600,
        timer=idle_close.timer_state(),
        closed=idle_close.read_log(),
        live_ids=fleet_live_session_ids(),
        now=time.time(),
    )
    answer["threshold_error"] = threshold_error
    return answer


@router.get("/api/fleet/idle-close")
def fleet_idle_close() -> Dict[str, Any]:
    """The daily auto-close: on/off, threshold, next run, who goes next, who went."""
    return _idle_close_status()


@router.get("/api/fleet/repo-sync")
def fleet_repo_sync(days: Optional[float] = Query(None, ge=1, le=365)) -> Dict[str, Any]:
    """Every recently active project's commit, push and worktree state (openspec fleet-repo-sync).

    Computed per request and never cached: the screen asks only when the table is opened or
    refreshed, and no route or cycle calls this on its own.
    """
    from ..fleet import repo_sync
    return repo_sync.collect(days)


class RepoSyncFetchBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    projects: Optional[List[str]] = None
    days: Optional[float] = None


class RepoSyncHiddenBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    project: str
    hidden: bool


@router.post("/api/fleet/repo-sync/hidden")
def fleet_repo_sync_hidden(body: RepoSyncHiddenBody) -> Dict[str, Any]:
    """Hide a project from the repo-sync table, or bring it back. Touches no repository."""
    from ..fleet import repo_sync
    from ..project_registry import load_projects
    if body.project not in {p.get("name") for p in load_projects()}:
        raise HTTPException(status_code=404, detail="not a registered project")
    return {"hidden": repo_sync.set_hidden(body.project, body.hidden)}


@router.post("/api/fleet/repo-sync/fetch")
def fleet_repo_sync_fetch(body: RepoSyncFetchBody) -> Dict[str, Any]:
    """`git fetch --all --prune` across the listed (or named) projects — the only network act."""
    from ..fleet import repo_sync
    return repo_sync.fetch(body.projects, body.days)


@router.post("/api/fleet/idle-close")
def fleet_idle_close_set(body: IdleCloseBody) -> Dict[str, Any]:
    """Switch the daily run on or off and/or change the threshold. Answers the new status."""
    from .. import local_config
    from ..fleet import idle_close

    if body.hours is not None:
        if not (IDLE_CLOSE_MIN_HOURS <= body.hours <= IDLE_CLOSE_MAX_HOURS):
            raise HTTPException(status_code=422, detail=(
                f"hours must be between {IDLE_CLOSE_MIN_HOURS:g} and {IDLE_CLOSE_MAX_HOURS:g}"))
        local_config.set_value(idle_close.CONFIG_KEY, body.hours)
        logger.info("fleet api: idle-close threshold set to %sh", body.hours)
    if body.enabled is not None:
        try:
            idle_close.set_enabled(body.enabled)
        except (OSError, subprocess.SubprocessError) as exc:
            raise HTTPException(status_code=500, detail=f"systemctl failed ({type(exc).__name__})") from exc
    return _idle_close_status()
