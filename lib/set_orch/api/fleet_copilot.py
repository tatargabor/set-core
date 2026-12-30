"""Fleet UI routes for `set-copilot` dictation (`ds`/`dd`) and `meeting-copilot`.

    GET  /api/fleet/copilot                               — live state across all fleet agents
    POST /api/fleet/agents/{label}/copilot/dictate/start  — start mic-only capture (/ds parity)
    POST /api/fleet/agents/{label}/copilot/dictate/stop   — stop capture & type into PTY (/dd parity)
    POST /api/fleet/agents/{label}/copilot/dictate/deliver — type text dictated on the browser's own mic
    POST /api/fleet/agents/{label}/copilot/meeting/start  — type `/meeting-copilot start ...`
    POST /api/fleet/agents/{label}/copilot/meeting/stop   — type `/meeting-copilot stop`
    POST /api/fleet/copilot/meeting/launch                — start fresh dedicated meeting session
"""

from __future__ import annotations

import logging
import re
import time
from typing import Any, Dict, List, Literal, Optional, Set, Tuple

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from ..fleet import capture, drafts
from ..fleet import copilot_bridge as cb
from ..fleet import takeover
from ..fleet.owner_client import OwnerClient, OwnerClientError
from ..project_registry import load_projects
from . import fleet as fleet_api
from .media import require_same_origin

logger = logging.getLogger(__name__)
router = APIRouter()

_SLUG_RE = re.compile(r"[^a-z0-9]+")


class DictateStartBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    max_minutes: int = Field(default=30, ge=1, le=360)


class DictateStopBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    submit: bool = True


class DictateDeliverBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(max_length=100_000)
    submit: bool = True


class MeetingStartBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["default", "lite", "zero"] = "default"
    wall: bool = True
    mirror: bool = False


class MeetingLaunchBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    project: str
    mode: Literal["default", "lite", "zero"] = "default"
    wall: bool = True
    mirror: bool = False


def _iter_agents(listing: Dict[str, Any]) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for proj in listing.get("projects") or []:
        pname = proj.get("name")
        for agent in proj.get("agents") or []:
            rows.append({**agent, "_project": pname})
    for agent in listing.get("unattached") or []:
        rows.append({**agent, "_project": None})
    return rows


def _find_held_agent(label: str) -> Dict[str, Any]:
    listing = fleet_api.fleet_agents_route(include_oneshot=False, fresh=True)
    for row in _iter_agents(listing):
        if row.get("terminal_label") == label:
            return row
    raise HTTPException(status_code=404, detail=f"no live framework-held agent with label {label!r}")


def _ensure_terminal_ready(
    row: Dict[str, Any],
    label: str,
    *,
    allow_command: bool = False,
    text: str = "",
) -> None:
    """Refuse writing to a PTY when a dialog, waiting prompt, draft, or command prefix would misfire."""
    if row.get("runtime_status") == "waiting" or (
        row.get("attention") == "prompt" and row.get("handover") != "need_input"
    ):
        raise HTTPException(
            status_code=409,
            detail={
                "error": "dialog-open",
                "reason": "a permission prompt or question dialog is open in this terminal — answer or close it first",
                **({"text": text} if text else {}),
            },
        )
    if drafts.stands(label, last_prompt_submitted_at=row.get("last_prompt_submitted_at")):
        raise HTTPException(
            status_code=409,
            detail={
                "error": "draft-open",
                "reason": "a half-written line stands in this terminal — clear or send it first",
                **({"text": text} if text else {}),
            },
        )
    if not allow_command and text and text.lstrip().startswith(capture.COMMAND_MARKS):
        mark = text.lstrip()[0]
        raise HTTPException(
            status_code=409,
            detail={
                "error": "command-prefix",
                "reason": f"dictated text starts with {mark!r} (a terminal command mark) — not submitted automatically",
                "text": text,
            },
        )


