"""The one-line input's route (change `fleet-super-coordinator`).

    POST /api/fleet/capture        — whose is this text? Answers; sends nothing.
    POST /api/fleet/capture/send   — the owner's text to one running agent.

A lead at a free prompt gets the text in its terminal, as if the owner had typed it there: it is the
owner's word then. While it works, an enrolled agent gets it over the bus; a framework-held agent
without a bus seat holds it in a server-side queue and types it once it returns to a free prompt
(never typing into a busy terminal where a dialog could open). Starting an agent is the existing
start route.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict

from .. import local_config
from ..fleet import capture, drafts, takeover
from ..project_registry import load_projects
from ..threads.links import link_settings
from ..fleet.owner_client import OwnerClientError
from . import fleet as fleet_api
from .fleet_work_view import _rows, fleet_work_view
from .media import require_same_origin

logger = logging.getLogger(__name__)
router = APIRouter()


class CaptureBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str


@router.post("/api/fleet/capture", dependencies=[Depends(require_same_origin)])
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


def _type_into_terminal(row: Dict[str, Any], text: str) -> Dict[str, Any]:
    if text.startswith(capture.COMMAND_MARKS):
        raise _refuse(f"a text that starts with {text[0]} is a command in its terminal")
    label = str(row["terminal_label"])
    try:
        takeover.owner_type(label, text)
    except takeover.TerminalAtDialog:
        raise _refuse("a question is open in this terminal — answer or close it first") from None
    except OwnerClientError as exc:
        # The text and the Enter are two writes, and either can be the one that failed.
        logger.warning("fleet capture: typing into %s failed (%s)", label, type(exc).__name__)
        raise HTTPException(status_code=503, detail={
            "error": "typing-failed", "reason": "the text may stand in its terminal without having been sent"})
    logger.info("fleet capture: typed %d characters into %s", len(text), label)
    if isinstance(row.get("pid"), int):
        capture.terminal_queue.mark_delivered(row["pid"])
    return {"outcome": "typed", "accepted": True, "delivered_to_agent": True, "settled": True}


def _enqueue_for_terminal(row: Dict[str, Any], body: SendBody, text: str) -> Dict[str, Any]:
    if text.startswith(capture.COMMAND_MARKS):
        raise _refuse(f"a text that starts with {text[0]} is a command in its terminal")
    try:
        pos = capture.terminal_queue.enqueue(
            body.pid,
            row.get("session_id"),
            str(row["terminal_label"]),
            text,
            list_rows=lambda: _rows(fleet_api.fleet_agents_route(include_oneshot=False, fresh=False)),
            list_rows_fresh=lambda: _rows(fleet_api.fleet_agents_route(include_oneshot=False, fresh=True)),
            type_line=takeover.owner_type,
        )
    except RuntimeError as exc:
        raise _refuse(str(exc))
    logger.info("fleet capture: queued %d characters for %s (position %d)", len(text), row["terminal_label"], pos)
    return {"outcome": "queued", "accepted": True, "delivered_to_agent": False, "settled": False}


@router.post("/api/fleet/capture/send", dependencies=[Depends(require_same_origin)])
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
    # Preserve FIFO order and post-send settle window: hold the per-terminal lock across the
    # cooldown/pending check, fresh re-read, typing, and mark_delivered so two concurrent sends
    # or the queue worker cannot race into a terminal that just started a turn or opened a dialog.
    label = str(row["terminal_label"]) if row.get("terminal_label") else None
    if label and capture.at_free_prompt(row):
        with takeover.terminal_lock(label):
            if capture.terminal_queue.pending_count(body.pid) > 0 or capture.terminal_queue.in_cooldown(body.pid):
                return _enqueue_for_terminal(row, body, text)
            fresh_listing = fleet_api.fleet_agents_route(include_oneshot=False, fresh=True)
            fresh_row = next((r for r in _rows(fresh_listing) if r.get("pid") == body.pid), None)
            if fresh_row is None:
                raise _refuse("it is not running any more")
            if fresh_row.get("session_id") != body.session_id:
                raise _refuse("it has started a new session since")
            if capture.at_free_prompt(fresh_row):
                return _type_into_terminal(fresh_row, text)
            row = fresh_row
    if row.get("instructable"):
        return fleet_api.fleet_instruct_agent(body.pid, fleet_api.InstructBody(text=text))
    if capture.can_hold_for_terminal(row):
        return _enqueue_for_terminal(row, body, text)
    if row.get("terminal_label") and drafts.stands(
        str(row["terminal_label"]),
        last_prompt_submitted_at=row.get("last_prompt_submitted_at"),
    ):
        raise _refuse("a half-written line stands in its terminal — clear or send it first")
    if row.get("state") == "asking" or row.get("runtime_status") == "waiting" or (
            row.get("attention") == "prompt" and row.get("handover") != "need_input"):
        raise _refuse("a question or permission dialog is open there — answer it or open its terminal")
    raise _refuse("it cannot be reached in its terminal and has no address on the bus. Open its terminal.")
