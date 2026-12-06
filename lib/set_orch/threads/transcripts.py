"""The shared transcript reader: facts only, read once, cached by size and mtime.

OpenSpec change: thread-ledger-collect. Both the handoff and the session source need
the same small per-transcript facts (typed prompt count, end state, handoff ids written,
handoff headers seen). This module reads each transcript LINE BY LINE — a whole file is
never json-loaded — skips ``isSidechain`` records, and reduces every transcript to ids
and counts. No prompt text is ever kept, cached or logged.

Facts are cached in ``<state>/transcript-facts.json`` keyed by absolute path with the
file's (size, mtime); an unchanged file is not read again. Every transcript the store
still holds is read once: a first version read the last 30 days only, which left every
older handoff without a known writer for no saving (measured 2026-12-06: the full first
read of a 15 GB store took about a minute, seven seconds more than the bounded one).
A transcript the store deletes later keeps its cached facts.
"""

from __future__ import annotations

import json
import logging
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

logger = logging.getLogger(__name__)


class FactsUnreadable(Exception):
    """The session store — or the project's directory of it — could not be read. Zero
    facts were NOT measured: nothing may be closed on this read. Raised when the store
    root is missing, the project's session directory cannot be listed, a directory the
    cache still holds facts for is gone from the store, or a transcript cannot be
    opened or read."""

#: The session store's root; injectable so tests never touch the real one.
DEFAULT_ROOT = Path.home() / ".claude" / "projects"

#: The handoff header, as measured in docs/research/scripts/thread_handoff_pickup.py:
#: one line, `HANDOFF: … ID: <id>` — matched on the RAW record line of a `user` or
#: `attachment` record, so every carrier counts (a Read result, a /handoff, a hook
#: injection) and nothing is decoded twice.
HDR = re.compile(r"HANDOFF: [^\n\\]{0,200}?ID: (\d{4}-[0-9a-f]{4})")

#: A Write or Edit whose target sits under `.set/handoff/<ID>--`: the writer sessions.
HANDOFF_PATH = re.compile(r"\.set/handoff/(\d{4}-[0-9a-f]{4})--")

FACTS_NAME = "transcript-facts.json"

#: Bumped when what a fact MEANS changes, so cached facts are read again. 2: a session
#: that saw a handoff's header before writing the file is not one of its writers.
FACTS_VERSION = 2


def session_slug(project_path: Path) -> str:
    """The session directory name for a project path: every character that is not
    alphanumeric becomes ``-`` (the store's own encoding of an absolute path)."""
    return re.sub(r"[^0-9A-Za-z]", "-", str(project_path))


def default_root() -> Path:
    return DEFAULT_ROOT


def _epoch(value: Any) -> Optional[float]:
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp()
    except (TypeError, ValueError):
        return None


