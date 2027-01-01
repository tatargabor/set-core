"""Tell the agent that started a worker when the worker stopped with its mandate still open.

Layer 1 (abstract). Measured 2027-01-01 (register B-472): a fleet-started worker went silent at
20:53 with an open mandate, and its requester learned of it at 23:34, from the owner asking. A
worker that ends with `set-fleet-mandate done` tells its requester; one that just stops tells
nobody, and the work sweep (`work_close`) later closes it without a word.

So once per stop the requester is typed one line that names the silent workers. What to do about
them is the requester's decision: this module never stops, ends or continues a worker.

## Who is silent

A row with an open `work` mandate and a requester, at a free prompt (`quiet`, runtime `idle` or
`shell`), still for `SILENT_SECONDS`. One that declared what it waits for (`WAITING ON:`), or that has
a command running, gets `WAITING_SECONDS`: a wait can be right, and can also be forgotten. An `agy`
row says nothing about a running command (measured 2027-01-01: idle, with a heavy run under it), so
there the process is asked.
`operator_at` is NOT a reason to stay quiet: the mandate is open, so somebody still expects a result.

## Who never started

A worker at its runtime's folder-trust question has no session yet, so it is not `quiet` and has no
last movement (B-475, 2027-01-02: the requester guessed for 12 minutes what was wrong). It is named
once per process, with the reason the automatic approval refused it. The question is a person's to
answer, and the line says so.

## Who is told

The requester the listing resolved (`started_by`), when it is live, held by the fleet and at a free
prompt with nobody typing. A busy one is told at a later pass. All its silent workers go in one line.

The line and the state hold labels, mandate ids, session ids and times, never session content.
"""

from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from .. import local_config
from .agy_ecosystem import background_commands
from .mandate_cli import is_inbox_wait
from .parked_wake import OPERATOR_PRESENT_SECONDS, SLACK_SECONDS
from .state import attended_seconds
from .trust_prompt import skip_reason
from .work_close import is_work_agent

logger = logging.getLogger(__name__)

SILENT_SECONDS = 20 * 60
WAITING_SECONDS = 60 * 60
#: The automatic approval looks every 10 s; a prompt older than this was left for a person.
TRUST_PROMPT_SECONDS = 60
CONFIG_ENABLED = "fleet_silent_worker_notice"

_IDLE_STATUSES = ("idle", "shell")
_MAX_NAMED = 6


def enabled(get: Callable[..., Any] = local_config.get) -> bool:
    value = get(CONFIG_ENABLED)
    return value is None or str(value).strip().lower() not in ("0", "false", "off", "no")


def default_state_path() -> Path:
    base = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
    return Path(base) / "set-core" / "fleet-silent-worker.json"


def _number(value: Any) -> Optional[float]:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _free(row: Dict[str, Any]) -> bool:
    return row.get("state") == "quiet" and row.get("runtime_status") in _IDLE_STATUSES


def command_running(row: Dict[str, Any],
                    read: Callable[[int], Optional[List[str]]] = background_commands) -> bool:
    """Is a command of this agent running, its inbox watch aside?"""
    if row.get("background_running"):
        return True
    provider = row.get("provider")
    if not isinstance(provider, dict) or provider.get("provider") != "agy" or not row.get("pid"):
        return False
    return any(not is_inbox_wait(c) for c in read(int(row["pid"])) or [])


def silent(row: Dict[str, Any], told: Optional[Dict[str, Any]], *, now: float) -> str:
    """`silent`, or the reason this row is not reported. Pure."""
    if not is_work_agent(row):
        return "not-a-work-agent"
    if not _free(row) or row.get("tool"):
        return "busy"
    moved = _number(row.get("last_movement_seconds"))
    if moved is None:
        return "movement-unmeasured"
    if moved < (WAITING_SECONDS if row.get("handover") == "waiting_on" or row.get("command_running")
                else SILENT_SECONDS):
        return "recent-movement"
    stopped_at = _number((told or {}).get("stopped_at"))
    if stopped_at is not None and (now - moved) - stopped_at <= SLACK_SECONDS:
        return "already-told"
    return "silent"


def never_started(row: Dict[str, Any], told: Optional[Dict[str, Any]], *, now: float) -> str:
    """`silent` for a worker parked at the folder-trust question, or why it is not reported. Pure."""
    started = _number(row.get("process_started_at"))
    if started is not None and now - started < TRUST_PROMPT_SECONDS:
        return "starting"
    return "already-told" if (told or {}).get("trust_pid") == row.get("pid") else "silent"


def requester_of(row: Dict[str, Any], rows: List[Dict[str, Any]], *,
                 off_here: Callable[[Optional[str]], bool]) -> Tuple[str, Optional[Dict[str, Any]]]:
    """`("ready", row)` of the requester to type into, or `(reason, row or None)`. Pure."""
    started_by = row.get("started_by") or {}
    if started_by.get("state") != "live":
        return f"requester-{started_by.get('state') or 'unresolved'}", None
    asker = next((r for r in rows if r.get("pid") == started_by.get("pid")), None)
    if asker is None:
        return "requester-unresolved", None
    if asker.get("population") != "started-here" or not asker.get("terminal_label"):
        return "requester-not-fleet-held", asker
    if off_here(asker.get("terminal_label")):
        return "requester-off-here", asker
    if not _free(asker):
        return "requester-busy", asker
    human = attended_seconds(asker)
    if human is not None and human < OPERATOR_PRESENT_SECONDS:
        return "requester-attended", asker
    return "ready", asker


