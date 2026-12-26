"""The thread ledger as one reader — the CLI's list/status/drop/later and
``GET /api/fleet/threads`` (change thread-ledger-collect, task 4.1).

One implementation of "what the ledger says for a reader": which projects the scan
would still read (archived, ``threads.skip``-matched and unregistered ones are
hidden, their records kept), which ledger files could not be read, how a file
pointer is resolved to an absolute path, and what ``drop`` and ``later`` do to a
record. ``cli.py`` calls into here and ``api/fleet_threads.py`` reads the same
functions, so the terminal and the fleet screen cannot disagree about the open
count.

The LOGGING RULE of ``cli.py`` holds here too: log lines carry ids, counts,
source names and outcome words only — never a title, a pointer, or a project's
path. The summary dict itself carries titles and pointers (the owner's own
screen, served from the owner-only ledger), the log never does.
"""

from __future__ import annotations

import datetime as _dt
import fnmatch
import json
import logging
import math
import os
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from .. import glm_read
from . import ledger as th
from . import transcripts

logger = logging.getLogger(__name__)

KEY_SKIP = "threads.skip"

#: The scan is hourly; past this a project's last scan reads as unmeasured (the
#: spec's three hours — the same "a gap is not a zero" rule the watchdog's STALE
#: badge encodes, applied to the thread count).
STALE_S = 3 * 3600


def _text(value: Any) -> str:
    return str(value).strip() if value is not None else ""


def _patterns(get: Callable[..., Any], key: str) -> List[str]:
    raw = get(key)
    if raw is None:
        return []
    if isinstance(raw, (list, tuple)):
        items = [str(x) for x in raw]
    else:
        text = str(raw).strip()
        if text.startswith("["):
            # `set-config` stores what was typed: a list arrives as the TEXT of a JSON
            # list. Split on commas it became one bracketed entry that matches nothing,
            # so a skip list silently skipped no project.
            try:
                parsed = json.loads(text)
                if not isinstance(parsed, list):
                    raise ValueError("not a list")
                items = [str(x) for x in parsed]
            except ValueError:
                logger.warning("threads: %s is not a readable list; every project is "
                               "treated as matched until it is", key)
                return ["*"]
        else:
            items = text.split(",")
    return [x.strip() for x in items if x.strip()]


def skipped(name: str, get: Callable[..., Any]) -> bool:
    return any(fnmatch.fnmatchcase(name, pattern)
               for pattern in _patterns(get, KEY_SKIP))


# --------------------------------------------------------------------------- #
# the ledger files a reader may show
# --------------------------------------------------------------------------- #

def _ledger_files(directory: Path) -> List[Path]:
    """The ledger files of the state directory, listed with ``os.scandir`` so an
    OSError propagates (``Path.glob`` swallows it): a state directory that exists
    but cannot be listed is an ERROR, never "no scan has run yet". A directory that
    does not exist yet is the honest "nothing scanned" case and reads as empty."""
    try:
        entries = list(os.scandir(directory))
    except FileNotFoundError:
        return []
    return sorted(directory / entry.name for entry in entries
                  if entry.name.endswith(".json")
                  and entry.name != transcripts.FACTS_NAME
                  # the finder's cursor is JSON but no ledger (finder.CURSOR_NAME,
                  # spelled here to keep view free of an import cycle)
                  and entry.name != "find-cursor.json")


def _quarantined_ledger_count(directory: Path,
                              index: Optional[Dict[str, Tuple[str, Path]]]) -> int:
    """Ledger files the scan moved aside (``<pkey>.unreadable-<ts>``): the project
    they belong to is missing from every list until the next scan re-creates its
    file, so the reader is told the COUNT instead of a silent absence. Like
    ``_ledger_files``, an OSError other than a missing directory propagates — an
    unlistable state directory is an error, never "nothing was quarantined"."""
    try:
        entries = list(os.scandir(directory))
    except FileNotFoundError:
        return 0
    count = 0
    for entry in entries:
        if ".unreadable-" not in entry.name:
            continue
        pkey = entry.name.split(".unreadable-", 1)[0]
        if index is not None and pkey not in index:
            continue        # the project is hidden; its quarantined file is too
        if (directory / f"{pkey}.json").exists():
            # A later scan re-created the ledger: the project is listed again, so the
            # file moved aside is history. Counting it for ever kept the mark lit and
            # said "missing from this list" about a project that was on it.
            continue
        count += 1
    return count


