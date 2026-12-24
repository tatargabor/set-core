"""The Linux backend: transient systemd scopes.

Moved here unedited from `fleet/scopes.py` when the module became a package;
the shared vocabulary then moved out to `_types`. Everything below this
paragraph is the original text.

Transient scopes — why a started agent outlives the service that started it.

Task 5.9. The finding it answers (CB-1) is that the dashboard unit runs with
`KillMode=control-group`, and every existing spawn uses `start_new_session=True`,
which changes the **process group** and not the **cgroup**. So an agent started
from the surface joins the service's cgroup and dies with it — including on the
automatic restart after any crash.

Splitting the owner out of the web service does not fix that; it only moves
which service kills it. What fixes it is starting the agent as its own transient
systemd scope, which lands at `app.slice/<name>.scope` — a **sibling** of the
service rather than a child.

Verified on this machine 2026-08-18:

    /user.slice/…/app.slice/fleet-probe-4166319.scope     ← the agent
    /user.slice/…/app.slice/set-web.service               ← the service

`assert_sibling()` below is not a belt-and-braces check; it is the whole point of
the module, and a scope that came out a child would give the surface a survival
promise it cannot keep. The check runs at start and refuses rather than warns.

A named scope also gives task 5.4's "stopping is a deliberate act" a mechanism
instead of a convention: the unit can be stopped by name and enumerated after a
restart, which is what recovery needs in order to be attempted at all.
"""

from __future__ import annotations

import contextlib
import logging
import os
import re
import shlex
import subprocess
from typing import Dict, List, Optional, Sequence

from ._types import (
    SCOPE_PREFIX,
    Scope,
    ScopeError,
    UNIT_SUFFIX,
    as_unit_name,
    sanitize,
    unit_name,
)

logger = logging.getLogger(__name__)

#: `systemd-run --user` places transient scopes here.
EXPECTED_SLICE = "app.slice"

#: The agents' shared slice (B-258). Nested under `app.slice` by systemd's naming rule
#: (`app-setagents.slice` is `app.slice/app-setagents.slice`), so the sibling check above
#: still holds. Its unit file bounds ALL agents together — every child a session starts
#: (tests, ffmpeg, builds) inherits it — so a burst across sessions cannot take the whole
#: machine. Measured 2026-11-28: load 67, 32 cores at 100 %, 25 GiB swap, with nothing
#: bounding the scopes. The owner chose the figures (24 of 32 cores, 22 GiB): agents are
#: not held to a few threads, they share most of the machine and leave the desktop room.
AGENT_SLICE = "app-setagents.slice"
SLICE_DEFAULTS = (("CPUQuota", "fleet.agent_slice.cpu_quota", "2400%"),
                  ("CPUWeight", "fleet.agent_slice.cpu_weight", "50"),
                  ("IOWeight", "fleet.agent_slice.io_weight", "50"),
                  ("MemoryHigh", "fleet.agent_slice.memory_high", "22G"))
KEY_SLICE_ENABLED = "fleet.agent_slice.enabled"

#: The bound of ONE agent (B-411). The slice above only slows its members down together, so one
#: runaway process stalled every agent, and systemd-oomd then killed an uninvolved one. At this
#: bound the kernel kills the largest process of that one scope and the rest of it goes on.
#: Measured 2026-12-24 at a tenth of these figures: the runaway process was gone after 0.9 s, its
#: parent lived, and a neighbour's slowest pass over its memory took 0.01 s. NOT BELOW 15G: node
#: sizes its heap from this bound, and under 15G its default drops from 4.3 GB to 2.2 GB, which
#: ended a web build the same afternoon the bound was 12G. The swap bound is
#: needed too: without it a scope at its memory bound keeps growing into swap. Page cache counts
#: towards the bound and is dropped first, so reading many files kills nothing.
#:
#: A drop-in for the name prefix, not a property on the start command: systemd applies it to scopes
#: that already run, so neither the agents nor the owner that holds them has to be restarted.
AGENT_LIMITS = (("MemoryMax", "fleet.agent_slice.agent_memory_max", "16G"),
                ("MemorySwapMax", "fleet.agent_slice.agent_swap_max", "2G"))


def _cfg(key: str, default: str) -> str:
    try:
        from ... import local_config
        value = local_config.get(key, default=default)
    except Exception:  # noqa: BLE001 — a config read must never stop an agent start
        return default
    return str(value).strip() or default


