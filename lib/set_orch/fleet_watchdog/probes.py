"""The built-in probes — set features that fail quietly.

Every probe reads a measured source and returns shape-only findings. A probe that cannot
read its source says so as a `warn` finding: a probe that silently returns nothing when its
input is gone would report a calm machine it never looked at (design D2, spec "could not
measure").
"""

from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import time
import urllib.request
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from .probe import Context, Finding, Probe, register

logger = logging.getLogger(__name__)

DEFAULT_API = "http://127.0.0.1:7400"
HTTP_TIMEOUT_S = 20


def api_base(get) -> str:
    return str(get("watchdog.api", default=None) or os.environ.get("SET_WEB_API") or DEFAULT_API).rstrip("/")


def _http_json(url: str, timeout: float = HTTP_TIMEOUT_S) -> Any:
    with urllib.request.urlopen(url, timeout=timeout) as resp:  # noqa: S310 — local dashboard
        return json.loads(resp.read().decode("utf-8"))


#: B-291: the watchdog timer and set-web start in the same second when the user manager
#: comes up, and the first tick read the API ~1 s before uvicorn listened. A REFUSED
#: connection is that window, so it is retried; a timeout (a hung server) is not.
#: B-312: 3 × 5 s was sized to that 1 s gap and missed a plain restart — measured 2026-12-05,
#: set-web went from `Started server process` to `Uvicorn running` in 15.6 s and the last of
#: the three retries landed 1.3 s before it listened. 12 × 5 s = 60 s, ~4× the measured startup.
REFUSED_RETRIES = 12
REFUSED_WAIT_S = 5.0


def _refused(exc: BaseException) -> bool:
    reason = getattr(exc, "reason", exc)
    return isinstance(reason, ConnectionRefusedError)


def _http_json_startup(url: str, retries: int = REFUSED_RETRIES, wait_s: float = REFUSED_WAIT_S,
                       fetch=None, sleep=None) -> Any:
    fetch = fetch or _http_json
    # Resolved per call, not as a default argument: a default binds time.sleep at import, so a
    # test patching `time.sleep` never reached it and the B-291 tests slept for real (B-312).
    sleep = sleep or time.sleep
    for attempt in range(retries + 1):
        try:
            return fetch(url)
        except OSError as exc:  # URLError is an OSError
            if attempt >= retries or not _refused(exc):
                raise
            logger.info("watchdog: %s refused (attempt %d), retrying in %ss", url, attempt + 1, wait_s)
            sleep(wait_s)


def fleet_payload(ctx: Context) -> Tuple[bool, Any]:
    return ctx.once("fleet", lambda: _http_json_startup(api_base(ctx.get) + "/api/fleet/agents"))


def all_interactive_agents(payload: Dict[str, Any]) -> Iterable[Dict[str, Any]]:
    """Every interactive agent in the fleet payload, including startup sessions with no session_id yet."""
    for project in payload.get("projects") or []:
        for agent in project.get("agents") or []:
            if agent.get("kind") == "interactive":
                yield agent


def live_agents(payload: Dict[str, Any]) -> Iterable[Dict[str, Any]]:
    for agent in all_interactive_agents(payload):
        if agent.get("session_id"):
            yield agent


def _int(get, key: str, default: float) -> float:
    try:
        return float(get(key, default=default))
    except (TypeError, ValueError):
        logger.warning("watchdog: bad value for %s; using %s", key, default)
        return float(default)


def unmeasured(probe: str, source: str, reason: str) -> Finding:
    return Finding(probe, "warn", f"source:{source}", f"{probe} could not read {source}",
                   {"reason": str(reason)[:120]}, owner_hint="set-core")


# ---------------------------------------------------------------------------------------
# wake-storm
# ---------------------------------------------------------------------------------------

WAKE_WINDOW_S = 2 * 3600
WAKE_COUNT = 3
#: The session counts as idle (asleep) only when nobody typed into it for this long.
WAKE_IDLE_S = 3600
#: "No known marker" is claimed only over enough turn starts to mean something.
UNCLASSIFIED_MIN = 3
TRANSCRIPT_TAIL = 4 << 20
INBOX_WATCH_DESCRIPTION = "agent-comm inbox"
BUS_STOP_PREFIX = "Stop hook feedback:"
BUS_STOP_MARK = "[set-agent-comm]"


def transcript_path(cwd: str, session_id: str, home: Optional[str] = None) -> Path:
    slug = re.sub(r"[^A-Za-z0-9]", "-", cwd)
    return Path(home or os.path.expanduser("~")) / ".claude" / "projects" / slug / f"{session_id}.jsonl"


def _parse_ts(value: Any) -> Optional[float]:
    if not isinstance(value, str):
        return None
    try:
        from datetime import datetime
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _text_head(content: Any, limit: int = 400) -> str:
    """Only the start of a turn-opening record is read, and only to match a fixed marker."""
    if isinstance(content, str):
        return content[:limit]
    if isinstance(content, list):
        for block in content:
            if isinstance(block, dict) and block.get("type") == "text":
                return str(block.get("text", ""))[:limit]
    return ""


def classify_turn_start(record: Dict[str, Any]) -> Optional[str]:
    """`human` | `bus` | `own-task` | `other` for a turn-opening user record, None otherwise.

    The markers were measured on 2026-11-24 (design Context): `origin.kind` names a typed
    prompt or a task notification; a bus Stop-hook continuation is an `isMeta` record whose
    text starts with the Stop-hook prefix and the bus's tag.
    """
    if record.get("type") != "user" or record.get("toolUseResult") is not None:
        return None
    content = (record.get("message") or {}).get("content")
    if isinstance(content, list) and any(isinstance(b, dict) and b.get("type") == "tool_result" for b in content):
        return None
    origin = record.get("origin") or {}
    kind = origin.get("kind") if isinstance(origin, dict) else None
    head = _text_head(content)
    if kind == "human":
        return "human"
    if kind == "task-notification":
        return "bus" if INBOX_WATCH_DESCRIPTION in head else "own-task"
    if record.get("isMeta"):
        # A meta record is a turn start only when it is a Stop-hook continuation; the rest
        # (a skill body, a reminder) rides inside a turn something else started.
        if head.startswith(BUS_STOP_PREFIX):
            return "bus" if BUS_STOP_MARK in head else "hook"
        return None
    if head.lstrip().startswith(("<command-name>", "<local-command")):
        # A slash command row (measured: `/clear` at the top of a cleared session, no origin,
        # `rowSource: local`) — typed by a person or by the auto-clear watcher alike.
        return "command"
    return "other"


