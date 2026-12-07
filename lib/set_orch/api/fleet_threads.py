"""`/api/fleet/threads` — the thread ledger on the fleet header (change
thread-ledger-collect, task 4.1).

A `/api/fleet/...` family, registered before the `/api/{project}/...` routers
(CB-16). Everything is read through `threads.view` — the same functions the CLI
uses — so the screen and the terminal cannot disagree about what is open. Nothing
here scans: a summary reads the ledgers the last scan wrote, and Drop/Later
mutate one record under the scan lock.

Log lines carry the thread id, the action and the outcome only — never a title,
a pointer or a project's path (the logging rule of `threads.cli`).
"""

from __future__ import annotations

import logging
import re
from typing import Any, Dict

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from ..threads import view

logger = logging.getLogger(__name__)

router = APIRouter()

_ID = re.compile(r"^[0-9a-f]{12}$")
_DATE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")

#: A view refusal reason → the HTTP status that says the same thing. Unknown
#: reasons land on 400: the caller sent something this surface does not name.
_REASONS = {
    "no-such-thread": 404,
    "unreadable-ledger": 409,
    "scan-running": 503,
    "state-dir": 500,
    "lock": 500,
}

#: A view refusal reason → what the reader can act on, when the reason word
#: alone does not say it. `later` on a candidate is the only one today: the
#: view refuses (`view._later_by_id`), this says what the rule is.
_DETAILS = {
    "candidate": "a candidate can only be dropped",
}


class DropBody(BaseModel):
    reason: str = ""


class LaterBody(BaseModel):
    until: str


def _world() -> Any:
    """A default reader world, resolved per request so tests can substitute it."""
    from ..threads.cli import World
    return World()


def _check_id(thread_id: str) -> None:
    if not _ID.match(thread_id):
        raise HTTPException(status_code=400, detail="not a thread id")


def _map(result: Dict[str, Any]) -> Dict[str, Any]:
    if result.get("ok"):
        return result
    reason = str(result.get("reason"))
    raise HTTPException(status_code=_REASONS.get(reason, 400),
                        detail=_DETAILS.get(reason, reason))


@router.get("/api/fleet/threads")
def threads_summary() -> Dict[str, Any]:
    try:
        return view.summary(_world())
    except OSError:
        logger.error("threads api: summary failed (the state directory cannot be read)")
        raise HTTPException(
            status_code=500, detail="the threads state directory cannot be read") from None


@router.post("/api/fleet/threads/{thread_id}/drop")
def threads_drop(thread_id: str, body: DropBody) -> Dict[str, Any]:
    _check_id(thread_id)
    if not body.reason.strip():
        raise HTTPException(status_code=400, detail="a reason is required")
    result = view.drop(thread_id, body.reason, _world())
    logger.info("threads api: drop %s -> %s", thread_id,
                result.get("result") or result.get("reason"))
    return _map(result)


@router.post("/api/fleet/threads/{thread_id}/later")
def threads_later(thread_id: str, body: LaterBody) -> Dict[str, Any]:
    _check_id(thread_id)
    # The strict wire form first; a syntactically fitting but non-existent date
    # (2035-13-40) is refused by view.later's own parse, as 400 through _map.
    if not _DATE.match(body.until):
        raise HTTPException(status_code=400, detail="until must be a date in YYYY-MM-DD form")
    result = view.later(thread_id, body.until, _world())
    logger.info("threads api: later %s -> %s", thread_id,
                result.get("until") or result.get("reason"))
    return _map(result)