def slice_unit_text() -> str:
    lines = ["# Written by set-core (fleet scopes, B-258). Edit the values with",
             "#   set-config set fleet.agent_slice.<cpu_quota|cpu_weight|io_weight|memory_high> <value>",
             "[Unit]", "Description=set-core fleet agents (shared CPU and memory bound)", "", "[Slice]"]
    lines += [f"{prop}={_cfg(key, default)}" for prop, key, default in SLICE_DEFAULTS]
    return "\n".join(lines) + "\n"


def _user_unit_dir() -> str:
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, "systemd", "user")


def slice_unit_path() -> str:
    return os.path.join(_user_unit_dir(), AGENT_SLICE)


def limits_text() -> str:
    lines = ["# Written by set-core (fleet scopes, B-411): the memory bound of each agent. Edit with",
             "#   set-config set fleet.agent_slice.<agent_memory_max|agent_swap_max> <value>",
             "# and lift a bound with the value `infinity`.", "[Scope]"]
    lines += [f"{prop}={_cfg(key, default)}" for prop, key, default in AGENT_LIMITS]
    return "\n".join(lines) + "\n"


def limits_path() -> str:
    """The drop-in systemd reads for every scope whose name begins with `SCOPE_PREFIX`."""
    return os.path.join(_user_unit_dir(), f"{SCOPE_PREFIX}{UNIT_SUFFIX}.d", "50-memory.conf")


def _write_if_changed(path: str, text: str) -> bool:
    """True when the file was written."""
    try:
        with open(path, encoding="utf-8") as fh:
            if fh.read() == text:
                return False
    except FileNotFoundError:
        pass
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.replace(tmp, path)
    logger.info("fleet scopes: %s written (%s)", path,
                ", ".join(l for l in text.splitlines() if "=" in l and not l.startswith("#")))
    return True


def ensure_agent_slice() -> Optional[str]:
    """The slice to start agents in, with its unit file current — or None to start without one.

    Writes the bound of each single agent beside it. Idempotent and cheap when nothing changed: a
    file is rewritten, and systemd reloaded, only when its text differs. Any failure returns None, so an agent still starts (in
    `app.slice`, as before) rather than not at all.
    """
    if _cfg(KEY_SLICE_ENABLED, "true").lower() in ("0", "false", "no", "off"):
        return None
    # Left behind until a reload succeeds, by any process: an unchanged file says nothing about
    # whether systemd has read it.
    pending = os.path.join(_user_unit_dir(), ".set-agents-reload-pending")
    try:
        changed = _write_if_changed(slice_unit_path(), slice_unit_text())
        try:
            changed = _write_if_changed(limits_path(), limits_text()) or changed
        except OSError as exc:  # the shared bound must not fall with the single one
            logger.warning("fleet scopes: the memory bound of each agent was not written (%s)", type(exc).__name__)
        if changed or os.path.exists(pending):
            open(pending, "w").close()
            reload = _systemctl("daemon-reload", timeout=30)
            if reload.returncode != 0:
                logger.warning("fleet scopes: daemon-reload exited %s; retried at the next start", reload.returncode)
                return None
            with contextlib.suppress(FileNotFoundError):  # another process was quicker
                os.unlink(pending)
    except OSError as exc:
        logger.warning("fleet scopes: agent slice unit not written (%s); starting without it", type(exc).__name__)
        return None
    return AGENT_SLICE


def prepare_start() -> None:
    """Called by the owner BEFORE it forks the agent's pty child, and by the dashboard when it
    starts: writes the slice unit and the bound of each agent.

    The child must not do it — a log line from a forked child lands in the agent's terminal.
    """
    ensure_agent_slice()


def _slice_args(write: bool = True) -> List[str]:
    """`--slice=…` when the agents' slice is enabled and its unit file exists.

    `write=False` is the forked child's form: it only reads (no file write, no reload, no
    log line), relying on `prepare_start()` in the parent.
    """
    if not write:
        if _cfg(KEY_SLICE_ENABLED, "true").lower() in ("0", "false", "no", "off"):
            return []
        return [f"--slice={AGENT_SLICE}"] if os.path.exists(slice_unit_path()) else []
    name = ensure_agent_slice()
    return [f"--slice={name}"] if name else []


