"""Who a recorded requester IS today — after a `/clear`, a rename, or its end.

A start records who asked as a string: a bus seat (`name#<session prefix>`), a runtime id
(`claude:<prefix>`), or a fleet label taken from the starter's environment. All three go
stale while the requester lives on:

- a `/clear` rotates the session id, so the seat names a session nobody holds (B-401);
- a rename changes the label, while the environment keeps the one from the start, so an
  agent goes on recording its old name for every agent it starts (B-403).

Two facts do survive, and this module joins on them: the mandate and the roster list the
earlier session ids of a label, and the scope unit is named after the label the agent was
STARTED under — which is exactly the name its environment still carries.

The answer is one of three states, never a missing key: `live`, `ended` (known, not
running), `unresolved` (no record knows it). It stays a claim about who asked: this says
which agent the recorded name belongs to, not that the request was verified.

Pure over its inputs apart from the roster read, which is cached on the file's identity.
"""

from __future__ import annotations

import logging
import os
import re
import threading
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple

from . import roster
from .scopes import unit_name

logger = logging.getLogger(__name__)

LIVE = "live"
ENDED = "ended"
UNRESOLVED = "unresolved"

#: `project#1a2b3c4d` and `claude:1a2b3c4d` — a name that carries a session prefix.
_SESSION_REF = re.compile(r"[#:]([0-9a-f]{8,})$")


def names_a_session(ref: str) -> bool:
    """Does this recorded requester name one session, and not a label?"""
    return _SESSION_REF.search(ref) is not None


@dataclass(frozen=True)
class LiveAgent:
    """What the join needs of one running agent."""

    pid: int
    label: Optional[str] = None
    unit: Optional[str] = None
    session_id: Optional[str] = None
    mandate_id: Optional[str] = None
    #: When the process started, epoch seconds. None = not measured.
    started_at: Optional[float] = None


def process_started_at(pid: int, *, proc_root: str = "/proc") -> Optional[float]:
    """When a process started, or None where `/proc` cannot say."""
    try:
        with open(f"{proc_root}/{int(pid)}/stat", encoding="utf-8", errors="replace") as fh:
            ticks = int(fh.read().rpartition(")")[2].split()[19])
        with open(f"{proc_root}/stat", encoding="utf-8") as fh:
            boot = next(int(line.split()[1]) for line in fh if line.startswith("btime "))
        return boot + ticks / os.sysconf("SC_CLK_TCK")
    except (OSError, ValueError, IndexError, StopIteration):
        return None


#: Clock slack between a start request and the process it produced.
_SLACK_SECONDS = 5.0


@dataclass(frozen=True)
class RecordedSession:
    session_id: str
    label: str
    last_seen: float
    first_seen: float = 0.0
    #: Names the session had before a rename.
    former: Tuple[str, ...] = ()


#: `requested_by` of a start by the person at the screen. Not a seat: nothing is reported back to it.
OPERATOR = "operator"

_cache: Dict[str, Tuple[tuple, List[RecordedSession]]] = {}
_cache_lock = threading.Lock()


def recorded_sessions(path: Optional[str] = None) -> List[RecordedSession]:
    """Every (session, label) the roster holds, newest first. Empty when it cannot be read."""
    path = path or roster.default_roster_path()
    try:
        st = os.stat(path)
    except OSError:
        return []
    key = (st.st_ino, st.st_mtime_ns, st.st_size)
    with _cache_lock:
        hit = _cache.get(path)
        if hit is not None and hit[0] == key:
            return hit[1]
    out: List[RecordedSession] = []
    try:
        document, _existed = roster._load(path)
        for entries in document.get("projects", {}).values():
            for entry in entries.values():
                if entry.get("session_id") and entry.get("label"):
                    out.append(RecordedSession(str(entry["session_id"]), str(entry["label"]),
                                               float(entry.get("last_seen") or 0.0),
                                               float(entry.get("first_seen") or 0.0),
                                               tuple(entry.get("former_labels") or ())))
    except Exception as exc:  # noqa: BLE001 — an unreadable roster narrows the answer, never breaks a listing
        logger.warning("fleet requester: the roster could not be read (%s)", type(exc).__name__)
        return []
    out.sort(key=lambda r: r.last_seen, reverse=True)
    with _cache_lock:
        _cache[path] = (key, out)
    return out