def _deliver_dictation(label: str, text: str, *, submit: bool) -> Dict[str, Any]:
    """Write dictated text into the agent PTY, or refuse with the text preserved in `detail.text`."""
    submitted = False
    if text:
        # Re-read the agent state AFTER stop_dictation returns, inside the per-terminal lock:
        # stopping can block for seconds, during which another writer or a permission dialog could appear.
        with takeover.terminal_lock(label):
            try:
                fresh_row = _find_held_agent(label)
            except HTTPException as exc:
                if exc.status_code == 404:
                    raise HTTPException(
                        status_code=409,
                        detail={
                            "error": "agent-gone",
                            "reason": "the agent exited while dictation was stopping — copy your text below",
                            "text": text,
                        },
                    ) from exc
                raise
            _ensure_terminal_ready(fresh_row, label, allow_command=False, text=text)
            try:
                if submit:
                    takeover.owner_type(label, text)
                    if isinstance(fresh_row.get("pid"), int):
                        capture.terminal_queue.mark_delivered(fresh_row["pid"])
                    submitted = True
                else:
                    payload = " ".join(text.split()).encode("utf-8")
                    OwnerClient().write(label, payload)
                    drafts.feed(label, payload)
            except OwnerClientError as exc:
                logger.warning("fleet copilot: typing dictation into %s failed (%s)", label, type(exc).__name__)
                raise HTTPException(
                    status_code=503,
                    detail={
                        "error": "typing-failed",
                        "reason": "dictation stopped, but writing into the terminal failed",
                        "text": text,
                    },
                ) from exc
        logger.info("fleet copilot: delivered %d dictated chars into %s (submit=%s)", len(text), label, submit)
    else:
        logger.info("fleet copilot: dictation stopped for %s with no captured text", label)

    return {
        "ok": True,
        "label": label,
        "text": text,
        "empty": not bool(text),
        "submitted": submitted,
    }


@router.get("/api/fleet/copilot")
def fleet_copilot_state(request: Request) -> Dict[str, Any]:
    """Snapshot of `set-copilot` dictation & meeting state across all live fleet agents."""
    require_same_origin(request)
    available = cb.copilot_bin() is not None
    listing = fleet_api.fleet_agents_route(include_oneshot=False)
    sessions: Dict[str, Dict[str, Any]] = {}
    active_meetings: List[Dict[str, Any]] = []
    seen_dirs: Set[Tuple[str, str]] = set()

    for row in _iter_agents(listing):
        label = row.get("terminal_label")
        if not label:
            continue
        cwd = row.get("cwd") or ""
        sid = row.get("session_id")
        state = cb.agent_copilot_state(cwd, sid)
        entry = {
            **state,
            "label": label,
            "pid": row.get("pid"),
            "project": row.get("project") or row.get("_project"),
            "session_id": sid,
        }
        sessions[label] = entry
        if state["active"] and state["mode"] == "meeting":
            key = (cwd, cb.safe_session_slug(sid))
            if key not in seen_dirs:
                seen_dirs.add(key)
                active_meetings.append(entry)

    projects = [
        {"name": p["name"], "path": p["path"]}
        for p in load_projects()
        if p.get("name") and p.get("path")
    ]
    return {
        "available": available,
        "sessions": sessions,
        "active_meetings": active_meetings,
        "projects": projects,
    }


@router.post("/api/fleet/agents/{label}/copilot/dictate/start")
def fleet_agent_dictate_start(
    label: str,
    request: Request,
    body: Optional[DictateStartBody] = None,
) -> Dict[str, Any]:
    """Start detached mic-only dictation scoped to this agent's session dir (`/ds`)."""
    require_same_origin(request)
    req = body or DictateStartBody()
    row = _find_held_agent(label)
    cwd = row.get("cwd")
    if not cwd:
        raise HTTPException(status_code=409, detail="agent working directory is unknown")
    try:
        result = cb.start_dictation(cwd, row.get("session_id"), max_minutes=req.max_minutes)
    except cb.CopilotConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except cb.CopilotUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except cb.CopilotError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    logger.info("fleet copilot: dictate started for %s (already_active=%s)", label, result["already_active"])
    return {"ok": True, "label": label, **result}


@router.post("/api/fleet/agents/{label}/copilot/dictate/stop")
def fleet_agent_dictate_stop(
    label: str,
    request: Request,
    body: Optional[DictateStopBody] = None,
) -> Dict[str, Any]:
    """Stop dictation, strip tooling lines, and write the spoken text to the agent PTY (`/dd`)."""
    require_same_origin(request)
    req = body or DictateStopBody()
    row = _find_held_agent(label)
    cwd = row.get("cwd")
    if not cwd:
        raise HTTPException(status_code=409, detail="agent working directory is unknown")
    try:
        result = cb.stop_dictation(cwd, row.get("session_id"))
    except cb.CopilotConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except cb.CopilotUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except cb.CopilotError as exc:
        if exc.text:
            raise HTTPException(
                status_code=502,
                detail={"error": "stop-failed", "reason": str(exc), "text": exc.text},
            ) from exc
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    return _deliver_dictation(label, result["text"], submit=req.submit)


