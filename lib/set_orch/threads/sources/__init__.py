"""The source side of the thread scan: findings and read states, per project.

Every source is a function ``collect(path, name, open_threads, ctx)`` returning a
:class:`SourceResult`: whether the source could be read at all, the findings it holds
right now, and — for the threads of this source that are open but were NOT found —
the evidence line that closes them ``by-trace``. A source that is ``unreadable`` or
``off`` changes no thread at all; the fail direction keeps threads open, never closes
them on a measurement that did not happen.

The source modules are imported by the CLI (not here) so that this package's data
shapes carry no import cycle.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

#: The read states. An unreadable reason is one of the fixed set: missing,
#: not-a-repository, git-failed, shape-not-recognised, timeout.
REASONS = ("missing", "not-a-repository", "git-failed", "shape-not-recognised", "timeout")

#: Sentinel for a store that raised its unreadable error.
STORE_UNREADABLE = "store-unreadable"


@dataclass
class Finding:
    """One thread a source holds right now. ``pointer_kind`` is ``file`` (a path
    relative to the project) or ``id`` (a record or session id)."""
    source_key: str
    title: str
    pointer: str
    pointer_kind: str = "id"


@dataclass
class SourceResult:
    state: str                                       # "read" | "unreadable:<reason>"
    findings: List[Finding] = field(default_factory=list)
    evidence: Dict[str, str] = field(default_factory=dict)


def unreadable(reason: str) -> SourceResult:
    assert reason in REASONS, reason
    return SourceResult(f"unreadable:{reason}")


def read(findings: List[Finding], evidence: Dict[str, str]) -> SourceResult:
    return SourceResult("read", findings, evidence)


@dataclass
class Ctx:
    """What a source may touch — every outside seam injectable. ``facts`` is a lazy
    provider of this project's transcript facts (shared by handoff, session and
    mandate, read at most once per scan). ``close_data`` is ``(closes, dismissed)`` or
    the STORE_UNREADABLE sentinel; ``engagements`` and ``mandates`` are the store maps
    or the sentinel."""
    get: Callable[..., Any]
    git: Callable[[List[str], Path], Tuple[int, str, Optional[str]]]
    now: Callable[[], float]
    facts: Callable[[], List[Dict[str, Any]]]
    close_data: Any = None
    engagements: Any = None
    mandates: Any = None


def days_setting(get: Callable[..., Any], key: str, default: float) -> float:
    """A numeric local setting (``threads.*_days``) with the default on garbage."""
    raw = get(key)
    try:
        value = float(raw)
    except (TypeError, ValueError):
        if raw not in (None, ""):
            logger.warning("threads: %s is not a number; using %s", key, default)
        return default
    return value if value > 0 else default


def cut80(text: str) -> str:
    """One line, at most 80 characters — a title must not copy longer free text."""
    text = " ".join(str(text).split())
    return text if len(text) <= 80 else text[:79].rstrip() + "…"
