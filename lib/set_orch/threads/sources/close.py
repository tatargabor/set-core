"""Source `close`: a fleet closing record that still carries open work.

Reads through :class:`~set_orch.fleet.close_record.CloseStore` (injectable) — no second
parser for a file another module owns. A record of this project whose ``open_work`` was
measured with at least one unticked task is a thread until the owner dismisses it or
resumes its session; both are the record's own states, read here, never re-derived.
A store that raises its unreadable error makes the source ``unreadable:missing`` — its
threads stay open.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Dict, List, Set

from .. import transcripts
from . import STORE_UNREADABLE, Finding, SourceResult, cut80, read, unreadable

logger = logging.getLogger(__name__)

CLOSE_EVIDENCE = "the closing record was dismissed or resumed"
GONE_EVIDENCE = "the record is no longer in the store"


def _open_work(record: Dict[str, Any]) -> Dict[str, Any]:
    open_work = record.get("open_work")
    value = open_work.get("value") if isinstance(open_work, dict) else None
    return value if isinstance(value, dict) else {}


#: A close writes its last records a moment after its own timestamp; later than this the
#: transcript's growth is somebody working in the session again.
RESUME_MARGIN_S = 120.0


def _resumed(record: Dict[str, Any], grown: Dict[str, float]) -> bool:
    """The closing record's store holds no resume marker (a resume goes through the roster
    restore), so "resumed" is measured: the closed session's transcript changed after the
    close."""
    try:
        closed_at = float(record.get("at") or 0)
    except (TypeError, ValueError):
        return False
    session = str(record.get("session_id") or "")
    return bool(session) and closed_at > 0 and grown.get(session, 0.0) > closed_at + RESUME_MARGIN_S


def collect(path: Path, name: str, open_threads: Dict[str, Dict[str, Any]],
            ctx: Any) -> SourceResult:
    if ctx.close_data is None or ctx.close_data == STORE_UNREADABLE:
        return unreadable("missing")
    closes, dismissed = ctx.close_data
    findings: List[Finding] = []
    evidence: Dict[str, str] = {}
    try:
        facts = ctx.facts()
    except transcripts.FactsUnreadable:
        # "Resumed" is measured on the transcript's growth; an unreadable transcript
        # read means it cannot be measured. The record is treated as NOT resumed —
        # it stays a thread; nothing closes on an absent measurement.
        facts = []
    grown = {str(f.get("session")): float(f.get("mtime") or 0) for f in facts
             if f.get("session") and not f.get("gone")}
    judged: Set[str] = set()
    for close_id, record in sorted((closes or {}).items()):
        if not isinstance(record, dict):
            logger.warning("threads: the close source saw a record of the wrong type (%s)",
                           type(record).__name__)
            return unreadable("shape-not-recognised")
        if str(record.get("project") or "") != name:
            continue
        judged.add(close_id)
        if close_id in (dismissed or {}) or _resumed(record, grown):
            evidence[close_id] = CLOSE_EVIDENCE
            continue
        work = _open_work(record)
        unticked = work.get("unticked")
        if isinstance(unticked, int) and unticked >= 1:
            change = work.get("change")
            what = f"open task(s) in change {change}" if change else "open task(s)"
            findings.append(Finding(
                source_key=close_id,
                title=cut80(f"close {close_id}: {unticked} {what}"),
                pointer=close_id,
                pointer_kind="id"))
        else:
            evidence[close_id] = CLOSE_EVIDENCE
    for tid, rec in open_threads.items():
        key = str(rec.get("source_key"))
        if any(f.source_key == key for f in findings):
            continue
        if key in judged:
            continue        # judged above on its own record; its line (if any) is set
        if key not in (closes or {}):
            # Only a record the store no longer holds may be called gone; one still
            # there but never judged (a registry rename moved it to another name) has
            # no line, and the merge keeps the thread.
            evidence[key] = GONE_EVIDENCE
    return read(findings, evidence)
