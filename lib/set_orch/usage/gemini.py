"""The Antigravity / Gemini plan as a usage source, measured through `agy usage --json`.

The machine runs interactive agents on the operator's Google AI Ultra quota via
the first-party `agy` CLI. Its five-hour and weekly rolling quotas are the ones
that stop Gemini work, so they belong on the same fleet header strip as the
claude.ai accounts, GLM, and ChatGPT.

## The upstream, measured 2026-12-10

`agy usage --json` exits 0 and prints a JSON document whose `status` is
`"SUCCESS"` and whose `command.data.groups[]` carries quota groups:

- `"Gemini Models"` — the primary Gemini quota, with `5h` and `weekly` buckets
  carrying `remaining_fraction` (`0.0..1.0`) and `reset_time` (ISO-8601 UTC).
- `"Claude and GPT models"` — the third-party model quota on the same account,
  carrying its own `5h` and `weekly` buckets; emitted with `WindowScope` so the
  compact header draws the primary Gemini pair while tooltips and the expanded
  detail carry every bucket.

`agy` reports **remaining** fraction rather than consumed percentage, so
consumption is `(1 - remaining_fraction) * 100`, clamped to `0..100`. A missing
or non-numeric `remaining_fraction` stays `None` (unmeasured) — never `0.0`.

## Severity is banded here, because the upstream states none

Exactly as in `glm.py` and `astra.py`, with the same `WARNING_PERCENT` (70 %)
and `CRITICAL_PERCENT` (90 %) constants so one screen teaches one reading.

## Absent binary is no account, not an unreachable one

A machine without `agy` installed has no Gemini/Antigravity account to measure,
so discovery returns `[]` rather than a placeholder row that would render as
broken.
"""

from __future__ import annotations

import json
import logging
import math
import os
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .accounts import Account
from .client import (
    OUTCOME_MEASURED,
    OUTCOME_UNMEASURED,
    OUTCOME_UNREACHABLE,
    AccountUsage,
    UsageWindow,
    WindowScope,
    _as_float,
)

logger = logging.getLogger(__name__)

__all__ = [
    "ACCOUNT_NAME",
    "CRITICAL_PERCENT",
    "KIND_GEMINI",
    "WARNING_PERCENT",
    "GeminiUsageClient",
    "discover_gemini_account",
    "find_agy_binary",
]

KIND_GEMINI = "gemini"
ACCOUNT_NAME = "Gemini"

GROUP_SESSION = "session"
GROUP_WEEKLY = "weekly"

#: The same band `glm.py` and `astra.py` use when the upstream states no
#: severity of its own. One pair of thresholds across the strip.
WARNING_PERCENT = 70.0
CRITICAL_PERCENT = 90.0

#: Window name -> (canonical group, length in seconds).
_WINDOW_MAP: Dict[str, Tuple[str, int]] = {
    "5h": (GROUP_SESSION, 5 * 3600),
    "weekly": (GROUP_WEEKLY, 7 * 24 * 3600),
}

#: Display order within a group so the 5h bar sits left of the 7d bar, matching
#: Claude, GLM, and ChatGPT (`agy usage --json` lists weekly before 5h).
_GROUP_ORDER = {GROUP_SESSION: 0, GROUP_WEEKLY: 1}

_TIMEOUT = 20


def find_agy_binary(binary: Optional[str] = None, path: Optional[str] = None) -> Optional[str]:
    """Locate an executable `agy` binary, or None when it is not installed."""
    if binary is not None:
        candidate = Path(binary)
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
        return shutil.which(binary, path=path)

    found = shutil.which("agy", path=path)
    if found:
        return found
    if path is None:
        local_bin = Path.home() / ".local" / "bin" / "agy"
        if local_bin.is_file() and os.access(local_bin, os.X_OK):
            return str(local_bin)
    return None


def discover_gemini_account(binary: Optional[str] = None) -> List[Account]:
    """The Gemini/Antigravity account, if this machine has the `agy` CLI.

    An absent binary is NOT an account and NOT a warning: this runs once a
    minute, and a machine that has never installed `agy` would otherwise warn
    forever. Debug level, and an empty list — the same shape `glm.py` and
    `astra.py` use.
    """
    exe = find_agy_binary(binary=binary)
    if not exe:
        logger.debug("no Gemini account: agy binary not found")
        return []
    account = Account(name=ACCOUNT_NAME, kind=KIND_GEMINI, credential="")
    setattr(account, "binary", exe)
    return [account]


