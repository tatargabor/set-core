"""Whether a line stands half-written in a terminal somebody types into from the dashboard.

Every key pressed in a dashboard terminal passes through this process on its way to the agent, so what
came after the last Enter is known here without asking the terminal. Before a line is typed into an
agent's terminal by a program, this says whether it would run into the person's own.

It counts characters and keeps none. The careful direction is "there is one": what it cannot follow (a
cursor moved, a word deleted) leaves the count too high, never too low. It knows nothing from before
this process started, nor of a terminal opened outside the dashboard.
"""

from __future__ import annotations

import re
import threading
from typing import Dict

_PASTE = re.compile(r"\x1b\[200~(.*?)\x1b\[201~", re.S)
#: Cursor keys, mouse and focus reports, and the terminal's own answers: they write nothing.
_CONTROL = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|O.|[\]P][^\x07\x1b]*(?:\x07|\x1b\\)|.)?", re.S)
#: Enter, Ctrl-C and Ctrl-U each leave an empty line.
_EMPTIES = "\r\n\x03\x15"

_lock = threading.Lock()
_pending: Dict[str, int] = {}


def feed(label: str, data: bytes) -> None:
    """What the person typed into this terminal just now."""
    text = data.decode("utf-8", errors="ignore")
    text = _CONTROL.sub("", _PASTE.sub(lambda m: "x" * len(m.group(1)), text))
    with _lock:
        count = _pending.get(label, 0)
        for char in text:
            if char in _EMPTIES:
                count = 0
            elif char in "\x7f\x08":
                count = max(0, count - 1)
            elif char.isprintable():
                count += 1
        if count:
            _pending[label] = count
        else:
            _pending.pop(label, None)


def stands(label: str) -> bool:
    with _lock:
        return label in _pending
