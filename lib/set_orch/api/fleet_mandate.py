"""Fleet routes for mandates, desks, engagements and the relation map.

    POST /api/fleet/mandates                    — declare a mandate for an agent that has none
    POST /api/fleet/desks/resolve               — find or start a project's desk for a request
    POST /api/fleet/engagements/{id}/sent       — the asker reports where its request is on the bus
    POST /api/fleet/engagements/{id}/failed     — the asker reports that the send did not happen
    POST /api/fleet/engagements/{id}/withdraw   — the asker takes a request back
    GET  /api/fleet/engagements                 — engagements, by asker / project / state
    POST /api/fleet/engagements/takeover-round  — interrupt or replace stalled desks, once
    GET  /api/fleet/map                         — projects, agents, and the relations between them

Kept out of `api/fleet.py` on purpose: that module is the inventory and the terminal, and it
is edited by several sessions at once. This one only reads it — the live rows, the registry,
the start-location verdict — and adds the routes that join the mandate, desk and engagement
records to them.

**Every text field here is display-only.** A goal, a subject, a role and a flow are the
operator's or an agent's own words. They pass through to the response and are never logged:
log lines carry ids, kinds, states and reason classes only.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict

from .. import routing
from ..providers.errors import ProviderError
from ..fleet import close_record
from ..fleet import desk as fleet_desk
from ..fleet import engagement as fleet_engagement
from ..fleet import instruct as fleet_instruct
from ..fleet import mandate as fleet_mandate
from ..fleet import takeover as fleet_takeover
from ..fleet.owner_client import OwnerClient, OwnerClientError, OwnerUnavailable
from . import fleet as fleet_api

logger = logging.getLogger(__name__)

router = APIRouter()

#: An engagement that failed is shown on the map for this long, then drops off it.
FAILED_VISIBLE_SECONDS = 3600.0

#: How long one inventory read serves the MAP. A read costs seconds (it is the whole
#: discovery pass), and the map is a view several readers may hold open at once. Never
#: used for a decision — declaring, resolving and sweeping always read fresh.
MAP_LISTING_MAX_AGE = 10.0
_MAP_LISTING: List[Any] = []


def _listing_for_map() -> Dict[str, Any]:
    """The inventory for the map, reused for a few seconds. Raises what the read raises."""
    now = time.monotonic()
    if _MAP_LISTING and now - _MAP_LISTING[0] < MAP_LISTING_MAX_AGE:
        return _MAP_LISTING[1]
    listing = fleet_api.fleet_agents(include_oneshot=False)
    _MAP_LISTING[:] = [now, listing]
    return listing


# --------------------------------------------------------------------------- #
# Shared reads
# --------------------------------------------------------------------------- #

def _live_rows() -> Optional[List[Dict[str, Any]]]:
    """Every live agent row of the inventory, flat — or None when it cannot be built."""
    try:
        # Decisions (desk resolution, waiting for a newly started desk's seat) must not
        # read a cached bus roster that predates the seat registration.
        fleet_instruct.forget_seats()
        listing = fleet_api.fleet_agents(include_oneshot=False)
    except Exception as exc:  # noqa: BLE001 — the caller reports `unmeasured`
        logger.warning("fleet mandate api: the inventory could not be read (%s)", type(exc).__name__)
        return None
    return [row for group in listing.get("projects") or [] for row in group.get("agents") or []]


def _registry() -> List[Dict[str, Any]]:
    return [{"name": p.get("name"), "root": p.get("path"), "archived": p.get("archived") is True}
            for p in fleet_api._safe_registry() if p.get("name")]


def _start_location_ok(root: str) -> bool:
    try:
        allowed, _why = fleet_api._start_location_verdict(os.path.realpath(os.path.expanduser(root)))
    except Exception as exc:  # noqa: BLE001
        logger.warning("fleet mandate api: start-location could not be decided (%s)", type(exc).__name__)
        return False
    return bool(allowed)


# --------------------------------------------------------------------------- #
# Declaring a mandate after the fact
# --------------------------------------------------------------------------- #

class DeclareBody(BaseModel):
    """A mandate for an agent that has none. Name the agent by label or by session id."""

    model_config = ConfigDict(extra="forbid")

    goal: str
    label: Optional[str] = None
    session_id: Optional[str] = None
    paths: List[str] = []
    change: Optional[str] = None
    done_when: Optional[str] = None
    requested_by: Optional[str] = None


@router.post("/api/fleet/mandates")
def fleet_declare_mandate(body: DeclareBody) -> Dict[str, Any]:
    """Record a mandate for a running agent that has none, and say whether it will be told.

    An agent the framework started carries a mandate id in its environment even when it was
    given no goal; the declaration takes that id, so the agent's own session-start hook finds
    it at the next start, clear or compaction. An agent the framework did not start has no
    such id and no hook: the record is for the screen, and the answer says so.
    """
    if not body.goal.strip():
        raise HTTPException(status_code=400, detail="a mandate needs a goal")
    if not body.label and not body.session_id:
        raise HTTPException(status_code=400, detail="name the agent: `label` or `session_id`")
    rows = _live_rows()
    if rows is None:
        raise HTTPException(status_code=503, detail="the fleet inventory could not be read")
    row = next((r for r in rows
                if (body.label and r.get("terminal_label") == body.label)
                or (body.session_id and r.get("session_id") == body.session_id)), None)
    if row is None:
        raise HTTPException(status_code=404, detail="no live agent matches that label or session id")
    if row.get("mandate"):
        raise HTTPException(status_code=409,
                            detail=f"this agent already has mandate {row['mandate']['id']}")
    if (row.get("mandate_absent") or {}).get("reason") == fleet_mandate.ABSENT_UNMEASURED:
        raise HTTPException(status_code=503, detail="the mandate store could not be read")

    carried = fleet_mandate.mandate_id_of_pid(int(row["pid"])) if row.get("pid") else None
    try:
        record = fleet_mandate.MandateStore().create(
            mandate_id=carried, kind="work", goal=body.goal,
            scope={"paths": list(body.paths), "change": body.change},
            done_when=body.done_when, requested_by=body.requested_by,
            project=row.get("project"), cwd=row.get("cwd"),
            label=row.get("terminal_label"), source="declared",
            carrier=bool(carried), session_id=row.get("session_id"),
        )
    except fleet_mandate.MandateError as exc:
        raise HTTPException(status_code=409 if exc.kind == "id-taken" else 400, detail=str(exc)) from exc
    except (fleet_mandate.MandateStoreUnreadable, OSError) as exc:
        raise HTTPException(status_code=503,
                            detail=f"the mandate store could not be written ({type(exc).__name__})") from exc
    logger.info("fleet mandate api: declared %s for pid %s (carrier=%s)",
                record["id"], row.get("pid"), bool(carried))
    # From the RECORD, not from the local variable: what is reported as "will be told" must
    # be what was written down.
    return {**fleet_mandate.public(record), "carrier": record["carrier"]}


# --------------------------------------------------------------------------- #
# The desk
# --------------------------------------------------------------------------- #

class ResolveBody(BaseModel):
    """A request for a project. The text of the request is NOT part of this body.

    The asker sends it on the bus itself, as itself; this route only finds — or starts — the
    session that will receive it, and records that an engagement exists.
    """

    model_config = ConfigDict(extra="forbid")

    project: str
    #: The asker's own bus seat. Recorded as a claim, like every requester.
    requested_by: Optional[str] = None
    kind: str = "REQUEST"
    #: A short label for the map. Never the request itself.
    subject: Optional[str] = None


def _start_desk(*, label: str, cwd: str, project: str, mandate_id: str,
                mandate_kind: str, requested_by: Optional[str]) -> Dict[str, Any]:
    """Start a desk through the owner, mapping its answers onto the resolver's two errors."""
    try:
        choice = routing.choose_start(routing.COORDINATE, None, None, project=project, root=cwd)
    except (routing.RoutingError, ProviderError) as exc:
        raise fleet_desk.StartFailed("start-refused", f"the desk has no route: {exc}") from exc
    try:
        return OwnerClient().start(
            label=label, cwd=cwd, project=project, requested_by=requested_by,
            provider=choice.provider, model=choice.model, effort=choice.effort, kind=choice.kind,
            mandate_id=mandate_id, mandate_kind=mandate_kind,
        )
    except OwnerUnavailable as exc:
        raise fleet_desk.StartFailed(
            "owner-unavailable", str(exc), maybe_started=bool(getattr(exc, "sent", False))
        ) from exc
    except OwnerClientError as exc:
        if getattr(exc, "kind", None) == "owner-too-old":
            # Not "unavailable": the owner answers, it just predates the parameter. The
            # message names the restart that fixes it.
            raise fleet_desk.StartFailed("start-refused", str(exc)) from exc
        if getattr(exc, "kind", None) == "unparseable-response":
            # B-358: the start was sent; the owner may have started the desk even though
            # its reply could not be parsed. Keep the mandate rather than probing LabelHeld.
            raise fleet_desk.StartFailed(
                "owner-unavailable", str(exc), maybe_started=bool(getattr(exc, "sent", False))
            ) from exc
        # The owner refuses a held label and a scope that is still running. Which of the
        # two it was is not read from its sentence: the resolver looks again, and a desk
        # that is there settles it.
        raise fleet_desk.LabelHeld(str(exc)) from exc