def _denied_sets(w: Any) -> Tuple[set[str], set[str]]:
    """Path-wide `(denied_names, denied_paths)` from the registry for this session (B-351)."""
    try:
        entries = list(w.projects() or [])
    except Exception:                               # noqa: BLE001
        entries = []
    return glm_read.denied_registry_sets(entries, get=w.get)


def _project_paths(w: Any) -> Dict[str, Path]:
    paths: Dict[str, Path] = {}
    try:
        entries = list(w.projects() or [])
        denied_names, denied_paths = glm_read.denied_registry_sets(entries, get=w.get)
        for entry in entries:
            name = _text(entry.get("name"))
            path_text = _text(entry.get("path"))
            if name and path_text:
                if glm_read.is_denied(name, path_text, denied_names=denied_names,
                                      denied_paths=denied_paths, get=w.get):
                    continue
                try:
                    paths.setdefault(name, Path(path_text).resolve())
                except OSError:
                    continue
    except Exception:                               # noqa: BLE001 — listing needs no registry
        pass
    return paths


def _registry_index(w: Any) -> Optional[Dict[str, Tuple[str, Path]]]:
    """The projects the scan would read: project key → (current registry name, resolved
    path). A ledger's own key is its file stem, so a file pointer is resolved through
    the entry whose PATH gives that key — a renamed project keeps working, and a reused
    name cannot point at the wrong tree. None when the registry itself cannot be read:
    then nothing is hidden and pointers fall back to the stored name."""
    try:
        entries = list(w.projects() or [])
    except Exception:                               # noqa: BLE001 — the registry is not the ledger's problem here
        return None
    denied_names, denied_paths = glm_read.denied_registry_sets(entries, get=w.get)
    index: Dict[str, Tuple[str, Path]] = {}
    for entry in entries:
        name = _text(entry.get("name"))
        path_text = _text(entry.get("path"))
        if (not name or not path_text or entry.get("archived") or skipped(name, w.get)
                or glm_read.is_denied(name, path_text, denied_names=denied_names,
                                      denied_paths=denied_paths, get=w.get)):
            continue
        try:
            resolved = Path(path_text).resolve()
        except OSError:
            continue
        index.setdefault(th.project_key(resolved), (name, resolved))
    return index


def _load_for_display(file: Path) -> Optional[Dict[str, Any]]:
    """A ledger file for listing: an unreadable one is skipped (one warning, class name
    only) rather than shown as empty or crashing the listing."""
    try:
        return th.load_ledger_file(file)
    except th.LedgerUnreadable:
        logger.warning("threads: an unreadable ledger file was not listed (LedgerUnreadable)")
        return None


def _display_pointer(record: Dict[str, Any], base: Optional[Path],
                     fallback: Dict[str, Path]) -> str:
    pointer = str(record.get("pointer") or "")
    if record.get("pointer_kind") == "file":
        if base is None:
            base = fallback.get(str(record.get("project") or ""))
        if base is not None:
            return str(base / pointer)
    return pointer


def _source_rank(source: str) -> Tuple[int, str]:
    """The declared source order (``ledger.SOURCES_ALL``); an unknown source sorts
    after the known ones, by name, rather than being dropped."""
    try:
        return (th.SOURCES_ALL.index(source), "")
    except ValueError:
        return (len(th.SOURCES_ALL), source)


# --------------------------------------------------------------------------- #
# summary — what the fleet header reads
# --------------------------------------------------------------------------- #

def _first_seen(record: Dict[str, Any], now: float) -> float:
    """A candidate's ``first_seen`` as a finite number, else ``now``. One candidate
    with a damaged time must not turn the whole summary into an error that hides
    every open thread."""
    value = record.get("first_seen")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return now
    return float(value) if math.isfinite(value) else now


