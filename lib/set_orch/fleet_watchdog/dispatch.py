"""Hand a real finding to the project that owns it — never fix it here (D5).

The request goes through `set-fleet-ask`, so it is an engagement on the owner's own bus: the
fleet starts a desk when the project has none, and the panel can tell answered from not by
the bus's own link. The desk runs on the project's default provider; nothing here passes a
provider, so a fix never runs on GLM.
"""

from __future__ import annotations

import logging
import os
import re
import subprocess
from typing import Any, Callable, Dict, List, Optional

from .. import local_config
from ..fleet import desk as fleet_desk
from .store import OPEN, Store

logger = logging.getLogger(__name__)

KEY_MODE = "watchdog.remediation"
KEY_DAILY = "watchdog.dispatch_daily"
MODES = ("off", "notify", "propose", "auto")
DEFAULT_MODE = "auto"
DEFAULT_DAILY = 3
COOLDOWN_S = 24 * 3600

#: Dispatch-failure reasons the next tick cannot change (B-266, B-360):
#: - `not-on-bus`: owner is not enrolled; held 6 h so an enrolment is noticed the same day.
#: - `autostart-cap`: hourly desk-autostart cap reached; held 1 h matching the cap window.
#: - `autostart-off`: desk autostart is switched off; held until `fleet_desk_autostart` leaves `off`.
STATIC_FAILURE_HOLD_S = 6 * 3600
AUTOSTART_CAP_HOLD_S = 3600
STATIC_FAILURE_HOLDS: Dict[str, Optional[float]] = {
    "not-on-bus": STATIC_FAILURE_HOLD_S,
    "autostart-cap": AUTOSTART_CAP_HOLD_S,
    "autostart-off": None,
}
STATIC_FAILURES = tuple(STATIC_FAILURE_HOLDS)
COUNTER = "dispatches"
SEAT = "set-watchdog"

BRIEF = """The set-watchdog found an anomaly that its triage assigned to this project.

Finding: {probe} [{severity}] on {subject}
Summary: {summary}
Evidence (measured, shape only): {evidence}
Fingerprint: {fp}

Triage brief: {brief}

What to do, in this order:
1. Verify it against the source before believing it (the watchdog can be wrong).
2. If it is real, enter it in this project's bug register with how it was measured.
3. Fix it, and prove the fix (a test that fails without it, then passes).
4. Report done on the bus (reply to this request), naming the commit.
If it is not real, reply saying why, so the watchdog's triage can be rated.

You may NOT deploy anything, trigger a production pipeline, or send anything outward (email,
a message to a person). Those are out of scope for this request."""

Asker = Callable[[str, str, str], Dict[str, Any]]


def mode(get=local_config.get) -> str:
    value = str(get(KEY_MODE, default=DEFAULT_MODE)).strip().lower()
    if value not in MODES:
        logger.warning("watchdog: unknown %s %r; using notify", KEY_MODE, value)
        return "notify"
    return value


def brief_for(rec: Dict[str, Any]) -> str:
    tri = rec.get("triage") or {}
    return BRIEF.format(probe=rec.get("probe"), severity=rec.get("severity"), subject=rec.get("subject"),
                        summary=rec.get("summary"), evidence=rec.get("evidence"), fp=rec.get("fp"),
                        brief=tri.get("brief") or "(none)")


def set_fleet_ask(owner: str, text: str, subject: str) -> Dict[str, Any]:
    env = {k: v for k, v in os.environ.items() if k != "CLAUDE_CODE_SESSION_ID"}
    env["SET_AGENT_NAME"] = SEAT
    try:
        res = subprocess.run(["set-fleet-ask", owner, text, "--subject", subject, "--from", SEAT],
                             capture_output=True, text=True, timeout=180, env=env)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"ok": False, "reason": type(exc).__name__}
    if res.returncode != 0:
        tail = (res.stderr or res.stdout).strip().splitlines()[-1:] or ["?"]
        return {"ok": False, "reason": tail[0][:160]}
    return {"ok": True, "engagement": engagement_id(res.stdout)}


# set-fleet-ask prints the id FIRST: `e-2a346700dee1: sent to …` / `e-…: on the bus for …`
# (ask_cli.py). The first parser looked for `engagement <id>`, a shape it never prints, so every
# dispatch recorded `engagement None` and the panel could not link a finding to its answer.
# Measured 2026-11-29: three dispatches, three open engagements in `set-fleet-ask --list`, all None.
_ENGAGEMENT_RX = re.compile(r"^(e-[0-9a-f]{6,}):", re.M)


def engagement_id(stdout: str) -> Optional[str]:
    m = _ENGAGEMENT_RX.search(stdout or "")
    if m:
        return m.group(1)
    logger.warning("watchdog: set-fleet-ask output carried no engagement id (%d chars)", len(stdout or ""))
    return None


# The reason CODE inside what set-fleet-ask prints on a refusal: `not sent — not-on-bus: <detail>`
# (ask_cli.py), or the held record's own `held: not-on-bus`. B-284: the first hold matched only the
# bare code, which the real asker never prints, so in production every tick re-sent anyway.
_REASON_CODE_RX = re.compile(r"^(?:held:\s*)?(?:not sent\s*[—-]\s*)?([a-z][a-z0-9-]*)(?::|\s|$)")


def static_failure(reason: str) -> Optional[str]:
    """The static failure code a dispatch reason carries, or None."""
    m = _REASON_CODE_RX.match((reason or "").strip())
    code = m.group(1) if m else None
    return code if code in STATIC_FAILURES else None