def read_tail(path: Path, tail: int = TRANSCRIPT_TAIL) -> List[Dict[str, Any]]:
    out = []
    with open(path, "rb") as fh:
        fh.seek(0, os.SEEK_END)
        size = fh.tell()
        fh.seek(max(0, size - tail))
        if size > tail:
            fh.readline()
        for raw in fh:
            try:
                rec = json.loads(raw)
            except ValueError:
                continue
            if isinstance(rec, dict):
                out.append(rec)
    return out


def count_wakes(records: List[Dict[str, Any]], now: float, window_s: float) -> Dict[str, int]:
    """Bus wakes since the last human prompt inside the window, plus classifier coverage."""
    counts = {"bus": 0, "own-task": 0, "hook": 0, "command": 0, "human": 0, "other": 0, "starts": 0}
    for rec in records:
        ts = _parse_ts(rec.get("timestamp"))
        if ts is None or now - ts > window_s:
            continue
        kind = classify_turn_start(rec)
        if kind is None:
            continue
        counts["starts"] += 1
        if kind == "human":
            # A person was here: wakes before this prompt are not a storm on an idle session.
            counts["bus"] = 0
            counts["human"] += 1
        else:
            counts[kind] += 1
    return counts


def _open_askers(ctx: Context) -> Optional[set]:
    ok, data = ctx.once("engagements", lambda: _http_json(api_base(ctx.get) + "/api/fleet/engagements"))
    if not ok or not isinstance(data, dict):
        return None
    return {e.get("asker") for e in data.get("engagements") or [] if e.get("state") == "open"}