def parse_transcript(path: Path) -> Dict[str, Any]:
    """One transcript reduced to facts. Never raises on content; a file that cannot be
    OPENED or READ raises OSError — an unreadable transcript is not an empty one, and
    it must not be cached as such."""
    facts: Dict[str, Any] = {
        "session": path.stem,
        "typed_prompts": 0,
        "has_prompt_source": False,
        "end_state": None,
        "last_ts": None,
        "mtime": None,
        "handoff_written": [],
        "handoff_headers": [],
    }
    written: List[str] = []
    headers: List[str] = []
    # A tool call is pending per tool_use id: a result settles only its own call, and a
    # person prompt after assistant text settles everything (the session moved on).
    pending_tools: Set[str] = set()
    saw_assistant_text = False
    last_kind: Optional[str] = None
    last_ts: Optional[float] = None
    with open(path, "r", errors="replace") as handle:
        for line in handle:
            if '"type"' not in line:
                continue
            try:
                record = json.loads(line)
            except Exception:                        # noqa: BLE001 — a torn line is skipped
                continue
            rtype = record.get("type")
            if rtype not in ("user", "assistant", "attachment") or record.get("isSidechain"):
                continue
            ts = _epoch(record.get("timestamp"))
            if ts is not None:
                last_ts = ts if last_ts is None else max(last_ts, ts)
            if rtype == "attachment":
                for match in HDR.finditer(line):
                    headers.append(match.group(1))
                continue
            if rtype == "assistant":
                content = (record.get("message") or {}).get("content")
                if isinstance(content, list):
                    for block in content:
                        if not isinstance(block, dict):
                            continue
                        if block.get("type") == "tool_use":
                            tool_id = block.get("id")
                            pending_tools.add(str(tool_id) if tool_id
                                              else f"anonymous-{len(pending_tools)}")
                            last_kind = "tool_use"
                            if block.get("name") in ("Write", "Edit"):
                                match = HANDOFF_PATH.search(
                                    str((block.get("input") or {}).get("file_path") or ""))
                                if match:
                                    if match.group(1) not in headers:
                                        # A session that SAW the header before it wrote the
                                        # file loaded the handoff first: it is a successor
                                        # updating it, not its writer.
                                        written.append(match.group(1))
                        elif block.get("type") == "text" and str(block.get("text") or "").strip():
                            last_kind = "assistant"
                            saw_assistant_text = True
                continue
            # a user record: the raw line is scanned for a handoff header — a header
            # carried inside a tool_result (a Read result) counts as much as one typed.
            for match in HDR.finditer(line):
                headers.append(match.group(1))
            if "promptSource" in record:
                facts["has_prompt_source"] = True
            content = (record.get("message") or {}).get("content")
            is_result = False
            if isinstance(content, list):
                for block in content:
                    if isinstance(block, dict) and block.get("type") == "tool_result":
                        is_result = True
                        pending_tools.discard(str(block.get("tool_use_id") or ""))
            if is_result:
                last_kind = "tool_result"
                continue
            if record.get("promptSource") in ("typed", "queued"):
                facts["typed_prompts"] += 1
                if saw_assistant_text:
                    pending_tools.clear()
                last_kind = "person_prompt"
    facts["end_state"] = ("inside-a-tool-call" if pending_tools
                          else "unanswered-person-prompt" if last_kind == "person_prompt"
                          else None)
    facts["last_ts"] = last_ts
    facts["handoff_written"] = sorted(set(written))
    facts["handoff_headers"] = sorted(set(headers))
    return facts


def _load_cache(path: Path) -> Dict[str, Dict[str, Any]]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _save_cache(path: Path, cache: Dict[str, Dict[str, Any]]) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(json.dumps(cache, indent=1, sort_keys=True) + "\n")
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, path)
    os.chmod(path, 0o600)


def _list_transcripts(session_dir: Path) -> List[Path]:
    """The store's transcripts of one project. Listed with ``os.scandir`` on purpose:
    ``Path.glob`` swallows the OSError of a directory that cannot be read (pathlib
    catches it per selector), which turned a permission-denied listing into an empty
    one and marked every cached transcript gone. An OSError here (permission) means
    the directory cannot be read — the caller treats that as unreadable, never as
    empty."""
    return sorted(session_dir / entry.name for entry in os.scandir(session_dir)
                  if entry.name.endswith(".jsonl"))


