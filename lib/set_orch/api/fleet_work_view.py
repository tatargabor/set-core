"""The work view's routes (change `fleet-work-view`).

    GET  /api/fleet/work                  — every agent under the work it belongs to
    POST /api/fleet/work/close-finished   — stop agents that declared they finished
    POST /api/fleet/agents/{label}/card   — give a running agent a title or a work

The arranging is `fleet/work_view.py`; this module reads the inputs and acts.
"""

from __future__ import annotations

import logging
import time
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict

from ..fleet import cards, close_record, memory_kills, work_view
from ..fleet import mandate as fleet_mandate
from ..fleet import requester as fleet_requester
from ..fleet.discovery import discover_agent
from ..fleet.state import read_state
from ..providers import config as providers_config
from ..providers.errors import ProviderError
from . import fleet as fleet_api
from . import fleet_mandate as fleet_mandate_api

logger = logging.getLogger(__name__)
router = APIRouter()


def _rows(listing: Dict[str, Any]) -> List[Dict[str, Any]]:
    return [row for group in listing.get("projects") or [] for row in group.get("agents") or []]


def _model_ids() -> Optional[Dict[str, Dict[str, str]]]:
    """Each provider's catalogue-name table, or None: the shipped table is then used."""
    try:
        cfg, _ = providers_config.load_or_legacy()
    except ProviderError as exc:
        logger.info("fleet work view: the providers could not be read (%s)", type(exc).__name__)
        return None
    return {name: provider.effective_model_ids() for name, provider in cfg.providers.items()}


@router.get("/api/fleet/work")
def fleet_work_view(closed_hours: float = Query(0, ge=0, le=24 * 30)) -> Dict[str, Any]:
    """The arrangement. With `closed_hours`, also what closed in that many hours.

    `sources` says which inputs could not be read: an unreadable store narrows the answer,
    and the reader has to be able to tell that from "there is nothing".
    """
    listing = fleet_api.fleet_agents_route(include_oneshot=False, fresh=False)
    sources = {"cards": True, "mandates": True, "closes": True}
    held: Dict[str, Dict[str, Any]] = {}
    try:
        held = cards.CardStore().all()
    except cards.CardsUnreadable as exc:
        logger.warning("fleet work view: the cards could not be read (%s)", exc)
        sources["cards"] = False
    mandates = fleet_api._mandates_for_listing()
    sources["mandates"] = mandates is not None
    closes: List[Dict[str, Any]] = []
    since: Optional[float] = None
    if closed_hours:
        since = time.time() - closed_hours * 3600
        read = fleet_mandate_api._close_rows()
        closes, sources["closes"] = read["rows"], all(read["measured"].values())
    answer = work_view.arrange(listing, cards=held, closes=closes, mandates=mandates,
                               sessions=fleet_requester.recorded_sessions(), closed_since=since,
                               kills=memory_kills.recent(), model_ids=_model_ids())
    return {**answer, "closed_hours": closed_hours, "sources": sources, "generated_at": time.time()}


class CloseFinishedBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    #: Label and the session the reader saw it with. A label can change hands; a session cannot.
    agents: List[Dict[str, str]]


def _still_finished(row: Optional[Dict[str, Any]], session_id: Optional[str]) -> Optional[str]:
    """None when the agent may be stopped, else why it is kept. Read again, not from the list."""
    if row is None:
        return "it is not running any more"
    agent = discover_agent(int(row["pid"]))
    if agent is None:
        return "it is not running any more"
    if session_id and agent.session_id != session_id:
        return "it has started a new session since"
    state = read_state(agent.session_log, record=agent.record)
    now = {"state": state.state, "attention": state.attention, "handover": state.handover}
    if work_view.state_of(now) != work_view.DONE:
        return "it is no longer finished"
    if state.background_running:
        return "a background command of it is still running"
    return None


@router.post("/api/fleet/work/close-finished")
def fleet_close_finished(body: CloseFinishedBody) -> Dict[str, Any]:
    """Stop the named agents that are still finished; name the ones that were kept."""
    listing = fleet_api.fleet_agents(include_oneshot=False)
    rows = {row["terminal_label"]: row for row in _rows(listing)
            if row.get("terminal_label") and row.get("population") == "started-here"}
    closed: List[str] = []
    kept: List[Dict[str, str]] = []
    for item in body.agents:
        label = str(item.get("label") or "")
        why = _still_finished(rows.get(label), item.get("session_id"))
        if why is None:
            try:
                fleet_api.fleet_stop_agent(label)
                closed.append(label)
                continue
            except HTTPException as exc:
                why = str(exc.detail)
        kept.append({"label": label, "why": why})
    logger.info("fleet work view: closed %d finished agent(s), kept %d", len(closed), len(kept))
    return {"closed": closed, "kept": kept}


class CardBody(BaseModel):
    """A field left out stays as it is; an empty one is removed."""

    model_config = ConfigDict(extra="forbid")
    title: Optional[str] = None
    work: Optional[str] = None


@router.post("/api/fleet/agents/{label}/card")
def fleet_set_card(label: str, body: CardBody) -> Dict[str, Any]:
    fields = body.model_dump(exclude_unset=True)
    if not fields:
        raise HTTPException(status_code=400, detail="send `title`, `work` or both")
    row = next((r for r in _rows(fleet_api.fleet_agents(include_oneshot=False))
                if r.get("terminal_label") == label), None)
    if row is None or row.get("population") != "started-here":
        raise HTTPException(status_code=404, detail=f"the framework holds no agent named {label}")
    try:
        card = cards.CardStore().set(unit=row.get("unit"), session_id=row.get("session_id"),
                                     label=label, fields=fields)
    except (cards.CardsUnreadable, OSError) as exc:
        raise HTTPException(status_code=503,
                            detail=f"the cards could not be written ({type(exc).__name__})") from exc
    return {"label": label, "title": (card or {}).get("title"), "work": (card or {}).get("work")}