def _trusted_for_desk(root: str) -> Optional[bool]:
    """Check runtime trust against whichever harness `coordinate` resolves to for `root` (B-451)."""
    real_root = os.path.realpath(root)
    project = next(
        (p.get("name") for p in _registry() if p.get("root") and os.path.realpath(str(p["root"])) == real_root),
        None,
    )
    try:
        choice = routing.choose_start(routing.COORDINATE, None, None, project=project, root=root)
        from ..providers import config as providers_config
        cfg, _ = providers_config.load_or_legacy()
        spec = cfg.providers.get(choice.provider)
        harness = getattr(spec, "harness", None) or ("agy" if choice.provider == "agy" else "claude")
    except Exception as exc:  # noqa: BLE001 — unmeasured rather than guessing a different harness
        logger.warning("fleet desk: could not resolve desk harness for trust check (%s)", type(exc).__name__)
        return None
    return fleet_desk.trusted_by_runtime(root, harness=str(harness))


def _resolver() -> fleet_desk.DeskResolver:
    return fleet_desk.DeskResolver(
        mandates=fleet_mandate.MandateStore(),
        live_agents=_live_rows,
        projects=_registry,
        start=_start_desk,
        start_location_ok=_start_location_ok,
        trusted=_trusted_for_desk,
    )


