"""Whether a line stands half-written in a terminal somebody types into from the dashboard.

Every key pressed in a dashboard terminal passes through this process on its way to the agent, so what
came after the last Enter is known here without asking the terminal. Before a line is typed into an
agent's terminal by a program, this says whether it would run into the person's own.

It counts characters and keeps none. It leans to "there is one": a deleted word leaves the count too
high. It misses an earlier line recalled with the up key and left unsent, a line from before this
process started, and one typed outside the dashboard. Counting the up key was left out, because a
terminal turns the mouse wheel into it.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from typing import Dict, Optional, Set

logger = logging.getLogger(__name__)

_PASTE = re.compile(r"\x1b\[200~(.*?)\x1b\[201~", re.S)
#: Cursor keys, mouse and focus reports, and the terminal's own answers: they write nothing.
_CONTROL = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|O.|[\]P][^\x07\x1b]*(?:\x07|\x1b\\)|.)?", re.S)
#: Left, Home, Ctrl-A and Ctrl-B: a Backspace after one of them may delete nothing.
_LEFTWARD = re.compile(r"\x1b(?:\[|O)[DH]|[\x01\x02]")
#: Enter, Ctrl-C and Ctrl-U each leave an empty line.
_EMPTIES = "\r\x03\x15"
#: Grace margin when comparing draft timestamp against transcript `last_prompt_submitted_at`.
_STALE_SLACK_SECONDS = 2.0

_lock = threading.Lock()
_pending: Dict[str, int] = {}
_moved: Set[str] = set()
_updated_at: Dict[str, float] = {}


def feed(label: str, data: bytes, *, now: Optional[float] = None) -> None:
    """What the person typed into this terminal just now."""
    text = data.decode("utf-8", errors="ignore")
    text = _CONTROL.sub("", _LEFTWARD.sub("\x01", _PASTE.sub(lambda m: "x" * len(m.group(1)), text)))
    ts = time.time() if now is None else now
    with _lock:
        count = _pending.get(label, 0)
        for char in text:
            if char in _EMPTIES:
                count = 0
                _moved.discard(label)
            elif char == "\x01":
                _moved.add(label)
            elif char in "\x7f\x08":
                count = count if label in _moved else max(0, count - 1)
            elif char == "\n" or char.isprintable():   # Ctrl+J is a new line in the text, not the end of it
                count += 1
        if bool(count) != (label in _pending):
            logger.debug("fleet drafts: %s half-written line: %s", label, bool(count))
        if count:
            _pending[label] = count
            if text:
                _updated_at[label] = ts
        else:
            _pending.pop(label, None)
            _updated_at.pop(label, None)


def clear(label: str) -> None:
    """Drop any tracked draft for `label` (e.g. after `owner_type` or `owner_interrupt` submits)."""
    with _lock:
        _pending.pop(label, None)
        _moved.discard(label)
        _updated_at.pop(label, None)


def stands(
    label: str,
    *,
    last_prompt_submitted_at: Optional[float] = None,
) -> bool:
    """Whether an unsent half-written line still stands in `label`'s terminal.

    When `last_prompt_submitted_at` (absolute epoch of the newest submitted prompt entry in the
    transcript tail, excluding queued entries, Esc interrupts, and `AskUserQuestion`/tool results)
    is strictly newer than the last dashboard keystroke plus a short slack, the tracked draft has
    already been submitted (for example via a relay continuation) and is cleared. Comparing two
    absolute timestamps keeps the check immune to cached listing rows.
    """
    with _lock:
        if label not in _pending:
            return False
        if isinstance(last_prompt_submitted_at, (int, float)) and not isinstance(last_prompt_submitted_at, bool):
            updated = _updated_at.get(label)
            if updated is not None and float(last_prompt_submitted_at) - updated > _STALE_SLACK_SECONDS:
                _pending.pop(label, None)
                _moved.discard(label)
                _updated_at.pop(label, None)
                logger.info(
                    "fleet drafts: %s cleared stale draft (prompt_submitted_at=%.1f > updated_at=%.1f)",
                    label, float(last_prompt_submitted_at), updated,
                )
                return False
        return True
