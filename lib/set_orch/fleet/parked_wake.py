"""Wake a parked fleet work agent that missed a bus entry — a safety net, not a transport.

Layer 1 (abstract). Measured 2026-11-29 (register B-276): a fleet-started work agent parked at
00:54 on a background `sac wait`, waiting for a "box free" notice. The notice was posted at
01:32 in one of its rooms, as a broadcast FACT, which by the bus's rule wakes nobody. The agent
slept until 07:23, and the session waiting on it slept with it — six hours, every link looking
healthy. The bus now lets a waiter declare what it waits for (set-agent-comm `6ee45c4`), but a
declaration can be forgotten, and the next miss will have another shape.

So the fleet checks the one thing every miss has in common: **an agent that has not moved since
before something was written in one of its rooms.** When that has lasted past a grace (the bus's
own wake had its chance) the agent is typed one line that points at the rooms. Reading is its
job; the line carries no entry text.

## What is read — the confidentiality line

Only names and modification times: the seat's room list (`members.json`) and the mtime of each
`channels/<room>/<writer>.md` whose writer is not the seat itself. No entry is opened, so
nothing derived from a body can reach a log, a state file or the typed line.

## Who is woken

A row of the live inventory that the fleet started (`population == "started-here"`, a terminal
label) and that holds a `work` mandate. A desk with an open request is the takeover's
(`fleet-engagement-takeover`); an interactive session may have its person at the keyboard, and
is left alone. The agent must be at a free prompt (`quiet`, runtime `idle` or `shell`), parked
for at least `PARK_SECONDS`, with no human input for `OPERATOR_PRESENT_SECONDS`.

## An `agy` agent and an entry addressed to it

The bus rings a Claude window through its inbox socket. An `agy` window has none, so an entry
addressed to it is reported as sent and wakes nobody (measured 2027-01-01, B-473: a REQUEST to an
idle worker, and no turn). For such a row the fleet is the doorbell: an entry whose `→` clause names
the seat wakes it after `ADDRESSED_SECONDS`. Only entry HEADERS are read for this, never a body.

## How often

Once per (session, newest foreign write), and never twice within `COOLDOWN_SECONDS` for one
session. The state file holds only session ids, room names and epochs.
"""

from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

from .. import local_config
from . import bus_addressed
from .channels import resolve_store_root
from .state import attended_seconds

logger = logging.getLogger(__name__)

#: How long an agent must have been still before a missed entry counts.
PARK_SECONDS = 30 * 60
#: How old the foreign write must be: the bus's own wake (and its safety net) go first.
GRACE_SECONDS = 10 * 60
#: Never wake one session twice within this.
COOLDOWN_SECONDS = 60 * 60
#: For an `agy` agent and an entry addressed to it: how long it must have been still, how old the
#: entry must be (an armed `sac wait` goes first), and the least time between two such wakes.
ADDRESSED_SECONDS = 2 * 60
ADDRESSED_COOLDOWN_SECONDS = 5 * 60
#: A human typed into the terminal this recently: they are there, the fleet stays out.
OPERATOR_PRESENT_SECONDS = 10 * 60
#: A write this close to the park start is the agent's own conversation settling.
SLACK_SECONDS = 30

LOOP_INTERVAL_SECONDS = 5 * 60
CONFIG_ENABLED = "fleet_parked_wake"

_IDLE_STATUSES = ("idle", "shell")


def enabled(get: Callable[..., Any] = local_config.get) -> bool:
    value = get(CONFIG_ENABLED)
    if value is None:
        return True
    return str(value).strip().lower() not in ("0", "false", "off", "no")


def default_state_path() -> Path:
    base = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
    return Path(base) / "set-core" / "fleet-parked-wake.json"