def _candidate_asks(record: Dict[str, Any]) -> Dict[str, Any]:
    """The who-said-it and what-is-it-about fields of a candidate, copied from the
    ledger under the names the ledger and ``set-threads list --candidates --json``
    use. A record from before these fields existed reads as said by ``unknown``, no
    time, no links, and a links state ``not-searched`` with the reason
    ``never-searched`` — never as "searched, no links". At most three links, each a
    dict of ``project``, ``kind``, ``path`` and ``heading`` (text only)."""
    said_by = record.get("said_by")
    said_at = record.get("said_at")
    about = record.get("about_project")
    links: List[Dict[str, str]] = []
    raw = record.get("links")
    if isinstance(raw, list):
        for link in raw:
            if isinstance(link, dict):
                links.append({k: str(link.get(k) or "")
                              for k in ("project", "kind", "path", "heading")})
            if len(links) >= 3:
                break
    state = record.get("links_state")
    reason = record.get("links_reason")
    if state == "searched":
        reason = None
    elif state == "not-searched":
        # links left by an earlier run would read as "found and not searched" at once
        reason, links = (reason if isinstance(reason, str) and reason else "unknown"), []
    else:
        state, reason, links = "not-searched", "never-searched", []
    return {
        "said_by": said_by if isinstance(said_by, str) and said_by else "unknown",
        "said_at": said_at if isinstance(said_at, str) and said_at else None,
        "about_project": about if isinstance(about, str) and about else None,
        "links": links,
        "links_state": state,
        "links_reason": reason,
    }


