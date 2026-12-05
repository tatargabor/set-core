"""Heavy runs — bounded local slots, offload to registered hosts (change offload-heavy-runs).

Layer 1 (abstract): no project-type knowledge. A heavy run is whatever the caller hands to
`set-run-heavy`; the only project-aware inputs are the machine-local configuration keys below.

Measured 2026-12-05 while designing it — the three facts the shape rests on:
- `node --test` starts one worker per available CPU minus one, and `--test-concurrency` is
  refused in `NODE_OPTIONS`; CPU affinity, however, is inherited by every child and node sizes
  its pool by it. So a local slot is a CPU set, not a per-tool flag.
- The macOS host ships `openrsync`; `rsync -a --delete --exclude=/.git/ --exclude-from=<git's
  ignored list>` against it deletes what the tree dropped and leaves the host's own ignored
  output (`node_modules`) alone.
- This machine is the only one that sends runs to the hosts, so the slots of a host are
  `flock`ed files HERE: nothing to clean up on the host after a crash.

Nothing here logs or records a command's text, its output, or the environment.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import logging
import os
import platform
import re
import shlex
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from . import local_config

logger = logging.getLogger(__name__)

# --------------------------------------------------------------------------- configuration

K = "heavy_runs."
DEFAULTS: Dict[str, Any] = {
    "max_load_per_core": 0.75,
    "min_mem_available_pct": 15.0,
    "local_slots": 2,
    "cpus_per_slot": 8,
    "wait_poll_s": 30,
}
HOST_DEFAULTS: Dict[str, Any] = {"root": "set-offload", "executor": "native", "slots": 2,
                                 "max_load_per_core": 0.7}
EXECUTORS = ("native", "docker")
LOCKFILES = ("package-lock.json", "pnpm-lock.yaml", "yarn.lock", "uv.lock", "poetry.lock",
             "requirements.txt", "requirements-dev.txt", "Pipfile.lock")
#: Heavy commands the agent gate recognises; `heavy_runs.patterns` replaces the list.
DEFAULT_PATTERNS = (
    r"(^|[\s;&|(])(npm|pnpm|yarn|bun)\s+(run\s+)?(test|check|coverage)\b",
    r"(^|[\s;&|(])node\b[^;&|]*\s--test\b",
    r"--test-coverage\b",
    r"(^|[\s;&|(])(npx\s+)?(vitest|jest|playwright\s+test)\b",
    r"(^|[\s;&|(])(python3?\s+-m\s+)?pytest\b",
)
EXIT_NO_WAIT = 75
SSH_OPTS = ("-o", "BatchMode=yes", "-o", "ConnectTimeout=8")
PROBE_TIMEOUT_S = 10
#: Kept BESIDE the synced tree, not in it: `rsync --delete` removes what the tree does not hold, so a
#: mark inside it vanished on every sync and every run re-ran the prepare (measured 2026-12-05).
PREPARE_MARKS = ".set-heavy-prepared"

Getter = Callable[..., Any]


def _num(get: Getter, key: str, project: Optional[str] = None) -> float:
    raw = get(K + key, project=project, default=None)
    try:
        return float(raw) if raw is not None else float(DEFAULTS[key])
    except (TypeError, ValueError):
        logger.warning("heavy runs: %s%s=%r is not a number; using %s", K, key, raw, DEFAULTS[key])
        return float(DEFAULTS[key])


def _truthy(value: Any) -> bool:
    return str(value).strip().lower() in ("1", "true", "yes", "on")


def _list(value: Any) -> List[str]:
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return [str(v).strip() for v in value if str(v).strip()]
    text = str(value).strip()
    if text.startswith("["):
        try:
            return [str(v).strip() for v in json.loads(text) if str(v).strip()]
        except ValueError:
            logger.warning("heavy runs: a list value is not valid JSON; reading it as comma-separated")
    return [p.strip() for p in text.split(",") if p.strip()]


@dataclass
class Host:
    name: str
    ssh: str
    root: str = HOST_DEFAULTS["root"]
    executor: str = HOST_DEFAULTS["executor"]
    platform: str = "linux"
    slots: int = HOST_DEFAULTS["slots"]
    max_load_per_core: float = HOST_DEFAULTS["max_load_per_core"]
    #: Facts of THIS host a run needs (e.g. where its browser is: `CHROME`). Set on the host for
    #: every run; never the caller's environment. Measured 2026-12-05: a consumer's 523 browser
    #: tests skipped on the macOS host until `CHROME` named its Chromium.
    env: Dict[str, str] = field(default_factory=dict)


def hosts(get: Getter = local_config.get) -> List[Host]:
    """`heavy_runs.hosts`: a JSON list of {name, ssh, root, executor, platform, slots, max_load_per_core}."""
    raw = get(K + "hosts", default=None)
    if raw in (None, ""):
        return []
    try:
        items = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError:
        logger.warning("heavy runs: heavy_runs.hosts is not valid JSON; no hosts")
        return []
    out: List[Host] = []
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict) or not item.get("name") or not item.get("ssh"):
            logger.warning("heavy runs: a host entry without name or ssh is skipped")
            continue
        executor = str(item.get("executor") or HOST_DEFAULTS["executor"])
        if executor not in EXECUTORS:
            logger.warning("heavy runs: host %s has unknown executor %r; skipped", item.get("name"), executor)
            continue
        try:
            out.append(Host(name=str(item["name"]), ssh=str(item["ssh"]),
                            root=str(item.get("root") or HOST_DEFAULTS["root"]), executor=executor,
                            platform=str(item.get("platform") or "linux").lower(),
                            slots=max(1, int(item.get("slots") or HOST_DEFAULTS["slots"])),
                            max_load_per_core=float(item.get("max_load_per_core")
                                                    or HOST_DEFAULTS["max_load_per_core"]),
                            env={str(k): str(v) for k, v in (item.get("env") or {}).items()
                                 if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", str(k))}))
        except (TypeError, ValueError):
            logger.warning("heavy runs: host %s has a bad number; skipped", item.get("name"))
    return out


@dataclass
class ProjectRules:
    offload: bool
    platforms: List[str]
    image: str
    prepare: str
    prepare_key: List[str]


def this_platform() -> str:
    return platform.system().lower()


def project_rules(project: str, get: Getter = local_config.get) -> ProjectRules:
    platforms = [p.lower() for p in _list(get(K + "platforms", project=project, default=None))]
    return ProjectRules(
        offload=_truthy(get(K + "offload", project=project, default=None)),
        platforms=platforms or [this_platform()],
        image=str(get(K + "image", project=project, default="") or "").strip(),
        prepare=str(get(K + "prepare", project=project, default="") or "").strip(),
        prepare_key=_list(get(K + "prepare_key", project=project, default=None)),
    )


def patterns(get: Getter = local_config.get) -> List[re.Pattern]:
    raw = _list(get(K + "patterns", default=None)) or list(DEFAULT_PATTERNS)
    out = []
    for p in raw:
        try:
            out.append(re.compile(p))
        except re.error:
            logger.warning("heavy runs: pattern %r does not compile; skipped", p)
    return out


def state_dir() -> Path:
    base = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
    return Path(base) / "set-core" / "heavy-runs"


# --------------------------------------------------------------------------- measurement

@dataclass
class Machine:
    load_per_core: float
    mem_available_pct: float
    cpus: int


def measure_machine() -> Machine:
    cpus = os.cpu_count() or 1
    load = os.getloadavg()[0] / cpus
    avail = 100.0
    try:
        info = {}
        for line in Path("/proc/meminfo").read_text().splitlines():
            k, _, v = line.partition(":")
            info[k] = float(v.split()[0])
        avail = 100.0 * info["MemAvailable"] / info["MemTotal"]
    except (OSError, KeyError, ValueError, ZeroDivisionError):
        logger.debug("heavy runs: /proc/meminfo unreadable; memory not considered")
    return Machine(load_per_core=load, mem_available_pct=avail, cpus=cpus)


def pressure(m: Machine, get: Getter = local_config.get) -> Optional[str]:
    """Why this machine has no room for another heavy run (load or memory), or None."""
    max_load = _num(get, "max_load_per_core")
    min_mem = _num(get, "min_mem_available_pct")
    if m.load_per_core > max_load:
        return f"load per core {m.load_per_core:.2f} > {max_load:.2f}"
    if m.mem_available_pct < min_mem:
        return f"available memory {m.mem_available_pct:.0f}% < {min_mem:.0f}%"
    return None


_NUM = re.compile(r"\d+(?:[.,]\d+)?")


def parse_probe(text: str) -> Optional[Tuple[float, int]]:
    """(load average over one minute, cores) from the probe's two lines; macOS prints `{ 1,16 ... }`."""
    lines = [l for l in (text or "").splitlines() if l.strip()]
    if len(lines) < 2:
        return None
    nums = _NUM.findall(lines[0])
    cores = _NUM.findall(lines[-1])
    if not nums or not cores:
        return None
    try:
        return float(nums[0].replace(",", ".")), max(1, int(float(cores[0].replace(",", "."))))
    except ValueError:
        return None


