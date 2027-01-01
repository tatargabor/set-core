"""Has a session already addressed a seat on the bus since a given moment?

The done step of a work agent (`set-fleet-mandate done`) posts a `[done]` line to its
requester. Measured 2026-11-30 (a watchdog wake-storm on one agent): 3 of 10 bus wakes in
two hours were that line, arriving 4-6 s after the SAME worker seat had already sent its own
report addressed to the requester. In a room of two every entry wakes, so each duplicate cost
the requester a whole turn. When the worker has already addressed the requester, the done line
is a closer and goes with `--quiet`: delivered, waking nobody.

The bus will not dedupe by content (the two texts differ, and a wrong guess is a missed
message), so the question is asked of the headers alone: did one of this session's seats
write an entry whose `→` clause names the requester, at or after the mandate began?

**Read-only, headers only.** Like `channels`, this reads `## ` heading lines of the worker's
OWN writer files and never a message body. The registry is read for one thing: which seat
names belong to the given session ids (a seat name can grow past eight hex digits, so it is
looked up, not derived).

**Fail direction.** Anything unreadable or unparseable answers "not addressed", which keeps
the done line waking — today's behaviour. A wrong "yes" would silence the only report.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from .channels import resolve_store_root

logger = logging.getLogger(__name__)

#: The bus's entry header (set-agent-comm `ENTRY_HEADER`): `## <ts> — <TYPE> [→ a, b] [(re: x)]`.
#: Strict on the timestamp and the type, so a markdown heading in a body is not an entry —
#: and the bus pushes a body line that would read as a header one space right when writing.
_ENTRY_HEAD = re.compile(
    r"^## (\d{4}-\d{2}-\d{2}T[\d:.]+(?:[+-]\d{2}:\d{2}|Z)?) — [A-Z][A-Z_]*"
    r"(?:\s*→\s*([^\n(]+?))?(?:\s*\(re: [^)]*\))?\s*$")


class BusReadError(OSError):
    """Raised when `strict=True` and the bus store cannot be read reliably."""


def seats_of_sessions(session_ids: Iterable[str], store_root: Optional[Path] = None,
                      *, strict: bool = False) -> List[str]:
    """Every seat name the bus registry holds for one of these session ids."""
    wanted = {s for s in session_ids if s}
    if not wanted:
        if strict:
            raise BusReadError("no session ids")
        return []
    root = store_root or resolve_store_root()
    try:
        registry = json.loads((root / "registry.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        logger.warning("bus addressed: registry unreadable (%s)", type(exc).__name__)
        if strict:
            raise BusReadError(f"registry unreadable ({type(exc).__name__})") from exc
        return []
    agents = registry.get("agents") if isinstance(registry, dict) else None
    if not isinstance(agents, dict):
        if strict:
            raise BusReadError("registry missing agents map")
        return []
    found: List[str] = []
    for agent in agents.values():
        seats = agent.get("seats") if isinstance(agent, dict) else None
        for name, seat in (seats or {}).items():
            if isinstance(seat, dict) and seat.get("session") in wanted and name not in found:
                found.append(name)
    return found


def sessionless_seat(cwd: Optional[str] = None, *, name: Optional[str] = None,
                     store_root: Optional[Path] = None) -> Optional[str]:
    """The bus seat that carries no session id, by its folder or by its name, or None.

    An `agy` agent in a project without the bus hooks is enrolled by its MCP server or by the
    `sac` command, and neither knows its session: the seat is the bare folder name with
    `session: null` (B-469). It can be addressed, but no session id leads to it.
    """
    if not cwd and not name:
        return None
    root = store_root or resolve_store_root()
    try:
        registry = json.loads((root / "registry.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        logger.warning("bus addressed: registry unreadable (%s)", type(exc).__name__)
        return None
    agents = registry.get("agents") if isinstance(registry, dict) else None
    for agent in (agents.values() if isinstance(agents, dict) else ()):
        if not isinstance(agent, dict) or not isinstance(agent.get("agent"), str):
            continue
        if (cwd and agent.get("project") != cwd) or (name and agent["agent"] != name):
            continue
        seat = (agent.get("seats") or {}).get(agent["agent"])
        if isinstance(seat, dict) and seat.get("session") is None:
            return agent["agent"]
    return None


def sole_sessionless_seat(row: Dict[str, Any], rows: Iterable[Dict[str, Any]],
                          store_root: Optional[Path] = None) -> Optional[str]:
    """The seat without a session of a live listing row, when this agent alone can hold it.

    Only an `agy` agent sits on the bus that way, and two of them in one folder share the seat.
    Waking both for one entry would put an old worker back to work beside the one that replaced
    it; a seat left there by something else belongs to no agent at all.
    """
    def seatless(r: Dict[str, Any]) -> bool:
        provider = r.get("provider")
        return isinstance(provider, dict) and provider.get("provider") == "agy" and not r.get("seat")

    cwd = row.get("cwd")
    if not cwd or not seatless(row) or sum(1 for r in rows if r.get("cwd") == cwd and seatless(r)) != 1:
        return None
    return sessionless_seat(cwd, store_root=store_root)


#: The bus writes this as the first body line of an entry sent to wake nobody.
_QUIET_MARK = "<!-- sac:quiet -->"


def read_positions(seat: str, store_root: Optional[Path] = None) -> Optional[Dict[str, Dict[str, str]]]:
    """`{room: {writer: ts}}`: how far this seat has read, or None when the bus cannot say."""
    try:
        data = json.loads(((store_root or resolve_store_root()) / "cursors.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        logger.debug("bus addressed: read positions unreadable (%s)", type(exc).__name__)
        return None
    if not isinstance(data, dict):
        return None
    suffix = f"::{seat}"
    return {k[:-len(suffix)]: v for k, v in data.items() if k.endswith(suffix) and isinstance(v, dict)}


def addressed_after(names: Iterable[str], since: float, *, own: str,
                    read: Optional[Dict[str, Dict[str, str]]] = None,
                    store_root: Optional[Path] = None) -> Optional[Tuple[float, str]]:
    """`(when, room)` of the newest entry after `since` that addresses one of `names`, or None.

    In any room: an addressed entry is for its addressee whatever the membership list says.
    `own` is the writer whose entries do not count, and an entry sent `--quiet` does not count
    either: its sender asked that it wake nobody. With `read` (`read_positions`), nor does an entry
    the seat has already read. Headers and that mark only, never a body.
    """
    wanted = set(names)
    latest: Optional[Tuple[float, str]] = None
    for path in ((store_root or resolve_store_root()) / "channels").glob("*/*.md"):
        if path.stem == own:
            continue
        seen = _epoch(str(((read or {}).get(path.parent.name) or {}).get(path.stem) or "")) or 0.0
        try:
            if path.stat().st_mtime < since:
                continue
            with open(path, "r", encoding="utf-8", errors="replace") as handle:
                lines = handle.read().splitlines()
            if lines:
                for line, after in zip(lines, lines[1:] + [""]):
                    match = _ENTRY_HEAD.match(line) if line.startswith("## ") else None
                    if not match or not match.group(2) or after.strip() == _QUIET_MARK:
                        continue
                    when = _epoch(match.group(1))
                    if when is None or when <= max(since, seen) or (latest is not None and when <= latest[0]):
                        continue
                    if wanted & {n.strip() for n in match.group(2).split(",")}:
                        latest = (when, path.parent.name)
        except OSError as exc:
            logger.debug("bus addressed: %s unreadable (%s)", path.parent.name, type(exc).__name__)
    return latest


def _epoch(ts: str) -> Optional[float]:
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def addressed_since(seats: Iterable[str], addressee: str, since: float,
                    store_root: Optional[Path] = None, *, strict: bool = False) -> Optional[str]:
    """The timestamp of the first entry one of `seats` addressed to `addressee` at or after
    `since` (epoch seconds), in any room — or None.

    The addressee must be named as a whole token in the `→` clause; a back-reference in
    `(re: …)` does not count, and neither does a broadcast.
    """
    seat_list = [s for s in seats if s]
    if not addressee:
        if strict:
            raise BusReadError("no addressee")
        return None
    channels = (store_root or resolve_store_root()) / "channels"
    if not channels.is_dir():
        if strict:
            raise BusReadError("channels directory missing")
        return None
    if not seat_list:
        return None
    unreadable = False
    for seat in seat_list:
        for path in channels.glob(f"*/{seat}.md"):
            try:
                with open(path, "r", encoding="utf-8", errors="replace") as handle:
                    for line in handle:
                        if not line.startswith("## "):
                            continue
                        match = _ENTRY_HEAD.match(line.rstrip("\n"))
                        if not match or not match.group(2):
                            continue
                        when = _epoch(match.group(1))
                        if when is None or when < since:
                            continue
                        names = [n.strip() for n in match.group(2).split(",")]
                        if addressee in names:
                            logger.info("bus addressed: %s addressed %s at %s in %s",
                                        seat, addressee, match.group(1), path.parent.name)
                            return match.group(1)
            except OSError as exc:
                unreadable = True
                logger.warning("bus addressed: %s unreadable (%s)", path.parent.name,
                               type(exc).__name__)
    if unreadable and strict:
        raise BusReadError("channel file unreadable")
    return None