def _systemctl(*args: str, check: bool = False, timeout: float = 20) -> subprocess.CompletedProcess:
    """Run systemctl, and never let it become this process's problem.

    A timeout here is information, not a crash: `systemctl stop` blocks until the
    unit is down, and a unit whose process ignores SIGTERM keeps it blocked for
    the unit's whole stop timeout. Callers decide what to do about that; raising
    out of a helper would only turn a slow stop into a traceback.
    """
    cmd = ["systemctl", "--user", *args]
    logger.debug("fleet scopes: %s", shlex.join(cmd))
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=check)
    except subprocess.TimeoutExpired:
        logger.warning("fleet scopes: %s timed out after %ss", shlex.join(cmd), timeout)
        return subprocess.CompletedProcess(cmd, returncode=124, stdout="", stderr="timeout")


def _show(unit: str, prop: str) -> str:
    proc = _systemctl("show", unit, "-p", prop, "--value")
    return proc.stdout.strip() if proc.returncode == 0 else ""


def service_cgroup(service: str = "set-web.service") -> str:
    return _show(service, "ControlGroup")


def assert_sibling(unit: str, *, service: str = "set-web.service") -> str:
    """Refuse a scope that landed inside a service's cgroup.

    Returns the scope's cgroup path. Raises when the scope is a descendant of
    the service — which would mean the survival property this module exists for
    is absent, while the surface would go on promising it.
    """
    scope_cg = _show(unit, "ControlGroup")
    if not scope_cg:
        raise ScopeError(f"{unit}: systemd reports no cgroup; cannot verify survival")
    svc_cg = service_cgroup(service)
    if svc_cg and (scope_cg == svc_cg or scope_cg.startswith(svc_cg.rstrip("/") + "/")):
        raise ScopeError(
            f"{unit}: started INSIDE {service}'s cgroup ({scope_cg}); "
            "it would die with that service, so the terminal's survival promise is false"
        )
    if f"/{EXPECTED_SLICE}/" not in scope_cg:
        # Not fatal — a differently configured machine may place it elsewhere, and
        # the sibling check above is the one that carries the guarantee. But the
        # difference is worth a line in the log rather than silence.
        logger.warning("fleet scopes: %s is outside %s (%s)", unit, EXPECTED_SLICE, scope_cg)
    return scope_cg


def start(
    argv: Sequence[str],
    *,
    label: str,
    cwd: str,
    env: Optional[Dict[str, str]] = None,
    verify_service: str = "set-web.service",
) -> Scope:
    """Start a command in its own transient scope, and verify it is a sibling.

    The scope is started with `--collect` so a finished unit does not linger in
    a failed state and block its own name from being reused.
    """
    unit = unit_name(label)
    existing = get(unit)
    # `not is_gone`, not `active`: a scope still shutting down holds its name and
    # its processes, and starting into it collides with both.
    if existing is not None and not is_gone(unit):
        raise ScopeError(f"{unit} is already running (pid {existing.pid}, state {existing.state or '?'})")

    cmd = [
        "systemd-run", "--user", "--scope", "--collect", "--quiet",
        f"--unit={unit}", *_slice_args(),
        f"--working-directory={cwd}",
    ]
    for key, value in (env or {}).items():
        cmd.append(f"--setenv={key}={value}")
    cmd.extend(argv)

    logger.info("fleet scopes: starting %s in %s", unit, cwd)
    proc = subprocess.Popen(
        cmd,
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
        start_new_session=True,
    )
    # `systemd-run --scope` blocks for the child's lifetime, so we do not wait on
    # it; we wait for the unit to appear instead, which is the fact we need.
    scope = await_unit(unit)
    if scope is None:
        err = ""
        if proc.poll() is not None and proc.stderr:
            err = (proc.stderr.read() or b"").decode("utf-8", "replace").strip()[:400]
        raise ScopeError(f"{unit} did not appear after start{': ' + err if err else ''}")

    cgroup = assert_sibling(unit, service=verify_service)
    logger.info("fleet scopes: %s active, pid %s, cgroup %s", unit, scope.pid, cgroup)
    return Scope(unit=unit, pid=scope.pid, pids=scope.pids, cgroup=cgroup, active=True)