def holdback(rec: Dict[str, Any], store: Store, now: float, daily: int,
             get=local_config.get) -> Optional[str]:
    """Why this finding may not be dispatched now, or None. Holds in every mode.

    One open dispatch per fingerprint: a dispatched finding stays dispatched until it resolves.
    A finding that resolved and came back is not re-sent within the cooldown of its last send.
    A dispatch that FAILED for a reason the next tick cannot change is held with that reason
    (B-266, B-360): `not-on-bus` for 6 h, `autostart-cap` for 1 h, and `autostart-off` until
    `fleet_desk_autostart` leaves `off` (or changes from the mode recorded at refusal).
    """
    d = rec.get("dispatch") or {}
    if d.get("state") == "dispatched":
        return "already dispatched"
    # The static-failure hold survives its own recording: `dispatch_ready` writes the held
    # state back as `{"state": "held", "reason": "held: <why>"}`, so both the failed record
    # and the held record it became must keep holding (measured by this change's own test).
    static = static_failure(str(d.get("reason") or ""))
    if static is not None:
        if static == "autostart-off":
            # B-360: held until fleet_desk_autostart leaves `off` (the owner explicitly
            # switched autostart off; manual dispatch_now stays available on the panel).
            cur_mode = fleet_desk.autostart_mode(get)
            if cur_mode == fleet_desk.AUTOSTART_OFF:
                return "held: autostart-off"
            recorded_mode = d.get("autostart_mode")
            if recorded_mode is not None and recorded_mode == cur_mode \
                    and now - float(d.get("at") or 0) < STATIC_FAILURE_HOLD_S:
                return "held: autostart-off"
        else:
            hold_s = STATIC_FAILURE_HOLDS[static]
            if hold_s is not None and now - float(d.get("at") or 0) < hold_s:
                return f"held: {static}"
    last = d.get("last_dispatched_at")
    if last and now - float(last) < COOLDOWN_S:
        return "cooldown"
    if store.counter(COUNTER, now) >= daily:
        return "daily cap"
    return None


def _projects() -> set:
    from .probes import _registry
    return {n for n, e in _registry(None).items() if isinstance(e, dict)}


def owner_of(rec: Dict[str, Any], projects: Optional[set] = None) -> Optional[str]:
    """A probe's hint that names a registered project is a measurement (a unit's ExecStart
    path, a module doctor's project) and outranks the model's guess; the model fills a gap.
    Measured 2026-11-24: triage named set-core for two units whose programs live in another
    project's tree."""
    projects = _projects() if projects is None else projects
    hint = rec.get("owner_hint")
    if hint and hint in projects:
        return hint
    tri = rec.get("triage") or {}
    owner = tri.get("owner")
    if owner and owner in projects:
        return owner
    return None


def send(rec: Dict[str, Any], store: Store, now: float, asker: Asker,
         get=local_config.get) -> bool:
    owner = owner_of(rec)
    if not owner:
        rec["dispatch"] = {**(rec.get("dispatch") or {}), "state": "held", "reason": "no owner"}
        return False
    result = asker(owner, brief_for(rec), f"watchdog: {rec.get('probe')}")
    if result.get("ok"):
        store.bump(COUNTER, now)
        rec["dispatch"] = {"state": "dispatched", "owner": owner, "engagement": result.get("engagement"),
                           "at": now, "last_dispatched_at": now}
        logger.info("watchdog: dispatched %s to %s (engagement %s)", rec["fp"], owner, result.get("engagement"))
        return True
    reason = result.get("reason")
    failed = {**(rec.get("dispatch") or {}), "state": "failed", "owner": owner,
              "reason": reason, "at": now}
    if static_failure(str(reason or "")) == "autostart-off":
        failed["autostart_mode"] = fleet_desk.autostart_mode(get)
    else:
        failed.pop("autostart_mode", None)
    rec["dispatch"] = failed
    logger.warning("watchdog: dispatch of %s to %s failed: %s", rec["fp"], owner, reason)
    return False


def dispatch_ready(store: Store, *, now: float, get=local_config.get, asker: Optional[Asker] = None) -> int:
    """Act on the triaged-real open findings according to the mode. Returns how many were sent."""
    from .probe import operator_only_probes
    skip_probes = operator_only_probes()
    m = mode(get)
    if m in ("off", "notify"):
        return 0
    try:
        daily = int(get(KEY_DAILY, default=DEFAULT_DAILY))
    except (TypeError, ValueError):
        daily = DEFAULT_DAILY
    sent = 0
    for rec in store.open_findings(now):
        if rec.get("probe") in skip_probes:
            continue
        if (rec.get("triage") or {}).get("verdict") != "real":
            continue
        d = rec.get("dispatch") or {}
        why = holdback(rec, store, now, daily, get=get)
        if why == "already dispatched":
            continue
        if why:
            rec["dispatch"] = {**d, "state": "held", "reason": why}
            continue
        if m == "propose":
            rec["dispatch"] = {**d, "state": "proposed", "owner": owner_of(rec)}
            continue
        if send(rec, store, now, asker or set_fleet_ask, get=get):
            sent += 1
    return sent


def dispatch_now(store: Store, fp: str, *, now: float, get=local_config.get,
                 asker: Optional[Asker] = None) -> Dict[str, Any]:
    """The panel's dispatch-now: skips the mode, never the limits except the daily cap's
    hold on THIS finding (a person asked)."""
    from .probe import operator_only_probes
    rec = store.findings.get(fp)
    if rec is None or rec.get("state") != OPEN:
        return {"ok": False, "reason": "no open finding"}
    if rec.get("probe") in operator_only_probes():
        return {"ok": False, "reason": "operator-only probe"}
    d = rec.get("dispatch") or {}
    if d.get("state") == "dispatched":
        return {"ok": False, "reason": "already dispatched"}
    ok = send(rec, store, now, asker or set_fleet_ask, get=get)
    return {"ok": ok, "dispatch": rec.get("dispatch")}