class Directory:
    """The running agents and the records that name their earlier selves."""

    def __init__(self, live: Iterable[LiveAgent],
                 mandates: Optional[Mapping[str, Mapping[str, Any]]] = None,
                 sessions: Optional[List[RecordedSession]] = None) -> None:
        self._live = list(live)
        self._mandates = sorted((mandates or {}).values(),
                                key=lambda r: r.get("declared_at") or 0, reverse=True)
        self._sessions = sessions or []

    def _was_there(self, agent: LiveAgent, name: str, since: Optional[float]) -> bool:
        """Could this agent have asked for something at `since`?

        A label can be given again once its agent has ended. Without this an unrelated agent
        that got the name later would be shown as the requester, and be sent the done line
        meant for the one that is gone. A desk is exempt: its label is the project's address,
        and the desk of today does answer for the desk of yesterday. A restored agent is a
        new process with its old session, so the session's own history counts too.
        """
        if since is None or agent.started_at is None or name.endswith("-desk"):
            return True
        if agent.started_at <= since + _SLACK_SECONDS:
            return True
        return any(s.session_id == agent.session_id and s.first_seen
                   and s.first_seen <= since + _SLACK_SECONDS for s in self._sessions)

    def _by_name(self, name: str, since: Optional[float] = None) -> Optional[LiveAgent]:
        # The unit first: it is the name the agent was started under, so it is the one a
        # renamed agent keeps recording, whoever carries that label today.
        unit = unit_name(name)
        for agent in self._live:
            if agent.unit and agent.unit == unit and self._was_there(agent, name, since):
                return agent
        for agent in self._live:
            if agent.label == name and self._was_there(agent, name, since):
                return agent
        return self._by_former_name(name, since)

    def _by_former_name(self, name: str, since: Optional[float]) -> Optional[LiveAgent]:
        """The agent that had this name before a rename and was resumed since (B-409).

        The resumed process has a unit of the new name, so only the session that was renamed
        still knows the old one. After a `/clear` the agent runs a later session: it is the
        same one when that renamed session was still seen while this process ran. A desk's
        label is an address, not a name, and does not follow its old holder.
        """
        if name.endswith("-desk"):
            return None
        for was in self._sessions:
            if name not in was.former or (since is not None and was.first_seen > since + _SLACK_SECONDS):
                continue
            # Somebody else was given the name after this one, and before the request.
            if any(s.label == name and s.first_seen > was.first_seen
                   and (since is None or s.first_seen <= since + _SLACK_SECONDS) for s in self._sessions):
                continue
            for agent in self._live:
                if agent.session_id == was.session_id or (
                        agent.label == was.label and agent.started_at is not None
                        and was.last_seen >= agent.started_at):
                    return agent
        return None

    def _known_name(self, name: str) -> bool:
        return (any(r.get("label") == name for r in self._mandates)
                or any(s.label == name or name in s.former for s in self._sessions))

    def resolve(self, ref: Optional[str], since: Optional[float] = None) -> Dict[str, Any]:
        """`{"state", "pid", "label"}` for one recorded requester, asked for at `since`."""
        ref = str(ref or "").strip()
        if not ref:
            return {"state": UNRESOLVED, "pid": None, "label": None}
        match = _SESSION_REF.search(ref)
        if match is None:
            agent = self._by_name(ref, since)
            if agent is not None:
                return self._found(agent)
            return {"state": ENDED if self._known_name(ref) else UNRESOLVED,
                    "pid": None, "label": ref if self._known_name(ref) else None}
        prefix = match.group(1)
        for agent in self._live:
            if (agent.session_id or "").startswith(prefix):
                return self._found(agent)
        label = None
        for record in self._mandates:
            if any(str(s).startswith(prefix) for s in record.get("session_ids") or []):
                for agent in self._live:
                    if agent.mandate_id and agent.mandate_id == record.get("id"):
                        return self._found(agent)
                label = record.get("label")
                break
        if not label:
            label = next((s.label for s in self._sessions if s.session_id.startswith(prefix)), None)
        if not label:
            return {"state": UNRESOLVED, "pid": None, "label": None}
        agent = self._by_name(str(label), since)
        return self._found(agent) if agent is not None else {
            "state": ENDED, "pid": None, "label": str(label)}

    @staticmethod
    def _found(agent: LiveAgent) -> Dict[str, Any]:
        return {"state": LIVE, "pid": agent.pid, "label": agent.label}

    def sessions_of(self, ref: str, since: Optional[float] = None) -> List[str]:
        """Session ids of a recorded requester, the running one first, then newest first.

        More than one, because the bus registry keeps a seat under the session id it was
        enrolled with: after a `/clear` the newest session may hold no seat while an
        earlier one of the same process still does (B-393).

        A runtime id (`claude:<prefix>`, B-461) names one session: that session, and the
        agent running it today. It never falls back to whoever else has had the label.
        """
        match = _SESSION_REF.search(ref)
        if match is not None:
            return self._sessions_of_prefix(ref, match.group(1), since)
        out: List[str] = []
        names = {ref}
        agent = self._by_name(ref, since)
        if agent is not None:
            if agent.session_id:
                out.append(agent.session_id)
            if agent.label:
                names.add(agent.label)
        # With the requester gone, a session that began after the request belongs to
        # whoever was given the name next.
        late = agent is None and since is not None and not ref.endswith("-desk")
        out += [s.session_id for s in self._sessions
                if s.label in names and not (late and s.first_seen > since + _SLACK_SECONDS)]
        for record in self._mandates:
            if record.get("label") in names and not (
                    late and (record.get("declared_at") or 0) > since + _SLACK_SECONDS):
                out += [str(s) for s in reversed(record.get("session_ids") or [])]
        return list(dict.fromkeys(out))

    def _ran_session(self, agent: LiveAgent, prefix: str) -> bool:
        """Is this process the one that ran the session, and not just the label's next holder?

        `resolve` may arrive at an agent through the label alone. Good enough to show, not to
        address: a done line sent there reaches somebody who asked for nothing.
        """
        if (agent.session_id or "").startswith(prefix):
            return True
        if agent.mandate_id and any(
                r.get("id") == agent.mandate_id
                and any(str(s).startswith(prefix) for s in r.get("session_ids") or [])
                for r in self._mandates):
            return True
        return agent.started_at is not None and any(
            s.session_id.startswith(prefix) and s.last_seen >= agent.started_at
            for s in self._sessions)

    def _sessions_of_prefix(self, ref: str, prefix: str, since: Optional[float]) -> List[str]:
        found = self.resolve(ref, since)
        agent = next((a for a in self._live if a.pid == found["pid"]), None) \
            if found["state"] == LIVE else None
        out = [agent.session_id] if agent is not None and agent.session_id \
            and self._ran_session(agent, prefix) else []
        out += [s.session_id for s in self._sessions if s.session_id.startswith(prefix)]
        for record in self._mandates:
            own = [str(s) for s in reversed(record.get("session_ids") or [])]
            # One mandate is one agent, so its other sessions are the same requester after a clear.
            if any(s.startswith(prefix) for s in own):
                out += own
        return list(dict.fromkeys(out))


def live_from_listing(listing: Mapping[str, Any]) -> List[LiveAgent]:
    """The running agents out of a `GET /api/fleet/agents` answer."""
    out: List[LiveAgent] = []
    for group in listing.get("projects") or []:
        for row in group.get("agents") or []:
            if isinstance(row, Mapping) and row.get("pid"):
                out.append(LiveAgent(pid=int(row["pid"]), label=row.get("terminal_label"),
                                     unit=row.get("unit"), session_id=row.get("session_id"),
                                     mandate_id=(row.get("mandate") or {}).get("id"),
                                     started_at=row.get("process_started_at")))
    return out