def read_facts(threads_dir: Path, project_path: Path, root: Optional[Path],
               now: float, persist: bool = True,
               skip_unreadable: bool = False) -> Any:
    """The facts of every transcript of one project, cached. ``root`` is the session
    store root (None → the real one); ``threads_dir`` is where the cache lives.
    ``persist=False`` reads the cache and parses whatever is new but writes NOTHING
    and creates NOTHING — for a reader that does not hold the cache's lock (the
    finder): the hourly scan owns ``transcript-facts.json`` under its lock.

    ``skip_unreadable=True`` (the finder's mode) makes a transcript that cannot be
    opened or read SKIPPED instead of raising — one bad new file must not sink the
    project's other sessions every night — and the return value becomes the pair
    ``(facts, unreadable_count)``. The default stays strict: the scan refuses on an
    unreadable transcript, and nothing is marked ``gone`` or cached from it either
    way.

    Raises :class:`FactsUnreadable` when the store was not readable: a missing root,
    an unlistable project directory, a directory the cache still holds facts for that
    the store no longer shows, or (without ``skip_unreadable``) a transcript that
    cannot be opened or read. An unreadable read is not a zero reading."""
    store_root = Path(root) if root is not None else default_root()
    session_dir = store_root / session_slug(project_path)
    cache_path = threads_dir / FACTS_NAME
    try:
        cache = _load_cache(cache_path) if cache_path.exists() else {}
        store_present = store_root.is_dir()
        session_present = session_dir.exists()
    except OSError as exc:
        # The path checks themselves can hit EACCES (a store root with no search
        # permission): pathlib re-raises every errno except a few, and a bare
        # PermissionError here would sink the whole project scan instead of reading
        # as this store being unreadable.
        raise FactsUnreadable(
            f"the session store could not be inspected ({type(exc).__name__})") from exc
    prefix = str(session_dir) + os.sep
    if not store_present:
        raise FactsUnreadable("the session store root is missing")
    if not session_present:
        if any(key.startswith(prefix) for key in cache):
            # The cache still holds facts for a directory the store no longer shows:
            # the store vanished (or moved), it did not become empty.
            raise FactsUnreadable("the project's session directory is missing")
        # the project never had a session — the SAME shape as the full return below:
        # the bare list here made the finder's pair-unpacking raise on the first real
        # project without a session directory (found by a real dry run, 2026-12-07)
        return ([], 0) if skip_unreadable else []
    try:
        entries = _list_transcripts(session_dir)
    except OSError as exc:
        raise FactsUnreadable(
            f"the project's session directory cannot be listed ({type(exc).__name__})") \
            from exc
    facts_list: List[Dict[str, Any]] = []
    unreadable = 0
    changed = False
    for entry in entries:
        try:
            stat = entry.stat()
        except FileNotFoundError:
            continue                        # a rotation race: it was listed, now gone
        except OSError as exc:
            # The file is listed but cannot be measured: skipping it silently would
            # leave it present with no facts, and the session source would close its
            # thread with "the transcript is gone" — a close on an absent measurement.
            raise FactsUnreadable(
                f"a transcript cannot be measured ({type(exc).__name__})") from exc
        key = str(entry)
        cached = cache.get(key) if isinstance(cache.get(key), dict) else None
        if cached is not None and cached.get("size") == stat.st_size \
                and cached.get("mtime") == stat.st_mtime and cached.get("v") == FACTS_VERSION:
            facts_list.append(cached.get("facts") or {})
            continue
        try:
            facts = parse_transcript(entry)
        except OSError as exc:
            if skip_unreadable:
                # One transcript that cannot be opened is skipped and counted — the
                # project's other sessions are still returned. It is not cached, so
                # the next run measures it again.
                logger.warning("threads: a transcript could not be read (%s); skipped",
                               type(exc).__name__)
                unreadable += 1
                continue
            raise FactsUnreadable(
                f"a transcript cannot be read ({type(exc).__name__})") from exc
        facts["mtime"] = stat.st_mtime
        cache[key] = {"size": stat.st_size, "mtime": stat.st_mtime, "facts": facts,
                      "v": FACTS_VERSION}
        facts_list.append(facts)
        changed = True
    # A transcript the session store has since deleted keeps its cached facts (measured
    # 2026-12-06: the store reached back about 60 days — 1 of 11 763 transcripts was older): who wrote a handoff and who saw its header must outlive the
    # file, or every handoff older than the retention would read as "nobody took it up".
    # This runs only after a successful listing: "gone" means seen-to-be-absent.
    present = {str(entry) for entry in entries}
    for key, cached in cache.items():
        if key.startswith(prefix) and key not in present and isinstance(cached, dict):
            gone = dict(cached.get("facts") or {})
            gone["gone"] = True
            facts_list.append(gone)
    if changed and persist:
        try:
            _save_cache(cache_path, cache)
        except OSError as exc:
            logger.warning("threads: the transcript facts cache cannot be saved (%s)",
                           type(exc).__name__)
    if skip_unreadable:
        return facts_list, unreadable
    return facts_list
