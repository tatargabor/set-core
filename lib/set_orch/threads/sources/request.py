"""Source `request`: a request between projects that failed or is held too long.

Reads through :class:`~set_orch.fleet.engagement.EngagementStore` (injectable). An
engagement is a thread of the ASKER's project when it is ``failed`` no longer than
``threads.request_days`` (default 30) days ago, or ``held`` for more than 7 days —
whatever its hold mode (design's open question, decided: mode does not matter). The
title carries at most 80 characters of free text, and the thread closes when the
request was answered or withdrawn. A store that raises its unreadable error makes the
source ``unreadable:missing``.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Dict, List

from ...fleet.engagement import project_of
from . import STORE_UNREADABLE, Finding, SourceResult, cut80, days_setting, read, unreadable

logger = logging.getLogger(__name__)

KEY_REQUEST_DAYS = "threads.request_days"
DEFAULT_REQUEST_DAYS = 30.0
HELD_DAYS = 7.0

REQUEST_EVIDENCE = "the request was answered or withdrawn"
GONE_EVIDENCE = "the record is no longer in the store"
#: The states that really say the request came to an end the owner wanted.
DONE_STATES = ("answered", "withdrawn")
#: Every state this reader knows: anything else is a shape it does not recognise.
KNOWN_STATES = ("failed", "held") + DONE_STATES


def collect(path: Path, name: str, open_threads: Dict[str, Dict[str, Any]],
            ctx: Any) -> SourceResult:
    if ctx.engagements is None or ctx.engagements == STORE_UNREADABLE:
        return unreadable("missing")
    request_days = days_setting(ctx.get, KEY_REQUEST_DAYS, DEFAULT_REQUEST_DAYS)
    now = ctx.now()
    findings: List[Finding] = []
    evidence: Dict[str, str] = {}
    for engagement_id, record in sorted((ctx.engagements or {}).items()):
        if not isinstance(record, dict):
            logger.warning("threads: the request source saw a record of the wrong type (%s)",
                           type(record).__name__)
            return unreadable("shape-not-recognised")
        asker_project = project_of(str(record.get("asker") or ""))
        if asker_project != name:
            continue                                # a thread of the asker's project
        state = record.get("state")
        if state not in KNOWN_STATES:
            # A state outside the vocabulary is a shape error, not "nothing to say":
            # the thread would otherwise close on a default line (O5).
            logger.warning("threads: an engagement carries an unknown state (%s)",
                           engagement_id)
            return unreadable("shape-not-recognised")
        if state == "failed":
            closed_at = record.get("closed_at")
            if not isinstance(closed_at, (int, float)):
                # A failed engagement with no usable time is a shape the reader does
                # not recognise — not an answer, and not "gone" either.
                logger.warning("threads: a failed engagement carries no usable time (%s)",
                               engagement_id)
                return unreadable("shape-not-recognised")
            if now - closed_at <= request_days * 86400.0:
                subject = record.get("subject") or record.get("reason") or "no subject"
                findings.append(Finding(
                    source_key=engagement_id,
                    title=cut80(f"request to {record.get('project')}: {subject}"),
                    pointer=engagement_id,
                    pointer_kind="id"))
            else:
                evidence[engagement_id] = f"the failure is older than {int(request_days)} days"
        elif state == "held":
            opened_at = record.get("opened_at")
            if not isinstance(opened_at, (int, float)):
                # A held engagement with no usable time cannot be judged old or young:
                # a shape error, never a silent "not held long enough" whose thread
                # then closes on a default line (O5).
                logger.warning("threads: a held engagement carries no usable time (%s)",
                               engagement_id)
                return unreadable("shape-not-recognised")
            if now - opened_at > HELD_DAYS * 86400.0:
                subject = record.get("subject") or "held"
                findings.append(Finding(
                    source_key=engagement_id,
                    title=cut80(f"request to {record.get('project')}: {subject} (held)"),
                    pointer=engagement_id,
                    pointer_kind="id"))
        elif state in DONE_STATES:
            evidence[engagement_id] = REQUEST_EVIDENCE
    for tid, rec in open_threads.items():
        key = str(rec.get("source_key"))
        if any(f.source_key == key for f in findings):
            continue
        if key not in (ctx.engagements or {}):
            # Only a record the store no longer holds may be called gone; a record
            # still there was judged on its own state above.
            evidence[key] = GONE_EVIDENCE
    return read(findings, evidence)