PROBE_CMD = ("cat /proc/loadavg 2>/dev/null || sysctl -n vm.loadavg; "
             "getconf _NPROCESSORS_ONLN 2>/dev/null || sysctl -n hw.ncpu")


def probe_host(host: Host, run=subprocess.run) -> Optional[float]:
    """The host's load per core, measured over ssh within PROBE_TIMEOUT_S; None when unreachable."""
    try:
        res = run(["ssh", *SSH_OPTS, host.ssh, PROBE_CMD], capture_output=True, text=True,
                  timeout=PROBE_TIMEOUT_S)
    except (OSError, subprocess.TimeoutExpired) as exc:
        logger.info("heavy runs: host %s unreachable (%s)", host.name, type(exc).__name__)
        return None
    parsed = parse_probe(res.stdout) if res.returncode == 0 else None
    if parsed is None:
        logger.info("heavy runs: host %s probe failed (exit %s)", host.name, res.returncode)
        return None
    load, cores = parsed
    return load / cores


# --------------------------------------------------------------------------- slots

class Slot:
    """A non-blocking `flock` on one slot file, held until released or the process dies."""

    def __init__(self, path: Path, index: int):
        self.path, self.index, self._fd = path, index, None

    def try_acquire(self) -> bool:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            os.close(fd)
            return False
        self._fd = fd
        return True

    def release(self) -> None:
        if self._fd is not None:
            try:
                fcntl.flock(self._fd, fcntl.LOCK_UN)
            finally:
                os.close(self._fd)
                self._fd = None


