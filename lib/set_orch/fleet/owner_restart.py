"""Restart the agent owner, bring back exactly what it held, and wake it (owner-restart-wake).

Two phases, because the caller is usually one of the sessions the restart ends:

    plan   — runs in the caller: snapshot the held sessions, refuse while one is busy,
             write the snapshot, hand `run` to a transient user unit OUTSIDE the owner.
    run    — runs in that unit: restart the owner, wait for health, restore the snapshot
             ONCE per project through the roster restore route, wake every restored
             session at its idle prompt with one line, write the report.

Why each step is shaped the way it is (measured on the first, manual run, 2026-11-29):

- The session id is the native record's CURRENT one. The owner reports the session an
  agent was started to resume, and after a /clear that is the pre-clear conversation.
- One restore round. A second round forked two sessions that cleared in between (B-288).
- The wake-up exists because `--resume` reopens a conversation and does not continue it:
  every restored session sat idle until it was woken by hand.

Nothing here logs or stores conversation content: labels, pids, session ids, paths, and
outcomes only.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from .. import project_registry
from . import discovery

logger = logging.getLogger(__name__)

OWNER_UNIT = "set-agent-owner.service"
IDLE_STATUSES = ("idle", "shell")
STATE_DIR = Path.home() / ".local" / "state" / "set-core" / "owner-restart"
DEFAULT_API = "http://localhost:7400"

HEALTH_WAIT_S = 60.0
EXIT_WAIT_S = 20.0
IDLE_WAIT_S = 180.0
POLL_S = 2.0

WOKEN = "woken"
NOT_IDLE = "not-idle-in-time"
NOT_STARTED = "not-started"

WAKE_LINE = ("[fleet] The agent-owner restart is done and this session was restored with its "
             "conversation intact. If you had work in progress or a next step before the "
             "restart, continue it now from your own record. If you had nothing open, stay "
             "idle: do not start new work and do not reply to this line.")


# -- snapshot ---------------------------------------------------------------------------


def project_for(cwd: str, projects: Sequence[Dict[str, Any]]) -> Optional[str]:
    """The registered project whose path contains `cwd`, longest path first."""
    try:
        real = os.path.realpath(cwd)
    except (OSError, TypeError):
        return None
    best: Tuple[int, Optional[str]] = (-1, None)
    for project in projects:
        path = project.get("path") or ""
        if not path:
            continue
        root = os.path.realpath(path)
        if (real == root or real.startswith(root.rstrip(os.sep) + os.sep)) and len(root) > best[0]:
            best = (len(root), project.get("name"))
    return best[1]


def snapshot(agents: Sequence[Dict[str, Any]], records: Dict[int, Dict[str, Any]],
             projects: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """One row per held agent: label, pid, cwd, project, session (current), status, reason."""
    rows = []
    for agent in agents:
        pid = agent.get("pid")
        record = records.get(pid) if isinstance(pid, int) else None
        session = (record or {}).get("sessionId") or agent.get("resumed_session")
        cwd = agent.get("cwd") or (record or {}).get("cwd") or ""
        project = project_for(cwd, projects) if cwd else None
        reason = None
        if not session:
            reason = "no session id is known for it (no native record, not a resume)"
        elif not project:
            reason = f"its directory {cwd or '(unknown)'} is in no registered project"
        rows.append({
            "label": agent.get("label"), "pid": pid, "cwd": cwd, "project": project,
            "session_id": session, "status": (record or {}).get("status"),
            "restorable": reason is None, "reason": reason,
        })
    return rows


def owner_main_pid(run: Callable[..., Any] = subprocess.run) -> Optional[int]:
    """The owner service's main pid from systemd, or None when it is not running."""
    try:
        done = run(["systemctl", "--user", "show", "-p", "MainPID", "--value", OWNER_UNIT],
                   capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    value = (getattr(done, "stdout", "") or "").strip()
    return int(value) if value.isdigit() and int(value) > 0 else None


def held_tty_indexes(pid: int, proc: str = "/proc") -> set:
    """The pty numbers whose MASTER `pid` holds open (`/dev/ptmx` fds, `tty-index` in fdinfo)."""
    found = set()
    try:
        fds = os.listdir(f"{proc}/{pid}/fd")
    except OSError:
        return found
    for fd in fds:
        try:
            if os.readlink(f"{proc}/{pid}/fd/{fd}") != "/dev/ptmx":
                continue
            with open(f"{proc}/{pid}/fdinfo/{fd}") as fh:
                for line in fh:
                    if line.startswith("tty-index:"):
                        found.add(int(line.split(":", 1)[1].strip()))
        except (OSError, ValueError) as exc:   # an fd that closed while being read
            logger.debug("owner-restart: fd %s of pid %s: %s", fd, pid, exc)
            continue
    return found


def agents_from_process(owner_pid: int, *, list_scopes: Optional[Callable[[], Sequence[Any]]] = None,
                        proc: str = "/proc") -> List[Dict[str, Any]]:
    """What a HUNG owner holds, read from the kernel instead of asked over its socket (B-306).

    An agent is held when a process in a `set-agent-*` scope has the slave side of a pty
    whose master the owner process holds as its stdin. A scope the owner does not hold (a
    headless run, an agent started elsewhere) survives an owner restart and is left out, so
    it is never restored twice.
    """
    if list_scopes is None:
        from . import scopes
        list_scopes = scopes.list_scopes
    ttys = held_tty_indexes(owner_pid, proc)
    agents: List[Dict[str, Any]] = []
    if not ttys:
        return agents
    for scope in list_scopes():
        for pid in getattr(scope, "pids", None) or []:
            try:
                stdin = os.readlink(f"{proc}/{pid}/fd/0")
            except OSError:
                continue
            if not stdin.startswith("/dev/pts/"):
                continue
            try:
                index = int(stdin.rsplit("/", 1)[1])
            except ValueError:
                continue
            if index not in ttys:
                continue
            try:
                cwd = os.readlink(f"{proc}/{pid}/cwd")
            except OSError:
                cwd = ""
            agents.append({"label": scope.label, "pid": pid, "cwd": cwd})
            break
    return agents


def busy(rows: Sequence[Dict[str, Any]], caller_pid: Optional[int] = None) -> List[Dict[str, Any]]:
    """Held sessions not at a prompt. An unknown status counts as busy — the safe side.

    The caller is left out: it is busy by definition (it is running this command), and it
    asked for the restart that ends it. Measured on the first live dry run, 2026-11-29.
    """
    return [r for r in rows
            if r.get("status") not in IDLE_STATUSES and r.get("pid") != caller_pid]


def caller_pid(
    env: Optional[Dict[str, str]] = None,
    *,
    proc_root: str = "/proc",
    start_pid: Optional[int] = None,
) -> Optional[int]:
    """PID of the calling agent session (`CLAUDE_PID`, or nearest agent ancestor in `/proc`)."""
    source = os.environ if env is None else env
    value = (source.get("CLAUDE_PID") or "").strip()
    if value.isdigit():
        return int(value)
    if env is not None and proc_root == "/proc" and start_pid is None:
        return None
    pid = os.getppid() if start_pid is None else start_pid
    best: Optional[int] = None
    for _ in range(24):
        if pid <= 1:
            break
        try:
            comm = Path(proc_root, str(pid), "comm").read_text(errors="replace").strip()
        except OSError:
            break
        if discovery.is_agent_comm(comm):
            best = pid
        try:
            stat_text = Path(proc_root, str(pid), "stat").read_text(errors="replace")
            ppid = int(stat_text.rsplit(")", 1)[1].split()[1])
        except (OSError, IndexError, ValueError):
            break
        if ppid == pid:
            break
        pid = ppid
    return best


def restore_keys(rows: Sequence[Dict[str, Any]]) -> Dict[str, List[str]]:
    keys: Dict[str, List[str]] = {}
    for row in rows:
        if row.get("restorable"):
            keys.setdefault(row["project"], []).append(row["session_id"])
    return keys


# -- the run phase ----------------------------------------------------------------------


def _api_base() -> str:
    return (os.environ.get("SET_WEB_URL") or DEFAULT_API).rstrip("/")


def http_restore(project: str, keys: List[str], timeout: float = 120.0) -> Tuple[int, Any]:
    """POST the roster restore route with exactly these keys. (status, json); 0 = unreachable."""
    request = urllib.request.Request(
        f"{_api_base()}/api/fleet/roster/{project}/restore", method="POST",
        data=json.dumps({"keys": keys}).encode("utf-8"),
        headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, json.loads(response.read() or b"{}")
    except urllib.error.HTTPError as exc:
        try:
            return exc.code, json.loads(exc.read() or b"{}")
        except ValueError:
            return exc.code, {"detail": exc.reason}
    except (urllib.error.URLError, OSError) as exc:
        return 0, {"detail": f"the dashboard could not be reached: {exc}"}


def _pid_alive(pid: Any) -> bool:
    return isinstance(pid, int) and os.path.exists(f"/proc/{pid}")


def wait_for(predicate: Callable[[], bool], bound: float, *, clock: Callable[[], float] = time.time,
             sleep: Callable[[float], None] = time.sleep, poll: float = POLL_S) -> bool:
    deadline = clock() + bound
    while True:
        if predicate():
            return True
        if clock() >= deadline:
            return False
        sleep(poll)


def restart_owner(run: Callable[..., Any] = subprocess.run) -> bool:
    # 180 s: a hung owner ignores SIGTERM and is killed only at systemd's 90 s stop
    # timeout (measured 2026-12-04), so 120 s left too little room for the start.
    done = run(["systemctl", "--user", "restart", OWNER_UNIT], capture_output=True, text=True,
               timeout=180)
    ok = getattr(done, "returncode", 1) == 0
    logger.info("owner-restart: systemctl restart %s → rc=%s", OWNER_UNIT,
                getattr(done, "returncode", None))
    return ok


def owner_healthy() -> bool:
    try:
        from .owner_client import OwnerClient
        return bool(OwnerClient().health().get("ok"))
    except Exception as exc:  # the owner is coming up; any failure means "not yet"
        logger.debug("owner-restart: health not yet: %s", type(exc).__name__)
        return False


def default_type_line(label: str, line: str) -> None:
    from .takeover import owner_type
    owner_type(label, line)


def wake(started: List[Dict[str, Any]], *,
         read_records: Callable[[], Dict[int, Dict[str, Any]]],
         type_line: Callable[[str, str], None],
         bound: float = IDLE_WAIT_S, clock: Callable[[], float] = time.time,
         sleep: Callable[[float], None] = time.sleep, poll: float = POLL_S) -> Dict[str, str]:
    """Wait for every started session at once; type one line into each that reaches a prompt.

    Returns {session_id: outcome}. A session never typed into is `not-idle-in-time`.
    """
    pending = {s["session_id"]: s for s in started}
    outcomes: Dict[str, str] = {}
    deadline = clock() + bound
    while pending:
        records = read_records()
        for sid, entry in list(pending.items()):
            status = (records.get(entry.get("pid")) or {}).get("status")
            if status in IDLE_STATUSES:
                label = entry.get("label_used") or entry.get("label")
                try:
                    type_line(label, WAKE_LINE)
                    outcomes[sid] = WOKEN
                    logger.info("owner-restart: woke %s (pid %s, label %s)", sid, entry.get("pid"), label)
                except Exception as exc:
                    outcomes[sid] = NOT_IDLE
                    logger.warning("owner-restart: typing into %s failed: %s", label, type(exc).__name__)
                del pending[sid]
        if not pending or clock() >= deadline:
            break
        sleep(poll)
    for sid in pending:
        outcomes[sid] = NOT_IDLE
        logger.warning("owner-restart: %s did not reach an idle prompt in %.0f s", sid, bound)
    return outcomes


def run_phase(rows: List[Dict[str, Any]], *,
              restart: Callable[[], bool] = restart_owner,
              healthy: Callable[[], bool] = owner_healthy,
              restore: Callable[[str, List[str]], Tuple[int, Any]] = http_restore,
              read_records: Callable[[], Dict[int, Dict[str, Any]]] = None,
              type_line: Callable[[str, str], None] = default_type_line,
              pid_alive: Callable[[Any], bool] = _pid_alive,
              bounds: Tuple[float, float, float] = (HEALTH_WAIT_S, EXIT_WAIT_S, IDLE_WAIT_S),
              clock: Callable[[], float] = time.time,
              sleep: Callable[[float], None] = time.sleep) -> Dict[str, Any]:
    """Restart, restore once, wake, and return the report."""
    read_records = read_records or (lambda: discovery._load_session_records(discovery.SESSION_RECORD_DIR))
    health_s, exit_s, idle_s = bounds
    outcome: Dict[str, Dict[str, Any]] = {}
    for row in rows:
        if not row.get("restorable"):
            outcome[row["label"] or str(row["pid"])] = {**_brief(row), "outcome": NOT_STARTED,
                                                        "reason": row.get("reason")}
    report: Dict[str, Any] = {"started_at": clock()}

    if not restart():
        report["error"] = f"systemctl restart {OWNER_UNIT} failed"
    elif not wait_for(healthy, health_s, clock=clock, sleep=sleep):
        report["error"] = f"the owner was not healthy within {health_s:.0f} s"
    if report.get("error"):
        for row in rows:
            if row.get("restorable"):
                outcome[row["label"]] = {**_brief(row), "outcome": NOT_STARTED, "reason": report["error"]}
        return _finish(report, outcome, clock)

    old_pids = [r["pid"] for r in rows]
    if not wait_for(lambda: not any(pid_alive(p) for p in old_pids), exit_s, clock=clock, sleep=sleep):
        logger.warning("owner-restart: some held pids were still alive after %.0f s", exit_s)

    started: List[Dict[str, Any]] = []
    by_session = {r["session_id"]: r for r in rows if r.get("restorable")}
    for project, keys in restore_keys(rows).items():
        status, body = restore(project, keys)
        logger.info("owner-restart: restore %s (%d keys) → HTTP %s", project, len(keys), status)
        seen = set()
        for kind in ("started", "skipped", "failed"):
            for entry in (body.get(kind) if isinstance(body, dict) else None) or []:
                sid = entry.get("session_id") or entry.get("key")
                row = by_session.get(sid)
                if row is None:
                    continue
                seen.add(sid)
                if kind == "started":
                    started.append({**entry, "session_id": sid})
                else:
                    outcome[row["label"]] = {**_brief(row), "outcome": NOT_STARTED,
                                             "reason": entry.get("reason") or kind}
        for sid in keys:
            if sid not in seen:
                row = by_session[sid]
                detail = body.get("detail") if isinstance(body, dict) else None
                outcome[row["label"]] = {**_brief(row), "outcome": NOT_STARTED,
                                         "reason": f"restore answered HTTP {status}: {detail or 'no outcome for this key'}"}

    woken = wake(started, read_records=read_records, type_line=type_line, bound=idle_s,
                 clock=clock, sleep=sleep)
    for entry in started:
        row = by_session[entry["session_id"]]
        outcome[row["label"]] = {**_brief(row), "outcome": woken[entry["session_id"]],
                                 "new_pid": entry.get("pid"),
                                 "label_used": entry.get("label_used") or entry.get("label")}
    return _finish(report, outcome, clock)


def _brief(row: Dict[str, Any]) -> Dict[str, Any]:
    return {k: row.get(k) for k in ("label", "project", "session_id", "pid")}


def _finish(report: Dict[str, Any], outcome: Dict[str, Dict[str, Any]],
            clock: Callable[[], float]) -> Dict[str, Any]:
    report["sessions"] = list(outcome.values())
    report["partial"] = bool(report.get("error")) or any(
        s["outcome"] != WOKEN for s in report["sessions"])
    report["finished_at"] = clock()
    return report


# -- files ------------------------------------------------------------------------------


def _write(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=1))
    os.replace(tmp, path)


def write_report(report: Dict[str, Any], stamp: str, state_dir: Optional[Path] = None) -> Path:
    state_dir = state_dir or STATE_DIR
    path = state_dir / f"report-{stamp}.json"
    _write(path, report)
    (state_dir / "latest").write_text(path.name)
    return path


def latest_report(state_dir: Optional[Path] = None) -> Optional[Dict[str, Any]]:
    state_dir = state_dir or STATE_DIR
    try:
        name = (state_dir / "latest").read_text().strip()
        return json.loads((state_dir / name).read_text())
    except (OSError, ValueError):
        return None


# -- CLI --------------------------------------------------------------------------------


def _print_rows(rows: Sequence[Dict[str, Any]]) -> None:
    for r in rows:
        tail = "" if r.get("restorable") else f"  NOT RESTORABLE: {r.get('reason')}"
        print(f"  {r.get('label') or '?':34} pid {r.get('pid')!s:>8}  {r.get('status') or '?':6} "
              f"{r.get('project') or '-':24} {(r.get('session_id') or '-')[:8]}{tail}")


def _print_report(report: Dict[str, Any]) -> None:
    print(f"{'PARTIAL' if report.get('partial') else 'complete'}"
          f"{' — ' + report['error'] if report.get('error') else ''}")
    for s in report.get("sessions") or []:
        reason = f"  ({s['reason']})" if s.get("reason") else ""
        print(f"  {s.get('label') or '?':34} {s['outcome']:17}{reason}")


def plan_main(args: argparse.Namespace) -> int:
    from .owner_client import OwnerClient
    try:
        agents = OwnerClient().list_agents()
    except Exception as exc:
        # A hung owner is exactly the owner that needs restarting, and a plain
        # `systemctl restart` ends every held agent with no record of what to bring
        # back (B-306, 2026-12-04: 20 agents lost). Read the holdings from the kernel.
        pid = owner_main_pid()
        if pid is None:
            print(f"the agent owner cannot be reached ({exc}) and is not running", file=sys.stderr)
            return 3
        agents = agents_from_process(pid)
        logger.warning("owner-restart: owner pid %s does not answer (%s); %d held agent(s) "
                       "read from its terminals", pid, type(exc).__name__, len(agents))
        print(f"the agent owner does not answer ({exc}); read what pid {pid} holds from its "
              f"terminals instead")
    # An `agy` parent's own record says idle while its subagent works (B-474).
    records = {pid: discovery._with_agy_runtime_status(rec)
               for pid, rec in discovery._load_session_records(discovery.SESSION_RECORD_DIR).items()}
    rows = snapshot(agents, records, project_registry.load_projects())
    print(f"{len(rows)} session(s) held by the owner:")
    _print_rows(rows)
    sys.stdout.flush()
    working = busy(rows, caller_pid())
    if working and not args.force:
        names = ", ".join(str(r.get("label")) for r in working)
        print(f"refused: {len(working)} held session(s) not at a prompt: {names}. "
              "Let them finish, or pass --force to interrupt them.", file=sys.stderr)
        return 4
    if working:
        print(f"--force: interrupting {', '.join(str(r.get('label')) for r in working)}")
    if args.dry_run:
        print("dry run: restart the owner, restore the restorable rows above once per project, "
              f"wake each at its idle prompt (≤ {IDLE_WAIT_S:.0f} s). Nothing was changed.")
        return 0
    if not shutil.which("systemd-run"):
        print("refused: systemd-run is not available, and the run must happen outside the owner",
              file=sys.stderr)
        return 3
    stamp = time.strftime("%Y%m%d-%H%M%S")
    snap = STATE_DIR / f"snapshot-{stamp}.json"
    _write(snap, {"stamp": stamp, "rows": rows})
    root = Path(__file__).resolve().parents[2]
    unit = f"set-owner-restart-{stamp}"
    cmd = ["systemd-run", "--user", "--unit", unit, "--collect",
           f"--setenv=PYTHONPATH={root}", sys.executable, "-m", "set_orch.fleet.owner_restart",
           "_run", str(snap)]
    done = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    if done.returncode != 0:
        print(f"could not start the run unit: {done.stderr.strip()}", file=sys.stderr)
        return 3
    logger.info("owner-restart: launched %s with snapshot %s", unit, snap)
    print(f"launched {unit}. The owner restarts now; this session ends with it if it is held. "
          f"Read the outcome with: set-fleet-owner-restart --status")
    return 0


def run_main(snapshot_path: str) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    data = json.loads(Path(snapshot_path).read_text())
    report = run_phase(data["rows"])
    report["snapshot"] = snapshot_path
    path = write_report(report, data["stamp"])
    logger.info("owner-restart: report %s (partial=%s)", path, report["partial"])
    return 1 if report["partial"] else 0


def main(argv: Optional[List[str]] = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["_run"] and len(argv) == 2:
        return run_main(argv[1])
    parser = argparse.ArgumentParser(
        prog="set-fleet-owner-restart",
        description="Restart the agent owner, restore exactly the sessions it held, and wake them.")
    parser.add_argument("--dry-run", action="store_true", help="show the snapshot and plan, change nothing")
    parser.add_argument("--force", action="store_true", help="restart even while a held session is busy")
    parser.add_argument("--status", action="store_true", help="print the latest report")
    args = parser.parse_args(argv)
    if args.status:
        report = latest_report()
        if report is None:
            print("no restart has been reported yet")
            return 1
        _print_report(report)
        return 0
    return plan_main(args)


if __name__ == "__main__":
    sys.exit(main())