@router.post("/api/fleet/desks/resolve")
def fleet_resolve_desk(body: ResolveBody) -> Dict[str, Any]:
    """Find the project's desk, or start it, and open an engagement for the request.

    Returns the engagement id and the desk's seat. A refusal is a 409 carrying the reason
    class, and the engagement is recorded as failed with that class — a request that could
    not be delivered is still a fact the map shows.
    """
    engagements = fleet_engagement.EngagementStore()
    try:
        record = engagements.open(asker=body.requested_by, project=body.project,
                                  kind=body.kind, subject=body.subject)
    except fleet_engagement.EngagementError as exc:
        status = 429 if exc.kind == "bound" else 400
        raise HTTPException(status_code=status, detail={
            "reason": exc.kind, "detail": str(exc),
            "open": [fleet_engagement.view(r) for r in exc.open],
        }) from exc

    try:
        found = _resolver().resolve(body.project, requested_by=body.requested_by)
    except fleet_desk.DeskRefused as exc:
        reason = exc.reason if exc.reason in fleet_engagement.FAIL_CLASSES else "start-refused"
        engagements.mark_failed(record["id"], reason)
        logger.info("fleet mandate api: engagement %s failed at resolution (%s)", record["id"], reason)
        raise HTTPException(status_code=409, detail={
            "reason": exc.reason, "detail": exc.detail or exc.reason, "engagement_id": record["id"],
        }) from exc
    except Exception as exc:  # noqa: BLE001 — never leave an engagement resolving forever
        engagements.mark_failed(record["id"], "unmeasured")
        logger.warning("fleet mandate api: engagement %s — resolution raised %s",
                       record["id"], type(exc).__name__)
        raise HTTPException(status_code=500, detail={
            "reason": "unmeasured", "detail": type(exc).__name__, "engagement_id": record["id"],
        }) from exc

    engagements.set_desk(record["id"], label=found.label, seat=found.seat, mandate_id=found.mandate_id)
    logger.info("fleet mandate api: engagement %s resolved to a desk (started=%s)",
                record["id"], found.started)
    return {"engagement_id": record["id"], "desk": found.to_dict()}


# --------------------------------------------------------------------------- #
# Engagements
# --------------------------------------------------------------------------- #

class SentBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    room: str
    ts: str


class FailedBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = "send-failed"


def _known(record: Optional[Dict[str, Any]], engagement_id: str) -> Dict[str, Any]:
    if record is None:
        raise HTTPException(status_code=404, detail=f"no engagement {engagement_id}")
    return record


@router.post("/api/fleet/engagements/{engagement_id}/sent")
def fleet_engagement_sent(engagement_id: str, body: SentBody) -> Dict[str, Any]:
    """The asker's request is on the bus; record where. `resolving` → `open`."""
    store = fleet_engagement.EngagementStore()
    try:
        record = store.mark_sent(engagement_id, room=body.room, ts=body.ts)
    except fleet_engagement.EngagementError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return fleet_engagement.view(_known(record, engagement_id))


@router.post("/api/fleet/engagements/{engagement_id}/failed")
def fleet_engagement_failed(engagement_id: str, body: Optional[FailedBody] = None) -> Dict[str, Any]:
    store = fleet_engagement.EngagementStore()
    reason = (body.reason if body else "send-failed")
    try:
        record = store.mark_failed(engagement_id, reason)
    except fleet_engagement.EngagementError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return fleet_engagement.view(_known(record, engagement_id))


class HoldBody(BaseModel):
    """fleet-ask-batch: a batched request. Like `ResolveBody`, never the request's text."""

    model_config = ConfigDict(extra="forbid")

    project: str
    requested_by: Optional[str] = None
    kind: str = "REQUEST"
    subject: Optional[str] = None
    mode: str = "daily"


class FlushBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project: str


@router.post("/api/fleet/engagements/hold")
def fleet_engagement_hold(body: HoldBody) -> Dict[str, Any]:
    """Record a batched request as `held`. Resolves nothing and starts nothing."""
    store = fleet_engagement.EngagementStore()
    try:
        record = store.hold(asker=body.requested_by, project=body.project, kind=body.kind,
                            subject=body.subject, mode=body.mode)
    except fleet_engagement.EngagementError as exc:
        raise HTTPException(status_code=400, detail={"reason": exc.kind, "detail": str(exc)}) from exc
    return {"engagement_id": record["id"], "engagement": fleet_engagement.view(record)}


@router.post("/api/fleet/engagements/flush")
def fleet_engagement_flush(body: FlushBody) -> Dict[str, Any]:
    """Make every held request for a project due now; the next round releases them."""
    ids = fleet_engagement.EngagementStore().flush(body.project)
    return {"project": body.project, "released": ids}


@router.post("/api/fleet/engagements/{engagement_id}/withdraw")
def fleet_engagement_withdraw(engagement_id: str) -> Dict[str, Any]:
    store = fleet_engagement.EngagementStore()
    return fleet_engagement.view(_known(store.withdraw(engagement_id), engagement_id))


