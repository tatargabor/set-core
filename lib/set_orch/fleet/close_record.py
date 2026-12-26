"""What the fleet records when it closes an agent (capability `fleet-close-record`).

Layer 1 (abstract). A mandate's `ended` used to hold `{at, reason}` and nothing else, and an
agent with no mandate left nothing at all once the runtime deleted its session record. So
after a night of closes nobody could tell which work had finished and which had been cut
(measured 2026-12-04: 108 closes in 14 hours, none recording how far its agent got).

## The record is taken AT the close

Every close path builds the record before it stops the agent, or, for a mandate ended
because its agent is gone, at the moment it is ended. Afterwards the facts are gone: the seat's
focus is replaced by its next session, and the scope unit is garbage-collected. A record
assembled later would look as precise as one taken at the time, and would not be.

## Every field is a measurement or an explicit absence

`{"value": …}` or `{"unmeasured": "<reason>"}`, never blank. A blank field reads as
"nothing was there", which is the false-absence class. Nothing is derived from a label, a
directory or a transcript: the focus is what the agent declared, the report is what it
said or what the engagement store recorded, and open work is copied only from a scope that
names an OpenSpec change.

## Log the shape, never the text

A focus sentence or a done line is the operator's or an agent's own words, and may name a
client. Log lines carry ids, reasons and flags only.
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import logging
import os
import re
import secrets
import shutil
import signal
import subprocess
import time
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, Iterator, List, Mapping, Optional

from . import memory_kills
from .mandate import atomic_write_json

logger = logging.getLogger(__name__)

#: The reasons a close can carry. The mandate reasons, plus the two that need no mandate.
#: `idle-close`: the idle sweep closed an interactive agent. `gone`: an agent with no
#: mandate left the listing and its scope was measured gone.
CLOSE_REASONS = ("stopped", "ended", "desk-quiet", "agent-done", "work-idle", "replaced",
                 "idle-close", "gone")

#: Reasons that always flag a close: the work was cut rather than finished.
CUT_REASONS = ("ended", "stopped", "work-idle", "idle-close", "gone")

#: Engagement states in which the requester is still waiting.
WAITING_STATES = ("resolving", "open", "held")

#: States in which the requester got no answer, and did not take the request back: the
#: waiting ones plus `failed` (verify finding, 2026-12-04 — a failed request left unflagged is
#: the quiet direction). `withdrawn` is the asker's own act and is not "left unanswered".
UNANSWERED_STATES = WAITING_STATES + ("failed",)

#: An owner that started at most this long before the end is the cause of it.
OWNER_RESTART_WINDOW_SECONDS = 900.0

#: Per-source budget. A close is never refused, nor held longer than this per source.
SOURCE_TIMEOUT_SECONDS = 5.0

OWNER_UNIT = "set-agent-owner.service"

RETENTION_SECONDS = 30 * 24 * 3600
VERSION = 1

__all__ = [
    "CLOSE_REASONS", "CUT_REASONS", "build", "for_mandate", "failed_record", "measure_cause", "flagged", "CloseStore",
    "default_store_path", "default_reaped_exits_path", "record_reaped_exit", "read_reaped_exit",
    "describe_wait_status", "value", "unmeasured",
]


def value(v: Any) -> Dict[str, Any]:
    return {"value": v}


def unmeasured(reason: str) -> Dict[str, Any]:
    return {"unmeasured": reason}


# -- the sources ------------------------------------------------------------------------


def _focus(session_id: Optional[str], seats: Any) -> Dict[str, Any]:
    if not session_id:
        return unmeasured("no-session-id")
    if seats is None:
        return unmeasured("registry-unreadable")
    seat = seats.get(session_id)
    text = getattr(seat, "focus_text", None) if seat is not None else None
    if not text:
        return unmeasured("no-focus-declared")
    return value({"text": text, "at": getattr(seat, "focus_at", None)})


def _requests(mandate: Optional[Mapping[str, Any]], engagements: Any) -> Dict[str, Any]:
    if mandate is None:
        return unmeasured("no-mandate")
    if engagements is None:
        return unmeasured("engagements-unreadable")
    held = [e for e in engagements if e.get("desk_mandate") == mandate.get("id")]
    if not held:
        return unmeasured("none-held")
    waiting = [e["id"] for e in held if e.get("state") in WAITING_STATES]
    unanswered = [e["id"] for e in held if e.get("state") in UNANSWERED_STATES]
    answered = [e for e in held if e.get("state") == "answered"]
    return value({
        "held": len(held),
        "answered": len(answered),
        "waiting": waiting,
        "unanswered": unanswered,
        "answers": [e.get("answer_ts") for e in answered if e.get("answer_ts")],
    })


def _report(done_line: Optional[str], requests: Dict[str, Any]) -> Dict[str, Any]:
    if done_line and done_line.strip():
        return value({"done_line": done_line.strip()})
    answers = (requests.get("value") or {}).get("answers") or []
    if answers:
        return value({"answers": answers})
    return unmeasured("no-report")


_UNTICKED = re.compile(r"^\s*-\s\[ \]", re.MULTILINE)
_TICKED = re.compile(r"^\s*-\s\[[xX]\]", re.MULTILINE)


def _safe_change(change: Any) -> Optional[str]:
    """The change name when it is a plain folder name, else None. A name with a separator,
    a `..` segment or nothing in it is never joined into a path."""
    name = str(change).strip()
    if not name or "/" in name or "\\" in name or ".." in name or "\0" in name:
        return None
    return name


def _tasks_path(mandate: Optional[Mapping[str, Any]]) -> Optional[Path]:
    scope = (mandate or {}).get("scope") or {}
    change = scope.get("change") if isinstance(scope, dict) else None
    cwd = (mandate or {}).get("cwd")
    name = _safe_change(change) if change else None
    if not name or not cwd:
        return None
    return Path(cwd) / "openspec" / "changes" / name / "tasks.md"


def _read_tasks(path: Path) -> str:
    # `replace`, so one stray byte cannot turn a countable file into an exception.
    return path.read_text(encoding="utf-8", errors="replace")


def unticked_lines(mandate: Optional[Mapping[str, Any]], limit: int = 5,
                   width: int = 160) -> List[str]:
    """The first `limit` unticked task lines of the declared change, each cut to `width`.

    The same file `open_work` counts. Never raises: whatever cannot be read answers [].
    """
    try:
        path = _tasks_path(mandate)
        if path is None:
            return []
        out: List[str] = []
        for raw in _read_tasks(path).splitlines():
            if _UNTICKED.match(raw):
                out.append(raw.strip()[:width])
                if len(out) >= limit:
                    break
        return out
    except Exception as exc:  # noqa: BLE001 — naming open tasks is help, never a failure
        logger.warning("fleet close record: unticked lines not read (%s)", type(exc).__name__)
        return []


def open_work(mandate: Optional[Mapping[str, Any]]) -> Dict[str, Any]:
    """Ticked and unticked task counts of the change the mandate declares, or why not measured."""
    scope = (mandate or {}).get("scope") or {}
    change = scope.get("change") if isinstance(scope, dict) else None
    if not change:
        return unmeasured("not-declared")
    cwd = (mandate or {}).get("cwd")
    if not cwd:
        return unmeasured("no-cwd")
    tasks = _tasks_path(mandate)
    if tasks is None:
        # A declared name that is not a plain folder name. Its own word: "not found" would
        # read as "nothing to measure", and the done step goes on for that.
        return unmeasured("unsafe-change-name")
    try:
        text = _read_tasks(tasks)
    except (FileNotFoundError, NotADirectoryError):
        return unmeasured("change-not-found")
    except OSError:
        # The file is there and could not be read (a directory in its place, no permission).
        return unmeasured("change-unreadable")
    return value({"change": change, "unticked": len(_UNTICKED.findall(text)),
                  "ticked": len(_TICKED.findall(text))})


# -- the cause of an `ended` ------------------------------------------------------------


def _systemctl_show(unit: str, props: Iterable[str]) -> Optional[Dict[str, str]]:
    """`systemctl --user show` as a dict, or None when it cannot be asked."""
    if not shutil.which("systemctl"):
        return None
    try:
        proc = subprocess.run(
            ["systemctl", "--user", "show", unit, "-p", ",".join(props)],
            capture_output=True, text=True, timeout=SOURCE_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        logger.warning("fleet close record: systemctl show %s failed (%s)", unit, type(exc).__name__)
        return None
    if proc.returncode != 0:
        return None
    out: Dict[str, str] = {}
    for line in proc.stdout.splitlines():
        key, _, val = line.partition("=")
        out[key.strip()] = val.strip()
    return out


def _mono_to_wall(usec: str, *, now: float, mono_now: float) -> Optional[float]:
    try:
        n = int(usec)
    except (TypeError, ValueError):
        return None
    if n <= 0:
        return None
    return now - (mono_now - n / 1e6)


REAPED_EXIT_MAX_ENTRIES = 500


def default_reaped_exits_path() -> str:
    """Machine-local record of child exits observed by the agent owner (B-347)."""
    base = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
    return os.path.join(base, "set-core", "fleet-reaped-exits.json")


def describe_wait_status(status: int) -> Dict[str, Any]:
    """Structured waitpid status for the closing record (B-347)."""
    if os.WIFEXITED(status):
        code = os.WEXITSTATUS(status)
        return {
            "kind": "exited",
            "code": code,
            "description": "exited cleanly" if code == 0 else f"exited with code {code}",
        }
    if os.WIFSIGNALED(status):
        sig = os.WTERMSIG(status)
        try:
            sig_name = signal.Signals(sig).name
        except ValueError:
            sig_name = f"signal {sig}"
        return {
            "kind": "signaled",
            "signal": sig,
            "signal_name": sig_name,
            "description": f"killed by {sig_name}",
        }
    return {"kind": "status", "raw": status, "description": f"status {status}"}


def record_reaped_exit(*, unit: str, label: str, pid: int, status: int,
                       at: Optional[float] = None, path: Optional[str] = None) -> None:
    """Persist what the owner observed when it reaped an agent child (B-347). Never raises."""
    if not unit:
        return
    target = Path(path or default_reaped_exits_path())
    now = time.time() if at is None else float(at)
    entry = {"unit": unit, "label": label, "pid": pid, "at": now, **describe_wait_status(status)}
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        lock_path = target.parent / f".{target.name}.lock"
        with open(lock_path, "a+") as lock_fd:
            fcntl.flock(lock_fd.fileno(), fcntl.LOCK_EX)
            try:
                data: Dict[str, Any] = {}
                if target.exists():
                    try:
                        raw_text = target.read_text(encoding="utf-8")
                        raw = json.loads(raw_text)
                        if isinstance(raw, dict) and isinstance(raw.get("units"), dict):
                            data = raw["units"]
                        else:
                            raise ValueError("unexpected reaped exits shape")
                    except OSError as exc:
                        logger.warning(
                            "fleet close record: cannot read reaped exits store %s (%s); leaving untouched",
                            target, type(exc).__name__,
                        )
                        return
                    except ValueError as exc:
                        backup = target.with_name(f"{target.name}.corrupt.{int(now)}")
                        try:
                            shutil.move(str(target), str(backup))
                        except OSError as move_exc:
                            logger.warning(
                                "fleet close record: corrupt reaped exits store %s (%s) could not be moved aside (%s); leaving untouched",
                                target, type(exc).__name__, type(move_exc).__name__,
                            )
                            return
                        logger.warning(
                            "fleet close record: corrupt reaped exits store %s (%s); moved aside to %s",
                            target, type(exc).__name__, backup.name,
                        )
                        data = {}
                cutoff = now - RETENTION_SECONDS
                pruned = {
                    k: v for k, v in data.items()
                    if isinstance(v, dict) and isinstance(v.get("at"), (int, float)) and v["at"] >= cutoff
                }
                pruned[unit] = entry
                if len(pruned) > REAPED_EXIT_MAX_ENTRIES:
                    keep = sorted(pruned.items(), key=lambda kv: kv[1].get("at", 0.0))[-REAPED_EXIT_MAX_ENTRIES:]
                    pruned = dict(keep)
                atomic_write_json({"version": VERSION, "units": pruned}, str(target))
            finally:
                fcntl.flock(lock_fd.fileno(), fcntl.LOCK_UN)
    except OSError as exc:
        logger.warning("fleet close record: could not record reaped exit for %s (%s)",
                       unit, type(exc).__name__)


def read_reaped_exit(unit: str, *, path: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """Read the last owner-reaped exit recorded for `unit`, or None."""
    if not unit:
        return None
    target = Path(path or default_reaped_exits_path())
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    units = raw.get("units") if isinstance(raw, dict) else None
    entry = units.get(unit) if isinstance(units, dict) else None
    return entry if isinstance(entry, dict) else None


def measure_cause(*, unit: Optional[str], agent_started_at: Optional[float], ended_at: float,
                  alive_at: Optional[float] = None,
                  show: Callable[[str, Iterable[str]], Optional[Dict[str, str]]] = _systemctl_show,
                  clock: Callable[[], float] = time.time,
                  mono: Callable[[], float] = time.monotonic,
                  kills: Callable[[], Optional[Mapping[str, Any]]] = lambda: memory_kills.recent(fresh=True),
                  reaped: Callable[[str], Optional[Mapping[str, Any]]] = read_reaped_exit,
                  ) -> Dict[str, Any]:
    """Why an agent whose mandate is `ended` is gone, measured from the journal and two units.

    `memory-kill`: the journal says the system killed in this agent's own unit for memory, after the
    agent was last seen alive (`alive_at`; B-411). systemd-oomd's kill is asked first. The kernel's
    takes one process, which need not be the agent, so an owner restart outranks it.
    `owner-restart`: the agent owner started after the agent and at most
    OWNER_RESTART_WINDOW_SECONDS before the end. An agent's terminal is held by the owner,
    so an owner that died took the agent with it (measured 2026-12-04: the owner started
    at 02:06:57, the three ends came 4 to 9 s later).
    `scope-exited`: the agent's scope is still loaded and no longer active. Its systemd
    `Result` is carried as it is, because "stopped from outside" and "exited on its own"
    cannot be told apart from the unit alone, and naming one of them would be a guess.
    `owner-reaped`: the agent owner collected the child via `waitpid` and recorded its exit
    code or signal after the agent started (B-347: transient scopes unload immediately on
    self-exit, so the owner's observation is what remains).
    Anything else is `unmeasured`: the cause is never left blank and never guessed.
    """
    kill = memory_kills.cause_of_end((kills() or {}).get(unit) or [], started_at=agent_started_at,
                                     ended_at=ended_at, alive_at=alive_at) if unit else None
    killed = value({"cause": "memory-kill", "by": kill.by, "killed_at": kill.at}) if kill else None
    if killed is not None and kill.by == memory_kills.OOMD:
        return killed
    now, mono_now = clock(), mono()
    owner = show(OWNER_UNIT, ("ExecMainStartTimestampMonotonic",))
    if owner is not None:
        started = _mono_to_wall(owner.get("ExecMainStartTimestampMonotonic", ""),
                                now=now, mono_now=mono_now)
        if (started is not None and agent_started_at is not None and started > agent_started_at
                and 0 <= ended_at - started <= OWNER_RESTART_WINDOW_SECONDS):
            return value({"cause": "owner-restart", "owner_started_at": started})
    if killed is not None:
        return killed
    if unit:
        scope = show(unit, ("LoadState", "ActiveState", "Result"))
        if scope and scope.get("LoadState") == "loaded" and scope.get("ActiveState") in (
                "inactive", "failed"):
            return value({"cause": "scope-exited", "result": scope.get("Result") or None})
        obs = reaped(unit)
        if isinstance(obs, Mapping):
            reaped_at = obs.get("at")
            if (isinstance(reaped_at, (int, float))
                    and not isinstance(reaped_at, bool)
                    and (agent_started_at is None or reaped_at >= agent_started_at)
                    and (alive_at is None or reaped_at >= alive_at - 60.0)
                    and reaped_at <= ended_at + 60.0):
                payload: Dict[str, Any] = {
                    "cause": "owner-reaped",
                    "kind": obs.get("kind"),
                    "description": obs.get("description"),
                    "reaped_at": reaped_at,
                }
                if "code" in obs:
                    payload["code"] = obs["code"]
                if "signal" in obs:
                    payload["signal"] = obs["signal"]
                if "signal_name" in obs:
                    payload["signal_name"] = obs["signal_name"]
                return value(payload)
    return unmeasured("cause-unmeasured")


# -- the builder ------------------------------------------------------------------------


def _read_seats() -> Any:
    try:
        from . import instruct
        return instruct.read_seats(timeout=SOURCE_TIMEOUT_SECONDS)
    except Exception as exc:  # noqa: BLE001 — an unreadable registry is a stated absence
        logger.warning("fleet close record: the bus registry could not be read (%s)",
                       type(exc).__name__)
        return None


def _read_engagements() -> Any:
    try:
        from .engagement import EngagementStore
        return list(EngagementStore().all().values())
    except Exception as exc:  # noqa: BLE001
        logger.warning("fleet close record: the engagement store could not be read (%s)",
                       type(exc).__name__)
        return None


_UNSET: Any = object()


def build(reason: str, *, mandate: Optional[Mapping[str, Any]] = None,
          session_id: Optional[str] = None, done_line: Optional[str] = None,
          unit: Optional[str] = None, seats: Any = _UNSET, engagements: Any = _UNSET,
          cause: Optional[Dict[str, Any]] = None, now: Optional[float] = None,
          alive_at: Optional[float] = None) -> Dict[str, Any]:
    """The closing record for one close. Never raises: a source that fails is `unmeasured`.

    `seats` and `engagements` may be passed in, so a caller closing several agents in one
    round reads each source once. `cause` is measured by the caller for an `ended`
    (it needs the end time); left None for an `ended`, it is measured here.
    """
    now = time.time() if now is None else now
    try:
        if session_id is None and mandate is not None:
            ids = mandate.get("session_ids") or []
            session_id = ids[-1] if ids else None
        if seats is _UNSET:
            seats = _read_seats()
        if engagements is _UNSET:
            engagements = _read_engagements() if mandate is not None else None
        requests = _requests(mandate, engagements)
        record: Dict[str, Any] = {
            "at": now,
            "reason": reason,
            "session_id": session_id,
            "focus": _focus(session_id, seats),
            "report": _report(done_line, requests),
            "requests": requests,
            "open_work": open_work(mandate),
        }
        if cause is not None:
            record["cause"] = cause
        elif reason in ("ended", "gone"):
            # Nobody asked for this close, so its cause has to be measured.
            record["cause"] = measure_cause(
                unit=unit or (mandate or {}).get("unit"),
                agent_started_at=(mandate or {}).get("declared_at"), ended_at=now, alive_at=alive_at)
        return record
    except Exception as exc:  # noqa: BLE001 — the close must go ahead whatever this does
        logger.error("fleet close record: building the record for a %s close failed (%s)",
                     reason, type(exc).__name__)
        return failed_record(reason, "build-failed", now=now, session_id=session_id)


def failed_record(reason: str, why: str, *, now: Optional[float] = None,
                  session_id: Optional[str] = None) -> Dict[str, Any]:
    """A closing record whose every field says why it could not be measured.

    Stored where a builder broke, so the close still has a record and still reaches the list:
    an end with no record is skipped by the list, and a cut close would then vanish.
    """
    gap = unmeasured(why)
    record = {"at": time.time() if now is None else now, "reason": reason, "session_id": session_id,
              "focus": gap, "report": gap, "requests": gap, "open_work": gap}
    if reason in ("ended", "gone"):
        record["cause"] = gap
    return record


def for_mandate(reason: str, mandate_id: Optional[str], *, session_id: Optional[str] = None,
                done_line: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """The record for a mandate known by id: reads the full record, then builds. Never raises."""
    if not mandate_id:
        return failed_record(reason, "no-mandate-id", session_id=session_id)
    try:
        from .mandate import MandateStore
        mandate = MandateStore().get(mandate_id)
    except Exception as exc:  # noqa: BLE001
        logger.warning("fleet close record: mandate %s could not be read (%s)", mandate_id,
                       type(exc).__name__)
        # A read failure is not "no mandate": say which it was.
        return failed_record(reason, "mandate-unreadable", session_id=session_id)
    return build(reason, mandate=mandate, session_id=session_id, done_line=done_line)


def flagged(record: Mapping[str, Any], *, had_mandate: bool = True) -> List[str]:
    """Why a close needs the owner's attention. Empty when it does not.

    `unanswered`: a request it held is still waiting. `cut`: the reason says the work was
    cut rather than finished, or the agent had no mandate at all.
    """
    why: List[str] = []
    requests = record.get("requests") or {}
    held = requests.get("value") or {}
    # `unanswered` is newer than `waiting`; a record written before it carries only `waiting`.
    if held.get("unanswered", held.get("waiting")):
        why.append("unanswered")
    if record.get("reason") in CUT_REASONS or not had_mandate:
        why.append("cut")
    # fleet-close-record: unticked tasks at the close, whatever the reason. A non-dict, an
    # `unmeasured` answer or a non-number never flags.
    opened = record.get("open_work")
    opened_value = opened.get("value") if isinstance(opened, dict) else None
    unticked = opened_value.get("unticked") if isinstance(opened_value, dict) else None
    if isinstance(unticked, (int, float)) and not isinstance(unticked, bool) and unticked > 0:
        why.append("open-work")
    return why


# -- the store for closes that have no mandate, and for dismissals ----------------------


def default_store_path() -> str:
    """Per-user STATE directory, beside the mandate store — machine-local, never a repo."""
    base = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
    return os.path.join(base, "set-core", "fleet-closes.json")


class CloseStoreUnreadable(RuntimeError):
    """The store exists and could not be parsed."""


class CloseStore:
    """Closing records of agents with no mandate, and the set of dismissed close ids.

    A mandate's closing record lives in the mandate; this file holds what has no mandate
    to live in. Dismissals of both kinds live here, server-side, so every screen sees them.
    """

    def __init__(self, path: Optional[str] = None, *, clock: Callable[[], float] = time.time) -> None:
        self.path = path or default_store_path()
        self._clock = clock

    def _load(self) -> Dict[str, Any]:
        try:
            with open(self.path, encoding="utf-8") as fh:
                import json
                raw = json.load(fh)
        except FileNotFoundError:
            return {"version": VERSION, "closes": {}, "dismissed": {}}
        except (OSError, ValueError) as exc:
            raise CloseStoreUnreadable(str(exc)) from exc
        if not isinstance(raw, dict):
            raise CloseStoreUnreadable("not an object")
        closes = raw.get("closes") if isinstance(raw.get("closes"), dict) else {}
        dismissed = raw.get("dismissed") if isinstance(raw.get("dismissed"), dict) else {}
        return {"version": VERSION, "closes": closes, "dismissed": dismissed}

    @contextlib.contextmanager
    def _mutate(self) -> Iterator[Dict[str, Any]]:
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(self.path + ".lock", "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            try:
                try:
                    doc = self._load()
                except CloseStoreUnreadable:
                    aside = f"{self.path}.unreadable-{int(self._clock())}"
                    with contextlib.suppress(OSError):
                        os.replace(self.path, aside)
                    logger.warning("fleet close record: unreadable store moved aside to %s", aside)
                    doc = {"version": VERSION, "closes": {}, "dismissed": {}}
                yield doc
                now = self._clock()
                pruned = [k for k, r in doc["closes"].items()
                          if now - float(r.get("at") or now) > RETENTION_SECONDS]
                for k in pruned:
                    del doc["closes"][k]
                    doc["dismissed"].pop(k, None)
                for k in [k for k, at in doc["dismissed"].items()
                          if now - float(at or now) > RETENTION_SECONDS]:
                    del doc["dismissed"][k]
                if pruned:
                    logger.info("fleet close record: pruned %d close(s) past retention", len(pruned))
                atomic_write_json(doc, self.path)
            finally:
                fcntl.flock(lock, fcntl.LOCK_UN)

    def add(self, *, label: Optional[str], project: Optional[str], cwd: Optional[str],
            record: Dict[str, Any]) -> str:
        close_id = "c-" + secrets.token_hex(6)
        with self._mutate() as doc:
            doc["closes"][close_id] = {"id": close_id, "label": label, "project": project,
                                       "cwd": cwd, **record}
        logger.info("fleet close record: %s recorded (reason=%s, no mandate)", close_id,
                    record.get("reason"))
        return close_id

    def closes(self) -> Dict[str, Dict[str, Any]]:
        return dict(self._load()["closes"])

    def dismissed(self) -> Dict[str, float]:
        return dict(self._load()["dismissed"])

    def dismiss(self, ids: Iterable[str]) -> int:
        ids = list(dict.fromkeys(str(i) for i in ids if i))
        if not ids:
            return 0
        with self._mutate() as doc:
            now = self._clock()
            fresh = [i for i in ids if i not in doc["dismissed"]]
            for i in fresh:
                doc["dismissed"][i] = now
        logger.info("fleet close record: %d close(s) dismissed", len(fresh))
        return len(fresh)


# -- agents with no mandate that disappear ----------------------------------------------


class GoneWatch:
    """Notices a fleet-started agent with no mandate leaving the listing.

    Measured 2026-12-04: 13 of the 20 agents killed by an owner restart had no mandate, and
    their only trace was a roster that was emptied hours later. This keeps, in memory, the
    session-carrying rows that have a terminal label and no mandate. When one is missing from
    a listing, its scope is MEASURED: absence from one listing is a gap, not a zero (the rule
    `MandateStore.end_missing` already follows). Only a scope measured gone yields a close; a
    live or unmeasurable one is carried to the next round, for at most `patience` seconds.

    In memory only: a dashboard restart forgets what it had seen, so an agent that vanished
    while the dashboard was down is not recorded. That is a stated limit, not a silent one.
    """

    def __init__(self, *, patience: float = 600.0) -> None:
        self.patience = patience
        self._seen: Dict[str, Dict[str, Any]] = {}
        #: label -> (reason, at): a close the caller made on purpose, so its disappearance is
        #: recorded under that reason rather than as `gone`.
        self._expected: Dict[str, tuple] = {}

    def expect(self, label: Optional[str], reason: str, *, now: Optional[float] = None) -> None:
        if label:
            self._expected[label] = (reason, time.time() if now is None else now)

    def requeue(self, info: Dict[str, Any]) -> None:
        """Hand back a close whose record could not be written; the next round returns it again.

        The scope is already measured gone, so the next `observe` measures it gone again and
        returns it — with the reason it had. Without this, a failed write lost the close for good.
        """
        sid = info.get("session_id")
        if not sid:
            return
        self._seen[str(sid)] = {k: v for k, v in info.items() if k != "reason"}
        if info.get("reason") and info["reason"] != "gone":
            self._expected[info["label"]] = (info["reason"], time.time())

    def observe(self, rows: Iterable[Mapping[str, Any]], *,
                unit_alive: Callable[[str], Optional[bool]],
                unit_of: Callable[[str], str],
                now: Optional[float] = None) -> List[Dict[str, Any]]:
        """Returns `[{session_id, label, project, cwd, reason, last_seen}]` measured gone."""
        now = time.time() if now is None else now
        current: Dict[str, Dict[str, Any]] = {}
        for row in rows:
            sid, label = row.get("session_id"), row.get("terminal_label")
            if not sid or not label or row.get("mandate"):
                continue
            # `first_seen` stands in for the agent's start when its cause is measured: an agent
            # the owner took down was seen before the owner restarted. It is LATER than the real
            # start, so it can only miss an owner restart, never invent one.
            before = self._seen.get(str(sid)) or {}
            first = before.get("first_seen", now)
            current[str(sid)] = {"session_id": str(sid), "label": label,
                                 "project": row.get("project"), "cwd": row.get("cwd"),
                                 # A rename changes the label and never the unit.
                                 "unit": row.get("unit") or unit_of(label),
                                 "first_seen": first,
                                 # Two listings can finish in the other order than they began.
                                 "last_seen": max(now, before.get("last_seen", now))}
        gone: List[Dict[str, Any]] = []
        carried: Dict[str, Dict[str, Any]] = {}
        for sid, info in self._seen.items():
            if sid in current:
                continue
            try:
                live = unit_alive(info["unit"])
            except Exception as exc:  # noqa: BLE001 — unmeasured, never gone
                logger.warning("fleet close record: scope of %s unmeasurable (%s)",
                               info["label"], type(exc).__name__)
                live = None
            if live is False:
                reason, at = self._expected.pop(info["label"], ("gone", None))
                gone.append({**info, "reason": reason})
            elif now - float(info["last_seen"]) <= self.patience:
                carried[sid] = info
            else:
                logger.info("fleet close record: %s left the listing %.0f s ago and its scope "
                            "is still %s; no longer watched", info["label"],
                            now - float(info["last_seen"]), "alive" if live else "unmeasured")
        self._seen = {**carried, **current}
        for label in [k for k, (_, at) in self._expected.items() if now - at > self.patience]:
            del self._expected[label]
        return gone
