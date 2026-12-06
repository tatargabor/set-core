"""Source `session`: a person-driven session that was cut off.

A transcript of the project with two or more prompts whose ``promptSource`` is
``typed`` or ``queued`` (design D4 — counting any two prompts let SDK-driven runs in),
quiet for at least 24 hours and at most 30 days, whose end state is ``inside a tool
call`` (an assistant ``tool_use`` with no later ``tool_result``) or ``unanswered person
prompt`` (the last relevant record is the person's prompt). A transcript whose prompts
are all ``sdk`` produces nothing.

If a project has transcripts and NONE of their user records carries a ``promptSource``
key at all, the transcript format is not the one this reads: the source reports
``unreadable:shape-not-recognised`` instead of counting zero (design's stated limit).
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Dict, List

from .. import transcripts
from . import Finding, SourceResult, read, unreadable

logger = logging.getLogger(__name__)

MIN_QUIET_DAYS = 1.0
MAX_QUIET_DAYS = 30.0

END_STATES = ("inside-a-tool-call", "unanswered-person-prompt")
END_WORDS = {"inside-a-tool-call": "inside a tool call",
             "unanswered-person-prompt": "on an unanswered prompt"}


def _age(item: Dict[str, Any], now: float) -> float:
    base = item.get("last_ts")
    if not isinstance(base, (int, float)) or base <= 0:
        base = item.get("mtime")
    if not isinstance(base, (int, float)) or base <= 0:
        return -1.0
    return (now - base) / 86400.0


def collect(path: Path, name: str, open_threads: Dict[str, Dict[str, Any]],
            ctx: Any) -> SourceResult:
    if not path.is_dir():
        return unreadable("missing")
    try:
        facts = ctx.facts()
    except transcripts.FactsUnreadable:
        # The session store was not readable: zero facts were not measured, so no
        # transcript may be judged gone and no thread may close.
        return unreadable("missing")
    if facts and not any(item.get("has_prompt_source") for item in facts):
        return unreadable("shape-not-recognised")
    now = ctx.now()
    findings: List[Finding] = []
    by_session = {str(item.get("session") or ""): item for item in facts}
    for item in facts:
        end_state = item.get("end_state")
        if item.get("gone"):
            continue                    # cached facts of a transcript the store deleted
        if item.get("typed_prompts", 0) < 2 or end_state not in END_STATES:
            continue
        age_days = _age(item, now)
        if not (MIN_QUIET_DAYS <= age_days <= MAX_QUIET_DAYS):
            continue
        session = str(item.get("session") or "")
        findings.append(Finding(
            source_key=session,
            title=f"session ended {END_WORDS[end_state]}, {int(age_days)} days ago",
            pointer=session,
            pointer_kind="id"))
    evidence: Dict[str, str] = {}
    for tid, rec in open_threads.items():
        key = str(rec.get("source_key"))
        if any(f.source_key == key for f in findings):
            continue
        item = by_session.get(key)
        if item is None or item.get("gone"):
            evidence[key] = "the transcript is gone"
            continue
        age_days = _age(item, now)
        if age_days > MAX_QUIET_DAYS:
            evidence[key] = "quiet for more than 30 days"
        else:
            # under 24 hours, or its end state is no longer a cut-off: it moved on
            evidence[key] = "the session grew"
    return read(findings, evidence)