def _engagement_views(*, asker: Optional[str] = None, project: Optional[str] = None,
                      state: Optional[str] = None) -> Dict[str, Any]:
    """Engagements as payloads, after asking the bus which open ones were answered."""
    store = fleet_engagement.EngagementStore()
    try:
        refreshed = fleet_engagement.refresh(store)
        records = store.list(asker=asker, project=project)
    except Exception as exc:  # noqa: BLE001
        logger.warning("fleet mandate api: engagements could not be read (%s)", type(exc).__name__)
        return {"engagements": [], "measured": False, "reason": type(exc).__name__}
    unreadable = set(refreshed["unreadable"])
    views = [fleet_engagement.view(r, unmeasured=r["id"] in unreadable) for r in records]
    if state:
        views = [v for v in views if v["state"] == state]
    return {
        "engagements": views,
        # False when at least one open engagement's room could not be read: those are
        # reported as `unmeasured`, never as open or waiting.
        "measured": refreshed["measured"],
        "reason": None if refreshed["measured"] else "bus-unreadable",
    }


@router.get("/api/fleet/engagements")
def fleet_engagements(asker: Optional[str] = Query(None), project: Optional[str] = Query(None),
                      state: Optional[str] = Query(None)) -> Dict[str, Any]:
    return _engagement_views(asker=asker, project=project, state=state)


@router.get("/api/fleet/engagements/{engagement_id}")
def fleet_engagement_one(engagement_id: str) -> Dict[str, Any]:
    """One engagement, after the same bus refresh as the listing — so a hook that checks one
    `WAITING ON: e-…` line does not read every row (B-311). 404 when unknown."""
    store = fleet_engagement.EngagementStore()
    try:
        refreshed = fleet_engagement.refresh(store)
        record = store.get(engagement_id)
    except Exception as exc:  # noqa: BLE001
        logger.warning("fleet mandate api: engagement %s could not be read (%s)",
                       engagement_id, type(exc).__name__)
        raise HTTPException(status_code=503, detail={"reason": type(exc).__name__}) from exc
    record = _known(record, engagement_id)
    unmeasured = engagement_id in set(refreshed["unreadable"])
    return {"engagement": fleet_engagement.view(record, unmeasured=unmeasured),
            "measured": not unmeasured}


# --------------------------------------------------------------------------- #
# The quiet sweep
# --------------------------------------------------------------------------- #

def sweep_desks() -> Dict[str, Any]:
    """Stop every desk that is measured quiet with nothing open. Returns what it decided.

    Run periodically from the service's lifespan. Any unmeasured input keeps the desk.
    """
    out: Dict[str, Any] = {"stopped": [], "kept": [], "measured": True}
    rows = _live_rows()
    if rows is None:
        out["measured"] = False
        return out
    try:
        quiet_after = fleet_desk.quiet_seconds()
        engagements = fleet_engagement.EngagementStore()
        fleet_engagement.refresh(engagements)
    except Exception as exc:  # noqa: BLE001
        logger.warning("fleet desk sweep: could not be run (%s)", type(exc).__name__)
        out["measured"] = False
        return out
    for row in rows:
        held = row.get("mandate")
        if not held or held.get("kind") != "desk" or row.get("population") != "started-here":
            continue
        label = row.get("terminal_label")
        try:
            live = engagements.live_for_desk(str(held.get("project")))
            asking = engagements.live_asked_by(row.get("seat"))
        except Exception:  # noqa: BLE001
            live, asking = None, None
        decision, why = fleet_desk.sweep_decision(row, live_engagements=live, quiet_after=quiet_after,
                                                  asking=asking)
        if decision != fleet_desk.STOP or not label:
            out["kept"].append({"label": label, "why": why})
            continue
        closing = close_record.for_mandate("desk-quiet", held.get("id"),
                                           session_id=row.get("session_id"))
        try:
            result = OwnerClient().stop(label)
        except (OwnerUnavailable, OwnerClientError) as exc:
            logger.warning("fleet desk sweep: %s (pid %s) was not stopped (%s)",
                           label, row.get("pid"), type(exc).__name__)
            out["kept"].append({"label": label, "why": "stop-failed"})
            continue
        if result.get("found"):
            fleet_mandate.MandateStore().end(held["id"], "desk-quiet", closing=closing)
            logger.info("fleet desk sweep: stopped %s (pid %s) after %.0f s without movement",
                        label, row.get("pid"), float(row.get("last_movement_seconds") or 0))
            out["stopped"].append(label)
    return out


#: How often the service looks for a quiet desk. Far below the quiet bound itself, so a
#: desk is stopped within a few minutes of becoming eligible.
SWEEP_INTERVAL_SECONDS = 300.0


async def sweep_loop(interval: float = SWEEP_INTERVAL_SECONDS) -> None:
    """The periodic carrier of `sweep_desks`, run from the service's lifespan.

    The sweep itself runs on a thread: it reads the inventory and may stop a scope, and
    neither belongs on the event loop. A failed round is logged and the loop goes on — one
    bad round must not end the sweeping for the life of the service.
    """
    while True:
        await asyncio.sleep(interval)
        try:
            await asyncio.to_thread(sweep_desks)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.warning("fleet desk sweep: a round failed (%s)", type(exc).__name__)
        # fleet-work-agent-done: the same round closes a forgotten work agent.
        try:
            from .fleet_work import sweep_work_agents
            await asyncio.to_thread(sweep_work_agents)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.warning("fleet work sweep: a round failed (%s)", type(exc).__name__)


