"""Source `mandate`: a work mandate that ended and was never continued.

Reads through :class:`~set_orch.fleet.mandate.MandateStore` (injectable, loaded once
per scan) — no second parser for a file another module owns. A ``work`` mandate of
this project whose ``ended`` record says the agent was cut off (any end reason except
``agent-done``, the agent's own claim that the work is over), at least
``threads.mandate_hours`` (default 1) hours and at most 30 days ago, is a thread when
it was NOT continued.

"Continued" is measured, never read from a marker (the same decision the close source
made, D3b): either a transcript of one of the mandate's ``session_ids`` changed more
than the close source's resume margin after the end, or a handoff written by one of
those sessions was taken up by another session — the handoff source's header test. A
mandate whose ``ended`` is null again was continued on a restored agent: no thread is
created for it, and an open thread closes on it only when a transcript of one of its
sessions changed after the thread's ``first_seen`` (a restored agent always writes
after that time) — the store's own normaliser also turns an ``ended`` value it cannot
read into null, and a shape the store hid must not close a thread.

The title carries the label, the end reason and the age; the closing record's measured
open work is appended when it exists. The mandate's GOAL text never enters the title,
a log line or the scan summary — it is the operator's own words and may name a client.
"""

from __future__ import annotations

import logging
import math
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from .. import transcripts
from . import STORE_UNREADABLE, Finding, SourceResult, days_setting, read, unreadable
from .close import RESUME_MARGIN_S

logger = logging.getLogger(__name__)

KEY_MANDATE_HOURS = "threads.mandate_hours"
DEFAULT_MANDATE_HOURS = 1.0
#: A mandate older than this is stale history, not open work (the store's own retention).
MAX_AGE_DAYS = 30.0
#: Hours from where on the title reports the age in days.
TITLE_DAYS_FROM_H = 48.0
TITLE_MAX = 120

CONTINUED_EVIDENCE = "the mandate was continued"
SESSION_EVIDENCE = "the session was continued"
HANDOFF_EVIDENCE = "a handoff of the session was taken up"
OLD_EVIDENCE = "ended more than 30 days ago"
GONE_EVIDENCE = "the record is no longer in the store"


def _open_work(ended: Dict[str, Any]) -> Dict[str, Any]:
    """The closing record's measured open work — the same wrapped shape the close
    source reads (``{"value": {...}}`` or ``{"unmeasured": ...}``)."""
    closing = ended.get("closing")
    if not isinstance(closing, dict):
        return {}
    open_work = closing.get("open_work")
    value = open_work.get("value") if isinstance(open_work, dict) else None
    return value if isinstance(value, dict) else {}


def _age_words(age_s: float) -> str:
    if age_s >= TITLE_DAYS_FROM_H * 3600.0:
        return f"{int(age_s // 86400)} d ago"
    return f"{int(age_s // 3600)} h ago"


def _title(mandate_id: str, record: Dict[str, Any], ended: Dict[str, Any],
           age_s: float) -> str:
    label = " ".join(str(record.get("label") or mandate_id).split())
    text = (f"{label}: ended ({ended.get('reason')}) {_age_words(age_s)}, "
            f"not continued")
    work = _open_work(ended)
    unticked = work.get("unticked")
    change = work.get("change")
    if isinstance(unticked, int) and not isinstance(unticked, bool) and unticked >= 1:
        # The count is named whenever the closing record measured it; the change name
        # is added when the record carries one (a count without a name is still a count).
        text += f" · {unticked} open task(s)" + (f" in {change}" if change else "")
    return text if len(text) <= TITLE_MAX else text[:TITLE_MAX - 1].rstrip() + "…"


def _sessions(facts: List[Dict[str, Any]]) -> Tuple[Dict[str, Set[str]], Dict[str, Set[str]]]:
    """(writers, seens): handoff id → the sessions that wrote it / saw its header —
    the handoff source's own maps and the same take-up test."""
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