@router.post("/api/fleet/agents/{label}/copilot/dictate/deliver")
def fleet_agent_dictate_deliver(label: str, body: DictateDeliverBody, request: Request) -> Dict[str, Any]:
    """Write text the BROWSER transcribed into the agent PTY, under the same checks as `/dd`.

    A dashboard opened from another machine records on that machine, so no host capture
    exists to stop: only the spoken text arrives here.
    """
    require_same_origin(request)
    return _deliver_dictation(label, body.text.strip(), submit=body.submit)


@router.post("/api/fleet/agents/{label}/copilot/meeting/start")
def fleet_agent_meeting_start(
    label: str,
    request: Request,
    body: Optional[MeetingStartBody] = None,
) -> Dict[str, Any]:
    """Send `/meeting-copilot start ...` into the agent's terminal."""
    require_same_origin(request)
    req = body or MeetingStartBody()
    cmd = cb.meeting_command("start", mode=req.mode, wall=req.wall, mirror=req.mirror)
    with takeover.terminal_lock(label):
        row = _find_held_agent(label)
        _ensure_terminal_ready(row, label, allow_command=True)
        try:
            takeover.owner_type(label, cmd)
            if isinstance(row.get("pid"), int):
                capture.terminal_queue.mark_delivered(row["pid"])
        except OwnerClientError as exc:
            logger.warning("fleet copilot: meeting start write to %s failed (%s)", label, type(exc).__name__)
            raise HTTPException(status_code=503, detail="could not write meeting command into terminal") from exc
    logger.info("fleet copilot: sent %r to %s", cmd, label)
    return {"ok": True, "label": label, "command": cmd}


@router.post("/api/fleet/agents/{label}/copilot/meeting/stop")
def fleet_agent_meeting_stop(label: str, request: Request) -> Dict[str, Any]:
    """Send `/meeting-copilot stop` into the agent's terminal."""
    require_same_origin(request)
    cmd = cb.meeting_command("stop")
    with takeover.terminal_lock(label):
        row = _find_held_agent(label)
        _ensure_terminal_ready(row, label, allow_command=True)
        try:
            takeover.owner_type(label, cmd)
            if isinstance(row.get("pid"), int):
                capture.terminal_queue.mark_delivered(row["pid"])
        except OwnerClientError as exc:
            logger.warning("fleet copilot: meeting stop write to %s failed (%s)", label, type(exc).__name__)
            raise HTTPException(status_code=503, detail="could not write meeting stop into terminal") from exc
    logger.info("fleet copilot: sent %r to %s", cmd, label)
    return {"ok": True, "label": label, "command": cmd}


@router.post("/api/fleet/copilot/meeting/launch")
def fleet_copilot_meeting_launch(body: MeetingLaunchBody, request: Request) -> Dict[str, Any]:
    """Launch a fresh dedicated Claude Code session running `/meeting-copilot start ...`."""
    require_same_origin(request)
    project_entry = next((p for p in load_projects() if p.get("name") == body.project), None)
    if not project_entry or not project_entry.get("path"):
        raise HTTPException(status_code=404, detail=f"unknown project: {body.project}")
    cmd = cb.meeting_command("start", mode=body.mode, wall=body.wall, mirror=body.mirror)
    slug = _SLUG_RE.sub("-", body.project.lower()).strip("-")[:20] or "project"
    stamp = time.strftime("%H%M%S")
    label = f"meeting-{slug}-{stamp}"
    started = fleet_api.fleet_start_agent(
        fleet_api.StartAgentBody(
            label=label,
            cwd=str(project_entry["path"]),
            kind="coordinate",
            provider="anthropic",
            title=f"Meeting Copilot · {body.project}",
            requested_by="operator",
            mandate=fleet_api.MandateBody(
                goal=(
                    f"Run `{cmd}` immediately to start the Meeting Copilot session for {body.project}. "
                    "Follow the meeting-copilot skill through all phases without stopping until the user ends it."
                )
            ),
        )
    )
    return {
        "ok": True,
        "label": started.get("label") or label,
        "project": body.project,
        "command": cmd,
        "agent": started,
    }