# --------------------------------------------------------------------------- #
# The takeover watch (fleet-engagement-takeover)
# --------------------------------------------------------------------------- #

#: One sampler for the life of the service: the background CPU rate is a difference between
#: two rounds, so the previous sample must outlive the round.
_CPU = fleet_takeover.CpuSampler()

#: Shorter than the stall bound by design — the sweep's 300 s would act up to ten minutes late.
TAKEOVER_INTERVAL_SECONDS = 60.0


def _start_takeover_desk(project: str, *, requested_by: Optional[str],
                         takeover: Dict[str, Any]) -> fleet_desk.Desk:
    return _resolver().resolve(project, requested_by=requested_by, takeover=takeover)


def _auto_answer_off_here(label: Optional[str]) -> bool:
    """The operator turned automatic answers off for this terminal: they are working there."""
    from ..fleet import auto_answer as aa
    return bool(label) and f"label:{label}" in aa.off_agents()


def takeover_round() -> Dict[str, Any]:
    """Interrupt or replace the desk of every open request that stopped moving.

    Costs one engagement-store read when nothing is open: the inventory is built only when
    there is a request to watch.
    """
    engagements = fleet_engagement.EngagementStore()
    # fleet-room-request-adoption: a request posted straight into a relation room becomes an
    # engagement first, so the same round can close or claim it.
    adopted: List[str] = []
    try:
        adopted = fleet_engagement.adopt_room_requests(engagements)
    except fleet_engagement.BusUnreadable as exc:
        logger.warning("fleet takeover: the bus could not be read for adoption (%s)", exc)
    if adopted:
        logger.info("fleet takeover: adopted %d request(s) posted straight into a room", len(adopted))
    refreshed: Dict[str, Any] = {"measured": True}
    if engagements.list(state="open") or engagements.list(state="held"):
        refreshed = fleet_engagement.refresh(engagements)
    # fleet-ask-batch: a held request goes to a live desk at once, and to a started one when due.
    released: List[str] = []
    rows_for_hold = None
    if engagements.list(state="held"):
        rows_for_hold = _live_rows()
        if rows_for_hold is None:
            logger.warning("fleet takeover: the inventory could not be read; held requests kept")
        else:
            released = fleet_takeover.release_held(engagements, rows_for_hold, now=time.time())
    open_now = engagements.list(state="open")
    # fleet-reply-wake: an answered request wakes its idle asker once. Checked before the
    # early return, so a round with nothing open still wakes.
    unwoken = engagements.answered_unwoken()
    # B-311: a reply the asker saw, then lost to a /clear, points the fresh session at it once.
    moved = engagements.moved_unrewoken()
    if not open_now and not unwoken and not moved:
        return {"measured": True, "open": 0, "actions": []}
    rows = rows_for_hold if rows_for_hold is not None else _live_rows()
    if rows is None:
        logger.warning("fleet takeover: the inventory could not be read; nothing decided")
        return {"measured": False, "actions": []}
    wakes = fleet_takeover.wake_askers(engagements, rows, off_here=_auto_answer_off_here) if unwoken else []
    if moved:
        wakes = wakes + fleet_takeover.rewake_cleared_askers(engagements, rows, off_here=_auto_answer_off_here)
    if not open_now:
        return {"measured": refreshed.get("measured", True), "open": 0, "actions": [], "wakes": wakes}
    watch = fleet_takeover.TakeoverWatch(
        engagements=engagements, mandates=fleet_mandate.MandateStore(), rows=rows,
        cpu=_CPU.rate, interrupt=fleet_takeover.owner_interrupt,
        stop=lambda label: OwnerClient().stop(label), start_desk=_start_takeover_desk,
        b=fleet_takeover.bounds(),
    )
    actions = watch.run()
    return {"measured": refreshed.get("measured", True), "actions": actions, "wakes": wakes,
            "released": released}


async def takeover_loop(interval: float = TAKEOVER_INTERVAL_SECONDS) -> None:
    """The periodic carrier of `takeover_round`. A failed round is logged; the loop goes on."""
    while True:
        await asyncio.sleep(interval)
        try:
            await asyncio.to_thread(takeover_round)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.warning("fleet takeover: a round failed (%s)", type(exc).__name__)


def parked_wake_round() -> Dict[str, Any]:
    """Wake every parked fleet work agent whose bus rooms were written in since it parked."""
    from ..fleet import parked_wake as fleet_parked_wake

    if not fleet_parked_wake.enabled():
        return {"enabled": False, "results": []}
    rows = _live_rows()
    if rows is None:
        logger.warning("fleet parked wake: the inventory could not be read; nothing decided")
        return {"enabled": True, "measured": False, "results": []}
    results = fleet_parked_wake.ParkedWake(
        rows=rows, type_line=fleet_takeover.owner_type, off_here=_auto_answer_off_here).run()
    return {"enabled": True, "measured": True, "results": results}


def silent_worker_round() -> Dict[str, Any]:
    """Tell every requester which of its workers stopped with the mandate still open."""
    from ..fleet import silent_worker

    if not silent_worker.enabled():
        return {"enabled": False, "results": []}
    rows = _live_rows()
    if rows is None:
        logger.warning("fleet silent worker: the inventory could not be read; nobody was told")
        return {"enabled": True, "measured": False, "results": []}
    results = silent_worker.SilentWorkers(
        rows=rows, type_line=fleet_takeover.owner_type, off_here=_auto_answer_off_here).run()
    return {"enabled": True, "measured": True, "results": results}


