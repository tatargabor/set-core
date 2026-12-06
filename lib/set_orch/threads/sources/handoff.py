"""Source `handoff`: a handoff file no other session took up.

A file ``.set/handoff/<ID>--<slug>.md`` (ID ``<MMDD>-<4 hex>``, the handoff skill's own
format) older than ``threads.handoff_days`` (default 3) days is a thread when its
HEADER line — ``HANDOFF: … ID: <id>`` — appears in no ``user`` or ``attachment`` record
of any session of the project other than the sessions that wrote the file.

The header test is the measured one (design D3): two easier tests were measured wrong
and are held in the unit tests. A plain ``ls`` of the handoff folder puts every file
NAME into a session (a tool_result) without its header — that is not a take-up. A
header arriving through a ``SessionStart`` hook injection (an ``attachment`` record of
a session that never called ``Read``) IS a take-up: any carrier counts.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any, Dict, List, Set, Tuple

from .. import transcripts
from . import Finding, SourceResult, days_setting, read, unreadable

logger = logging.getLogger(__name__)

KEY_HANDOFF_DAYS = "threads.handoff_days"
DEFAULT_HANDOFF_DAYS = 3.0

HANDOFF_DIR = ".set/handoff"
#: `<ID>--<slug>.md` with the skill's ID format `<MMDD>-<4 hex>`.
FILE_NAME = re.compile(r"^(\d{4}-[0-9a-f]{4})--(.+)\.md$")


def _sessions(facts: List[Dict[str, Any]]) -> Tuple[Dict[str, Set[str]], Dict[str, Set[str]]]:
    """(writers, seens): handoff id → the sessions that wrote it / saw its header."""
    writers: Dict[str, Set[str]] = {}
    seens: Dict[str, Set[str]] = {}
    for item in facts:
        session = str(item.get("session") or "")
        if not session:
            continue
        for hid in item.get("handoff_written") or []:
            writers.setdefault(hid, set()).add(session)
        for hid in item.get("handoff_headers") or []:
            seens.setdefault(hid, set()).add(session)
    return writers, seens


def _is_open(open_threads: Dict[str, Dict[str, Any]], hid: str) -> bool:
    return any(str(rec.get("source_key")) == hid for rec in open_threads.values())


def collect(path: Path, name: str, open_threads: Dict[str, Dict[str, Any]],
            ctx: Any) -> SourceResult:
    if not path.is_dir():
        return unreadable("missing")
    days = days_setting(ctx.get, KEY_HANDOFF_DAYS, DEFAULT_HANDOFF_DAYS)
    now = ctx.now()
    handoff_root = path / HANDOFF_DIR
    files: Dict[str, Tuple[Path, str, float]] = {}
    try:
        if handoff_root.is_dir():
            for entry in sorted(handoff_root.iterdir()):
                match = FILE_NAME.match(entry.name)
                if not match or not entry.is_file():
                    continue
                try:
                    mtime = entry.stat().st_mtime
                except OSError:
                    continue
                files[match.group(1)] = (entry, match.group(2), mtime)
    except OSError as exc:
        logger.warning("threads: the handoff source could not list a directory (%s)",
                       type(exc).__name__)
        return unreadable("missing")
    try:
        facts = ctx.facts()
    except transcripts.FactsUnreadable:
        # The session store was not readable: whether anybody took a handoff up was
        # not measured, so no thread may close and no writer is invented.
        return unreadable("missing")
    writers, seens = _sessions(facts)
    findings: List[Finding] = []
    evidence: Dict[str, str] = {}
    unjudged = 0
    for hid, (entry, slug, mtime) in files.items():
        age_days = (now - mtime) / 86400.0
        if age_days <= days:
            continue                                # too young: no thread, nothing closed
        if seens.get(hid, set()) - writers.get(hid, set()):
            evidence[hid] = "the handoff's header entered another session"
        elif not writers.get(hid) and not _is_open(open_threads, hid):
            # No session that wrote this file is known: it was written before the session
            # store's reach, so whether anybody took it up cannot be measured. Measured
            # 2026-12-06: without this rule 217 of 237 handoff threads were files older
            # than 31 days, on a store reaching back about 60. Not judged is not "nobody
            # took it up".
            unjudged += 1
        else:
            findings.append(Finding(
                source_key=hid,
                title=f"handoff {slug}: nobody took it up for {int(age_days)} days",
                pointer=f"{HANDOFF_DIR}/{entry.name}",
                pointer_kind="file"))
    for tid, rec in open_threads.items():
        key = str(rec.get("source_key"))
        if any(f.source_key == key for f in findings) or key in evidence:
            continue
        evidence[key] = ("the handoff file was rewritten" if key in files
                         else "the handoff file is gone")
    if unjudged:
        logger.info("threads: handoff source left %d file(s) unjudged (no writer session known)",
                    unjudged)
    return read(findings, evidence)
