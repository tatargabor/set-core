"""The per-project `start-context` check: what a session REALLY starts with, measured from transcripts.

`start-load` counts the size of instruction files; it cannot see plugins, MCP connectors or
skill listings. Measured 2026-12-06: a session's start context grew from 80k to 93k tokens in
nine days through exactly those. This check reads the first assistant record of each recent
interactive transcript (`input + cache_read + cache_creation` tokens) and compares the median
of the last few days with the days before. Never `fail`s; the detail carries numbers only,
never a transcript path, a session id or any transcript text.
"""

from __future__ import annotations

import json
import logging
import os
import re
import statistics
from datetime import datetime, timedelta, timezone
from typing import List, Optional

logger = logging.getLogger(__name__)

CONFIG_BUDGET = "doctor_start_context_budget_tokens"
DEFAULT_BUDGET = 100_000
MIN_SESSIONS = 3
GROWTH_LIMIT = 0.08
MAX_LINES = 400

__all__ = ["slug", "measure", "check", "CONFIG_BUDGET", "DEFAULT_BUDGET"]


def slug(tree: str) -> str:
    """Claude Code's project directory name: every non-alphanumeric character becomes `-`."""
    return re.sub(r"[^A-Za-z0-9]", "-", os.path.abspath(tree))


def _parse_ts(raw) -> Optional[datetime]:
    try:
        return datetime.fromisoformat(str(raw).replace("Z", "+00:00")).astimezone(timezone.utc)
    except (TypeError, ValueError):
        return None


def _first_session(path: str):
    """(start tokens, session datetime) from the first usable assistant record, else None."""
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            for index, line in enumerate(handle):
                if index >= MAX_LINES:
                    return None
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(rec, dict) or rec.get("type") != "assistant":
                    continue
                message = rec.get("message")
                usage = message.get("usage") if isinstance(message, dict) else None
                if not isinstance(usage, dict):
                    continue
                if rec.get("entrypoint") != "cli":
                    return None
                when = _parse_ts(rec.get("timestamp"))
                if when is None:
                    return None
                tokens = sum(int(usage.get(k) or 0) for k in
                             ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))
                return tokens, when
    except (OSError, TypeError, ValueError) as exc:
        logger.debug("start-context: transcript unreadable (%s)", type(exc).__name__)
    return None


def measure(tree: str, *, now: Optional[datetime] = None, days_recent: int = 3,
            days_before: int = 11, home: Optional[str] = None) -> dict:
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    home = home or os.path.expanduser("~")
    folder = os.path.join(home, ".claude", "projects", slug(tree))
    recent_from = now - timedelta(days=days_recent)
    before_from = recent_from - timedelta(days=days_before)
    recent: List[int] = []
    before: List[int] = []
    try:
        names = [n for n in os.listdir(folder) if n.endswith(".jsonl")]
    except OSError:
        names = []
    for entry in names:
        path = os.path.join(folder, entry)
        try:
            if not os.path.isfile(path):
                continue
            mtime = datetime.fromtimestamp(os.path.getmtime(path), timezone.utc)
        except OSError:
            continue
        if mtime < before_from:
            continue
        found = _first_session(path)
        if found is None:
            continue
        tokens, when = found
        if recent_from <= when <= now:
            recent.append(tokens)
        elif before_from <= when < recent_from:
            before.append(tokens)
    med = lambda xs: statistics.median(xs) if xs else None  # noqa: E731
    return {"recent_median": med(recent), "recent_n": len(recent),
            "before_median": med(before), "before_n": len(before)}


def _budget() -> int:
    try:
        from set_orch import local_config
        raw = local_config.get(CONFIG_BUDGET)
    except Exception:  # noqa: BLE001 — a doctor check must not die on config
        raw = None
    try:
        value = int(raw) if raw is not None else DEFAULT_BUDGET
    except (TypeError, ValueError):
        logger.warning("start-context: local config %s=%r is not a number; using %d",
                       CONFIG_BUDGET, raw, DEFAULT_BUDGET)
        value = DEFAULT_BUDGET
    return value if value > 0 else DEFAULT_BUDGET


_FIX = ("the start context is what every call re-reads: look for a new plugin, connector or "
        "always-loaded rule; fleet-started sessions can drop unused plugins and connectors with the "
        "fleet_start_disabled_plugins / fleet_start_denied_mcp_servers keys of set-config")


def check(name: str, tree: str, *, budget: Optional[int] = None, home: Optional[str] = None,
          now: Optional[datetime] = None):
    from set_doctor.checks import Check

    budget = _budget() if budget is None else budget
    m = measure(tree, now=now, home=home)
    if m["recent_n"] < MIN_SESSIONS:
        return Check("project", "start-context", "skip",
                     f"only {m['recent_n']} interactive session(s) in the last 3 days, need {MIN_SESSIONS}")
    recent, before = m["recent_median"], m["before_median"]
    detail = f"start context {recent / 1000:.1f}k tokens (median of {m['recent_n']} sessions, last 3 days)"
    growth = None
    if before is not None and m["before_n"] >= MIN_SESSIONS:
        growth = (recent - before) / before if before else None
        detail += f"; {before / 1000:.1f}k the 11 days before"
        if growth is not None:
            detail += f" ({growth * 100:+.1f} %)"
        detail += f", {m['before_n']} sessions"
    detail += f", budget {budget / 1000:.1f}k"
    if recent > budget or (growth is not None and growth > GROWTH_LIMIT):
        return Check("project", "start-context", "warn", detail, _FIX)
    return Check("project", "start-context", "ok", detail)