def take_slot(directory: Path, count: int) -> Optional[Slot]:
    for i in range(count):
        slot = Slot(directory / f"slot-{i}.lock", i)
        if slot.try_acquire():
            return slot
    return None


def held_slots(directory: Path, count: int) -> int:
    held = 0
    for i in range(count):
        slot = Slot(directory / f"slot-{i}.lock", i)
        if slot.try_acquire():
            slot.release()
        else:
            held += 1
    return held


def slot_cpus(index: int, per_slot: int, total: int) -> List[int]:
    """The CPUs of local slot `index`: disjoint blocks of `per_slot`, wrapping when the machine is small."""
    per_slot = max(1, min(per_slot, total))
    start = (index * per_slot) % total
    return [(start + k) % total for k in range(per_slot)]


# --------------------------------------------------------------------------- project and tree

def repo_root(cwd: str, run=subprocess.run) -> Optional[str]:
    try:
        res = run(["git", "-C", cwd, "rev-parse", "--show-toplevel"], capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return res.stdout.strip() if res.returncode == 0 and res.stdout.strip() else None


def project_name(root: str, registry: Optional[Path] = None) -> str:
    """The registered name of the project at `root`, else the directory name."""
    registry = registry or Path.home() / ".config" / "set-core" / "projects.json"
    try:
        data = json.loads(registry.read_text())
        projects = data.get("projects", data) if isinstance(data, dict) else {}
        real = os.path.realpath(root)
        for name, entry in (projects or {}).items():
            if isinstance(entry, dict) and entry.get("path") and \
                    os.path.realpath(os.path.expanduser(str(entry["path"]))) == real:
                return str(name)
    except (OSError, ValueError, AttributeError):
        logger.debug("heavy runs: project registry unreadable; using the directory name")
    return os.path.basename(os.path.realpath(root))


def lock_hash(root: str, names: Sequence[str]) -> str:
    h = hashlib.sha256()
    for name in sorted(set(names) or set(LOCKFILES)):
        p = Path(root) / name
        if p.is_file():
            h.update(name.encode() + b"\0" + p.read_bytes() + b"\0")
    return h.hexdigest()[:16]


# --------------------------------------------------------------------------- the decision

@dataclass
class Decision:
    where: str                      # "local" | "host" | "wait"
    why: str = ""
    slot: Optional[Slot] = None
    host: Optional[Host] = None


def host_qualifies(host: Host, rules: ProjectRules) -> Optional[str]:
    """Why the project may not use this host, or None. Configuration only — no measurement."""
    if not rules.offload:
        return "the project has not opted in (heavy_runs.offload)"
    if host.platform not in rules.platforms:
        return f"platform {host.platform} not in the project's {','.join(rules.platforms)}"
    if host.executor == "docker" and not rules.image:
        return "a docker host needs the project's heavy_runs.image"
    return None


def decide(*, project: str, local_only: bool, get: Getter = local_config.get,
           machine: Callable[[], Machine] = measure_machine,
           probe: Callable[[Host], Optional[float]] = probe_host,
           base: Optional[Path] = None, can_offload: bool = True) -> Decision:
    base = base or state_dir()
    m = machine()
    why = pressure(m, get)
    if why is None:
        slot = take_slot(base / "local", int(_num(get, "local_slots")))
        if slot is not None:
            return Decision("local", slot=slot)
        why = f"all {int(_num(get, 'local_slots'))} local slots are held"
    if local_only or not can_offload:
        return Decision("wait", why=why + ("" if local_only else "; not a git tree, so it cannot leave"))
    rules = project_rules(project, get)
    reasons = []
    for host in hosts(get):
        not_ok = host_qualifies(host, rules)
        if not_ok:
            reasons.append(f"{host.name}: {not_ok}")
            continue
        slot = take_slot(base / "hosts" / host.name, host.slots)
        if slot is None:
            reasons.append(f"{host.name}: its {host.slots} slots are held")
            continue
        load = probe(host)
        if load is None or load > host.max_load_per_core:
            slot.release()
            reasons.append(f"{host.name}: " + ("unreachable" if load is None else f"load per core {load:.2f}"))
            continue
        return Decision("host", why=why, slot=slot, host=host)
    if not reasons:
        reasons.append("no host is registered (heavy_runs.hosts)" if rules.offload
                       else "the project has not opted in (heavy_runs.offload)")
    return Decision("wait", why=why + "; " + "; ".join(reasons))


# --------------------------------------------------------------------------- running

def shell_text(argv: Sequence[str]) -> str:
    """One argument is a shell command line; several are an argv, quoted for a shell."""
    return argv[0] if len(argv) == 1 else shlex.join(argv)


def run_local(argv: Sequence[str], cpus: Optional[List[int]], popen=subprocess.Popen) -> int:
    def pin():
        if cpus and hasattr(os, "sched_setaffinity"):
            os.sched_setaffinity(0, cpus)
    args = ["bash", "-c", argv[0]] if len(argv) == 1 else list(argv)
    try:
        proc = popen(args, preexec_fn=pin)
    except OSError as exc:
        print(f"set-run-heavy: cannot start the command ({type(exc).__name__})", file=sys.stderr)
        return 127
    try:
        return proc.wait()
    except KeyboardInterrupt:
        proc.terminate()
        return proc.wait()


class TransportError(Exception):
    """The tree could not be synced or prepared on the host; the run never started there."""


def _ssh(host: Host, command: str) -> List[str]:
    return ["ssh", *SSH_OPTS, host.ssh, command]


def remote_dir(host: Host, project: str) -> str:
    return f"{host.root.rstrip('/')}/{project}"


def ignored_list(root: str, run=subprocess.run) -> List[str]:
    res = run(["git", "-C", root, "ls-files", "--others", "--ignored", "--exclude-standard", "--directory", "-z"],
              capture_output=True, text=True, timeout=60)
    if res.returncode != 0:
        raise TransportError("git could not list the ignored files")
    return ["/" + p for p in res.stdout.split("\0") if p]


def executor_command(host: Host, rules: ProjectRules, rdir: str, rel: str, text: str) -> str:
    """The remote shell command that runs `text` in `rdir/rel` through the host's executor."""
    work = f"{rdir}/{rel}".rstrip("/") if rel and rel != "." else rdir
    if host.executor == "docker":
        sub = "/w" + (f"/{rel}" if rel and rel != "." else "")
        envs = "".join(f"-e {shlex.quote(k + '=' + v)} " for k, v in sorted(host.env.items()))
        return (f'docker run --rm --user "$(id -u):$(id -g)" -v "$HOME/{rdir}:/w" -w {shlex.quote(sub)} {envs}'
                f"{shlex.quote(rules.image)} sh -c {shlex.quote(text)}")  # alpine images have no bash
    exports = "".join(f"export {k}={shlex.quote(v)}; " for k, v in sorted(host.env.items()))
    return "bash -lc " + shlex.quote(f"{exports}cd {shlex.quote(work)} && {text}")


def sync(host: Host, project: str, root: str, run=subprocess.run) -> None:
    rdir = remote_dir(host, project)
    made = run(_ssh(host, f"mkdir -p {shlex.quote(rdir)}"), capture_output=True, text=True, timeout=30)
    if made.returncode != 0:
        raise TransportError(f"could not create {rdir} on {host.name} (exit {made.returncode})")
    with tempfile.NamedTemporaryFile("w", prefix="set-heavy-ignored-", suffix=".txt", delete=False) as fh:
        fh.write("\n".join(ignored_list(root, run=run)) + "\n")
        excludes = fh.name
    try:
        # .git travels too (measured 2026-12-05: without it 12 of 2428 tests of a consumer failed
        # remotely that pass here — they read HEAD, the ignore rules and the history). Its pack
        # files rarely change, so rsync moves little after the first run. Lock files are a torn
        # moment of a concurrent local git command, never state.
        res = run(["rsync", "-a", "--delete", "--exclude=/.git/**.lock", f"--exclude-from={excludes}",
                   "-e", "ssh " + " ".join(SSH_OPTS), root.rstrip("/") + "/", f"{host.ssh}:{rdir}/"],
                  capture_output=True, text=True, timeout=1800)
    finally:
        os.unlink(excludes)
    if res.returncode != 0:
        raise TransportError(f"rsync to {host.name} failed (exit {res.returncode})")


def prepare(host: Host, project: str, root: str, rules: ProjectRules, run=subprocess.run) -> bool:
    """Run the project's prepare on the host when the lockfiles changed. True when it ran."""
    if not rules.prepare:
        return False
    rdir = remote_dir(host, project)
    # The prepare command is part of the key: a changed prepare must run even on an unchanged lockfile.
    key = hashlib.sha256((lock_hash(root, rules.prepare_key) + "\0" + rules.prepare).encode()).hexdigest()[:16]
    mark = f"{host.root.rstrip('/')}/{PREPARE_MARKS}/{project}"
    seen = run(_ssh(host, f"cat {shlex.quote(mark)} 2>/dev/null"),
               capture_output=True, text=True, timeout=30)
    if seen.returncode == 0 and seen.stdout.strip() == key:
        return False
    print(f"set-run-heavy: preparing {project} on {host.name} (lockfiles changed)", file=sys.stderr)
    done = run(_ssh(host, executor_command(host, rules, rdir, ".", rules.prepare)), timeout=3600)
    if done.returncode != 0:
        raise TransportError(f"prepare on {host.name} failed (exit {done.returncode})")
    run(_ssh(host, f"mkdir -p {shlex.quote(os.path.dirname(mark))} && printf %s {shlex.quote(key)} > {shlex.quote(mark)}"),
        capture_output=True, text=True, timeout=30)
    return True


def run_remote(host: Host, project: str, root: str, rel: str, argv: Sequence[str], rules: ProjectRules,
               run=subprocess.run) -> int:
    """Sync, prepare if needed, run; the command's exit code. TransportError before it started."""
    sync(host, project, root, run=run)
    prepare(host, project, root, rules, run=run)
    cmd = executor_command(host, rules, remote_dir(host, project), rel, shell_text(argv))
    return run(_ssh(host, cmd)).returncode


# --------------------------------------------------------------------------- ledger

def record(entry: Dict[str, Any], base: Optional[Path] = None) -> None:
    base = base or state_dir()
    allowed = {"at", "project", "where", "wait_s", "run_s", "exit"}
    try:
        base.mkdir(parents=True, exist_ok=True)
        with open(base / "ledger.jsonl", "a", encoding="utf-8") as fh:
            fh.write(json.dumps({k: v for k, v in entry.items() if k in allowed}) + "\n")
    except OSError as exc:
        logger.warning("heavy runs: ledger not written (%s)", type(exc).__name__)


# --------------------------------------------------------------------------- the runner

def run_heavy(argv: Sequence[str], *, cwd: Optional[str] = None, local_only: bool = False, no_wait: bool = False,
              get: Getter = local_config.get, base: Optional[Path] = None,
              decide_fn: Callable[..., Decision] = decide, sleep=time.sleep, clock=time.time,
              local=run_local, remote=run_remote) -> int:
    cwd = cwd or os.getcwd()
    base = base or state_dir()
    root = repo_root(cwd)
    project = project_name(root or cwd)
    rel = os.path.relpath(os.path.realpath(cwd), os.path.realpath(root)) if root else "."
    start = clock()
    told = False
    while True:
        d = decide_fn(project=project, local_only=local_only, get=get, base=base, can_offload=root is not None)
        if d.where == "local":
            cpus = slot_cpus(d.slot.index, int(_num(get, "cpus_per_slot")), measure_machine().cpus)
            logger.info("heavy runs: %s runs locally in slot %d", project, d.slot.index)
            began = clock()
            try:
                code = local(argv, cpus)
            finally:
                d.slot.release()
            record({"at": began, "project": project, "where": "local", "wait_s": round(began - start, 1),
                    "run_s": round(clock() - began, 1), "exit": code}, base)
            return code
        if d.where == "host":
            print(f"set-run-heavy: this machine is busy ({d.why}); running on {d.host.name}", file=sys.stderr)
            began = clock()
            try:
                code = remote(d.host, project, root, rel, argv, project_rules(project, get))
            except (TransportError, OSError, subprocess.TimeoutExpired) as exc:
                print(f"set-run-heavy: offload to {d.host.name} failed: {exc or type(exc).__name__}; "
                      f"back to the local decision", file=sys.stderr)
                logger.warning("heavy runs: offload of %s to %s failed (%s)", project, d.host.name, type(exc).__name__)
                d.slot.release()
                local_only = True
                continue
            finally:
                if d.slot is not None:
                    d.slot.release()
            record({"at": began, "project": project, "where": d.host.name, "wait_s": round(began - start, 1),
                    "run_s": round(clock() - began, 1), "exit": code}, base)
            return code
        if no_wait:
            print(f"set-run-heavy: no room ({d.why}); not waiting", file=sys.stderr)
            return EXIT_NO_WAIT
        if not told:
            print(f"set-run-heavy: waiting for room — {d.why}", file=sys.stderr)
            told = True
        sleep(_num(get, "wait_poll_s"))


# --------------------------------------------------------------------------- the agent gate

def saturated(get: Getter = local_config.get, machine: Callable[[], Machine] = measure_machine,
              base: Optional[Path] = None) -> Optional[str]:
    why = pressure(machine(), get)
    if why:
        return why
    n = int(_num(get, "local_slots"))
    if held_slots((base or state_dir()) / "local", n) >= n:
        return f"all {n} local slots are held"
    return None


RUNNER = re.compile(r"(^|[\s;&|(])set-run-heavy\b")


def gate(command: str, get: Getter = local_config.get, sat: Callable[[], Optional[str]] = None) -> Optional[str]:
    """The refusal text for a direct heavy command while the machine is saturated, else None."""
    if not command or RUNNER.search(command):
        return None
    if not any(p.search(command) for p in patterns(get)):
        return None
    why = (sat or (lambda: saturated(get)))()
    if not why:
        return None
    return (f"This machine is saturated ({why}). Run the heavy command through the runner, which waits "
            f"for a slot or offloads it to a free host:\n  set-run-heavy -- {shlex.quote(command)}")