def probe_wake_storm(ctx: Context) -> List[Finding]:
    ok, payload = fleet_payload(ctx)
    if not ok:
        return [unmeasured("wake-storm", "fleet payload", payload)]
    window = _int(ctx.get, "watchdog.wake_storm.window_s", WAKE_WINDOW_S)
    limit = _int(ctx.get, "watchdog.wake_storm.count", WAKE_COUNT)
    idle_s = _int(ctx.get, "watchdog.wake_storm.idle_s", WAKE_IDLE_S)
    askers = _open_askers(ctx) or set()
    out: List[Finding] = []
    unclassified = 0
    for agent in live_agents(payload):
        path = transcript_path(str(agent.get("cwd") or ""), str(agent["session_id"]))
        try:
            counts = count_wakes(read_tail(path), ctx.now, window)
        except OSError:
            continue
        if counts["starts"] >= UNCLASSIFIED_MIN and counts["starts"] == counts["other"]:
            unclassified += 1
            continue
        human_age = agent.get("last_human_input_seconds")
        idle = not isinstance(human_age, (int, float)) or human_age >= idle_s
        if counts["bus"] >= limit and idle and agent.get("seat") not in askers:
            out.append(Finding("wake-storm", "warn", f"session:{agent['session_id']}",
                               f"woken {counts['bus']}x by the bus in {int(window // 60)} min with no human prompt",
                               {"project": agent.get("project"), "bus_wakes": counts["bus"],
                                "window_min": int(window // 60), "tokens": (agent.get("context") or {}).get("tokens"),
                                "idle_min": None if not isinstance(human_age, (int, float)) else int(human_age // 60),
                                "seat": agent.get("seat")}, owner_hint="set-agent-comm"))
    if unclassified:
        out.append(Finding("wake-storm", "warn", "classifier", "turn starts in live transcripts match no known marker",
                           {"sessions": unclassified}, owner_hint="set-core"))
    return out


# ---------------------------------------------------------------------------------------
# auto-clear-miss
# ---------------------------------------------------------------------------------------

GRACE_S = 15 * 60
KILL_SWITCH = Path(".set") / "handoff" / ".no-autoclear"


def _registry(get) -> Dict[str, Any]:
    path = os.environ.get("SET_CORE_REGISTRY") or os.path.join(
        os.environ.get("SET_CONFIG_DIR") or os.path.expanduser("~/.config/set-core"), "projects.json")
    try:
        return (json.loads(Path(path).read_text()) or {}).get("projects") or {}
    except (OSError, ValueError):
        return {}


def threshold_for(tree: str, home: str, registry: Dict[str, Any]) -> Tuple[Optional[int], str]:
    """The tokens at which the tree's watcher acts, and where the figure came from."""
    from set_doctor import auto_clear as ac
    units = ac.watcher_units(home, tree)
    if not units:
        return None, "no-unit"
    m = re.search(r"--threshold[= ](\d+)", units[0][1])
    if m:
        return int(m.group(1)), "unit"
    pkg = ac.package_path(registry)
    value = ac.package_default_threshold(pkg) if pkg else None
    return (value, "package") if value else (None, "unreadable")


#: A watcher child older than this is stuck: the loop runs short helpers every `--interval` (60 s).
WATCHER_STALL_S = 10 * 60
#: Children that are the loop itself, not a step of it.
_LOOP_COMMS = {"bash", "sh", "sleep", "systemd"}


def unit_processes(unit: str) -> List[Tuple[int, str, float, str]]:
    """`(pid, comm, age seconds, command line)` for every process in a user unit's cgroup.

    Read from the cgroup, not from `ps`, so a stuck step is found whatever program it is
    (B-263: a `node clear-gate.mjs` call hung for 24 h with 0 % CPU and nothing logged)."""
    done = _systemctl("show", "-p", "ControlGroup", "--value", unit)
    cgroup = (done.stdout or "").strip()
    if done.returncode != 0 or not cgroup:
        return []
    try:
        pids = [int(x) for x in Path("/sys/fs/cgroup", cgroup.lstrip("/"), "cgroup.procs").read_text().split()]
        uptime = float(Path("/proc/uptime").read_text().split()[0])
    except (OSError, ValueError) as exc:
        logger.warning("watchdog: cgroup of %s unreadable (%s)", unit, type(exc).__name__)
        return []
    tick = os.sysconf("SC_CLK_TCK")
    out = []
    for pid in pids:
        try:
            stat = Path(f"/proc/{pid}/stat").read_text()
            start = int(stat.rsplit(")", 1)[1].split()[19]) / tick
            comm = Path(f"/proc/{pid}/comm").read_text().strip()
            cmd = Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\0", b" ").decode("utf-8", "replace").strip()
        except (OSError, ValueError, IndexError):
            continue                       # the process ended while we looked
        out.append((pid, comm, uptime - start, cmd))
    return out


def watcher_stall(units: List[str], stall_s: float, procs=None) -> Optional[Dict[str, Any]]:
    """The oldest step of a watcher loop that has run longer than `stall_s`, or None."""
    procs = procs or unit_processes
    worst = None
    for unit in units:
        for pid, comm, age, cmd in procs(unit):
            if comm in _LOOP_COMMS or age < stall_s:
                continue
            if worst is None or age > worst["age_s"]:
                step = next((os.path.basename(w) for w in cmd.split()[1:] if w.endswith((".mjs", ".js", ".py", ".sh"))),
                            comm)
                worst = {"unit": unit, "pid": pid, "program": comm, "step": step, "age_s": int(age)}
    return worst


def probe_auto_clear_miss(ctx: Context) -> List[Finding]:
    ok, payload = fleet_payload(ctx)
    if not ok:
        return [unmeasured("auto-clear-miss", "fleet payload", payload)]
    grace = _int(ctx.get, "watchdog.auto_clear.grace_s", GRACE_S)
    home = os.path.expanduser("~")
    registry = _registry(ctx.get)
    state = ctx.state("auto-clear-miss")
    crossed: Dict[str, float] = state.setdefault("crossed", {})
    live = set()
    out: List[Finding] = []
    thresholds: Dict[str, Tuple[Optional[int], str]] = {}
    stalls: Dict[str, Optional[Dict[str, Any]]] = {}
    stall_s = _int(ctx.get, "watchdog.auto_clear.stall_s", WATCHER_STALL_S)
    for agent in live_agents(payload):
        tree = str(agent.get("project_root") or agent.get("cwd") or "")
        sid = str(agent["session_id"])
        live.add(sid)
        if not tree or (Path(tree) / KILL_SWITCH).exists():
            continue
        if tree not in thresholds:
            thresholds[tree] = threshold_for(tree, home, registry)
        threshold, source = thresholds[tree]
        if source == "no-unit":
            continue                       # not armed here: service-health owns a missing unit
        if tree not in stalls:
            from set_doctor import auto_clear as ac
            units = [name for name, _ in ac.watcher_units(home, tree)]
            stalls[tree] = watcher_stall(units, stall_s)
            if stalls[tree]:
                st = stalls[tree]
                out.append(Finding("auto-clear-miss", "fail", f"watcher:{agent.get('project')}",
                                   f"auto-clear watcher stuck: {st['step']} (pid {st['pid']}) has run "
                                   f"{st['age_s'] // 60} min in {st['unit']}, so no session here is checked",
                                   {"project": agent.get("project"), **st, "stall_s": int(stall_s)},
                                   owner_hint="set-claude-handoff"))
        if threshold is None:
            out.append(Finding("auto-clear-miss", "warn", f"threshold:{agent.get('project')}",
                               "auto-clear threshold unreadable", {"project": agent.get("project")},
                               owner_hint="set-claude-handoff"))
            continue
        tokens = (agent.get("context") or {}).get("tokens")
        if not isinstance(tokens, (int, float)):
            continue
        if tokens < threshold:
            crossed.pop(sid, None)
            continue
        since = crossed.setdefault(sid, ctx.now)
        minutes = (ctx.now - since) / 60
        if ctx.now - since >= grace:
            out.append(Finding("auto-clear-miss", "fail", f"session:{sid}",
                               f"{int(tokens)} tokens >= {threshold} for {int(minutes)} min without a clear",
                               {"project": agent.get("project"), "tokens": int(tokens), "threshold": threshold,
                                "threshold_source": source, "minutes_above": int(minutes),
                                "runtime_status": agent.get("runtime_status"),
                                # B-263: the triage called 15 of these "busy, the clear is deferred"
                                # while the watcher was frozen; this says which one it is.
                                "watcher_stalled": bool(stalls.get(tree))}, owner_hint="set-claude-handoff"))
    # A session id that left the fleet was cleared or ended: its crossing is history.
    for sid in [s for s in crossed if s not in live]:
        crossed.pop(sid, None)
    return out


# ---------------------------------------------------------------------------------------
# relay-hold
# ---------------------------------------------------------------------------------------

RELAY_HOLD_S = 15 * 60


def typed_since(records: List[Dict[str, Any]], since: float) -> int:
    """Prompts queued from the terminal at or after `since` (B-222).

    While a relayed question holds the turn inside its hook, a message typed in the terminal
    only queues; the transcript records it as a `queue-operation` `enqueue` (measured
    2026-11-24 on the B-214 session: the operator's message at 07:42 inside a 07:40-07:56 hold).
    The harness queues its own task notifications the same way; those start with a tag. Only
    the first character is looked at, and only a count leaves this function.
    """
    n = 0
    for rec in records:
        if rec.get("type") != "queue-operation" or rec.get("operation") != "enqueue":
            continue
        ts = _parse_ts(rec.get("timestamp"))
        content = rec.get("content")
        if ts is None or ts < since or not isinstance(content, str):
            continue
        if content.strip() and not content.lstrip().startswith("<"):
            n += 1
    return n


def probe_relay_hold(ctx: Context, home: Optional[str] = None) -> List[Finding]:
    """A held question is a defect only when somebody typed into its terminal (B-214).

    A hold with no typed prompt is the owner not having answered yet: the relay already put
    that question on their phone, and reporting it here filed pending owner decisions under
    a known framework bug (B-222). A transcript that cannot be read is still reported.
    """
    from ..fleet import question_relay as qr
    bound = _int(ctx.get, "watchdog.relay_hold.bound_s", RELAY_HOLD_S)
    try:
        waiting = qr.list_waiting()
    except OSError as exc:
        return [unmeasured("relay-hold", "relay waiting records", type(exc).__name__)]
    out = []
    for rec in waiting:
        if rec.get("kind") == "continuation":
            continue                       # a finished turn waiting for a next step is not held
        started = rec.get("started")
        if not isinstance(started, (int, float)) or ctx.now - started < bound:
            continue
        sid = str(rec.get("session_id") or "")
        minutes = int((ctx.now - started) // 60)
        typed: Optional[int] = None
        cwd = rec.get("cwd")
        if isinstance(cwd, str) and cwd and sid:
            try:
                typed = typed_since(read_tail(transcript_path(cwd, sid, home)), float(started))
            except OSError as exc:
                logger.warning("watchdog relay-hold: transcript of %s unreadable (%s)", sid, type(exc).__name__)
        if typed == 0:
            logger.debug("watchdog relay-hold: %s held %d min, nothing typed: waiting on the owner", sid, minutes)
            continue
        summary = (f"a relayed question held for {minutes} min although {typed} prompt(s) were typed in its terminal"
                   if typed else f"a relayed question held for {minutes} min; terminal input unmeasured")
        out.append(Finding("relay-hold", "warn", f"session:{sid}", summary,
                           {"minutes": minutes, "questions": rec.get("questions"),
                            "kind": rec.get("kind") or "ask", "typed_in_terminal": typed}, owner_hint="set-core"))
    return out


# ---------------------------------------------------------------------------------------
# permission-park
# ---------------------------------------------------------------------------------------

#: A fleet agent whose one tool call has waited this long on a permission prompt is parked.
#: Measured 2026-12-02/03 in a consumer project: two fleet agents sat ~26 h each on a
#: permission prompt (state=working, runtime_status=waiting, tool_elapsed_seconds 93897)
#: and nothing woke anybody.
PERMISSION_PARK_S = 10 * 60
#: Two readings of one parked call land within this many seconds of the same start.
_SAME_CALL_S = 120
_PARK_SENDER = "set-watchdog"


def _sac_json(argv: List[str], timeout: int = 30) -> Optional[Dict[str, Any]]:
    env = {k: v for k, v in os.environ.items() if k != "CLAUDE_CODE_SESSION_ID"}
    env["SET_AGENT_NAME"] = _PARK_SENDER
    try:
        done = subprocess.run(["sac", *argv], capture_output=True, text=True, timeout=timeout, env=env)
    except (OSError, subprocess.SubprocessError) as exc:
        logger.warning("watchdog permission-park: sac %s raised %s", argv[0], type(exc).__name__)
        return None
    if done.returncode != 0:
        logger.warning("watchdog permission-park: sac %s exited %s", argv[0], done.returncode)
        return None
    # `sac send` prints a "sac: …" notice line before its JSON (measured): parse from the brace.
    text = done.stdout or ""
    start = text.find("{")
    try:
        data = json.loads(text[start:]) if start >= 0 else None
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def seat_liveness() -> Dict[str, str]:
    """seat -> `live` | `gone` | `unknown`, from `sac agents --json`. Empty when unreadable."""
    data = _sac_json(["agents", "--json"]) or {}
    out: Dict[str, str] = {}
    for agent in data.get("agents") or []:
        for seat in agent.get("seats") or []:
            if seat.get("seat"):
                out[str(seat["seat"])] = str(seat.get("liveness") or "unknown")
    return out


def tell_seat(seat: str, text: str) -> bool:
    """One addressed FACT to `seat`: it wakes that seat. True when the bus took it."""
    sent = _sac_json(["send", "FACT", text, "--to", seat])
    return bool(sent and sent.get("ts"))


def tell_owner(agent: Dict[str, Any], text: str, home: Optional[str] = None) -> bool:
    """The owner's question relay, as a one-way notification. True when it went out."""
    from ..fleet import question_relay as qr
    # No transcript_path: the text already names the pending call, and notify() would
    # append the same summary a second time.
    sid = agent.get("session_id") or agent.get("terminal_label") or agent.get("name")
    hook_input: Dict[str, Any] = {"session_id": sid, "message": text,
                                  "cwd": agent.get("cwd") or agent.get("project_root")}
    try:
        if not qr.readiness()["enabled"] or qr.mode() == qr.MODE_LOCAL:
            return False
        return qr.notify(hook_input) is None
    except Exception as exc:  # noqa: BLE001 — a notify that fails is reported as a finding
        logger.warning("watchdog: relay notify raised %s", type(exc).__name__)
        return False


def pending_call(agent: Dict[str, Any], home: Optional[str] = None) -> str:
    """What the prompt is about: the newest tool_use's summary, as the relay shows it."""
    from ..fleet import question_relay as qr
    cwd, sid = agent.get("cwd") or agent.get("project_root"), agent.get("session_id")
    if not (isinstance(cwd, str) and cwd and sid):
        return str(agent.get("tool") or "?")
    try:
        text = qr.enrich_message({"message": "", "transcript_path": str(transcript_path(cwd, str(sid), home))})
    except Exception as exc:  # noqa: BLE001 — the tool name is the honest fallback
        logger.warning("watchdog permission-park: transcript of %s unreadable (%s)", sid, type(exc).__name__)
        text = ""
    text = " ".join(str(text).split())
    return text[:240] or str(agent.get("tool") or "?")


def probe_permission_park(ctx: Context, home: Optional[str] = None, *, liveness=seat_liveness,
                          to_seat=tell_seat, to_owner=tell_owner, what=pending_call) -> List[Finding]:
    """A fleet agent held on a permission prompt past a bound wakes the seat that started it.

    Parked = the runtime's own record says `waiting` while a non-question tool call is open:
    `asking` with a `waiting_for`, or `working` where the state reader could not date the record.
    The notice goes
    once per parked call: an addressed FACT to the agent's `parent` seat when that seat is
    live, else the owner's question relay. Only a notice that reached nobody is a finding.
    """
    ok, payload = fleet_payload(ctx)
    if not ok:
        return [unmeasured("permission-park", "fleet payload", payload)]
    bound = _int(ctx.get, "watchdog.permission_park.bound_s", PERMISSION_PARK_S)
    told: Dict[str, float] = ctx.state("permission-park").setdefault("told", {})
    live, out = set(), []
    seats: Optional[Dict[str, str]] = None
    for agent in live_agents(payload):
        sid = str(agent["session_id"])
        live.add(sid)
        elapsed = agent.get("tool_elapsed_seconds")
        parked = agent.get("state") == "working" or (agent.get("state") == "asking" and agent.get("waiting_for"))
        # B-413: a background subagent's prompt opens no call in the lead's own log, so the lead
        # reads `waiting` with no tool time; the runtime's own stamp dates the wait then.
        if agent.get("state") == "waiting" and "permission" in str(agent.get("waiting_for") or ""):
            parked, elapsed = True, agent.get("input_wait_seconds")
        if (agent.get("runtime_status") != "waiting" or not parked
                or not isinstance(elapsed, (int, float)) or elapsed < bound):
            continue
        started = ctx.now - float(elapsed)
        prior = told.get(sid)
        if isinstance(prior, (int, float)) and abs(prior - started) <= _SAME_CALL_S:
            continue                       # this call was already reported
        name = agent.get("name") or agent.get("terminal_label") or sid[:8]
        minutes = int(elapsed // 60)
        call = what(agent, home)
        seat = ((agent.get("parent") or {}).get("seat")) or None
        text = (f"Fleet agent '{name}' ({agent.get('project')}) has waited {minutes} min on a "
                f"permission prompt: {call}. Allow or deny it in its terminal (fleet dock), or stop it.")
        delivered = None
        if seat:
            if seats is None:
                seats = liveness()
            if seats.get(seat) == "live" and to_seat(seat, text):
                delivered = f"seat {seat}"
        if delivered is None and to_owner(agent, text, home):
            delivered = "owner relay"
        if delivered:
            told[sid] = started
            logger.info("watchdog permission-park: %s (%s) parked %d min on %s; told %s",
                        name, sid[:8], minutes, agent.get("tool"), delivered)
            continue
        out.append(Finding("permission-park", "warn", f"session:{sid}",
                           f"fleet agent parked {minutes} min on a permission prompt; nobody could be told",
                           {"project": agent.get("project"), "tool": agent.get("tool"), "minutes": minutes,
                            "parent_seat": seat, "parent_live": (seats or {}).get(seat) if seat else None},
                           owner_hint=agent.get("project") or "set-core"))
    for gone in [s for s in told if s not in live]:
        told.pop(gone, None)
    return out


# ---------------------------------------------------------------------------------------
# trust-prompt-park & unrelayed-need-input (B-451)
# ---------------------------------------------------------------------------------------

#: Wait this long before alerting on an unrelayed NEED INPUT / asking session so normal
#: live interactive replies or relay handoffs settle first.
UNRELAYED_NEED_S = 120
#: Sessions waiting longer than this are abandoned/parked, not active waits to ping again.
UNRELAYED_MAX_S = 7200


def _relayed_session_ids() -> Tuple[bool, Any]:
    try:
        from ..fleet import question_relay as qr
        return True, {str(rec.get("session_id")) for rec in qr.list_waiting(prune=False) if rec.get("session_id")}
    except Exception as exc:  # noqa: BLE001
        logger.warning("watchdog unrelayed-need-input: question relay waiting list unreadable (%s)", type(exc).__name__)
        return False, type(exc).__name__


def probe_trust_prompt_park(ctx: Context, *, to_owner=tell_owner) -> List[Finding]:
    """Detect framework-held agents blocked on a startup folder-trust prompt (0 tokens).

    Notifies the owner once via the question relay (Discord) and opens an operator-only `fail`
    finding so the Fleet watchdog header and Discord both surface the stuck agent immediately.
    """
    ok, payload = fleet_payload(ctx)
    if not ok:
        return [unmeasured("trust-prompt-park", "fleet payload", payload)]
    state = ctx.state("trust-prompt-park")
    told: Dict[str, str] = state.setdefault("told", {})
    missed: Dict[str, int] = state.setdefault("missed", {})
    active_labels, out = set(), []
    for agent in all_interactive_agents(payload):
        tp = agent.get("trust_prompt")
        if not isinstance(tp, dict):
            continue
        label = str(tp.get("label") or agent.get("terminal_label") or f"pid-{agent.get('pid')}")
        folder = str(tp.get("folder") or agent.get("cwd") or "")
        harness = str(tp.get("harness") or agent.get("harness") or "unknown")
        project = str(agent.get("project") or "unknown")
        active_labels.add(label)
        missed.pop(label, None)
        notified = told.get(label) == folder
        if not notified:
            msg = (f"Fleet agent '{label}' ({project}, {harness}) is blocked on a startup folder-trust "
                   f"prompt for {folder}. Approve or decline it in Fleet (Trust folder bar), or open its terminal.")
            if to_owner(agent, msg):
                told[label] = folder
                notified = True
                logger.info("watchdog trust-prompt-park: %s (%s) waiting on folder trust; told owner relay",
                            label, harness)
        out.append(Finding(
            "trust-prompt-park",
            "fail",
            f"terminal:{label}",
            f"fleet agent blocked on startup folder-trust prompt ({harness}); approve or decline in Fleet",
            {"harness": harness, "notified": notified},
            owner_hint="set-core",
        ))
    # Require two consecutive absent ticks before clearing `told` so a single transient tail
    # read hiccup does not re-notify Discord for the same stuck folder (S-3).
    for gone in [lbl for lbl in list(told) if lbl not in active_labels]:
        count = int(missed.get(gone) or 0) + 1
        if count >= 2:
            told.pop(gone, None)
            missed.pop(gone, None)
        else:
            missed[gone] = count
    for stale in [lbl for lbl in list(missed) if lbl not in told]:
        missed.pop(stale, None)
    return out


def probe_unrelayed_need_input(
    ctx: Context,
    *,
    relayed_ids=None,
    to_owner=tell_owner,
) -> List[Finding]:
    """Notify the owner when an agent waits on NEED INPUT / asking with no active relay card (0 tokens)."""
    ok, payload = fleet_payload(ctx)
    if not ok:
        return [unmeasured("unrelayed-need-input", "fleet payload", payload)]
    bound = _int(ctx.get, "watchdog.unrelayed_need_input.bound_s", UNRELAYED_NEED_S)
    max_age = _int(ctx.get, "watchdog.unrelayed_need_input.max_s", UNRELAYED_MAX_S)
    if relayed_ids is not None:
        try:
            held_sids = set(relayed_ids())
        except Exception as exc:  # noqa: BLE001
            logger.warning("watchdog unrelayed-need-input: relayed_ids unreadable (%s)", type(exc).__name__)
            return [unmeasured("unrelayed-need-input", "question relay waiting list", type(exc).__name__)]
    else:
        ok_rel, held_sids = _relayed_session_ids()
        if not ok_rel:
            return [unmeasured("unrelayed-need-input", "question relay waiting list", held_sids)]
    told: Dict[str, float] = ctx.state("unrelayed-need-input").setdefault("told", {})
    needing_sids, out = set(), []
    for agent in live_agents(payload):
        sid = str(agent["session_id"])
        if agent.get("trust_prompt"):
            continue  # handled by trust-prompt-park
        if "permission" in str(agent.get("waiting_for") or "").lower() or (
            agent.get("state") == "asking" and agent.get("waiting_for")
        ):
            continue  # handled by permission-park (routes to parent seat first)
        if sid in held_sids:
            continue  # already on the relay board / Discord
        needs_input = agent.get("attention") == "prompt" and (
            agent.get("handover") == "need_input" or agent.get("state") == "asking"
        )
        if not needs_input:
            continue
        wait = agent.get("input_wait_seconds")
        if wait is None:
            wait = agent.get("last_movement_seconds")
        if not isinstance(wait, (int, float)) or wait < bound or wait > max_age:
            continue
        needing_sids.add(sid)
        started = ctx.now - float(wait)
        prior = told.get(sid)
        if isinstance(prior, (int, float)) and abs(prior - started) <= _SAME_CALL_S:
            continue
        name = agent.get("name") or agent.get("terminal_label") or sid[:8]
        minutes = int(wait // 60)
        msg = (f"Fleet agent '{name}' ({agent.get('project')}) has been waiting {minutes} min for your "
               f"input (NEED INPUT / asking, not held in question relay). Open it in Fleet to answer.")
        if to_owner(agent, msg):
            told[sid] = started
            logger.info("watchdog unrelayed-need-input: %s (%s) waiting %d min; told owner relay",
                        name, sid[:8], minutes)
            continue
        out.append(Finding(
            "unrelayed-need-input",
            "warn",
            f"session:{sid}",
            f"fleet agent waiting {minutes} min on NEED INPUT with no active relay card; notify failed",
            {"minutes": minutes, "handover": agent.get("handover"), "state": agent.get("state")},
            owner_hint="set-core",
        ))
    # Drop `told` entries once a session is no longer waiting so a subsequent question notifies again (C-1).
    for gone in [s for s in list(told) if s not in needing_sids]:
        told.pop(gone, None)
    return out


# ---------------------------------------------------------------------------------------
# service-health
# ---------------------------------------------------------------------------------------

def _systemctl(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["systemctl", "--user", *args], capture_output=True, text=True, timeout=15)


def unit_owner(unit: str, registry: Dict[str, Any], home: Optional[str] = None) -> Optional[str]:
    """The registered project whose tree holds the unit's ExecStart program, or None."""
    home = home or os.path.expanduser("~")
    path = Path(home) / ".config" / "systemd" / "user" / unit
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return None
    words = []
    for line in text.splitlines():
        if line.startswith("ExecStart="):
            words += line[len("ExecStart="):].replace("%h", home).split()
    trees = sorted(((os.path.realpath(os.path.expanduser(str(e.get("path")))), n) for n, e in registry.items()
                    if isinstance(e, dict) and e.get("path")), key=lambda t: -len(t[0]))
    for word in words:
        real = os.path.realpath(word) if word.startswith("/") else None
        if not real:
            continue
        for tree, name in trees:
            if real == tree or real.startswith(tree + os.sep):
                return name
    return None


def unit_exit(unit: str) -> Dict[str, Any]:
    """`result` (systemd `Result`, e.g. `exit-code`, `timeout`) and `exit_status` of a unit.

    Shape only, and enough for the triage to tell an expired sign-in (exit 1) from a deliberate
    stop (a documented exit code) from a timeout (B-221). Unreadable → both None.
    """
    out: Dict[str, Any] = {"result": None, "exit_status": None}
    try:
        res = _systemctl("show", unit, "-p", "Result", "-p", "ExecMainStatus")
    except (OSError, subprocess.TimeoutExpired) as exc:
        logger.warning("watchdog service-health: systemctl show %s failed (%s)", unit, type(exc).__name__)
        return out
    for line in res.stdout.splitlines():
        key, sep, value = line.partition("=")
        if not sep:
            continue
        if key == "Result" and value and len(value) <= 40:
            out["result"] = value
        elif key == "ExecMainStatus" and value.strip().lstrip("-").isdigit():
            out["exit_status"] = int(value)
    return out


def probe_service_health(ctx: Context) -> List[Finding]:
    out: List[Finding] = []
    ok, payload = fleet_payload(ctx)
    if not ok:
        out.append(Finding("service-health", "fail", "unit:set-web", "set-web does not answer the fleet API",
                           {"error": str(payload)[:80]}, owner_hint="set-core"))
    elif isinstance(payload, dict):
        if payload.get("owner_reachable") is False:
            out.append(Finding("service-health", "fail", "unit:set-agent-owner", "the agent owner is unreachable",
                               {}, owner_hint="set-core"))
        if payload.get("bus_reachable") is False:
            out.append(Finding("service-health", "fail", "bus", "the agent bus is unreachable",
                               {}, owner_hint="set-agent-comm"))
    registry = _registry(ctx.get)
    try:
        res = _systemctl("list-units", "--failed", "--plain", "--no-legend")
        for line in res.stdout.splitlines():
            unit = line.split()[0] if line.split() else ""
            if unit:
                owner = unit_owner(unit, registry)
                out.append(Finding("service-health", "fail", f"unit:{unit}", f"user unit {unit} is failed",
                                   {"unit": unit, "project": owner, **unit_exit(unit)}, owner_hint=owner))
    except (OSError, subprocess.TimeoutExpired) as exc:
        out.append(unmeasured("service-health", "systemctl --failed", type(exc).__name__))
    # Armed auto-clear watchers that are not running.
    from set_doctor import auto_clear as ac
    home = os.path.expanduser("~")
    for name, entry in registry.items():
        if not isinstance(entry, dict) or entry.get("archived") or entry.get("auto_clear") is False:
            continue
        tree = os.path.expanduser(str(entry.get("path") or ""))
        if not tree or not os.path.isdir(tree) or (Path(tree) / KILL_SWITCH).exists():
            continue
        for unit, _ in ac.watcher_units(home, tree):
            if ac.unit_active(unit, dict(os.environ)) is False:
                out.append(Finding("service-health", "fail", f"unit:{unit}",
                                   f"auto-clear watcher {unit} is not active", {"unit": unit, "project": name},
                                   owner_hint="set-claude-handoff"))
    return out


# ---------------------------------------------------------------------------------------
# doctor-delta
# ---------------------------------------------------------------------------------------

DOCTOR_TIMEOUT_S = 240
#: B-304: the doctor kills a module doctor at its declared `timeout_s` and reports that as a
#: record, so its own worst case is the longest declaration plus the rest of the run. A probe
#: budget below that gave up before the doctor did (240 s against an `aiplus` module of 300 s).
DOCTOR_MARGIN_S = 60
#: The tick's unit has TimeoutStartSec=600 and the other probes run in the same tick.
DOCTOR_TIMEOUT_MAX_S = 480


def doctor_budget(env: Optional[Dict[str, str]] = None) -> int:
    """Seconds the probe waits for `set-doctor --json`: past the longest module declaration."""
    try:
        from set_doctor import modules as m
        from set_doctor.checks import SAC_DOCTOR_TIMEOUT_S

        decls, _ = m.load_declarations(dict(env if env is not None else os.environ))
        # The built-in sac adapter is not a declaration, but it bounds the run the same way.
        longest = max([int(d.timeout_s) for d in decls.values()] + [SAC_DOCTOR_TIMEOUT_S])
    except Exception as exc:  # noqa: BLE001 — a broken declaration must not blind the probe
        logger.warning("watchdog: doctor-delta could not read module declarations (%s), budget %ss",
                       type(exc).__name__, DOCTOR_TIMEOUT_S)
        return DOCTOR_TIMEOUT_S
    return min(DOCTOR_TIMEOUT_MAX_S, max(DOCTOR_TIMEOUT_S, longest + DOCTOR_MARGIN_S))


def _doctor_records() -> List[Dict[str, Any]]:
    # B-294: this call runs inside a tick, so the tick itself is proof the watchdog ticks.
    env = dict(os.environ, SET_WATCHDOG_TICK_AT=repr(time.time()))
    budget = doctor_budget(env)
    logger.debug("watchdog: doctor-delta runs set-doctor --json with a %ss budget", budget)
    res = subprocess.run(["set-doctor", "--json"], capture_output=True, text=True,
                         timeout=budget, env=env)
    data = json.loads(res.stdout)
    return [r for r in data.get("checks") or [] if isinstance(r, dict)]


def doctor_key(rec: Dict[str, Any]) -> str:
    return "|".join(str(rec.get(k) or "") for k in ("module", "project", "section", "name"))


def probe_doctor_delta(ctx: Context, fetch=_doctor_records) -> List[Finding]:
    try:
        records = fetch()
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        return [unmeasured("doctor-delta", "set-doctor --json", type(exc).__name__)]
    state = ctx.state("doctor-delta")
    fails = {doctor_key(r): r for r in records if r.get("status") == "fail"}
    if "baseline" not in state:
        # The first run learns what already fails; only what fails LATER is a finding.
        state["baseline"] = sorted(fails)
        logger.info("watchdog: doctor-delta baseline of %d fail record(s)", len(fails))
        return []
    baseline = set(state["baseline"])
    # A baseline record that recovered and fails again later is new news.
    state["baseline"] = sorted(k for k in baseline if k in fails)
    out = []
    for key, rec in fails.items():
        if key in baseline:
            continue
        subject = ":".join(str(rec.get(k) or "-") for k in ("module", "project", "name"))
        # B-299: a per-project record's fix lands in that project's tree (its fix line is
        # `cd <repo> && …`), so the project is the measured owner. The module name is a
        # project type, never a registered project, and as a hint it was ignored, so the
        # model's guess decided where to send the finding.
        hint = rec.get("project") or rec.get("module") or None
        out.append(Finding("doctor-delta", "fail", f"doctor:{subject}"[:160],
                           f"set-doctor: {rec.get('section')} / {str(rec.get('name'))[:80]} is fail",
                           {"module": rec.get("module"), "project": rec.get("project"),
                            "section": rec.get("section"), "check": str(rec.get("name"))[:80]},
                           owner_hint=hint))
    return out


# ---------------------------------------------------------------------------------------
# provider-refusal (B-257)
# ---------------------------------------------------------------------------------------

#: A provider that refuses requests writes a `<synthetic>` assistant record into the
#: transcript, e.g. `API Error: Request rejected (429) · [1113][Insufficient balance or no
#: resource package…]`. Measured 2026-11-24..27: GLM refused with [1113] for three days, then
#: [1302] (rate limit), and the work routed to it simply stopped — nothing reported it.
PROVIDER_WINDOW_S = 3600
PROVIDER_COUNT = 3
PROVIDER_TAIL = 256 << 10
#: Codes that mean the account cannot serve at all until somebody acts (balance, package).
PROVIDER_BLOCKING_CODES = {"1113"}
_REFUSAL = re.compile(r"API Error:[^\n]{0,40}?\b429\b(?:[^\n\[]{0,8}\[(\d{3,5})\])?")


def _record_text(rec: Dict[str, Any]) -> str:
    content = (rec.get("message") or {}).get("content")
    if isinstance(content, list):
        return " ".join(str(b.get("text", "")) for b in content if isinstance(b, dict))[:400]
    return str(content or "")[:400]


def scan_refusals(records: List[Dict[str, Any]], now: float, window_s: float) -> List[Tuple[str, str, float]]:
    """`(provider, code, ts)` for each provider refusal in the window. The provider is read from
    the last real model that answered before the refusal (`glm-*` → glm, `claude-*` → anthropic)."""
    out: List[Tuple[str, str, float]] = []
    provider = "unknown"
    for rec in records:
        if rec.get("type") != "assistant":
            continue
        model = str((rec.get("message") or {}).get("model") or "")
        if model and model != "<synthetic>":
            provider = "glm" if model.startswith("glm") else "anthropic" if model.startswith("claude") else model.split("-")[0]
            continue
        if model != "<synthetic>":
            continue
        ts = _parse_ts(rec.get("timestamp"))
        if ts is None or now - ts > window_s:
            continue
        m = _REFUSAL.search(_record_text(rec))
        if not (m or (rec.get("isApiErrorMessage") and rec.get("apiErrorStatus") == 429)):
            continue
        who = provider
        if who == "unknown":
            # A run refused on its FIRST request has no answering model to read. The request id
            # tells the two apart (measured 2026-11-28): Anthropic's start `req_`, the GLM
            # gateway's are a bare date-prefixed hex string.
            rid = str(rec.get("requestId") or "")
            who = "anthropic" if rid.startswith("req_") else "non-anthropic" if rid else "unknown"
        out.append((who, (m.group(1) if m else None) or "429", ts))
    return out


def probe_provider_refusal(ctx: Context) -> List[Finding]:
    window = _int(ctx.get, "watchdog.provider_refusal.window_s", PROVIDER_WINDOW_S)
    limit = _int(ctx.get, "watchdog.provider_refusal.count", PROVIDER_COUNT)
    root = Path(os.path.expanduser("~")) / ".claude" / "projects"
    if not root.is_dir():
        return [unmeasured("provider-refusal", "transcripts", "no ~/.claude/projects")]
    groups: Dict[Tuple[str, str], Dict[str, Any]] = {}
    scanned = 0
    for path in root.rglob("*.jsonl"):
        try:
            if ctx.now - path.stat().st_mtime > window:
                continue
            scanned += 1
            hits = scan_refusals(read_tail(path, PROVIDER_TAIL), ctx.now, window)
        except OSError:
            continue
        for provider, code, ts in hits:
            g = groups.setdefault((provider, code), {"count": 0, "files": set(), "last": 0.0})
            g["count"] += 1
            g["files"].add(path.name)
            g["last"] = max(g["last"], ts)
    logger.debug("provider-refusal: %d transcripts in the window, %d refusal groups", scanned, len(groups))
    out: List[Finding] = []
    for (provider, code), g in sorted(groups.items()):
        if g["count"] < limit and code not in PROVIDER_BLOCKING_CODES:
            continue
        severity = "fail" if code in PROVIDER_BLOCKING_CODES else "warn"
        out.append(Finding("provider-refusal", severity, f"provider:{provider}:{code}",
                           f"{provider} refused {g['count']} request(s) in {int(window // 60)} min (429 [{code}])",
                           {"provider": provider, "code": code, "count": g["count"], "sessions": len(g["files"]),
                            "last_age_min": int((ctx.now - g["last"]) // 60)}, owner_hint="set-core"))
    return out


# ---------------------------------------------------------------------------------------
# dashboard-errors (B-310)
# ---------------------------------------------------------------------------------------

#: B-310, measured 2026-12-05: set-web's process went bad overnight — `EngagementStore.open`
#: raised ImportError at a `" ".join(value.split())` line on EVERY `desks/resolve`, so every
#: `set-fleet-ask` failed with a bare 500 for hours. Agents fell back to a plain `sac send`,
#: which opens no engagement, so no desk was woken; the chain of waiting sessions stopped. A
#: restart cleared it at once. The watchdog cannot hand this to set-core through
#: `set-fleet-ask` — that is the path that is broken — so it restarts set-web itself, bounded.
WEB_UNIT = "set-web.service"
#: Each unhandled exception in the resolve route leaves one traceback whose frame line ends so.
RESOLVE_FRAME = re.compile(r"in fleet_resolve_desk\s*$")
EXC_LINE = re.compile(r"^([A-Za-z_][\w.]*(?:Error|Exception|Exit|Interrupt))\b")
DASHBOARD_WINDOW_S = 900
DASHBOARD_MIN_ERRORS = 2
DASHBOARD_RESTART_COOLDOWN_S = 1800
DASHBOARD_RESTARTS_PER_DAY = 3
KEY_DASHBOARD_RESTART = "watchdog.restart_set_web"


def _web_journal(since: float) -> List[str]:
    res = subprocess.run(["journalctl", "--user", "-u", WEB_UNIT, "--since", f"@{int(since)}",
                          "-o", "cat", "--no-pager"], capture_output=True, text=True, timeout=30)
    if res.returncode != 0:
        raise OSError(f"journalctl exit {res.returncode}")
    return res.stdout.splitlines()


def web_started_at() -> Optional[float]:
    """When the running set-web entered `active`, as epoch seconds; None when unreadable.

    Measured on the first live tick (2026-12-05 11:02): without it the probe counted tracebacks of
    the process a restart had already replaced, and restarted a healthy set-web again."""
    # `--timestamp=unix` is refused by this machine's systemd ("Invalid value: unix"), so the
    # monotonic entry time is turned into wall time with the clock's own offset.
    try:
        res = _systemctl("show", WEB_UNIT, "-p", "ActiveEnterTimestampMonotonic")
    except (OSError, subprocess.TimeoutExpired):
        return None
    m = re.search(r"ActiveEnterTimestampMonotonic=(\d+)", res.stdout or "")
    if not m or int(m.group(1)) == 0:
        return None
    return time.time() - time.monotonic() + int(m.group(1)) / 1e6


def resolve_failures(lines: List[str]) -> Tuple[int, Optional[str]]:
    """(unhandled resolve-route errors, the last exception class seen after one) — shape only."""
    count, last = 0, None
    pending = False
    for line in lines:
        if RESOLVE_FRAME.search(line):
            count += 1
            pending = True
            continue
        if pending:
            m = EXC_LINE.match(line.strip())
            if m:
                last, pending = m.group(1)[:60], False
    return count, last


def probe_dashboard_errors(ctx: Context, journal=None, started=None) -> List[Finding]:
    journal = journal or _web_journal          # resolved at call time, so a test's patch reaches it
    started = started or web_started_at
    state = ctx.state("dashboard-errors")
    since = max(float(state.get("checked_until") or 0), ctx.now - DASHBOARD_WINDOW_S, started() or 0)
    try:
        lines = journal(since)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return [unmeasured("dashboard-errors", "journalctl set-web", type(exc).__name__)]
    state["checked_until"] = ctx.now
    count, exc_name = resolve_failures(lines)
    if count < DASHBOARD_MIN_ERRORS:
        return []
    evidence: Dict[str, Any] = {"resolve_errors": count, "window_min": int((ctx.now - since) // 60),
                                "exception": exc_name, "restarted": False}
    day = time.strftime("%Y-%m-%d", time.localtime(ctx.now))
    if state.get("day") != day:
        state["day"], state["restarts"] = day, 0
    enabled = str(ctx.get(KEY_DASHBOARD_RESTART, default="true")).lower() not in ("false", "0", "off", "no")
    why = None
    if not enabled:
        why = f"{KEY_DASHBOARD_RESTART} is off"
    elif ctx.now - float(state.get("last_restart") or 0) < DASHBOARD_RESTART_COOLDOWN_S:
        why = "restarted less than 30 min ago"
    elif int(state.get("restarts") or 0) >= DASHBOARD_RESTARTS_PER_DAY:
        why = f"{DASHBOARD_RESTARTS_PER_DAY} restarts already today"
    if why is None:
        try:
            # --no-block: set-web can take longer to stop than this call's 15 s bound. Measured on
            # the first live tick: the restart happened, the call timed out, and the probe recorded
            # no restart — so no cooldown, and the next tick could restart it again.
            res = _systemctl("restart", "--no-block", WEB_UNIT)
            ok = res.returncode == 0
        except (OSError, subprocess.TimeoutExpired) as exc:
            ok, why = False, f"restart raised {type(exc).__name__}"
        if ok:
            state["last_restart"] = ctx.now
            state["restarts"] = int(state.get("restarts") or 0) + 1
            evidence["restarted"] = True
            logger.warning("watchdog dashboard-errors: %d unhandled desk-resolve errors (%s) — restarted %s "
                           "(%d today)", count, exc_name, WEB_UNIT, state["restarts"])
        elif why is None:
            why = "systemctl restart failed"
    if why:
        evidence["held"] = why
        logger.warning("watchdog dashboard-errors: %d unhandled desk-resolve errors (%s) — not restarted: %s",
                       count, exc_name, why)
    summary = (f"set-web failed {count} desk resolution(s) with {exc_name or 'an unhandled error'}; "
               + ("restarted it" if evidence["restarted"] else f"not restarted ({why})"))
    return [Finding("dashboard-errors", "fail", f"unit:{WEB_UNIT}", summary[:200], evidence, owner_hint="set-core")]


register(Probe("wake-storm", 600, probe_wake_storm, "idle sessions woken by the bus without a human prompt"))
register(Probe("auto-clear-miss", 300, probe_auto_clear_miss, "sessions above the auto-clear threshold that never clear"))
register(Probe("relay-hold", 300, probe_relay_hold, "relayed questions held past a bound"))
register(Probe("permission-park", 300, probe_permission_park, "fleet agents held on a permission prompt; their requester is told"))
register(Probe("trust-prompt-park", 300, probe_trust_prompt_park, "fleet agents blocked on a startup folder-trust prompt; owner notified via relay", operator_only=True))
register(Probe("unrelayed-need-input", 300, probe_unrelayed_need_input, "fleet agents waiting on NEED INPUT / asking with no relay card; owner notified", operator_only=True))
register(Probe("service-health", 300, probe_service_health, "set-web, the owner, the bus, failed and inactive units"))
register(Probe("provider-refusal", 600, probe_provider_refusal, "a model provider refusing requests (balance, rate limit)"))
register(Probe("dashboard-errors", 300, probe_dashboard_errors, "set-web failing set-fleet-ask (desk resolve); restarts it, bounded (B-310)"))
register(Probe("doctor-delta", 1800, probe_doctor_delta, "new fail records in set-doctor --json, module doctors included"))