def child_exec(unit: str, argv: Sequence[str], cwd: str, env: Dict[str, str]) -> None:
    """Become the agent. Runs INSIDE the caller's forked pty child; never returns.

    `systemd-run --scope` moves the process into a transient unit at
    `app.slice/<unit>.scope` — a sibling of the dashboard's service rather than a
    member of its control group — while leaving it on the pty the parent forked.

    Lived in `owner.py`'s fork child until the package was split; it is the one
    platform-specific step that was above this package, and D1a moved it in.
    """
    os.chdir(cwd)
    os.execvpe(
        "systemd-run",
        ["systemd-run", "--user", "--scope", "--collect", "--quiet",
         f"--unit={unit}", *_slice_args(write=False), *argv],
        env,
    )


def adopt(unit: str, child_pid: int, cwd: str) -> Scope:
    """Take up the agent the caller just forked, and verify it will survive.

    `child_pid` is unused here and that is not an oversight: systemd registered
    the unit when the child exec'd, so the authority on what is running is the
    unit, not the pid the parent happens to hold. A backend without a registry
    needs the pid, so the contract carries it on both.

    Raises `ScopeError` when the unit never became active, or when it came out
    inside the service's own control group.
    """
    scope = await_unit(unit)
    if scope is None:
        raise ScopeError(f"{unit} did not become active")
    cgroup = assert_survivable(unit, scope.pid)
    return Scope(unit=unit, pid=scope.pid, pids=scope.pids, cgroup=cgroup, active=True)


def assert_survivable(unit: str, pid: Optional[int] = None) -> str:
    """The cross-platform name for what `assert_sibling` checks here.

    `pid` is accepted and ignored — see `adopt`. Kept in the signature so that
    the caller has one call shape on every platform.
    """
    return assert_sibling(unit)


def forget(unit: str) -> None:
    """No record to drop: systemd's unit registry is the record."""
    return None


def await_unit(unit: str, *, attempts: int = 40, interval: float = 0.1) -> Optional[Scope]:
    import time
    for _ in range(attempts):
        found = get(unit)
        if found is not None and found.active:
            return found
        time.sleep(interval)
    return None


#: Where the unified cgroup hierarchy is mounted.
CGROUP_ROOT = "/sys/fs/cgroup"


def pids_in(cgroup: str) -> List[int]:
    """Every live pid inside a cgroup, read from the kernel.

    ⚠ Not `systemctl show <unit> -p MainPID`. Measured 2026-08-18: a transient
    **scope** reports `MainPID=0`, because a scope adopts processes rather than
    forking them the way a service does — so the property that names the process
    for a service names nothing here. Reading `cgroup.procs` asks the kernel
    which processes are actually in the group, which is the question.
    """
    if not cgroup:
        return []
    path = os.path.join(CGROUP_ROOT, cgroup.lstrip("/"), "cgroup.procs")
    try:
        with open(path, "r") as fh:
            return [int(line) for line in fh.read().split() if line.strip().isdigit()]
    except OSError as exc:
        logger.debug("fleet scopes: cannot read %s: %s", path, exc)
        return []


def get(unit: str) -> Optional[Scope]:
    """One scope by unit name, or None when systemd does not know it."""
    unit = as_unit_name(unit)
    state = _show(unit, "ActiveState")
    if not state or state in {"inactive", "failed"} and not _show(unit, "ControlGroup"):
        return None
    cgroup = _show(unit, "ControlGroup")
    members = pids_in(cgroup)
    return Scope(
        unit=unit,
        pid=members[0] if members else None,
        pids=members,
        cgroup=cgroup,
        active=state == "active",
        state=state,
    )


def list_scopes() -> List[Scope]:
    """Every framework-owned agent scope systemd currently knows about.

    Enumerated from systemd rather than from anything the framework wrote down:
    a record of what we started is a record of our intent, and after a crash the
    two differ exactly when it matters.
    """
    proc = _systemctl("list-units", "--type=scope", "--all", "--no-legend", "--plain")
    if proc.returncode != 0:
        logger.warning("fleet scopes: list-units failed: %s", proc.stderr.strip()[:200])
        return []
    found: List[Scope] = []
    for line in proc.stdout.splitlines():
        parts = line.split()
        if not parts:
            continue
        unit = parts[0]
        if not unit.startswith(SCOPE_PREFIX) or not unit.endswith(".scope"):
            continue
        scope = get(unit)
        if scope is not None:
            found.append(scope)
    return found