def _continuation(session_ids: List[str], ended_at: float, grown: Dict[str, float],
                  writers: Dict[str, Set[str]], seens: Dict[str, Set[str]]) -> Optional[str]:
    """How the mandate was continued, or None. A transcript of one of its sessions
    changing after the end (the same measured resume as the close source) comes
    first; a handoff of one of its sessions taken up by another session second.
    ``writers`` and ``seens`` are handoff id → sessions (the handoff source's maps)."""
    for sid in session_ids:
        if grown.get(sid, 0.0) > ended_at + RESUME_MARGIN_S:
            return "session"
    ids = set(session_ids)
    written = {hid for hid, hid_writers in writers.items() if hid_writers & ids}
    for hid in sorted(written):
        if seens.get(hid, set()) - writers.get(hid, set()):
            return "handoff"
    return None


def collect(path: Path, name: str, open_threads: Dict[str, Dict[str, Any]],
            ctx: Any) -> SourceResult:
    if ctx.mandates is None or ctx.mandates == STORE_UNREADABLE:
        return unreadable("missing")
    try:
        facts = ctx.facts()
    except transcripts.FactsUnreadable:
        # Continuation is measured on the transcript facts; an unreadable read means
        # it was not measured. Nothing is created and nothing is closed on it.
        return unreadable("missing")
    hours = days_setting(ctx.get, KEY_MANDATE_HOURS, DEFAULT_MANDATE_HOURS)
    now = ctx.now()
    # All facts, including those of transcripts the store has since deleted: the
    # cached mtime of a gone transcript is a real measurement, and a session that
    # grew and was then deleted was still continued (the handoff maps below already
    # read gone facts for the same reason).
    grown = {str(f.get("session")): float(f.get("mtime") or 0) for f in facts
             if f.get("session")}
    writers, seens = _sessions(facts)
    findings: List[Finding] = []
    evidence: Dict[str, str] = {}
    for mandate_id, record in sorted((ctx.mandates or {}).items()):
        if not isinstance(record, dict):
            logger.warning("threads: the mandate source saw a record of the wrong type (%s)",
                           type(record).__name__)
            return unreadable("shape-not-recognised")
        if str(record.get("project") or "") != name:
            continue                                # the same field the close source uses
        if record.get("kind") != "work":
            continue
        ended = record.get("ended")
        if ended is None:
            # Not ended — or ended null again: the fleet continued it on a restored
            # agent. But the store's normaliser also turns an `ended` value it cannot
            # read into null, so "continued" is given only when a transcript of one
            # of the record's sessions changed after the thread's first_seen — a
            # restored agent always writes after that time. Otherwise no line, and
            # the merge keeps the thread.
            first_seen = min((float(r.get("first_seen") or 0)
                              for r in open_threads.values()
                              if str(r.get("source_key")) == mandate_id), default=0.0)
            session_ids = [s for s in record.get("session_ids") or []
                           if isinstance(s, str) and s]
            if first_seen > 0 and any(grown.get(sid, 0.0) > first_seen
                                      for sid in session_ids):
                evidence[mandate_id] = CONTINUED_EVIDENCE
            continue
        if not isinstance(ended, dict):
            return unreadable("shape-not-recognised")
        ended_at = ended.get("at")
        if not isinstance(ended_at, (int, float)) or not math.isfinite(ended_at) \
                or ended_at <= 0:
            logger.warning("threads: a mandate carries an ended record with no usable time (%s)",
                           mandate_id)
            return unreadable("shape-not-recognised")
        if ended.get("reason") == "agent-done":
            continue                                # the agent claimed the work is over
        age_s = now - ended_at
        if age_s > MAX_AGE_DAYS * 86400.0:
            evidence[mandate_id] = OLD_EVIDENCE
            continue
        if age_s < hours * 3600.0:
            continue                                # too recent to be lying around
        session_ids = [s for s in record.get("session_ids") or []
                       if isinstance(s, str) and s]
        how = _continuation(session_ids, ended_at, grown, writers, seens)
        if how == "session":
            evidence[mandate_id] = SESSION_EVIDENCE
            continue
        if how == "handoff":
            evidence[mandate_id] = HANDOFF_EVIDENCE
            continue
        findings.append(Finding(
            source_key=mandate_id,
            title=_title(mandate_id, record, ended, age_s),
            pointer=mandate_id,
            pointer_kind="id"))
    for tid, rec in open_threads.items():
        key = str(rec.get("source_key"))
        if any(f.source_key == key for f in findings):
            continue
        if key not in (ctx.mandates or {}):
            # Only a record the store no longer holds may be called gone; one still
            # there was judged on its own ended record above.
            evidence[key] = GONE_EVIDENCE
    return read(findings, evidence)
