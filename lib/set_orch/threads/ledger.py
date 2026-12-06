"""The thread ledger: one record per unfinished thread, one file per project.

OpenSpec change: thread-ledger-collect. The ledger lives under the user's local state
directory (``…/set-core/threads/<project-key>.json``), outside every repository, owner
only (0600, written atomically under a scan lock) — the same placement decision the
progress feed made, for the same reason: a project's tree must never carry a file that
names a client's words.

A thread's identity is ``sha1("source:project-key:source-key")`` cut to 12 hex, so the
same finding on a later scan is the same thread and an owner's ``drop`` survives. A
thread leaves the open list only with evidence (``closed``, kind ``by-trace``) or by
the owner's ``drop`` (kind ``dropped``, with a reason); no command deletes one.

Unknown extra fields on a record or on the file survive a load/save round trip — later
changes of this capability add fields and must not reshape what is already stored.

Log lines from this module carry ids and counts only, never a title or a pointer.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import logging
import os
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

logger = logging.getLogger(__name__)

ENV_STATE_DIR = "SET_THREADS_DIR"

#: The read states a source can report. An ``unreadable`` reason comes from the fixed
#: set (missing, not-a-repository, git-failed, shape-not-recognised, timeout).
READ = "read"
OFF = "off"
UNREADABLE_PREFIX = "unreadable:"

SOURCES_ALL = ("change", "handoff", "close", "mandate", "request", "session")


def state_dir() -> Path:
    """The threads state directory: XDG state, ``set-core/threads``; env-overridable."""
    override = os.environ.get(ENV_STATE_DIR)
    if override:
        return Path(override)
    xdg = os.environ.get("XDG_STATE_HOME")
    base = Path(xdg) if xdg else Path.home() / ".local" / "state"
    return base / "set-core" / "threads"


def project_key(path: Path) -> str:
    """SHA-256 of the resolved path, 16 hex — the file name never holds a project name."""
    return hashlib.sha256(str(path).encode("utf-8")).hexdigest()[:16]


def thread_id(source: str, pkey: str, source_key: str) -> str:
    """SHA-1 of ``source:project-key:source-key``, first 12 hex — the stable identity."""
    return hashlib.sha1(f"{source}:{pkey}:{source_key}".encode("utf-8")).hexdigest()[:12]


def ledger_path(directory: Path, pkey: str) -> Path:
    return directory / f"{pkey}.json"


def _empty() -> Dict[str, Any]:
    return {"project": None, "last_scan": None, "sources": {}, "threads": {}}


class LedgerUnreadable(Exception):
    """A ledger file that exists but cannot be read, parsed or shaped. Reading it as
    empty would drop every ``dropped`` thread at the next save — the caller must skip
    the project (and rename the file aside), or refuse to write, instead. ``kind``
    says which half: ``"os"`` — the file could not be READ (a transient error; the
    file is left in place and the project merely skipped), or ``"shape"`` — the file
    was read but not understood (parse or shape error; moving it aside is right, or
    the next scan re-reads the same broken bytes forever)."""

    def __init__(self, name: str, kind: str = "shape"):
        super().__init__(name)
        self.kind = kind


def load_ledger_file(path: Path) -> Dict[str, Any]:
    """One project's ledger. A MISSING file reads as empty (nothing scanned yet);
    a file that exists but cannot be read, decoded or shaped raises
    :class:`LedgerUnreadable` — an unreadable ledger must never be merged into and
    overwritten. Non-dict entries inside ``threads`` or ``sources`` count as a bad
    shape, so they are never silently dropped. Creates nothing."""
    try:
        raw = path.read_text(encoding="utf-8")
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError("not a dict")
        threads = data.get("threads")
        sources = data.get("sources")
        if not isinstance(threads, dict) or not isinstance(sources, dict):
            raise ValueError("threads or sources is not a dict")
        if any(not isinstance(v, dict) for v in threads.values()) \
                or any(not isinstance(v, dict) for v in sources.values()):
            raise ValueError("an entry is not a dict")
    except FileNotFoundError:
        return _empty()
    except OSError as exc:
        logger.warning("threads: a ledger file cannot be read (%s)", type(exc).__name__)
        raise LedgerUnreadable(path.name, "os") from exc
    except (ValueError, TypeError, RecursionError) as exc:
        logger.warning("threads: a ledger file cannot be parsed (%s)", type(exc).__name__)
        raise LedgerUnreadable(path.name, "shape") from exc
    out: Dict[str, Any] = dict(data)              # unknown top-level fields survive
    out.setdefault("project", None)
    out.setdefault("last_scan", None)
    out["threads"] = dict(threads)
    out["sources"] = dict(sources)
    return out


def load_ledger(directory: Path, pkey: str) -> Dict[str, Any]:
    return load_ledger_file(ledger_path(directory, pkey))


def save_ledger(directory: Path, pkey: str, ledger: Dict[str, Any]) -> None:
    """Atomic, owner-only: 0700 directory, 0600 file, tmp file + fsync + rename."""
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        os.chmod(directory, 0o700)
    except OSError:
        pass
    tmp = directory / f"{pkey}.json.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(json.dumps(ledger, indent=1, sort_keys=True) + "\n")
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, directory / f"{pkey}.json")
    os.chmod(directory / f"{pkey}.json", 0o600)


class ScanLock:
    """Non-blocking flock on ``<state>/lock``; two scans never overlap. The file is
    opened in the constructor, so an OSError while opening is the caller's to catch."""

    def __init__(self, directory: Path):
        self.path = directory / "lock"
        self.fd: Optional[int] = os.open(self.path, os.O_CREAT | os.O_RDWR, 0o600)

    def __enter__(self) -> bool:
        try:
            fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            os.close(self.fd)
            self.fd = None
            return False
        return True

    def __exit__(self, *exc: Any) -> None:
        if self.fd is not None:
            fcntl.flock(self.fd, fcntl.LOCK_UN)
            os.close(self.fd)
            self.fd = None


