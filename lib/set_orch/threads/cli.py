"""`set-threads` — scan, list, status, drop, later, setup.

OpenSpec change: thread-ledger-collect. The scan reads six sources for every
registered project that is not archived and not matched by ``threads.skip``; a path
registered under two names is read once. It only reads: no fetch, no commit, no hook,
no model call, and nothing is written into a project's tree — the ledger lives under
the user's local state directory, one file per project, behind a scan lock.

The LOGGING RULE: log lines and the scan summary carry counts, source names, states,
reason classes and thread ids only — never a title, a pointer, a path inside a project,
or any text read from a project. The ledger file itself holds titles and pointers (the
owner's own data, mode 600); the log never does.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from .. import glm_read, local_config
from ..fleet.close_record import CloseStore, CloseStoreUnreadable
from ..fleet.engagement import EngagementStore, EngagementStoreUnreadable
from ..fleet.mandate import MandateStore, MandateStoreUnreadable
from ..fleet.relay_discord import unit_dir
from ..project_registry import load_projects
from . import evalsample
from . import finder as tfinder
from . import ledger as th
from . import links as tlinks
from . import trace as ttrace
from . import transcripts
from . import view as tview
from .sources import STORE_UNREADABLE, Ctx, unreadable
from .sources import change as src_change
from .sources import close as src_close
from .sources import handoff as src_handoff
from .sources import mandate as src_mandate
from .sources import request as src_request
from .sources import session as src_session

logger = logging.getLogger(__name__)

KEY_SOURCES = "threads.sources"

# The reader side — ledger listing, registry filtering, pointer display and the
# drop/later mutation — lives in view.py, shared with /api/fleet/threads, so the
# terminal and the fleet screen cannot disagree about what is open.
_text = tview._text
skipped = tview.skipped

#: In this module's declared order: the ledger's sources.
SOURCES: Tuple[Tuple[str, Callable[..., Any]], ...] = (
    ("change", src_change.collect),
    ("handoff", src_handoff.collect),
    ("close", src_close.collect),
    ("mandate", src_mandate.collect),
    ("request", src_request.collect),
    ("session", src_session.collect),
)

GIT_TIMEOUT_S = 15
#: The runner's sentinel code for "git could not be started, failed, or timed out".
GIT_UNAVAILABLE = 124

#: Set by git itself when it runs a hook — inherited, they would point every read at
#: the wrong repository.
_GIT_ENV_DROP = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR",
                 "GIT_OBJECT_DIRECTORY", "GIT_NAMESPACE", "GIT_PREFIX")

GitRunner = Callable[[List[str], Path], Tuple[int, str, Optional[str]]]
Getter = Callable[..., Any]

UNIT_NAME = "set-threads"
FIND_UNIT_NAME = "set-threads-find"
CARRIED_ENV = ("SET_CONFIG_DIR", "SET_THREADS_DIR", "XDG_STATE_HOME")


def _run_git(args: List[str], cwd: Path) -> Tuple[int, str, Optional[str]]:
    """(code, stdout, unavailable-reason). The reason is ``timeout`` or ``git-failed``
    — never None together with the sentinel code — so a caller can name which one
    stopped it. ``core.quotepath=off`` and an explicit UTF-8 decode keep non-ASCII
    names intact. ``core.fsmonitor=false`` and ``core.hooksPath=/dev/null`` keep the
    project's own config from executing anything: the scan never runs a project's
    hooks (``GIT_OPTIONAL_LOCKS=0`` does not cover these)."""
    env = {k: v for k, v in os.environ.items() if k not in _GIT_ENV_DROP}
    env["GIT_OPTIONAL_LOCKS"] = "0"
    try:
        proc = subprocess.run(
            ["git", "-c", "core.quotepath=off", "-c", "core.fsmonitor=false",
             "-c", "core.hooksPath=/dev/null", *args],
            cwd=str(cwd), capture_output=True, timeout=GIT_TIMEOUT_S, env=env)
        return proc.returncode, proc.stdout.decode("utf-8", errors="replace"), None
    except subprocess.TimeoutExpired:
        return GIT_UNAVAILABLE, "", "timeout"
    except OSError:
        return GIT_UNAVAILABLE, "", "git-failed"


# --------------------------------------------------------------------------- #
# settings
# --------------------------------------------------------------------------- #

def enabled_sources(get: Getter) -> Optional[Set[str]]:
    """``threads.sources``: when present, only those are read and the others are off."""
    items = tview._patterns(get, KEY_SOURCES)
    if not items:
        return None
    known = {source for source, _fn in SOURCES}
    unknown = set(items) - known
    if unknown:
        logger.warning("threads: %s holds %d unknown source(s); ignored", KEY_SOURCES,
                       len(unknown))
    return (set(items) & known) or None


def _trace_summary(label: str, counts: Dict[str, int]) -> str:
    """One trace-counts line of the scan summary — an empty label is the total."""
    head = f"  trace {label}:" if label else "  trace:"
    return (f"{head} checked {counts.get('checked', 0)}"
            f" · closed {counts.get('closed', 0)} · reopened {counts.get('reopened', 0)}"
            f" · still-open {counts.get('still-open', 0)} · hint {counts.get('hint', 0)}"
            f" · no-trace {counts.get('no-trace', 0)}"
            f" · unreadable {counts.get('unreadable', 0)}")


# --------------------------------------------------------------------------- #
# the world — every outside seam injectable
# --------------------------------------------------------------------------- #

@dataclass
class World:
    get: Getter = local_config.get
    projects: Callable[[], List[dict]] = load_projects
    git: GitRunner = _run_git
    now: Callable[[], float] = time.time
    close_store: Callable[[], Any] = CloseStore
    engagement_store: Callable[[], Any] = EngagementStore
    mandate_store: Callable[[], Any] = MandateStore
    sessions_root: Optional[Path] = None
    state_dir: Optional[Path] = None
    units: Optional[Path] = None
    systemctl: Callable[..., Any] = subprocess.run
    out: Callable[[str], None] = print
    # the finder's seams (change thread-ledger-find): the model reader and the
    # ledger-busy retry sleep — injectable so no test starts a model or waits.
    find_reader: Optional[Callable[[str, str], Any]] = None
    sleep: Callable[[float], None] = time.sleep
    # the link search's seam (thread-ledger-asks): (project root, query, time limit)
    # -> hits; None runs `set-kb search` as a bounded child process
    link_search: Optional[Callable[[Path, str, float], List[Dict[str, Any]]]] = None


def _load_close_data(w: World) -> Any:
    try:
        store = w.close_store()
        return (store.closes(), store.dismissed())
    except CloseStoreUnreadable:
        return STORE_UNREADABLE
    except Exception as exc:                        # noqa: BLE001 — unreadable, not empty
        logger.warning("threads: the close store cannot be read (%s)", type(exc).__name__)
        return STORE_UNREADABLE


def _load_engagements(w: World) -> Any:
    try:
        return dict(w.engagement_store().all())
    except EngagementStoreUnreadable:
        return STORE_UNREADABLE
    except Exception as exc:                        # noqa: BLE001
        logger.warning("threads: the engagement store cannot be read (%s)", type(exc).__name__)
        return STORE_UNREADABLE


def _load_mandates(w: World) -> Any:
    try:
        return dict(w.mandate_store().all())
    except MandateStoreUnreadable:
        return STORE_UNREADABLE
    except Exception as exc:                        # noqa: BLE001
        logger.warning("threads: the mandate store cannot be read (%s)", type(exc).__name__)
        return STORE_UNREADABLE


# --------------------------------------------------------------------------- #
# scan
# --------------------------------------------------------------------------- #

def _scan_project(w: World, directory: Path, resolved: Path, name: str, only: Optional[Set[str]],
                  close_data: Any, engagements: Any, mandates: Any,
                  per_source: Dict[str, Dict[str, int]]) -> Dict[str, int]:
    pkey = th.project_key(resolved)
    ledger = th.load_ledger(directory, pkey)
    ledger["project"] = name
    now = w.now()
    facts_state: List[List[Dict[str, Any]]] = []

    def facts() -> List[Dict[str, Any]]:
        if not facts_state:
            facts_state.append(transcripts.read_facts(directory, resolved, w.sessions_root, w.now()))
        return facts_state[0]

    ctx = Ctx(get=w.get, git=w.git, now=w.now, facts=facts, close_data=close_data,
              engagements=engagements, mandates=mandates)
    sources = ledger.setdefault("sources", {})
    for source, collect in SOURCES:
        if only is not None and source not in only:
            sources[source] = {"state": th.OFF, "at": now}
            per_source[source]["off"] += 1
            continue
        open_threads = th.open_threads_of(ledger, source)
        try:
            result = collect(resolved, name, open_threads, ctx)
        except Exception as exc:                    # noqa: BLE001 — one source must not sink the project
            # Any exception inside a source reads as THIS source being unreadable for
            # this project: the other sources still run and the ledger is still saved.
            # The log carries the source name and the exception class name only.
            logger.warning("threads: source %s could not be read (%s)", source,
                           type(exc).__name__)
            result = unreadable("shape-not-recognised")
        sources[source] = {"state": result.state, "at": now}
        stats = per_source[source]
        if result.state == th.READ:
            stats["read"] += 1
            counts = th.merge_source(ledger, source, result.findings, result.evidence,
                                     pkey, name, now)
            for key in ("found", "new", "closed", "reopened", "kept"):
                stats[key] += counts[key]
        else:
            stats["unreadable"] += 1
            logger.warning("threads: source %s is %s", source, result.state)
    # The trace check (change thread-ledger-find, task 3.5): after the sources
    # and before the save, on every scan — also when every source is off. An
    # exception inside it must not lose the sources' results: the class name is
    # logged, the project's checked records count as unreadable in the summary,
    # and no record is changed (the check itself analyses every record before
    # it touches the first one).
    try:
        trace_counts = ttrace.check(ledger, resolved, name, w.get, w.git, w.now())
    except Exception as exc:                    # noqa: BLE001 — the check must not sink the scan
        logger.warning("threads: the trace check could not run (%s)", type(exc).__name__)
        trace_counts = ttrace.empty_counts()
        try:
            checked = len(ttrace.checked_records(ledger))
        except Exception as exc2:               # noqa: BLE001 — counting must not raise either
            # The ledger shape that crashed the check can crash the counting
            # too: fall back to zero rather than let the exception escape here
            # and lose the sources' results after all.
            logger.warning("threads: the checked records could not be counted (%s)",
                           type(exc2).__name__)
            checked = 0
        trace_counts["checked"] = checked
        trace_counts["unreadable"] = checked
    ledger["last_scan"] = now
    th.save_ledger(directory, pkey, ledger)
    return trace_counts


def scan(args: argparse.Namespace, w: World) -> int:
    directory = w.state_dir or th.state_dir()
    try:
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(directory, 0o700)
    except OSError as exc:
        logger.error("threads: the state directory cannot be created (%s)", type(exc).__name__)
        w.out("✗ the state directory cannot be created")
        return 1
    try:
        lock = th.ScanLock(directory)
    except OSError as exc:
        logger.error("threads: the scan lock cannot be opened (%s)", type(exc).__name__)
        w.out("✗ the scan lock cannot be opened")
        return 1
    with lock as mine:
        if not mine:
            w.out("scan already running")
            return 0
        return _scan_body(w, directory)


def _quarantine_ledger(w: World, directory: Path, resolved: Path) -> None:
    """A ledger file that exists but cannot be parsed is renamed aside (never deleted,
    never overwritten): merging into an empty read would erase every ``dropped``
    thread of the project at the next save. The scan skips the project instead."""
    pkey = th.project_key(resolved)
    src = th.ledger_path(directory, pkey)
    aside = directory / f"{pkey}.unreadable-{int(w.now())}"
    try:
        os.replace(src, aside)
    except OSError as exc:
        logger.warning("threads: an unreadable ledger could not be moved aside (%s)",
                       type(exc).__name__)
        return
    logger.warning("threads: an unreadable ledger file was moved aside "
                   "(LedgerUnreadable, 1 file, project skipped)")


def _scan_body(w: World, directory: Path) -> int:
    only = enabled_sources(w.get)
    close_data = _load_close_data(w)
    engagements = _load_engagements(w)
    mandates = _load_mandates(w)
    try:
        registry = list(w.projects() or [])
    except Exception as exc:                        # noqa: BLE001
        logger.warning("threads: the project registry cannot be read (%s)", type(exc).__name__)
        w.out("✗ the project registry cannot be read")
        return 1
    per_source: Dict[str, Dict[str, int]] = {
        source: {"found": 0, "new": 0, "closed": 0, "reopened": 0, "kept": 0,
                 "read": 0, "unreadable": 0, "off": 0} for source, _fn in SOURCES}
    projects_read, skipped_count = 0, 0
    seen_paths: Set[Path] = set()
    trace_rows: List[Tuple[str, Dict[str, int]]] = []
    for entry in registry:
        name = _text(entry.get("name"))
        path_text = _text(entry.get("path"))
        if entry.get("archived") or skipped(name, w.get) or not path_text:
            skipped_count += 1
            continue
        try:
            resolved = Path(path_text).resolve()
        except OSError:
            skipped_count += 1
            continue
        if resolved in seen_paths:
            continue                                # one path, two names: read once
        seen_paths.add(resolved)
        try:
            trace_rows.append((th.project_key(resolved),
                               _scan_project(w, directory, resolved, name, only, close_data,
                                             engagements, mandates, per_source)))
            projects_read += 1
        except th.LedgerUnreadable as exc:
            if exc.kind == "os":
                # The file could not be READ (EIO, EACCES — maybe transient): moving
                # it aside would make the next scan start from an empty ledger and
                # reopen every dropped thread, the very failure the quarantine guards.
                # Skip the project and leave the file in place.
                logger.warning("threads: a ledger file could not be read (%s); "
                               "project skipped, file left in place", type(exc).__name__)
            else:
                _quarantine_ledger(w, directory, resolved)
            skipped_count += 1
        except Exception as exc:                    # noqa: BLE001 — one odd project must not stick
            logger.warning("threads: a project was skipped (%s)", type(exc).__name__)
            skipped_count += 1
    w.out(f"scan: {projects_read} project(s) read · {skipped_count} skipped")
    for source, _fn in SOURCES:
        stats = per_source[source]
        w.out(f"  {source}: found {stats['found']} · new {stats['new']} · "
              f"closed {stats['closed']} · reopened {stats['reopened']} · "
              f"kept {stats['kept']} · "
              f"read {stats['read']} · unreadable {stats['unreadable']} · off {stats['off']}")
    # the trace check's counts — counts and project keys only (the logging rule):
    # one line per project that had records to check, and one total line.
    trace_total = ttrace.empty_counts()
    for pkey, counts in trace_rows:
        for key in ttrace.COUNT_KEYS:
            trace_total[key] += counts.get(key, 0)
        if counts.get("checked"):
            w.out(_trace_summary(pkey, counts))
    w.out(_trace_summary("", trace_total))
    logger.info("threads: scan projects=%d skipped=%d %s trace=%d/%d/%d/%d/%d/%d/%d",
                projects_read, skipped_count,
                " ".join(f"{source}={per_source[source]['found']}/{per_source[source]['read']}"
                         f"/{per_source[source]['unreadable']}/{per_source[source]['off']}"
                         for source, _fn in SOURCES),
                trace_total["checked"], trace_total["closed"], trace_total["reopened"],
                trace_total["still-open"], trace_total["hint"], trace_total["no-trace"],
                trace_total["unreadable"])
    return 0


# --------------------------------------------------------------------------- #
# find — the night reader of session digests (change thread-ledger-find)
# --------------------------------------------------------------------------- #

def find(args: argparse.Namespace, w: World) -> int:
    """Everything lives in finder.py; this is the CLI face. The logging rule holds
    for the finder's own summary: counts, project keys, readers, models, reasons."""
    return tfinder.find(args, w)