def _number(value: Any) -> Optional[float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def seat_rooms(seat: str, root: Path) -> List[str]:
    """The rooms a seat is a member of, minus the ones it left. [] when unreadable."""
    try:
        book = json.loads((root / "members.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        logger.debug("fleet parked wake: members.json unreadable (%s)", type(exc).__name__)
        return []
    record = book.get(seat) if isinstance(book, dict) else None
    if isinstance(record, list):
        return [r for r in record if isinstance(r, str)]
    if isinstance(record, dict):
        left = set(r for r in record.get("left") or [] if isinstance(r, str))
        return [r for r in record.get("rooms") or [] if isinstance(r, str) and r not in left]
    return []


def foreign_writes(seat: str, rooms: Iterable[str], root: Path) -> Dict[str, float]:
    """{room: mtime of the newest file another writer has there}. Names and mtimes only."""
    out: Dict[str, float] = {}
    for room in rooms:
        try:
            entries = list((root / "channels" / room).iterdir())
        except OSError:
            continue
        for path in entries:
            if path.suffix != ".md" or path.stem == seat:
                continue
            try:
                mtime = path.stat().st_mtime
            except OSError:
                continue
            if mtime > out.get(room, 0.0):
                out[room] = mtime
    return out


def newest(writes: Dict[str, float]) -> Optional[Tuple[float, str]]:
    if not writes:
        return None
    room = max(writes, key=lambda r: writes[r])
    return writes[room], room


def without_doorbell(row: Dict[str, Any]) -> bool:
    """Does the bus have no way to ring this agent's window?"""
    provider = row.get("provider")
    return isinstance(provider, dict) and provider.get("provider") == "agy"


def decide(row: Dict[str, Any], latest: Optional[Tuple[float, str]], last: Optional[Dict[str, Any]], *,
           now: float, addressed: bool = False) -> str:
    """`wake`, or the reason not to. Pure. `addressed`: `latest` names this seat, and no
    doorbell of the bus reaches it, so the short bounds apply."""
    park, grace, cooldown = ((ADDRESSED_SECONDS, ADDRESSED_SECONDS, ADDRESSED_COOLDOWN_SECONDS) if addressed
                             else (PARK_SECONDS, GRACE_SECONDS, COOLDOWN_SECONDS))
    mandate = row.get("mandate") or {}
    if row.get("population") != "started-here" or not row.get("terminal_label"):
        return "not-fleet-held"
    if mandate.get("kind") != "work":
        return "not-a-work-agent"
    if not row.get("seat"):
        return "no-seat"
    if row.get("state") != "quiet" or row.get("runtime_status") not in _IDLE_STATUSES:
        return "busy"
    moved = _number(row.get("last_movement_seconds"))
    if moved is None:
        return "movement-unmeasured"
    if moved < park:
        return "not-parked-long"
    human = attended_seconds(row)
    if human is not None and human < OPERATOR_PRESENT_SECONDS:
        return "operator-present"
    if latest is None:
        return "nothing-new"
    written, _room = latest
    parked_at = now - moved
    if not addressed and written <= parked_at + SLACK_SECONDS:
        return "nothing-new"
    if now - written < grace:
        return "within-grace"
    if last:
        if _number(last.get("written")) is not None and written <= float(last["written"]):
            return "already-woken-for-this"
        at = _number(last.get("at"))
        if at is not None and now - at < cooldown:
            return "cooldown"
    return "wake"


def wake_line(rooms: List[str], parked_minutes: int, *, addressed: bool = False) -> str:
    """The one line typed into the agent. Room names only — never an entry's text."""
    if addressed:
        return (f"[fleet] A bus entry addressed to you arrived in room {rooms[0]} while you stood idle "
                f"({parked_minutes} min). Read that room's inbox. If it asks for something, do it and answer there; "
                f"if it only informs you, go on with your mandate and send no reply.")
    shown = ", ".join(rooms[:4]) + (f" (+{len(rooms) - 4})" if len(rooms) > 4 else "")
    return (f"[fleet] You have been parked {parked_minutes} min, and since then other seats wrote in "
            f"your bus rooms ({shown}) without waking you. Read your inbox for those rooms; if one "
            f"of the entries is what you were waiting for, continue your mandate, otherwise go "
            f"back to your wait.")


class ParkedWake:
    """One pass over the live rows. Every collaborator is passed in, so it can be tested alone."""

    def __init__(self, *, rows: List[Dict[str, Any]], type_line: Callable[[str, str], None],
                 root: Optional[Path] = None, state_path: Optional[Path] = None,
                 clock: Callable[[], float] = time.time,
                 off_here: Callable[[Optional[str]], bool] = lambda label: False) -> None:
        self.rows = rows
        self.type_line = type_line
        self.root = root or resolve_store_root()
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

    def _addressed(self, row: Dict[str, Any], now: float) -> Optional[Tuple[float, str]]:
        """The newest unread entry that names this agent, when the bus cannot ring it.

        Unread since its mandate began, not since it parked: one that arrived during its last
        turn is missed mail too. Where the bus cannot say what was read, only what came after
        the park counts.
        """
        moved = _number(row.get("last_movement_seconds"))
        if moved is None or not without_doorbell(row):
            return None
        seat = row["seat"]
        project = seat.partition("#")[0]
        # The project's bare name means this agent only where nobody else answers to it.
        alone = not any(r.get("session_id") != row.get("session_id") and (
            r.get("cwd") == row.get("cwd") or str(r.get("seat") or "").partition("#")[0] == project)
            for r in self.rows)
        names = {seat, project} if alone else {seat}
        since, read = now - moved + SLACK_SECONDS, bus_addressed.read_positions(seat, self.root)
        declared_at = _number((row.get("mandate") or {}).get("declared_at"))
        if read is not None and declared_at is not None:
            since = min(since, declared_at)
        return bus_addressed.addressed_after(names, since, own=seat, read=read, store_root=self.root)

    def run(self) -> List[Dict[str, Any]]:
        now = self.clock()
        state = self._load()
        out: List[Dict[str, Any]] = []
        changed = False
        live_sessions = set()
        for row in self.rows:
            session = str(row.get("session_id") or "")
            if not session:
                continue
            live_sessions.add(session)
            mandate = row.get("mandate") or {}
            if mandate.get("kind") != "work" or row.get("population") != "started-here":
                continue
            seat = str(row.get("seat") or bus_addressed.sole_sessionless_seat(
                row, self.rows, store_root=self.root) or "")
            row = {**row, "seat": seat}
            writes = foreign_writes(seat, seat_rooms(seat, self.root), self.root) if seat else {}
            latest = newest(writes)
            outcome = decide(row, latest, state.get(session), now=now)
            named = None
            if outcome != "wake" and seat:
                named = self._addressed(row, now)
                if named is not None and decide(row, named, state.get(session), now=now, addressed=True) == "wake":
                    outcome, latest, writes = "wake", named, {named[1]: named[0]}
                else:
                    named = None
            if outcome == "wake" and self.off_here(row.get("terminal_label")):
                outcome = "off-here"
            result = {"session": session[:8], "label": row.get("terminal_label"), "outcome": outcome}
            if outcome == "wake":
                written, _room = latest  # type: ignore[misc]
                moved = float(row["last_movement_seconds"])
                fresh = sorted(r for r, t in writes.items() if t > now - moved + SLACK_SECONDS)
                parked_minutes = int(moved // 60)
                try:
                    self.type_line(row["terminal_label"], wake_line(
                        fresh or [latest[1]], parked_minutes, addressed=named is not None))
                except Exception as exc:  # noqa: BLE001 — the owner may be restarting; next pass retries
                    logger.warning("fleet parked wake: typing into %s failed (%s); next pass retries",
                                   row.get("terminal_label"), type(exc).__name__)
                    result["outcome"] = "type-failed"
                    out.append(result)
                    continue
                state[session] = {"at": now, "written": written}
                changed = True
                logger.info("fleet parked wake: woke %s (session %s, parked %d min, %d room(s) written since)",
                            row.get("terminal_label"), session[:8], parked_minutes, len(fresh))
            else:
                logger.debug("fleet parked wake: %s kept (%s)", row.get("terminal_label"), outcome)
            out.append(result)
        stale = [s for s in state if s not in live_sessions]
        for s in stale:
            del state[s]
            changed = True
        if changed:
            self._save(state)
        return out