def summary(w: Any) -> Dict[str, Any]:
    """The open threads, grouped by project then source, oldest first, with the
    read state of every source and the age of each project's own last scan.
    ``stale`` follows the OLDEST shown project, not the newest scan: a project
    whose scan keeps being skipped keeps its old counts, and that must read as
    unmeasured, never as calm. Raises OSError when the state directory cannot be
    listed — that is an error, never "no scan yet".

    Candidates (state ``candidate``, the finder's unjudged findings) are carried
    per project under ``candidates``, oldest first, with ``total_candidates`` at
    the top level — APART from the open list: they never reach ``threads``,
    ``counts`` or ``total_open``, and a project with candidates and no open
    thread still appears (with an empty ``threads`` list) so its candidates can
    be shown. Nothing is logged here; the summary dict itself carries the titles
    and quotes (the owner's own screen, served from the owner-only ledger)."""
    directory = w.state_dir or th.state_dir()
    files = _ledger_files(directory)
    now = w.now()
    index = _registry_index(w)
    fallback = _project_paths(w) if index is None else {n: p for n, p in index.values()}
    unreadable_ledgers = _quarantined_ledger_count(directory, index)
    projects: List[Dict[str, Any]] = []
    scanned: List[bool] = []        # the stale mark of every project a scan has reached
    unreadable_sources: List[Dict[str, str]] = []
    last_scan: Optional[float] = None
    for file in files:
        if index is not None and file.stem not in index:
            continue        # archived, skip-matched or no longer registered: hidden,
                             # and its records are left exactly as they are
        ledger = _load_for_display(file)
        if ledger is None:
            unreadable_ledgers += 1
            continue
        name, base = index.get(file.stem, (None, None)) if index is not None else (None, None)
        if name is None:
            name = str(ledger.get("project") or file.stem)
        last = ledger.get("last_scan")
        p_last = float(last) if isinstance(last, (int, float)) else None
        if p_last is not None and not (math.isfinite(p_last) and p_last <= now + 60):
            p_last = None       # NaN or a time in the future is not a measurement: unmeasured, so stale
        if p_last is not None and (last_scan is None or p_last > last_scan):
            last_scan = p_last
        counts: Dict[str, int] = {}
        rows: List[Dict[str, Any]] = []
        found: List[Tuple[float, Dict[str, Any]]] = []
        for record in (ledger.get("threads") or {}).values():
            if record.get("state") == "candidate":
                # The finder's unjudged findings: shown apart, never on the open
                # list, never in a count the fleet header reads. Titles and quotes
                # are model-written text; they go into the dict only — never a log.
                first = _first_seen(record, now)
                trace_result = record.get("trace_result")
                found.append((first, {
                    "id": str(record.get("id")),
                    "age_days": max(0, int((now - first) // 86400)),
                    "title": str(record.get("title") or ""),
                    "state_word": str(record.get("state_word") or ""),
                    "quote": str(record.get("quote") or ""),
                    "trace_result": trace_result if isinstance(trace_result, str)
                    and trace_result else "not-checked",
                    "trace_observation": str(record.get("trace_observation") or ""),
                    "model": str(record.get("model") or ""),
                    **_candidate_asks(record),
                }))
                continue
            if not th.open_for_display(record, now):
                continue
            source = str(record.get("source"))
            counts[source] = counts.get(source, 0) + 1
            first = float(record.get("first_seen") or now)
            rows.append({
                "id": str(record.get("id")),
                "project": str(record.get("project") or name),
                "source": source,
                "title": str(record.get("title") or ""),
                "age_days": max(0, int((now - first) // 86400)),
                "state": str(record.get("state") or "open"),
                "first_seen": first,
                "pointer": str(record.get("pointer") or ""),
                "pointer_kind": str(record.get("pointer_kind") or ""),
                "pointer_abs": _display_pointer(record, base, fallback),
            })
        for source in th.SOURCES_ALL:
            state = (ledger.get("sources") or {}).get(source, {}).get("state")
            if isinstance(state, str) and state.startswith(th.UNREADABLE_PREFIX):
                unreadable_sources.append({"project": name, "source": source, "reason": state})
        rows.sort(key=lambda r: (r["project"], _source_rank(r["source"]), r["first_seen"]))
        found.sort(key=lambda pair: pair[0])
        # A ledger the finder created before any scan reached the project: no scan
        # time, no source state, candidates only. Its own mark stays (it was never
        # scanned), but it must not turn the HEADER stale — candidates never reach
        # what the header reads.
        if not (last is None and not ledger.get("sources") and found and not rows):
            scanned.append(p_last is None or now - p_last > STALE_S)
        projects.append({
            "project": name,
            "root": None if base is None else str(base),
            "last_scan": p_last,
            "stale": p_last is None or now - p_last > STALE_S,
            "counts": counts,
            "threads": rows,
            "candidates": [row for _first, row in found],
        })
    return {
        "schema": "set-threads/1",
        "last_scan": last_scan,
        "scan_age_s": None if last_scan is None else round(now - last_scan, 1),
        "stale": (not projects) or last_scan is None or any(scanned),
        "total_open": sum(len(p["threads"]) for p in projects),
        "total_candidates": sum(len(p["candidates"]) for p in projects),
        "unreadable_ledgers": unreadable_ledgers,
        "unreadable_sources": unreadable_sources,
        "projects": projects,
    }


# --------------------------------------------------------------------------- #
# drop, later — one mutation of a record, under the scan lock
# --------------------------------------------------------------------------- #

def _under_lock(w: Any, mutate: Callable[[], Dict[str, Any]]) -> Dict[str, Any]:
    directory = w.state_dir or th.state_dir()
    try:
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        lock = th.ScanLock(directory)
    except OSError as exc:
        logger.error("threads: the scan lock cannot be opened (%s)", type(exc).__name__)
        return {"ok": False, "reason": "lock"}
    with lock as mine:
        if not mine:
            return {"ok": False, "reason": "scan-running"}
        try:
            return mutate()
        except OSError as exc:
            # A ledger that cannot be WRITTEN (full disk, unwritable directory)
            # is a refusal with a reason, never a bare 500 from the web layer.
            logger.error("threads: the ledger could not be written (%s)", type(exc).__name__)
            return {"ok": False, "reason": "state-dir"}


def _apply_drop(record: Dict[str, Any], reason: str, now: float) -> None:
    """The one record mutation behind every drop — the CLI's single id and bulk
    forms and the fleet screen's button all write the same shape."""
    record["state"] = "closed"
    record["closed"] = {"kind": "dropped", "at": now, "reason": reason}
    record.pop("later_until", None)


def _drop_by_id(w: Any, thread_id: str, reason: str, now: float) -> Dict[str, Any]:
    directory = w.state_dir or th.state_dir()
    try:
        files = _ledger_files(directory)
    except OSError:
        return {"ok": False, "reason": "state-dir"}
    saw_unreadable = False
    for file in files:
        try:
            ledger = th.load_ledger_file(file)
        except th.LedgerUnreadable:
            # One unreadable file must not block a thread in a healthy ledger:
            # keep searching, and refuse on it only when the id is nowhere.
            saw_unreadable = True
            continue
        record = (ledger.get("threads") or {}).get(thread_id)
        if record is None:
            continue
        closed = record.get("closed") if record.get("state") == "closed" else None
        if isinstance(closed, dict) and closed.get("kind") == "dropped":
            # The owner's earlier drop stands: its reason and time are kept.
            return {"ok": True, "result": "already-dropped",
                    "kept_reason": str(closed.get("reason") or "")}
        _apply_drop(record, reason, now)
        th.save_ledger(directory, file.stem, ledger)
        return {"ok": True, "result": "dropped"}
    if saw_unreadable:
        return {"ok": False, "reason": "unreadable-ledger"}
    return {"ok": False, "reason": "no-such-thread"}


def _later_by_id(w: Any, thread_id: str, until: str, now: float) -> Dict[str, Any]:
    directory = w.state_dir or th.state_dir()
    try:
        files = _ledger_files(directory)
    except OSError:
        return {"ok": False, "reason": "state-dir"}
    saw_unreadable = False
    for file in files:
        try:
            ledger = th.load_ledger_file(file)
        except th.LedgerUnreadable:
            saw_unreadable = True
            continue
        record = (ledger.get("threads") or {}).get(thread_id)
        if record is None:
            continue
        if record.get("state") == "closed":
            return {"ok": False, "reason": "closed"}
        if record.get("state") == "candidate":
            # A candidate is not judged yet: `later` would put an unjudged finding on
            # the open list's header side; only `drop` (or a trace check) settles one.
            return {"ok": False, "reason": "candidate"}
        record["state"] = "later"
        record["later_until"] = until
        record.pop("closed", None)
        th.save_ledger(directory, file.stem, ledger)
        return {"ok": True, "result": "later", "until": until}
    if saw_unreadable:
        return {"ok": False, "reason": "unreadable-ledger"}
    return {"ok": False, "reason": "no-such-thread"}


def drop(thread_id: str, reason: str, w: Any, now: Optional[float] = None) -> Dict[str, Any]:
    """Close one thread by id with the owner's reason, under the scan lock.
    ``{ok: true, result: dropped|already-dropped}`` or
    ``{ok: false, reason: empty-reason|no-such-thread|unreadable-ledger|
     state-dir|lock|scan-running}``."""
    reason = _text(reason)
    if not reason:
        return {"ok": False, "reason": "empty-reason"}
    now = w.now() if now is None else now
    return _under_lock(w, lambda: _drop_by_id(w, thread_id, reason, now))


def later(thread_id: str, until: str, w: Any, now: Optional[float] = None) -> Dict[str, Any]:
    """Postpone one thread by id until a date, under the scan lock. Exactly
    ``YYYY-MM-DD`` on the wire, normalised on storage — the raw text is what the
    string date compare in ``open_for_display`` reads later, so a compact or week
    form must not reach the ledger. Same failure reasons as :func:`drop`, plus
    ``bad-date``, ``closed`` and ``candidate`` (a candidate can only be dropped)."""
    try:
        until_iso = _dt.datetime.strptime(_text(until), "%Y-%m-%d").date().isoformat()
    except (TypeError, ValueError):
        return {"ok": False, "reason": "bad-date"}
    now = w.now() if now is None else now
    return _under_lock(w, lambda: _later_by_id(w, thread_id, until_iso, now))