class GeminiUsageClient:
    """Reads the Antigravity / Gemini account's rolling windows via `agy usage --json`.

    `transport` exists for tests, as in the sibling clients: a fake that records
    the invoked binary/command asserts the exact CLI contract without running a
    live subprocess.
    """

    def __init__(self, transport=None):
        self._transport = transport or self._default_transport

    # ---- transport -------------------------------------------------------

    def _default_transport(self, binary: str) -> Optional[Any]:
        cmd = [binary, "usage", "--json"]
        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=_TIMEOUT,
            )
            if result.returncode == 0 and result.stdout.strip():
                return json.loads(result.stdout)
            logger.debug("agy usage exited %s", result.returncode)
        except (subprocess.TimeoutExpired, json.JSONDecodeError, FileNotFoundError, OSError) as exc:
            logger.debug("agy usage transport failed: %s", type(exc).__name__)
        return None

    # ---- upstream shape --------------------------------------------------

    @staticmethod
    def _resets_at(value: Any) -> Optional[str]:
        """ISO-8601 UTC timestamp string, or None when absent or unparseable."""
        if not isinstance(value, str) or not value.strip():
            return None
        text = value.strip()
        iso = text[:-1] + "+00:00" if text.endswith("Z") else text
        try:
            moment = datetime.fromisoformat(iso)
        except ValueError:
            return None
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        return moment.astimezone(timezone.utc).isoformat()

    @staticmethod
    def _utilization(remaining_fraction: Any) -> Optional[float]:
        """Convert remaining fraction (0..1) into consumed percent (0..100)."""
        rem = _as_float(remaining_fraction)
        if rem is None or not math.isfinite(rem):
            return None
        consumed = (1.0 - rem) * 100.0
        return round(max(0.0, min(100.0, consumed)), 2)

    @staticmethod
    def _severity(utilization: Optional[float]) -> Optional[str]:
        if utilization is None:
            return None
        if utilization >= CRITICAL_PERCENT:
            return "critical"
        if utilization >= WARNING_PERCENT:
            return "warning"
        return None

    @staticmethod
    def _group_and_length(bucket: Dict[str, Any]) -> Tuple[str, Optional[int]]:
        window = bucket.get("window")
        if isinstance(window, str) and window in _WINDOW_MAP:
            return _WINDOW_MAP[window]
        fallback = window or bucket.get("id") or "unknown"
        return (str(fallback), None)

    @staticmethod
    def _is_primary_group(group_name: str, index: int, total_groups: int) -> bool:
        if "gemini" in group_name.lower():
            return True
        return total_groups == 1 and index == 0

    def _parse(self, account: Account, document: Any) -> AccountUsage:
        if not isinstance(document, dict):
            return AccountUsage(account.name, account.kind, OUTCOME_UNREACHABLE, [])
        if document.get("status") != "SUCCESS":
            return AccountUsage(account.name, account.kind, OUTCOME_UNREACHABLE, [])

        command = document.get("command")
        data = command.get("data") if isinstance(command, dict) else None
        raw_groups = data.get("groups") if isinstance(data, dict) else None
        if not isinstance(raw_groups, list):
            return AccountUsage(account.name, account.kind, OUTCOME_UNMEASURED, [])

        primary_windows: List[UsageWindow] = []
        scoped_windows: List[UsageWindow] = []

        valid_groups = [g for g in raw_groups if isinstance(g, dict)]
        for index, grp in enumerate(valid_groups):
            group_name = str(grp.get("name") or "").strip()
            is_primary = self._is_primary_group(group_name, index, len(valid_groups))
            scope = None if is_primary else WindowScope(model=group_name or f"group-{index}")

            grp_windows: List[UsageWindow] = []
            for bucket in grp.get("buckets") or []:
                if not isinstance(bucket, dict):
                    continue
                group, length = self._group_and_length(bucket)
                utilization = self._utilization(bucket.get("remaining_fraction"))
                grp_windows.append(
                    UsageWindow(
                        group=group,
                        kind=str(bucket.get("id") or group),
                        utilization=utilization,
                        resets_at=self._resets_at(bucket.get("reset_time")),
                        severity=self._severity(utilization),
                        scope=scope,
                        window_seconds=length,
                    )
                )

            grp_windows.sort(key=lambda w: _GROUP_ORDER.get(w.group, 99))
            if is_primary:
                primary_windows.extend(grp_windows)
            else:
                scoped_windows.extend(grp_windows)

        windows = primary_windows + scoped_windows
        outcome = OUTCOME_MEASURED if any(w.measured for w in windows) else OUTCOME_UNMEASURED
        return AccountUsage(account.name, account.kind, outcome, windows)

    # ---- public ----------------------------------------------------------

    def fetch_document(self, account: Account) -> Optional[Dict[str, Any]]:
        binary = getattr(account, "binary", None) or find_agy_binary()
        if not binary:
            logger.debug("Gemini usage read skipped: agy binary not found")
            return None
        return self._transport(binary)

    def fetch(self, account: Account) -> AccountUsage:
        """One account's usage. Never raises for an upstream problem."""
        document = self.fetch_document(account)
        if document is None:
            return AccountUsage(account.name, account.kind, OUTCOME_UNREACHABLE, [])
        usage = self._parse(account, document)
        logger.debug(
            "Gemini account measured: outcome=%s windows=%d", usage.outcome, len(usage.windows)
        )
        return usage

    def fetch_all(self, accounts: List[Account]) -> List[AccountUsage]:
        """Every account, independently — one failing removes no other."""
        out: List[AccountUsage] = []
        for account in accounts:
            try:
                out.append(self.fetch(account))
            except Exception as exc:  # noqa: BLE001 — one account never removes another
                logger.warning(
                    "Gemini account read raised: %s — reporting unreachable", type(exc).__name__
                )
                out.append(AccountUsage(account.name, account.kind, OUTCOME_UNREACHABLE, []))
        return out