async def parked_wake_loop(interval: Optional[float] = None) -> None:
    """The periodic carrier of `parked_wake_round` and `silent_worker_round`. A failed round is
    logged; the loop goes on."""
    from ..fleet import parked_wake as fleet_parked_wake

    interval = interval or fleet_parked_wake.LOOP_INTERVAL_SECONDS
    while True:
        await asyncio.sleep(interval)
        try:
            await asyncio.to_thread(parked_wake_round)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.warning("fleet parked wake: a round failed (%s)", type(exc).__name__)
        try:
            await asyncio.to_thread(silent_worker_round)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.warning("fleet silent worker: a round failed (%s)", type(exc).__name__)


@router.post("/api/fleet/parked-wake-round")
def fleet_parked_wake_round() -> Dict[str, Any]:
    """Run one parked-wake round now — what the loop does every five minutes."""
    return parked_wake_round()


@router.post("/api/fleet/silent-worker-round")
def fleet_silent_worker_round() -> Dict[str, Any]:
    """Run one silent-worker round now — what the loop does every five minutes."""
    return silent_worker_round()


@router.post("/api/fleet/engagements/takeover-round")
def fleet_takeover_round() -> Dict[str, Any]:
    """Run one takeover round now — what the loop does every minute. For the operator and tests."""
    return takeover_round()


# --------------------------------------------------------------------------- #
# The map
# --------------------------------------------------------------------------- #