# --------------------------------------------------------------------------- #
# list, status
# --------------------------------------------------------------------------- #

def _list_candidates(args: argparse.Namespace, w: World) -> int:
    """The candidates (state ``candidate``) grouped by project, oldest first — apart
    from the collected threads until judged. The default `list` prints none of them.
    Same registry and unreadable treatment as the default list: archived,
    skip-matched and unregistered projects are hidden, an unreadable ledger is
    COUNTED and fails the command — an incomplete answer is never a complete one.
    With ``--asks`` only the candidates whose quote the PERSON said (typed or
    dictated) are printed, the newest said first inside each project."""
    asks = bool(getattr(args, "asks", False))
    directory = w.state_dir or th.state_dir()
    now = w.now()
    index = tview._registry_index(w)
    try:
        files = tview._ledger_files(directory)
        unreadable = tview._quarantined_ledger_count(directory, index)
    except OSError as exc:
        logger.error("threads: the state directory cannot be listed (%s)", type(exc).__name__)
        w.out("✗ the state directory cannot be read")
        return 1
    rows: List[Dict[str, Any]] = []
    denied_names, denied_paths = tview._denied_sets(w)
    for file in files:
        if index is not None and file.stem not in index:
            continue        # archived, skip-matched or no longer registered: hidden
        ledger = tview._load_for_display(file)
        if ledger is None:
            unreadable += 1
            continue
        for record in (ledger.get("threads") or {}).values():
            if record.get("state") != "candidate":
                continue
            if glm_read.is_denied(str(record.get("project") or ""),
                                  denied_names=denied_names, denied_paths=denied_paths, get=w.get):
                continue
            if args.project and record.get("project") != args.project:
                continue
            if asks and record.get("said_by") not in tfinder.PERSON_SAID:
                continue
            rows.append(_sanitize_record_for_session(record, w.get, denied_names, denied_paths))
    rows.sort(key=lambda r: (str(r.get("project")), float(r.get("first_seen") or 0)))
    if asks:
        # the person's instructions: newest said first inside each project
        rows.sort(key=lambda r: str(r.get("said_at") or ""), reverse=True)
        rows.sort(key=lambda r: str(r.get("project")))
    if args.json:
        payload = [{
            "id": str(r.get("id")),
            "project": str(r.get("project")),
            "age_days": max(0, int((now - float(r.get("first_seen") or now)) // 86400)),
            "title": str(r.get("title") or ""),
            "state_word": str(r.get("state_word") or ""),
            "quote": str(r.get("quote") or ""),
            "trace": str(r.get("trace") or ""),
            "trace_result": r["trace_result"] if isinstance(r.get("trace_result"), str)
            else "not-checked",
            "model": str(r.get("model") or ""),
            "session": str(r.get("session") or ""),
            "said_by": r["said_by"] if isinstance(r.get("said_by"), str) else "unknown",
            "said_at": r["said_at"] if isinstance(r.get("said_at"), str) else None,
            "about_project": r["about_project"] if isinstance(r.get("about_project"), str)
            else None,
            "links": r["links"] if isinstance(r.get("links"), list) else [],
            "links_state": r["links_state"] if isinstance(r.get("links_state"), str)
            else None,
        } for r in rows]
        w.out(json.dumps(payload, indent=1, sort_keys=True))
        if unreadable:
            # stdout stays a valid JSON document: the note goes to the logger, the
            # exit code still says the answer was incomplete.
            logger.warning("threads: %d ledger file(s) unreadable", unreadable)
            return 1
        return 0
    current: Optional[str] = None
    for record in rows:
        project = str(record.get("project"))
        if project != current:
            w.out(project)
            current = project
        age_days = max(0, int((now - float(record.get("first_seen") or now)) // 86400))
        w.out(f"  {record.get('id')}  {age_days}d  {record.get('title')} "
              f"[{record.get('state_word')}]")
        w.out(f"    quote: {record.get('quote')}")
        if asks:
            w.out(f"    said: {record.get('said_by')} · {record.get('said_at') or '(no time)'}")
            lead = _likely_about(record)
            if lead:
                w.out(f"    {lead}")
        trace = str(record.get("trace") or "")
        trace_result = record.get("trace_result") if isinstance(
            record.get("trace_result"), str) else "not-checked"
        w.out(f"    trace: {trace or '(none)'} · {trace_result}")
    w.out(f"{len(rows)} candidate(s) that quote the person" if asks
          else f"{len(rows)} candidate(s)")
    if unreadable:
        w.out(f"{unreadable} ledger file(s) unreadable")
        return 1
    return 0


def _sanitize_record_for_session(record: Dict[str, Any], get: Any,
                                 denied_names: set[str],
                                 denied_paths: set[str]) -> Dict[str, Any]:
    """Strip denied project references (`about_project`, `about_projects`, `links`) from an
    allowed record inside a non-Anthropic session (B-351)."""
    if not glm_read.is_glm_session():
        return record
    clean = dict(record)
    about = clean.get("about_project")
    if isinstance(about, str) and glm_read.is_denied(about, denied_names=denied_names,
                                                     denied_paths=denied_paths, get=get):
        clean["about_project"] = None
    abouts = clean.get("about_projects")
    if isinstance(abouts, list):
        clean["about_projects"] = [
            a for a in abouts
            if not (isinstance(a, str) and glm_read.is_denied(a, denied_names=denied_names,
                                                              denied_paths=denied_paths, get=get))
        ]
    links = clean.get("links")
    if isinstance(links, list):
        clean["links"] = [
            lk for lk in links
            if not (isinstance(lk, dict)
                    and glm_read.is_denied(str(lk.get("project") or ""),
                                           denied_names=denied_names,
                                           denied_paths=denied_paths, get=get))
        ]
    return clean


def _likely_about(record: Dict[str, Any]) -> Optional[str]:
    """``likely about: <project> · <kind> <path> › <heading>`` — the project only when it
    differs from the session's, the link as a lead. None when there is nothing to say."""
    about = record.get("about_project")
    other = isinstance(about, str) and about != record.get("project")
    place = tlinks.first_link_text(record)
    if not other and not place:
        return None
    return "likely about: " + " · ".join(
        part for part in (str(about) if other else None, place) if part)


def _list_about(args: argparse.Namespace, w: World) -> int:
    """What was asked about one project, from every project's ledger: ``--about P`` or
    ``--about P:<capability>``, newest said first, grouped by the first link, each row
    naming the project it was said in."""
    target, _sep, capability = str(args.about).partition(":")
    denied_names, denied_paths = tview._denied_sets(w)
    if glm_read.is_denied(target, denied_names=denied_names, denied_paths=denied_paths, get=w.get):
        if args.json:
            w.out("[]")
        else:
            w.out("0 ask(s)")
        return 0
    directory = w.state_dir or th.state_dir()
    index = tview._registry_index(w)
    try:
        files = tview._ledger_files(directory)
        unreadable = tview._quarantined_ledger_count(directory, index)
    except OSError as exc:
        logger.error("threads: the state directory cannot be listed (%s)", type(exc).__name__)
        w.out("✗ the state directory cannot be read")
        return 1
    rows: List[Dict[str, Any]] = []
    for file in files:
        if index is not None and file.stem not in index:
            continue
        ledger = tview._load_for_display(file)
        if ledger is None:
            unreadable += 1
            continue
        for record in (ledger.get("threads") or {}).values():
            if record.get("about_project") != target or record.get("state") == "closed":
                continue
            if glm_read.is_denied(str(record.get("project") or ""),
                                  denied_names=denied_names, denied_paths=denied_paths, get=w.get):
                continue
            if capability and not any(
                    isinstance(link, dict) and link.get("project") == target
                    and link.get("kind") == "capability"
                    and str(link.get("path")).startswith(f"openspec/specs/{capability}/")
                    for link in (record.get("links") or [])):
                continue
            rows.append(_sanitize_record_for_session(record, w.get, denied_names, denied_paths))
    rows.sort(key=lambda r: str(r.get("said_at") or ""), reverse=True)
    if args.json:
        w.out(json.dumps([{
            "id": str(r.get("id")), "project": str(r.get("project")),
            "title": str(r.get("title") or ""), "quote": str(r.get("quote") or ""),
            "said_at": r.get("said_at") if isinstance(r.get("said_at"), str) else None,
            "about_project": target,
            "links": r.get("links") if isinstance(r.get("links"), list) else [],
            "links_state": r.get("links_state") if isinstance(r.get("links_state"), str)
            else None} for r in rows], indent=1, sort_keys=True))
        if unreadable:
            logger.warning("threads: %d ledger file(s) unreadable", unreadable)
            return 1
        return 0
    if not rows:
        w.out(f"nothing is about {args.about}")
    groups: Dict[str, List[Dict[str, Any]]] = {}
    for record in rows:                 # dicts keep the order a group first appears in
        groups.setdefault(tlinks.first_link_text(record) or "(no link)", []).append(record)
    for place, members in groups.items():
        w.out(place)
        for record in members:
            w.out(f"  {record.get('id')}  {record.get('title')}  "
                  f"(said in {record.get('project')} · {record.get('said_at') or 'no time'})")
            w.out(f"    quote: {record.get('quote')}")
    if rows:
        w.out(f"{len(rows)} item(s) about {args.about}")
    if unreadable:
        w.out(f"{unreadable} ledger file(s) unreadable")
        return 1
    return 0


def list_threads(args: argparse.Namespace, w: World) -> int:
    if getattr(args, "about", None):
        return _list_about(args, w)
    if getattr(args, "candidates", False) or getattr(args, "asks", False):
        return _list_candidates(args, w)
    directory = w.state_dir or th.state_dir()
    now = w.now()
    index = tview._registry_index(w)
    try:
        files = tview._ledger_files(directory)
        # files the scan moved aside count too: their projects are missing from
        # this list, and that absence has to be named, not passed over silently
        unreadable = tview._quarantined_ledger_count(directory, index)
    except OSError as exc:
        logger.error("threads: the state directory cannot be listed (%s)", type(exc).__name__)
        w.out("✗ the state directory cannot be read")
        return 1
    fallback = tview._project_paths(w) if index is None else {n: p for n, p in index.values()}
    denied_names, denied_paths = tview._denied_sets(w)
    rows: List[Tuple[Dict[str, Any], Optional[Path]]] = []
    for file in files:
        if index is not None and file.stem not in index:
            continue        # archived, skip-matched or no longer registered: hidden,
                             # and its records are left exactly as they are
        ledger = tview._load_for_display(file)
        if ledger is None:
            unreadable += 1
            continue
        base = index.get(file.stem, (None, None))[1] if index is not None else None
        for record in (ledger.get("threads") or {}).values():
            if glm_read.is_denied(str(record.get("project") or ""),
                                  denied_names=denied_names, denied_paths=denied_paths, get=w.get):
                continue
            if args.project and record.get("project") != args.project:
                continue
            if args.source and record.get("source") != args.source:
                continue
            if not args.all and not th.open_for_display(record, now):
                continue
            rows.append((_sanitize_record_for_session(record, w.get, denied_names, denied_paths), base))
    rows.sort(key=lambda r: (str(r[0].get("project")), str(r[0].get("source")),
                             float(r[0].get("first_seen") or 0)))
    if args.json:
        payload = [{**r, "pointer": tview._display_pointer(r, base, fallback),
                    "open": th.open_for_display(r, now)} for r, base in rows]
        w.out(json.dumps(payload, indent=1, sort_keys=True))
    else:
        current: Optional[Tuple[str, str]] = None
        for record, base in rows:
            key = (str(record.get("project")), str(record.get("source")))
            if key != current:
                w.out(f"{key[0]} · {key[1]}")
                current = key
            age_days = max(0, int((now - float(record.get("first_seen") or now)) // 86400))
            state = "" if record.get("state") == "open" else f" [{record.get('state')}]"
            w.out(f"  {record.get('id')}  {age_days}d  {record.get('title')}{state}  "
                  f"{tview._display_pointer(record, base, fallback)}")
        w.out(f"{len(rows)} thread(s)")
    if unreadable:
        # A skipped file must shrink neither the count nor the exit code silently:
        # the listing is incomplete, and the reader has to be told. With --json the
        # line goes to the log, so stdout stays one JSON value; the exit code says it.
        if getattr(args, "json", False):
            logger.warning("threads: %d ledger file(s) unreadable", unreadable)
        else:
            w.out(f"{unreadable} ledger file(s) unreadable")
        return 1
    return 0


def status(w: World) -> int:
    directory = w.state_dir or th.state_dir()
    now = w.now()
    index = tview._registry_index(w)
    try:
        files = tview._ledger_files(directory)
        unreadable = tview._quarantined_ledger_count(directory, index)
    except OSError as exc:
        logger.error("threads: the state directory cannot be listed (%s)", type(exc).__name__)
        w.out("✗ the state directory cannot be read")
        return 1
    try:
        cursor = tfinder.load_cursor(directory)
    except tfinder.CursorUnreadable:
        w.out("✗ the find cursor cannot be read")
        cursor = None
    find_reasons: Dict[str, Dict[str, int]] = {}
    dropped_only: Dict[str, int] = {}
    if cursor is not None:
        # the finder's unread sessions by project key and reason class — entries
        # with misses > 0. A session that was READ, grew and then failed keeps its
        # read_at; counting unread only where read_at is missing undercounted exactly
        # those, so the miss count is what decides, not the read_at.
        for key, entry in (cursor.get("sessions") or {}).items():
            if "/" not in key or not isinstance(entry, dict):
                continue
            pkey, _sep, _sid = key.partition("/")
            if tfinder._int(entry.get("misses")) > 0:
                reason = str(entry.get("last_reason") or "unknown")
                bucket = find_reasons.setdefault(pkey, {})
                bucket[reason] = bucket.get(reason, 0) + 1
            elif entry.get("read_at") is not None \
                    and tfinder._int(entry.get("dropped")) > 0 \
                    and tfinder._int(entry.get("candidates")) == 0:
                # a read session whose every candidate line was dropped: invisible
                # in the ledger, so the count says it happened
                dropped_only[pkey] = dropped_only.get(pkey, 0) + 1
    if not files and not unreadable and not find_reasons and not dropped_only \
            and not (cursor is not None and cursor.get("last_run")):
        w.out("no scan has run yet")
        return 0
    denied_names, denied_paths = tview._denied_sets(w)
    find_shown: set = set()
    for file in files:
        if index is not None and file.stem not in index:
            continue        # archived, skip-matched or no longer registered
        ledger = tview._load_for_display(file)
        if ledger is None:
            unreadable += 1
            continue
        name = str(ledger.get("project") or "unknown")
        if glm_read.is_denied(name, denied_names=denied_names, denied_paths=denied_paths, get=w.get):
            continue
        last = ledger.get("last_scan")
        try:
            when = time.strftime("%Y-%m-%d %H:%M", time.localtime(float(last))) \
                if isinstance(last, (int, float)) else "unknown"
        except (OverflowError, OSError, ValueError):
            when = "unknown"
        w.out(f"{name} · last scan {when}")
        open_counts: Dict[str, int] = {}
        for record in (ledger.get("threads") or {}).values():
            if th.open_for_display(record, now):
                open_counts[str(record.get("source"))] = \
                    open_counts.get(str(record.get("source")), 0) + 1
        for source, _fn in SOURCES:
            state = (ledger.get("sources") or {}).get(source, {}).get("state")
            if state == th.READ:
                w.out(f"  {source}: {open_counts.get(source, 0)} open")
            elif state:
                w.out(f"  {source}: {open_counts.get(source, 0)} open · {state}")
            else:
                w.out(f"  {source}: never read")
        if file.stem in find_reasons:
            find_shown.add(file.stem)
            w.out("  find: " + tfinder._reasons_line(find_reasons[file.stem]) + " unread")
        if file.stem in dropped_only:
            find_shown.add(file.stem)
            w.out(f"  find: {dropped_only[file.stem]} read session(s) whose candidate "
                  f"lines were all dropped")
    # projects whose sessions the finder could not read but that hold no ledger yet —
    # filtered through the registry index like every other path: a project the scan
    # would not read (archived, skip-matched, unregistered) shows no find lines here
    for pkey in sorted((set(find_reasons) | set(dropped_only)) - find_shown):
        if index is not None and pkey not in index:
            continue
        name = index.get(pkey, (pkey, None))[0] if index is not None else pkey
        if glm_read.is_denied(name, denied_names=denied_names, denied_paths=denied_paths, get=w.get):
            continue
        if pkey in find_reasons:
            w.out(f"{name} · find: " + tfinder._reasons_line(find_reasons[pkey]) + " unread")
        if pkey in dropped_only:
            w.out(f"{name} · find: {dropped_only[pkey]} read session(s) whose candidate "
                  f"lines were all dropped")
    try:
        registered = [
            tview._text(e.get("name")) for e in (w.projects() or [])
            if not glm_read.is_denied(
                tview._text(e.get("name")), tview._text(e.get("path")) or None,
                denied_names=denied_names, denied_paths=denied_paths, get=w.get
            )
        ]
        aliases = {
            k: v for k, v in tlinks.link_settings(w.get).aliases.items()
            if not glm_read.is_denied(v, denied_names=denied_names,
                                      denied_paths=denied_paths, get=w.get)
        }
        dead = tlinks.alias_problems(aliases, registered)
        short = tlinks.short_aliases(aliases)
    except Exception as exc:                        # noqa: BLE001 - status never dies of this
        logger.warning("threads: the aliases could not be checked (%s)", type(exc).__name__)
        dead, short = [], []
    if short:
        w.out(f"links: {len(short)} alias(es) in {tlinks.KEY_ALIASES} are shorter than "
              f"{tlinks.MIN_ALIAS} characters and match nothing: " + ", ".join(short))
    if dead:
        w.out(f"links: {len(dead)} alias(es) in {tlinks.KEY_ALIASES} name no registered "
              f"project and match nothing: " + ", ".join(dead))
    if cursor is not None:
        # Tolerant on every read: a malformed `last_run` (not a dict, or totals that
        # are not numbers) prints zeros, never a traceback — one bad field must not
        # hide the whole status behind a crash.
        run = cursor.get("last_run")
        if isinstance(run, dict) and run:
            at = run.get("at")
            try:
                when = time.strftime("%Y-%m-%d %H:%M", time.localtime(float(at))) \
                    if isinstance(at, (int, float)) else "unknown"
            except (OverflowError, OSError, ValueError):
                when = "unknown"
            total = run.get("total") if isinstance(run.get("total"), dict) else {}
            w.out(f"last find: {when} · calls {tfinder._int(run.get('calls'))} · "
                  f"read {tfinder._int(total.get('read'))} · stored "
                  f"{tfinder._int(total.get('new')) + tfinder._int(total.get('again'))}")
    if unreadable:
        w.out(f"{unreadable} ledger file(s) unreadable")
        return 1
    return 0


# --------------------------------------------------------------------------- #
# drop, later — under the scan lock
# --------------------------------------------------------------------------- #

def _with_lock(w: World, mutate: Callable[[], int]) -> int:
    directory = w.state_dir or th.state_dir()
    try:
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        lock = th.ScanLock(directory)
    except OSError as exc:
        logger.error("threads: the scan lock cannot be opened (%s)", type(exc).__name__)
        w.out("✗ the scan lock cannot be opened")
        return 1
    with lock as mine:
        if not mine:
            w.out("✗ a scan is running; try again when it finishes")
            return 1
        return mutate()


def _refuse_unreadable(w: World) -> int:
    w.out("✗ a ledger file cannot be read; nothing was changed")
    return 1


def _refuse_state_dir(w: World) -> int:
    w.out("✗ the state directory cannot be read; nothing was changed")
    return 1


def _say_refusal(w: World, reason: str) -> Optional[int]:
    """The CLI face of a view refusal — the printed line and the exit code, or
    None when `reason` names no refusal this command knows."""
    if reason == "unreadable-ledger":
        return _refuse_unreadable(w)
    if reason == "state-dir":
        return _refuse_state_dir(w)
    if reason == "lock":
        w.out("✗ the scan lock cannot be opened")
        return 1
    if reason == "scan-running":
        w.out("✗ a scan is running; try again when it finishes")
        return 1
    return None


def drop(args: argparse.Namespace, w: World) -> int:
    reason = _text(getattr(args, "reason", None))
    if not reason:
        w.out("✗ a reason is required: drop <id> --reason <text>")
        return 2
    if args.source and args.source not in th.SOURCES_ALL:
        w.out(f"✗ unknown source {args.source!r}; known: {', '.join(th.SOURCES_ALL)}")
        return 2
    if args.id:
        # One thread: the same mutation the fleet screen's Drop button reaches.
        result = tview.drop(args.id, reason, w)
        if result.get("ok"):
            if result.get("result") == "already-dropped":
                w.out(f"already dropped {args.id} ({result.get('kept_reason')})")
            else:
                w.out(f"dropped {args.id} ({reason})")
            return 0
        if result.get("reason") == "no-such-thread":
            w.out(f"✗ no thread {args.id}")
            return 1
        said = _say_refusal(w, str(result.get("reason")))
        return 1 if said is None else said
    now = w.now()

    def mutate() -> int:
        directory = w.state_dir or th.state_dir()
        try:
            files = tview._ledger_files(directory)
        except OSError:
            return _refuse_state_dir(w)
        if not (args.source and args.project):
            w.out("✗ give a thread id, or --source and --project for a bulk drop")
            return 2
        dropped = 0
        for file in files:
            try:
                ledger = th.load_ledger_file(file)
            except th.LedgerUnreadable:
                return _refuse_unreadable(w)
            if ledger.get("project") != args.project:
                continue
            hit = False
            for record in (ledger.get("threads") or {}).values():
                if record.get("source") == args.source and record.get("state") in ("open", "later"):
                    tview._apply_drop(record, reason, now)
                    hit = True
                    dropped += 1
            if hit:
                th.save_ledger(directory, file.stem, ledger)
        w.out(f"dropped {dropped} thread(s) of {args.project}/{args.source} ({reason})")
        return 0 if dropped else 1

    return _with_lock(w, mutate)


def later(args: argparse.Namespace, w: World) -> int:
    result = tview.later(args.id, args.until, w)
    if result.get("ok"):
        w.out(f"later {args.id} until {result.get('until')}")
        return 0
    reason = str(result.get("reason"))
    if reason == "bad-date":
        w.out("✗ --until must be a date in YYYY-MM-DD form")
        return 2
    if reason == "no-such-thread":
        w.out(f"✗ no thread {args.id}")
        return 1
    if reason == "closed":
        w.out(f"✗ thread {args.id} is closed; later does not reopen it")
        return 1
    if reason == "candidate":
        w.out(f"✗ thread {args.id} is a candidate; a candidate can only be dropped")
        return 2
    said = _say_refusal(w, reason)
    return 1 if said is None else said


# --------------------------------------------------------------------------- #
# setup — the hourly user timer, modelled on the progress feed's
# --------------------------------------------------------------------------- #

def threads_command(sub: str) -> str:
    """The ExecStart command: the absolute path of the executable, quoted so a path
    with a space stays one argument, with `%` doubled for systemd."""
    here = Path(__file__).resolve().parents[3] / "bin" / "set-threads"
    exe = os.path.abspath(shutil.which("set-threads") or str(here))
    escaped = exe.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%")
    return f'"{escaped}" {sub}'


def _env_escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "%%").replace('"', '\\"')


def unit_texts(command: str, env: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    env = {k: v for k, v in (env if env is not None else os.environ).items()
           if k in CARRIED_ENV and v}
    lines = "".join(f'Environment="{k}={_env_escape(v)}"\n' for k, v in sorted(env.items()))
    service = ("[Unit]\nDescription=Scan every project for unfinished threads\n\n"
               "[Service]\nType=oneshot\n"
               f"{lines}ExecStart={command}\n")
    timer = ("[Unit]\nDescription=Scan every project for unfinished threads every hour\n\n"
             "[Timer]\nOnBootSec=120\nOnUnitActiveSec=3600\nAccuracySec=30\n\n"
             "[Install]\nWantedBy=timers.target\n")
    return {f"{UNIT_NAME}.service": service, f"{UNIT_NAME}.timer": timer}


def install_timer(systemctl: Callable[..., Any] = subprocess.run,
                  folder: Optional[Path] = None) -> Path:
    folder = folder or unit_dir()
    folder.mkdir(parents=True, exist_ok=True)
    for name, text in unit_texts(threads_command("scan")).items():
        (folder / name).write_text(text, encoding="utf-8")
    systemctl(["systemctl", "--user", "daemon-reload"], check=True)
    systemctl(["systemctl", "--user", "enable", "--now", f"{UNIT_NAME}.timer"], check=True)
    logger.info("threads: timer installed in %s", folder)
    return folder


def remove_timer(systemctl: Callable[..., Any] = subprocess.run,
                 folder: Optional[Path] = None) -> None:
    folder = folder or unit_dir()
    systemctl(["systemctl", "--user", "disable", "--now", f"{UNIT_NAME}.timer"], check=False)
    for name in unit_texts("x"):
        try:
            (folder / name).unlink()
        except FileNotFoundError:
            pass
    systemctl(["systemctl", "--user", "daemon-reload"], check=False)


def find_unit_texts(command: str, env: Optional[Dict[str, str]] = None,
                    hour: int = 2) -> Dict[str, str]:
    """The night timer's unit texts — the same helpers and shape as the hourly one,
    with ``OnCalendar`` at ``threads.find.hour`` (default 2) instead of the interval.
    The unit also carries ``PATH`` from the process that runs setup: a systemd user
    timer starts with a minimal PATH where ``set-glm`` and ``claude`` do not resolve,
    and a reader that cannot be started is a failed night."""
    hour = 2 if not (0 <= hour <= 23) else hour
    source = os.environ if env is None else env
    env = {k: v for k, v in source.items() if k in CARRIED_ENV and v}
    lines = "".join(f'Environment="{k}={_env_escape(v)}"\n' for k, v in sorted(env.items()))
    path_value = str(source.get("PATH") or os.environ.get("PATH") or "")
    if path_value:
        lines += f'Environment="PATH={_env_escape(path_value)}"\n'
    service = ("[Unit]\nDescription=Find thread candidates in session digests\n\n"
               "[Service]\nType=oneshot\n"
               f"{lines}ExecStart={command}\n")
    timer = ("[Unit]\nDescription=Find thread candidates once a night\n\n"
             f"[Timer]\nOnCalendar=*-*-* {hour:02d}:00:00\nAccuracySec=300\n"
             "Persistent=true\n\n[Install]\nWantedBy=timers.target\n")
    return {f"{FIND_UNIT_NAME}.service": service, f"{FIND_UNIT_NAME}.timer": timer}


def find_hour(get: Getter) -> int:
    try:
        return int(float(get("threads.find.hour", default=2)))
    except (TypeError, ValueError):
        return 2


def install_find_timer(systemctl: Callable[..., Any] = subprocess.run,
                       folder: Optional[Path] = None, hour: int = 2) -> Path:
    folder = folder or unit_dir()
    folder.mkdir(parents=True, exist_ok=True)
    for name, text in find_unit_texts(threads_command("find"), hour=hour).items():
        (folder / name).write_text(text, encoding="utf-8")
    systemctl(["systemctl", "--user", "daemon-reload"], check=True)
    systemctl(["systemctl", "--user", "enable", "--now", f"{FIND_UNIT_NAME}.timer"],
              check=True)
    logger.info("threads: find timer installed in %s", folder)
    return folder


def remove_find_timer(systemctl: Callable[..., Any] = subprocess.run,
                      folder: Optional[Path] = None) -> None:
    folder = folder or unit_dir()
    systemctl(["systemctl", "--user", "disable", "--now", f"{FIND_UNIT_NAME}.timer"],
              check=False)
    for name in find_unit_texts("x"):
        try:
            (folder / name).unlink()
        except FileNotFoundError:
            pass
    systemctl(["systemctl", "--user", "daemon-reload"], check=False)


def _last_find_time(w: World) -> Optional[float]:
    try:
        cursor = tfinder.load_cursor(w.state_dir or th.state_dir())
    except (tfinder.CursorUnreadable, OSError):
        return None
    run = cursor.get("last_run")
    at = run.get("at") if isinstance(run, dict) else None
    return float(at) if isinstance(at, (int, float)) else None


def _last_scan_time(w: World) -> Optional[float]:
    directory = w.state_dir or th.state_dir()
    best: Optional[float] = None
    try:
        files = tview._ledger_files(directory)
    except OSError:
        return None
    for file in files:
        ledger = tview._load_for_display(file)
        if ledger is None:
            continue
        last = ledger.get("last_scan")
        if isinstance(last, (int, float)) and (best is None or last > best):
            best = float(last)
    return best


def setup(args: argparse.Namespace, w: World) -> int:
    units = w.units
    if args.status:
        for name, label in ((UNIT_NAME, "timer"), (FIND_UNIT_NAME, "find timer")):
            try:
                res = w.systemctl(["systemctl", "--user", "is-active", f"{name}.timer"],
                                  capture_output=True, text=True, check=False)
                timer = (_text(res.stdout) or "unknown")
            except (OSError, TypeError):
                timer = "unknown"
            w.out(f"{label}: {timer}")
        last = _last_scan_time(w)
        if last is None:
            w.out("last scan: none yet")
        else:
            try:
                w.out(f"last scan: {time.strftime('%Y-%m-%d %H:%M', time.localtime(last))}")
            except (OverflowError, OSError, ValueError):
                w.out("last scan: unknown")
        last_find = _last_find_time(w)
        if last_find is None:
            w.out("last find: none yet")
        else:
            try:
                w.out(f"last find: {time.strftime('%Y-%m-%d %H:%M', time.localtime(last_find))}")
            except (OverflowError, OSError, ValueError):
                w.out("last find: unknown")
        return 0
    if getattr(args, "find", False):
        if args.remove:
            try:
                remove_find_timer(w.systemctl, units)
            except (subprocess.CalledProcessError, FileNotFoundError, OSError) as exc:
                logger.warning("threads: the find timer could not be removed (%s)",
                               type(exc).__name__)
                w.out(f"✗ the find timer could not be removed ({type(exc).__name__})")
                return 1
            w.out(f"timer {FIND_UNIT_NAME}.timer removed")
            return 0
        try:
            install_find_timer(w.systemctl, units, hour=find_hour(w.get))
        except (subprocess.CalledProcessError, FileNotFoundError, OSError) as exc:
            logger.warning("threads: the find timer install failed (%s)",
                           type(exc).__name__)
            w.out(f"✗ the find timer could not be installed ({type(exc).__name__})")
            return 1
        w.out(f"✓ timer {FIND_UNIT_NAME}.timer installed — find once a night "
              f"at {find_hour(w.get):02d}:00")
        return 0
    if args.remove:
        try:
            remove_timer(w.systemctl, units)
        except (subprocess.CalledProcessError, FileNotFoundError, OSError) as exc:
            logger.warning("threads: the timer could not be removed (%s)", type(exc).__name__)
            w.out(f"✗ the timer could not be removed ({type(exc).__name__})")
            return 1
        w.out(f"timer {UNIT_NAME}.timer removed")
        return 0
    try:
        install_timer(w.systemctl, units)
    except (subprocess.CalledProcessError, FileNotFoundError, OSError) as exc:
        logger.warning("threads: the timer install failed (%s)", type(exc).__name__)
        w.out(f"✗ the timer could not be installed ({type(exc).__name__})")
        return 1
    w.out(f"✓ timer {UNIT_NAME}.timer installed — scan every hour")
    return 0


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #

USAGE = """\
the flow:
  set-threads scan                  what the timer runs: read every source, merge the ledger
  set-threads find [--dry-run] [--project P] [--max-calls N]
                                    the night reader: session digests to GLM/Sonnet, candidates
                                    into the ledger (state candidate, never on the header)
  set-threads list [--project P] [--source S] [--all] [--json]
                                    the open threads, grouped by project and source, oldest first
  set-threads list --candidates [--project P] [--json]
                                    the found candidates apart, with their quotes
  set-threads list --asks [--project P] [--json]
                                    only the candidates that quote the person's own
                                    words (typed or dictated), newest first
  set-threads list --about PROJECT[:CAPABILITY] [--json]
                                    what was asked about a project, grouped by its first link
  set-threads eval [--links] [--read] [--json]
                                    recall (or link quality) against the labelled sample in
                                    <state dir>/eval/sample.json; --read reads its sessions again
  set-threads status                per project: counts per source, unreadable sources, last scan
  set-threads drop <id> --reason <text>
                                    close a thread with the owner's reason (never deleted)
  set-threads drop --source S --project P --reason <text>
                                    the bulk form
  set-threads later <id> --until YYYY-MM-DD
                                    hide a thread from the open list until that date
  set-threads setup [--remove] [--status]
                                    the hourly user timer
  set-threads setup --find [--remove]
                                    the night find timer, at threads.find.hour (default 2)

filters: set-config keys threads.skip (registry name patterns), threads.sources
(change,handoff,close,mandate,request,session), threads.stale_days (14),
threads.handoff_days (3), threads.request_days (30), threads.mandate_hours (1),
threads.bug_register (openspec/bugs/README.md, per project);
threads.find.skip, threads.find.settle_hours (2), threads.find.window_days (30),
threads.find.batch_tokens (24000), threads.find.max_calls (40),
threads.find.dictation_markers, glm_read.deny (reader choice per project).
State: ~/.local/state/set-core/threads/ only; the scan
never writes into a project's tree.
"""


def main(argv: Optional[List[str]] = None, w: Optional[World] = None) -> int:
    parser = argparse.ArgumentParser(prog="set-threads", description=__doc__.split("\n\n")[0],
                                     formatter_class=argparse.RawDescriptionHelpFormatter,
                                     epilog=USAGE)
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("scan", help="read every source of every watched project (the timer runs this)")
    finding = sub.add_parser("find", help="read session digests and store candidates (the night timer runs this)")
    finding.add_argument("--dry-run", action="store_true",
                         help="print the planned reads per project and model; call no model, write nothing")
    finding.add_argument("--project", help="only this registry name")
    finding.add_argument("--max-calls", type=int, help="override threads.find.max_calls for this run")
    listing = sub.add_parser("list", help="the open threads, oldest first")
    listing.add_argument("--project", help="only this registry name")
    listing.add_argument("--source", help="only this source")
    listing.add_argument("--all", action="store_true", help="closed and later threads included")
    listing.add_argument("--candidates", action="store_true",
                         help="the found candidates apart from the collected threads")
    listing.add_argument("--asks", action="store_true",
                         help="only the candidates that quote the person's own words "
                              "(typed or dictated), newest first")
    listing.add_argument("--about", metavar="PROJECT[:CAPABILITY]",
                         help="what was asked about this project (or capability), from "
                              "every project's ledger, newest said first")
    listing.add_argument("--json", action="store_true", help="one JSON array")
    ev = sub.add_parser("eval", help="measure recall (or --links quality) on the labelled sample")
    ev.add_argument("--links", action="store_true", help="link quality instead of recall")
    ev.add_argument("--read", action="store_true",
                    help="read the sample's sessions again with the instruction pass first (calls a model)")
    ev.add_argument("--json", action="store_true", help="one JSON object")
    sub.add_parser("status", help="counts per source, unreadable sources, last scan")
    dropping = sub.add_parser("drop", help="close a thread with a reason")
    dropping.add_argument("id", nargs="?", help="the thread id")
    dropping.add_argument("--reason", help="why it is dropped; required, never empty")
    dropping.add_argument("--source", help="bulk: every open thread of this source")
    dropping.add_argument("--project", help="bulk: the project's registry name")
    lat = sub.add_parser("later", help="postpone a thread until a date")
    lat.add_argument("id", help="the thread id")
    lat.add_argument("--until", required=True, help="YYYY-MM-DD")
    setting = sub.add_parser("setup", help="install, remove or inspect the timers")
    setting.add_argument("--find", action="store_true",
                         help="the night find timer instead of the hourly scan timer")
    group = setting.add_mutually_exclusive_group()
    group.add_argument("--remove", action="store_true", help="stop and remove the timer")
    group.add_argument("--status", action="store_true", help="is it installed; when did it last run")
    args = parser.parse_args(argv)
    w = w or World()
    if args.cmd == "scan":
        return scan(args, w)
    if args.cmd == "find":
        return find(args, w)
    if args.cmd == "list":
        return list_threads(args, w)
    if args.cmd == "eval":
        return evalsample.run(args, w)
    if args.cmd == "status":
        return status(w)
    if args.cmd == "drop":
        return drop(args, w)
    if args.cmd == "later":
        return later(args, w)
    return setup(args, w)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
