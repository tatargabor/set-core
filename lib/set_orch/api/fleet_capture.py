"""The one-line input's route (change `fleet-super-coordinator`).

    POST /api/fleet/capture        — whose is this text? Answers; sends nothing.
    POST /api/fleet/capture/send   — the owner's text to one running agent.

A lead at a free prompt gets the text in its terminal, as if the owner had typed it there: it is the
owner's word then. Over the bus it is another agent's request, which an agent with a mandate may
decline, and an agent without a seat never gets it (measured 2026-12-28: 8 of 14 had none). The bus
is the way while the agent works. Starting an agent is the existing start route.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict

from .. import local_config
from ..fleet import capture, takeover
from ..project_registry import load_projects
from ..threads.links import link_settings
from ..fleet.owner_client import OwnerClientError
from . import fleet as fleet_api
from .fleet_work_view import _rows, fleet_work_view

logger = logging.getLogger(__name__)
router = APIRouter()


class CaptureBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str


@router.post("/api/fleet/capture")
def fleet_capture(body: CaptureBody) -> Dict[str, Any]:
    if not body.text.strip():
        raise HTTPException(status_code=400, detail="there is no text")
    if len(body.text) > capture.TEXT_MAX:
        raise HTTPException(status_code=400, detail=f"longer than {capture.TEXT_MAX} characters")
    return capture.route(body.text, work=fleet_work_view(closed_hours=24), registry=load_projects(),
                         aliases=link_settings(local_config.get).aliases)


class SendBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    pid: int
    #: The session the owner saw. A pid is reused, and a session can end between showing and sending.
    session_id: Optional[str]
    text: str


def _refuse(reason: str) -> HTTPException:
    return HTTPException(status_code=409, detail={"error": "not-sent", "reason": reason})


@router.post("/api/fleet/capture/send")
def fleet_capture_send(body: SendBody) -> Dict[str, Any]:
    text = body.text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="there is no text")
    listing = fleet_api.fleet_agents_route(include_oneshot=False, fresh=True)
    row = next((r for r in _rows(listing) if r.get("pid") == body.pid), None)
    if row is None:
        raise _refuse("it is not running any more")
    if row.get("session_id") != body.session_id:
        raise _refuse("it has started a new session since")
    if capture.at_free_prompt(row):
        if text.startswith(capture.COMMAND_MARKS):
            raise _refuse(f"a text that starts with {text[0]} is a command in its terminal")
        try:
            takeover.owner_type(row["terminal_label"], text)
        except OwnerClientError as exc:
            # The text and the Enter are two writes, and either can be the one that failed.
            logger.warning("fleet capture: typing into %s failed (%s)", row["terminal_label"], type(exc).__name__)
            raise HTTPException(status_code=503, detail={
                "error": "typing-failed", "reason": "the text may stand in its terminal without having been sent"})
        logger.info("fleet capture: typed %d characters into %s", len(text), row["terminal_label"])
        return {"outcome": "typed", "accepted": True, "delivered_to_agent": True, "settled": True}
    if not row.get("instructable"):
        raise _refuse("it is busy, or a question or a half-written line is open there, and it has no address on the bus. Open its terminal.")
    return fleet_api.fleet_instruct_agent(body.pid, fleet_api.InstructBody(text=text))