def stop(unit: str, *, grace: float = 5.0, kill_grace: float = 5.0) -> bool:
    """Stop a scope by name. True when it is gone afterwards.

    Stopping by name is what makes recovery possible at all (task 5.11): a pid
    is reused and a remembered one may name something else entirely, while the
    unit name is the identity systemd itself keeps.
    """
    unit = as_unit_name(unit)
    if not unit.startswith(SCOPE_PREFIX) or not unit.endswith(".scope"):
        raise ScopeError(f"refusing to stop {unit}: not a framework-owned agent scope")

    logger.info("fleet scopes: stopping %s (grace %ss)", unit, grace)
    # `--no-block` on purpose. A plain `systemctl stop` waits for the unit to be
    # down, and an interactive agent commonly ignores SIGTERM — measured
    # 2026-08-18, an interactive shell in a scope kept `stop` blocked past 20s.
    # Waiting inside systemctl gives us no way to escalate; waiting here does.
    _systemctl("stop", "--no-block", unit)
    if _await_gone(unit, grace):
        logger.info("fleet scopes: %s stopped on SIGTERM", unit)
        return True

    # Escalation, stated rather than silent. "Stopping is a deliberate act"
    # (task 5.4) is only true if it finishes; a stop that hangs forever is not a
    # gentler stop, it is a stop that did not happen.
    logger.warning("fleet scopes: %s ignored SIGTERM after %ss, sending SIGKILL", unit, grace)
    _systemctl("kill", "--signal=SIGKILL", unit)
    if _await_gone(unit, kill_grace):
        logger.info("fleet scopes: %s stopped on SIGKILL", unit)
        return True

    logger.error("fleet scopes: %s still active after SIGKILL", unit)
    return False


#: States in which systemd still has work to do on a unit. None of them is
#: `active`, and every one of them can hold live processes — which is exactly
#: why "not active" is the wrong question to ask when stopping.
LIVE_STATES = frozenset({"active", "activating", "deactivating", "reloading"})


def is_gone(unit: str) -> bool:
    """Whether a scope is REALLY gone — no processes left, not merely not-`active`.

    MEASURED 2026-08-18 on a live interactive agent, and the defect this replaces
    failed in the reassuring direction: `stop()` returned `gone=True` in **0.0
    seconds** and logged "stopped on SIGTERM" while `systemctl show` reported
    `deactivating` and the agent's pid was **still alive**. The old check was
    `not scope.active`, and `active` is the string comparison `ActiveState ==
    "active"` — so every intermediate state read as gone the instant the stop was
    requested, before anything had died.

    Two things make it worth this much comment. It is **load-bearing for task
    5.11**: `recover()` stops an orphaned scope and re-reads before resuming,
    precisely so a resume never lands on a live session — but a re-read that asks
    the same wrong question returns the same wrong answer, so the guard against
    the §6.1 silent fork was open. And the surface would have reported an agent
    as stopped while it was running, which is the false-value class.

    So the question asked is about the PROCESSES, with the state as a secondary
    check rather than the primary one: a cgroup that still holds a pid is not
    gone, whatever systemd calls the unit at that moment.
    """
    return scope_is_gone(get(unit))


def scope_is_gone(scope: Optional[Scope]) -> bool:
    """The same question asked of a Scope already in hand.

    Separate from `is_gone` so a caller that already holds the object — every
    caller iterating `list_scopes()` — does not pay a second `systemctl show`
    per unit just to re-derive what it is looking at. One definition, two
    entry points, so the two cannot drift.
    """
    if scope is None:
        return True
    # The processes are the fact. A cgroup that still holds a pid is not gone,
    # whatever systemd calls the unit at this moment.
    if scope.pids:
        return False
    return scope.state not in LIVE_STATES


def _await_gone(unit: str, seconds: float, interval: float = 0.2) -> bool:
    import time
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if is_gone(unit):
            return True
        time.sleep(interval)
    return is_gone(unit)


def scope_of(pid: int) -> Optional[str]:
    """The framework scope a pid belongs to, or None.

    Read from the process's own cgroup line rather than by matching what we
    started: this answers for a process the current owner never started, which
    is the case recovery has to handle.
    """
    try:
        with open(f"/proc/{pid}/cgroup", "r") as fh:
            raw = fh.read()
    except OSError:
        return None
    for line in raw.splitlines():
        _, _, path = line.partition("::")
        segment = os.path.basename(path.strip() or line.strip())
        if segment.startswith(SCOPE_PREFIX) and segment.endswith(".scope"):
            return segment
    return None