def notice_line(workers: List[Dict[str, Any]], why: Callable[[str], Optional[str]] = skip_reason) -> str:
    """The one line typed into the requester. Names, times and the sweep's own reason only."""
    parked = [w for w in workers if w.get("trust_prompt")]
    stopped = [w for w in workers if not w.get("trust_prompt")]
    return "[fleet] " + " ".join(([_stopped_text(stopped)] if stopped else [])
                                 + ([_parked_text(parked, why)] if parked else []))


def _parked_text(workers: List[Dict[str, Any]], why: Callable[[str], Optional[str]]) -> str:
    def one(w: Dict[str, Any]) -> str:
        reason = why(w["terminal_label"])
        refused = f", not approved automatically: {reason}" if reason else ""
        return f"{w['terminal_label']} (mandate {w['mandate']['id']}{refused})"

    return (f"Never started, waiting at the folder-trust question: {', '.join(one(w) for w in workers)}. "
            f"You started them. Only the owner can answer that question, in the fleet view: do not answer it "
            f"yourself. If you give the work to another agent, tell the owner to close this one.")


def _stopped_text(workers: List[Dict[str, Any]]) -> str:
    named = ", ".join(
        f"{w.get('terminal_label')} ({int(float(w['last_movement_seconds']) // 60)} min, "
        f"{'a command still runs, ' if w.get('command_running') else ''}"
        f"mandate {(w.get('mandate') or {}).get('id')})" for w in workers)
    return (f"Stopped with the mandate still open: {named}. "
            f"You started them. Check what each one left (its last message, its commits), then send it "
            f"the next step on the bus, or ask it to run its done step if the work is finished.")


class SilentWorkers:
    """One pass over the live rows. Every collaborator is passed in, so it can be tested alone."""

    def __init__(self, *, rows: List[Dict[str, Any]], type_line: Callable[[str, str], None],
                 state_path: Optional[Path] = None, clock: Callable[[], float] = time.time,
                 off_here: Callable[[Optional[str]], bool] = lambda label: False,
                 running: Callable[[Dict[str, Any]], bool] = command_running) -> None:
        self.rows = rows
        self.running = running
        self.type_line = type_line
        self.state_path = state_path or default_state_path()
        self.clock = clock
        self.off_here = off_here

    def _load(self) -> Dict[str, Any]:
        try:
            data = json.loads(self.state_path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save(self, state: Dict[str, Any]) -> None:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, indent=1, sort_keys=True), encoding="utf-8")
        os.replace(tmp, self.state_path)

    def run(self) -> List[Dict[str, Any]]:
        now = self.clock()
        before = self._load()
        live = {(r.get("mandate") or {}).get("id") for r in self.rows}
        state = {k: v for k, v in before.items() if k in live}
        out: List[Dict[str, Any]] = []
        due: Dict[int, Tuple[Dict[str, Any], List[Dict[str, Any]], List[Dict[str, Any]]]] = {}
        for row in self.rows:
            if not is_work_agent(row):
                continue
            told = state.get(row["mandate"]["id"])
            if row.get("trust_prompt"):
                outcome = never_started(row, told, now=now)
            else:
                row = {**row, "command_running": self.running(row)}
                outcome = silent(row, told, now=now)
            result = {"label": row.get("terminal_label"), "outcome": outcome}
            out.append(result)
            if outcome != "silent":
                continue
            outcome, asker = requester_of(row, self.rows, off_here=self.off_here)
            result["outcome"] = outcome
            if outcome == "ready":
                _, workers, results = due.setdefault(asker["pid"], (asker, [], []))
                if len(workers) == _MAX_NAMED:
                    result["outcome"] = "next-pass"  # told is recorded only for a worker that is named
                    continue
                workers.append(row)
                results.append(result)
        for asker, workers, results in due.values():
            label = asker["terminal_label"]
            try:
                self.type_line(label, notice_line(workers))
            except Exception as exc:  # noqa: BLE001 — the owner may be restarting; next pass retries
                logger.warning("fleet silent worker: typing into %s failed (%s); next pass retries",
                               label, type(exc).__name__)
                for result in results:
                    result["outcome"] = "type-failed"
                continue
            for row, result in zip(workers, results):
                state[row["mandate"]["id"]] = {"at": now, **(
                    {"trust_pid": row.get("pid")} if row.get("trust_prompt")
                    else {"stopped_at": now - float(row["last_movement_seconds"])})}
                result["outcome"] = "told"
            logger.info("fleet silent worker: told %s about %s", label,
                        ", ".join(str(w.get("terminal_label")) for w in workers))
        if state != before:
            self._save(state)
        return out