def _flows(sources: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Declared flows between registered projects, from the machine-local role file."""
    from .. import project_roles

    try:
        roles = project_roles.load_roles(project_roles.role_file_path())
    except Exception as exc:  # noqa: BLE001
        logger.warning("fleet map: the role file could not be read (%s)", type(exc).__name__)
        sources["roles"] = "unreadable"
        return []
    if roles is None:
        sources["roles"] = "none"
        return []
    sources["roles"] = "ok"
    registry = {p["name"]: p for p in _registry()}
    out = []
    for name in sorted(roles):
        if name not in registry:
            continue
        for flow in project_roles.flows_of(roles.get(name), registry, self_name=name):
            out.append({"type": "flow", "from_project": name, "to_project": flow["to"],
                        "what": flow["what"], "how": flow["how"]})
    return out


def _worktrees_of(root: str) -> List[Dict[str, Optional[str]]]:
    """`git worktree list` for one repository: [{path, branch}], the main tree included.

    Called only for a project that has an agent whose cwd lies OUTSIDE the project root —
    the shape a worktree has once discovery resolves every worktree to its repository —
    so the common map costs no git call at all.
    """
    import subprocess

    try:
        out = subprocess.run(["git", "-C", root, "worktree", "list", "--porcelain"],
                             capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired) as exc:
        logger.debug("fleet map: git worktree list failed in a project root (%s)", type(exc).__name__)
        return []
    if out.returncode != 0:
        return []
    trees: List[Dict[str, Optional[str]]] = []
    for block in out.stdout.split("\n\n"):
        path = branch = None
        for line in block.splitlines():
            if line.startswith("worktree "):
                path = line[len("worktree "):]
            elif line.startswith("branch "):
                branch = line[len("branch "):].removeprefix("refs/heads/")
        if path:
            trees.append({"path": path, "branch": branch})
    return trees


def _inside(path: str, root: str) -> bool:
    root = root.rstrip("/")
    return path == root or path.startswith(root + "/")


def _worktree_of(row: Dict[str, Any], cache: Dict[str, List[Dict[str, Optional[str]]]]) -> Optional[Dict[str, Any]]:
    """The worktree an agent runs in, or None when it runs in the project's main tree.

    Only the worktree's NAME (its directory's basename) and branch are returned: the map
    shows where an agent works, and an absolute path on a node is a home directory on
    the screen for no reader's benefit.
    """
    root, cwd = row.get("project_root"), row.get("cwd")
    if not root or not cwd or _inside(cwd, root):
        return None
    if root not in cache:
        cache[root] = _worktrees_of(root)
    for tree in sorted(cache[root], key=lambda t: len(t["path"] or ""), reverse=True):
        if tree["path"] and tree["path"] != root and _inside(cwd, tree["path"]):
            return {"name": os.path.basename(tree["path"].rstrip("/")), "branch": tree["branch"]}
    # Outside the root and in no listed worktree: say so rather than guess a name.
    return {"name": None, "branch": row.get("branch"), "unlisted": True}


def _usage_of(row: Dict[str, Any]) -> Dict[str, Any]:
    """Context fill and cache heat, copied from the listing row — no new measurement."""
    ctx = row.get("context") or {}
    cache = row.get("cache") or {}
    out: Dict[str, Any] = {"context": {k: ctx[k] for k in ("state", "fill", "band", "tokens", "window", "model")
                                       if k in ctx}}
    if cache:
        out["cache"] = {k: cache[k] for k in ("cold", "rewrite_usd", "seconds_remaining") if k in cache}
    return out


def _asker_gone(e: Dict[str, Any], live_seats: Dict[str, Any], *, measured: bool) -> bool:
    """An OPEN request whose asking session is no longer among the live agents (B-303).

    Such a request was counted as "waiting" for days: the number said somebody waits
    for a reply, and nobody did. Only a session seat (`<project>#<id>`) can be judged
    gone — a bare seat such as a timer service is never in the inventory, so its absence
    says nothing — and only when the inventory was actually read: an unread inventory
    is unmeasured, not empty.
    """
    asker = e.get("asker") or ""
    return bool(measured and e.get("state") == "open" and "#" in asker and asker not in live_seats)


@router.get("/api/fleet/map")
def fleet_map() -> Dict[str, Any]:
    """Projects, their live agents with mandates, and three kinds of relation.

    - `engagement` — an asker and the desk it asked, with state and age;
    - `started`    — who asked for an agent to be started; a CLAIM, and marked as one;
    - `flow`       — a declared relation between two projects, from the role file.

    `sources` says what could not be read. A relation kind whose source is missing is
    unmeasured, not empty.
    """
    sources: Dict[str, Any] = {"inventory": True, "mandates": True, "bus": True, "roles": "ok"}
    try:
        listing = _listing_for_map()
    except Exception as exc:  # noqa: BLE001
        logger.warning("fleet map: the inventory could not be read (%s)", type(exc).__name__)
        listing = {"projects": []}
        sources["inventory"] = False

    engaged = _engagement_views()
    if not engaged["measured"]:
        sources["bus"] = False
    shown = [
        e for e in engaged["engagements"]
        if e["state"] in ("resolving", "open", "unmeasured", "held")
        or (e["state"] == "failed" and (e["age_seconds"] or 0) <= FAILED_VISIBLE_SECONDS)
    ]
    engaged_projects = {e["project"] for e in shown}

    projects: List[Dict[str, Any]] = []
    by_seat: Dict[str, Dict[str, Any]] = {}
    no_mandate = 0
    trees: Dict[str, List[Dict[str, Optional[str]]]] = {}
    for group in listing.get("projects") or []:
        agents = []
        for row in group.get("agents") or []:
            absent = row.get("mandate_absent")
            if (absent or {}).get("reason") == fleet_mandate.ABSENT_UNMEASURED:
                sources["mandates"] = False
            if row.get("mandate") is None and (absent or {}).get("reason") != fleet_mandate.ABSENT_UNMEASURED:
                no_mandate += 1
            node = {
                "pid": row.get("pid"),
                "label": row.get("terminal_label") or row.get("name"),
                "seat": row.get("seat"),
                "state": row.get("state"),
                "population": row.get("population"),
                "mandate": row.get("mandate"),
                "mandate_absent": absent,
                "branch": row.get("branch"),
                "worktree": _worktree_of(row, trees),
                **_usage_of(row),
            }
            agents.append(node)
            if row.get("seat"):
                by_seat[row["seat"]] = {"project": group.get("name"), "pid": row.get("pid")}
        projects.append({
            "name": group.get("name"),
            "archived": bool(group.get("archived")),
            "agents": agents,
            # Expanded only where something is happening: a map of every registered
            # project would bury the few that have an agent or an open request.
            "expanded": bool(agents) or group.get("name") in engaged_projects,
        })

    relations: List[Dict[str, Any]] = []
    waiting = failed = held = orphaned = 0
    for e in shown:
        gone = _asker_gone(e, by_seat, measured=sources["inventory"] is True)
        held += 1 if e["state"] == "held" else 0
        waiting += 1 if e["waiting"] and not gone else 0
        failed += 1 if e["state"] == "failed" else 0
        orphaned += 1 if gone else 0
        relations.append({
            "type": "engagement", "id": e["id"],
            "from_seat": e["asker"], "from_pid": (by_seat.get(e["asker"] or "") or {}).get("pid"),
            "to_project": e["project"], "to_seat": e["desk_seat"],
            "to_pid": (by_seat.get(e["desk_seat"] or "") or {}).get("pid"),
            "kind": e["kind"], "subject": e["subject"], "state": e["state"],
            "reason": e["reason"], "age_seconds": e["age_seconds"],
            # B-303: nobody waits for the reply of an asker who is gone.
            "waiting": e["waiting"] and not gone, "orphaned": gone,
            # fleet-ask-batch: a held request says when it goes out.
            "hold_mode": e.get("hold_mode"), "hold_until": e.get("hold_until"),
        })
    for group in listing.get("projects") or []:
        for row in group.get("agents") or []:
            parent = row.get("parent") or {}
            if parent.get("source") == "recorded" and parent.get("seat"):
                relations.append({
                    "type": "started",
                    "from_seat": parent["seat"],
                    "from_pid": ((row.get("started_by") or {}).get("pid")
                                 or (by_seat.get(parent["seat"]) or {}).get("pid")),
                    "to_pid": row.get("pid"), "to_seat": row.get("seat"),
                    # Nothing verified who asked. The map marks it; it does not draw it as fact.
                    "is_claim": True,
                })
    relations += _flows(sources)

    return {
        "projects": projects,
        "relations": relations,
        "counts": {"no_mandate": no_mandate, "waiting": waiting, "failed": failed, "held": held,
                   "orphaned": orphaned},
        "sources": sources,
        "generated_at": time.time(),
    }


# --------------------------------------------------------------------------- #
# fleet-close-record: the closes the owner has not dismissed yet
# --------------------------------------------------------------------------- #

def _close_rows(*, now: Optional[float] = None) -> Dict[str, Any]:
    """Every close carrying a closing record, flagged first, newest first within each group.

    Mandates ended before closing records existed carry none and are not listed: the list
    shows what was measured at a close, and an old `{at, reason}` has nothing to show.
    Resumability is computed here, at read time, and never stored (the roster's own rule).
    """
    from ..fleet import discovery
    now = time.time() if now is None else now
    measured = {"mandates": True, "closes": True}
    try:
        mandates = fleet_mandate.MandateStore().all()
    except Exception as exc:  # noqa: BLE001
        logger.warning("fleet closes: the mandate store could not be read (%s)", type(exc).__name__)
        mandates, measured["mandates"] = {}, False
    store = close_record.CloseStore()
    try:
        agent_closes, dismissed = store.closes(), store.dismissed()
    except Exception as exc:  # noqa: BLE001
        logger.warning("fleet closes: the close store could not be read (%s)", type(exc).__name__)
        agent_closes, dismissed, measured["closes"] = {}, {}, False
    logs = discovery.session_log_index()

    def row(close_id: str, source: str, closing: Dict[str, Any], **extra: Any) -> Dict[str, Any]:
        sid = closing.get("session_id")
        had_mandate = source == "mandate"
        out = {
            "id": close_id, "source": source, "at": closing.get("at"),
            "reason": closing.get("reason"), "session_id": sid,
            "focus": closing.get("focus"), "report": closing.get("report"),
            "requests": closing.get("requests"), "open_work": closing.get("open_work"),
            "cause": closing.get("cause"),
            "flags": close_record.flagged(closing, had_mandate=had_mandate),
            "resumable": bool(sid and sid in logs),
            "resume_problem": None if sid and sid in logs else (
                "no session id was recorded" if not sid else "its transcript is gone"),
            "dismissed": close_id in dismissed,
        }
        out.update(extra)
        return out

    rows: List[Dict[str, Any]] = []
    for m in mandates.values():
        ended = m.get("ended") or {}
        closing = ended.get("closing")
        if not isinstance(closing, dict):
            continue
        rows.append(row(m["id"], "mandate", closing, mandate_id=m["id"], kind=m.get("kind"),
                        label=m.get("label"), project=m.get("project"), cwd=m.get("cwd"),
                        goal=m.get("goal"), requested_by=m.get("requested_by"),
                        ended_reason=ended.get("reason")))
    for c in agent_closes.values():
        rows.append(row(c["id"], "agent", c, mandate_id=None, kind=None, label=c.get("label"),
                        project=c.get("project"), cwd=c.get("cwd"), goal=None,
                        requested_by=None, ended_reason=None))
    rows = [r for r in rows if now - float(r.get("at") or now) <= close_record.RETENTION_SECONDS]
    rows.sort(key=lambda r: (0 if r["flags"] else 1, -float(r.get("at") or 0)))
    return {"rows": rows, "measured": measured}


@router.get("/api/fleet/closes")
def fleet_closes(include_dismissed: bool = False) -> Dict[str, Any]:
    """The closes since the owner last dismissed them — flagged first."""
    data = _close_rows()
    rows = data["rows"] if include_dismissed else [r for r in data["rows"] if not r["dismissed"]]
    return {"closes": rows, "measured": data["measured"],
            "counts": {"shown": len(rows), "flagged": sum(1 for r in rows if r["flags"]),
                       "dismissed": sum(1 for r in data["rows"] if r["dismissed"])}}


class DismissBody(BaseModel):
    """Which closes to dismiss: `ids`, or `all` for every one currently listed."""

    model_config = ConfigDict(extra="forbid")
    ids: Optional[List[str]] = None
    all: bool = False


@router.post("/api/fleet/closes/dismiss")
def fleet_closes_dismiss(body: DismissBody) -> Dict[str, Any]:
    if body.all:
        ids = [r["id"] for r in _close_rows()["rows"] if not r["dismissed"]]
    else:
        ids = list(body.ids or [])
    if not ids:
        return {"dismissed": 0}
    return {"dismissed": close_record.CloseStore().dismiss(ids)}


@router.post("/api/fleet/closes/{close_id}/resume")
def fleet_closes_resume(close_id: str) -> Dict[str, Any]:
    """Resume a closed session through the roster restore — putting its entry back first.

    The entry may be missing from the roster (B-307 emptied it once); the closing record
    still holds the session id, which is all a restore needs.
    """
    from ..fleet import restore as fleet_restore
    from ..fleet import roster
    match = next((r for r in _close_rows()["rows"] if r["id"] == close_id), None)
    if match is None:
        raise HTTPException(status_code=404, detail=f"no close {close_id} is recorded")
    if not match["resumable"]:
        raise HTTPException(status_code=409, detail=f"cannot resume: {match['resume_problem']}")
    if not match.get("project"):
        raise HTTPException(status_code=409, detail="cannot resume: the close names no project")
    sid = match["session_id"]
    roster.ensure_entry(match["project"], sid, label=match.get("label"), cwd=match.get("cwd"),
                        last_seen=match.get("at"))
    try:
        answer = fleet_restore.restore(match["project"], keys=[sid],
                                       known_roots=fleet_api._known_roots(),
                                       mandates=fleet_mandate.MandateStore())
    except OwnerUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    logger.info("fleet closes: resume of %s attempted (session %s)", close_id, sid)
    return answer
