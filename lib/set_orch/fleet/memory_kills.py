"""Which agents the system stopped, wholly or in part, because memory ran out (B-411).

Two different killers write to the user journal, under fixed message ids:

- `systemd-oomd` kills the processes of a unit when the user service stays under memory pressure.
  The unit it picks is not always the one that caused the pressure (measured 2026-12-24: one of the
  two agents it killed had nothing to do with the runaway process), and the other agent was gone
  only after the last of several such kills, a minute after the first.
- the kernel kills ONE process of a scope that reached its own bound (`scopes.AGENT_LIMITS`).
  The agent normally goes on; the command it was running does not.

The journal is read rather than `systemctl show`: a scope started with `--collect` is forgotten
the moment it ends, so its `Result` is gone before anybody can ask.

Only unit names, times and the killer are read; no command line and no session content.
"""

from __future__ import annotations

import json
import logging
import shutil
import subprocess
import threading
import time
from typing import Dict, List, Mapping, NamedTuple, Optional, Sequence

from .scopes import SCOPE_PREFIX, UNIT_SUFFIX

logger = logging.getLogger(__name__)

OOMD, KERNEL = "systemd-oomd", "kernel"
#: SD_MESSAGE_UNIT_OOMD_KILL and SD_MESSAGE_UNIT_OUT_OF_MEMORY (systemd's sd-messages.h).
MESSAGE_IDS = {"d989611b15e44c9dbf31e3c81256e4ed": OOMD, "fe6faa94e7774663a0da52717891d8ef": KERNEL}

WINDOW_SECONDS = 24 * 3600.0
CACHE_SECONDS = 5.0
#: An agent seen alive after a kill outlived it. The listing it was seen in may be this old.
ALIVE_SLACK_SECONDS = 10.0
#: How long before the end a kill may lie when nobody knows when the agent was last seen alive (the
#: dashboard restarted in between). Shorter for the kernel's: the agent usually outlives that one.
CAUSE_SECONDS = {OOMD: 900.0, KERNEL: 90.0}
#: And when it is known: above the 300 s sweep that notices an end, and no more. A scope lives on
#: while a command the agent left behind runs, and that command's kill did not end the agent.
NOTICED_SECONDS = 600.0


class Kill(NamedTuple):
    at: float
    by: str


_lock = threading.Lock()
_cache: Optional[tuple] = None  # (read at, answer)
_failing = False  # this is polled: an unreadable journal is said once, not on every read


def parse(text: str) -> Dict[str, List[Kill]]:
    """`{unit: [Kill, …]}`, oldest first, for the framework's own agent scopes only."""
    found: Dict[str, List[Kill]] = {}
    for line in text.splitlines():
        try:
            entry = json.loads(line)
            unit, by = entry["USER_UNIT"], MESSAGE_IDS[entry["MESSAGE_ID"]]
            at = int(entry["__REALTIME_TIMESTAMP"]) / 1e6
        except (ValueError, KeyError, TypeError):
            continue
        if isinstance(unit, str) and unit.startswith(SCOPE_PREFIX) and unit.endswith(UNIT_SUFFIX):
            found.setdefault(unit, []).append(Kill(at, by))
    for kills in found.values():
        kills.sort()
    return found


def recent(*, fresh: bool = False) -> Optional[Dict[str, List[Kill]]]:
    """The kills of the last day by unit, or None when the journal could not be read."""
    global _cache, _failing
    now = time.monotonic()
    with _lock:
        if not fresh and _cache is not None and now - _cache[0] < CACHE_SECONDS:
            return _cache[1]
    answer: Optional[Dict[str, List[Kill]]] = None
    problem = None
    if shutil.which("journalctl"):
        try:
            proc = subprocess.run(
                ["journalctl", "--user", "--no-pager", "-o", "json",
                 "--output-fields=MESSAGE_ID,USER_UNIT",
                 "--since", f"@{int(time.time() - WINDOW_SECONDS)}",
                 *(f"MESSAGE_ID={mid}" for mid in MESSAGE_IDS)],
                capture_output=True, text=True, timeout=5)
            if proc.returncode == 0:
                answer = parse(proc.stdout)
            else:
                problem = f"journalctl exited {proc.returncode}"
        except (OSError, subprocess.SubprocessError) as exc:
            problem = type(exc).__name__
    if problem and not _failing:
        logger.warning("fleet memory kills: the journal could not be read (%s)", problem)
    with _lock:
        _failing = problem is not None
        _cache = (now, answer)
    return answer


def cause_of_end(kills: Sequence[Kill], *, started_at: Optional[float], ended_at: float,
                 alive_at: Optional[float] = None) -> Optional[Kill]:
    """The kill that explains why an agent found gone at `ended_at` is gone, or None.

    `ended_at` is when somebody noticed, up to a sweep (300 s) after the end, so the kill is measured
    against `alive_at`, the last time the agent was seen: one before that did not end it.
    """
    for kill in reversed(kills):
        if kill.at > ended_at or (started_at is not None and kill.at < started_at):
            continue
        limit = CAUSE_SECONDS[kill.by] if alive_at is None else NOTICED_SECONDS
        if ended_at - kill.at <= limit and (alive_at is None or kill.at >= alive_at - ALIVE_SLACK_SECONDS):
            return kill
    return None


def last_since(kills: Optional[Mapping[str, Sequence[Kill]]], unit: Optional[str],
               started_at: Optional[float]) -> Optional[Kill]:
    """The latest kill inside a RUNNING agent's scope since that agent started, or None.

    A unit name is reused when an agent is brought back, so an earlier life's kill is left out;
    with no start time to compare, nothing is claimed.
    """
    if not kills or not unit or started_at is None:
        return None
    return next((k for k in reversed(kills.get(unit) or []) if k.at >= started_at), None)