def open_for_display(record: Dict[str, Any], now: float) -> bool:
    """Whether a thread belongs on the open list: ``open``, or ``later`` whose date has
    passed (a postponed thread whose date is gone is open work again)."""
    state = record.get("state")
    if state == "open":
        return True
    if state == "later":
        until = record.get("later_until")
        if not until:
            return True
        today = time.strftime("%Y-%m-%d", time.localtime(now))
        return str(until) < today
    return False


def _new_record(tid: str, source: str, finding: Any, project: str, now: float) -> Dict[str, Any]:
    return {
        "id": tid,
        "project": project,
        "title": finding.title,
        "source": source,
        "source_key": finding.source_key,
        "pointer": finding.pointer,
        "pointer_kind": finding.pointer_kind,
        "state": "open",
        "first_seen": now,
        "last_seen": now,
        "later_until": None,
        "closed": None,
    }


def merge_source(ledger: Dict[str, Any], source: str, findings: Iterable[Any],
                 evidence: Dict[str, str], pkey: str, project: str, now: float) -> Dict[str, int]:
    """Merge one READ source's scan into the ledger.

    Found again → ``last_seen`` and ``project`` (the current registry name) update and
    the title/pointer refresh; a thread closed ``by-trace`` reopens; a ``later`` thread
    past its date reopens. A thread of this source that was NOT found and is open or
    later closes ``by-trace`` ONLY when the source supplied an evidence line for its
    key — a thread that is neither found nor given evidence is kept exactly as it is
    and counted under ``kept``: a default line would close it on a condition nobody
    observed. A ``dropped`` thread changes nothing but ``last_seen`` — and only when it
    is found again. Returns counts.
    """
    threads: Dict[str, Dict[str, Any]] = ledger.setdefault("threads", {})
    counts = {"found": 0, "new": 0, "closed": 0, "reopened": 0, "kept": 0}
    found_ids = set()
    for finding in findings:
        tid = thread_id(source, pkey, finding.source_key)
        found_ids.add(tid)
        counts["found"] += 1
        rec = threads.get(tid)
        if rec is None:
            threads[tid] = _new_record(tid, source, finding, project, now)
            counts["new"] += 1
            continue
        rec["last_seen"] = now
        rec["project"] = project                  # a renamed project stays reachable
        state = rec.get("state")
        if state == "closed":
            if (rec.get("closed") or {}).get("kind") == "by-trace":
                # The condition holds again: the close is undone, nothing else is.
                rec["state"] = "open"
                rec["closed"] = None
                rec.pop("later_until", None)
                counts["reopened"] += 1
            else:                                   # dropped: only last_seen changed
                logger.debug("threads: %s stays closed (dropped); last_seen updated", tid)
        elif state == "later":
            rec["title"] = finding.title
            rec["pointer"] = finding.pointer
            rec["pointer_kind"] = finding.pointer_kind
            if not open_for_display(rec, now):
                continue
            rec["state"] = "open"                   # its date has passed
            rec.pop("later_until", None)
            counts["reopened"] += 1
        else:
            rec["title"] = finding.title
            rec["pointer"] = finding.pointer
            rec["pointer_kind"] = finding.pointer_kind
    for tid, rec in list(threads.items()):
        if tid in found_ids or rec.get("source") != source:
            continue
        if rec.get("state") in ("open", "later"):
            line = evidence.get(str(rec.get("source_key")))
            if line is None:
                # The source said nothing about this thread: not found, not closed.
                # Staying open is the safe direction — a default evidence line would
                # close it on a condition nobody observed.
                counts["kept"] += 1
                continue
            rec["state"] = "closed"
            rec["closed"] = {"kind": "by-trace", "at": now, "evidence": line}
            rec.pop("later_until", None)
            counts["closed"] += 1
            logger.debug("threads: %s closed by-trace (%s)", tid, line)
    return counts


def open_threads_of(ledger: Dict[str, Any], source: str) -> Dict[str, Dict[str, Any]]:
    """The open-or-later threads of one source — what a source closes on evidence."""
    return {tid: rec for tid, rec in (ledger.get("threads") or {}).items()
            if rec.get("source") == source and rec.get("state") in ("open", "later")}
