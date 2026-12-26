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
import math
import os
import platform
import re
import secrets
import shlex
import signal
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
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
    #: Under `prefer remote` a run waits at most this long for a FULL host before it takes a local
    #: slot (when this machine has room). 0 = take a local slot at once.
    "max_wait_s": 600,
    #: A run that passes this many seconds is stopped (0 = no limit). Measured 2026-12-05: browser
    #: tests that hung on a host held its slot with no end; per project with `--project`.
    "max_run_s": 3600,
}
HOST_DEFAULTS: Dict[str, Any] = {"root": "set-offload", "executor": "native", "slots": 2,
                                 "max_load_per_core": 0.7, "min_free_gb": 3.0}
EXECUTORS = ("native", "docker")
LOCKFILES = ("package-lock.json", "pnpm-lock.yaml", "yarn.lock", "uv.lock", "poetry.lock",
             "requirements.txt", "requirements-dev.txt", "Pipfile.lock")
#: Heavy commands the agent gate recognises; `heavy_runs.patterns` replaces the list.
#: A package manager's call up to the script's name: flags may stand before and after `run`, and the
#: ones that name a directory or a workspace take a value (B-379: `npm run -s check` passed the gate).
_PM_FLAGS = r"(?:(?:(?:--prefix|--dir|--filter|--workspace|-C|-w)\s+[^-\s]\S*|-\S+)\s+)*"
_PM = r"(^|[\s;&|(])(npm|pnpm|yarn|bun)\s+" + _PM_FLAGS + r"(run(-script)?\s+)?" + _PM_FLAGS
#: The forms whose product is files in the tree: the refusal says they are not copied back.
BUILD_PATTERNS = (
    _PM + r"build\b",
    r"(^|[\s;&|(/])next\s+build\b",
)
DEFAULT_PATTERNS = (
    # `check:<name>` is one sub-check and stays light; every `test:<name>` is a suite.
    _PM + r"(test|coverage|lint|typecheck|type-check|check(?![:\w]))\b",
    *BUILD_PATTERNS,
    # `tsc` only where it is the command (also behind npx/exec/timeout), never as an argument.
    r"(^|[;&|(]\s*|\b(npx|exec|timeout\s+\S+)\s+)(\S*/)?tsc(?![\w./-])(?!\s+(--version|-v|--help|-h|--init)\b)",
    r"(^|[\s;&|(])node\b[^;&|]*\s--test\b",
    r"--test-coverage\b",
    r"(^|[\s;&|(])(npx\s+)?(vitest|jest|playwright\s+test)\b",
    r"(^|[\s;&|(])(python3?\s+-m\s+)?pytest\b",
)
EXIT_NO_WAIT = 75
EXIT_TIMEOUT = 124  # what timeout(1) returns
EXIT_INTERRUPTED = 130
STOP_GRACE_S = 10
PREPARE_LIMIT_S = 3600
#: A `before` hook may have to wait for a VM to shut down; an `after` hook only starts things.
HOOK_LIMIT_S = 600
#: Outside `.set/`, which git ignores in set-core and in deployed trees: a Dockerfile there would be
#: neither committed nor synced (change project-built-run-images, D4).
DEFAULT_DOCKERFILE = ".set-run-image/Dockerfile"
BASE_DOCKERFILE = Path(__file__).resolve().parents[2] / "templates" / "run-image" / "base.Dockerfile"
#: Beside the synced trees, like the prepare marks: the base definition shipped to the host.
BASE_DIR = ".set-heavy-base"
#: Beside the synced trees: one file per running remote command holding its process group, so a
#: stop reaches the whole remote tree. Measured 2026-12-05: killing the local runner left every
#: remote test worker running — an ssh without a terminal does not pass the signal on.
RUN_GROUPS = ".set-heavy-runs"
#: The alive probes: a long test with no output was cut as idle and ssh ended with 255
#: (B-397, measured 2026-12-23). 8 unanswered probes, 15 s apart, before ssh gives up.
SSH_OPTS = ("-o", "BatchMode=yes", "-o", "ConnectTimeout=8", "-o", "ServerAliveInterval=15",
            "-o", "ServerAliveCountMax=8", "-o", "TCPKeepAlive=yes")
#: rsync exits that mean "something changed while copying" (partial transfer / vanished files).
RSYNC_RETRY = (23, 24)
#: The runner's notice, and the gate's reason, while `heavy_runs.prefer` is `remote`.
PREFER_WHY = "this machine sends heavy runs to a host first (heavy_runs.prefer remote)"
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


def run_limit(get: Getter, project: Optional[str] = None) -> Optional[float]:
    """`heavy_runs.max_run_s` as a wait timeout: None for 0 (no limit) and for a value that is not
    a positive finite number — a typo must not stop every run at once."""
    value = _num(get, "max_run_s", project)
    if value == 0:
        return None
    if not math.isfinite(value) or value < 0:
        logger.warning("heavy runs: %smax_run_s=%r is not a positive number; no limit", K, value)
        return None
    return value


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
    #: Commands run HERE, on the machine that runs set-run-heavy, around each run on this host
    #: (change project-built-run-images): `before` makes room or refuses (a non-zero exit sends the
    #: run to the next host, else this machine), `after` gives back what `before` took, whatever
    #: happened to the run. Here, not on the host: what decides — a booking, a cloud API — lives on
    #: the controller (measured 2026-12-05: the box bookings exist only here). They get
    #: SET_HEAVY_HOST, SET_HEAVY_SSH and SET_HEAVY_RUNNER_PID, and reach the host themselves. On a host
    #: with more than one slot the hooks count their holders by that pid.
    before: str = ""
    after: str = ""
    #: A host with less free than this where the copies go, or on /tmp, takes no run (0 = no
    #: check). Measured 2026-12-24: a host at 319 MB free failed every run sent to it with ENOSPC.
    min_free_gb: float = HOST_DEFAULTS["min_free_gb"]


def hosts(get: Getter = local_config.get) -> List[Host]:
    """`heavy_runs.hosts`: a JSON list of {name, ssh, root, executor, platform, slots, max_load_per_core,
    min_free_gb}."""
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
                                 if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", str(k))},
                            before=str(item.get("before") or "").strip(),
                            after=str(item.get("after") or "").strip(),
                            min_free_gb=float(HOST_DEFAULTS["min_free_gb"] if item.get("min_free_gb") in (None, "")
                                              else item["min_free_gb"])))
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
    #: The project's own run-image Dockerfile, relative to the tree root, when it exists there.
    dockerfile: str = ""
    #: Hosts this project never uses (one that lacks what its prepare needs).
    skip_hosts: List[str] = field(default_factory=list)


def this_platform() -> str:
    return platform.system().lower()


def project_rules(project: str, get: Getter = local_config.get, root: Optional[str] = None) -> ProjectRules:
    platforms = [p.lower() for p in _list(get(K + "platforms", project=project, default=None))]
    wanted = str(get(K + "dockerfile", project=project, default="") or "").strip() or DEFAULT_DOCKERFILE
    dockerfile = wanted if root and (Path(root) / wanted).is_file() else ""
    if dockerfile and derived_from(root) is not None:
        dockerfile = ""  # an image and its build cache would keep a built tree's content on the host
    return ProjectRules(
        offload=_truthy(get(K + "offload", project=project, default=None)),
        platforms=platforms or [this_platform()],
        image=str(get(K + "image", project=project, default="") or "").strip(),
        prepare=str(get(K + "prepare", project=project, default="") or "").strip(),
        prepare_key=_list(get(K + "prepare_key", project=project, default=None)),
        dockerfile=dockerfile,
        skip_hosts=_list(get(K + "skip_hosts", project=project, default=None)),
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


def _registered(root: str, registry: Optional[Path] = None) -> Optional[str]:
    """The registered name whose path is exactly `root`, else None."""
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
    return None


def main_checkout(root: str, run=subprocess.run) -> Optional[str]:
    """The main checkout a worktree belongs to (the parent of git's common dir), else None."""
    try:
        res = run(["git", "-C", root, "rev-parse", "--path-format=absolute", "--git-common-dir"],
                  capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired):
        return None
    common = res.stdout.strip() if res.returncode == 0 else ""
    return os.path.dirname(common.rstrip("/")) if common else None


#: Set by the script that BUILDS a tree out of a project (a release extract, a generated site):
#: `git config set-core.heavy-project <registered name>`. Only the tree's own `.git/config` is read,
#: which no clone carries, so a repository cannot name a project for itself.
DECLARE_KEY = "set-core.heavy-project"


def _declared(root: str, registry: Optional[Path] = None, run=subprocess.run) -> Optional[str]:
    """The registered project this tree declares it was built from, else None."""
    try:
        res = run(["git", "-C", root, "config", "--local", "--get", DECLARE_KEY],
                  capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired):
        return None
    name = res.stdout.strip() if res.returncode == 0 else ""
    if not name:
        return None
    registry = registry or Path.home() / ".config" / "set-core" / "projects.json"
    try:
        data = json.loads(registry.read_text())
        projects = data.get("projects", data) if isinstance(data, dict) else {}
    except (OSError, ValueError, AttributeError):
        projects = {}
    if name in (projects or {}):
        return name
    logger.warning("heavy runs: %s names an unregistered project; ignored", DECLARE_KEY)
    return None


def derived_from(root: str, registry: Optional[Path] = None, run=subprocess.run) -> Optional[str]:
    """The project a BUILT tree declares, else None — always None for a registered checkout and its
    worktrees, whose copies on a host are kept."""
    if _registered(root, registry):
        return None
    main = main_checkout(root, run=run)
    if main and os.path.realpath(main) != os.path.realpath(root) and _registered(main, registry):
        return None
    return _declared(root, registry, run=run)


def project_name(root: str, registry: Optional[Path] = None, run=subprocess.run) -> str:
    """The registered name of the project at `root` — or of the main checkout a worktree of it
    belongs to, wherever the worktree lives — else the project the tree declares (DECLARE_KEY), else
    the one with the same origin, else the directory name.

    Measured 2026-12-05: worktrees kept outside the checkout (a cache directory) ran under their
    own directory name, so the project's opt-in, platforms and prepare never applied and every
    run stayed on this machine while a free host waited."""
    name = _registered(root, registry)
    if name:
        return name
    main = main_checkout(root, run=run)
    if main and os.path.realpath(main) != os.path.realpath(root):
        name = _registered(main, registry)
        if name:
            return name
    name = derived_from(root, registry, run=run)
    if name:
        return name
    # A separate clone of a registered project (measured 2026-12-05: a consumer's clone in a cache
    # directory ran as "<dir>-clone", locally, its project's opt-in ignored) is that project.
    name = _registered_by_origin(root, registry, run=run)
    if name:
        return name
    return os.path.basename(os.path.realpath(root))


def _origin_key(url: str) -> str:
    """`host/owner/repo` of a git remote URL, for comparison: scp form and https alike."""
    url = url.strip()
    if "://" in url:
        rest = url.split("://", 1)[1]
        host, _, path = rest.partition("/")
    else:
        host, _, path = url.partition(":")
    host = host.rsplit("@", 1)[-1].split(":")[0].lower()
    path = path.strip("/").lower()
    path = path[:-4] if path.endswith(".git") else path
    return f"{host}/{path}" if host and path else ""


def _origin(root: str, run=subprocess.run) -> str:
    try:
        res = run(["git", "-C", root, "remote", "get-url", "origin"], capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return _origin_key(res.stdout) if res.returncode == 0 else ""


def _registered_by_origin(root: str, registry: Optional[Path] = None, run=subprocess.run) -> Optional[str]:
    """The registered project whose checkout has the same `origin` as `root`, else None."""
    mine = _origin(root, run=run)
    if not mine:
        return None
    registry = registry or Path.home() / ".config" / "set-core" / "projects.json"
    try:
        data = json.loads(registry.read_text())
        projects = data.get("projects", data) if isinstance(data, dict) else {}
    except (OSError, ValueError, AttributeError):
        return None
    for name, entry in (projects or {}).items():
        path = entry.get("path") if isinstance(entry, dict) else None
        if path and os.path.isdir(os.path.expanduser(str(path))) and \
                _origin(os.path.expanduser(str(path)), run=run) == mine:
            return str(name)
    return None


def tree_name(project: str, root: str, registry: Optional[Path] = None, run=subprocess.run) -> str:
    """The synced tree's name on a host: the project's own for its registered checkout; for any
    other tree — a worktree or clone of it, or an unregistered tree — its directory name and a
    short hash of its path, so no two trees ever share one synced copy (measured 2026-12-05: two
    review clones both named `repo` synced into one copy on the host)."""
    real = os.path.realpath(root)
    if _registered(root, registry):
        return project
    base = os.path.basename(real)
    tag = hashlib.sha256(real.encode()).hexdigest()[:6]
    return f"{base}-{tag}" if base == project else f"{project}--{base}-{tag}"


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
    full: bool = False              # a wait for a host that is only full (bounded by max_wait_s)
    blind: bool = False             # the process table was unreadable: local room counted as none (bounded by max_wait_s)


def host_qualifies(host: Host, rules: ProjectRules) -> Optional[str]:
    """Why the project may not use this host, or None. Configuration only — no measurement."""
    if not rules.offload:
        return "the project has not opted in (heavy_runs.offload)"
    if host.name in rules.skip_hosts:
        return "the project skips this host (heavy_runs.skip_hosts)"
    if host.platform not in rules.platforms:
        return f"platform {host.platform} not in the project's {','.join(rules.platforms)}"
    if host.executor == "docker" and not (rules.dockerfile or rules.image):
        return f"a docker host needs the project's own {DEFAULT_DOCKERFILE} (or heavy_runs.dockerfile) or a heavy_runs.image"
    return None


def prefers_remote(get: Getter = local_config.get) -> bool:
    """`heavy_runs.prefer remote`: this machine sends heavy runs to a host first (change
    heavy-run-prefer-remote). Owner, 2026-12-05: if it runs faster there, run it there by default,
    and here only when there is no room there; each machine decides for itself."""
    return str(get(K + "prefer", default="local") or "local").strip().lower() == "remote"


class _Reasons(list):
    """The skip reasons as prose, plus `full`: the hosts that are only BUSY — reachable, but every
    slot held or the load over the limit (a structured marker, so nothing matches prose)."""

    def __init__(self) -> None:
        super().__init__()
        self.full: List[str] = []


def _host_decision(rules: "ProjectRules", why: str, get: Getter, probe: Callable[[Host], Optional[float]],
                   base: Path, skip: Sequence[str]) -> Tuple[Optional[Decision], List[str]]:
    """The first registered host that qualifies and has room, else None and the reasons."""
    reasons = _Reasons()
    for host in hosts(get):
        if host.name in skip:
            reasons.append(f"{host.name}: refused or failed this run")
            continue
        not_ok = host_qualifies(host, rules)
        if not_ok:
            reasons.append(f"{host.name}: {not_ok}")
            continue
        slot = take_slot(base / "hosts" / host.name, host.slots)
        if slot is None:
            load = probe(host)
            reasons.append(f"{host.name}: its {host.slots} slots are held")
            if load is None:
                reasons[-1] += " and it is unreachable"
            else:
                if load > host.max_load_per_core:
                    reasons[-1] += f" and its load per core is {load:.2f}"
                reasons.full.append(host.name)
            continue
        load = probe(host)
        if load is not None:
            # B-412: sweep pending stops as soon as the host answers, even if its load is
            # currently over max_load_per_core (a runaway worker may be what pushed load up).
            sweep_pending_stops(host, base=base)
        if load is None or load > host.max_load_per_core:
            slot.release()
            reasons.append(f"{host.name}: " + ("unreachable" if load is None else f"load per core {load:.2f}"))
            if load is not None:
                # B-387: a load over the limit passes (often the last run still decaying). Falling
                # back at once put that run on this machine; wait for the host instead.
                reasons.full.append(host.name)
            continue
        return Decision("host", why=why, slot=slot, host=host), reasons
    return None, reasons


def _local_why(local_only: bool, can_offload: bool, prefer: bool,
               rules: Optional[ProjectRules], reasons: List[str]) -> str:
    """Why a run took a local slot, for the ledger. Measured 2026-12-05: under `prefer remote` an
    opted-in project still ran 49 of 61 runs here in 3 h, and the ledger could not say why."""
    if local_only:
        return "local only (--local)"
    if not can_offload:
        return "not a git tree"
    if not prefer:
        return "room here (heavy_runs.prefer local)"
    if rules is None or not rules.offload:
        return "not opted in (heavy_runs.offload)"
    return "; ".join(reasons) or "no host qualifies"


BLIND_WHY = "process table unreadable; the local slots are counted as taken"

#: Why the process table was last unreadable in this process: a type or an exit code, never a payload.
#: The caller that owns the one warning of a run reads it, so a per-poll site only logs at debug.
_blind_cause = "unknown"


def _note_blind(cause: str) -> None:
    global _blind_cause
    _blind_cause = cause
    logger.debug("heavy runs: process table unreadable (%s)", cause)


def decide(*, project: str, local_only: bool, get: Getter = local_config.get,
           machine: Callable[[], Machine] = measure_machine,
           probe: Callable[[Host], Optional[float]] = probe_host,
           base: Optional[Path] = None, can_offload: bool = True, root: Optional[str] = None,
           skip: Sequence[str] = (), direct_count: Callable[[], Optional[int]] = None,
           waited_s: float = 0.0) -> Decision:
    direct_count = direct_count or (lambda: direct_runs(get))
    base = base or state_dir()
    rules = None
    reasons: List[str] = []
    full_wait = ""
    if prefers_remote(get) and not local_only and can_offload:
        rules = project_rules(project, get, root)
        if rules.offload:
            d, reasons = _host_decision(rules, PREFER_WHY, get, probe, base, skip)
            if d is not None:
                return d
            if reasons.full and waited_s < _num(get, "max_wait_s"):
                # A busy host is not gone: wait for it instead of loading this machine,
                # but only up to max_wait_s.
                return Decision("wait", full=True,
                                why="; ".join(reasons) + " (waiting for room there; heavy_runs.prefer remote)")
            if waited_s > 0:
                # The note states a wait that HAPPENED: not a full host that was never waited for
                # (max_wait_s 0), and not silence when the host has since stopped being full.
                still_full = f" ({', '.join(reasons.full)})" if reasons.full else ""
                full_wait = f"waited {int(waited_s)} s for a busy host{still_full}; "
    m = machine()
    why = pressure(m, get)
    blind = False
    n = int(_num(get, "local_slots"))
    if why is None:
        direct = direct_count()
        if direct is None:
            # B-339: a blind machine is not an idle one. No local slot while the table is unreadable.
            blind, why = True, BLIND_WHY
        else:
            slot = take_slot(base / "local", n) if held_slots(base / "local", n) + direct < n else None
            if slot is not None:
                return Decision("local", slot=slot, why=full_wait +
                                _local_why(local_only, can_offload, prefers_remote(get), rules, reasons))
            why = slots_why(n, held_slots(base / "local", n), direct)

    def after_bound() -> Optional[Decision]:
        """The blind wait is bounded by max_wait_s, counted like a full-host wait; then the run starts
        here if the runner's own slots have room (the table stays unreadable, the rest is measured)."""
        if not blind or waited_s < _num(get, "max_wait_s"):
            return None
        held = held_slots(base / "local", n)
        slot = take_slot(base / "local", n) if held < n else None
        if slot is None:
            # Past the bound but the runner's own slots are all held: an ordinary slot wait.
            return Decision("wait", blind=True, why=f"process table unreadable, waited {int(waited_s)} s; "
                            + slots_why(n, held, 0))
        # `waited_s` is the run's TOTAL wait: a blind wait and a full-host wait add up.
        return Decision("local", slot=slot, blind=True,
                        why=f"process table unreadable; ran locally after waiting {int(waited_s)} s in total")

    if local_only or not can_offload:
        d = after_bound()
        if d is not None:
            return d
        return Decision("wait", blind=blind,
                        why=why + ("" if local_only else "; not a git tree, so it cannot leave"))
    if rules is None or not reasons:
        rules = rules or project_rules(project, get, root)
        d, reasons = _host_decision(rules, why, get, probe, base, skip)
        if d is not None:
            return d
    d = after_bound()
    if d is not None:
        return d
    if not reasons:
        reasons.append("no host is registered (heavy_runs.hosts)" if rules.offload
                       else "the project has not opted in (heavy_runs.offload)")
    return Decision("wait", blind=blind, why=why + "; " + "; ".join(reasons))


# --------------------------------------------------------------------------- running

def shell_text(argv: Sequence[str]) -> str:
    """One argument is a shell command line; several are an argv, quoted for a shell."""
    return argv[0] if len(argv) == 1 else shlex.join(argv)


def install_stop_signals() -> None:
    """SIGTERM and SIGHUP stop a run the way Ctrl-C does, so the run's tree is stopped with it.

    Without this a runner killed by its agent's session ended at once and left its command running."""
    def stop(signum, _frame):
        raise KeyboardInterrupt(f"signal {signum}")
    for sig in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, stop)


@contextmanager
def shielded():
    """A second Ctrl-C/TERM/HUP while a stop is under way must not abandon it half done."""
    sigs = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)
    try:
        old = [signal.signal(s, signal.SIG_IGN) for s in sigs]
    except ValueError:  # not the main thread: nothing to shield
        yield
        return
    try:
        yield
    finally:
        for s, h in zip(sigs, old):
            signal.signal(s, h)


def _limit_text(limit: Optional[float]) -> str:
    return f"its limit of {limit:.0f} s (heavy_runs.max_run_s)"


def _group_alive(pgid: int) -> bool:
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def stop_group(proc, grace: Optional[float] = None) -> None:
    """TERM the process group the command leads; KILL it if any member is left after `grace`.

    The group is polled, not the leader: the shell dies on TERM at once while a worker that
    ignores TERM lives on, and waiting on the leader alone would never send it the KILL."""
    grace = STOP_GRACE_S if grace is None else grace
    pgid = proc.pid
    try:
        os.killpg(pgid, signal.SIGTERM)
        logger.info("heavy runs: sent SIGTERM to process group %d", pgid)
    except ProcessLookupError:
        pass
    end = time.monotonic() + grace
    while _group_alive(pgid) and time.monotonic() < end:
        proc.poll()  # reap the leader so it does not linger as a zombie member
        time.sleep(0.1)
    if _group_alive(pgid):
        try:
            os.killpg(pgid, signal.SIGKILL)
            logger.warning("heavy runs: process group %d outlived SIGTERM by %s s; sent SIGKILL", pgid, grace)
        except ProcessLookupError:
            pass
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        logger.warning("heavy runs: leader pid %d did not exit after SIGKILL", pgid)


def run_local(argv: Sequence[str], cpus: Optional[List[int]], popen=subprocess.Popen,
              limit: Optional[float] = None) -> int:
    def pin():
        if cpus and hasattr(os, "sched_setaffinity"):
            os.sched_setaffinity(0, cpus)
    args = ["bash", "-c", argv[0]] if len(argv) == 1 else list(argv)
    try:
        # Its own process group: a stop must reach the test workers, not only the shell.
        proc = popen(args, preexec_fn=pin, start_new_session=True)
    except OSError as exc:
        print(f"set-run-heavy: cannot start the command ({type(exc).__name__})", file=sys.stderr)
        return 127
    try:
        return proc.wait(timeout=limit or None)
    except subprocess.TimeoutExpired:
        with shielded():  # first: a second signal while stopping must not abandon the stop
            print(f"set-run-heavy: the run passed {_limit_text(limit)}; stopping it", file=sys.stderr)
            logger.warning("heavy runs: local run pid %d passed %s s; stopping its group", proc.pid, limit)
            stop_group(proc)
        return EXIT_TIMEOUT
    except KeyboardInterrupt:
        with shielded():
            logger.info("heavy runs: local run pid %d interrupted; stopping its group", proc.pid)
            stop_group(proc)
        return EXIT_INTERRUPTED


class TransportError(Exception):
    """The tree could not be synced or prepared on the host; the run never started there."""


class PrepareError(TransportError):
    """The project's prepare command failed on a host; must not silently fall back to local (B-422)."""

    def __init__(self, message: str, *, exit_code: int = 1) -> None:
        super().__init__(message)
        self.exit_code = exit_code if exit_code != 0 else 1


def _ssh(host: Host, command: str) -> List[str]:
    return ["ssh", *SSH_OPTS, host.ssh, command]


def remote_dir(host: Host, project: str, root: Optional[str] = None) -> str:
    return f"{host.root.rstrip('/')}/{tree_name(project, root) if root else project}"


def _git_ignored(repo_dir: str, run=subprocess.run, *, rel_label: str = "") -> List[str]:
    res = run(["git", "-C", repo_dir, "ls-files", "--others", "--ignored", "--exclude-standard", "--directory", "-z"],
              capture_output=True, timeout=60)  # bytes: text mode would fold a name's CR LF into one
    if res.returncode != 0:
        where = f" in {rel_label}" if rel_label else ""
        raise TransportError(f"git could not list the ignored files{where}")
    return [os.fsdecode(p) for p in os.fsencode(res.stdout).split(b"\0") if p]


def ignored_list(root: str, run=subprocess.run) -> List[str]:
    """Rsync exclude lines for every ignored file/dir in `root`, including inside submodules and
    nested git repositories (B-371). Already-ignored outer directories are pruned so the walk
    never descends into node_modules or .venv. Unreadable directories or broken nested `.git`
    entries fail closed with TransportError rather than silently syncing ignored files."""
    outer = _git_ignored(root, run=run)
    results = [_exclude_pattern(p) for p in outer]
    if not os.path.isdir(root):
        return results
    pruned_rel = {p.rstrip("/") for p in outer if p.endswith("/")}

    def _walk_error(exc: OSError) -> None:
        if isinstance(exc, FileNotFoundError):
            return  # directory vanished while walking a live tree — nothing left to leak
        raise TransportError(f"could not inspect tree for ignored files ({type(exc).__name__})") from exc

    for dirpath, dirnames, filenames in os.walk(root, topdown=True, followlinks=False, onerror=_walk_error):
        rel_dir = "" if dirpath == root else os.path.relpath(dirpath, root).replace(os.sep, "/")
        if ".git" in dirnames:
            dirnames.remove(".git")
            has_git = dirpath != root
        else:
            has_git = dirpath != root and ".git" in filenames
        if has_git:
            sub_ignored = _git_ignored(dirpath, run=run, rel_label=rel_dir)
            for p in sub_ignored:
                full_rel = f"{rel_dir}/{p}"
                results.append(_exclude_pattern(full_rel))
                if p.endswith("/"):
                    pruned_rel.add(f"{rel_dir}/{p.rstrip('/')}")
        dirnames[:] = [
            d for d in dirnames
            if (f"{rel_dir}/{d}" if rel_dir else d) not in pruned_rel
        ]
    return results


def _exclude_pattern(path: str) -> str:
    """A file name as an rsync exclude line that matches THAT file. rsync reads each line as a
    pattern, so an ignored `.env[prod]` excluded `.envp` and was itself copied to the host
    (measured 2026-12-08). A backslash escapes only in a pattern that has a wildcard, so a plain
    name stays as it is. A line break cannot be written in the list: `?` stands for it."""
    if not any(c in path for c in "*?[\n\r"):
        return "/" + path
    return "/" + re.sub(r"([*?\[\\])", r"\\\1", path).replace("\n", "?").replace("\r", "?")


#: What a prepare installs. Only these are the host's own: any other ignored path there may be a file
#: that once travelled (then got ignored and deleted here) or stale build output.
INSTALL_DIRS = frozenset({"node_modules", ".venv"})


def host_only_ignored(host: Host, rdir: str, root: str, run=subprocess.run) -> List[str]:
    """Exclude lines for the install directories the HOST's copy ignores and this tree does not hold:
    what a prepare made there. Without this
    `--delete` removed the `.venv` or `node_modules` of every tree that has none here, while the
    prepare mark stayed and no later run reinstalled it (B-369, reproduced 2026-12-08)."""
    q = shlex.quote(rdir)
    res = run(_ssh(host, f"cd {q} 2>/dev/null && [ -f .git/HEAD ] || exit 0; "
                         "git ls-files --others --ignored --exclude-standard --directory -z"),
              capture_output=True, timeout=60)
    if res.returncode != 0:
        logger.warning("heavy runs: %s could not list its own ignored files (exit %s)", host.name, res.returncode)
        return []
    names = [os.fsdecode(p) for p in os.fsencode(res.stdout or b"").split(b"\0") if p]
    # A path this tree does hold is sent or excluded by this tree's own rules, never by the host's.
    return [_exclude_pattern(n) for n in names
            if os.path.basename(n.rstrip("/")) in INSTALL_DIRS
            and not os.path.lexists(os.path.join(root, n.rstrip("/")))]


def _home_path(path: str) -> str:
    """A host path for a double-quoted shell word: relative paths are under $HOME (as ssh and rsync
    read them), an absolute one is itself — `$HOME//srv/x` would mount an empty directory."""
    return path if path.startswith("/") else f"$HOME/{path}"


def executor_command(host: Host, rules: ProjectRules, rdir: str, rel: str, text: str,
                     name: Optional[str] = None, image: Optional[str] = None) -> str:
    """The remote shell command that runs `text` in `rdir/rel` through the host's executor.

    `name` names the docker container so a stop can `docker kill` it; `--init` makes a signal the
    container gets end the command instead of being ignored by a shell running as PID 1."""
    work = f"{rdir}/{rel}".rstrip("/") if rel and rel != "." else rdir
    if host.executor == "docker":
        sub = "/w" + (f"/{rel}" if rel and rel != "." else "")
        envs = "".join(f"-e {shlex.quote(k + '=' + v)} " for k, v in sorted(host.env.items()))
        named = f"--init --name {shlex.quote(name)} " if name else ""
        # HOME=/tmp: the caller's uid has no home in the image, and git, uv and npm all want one.
        # The host's passwd/group, read-only: the caller's uid must resolve to a name (git, ssh and
        # getpass all ask). Measured 2026-12-05: 45 of a suite's tests failed on "getpwuid(): uid
        # not found" without them.
        return (f'docker run --rm {named}--user "$(id -u):$(id -g)" -v "{_home_path(rdir)}:/w" -w {shlex.quote(sub)} '
                f"-v /etc/passwd:/etc/passwd:ro -v /etc/group:/etc/group:ro "
                f"-e HOME=/tmp {envs}{shlex.quote(image or rules.image)} sh -c {shlex.quote(text)}")  # alpine images have no bash
    exports = "".join(f"export {k}={shlex.quote(v)}; " for k, v in sorted(host.env.items()))
    return "bash -lc " + shlex.quote(f"{exports}cd {shlex.quote(work)} && {text}")


def _worktree_git_dirs(root: str, run=subprocess.run) -> Optional[Tuple[str, str]]:
    """(the worktree's own git dir, the common git dir) when `root` is a linked worktree, else None.

    A worktree's `.git` is a FILE naming a directory inside the main checkout's `.git`, a path
    that exists only on this machine (B-324)."""
    if not (Path(root) / ".git").is_file():
        return None
    own = run(["git", "-C", root, "rev-parse", "--absolute-git-dir"], capture_output=True, text=True, timeout=30)
    common = run(["git", "-C", root, "rev-parse", "--path-format=absolute", "--git-common-dir"],
                 capture_output=True, text=True, timeout=30)
    if own.returncode != 0 or common.returncode != 0 or not own.stdout.strip() or not common.stdout.strip():
        raise TransportError("git could not name the worktree's git directories")
    return own.stdout.strip(), common.stdout.strip()


def _rsync(host: Host, cmd: List[str], run) -> None:
    res = run(cmd, capture_output=True, text=True, timeout=1800)
    # 23/24: a file changed or vanished while it was copied. A tree an agent is working in
    # does that (measured 2026-12-05: the first sync of a consumer's live checkout failed with
    # 23, the same rsync a minute later passed). One more pass copies what moved.
    if res.returncode in RSYNC_RETRY:
        logger.info("heavy runs: rsync to %s exited %s; syncing once more", host.name, res.returncode)
        res = run(cmd, capture_output=True, text=True, timeout=1800)
    if res.returncode != 0:
        raise TransportError(f"rsync to {host.name} failed (exit {res.returncode})")


def seed_command(base: str, project: str, rdir: str) -> str:
    """Shell that gives a copy with no `.git` the `.git` of another copy of the same project.

    A new slot otherwise receives the whole git directory over the network: measured
    2026-12-17, 191 MB of 1.4 GB after 15 minutes, with no output. The rsync that follows
    makes the seeded directory match this tree, so a failed or partial copy costs only the
    time it would have saved."""
    b, p, q = shlex.quote(base.rstrip("/")), shlex.quote(project), shlex.quote(rdir)
    # Run by sh: zsh, a macOS host's login shell, aborts the whole line on a glob with no match.
    # The sibling's worktree list is dropped here: the later rsync excludes it from --delete.
    script = (f"if [ ! -e {q}/.git ]; then for s in {b}/{p} {b}/{p}--*; do "
            f"[ -d \"$s/.git\" ] || continue; cp -a \"$s/.git\" {q}/.git; "
            f"find {q}/.git -name '*.lock' -type f -delete; rm -rf {q}/.git/worktrees; break; done; fi")
    return "sh -c " + shlex.quote(script)


def sync(host: Host, project: str, root: str, run=subprocess.run) -> None:
    rdir = remote_dir(host, project, root)
    worktree = _worktree_git_dirs(root, run=run)
    q = shlex.quote(rdir)
    # A worktree's copy gets a real `.git` directory; an older sync may have left the pointer FILE.
    prep = f"mkdir -p {q}" + (f" && {{ [ ! -f {q}/.git ] || rm -f {q}/.git; }}" if worktree else "")
    prep += f" && {{ {seed_command(host.root, project, rdir)}; true; }}" + (f" && mkdir -p {q}/.git" if worktree else "")
    made = run(_ssh(host, prep), capture_output=True, text=True, timeout=600)
    if made.returncode != 0:
        raise TransportError(f"could not create {rdir} on {host.name} (exit {made.returncode})")
    ssh_e = ["-e", "ssh " + " ".join(SSH_OPTS)]
    ignored = ignored_list(root, run=run) + host_only_ignored(host, rdir, root, run=run)
    with tempfile.NamedTemporaryFile("w", prefix="set-heavy-ignored-", suffix=".txt", delete=False,
                                     encoding="utf-8", errors="surrogateescape") as fh:
        fh.write("\n".join(ignored) + "\n")
        excludes = fh.name
    try:
        # .git travels too (measured 2026-12-05: without it 12 of 2428 tests of a consumer failed
        # remotely that pass here — they read HEAD, the ignore rules and the history). Its pack
        # files rarely change, so rsync moves little after the first run. Lock files are a torn
        # moment of a concurrent local git command, never state. A worktree's `.git` pointer is
        # left out: its directory is built below.
        _rsync(host, ["rsync", "-a", "--delete", "--exclude=/.git/**.lock", f"--exclude-from={excludes}",
                      # `ignored` is one moment's listing: a prepare of another run in this copy can
                      # make an install directory after it. Protected from deletion whenever it appears.
                      *[f"--filter=P {name}/***" for name in sorted(INSTALL_DIRS)],
                      *(["--exclude=/.git"] if worktree else []),
                      *ssh_e, root.rstrip("/") + "/", f"{host.ssh}:{rdir}/"], run)
    finally:
        os.unlink(excludes)
    if worktree:
        # B-324: the copy becomes a plain checkout of the worktree's state — the shared git dir
        # (objects, refs, config) with the worktree's own HEAD and index on top. Without this a
        # synced worktree held a `.git` naming a path that exists only here, and every gate that
        # called git failed on the host with "not a git repository".
        own, common = worktree
        _rsync(host, ["rsync", "-a", "--delete", "--exclude=/worktrees/", "--exclude=**.lock",
                      "--exclude=/HEAD", "--exclude=/index", *ssh_e,
                      common.rstrip("/") + "/", f"{host.ssh}:{rdir}/.git/"], run)
        state = [str(Path(own) / n) for n in ("HEAD", "index") if (Path(own) / n).exists()]
        _rsync(host, ["rsync", "-a", *ssh_e, *state, f"{host.ssh}:{rdir}/.git/"], run)
        logger.info("heavy runs: worktree %s synced to %s as a plain checkout", Path(root).name, host.name)


def _short(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()[:12]


def image_tags(project: str, root: str, rules: ProjectRules,
               base_file: Optional[Path] = None) -> Tuple[str, str]:
    """(base tag, project tag), both named by the content of their definitions — a changed
    definition is a new tag, so nothing is ever invalidated by hand."""
    base_tag = f"set-heavy-base:{_short((base_file or BASE_DOCKERFILE).read_bytes())}"
    h = hashlib.sha256(base_tag.encode() + b"\0" + rules.dockerfile.encode() + b"\0")
    context = (Path(root) / rules.dockerfile).parent
    for path in sorted(p for p in context.rglob("*") if p.is_file()):
        h.update(str(path.relative_to(context)).encode() + b"\0" + path.read_bytes() + b"\0")
    name = re.sub(r"[^a-z0-9_.-]", "-", project.lower()).strip("-.") or "project"
    return base_tag, f"set-heavy-{name}:{h.hexdigest()[:12]}"


def _has_image(host: Host, tag: str, run=subprocess.run) -> bool:
    res = run(_ssh(host, f"docker image inspect -f . {shlex.quote(tag)} >/dev/null 2>&1"),
              capture_output=True, text=True, timeout=30)
    return res.returncode == 0


def _build(host: Host, tag: str, command: str, what: str, run, popen) -> None:
    print(f"set-run-heavy: building {what} {tag} on {host.name}", file=sys.stderr)
    logger.info("heavy runs: building %s %s on %s", what, tag, host.name)
    try:
        code = run_grouped(host, run_tag(tag.split(":")[0]) + "-build", command, run=run, popen=popen,
                           limit=PREPARE_LIMIT_S)
    except RunLimit:
        raise TransportError(f"building {what} {tag} on {host.name} passed {PREPARE_LIMIT_S} s and was stopped")
    if code != 0:
        raise TransportError(f"building {what} {tag} on {host.name} failed (exit {code})")


def ensure_image(host: Host, project: str, root: str, rules: ProjectRules, run=subprocess.run,
                 popen=subprocess.Popen, base_file: Optional[Path] = None) -> str:
    """The image a docker run uses: the project's own, built on the host only when its tag is
    missing there (and the base first, only when that is missing), else `heavy_runs.image`."""
    if not rules.dockerfile:
        return rules.image
    base_file = base_file or BASE_DOCKERFILE
    base_tag, tag = image_tags(project, root, rules, base_file)
    if _has_image(host, tag, run=run):
        return tag
    if not _has_image(host, base_tag, run=run):
        bdir = f"{host.root.rstrip('/')}/{BASE_DIR}"
        shipped = run(_ssh(host, f'mkdir -p "{_home_path(bdir)}" && cat > "{_home_path(bdir)}/Dockerfile"'),
                      input=base_file.read_text(), capture_output=True, text=True, timeout=30)
        if shipped.returncode != 0:
            raise TransportError(f"could not ship the base definition to {host.name} (exit {shipped.returncode})")
        _build(host, base_tag, f'docker build -q -t {shlex.quote(base_tag)} "{_home_path(bdir)}"',
               "the base image", run, popen)
    rdir = remote_dir(host, project, root)
    context = os.path.dirname(rules.dockerfile) or "."
    _build(host, tag, f"docker build -q -t {shlex.quote(tag)} --build-arg SET_BASE={shlex.quote(base_tag)} "
                      f'-f "{_home_path(rdir)}/{rules.dockerfile}" "{_home_path(rdir)}/{context}"',
           "the project image", run, popen)
    return tag


def _prepare_key_and_mark(host: Host, project: str, root: str, rules: ProjectRules,
                          image: Optional[str] = None,
                          lock_digest: Optional[str] = None) -> Tuple[str, str]:
    rdir = remote_dir(host, project, root)
    digest = lock_hash(root, rules.prepare_key) if lock_digest is None else lock_digest
    # The prepare command is part of the key: a changed prepare must run even on an unchanged lockfile.
    # The image is part of it too: a rebuilt image (another Python, other libraries) must re-prepare.
    key = hashlib.sha256((digest + "\0" + rules.prepare + "\0" + (image or "")
                          ).encode()).hexdigest()[:16]
    # Per synced copy, not per project: each copy has its own node_modules/.venv. Measured
    # 2026-12-05: a project's worktree copies were never prepared because the main copy's mark matched.
    mark = f"{host.root.rstrip('/')}/{PREPARE_MARKS}/{os.path.basename(rdir)}"
    return key, mark


def _sync_with_lock_hash(host: Host, project: str, root: str, rules: ProjectRules,
                         run=subprocess.run) -> str:
    """Sync the tree and return a lockfile hash verified unchanged across the sync (B-421).

    Hashing after sync or image build alone can pair a new local lockfile hash with older
    synced files on the host, writing a mark that skips prepare on future runs.
    """
    for _ in range(3):
        before = lock_hash(root, rules.prepare_key)
        sync(host, project, root, run=run)
        after = lock_hash(root, rules.prepare_key)
        if after == before:
            return after
        logger.info("heavy runs: lockfiles changed during sync of %s to %s; re-syncing", project, host.name)
    raise TransportError(f"lockfiles for {project} kept changing while syncing to {host.name}")


def _prepare_dirs_mark(mark: str) -> str:
    """Companion manifest listing the non-empty INSTALL_DIRS present in the host copy right after
    prepare succeeded (B-369)."""
    return f"{mark}.dirs"


def _read_prepare_mark(host: Host, mark: str, run=subprocess.run) -> Optional[str]:
    seen = run(_ssh(host, f"cat {shlex.quote(mark)} 2>/dev/null"),
               capture_output=True, text=True, timeout=30)
    if seen.returncode == 255:
        raise TransportError(f"lost connection to {host.name} while reading prepare mark (exit 255)")
    if seen.returncode == 0:
        return seen.stdout.strip()
    return None


def _prepared_outputs_present(host: Host, rdir: str, mark: str, run=subprocess.run) -> bool:
    """True when the companion manifest exists and every install directory it recorded is still
    present and non-empty in `rdir` on `host` (B-369). Legacy marks without a `.dirs` manifest
    return False once so prepare runs and writes the manifest."""
    dirs_mark = _prepare_dirs_mark(mark)
    qdir = shlex.quote(rdir)
    qdmark = shlex.quote(dirs_mark)
    cmd = (
        f"if [ ! -f {qdmark} ]; then exit 1; fi; "
        f"while IFS= read -r d; do "
        f'[ -n "$d" ] || continue; '
        f'[ -d {qdir}/"$d" ] && [ -n "$(ls -A -- {qdir}/"$d" 2>/dev/null)" ] || exit 1; '
        f"done < {qdmark}; exit 0"
    )
    res = run(_ssh(host, cmd), capture_output=True, text=True, timeout=30)
    if res.returncode == 255:
        raise TransportError(f"lost connection to {host.name} while checking prepared files (exit 255)")
    return res.returncode == 0


def _prepare_ready(host: Host, rdir: str, mark: str, key: str, run=subprocess.run) -> bool:
    if _read_prepare_mark(host, mark, run) != key:
        return False
    return _prepared_outputs_present(host, rdir, mark, run)


def _record_prepare_outputs(host: Host, rdir: str, mark: str, run=subprocess.run) -> None:
    """Record every non-empty INSTALL_DIRS directory under `rdir` (depth <= 8) into `<mark>.dirs`
    atomically so later runs notice if prepared files were removed (B-369). Fails closed if `find`
    or writing fails."""
    dirs_mark = _prepare_dirs_mark(mark)
    dirs_tmp = f"{dirs_mark}.tmp.{os.getpid()}"
    names_expr = " -o ".join(f"-name {shlex.quote(d)}" for d in sorted(INSTALL_DIRS))
    qdir = shlex.quote(rdir)
    qdmark = shlex.quote(dirs_mark)
    qtmp = shlex.quote(dirs_tmp)
    qparent = shlex.quote(os.path.dirname(dirs_mark))
    cmd = (
        f"mkdir -p {qparent} && ( "
        f"if [ -d {qdir} ]; then "
        f"cd {qdir} || exit 1; "
        f"out=$(find . -maxdepth 8 -name .git -prune -o \\( {names_expr} \\) -type d -print -prune) || exit 1; "
        f'if [ -n "$out" ]; then '
        f'printf \'%s\\n\' "$out" | LC_ALL=C sort | while IFS= read -r d; do '
        f'd=${{d#./}}; '
        f'if [ -n "$d" ] && [ -n "$(ls -A -- "$d" 2>/dev/null)" ]; then '
        f'printf \'%s\\n\' "$d" || exit 1; '
        f'fi; '
        f'done || exit 1; '
        f"fi; fi ) > {qtmp} && mv -f {qtmp} {qdmark} || {{ rm -f {qtmp}; exit 1; }}"
    )
    res = run(_ssh(host, cmd), capture_output=True, text=True, timeout=60)
    if res.returncode != 0:
        raise TransportError(f"could not record prepared output list on {host.name} (exit {res.returncode})")


def copy_lock_path(host: Host, rdir: str, base: Optional[Path] = None) -> Path:
    """Local reader-writer lock file for one synced host copy (B-421).

    Runs hold LOCK_SH while syncing and executing; prepare holds LOCK_EX so no
    prepare rebuilds node_modules/.venv under an active run and two fresh runs
    never run prepare concurrently. Never unlinked so flock always targets the
    same inode.
    """
    return (base or state_dir()) / "copy-locks" / f"{host.name}--{os.path.basename(rdir)}.lock"


def prepare_gate_lock_path(host: Host, rdir: str, base: Optional[Path] = None) -> Path:
    """Preparer serialization lock for one synced host copy (B-421).

    Always acquired BEFORE `copy_lock_path` (strict hierarchy: gate -> copy) so a
    second fresh run re-checks the mark under LOCK_SH after the first preparer
    finishes instead of queuing on LOCK_EX behind the first run's test suite.
    """
    return (base or state_dir()) / "copy-locks" / f"{host.name}--{os.path.basename(rdir)}.prep.lock"


def prepare(host: Host, project: str, root: str, rules: ProjectRules, run=subprocess.run,
            popen=subprocess.Popen, image: Optional[str] = None,
            lock_digest: Optional[str] = None) -> bool:
    """Run the project's prepare on the host when the lockfiles changed or prepared files are
    missing (B-369). True when it ran."""
    if not rules.prepare:
        return False
    rdir = remote_dir(host, project, root)
    key, mark = _prepare_key_and_mark(host, project, root, rules, image, lock_digest=lock_digest)
    mark_matches = _read_prepare_mark(host, mark, run) == key
    if mark_matches and _prepared_outputs_present(host, rdir, mark, run):
        return False
    why = "prepared files missing or unverified" if mark_matches else "lockfiles changed"
    print(f"set-run-heavy: preparing {project} on {host.name} ({why})", file=sys.stderr)
    logger.info("heavy runs: preparing %s on %s (%s)", project, host.name, why)
    # The mark goes BEFORE the install: `npm ci` empties node_modules first, so a prepare that dies
    # halfway must not leave a mark that lets a later run with the old key use that tree.
    dropped = run(_ssh(host, f"rm -f {shlex.quote(mark)} {shlex.quote(_prepare_dirs_mark(mark))}"),
                  capture_output=True, text=True, timeout=30)
    if dropped.returncode != 0:
        raise TransportError(f"could not clear the prepare mark on {host.name} (exit {dropped.returncode})")
    tag = run_tag(project) + "-prepare"
    try:
        code = run_grouped(host, tag, executor_command(host, rules, rdir, ".", rules.prepare, name=tag, image=image),
                           run=run, popen=popen, limit=PREPARE_LIMIT_S)
    except RunLimit:
        raise PrepareError(
            f"prepare on {host.name} passed {PREPARE_LIMIT_S} s and was stopped",
            exit_code=EXIT_TIMEOUT,
        )
    if code == 255:
        raise TransportError(f"prepare on {host.name} lost connection (exit 255)")
    if code != 0:
        raise PrepareError(f"prepare on {host.name} failed (exit {code})", exit_code=code)
    _record_prepare_outputs(host, rdir, mark, run=run)
    wrote = run(
        _ssh(host, f"mkdir -p {shlex.quote(os.path.dirname(mark))} && printf %s {shlex.quote(key)} > {shlex.quote(mark)}"),
        capture_output=True, text=True, timeout=30,
    )
    if wrote.returncode != 0:
        raise TransportError(f"could not record the prepare mark on {host.name} (exit {wrote.returncode})")
    return True


_VALID_TAG = re.compile(r"^set-heavy-[A-Za-z0-9_.-]+$")


def run_tag(project: str) -> str:
    """A name for one remote run, valid as a file name and as a docker container name."""
    safe = re.sub(r"[^A-Za-z0-9_.-]", "-", project).strip("-.") or "run"
    return f"set-heavy-{safe}-{os.getpid()}-{int(time.time())}-{secrets.token_hex(3)}"


def _remote_cleanup_snippet(tag: str, grace_s: float, *, kill_group_directly: bool) -> str:
    """Bash snippet (compatible with Linux bash and macOS bash 3.2) that terminates leftover
    members of pgid `$g` and detached Linux descendants carrying `SET_HEAVY_RUN_TAG=<tag>` (B-420).

    `_scan_alive` writes into the global `$alive` in the current shell (never called inside
    `$(...)`) and filters out the already-exited `$(ps ...)`/`$(grep ...)` processes via
    `kill -0`, so a normal run with no leftover children finishes immediately without waiting
    out the grace window. When `kill_group_directly` is True (`stop_remote`, including delayed
    B-412 sweeps), `$g` is signalled ONLY after verifying at least one live member of `$g` still
    belongs to `tag` (in its `ps` args or `/proc/<pid>/environ`), preventing a stale mark from
    killing an unrelated reused process group.
    """
    qmatch = shlex.quote(f"SET_HEAVY_RUN_TAG={tag}")
    grace_secs = max(1, int(math.ceil(grace_s))) if grace_s > 0 else 0
    ticks = max(1, int(grace_s * 10)) if grace_s > 0 else 0

    verify_group = ""
    if kill_group_directly:
        # Confirm `$g` still belongs to this run tag before sending any signal to `-$g`.
        verify_group = (
            'if [ -n "$g" ]; then '
            '_g_ok=0; '
            '_ps_args=$(ps -eww -o pid=,pgid=,args= 2>/dev/null); '
            'while read -r _p _pg _rest; do '
            '[ "$_pg" = "$g" ] || continue; '
            f'case "$_rest" in *{qmatch}*) _g_ok=1; break ;; esac; '
            'if [ -d /proc ] && LC_ALL=C grep -qzxF '
            f'{qmatch} "/proc/$_p/environ" 2>/dev/null; then _g_ok=1; break; fi; '
            'done <<< "$_ps_args"; '
            '[ "$_g_ok" = "1" ] || g=""; '
            'fi; '
        )

    scan_fn = (
        '_scan_alive() { '
        'alive=""; local _p _pg _f _out; '
        'if [ -n "$g" ]; then '
        '_out=$(ps -e -o pid=,pgid= 2>/dev/null); '
        'while read -r _p _pg; do '
        '[ "$_pg" = "$g" ] && [ "$_p" != "$$" ] && [ "$_p" != "$PPID" ] '
        '&& kill -0 "$_p" 2>/dev/null && alive="$alive $_p"; '
        'done <<< "$_out"; fi; '
        'if [ -d /proc ]; then '
        f'_out=$(LC_ALL=C grep -alzxF {qmatch} /proc/[0-9]*/environ 2>/dev/null); '
        'while IFS= read -r _f; do '
        '[ -n "$_f" ] || continue; '
        '_p=${_f#/proc/}; _p=${_p%/environ}; '
        '[ "$_p" != "$$" ] && [ "$_p" != "$PPID" ] && kill -0 "$_p" 2>/dev/null && '
        'case " $alive " in *" $_p "*) ;; *) alive="$alive $_p" ;; esac; '
        'done <<< "$_out"; fi; '
        '}'
    )

    if kill_group_directly:
        wait_loop = (
            f'_end=$((SECONDS + {grace_secs + 1})); '
            f'for ((i = 0; i < {ticks}; i++)); do '
            '_scan_alive; '
            '( [ -z "$g" ] || ! kill -0 -- -"$g" 2>/dev/null ) && [ -z "$alive" ] && break; '
            '[ "$SECONDS" -ge "$_end" ] && break; '
            'sleep 0.1; done; '
        ) if ticks > 0 else ""
        return (
            f'{verify_group}{scan_fn}; '
            '_scan_alive; '
            '[ -n "$g" ] && kill -TERM -- -"$g" 2>/dev/null; '
            '[ -n "$alive" ] && kill -TERM $alive 2>/dev/null; '
            f'{wait_loop}'
            '[ -n "$g" ] && kill -KILL -- -"$g" 2>/dev/null; '
            '_scan_alive; [ -n "$alive" ] && kill -KILL $alive 2>/dev/null'
        )

    wait_loop = (
        f'_end=$((SECONDS + {grace_secs + 1})); '
        f'for ((i = 0; i < {ticks}; i++)); do '
        '_scan_alive; [ -z "$alive" ] && break; '
        '[ "$SECONDS" -ge "$_end" ] && break; '
        'sleep 0.1; done; '
    ) if ticks > 0 else ""
    return (
        f'{scan_fn}; '
        '_scan_alive; '
        'if [ -n "$alive" ]; then '
        'kill -TERM $alive 2>/dev/null; '
        f'{wait_loop}'
        '[ -n "$alive" ] && kill -KILL $alive 2>/dev/null; '
        'fi'
    )


def grouped_command(host: Host, tag: str, cmd: str, *, cleanup_grace: float = 1.0) -> str:
    """`cmd` behind a record of its process group, with post-exit cleanup of leftover and
    detached children (B-420), in bash whatever the login shell is.

    sshd starts the command as the leader of a new session, so its pgid is the whole remote tree
    (measured 2026-12-05 on macOS: zsh execs the `bash -lc`, every worker shares the pgid).
    Exporting `SET_HEAVY_RUN_TAG` lets both post-exit cleanup and `stop_remote` also catch
    children that detached via `setsid()` / `setpgid()` into a new session (on hosts with `/proc`).
    A run whose group cannot be recorded does not start: it could never be stopped."""
    groups = _home_path(f"{host.root.rstrip('/')}/{RUN_GROUPS}")
    mark = f'"{groups}/{tag}"'
    cleanup = _remote_cleanup_snippet(tag, cleanup_grace, kill_group_directly=False)
    script = (
        f'mkdir -p "{groups}" && g=$(ps -o pgid= -p $$ | tr -d " ") && [ -n "$g" ] && printf %s "$g" > {mark} '
        f'|| {{ echo "set-run-heavy: cannot record the run\'s process group on this host" >&2; exit 125; }}; '
        f'export SET_HEAVY_RUN_TAG={shlex.quote(tag)}; '
        f'( {cmd} ); rc=$?; '
        f'unset SET_HEAVY_RUN_TAG; '
        f'{cleanup}; '
        f'rm -f {mark}; exit $rc'
    )
    return "bash -c " + shlex.quote(script)


def _pending_stops_dir(base: Optional[Path] = None) -> Path:
    return (base or state_dir()) / "pending-stops"


def _record_pending_stop(host: Host, tag: str, base: Optional[Path] = None) -> None:
    """Remember a stop that could not reach `host` so the next run there retries it (B-412)."""
    if not _VALID_TAG.fullmatch(tag):
        return
    d = _pending_stops_dir(base)
    try:
        d.mkdir(parents=True, exist_ok=True)
        rec = d / f"{host.name}--{tag}"
        with os.fdopen(os.open(rec, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as fh:
            fh.write(json.dumps({"host": host.name, "tag": tag}))
    except OSError as exc:
        logger.warning("heavy runs: could not record pending stop for %s on %s (%s)",
                       tag, host.name, type(exc).__name__)


def sweep_pending_stops(host: Host, run=subprocess.run, base: Optional[Path] = None) -> None:
    """Retry any stops that previously could not reach `host` (B-412 / B-420).

    Stops at the first failed attempt so an unreachable host does not stall behind many retries.
    """
    d = _pending_stops_dir(base)
    if not d.is_dir():
        return
    for rec in sorted(d.glob(f"{host.name}--*")):
        try:
            entry = json.loads(rec.read_text(encoding="utf-8") or "null")
            tag = str(entry.get("tag") or "") if isinstance(entry, dict) else ""
        except (OSError, ValueError) as exc:
            logger.warning("heavy runs: pending stop record %s unreadable (%s)", rec.name, type(exc).__name__)
            continue
        if not _VALID_TAG.fullmatch(tag):
            logger.warning("heavy runs: ignoring invalid pending stop record %s", rec.name)
            try:
                rec.unlink(missing_ok=True)
            except OSError as exc:
                logger.warning("heavy runs: could not remove invalid pending stop %s (%s)",
                               rec.name, type(exc).__name__)
            continue
        if not stop_remote(host, tag, run=run, base=base, record_pending=False):
            break
        try:
            rec.unlink(missing_ok=True)
        except OSError as exc:
            logger.warning("heavy runs: could not remove completed pending stop %s (%s)",
                           rec.name, type(exc).__name__)


def stop_remote(host: Host, tag: str, run=subprocess.run, grace: Optional[float] = None,
                *, base: Optional[Path] = None, record_pending: bool = True) -> bool:
    """TERM the verified process group and any detached children carrying `tag` on the host;
    KILL any survivors after `grace`. True when the host confirmed the stop. On failure, records
    a pending stop so the next run reaching `host` retries it (B-412 / B-420)."""
    if not _VALID_TAG.fullmatch(tag):
        logger.warning("heavy runs: refusing stop_remote with invalid tag")
        return False
    grace = STOP_GRACE_S if grace is None else grace
    mark = f'"{_home_path(host.root.rstrip("/") + "/" + RUN_GROUPS)}/{tag}"'
    dock = f"docker kill {shlex.quote(tag)} >/dev/null 2>&1; " if host.executor == "docker" else ""
    cleanup = _remote_cleanup_snippet(tag, grace, kill_group_directly=True)
    script = f"{dock}g=$(cat {mark} 2>/dev/null); {cleanup}; rm -f {mark}; exit 0"
    # In bash, whatever the login shell: measured 2026-12-05, a group kill is spelled differently
    # by dash (no `--`), macOS sh (no `-s TERM -<pgid>`), and bash/zsh — only bash is on every host.
    try:
        res = run(_ssh(host, "bash -c " + shlex.quote(script)), capture_output=True, text=True, timeout=grace + 30)
        failed = None if res.returncode == 0 else f"exit {res.returncode}"
    except (OSError, subprocess.TimeoutExpired) as exc:
        failed = type(exc).__name__
    if failed:  # the script itself always exits 0: a failure is ssh's, the host was not reached
        if record_pending:
            _record_pending_stop(host, tag, base=base)
        print(f"set-run-heavy: could not stop the run on {host.name} ({failed}); its process group "
              f"is recorded in {host.root.rstrip('/')}/{RUN_GROUPS}/{tag} there", file=sys.stderr)
        logger.warning("heavy runs: stop of %s on %s failed (%s)", tag, host.name, failed)
        return False
    logger.info("heavy runs: stopped run %s on %s", tag, host.name)
    return True


class RunLimit(Exception):
    """A grouped remote command passed its limit and was stopped."""


def run_grouped(host: Host, tag: str, cmd: str, *, run=subprocess.run, popen=subprocess.Popen,
                limit: Optional[float] = None) -> int:
    """Run `cmd` on the host with its process group recorded; its exit code.

    Past `limit` the remote tree is stopped and RunLimit raised; an interrupt stops it and
    re-raises; a lost connection (ssh's own exit 255) sends the stop too, because the command
    may still run there (a command that itself exits 255 only costs a stop that finds nothing)."""
    proc = popen(_ssh(host, grouped_command(host, tag, cmd)))
    try:
        code = proc.wait(timeout=limit or None)
    except subprocess.TimeoutExpired:
        with shielded():  # first: a second signal while stopping must not abandon the stop
            print(f"set-run-heavy: the run on {host.name} passed {_limit_text(limit)}; stopping it", file=sys.stderr)
            logger.warning("heavy runs: run %s on %s passed %s s; stopping it", tag, host.name, limit)
            stop_remote(host, tag, run=run)
            proc.terminate()
            proc.wait()
        raise RunLimit(tag)
    except KeyboardInterrupt:
        with shielded():
            logger.info("heavy runs: run %s on %s interrupted; stopping it", tag, host.name)
            stop_remote(host, tag, run=run)
            proc.terminate()
            proc.wait()
        raise
    if code == 255:
        # ssh's own code: nothing here says the command failed (B-397).
        print(f"set-run-heavy: exit 255 is ssh's own: the connection to {host.name} dropped, or the command "
              f"itself exited 255. Unless its output above shows a failure, this is not a test result",
              file=sys.stderr)
        logger.warning("heavy runs: run %s on %s ended with ssh exit 255", tag, host.name)
        stop_remote(host, tag, run=run)
    return code


def run_remote(host: Host, project: str, root: str, rel: str, argv: Sequence[str], rules: ProjectRules,
               run=subprocess.run, popen=subprocess.Popen, limit: Optional[float] = None) -> int:
    """Sync, prepare if needed, run; the command's exit code. TransportError before it started.

    124 when the run passed `limit`, 130 when interrupted — the remote tree is stopped in both."""
    try:
        if host.before:
            host_hook(host, "before", run=run)  # raises TransportError when the host refuses
        return _run_remote_inner(host, project, root, rel, argv, rules, run=run, popen=popen, limit=limit)
    finally:
        # Whenever `before` was even started — a refusal or an interrupt halfway through a VM
        # shutdown included — so the host's scripts must be idempotent.
        if host.after:
            with shielded():
                try:
                    host_hook(host, "after", run=run)
                except TransportError as exc:
                    print(f"set-run-heavy: {exc}", file=sys.stderr)


def host_hook(host: Host, which: str, run=subprocess.run) -> None:
    """Run the host's `before` or `after` command on this machine; a non-zero exit or a timeout is
    a TransportError naming the hook — for `before` that sends the run on to the next host."""
    command = host.before if which == "before" else host.after
    print(f"set-run-heavy: {host.name}: running its {which} hook", file=sys.stderr)
    env = {**os.environ, "SET_HEAVY_HOST": host.name, "SET_HEAVY_SSH": host.ssh,
           # One per run: lets the hooks of a host with several slots count who is still on it.
           "SET_HEAVY_RUNNER_PID": str(os.getpid())}
    try:
        # Its output goes to stderr: the command's stdout is the caller's to parse.
        res = run(["bash", "-c", "{ " + command + "\n} 1>&2"], env=env, timeout=HOOK_LIMIT_S)
        code = res.returncode
    except (OSError, subprocess.TimeoutExpired) as exc:
        code = type(exc).__name__
    logger.info("heavy runs: %s hook on %s: %s", which, host.name, code)
    if code != 0:
        raise TransportError(f"the {which} hook on {host.name} did not succeed ({code})")


@contextmanager
def passing_copy(host: Host, project: str, root: str, run=subprocess.run, base: Optional[Path] = None):
    """Around a run of a BUILT tree (`derived_from`): its copy leaves the host when the run ends.
    Owner, 2026-12-08: a customer site's clone is on the host "a futás idejére" — for the run only.
    Runs of one tree share the copy (this machine is the only sender, so a local lock is enough);
    the last one out removes it. The lock file names the copy until it is gone, so a killed runner
    or an unreachable host leaves a record the next run to that host acts on (`sweep_copies`)."""
    if derived_from(root) is None:  # local git: `run` is the host runner
        yield
        return
    rdir = remote_dir(host, project, root)
    lock = (base or state_dir()) / "copies" / f"{host.name}--{os.path.basename(rdir)}"
    lock.parent.mkdir(parents=True, exist_ok=True)
    with os.fdopen(os.open(lock, os.O_RDWR | os.O_CREAT, 0o600), "r+") as fh:
        fcntl.flock(fh, fcntl.LOCK_SH)
        # Overwritten in place, never appended: two sharing runs write the same bytes.
        fh.write(json.dumps({"project": project, "rdir": rdir}))
        fh.truncate()
        fh.flush()
        try:
            yield
        finally:
            with shielded():
                _remove_if_unused(host, fh, project, rdir, run)


def _remove_if_unused(host: Host, fh, project: str, rdir: str, run) -> None:
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        logger.debug("heavy runs: a run still uses %s; it removes the copy", os.path.basename(rdir))
        return
    if _remove_copy(host, project, rdir, run):
        fh.truncate(0)


def sweep_copies(host: Host, run=subprocess.run, base: Optional[Path] = None) -> None:
    """Remove the built trees' copies an earlier run could not (nobody holds their lock)."""
    for lock in sorted(((base or state_dir()) / "copies").glob(f"{host.name}--*")):
        try:
            entry = json.loads(lock.read_text() or "null")
            if not entry:
                continue
            with open(lock, "a+") as fh:
                _remove_if_unused(host, fh, str(entry["project"]), str(entry["rdir"]), run)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            logger.warning("heavy runs: a pending copy record is unreadable (%s)", type(exc).__name__)


def _remove_copy(host: Host, project: str, rdir: str, run=subprocess.run) -> bool:
    name = os.path.basename(rdir)
    if name == project or not name.startswith(f"{project}-"):  # never a project's own copy
        logger.warning("heavy runs: %s is a project's own copy; left on %s", name, host.name)
        return False
    mark = f"{host.root.rstrip('/')}/{PREPARE_MARKS}/{name}"
    try:
        res = run(_ssh(host, f"rm -f -- {shlex.quote(mark)} {shlex.quote(_prepare_dirs_mark(mark))} && rm -rf -- {shlex.quote(rdir)}"),
                  capture_output=True, text=True, timeout=300)
        failed = res.returncode != 0
    except (OSError, subprocess.TimeoutExpired):
        failed = True
    if failed:
        print(f"set-run-heavy: the copy {rdir} could not be removed from {host.name} yet; "
              "the next run there tries again", file=sys.stderr)
        logger.warning("heavy runs: could not remove a copy from %s", host.name)
    return not failed


#: Run on the host, in a copy: the git blob id of every changed or untracked file there. `END` says
#: the list is complete; without it nothing is concluded.
_COPY_BLOBS = r"""set -o pipefail
[ -d "$1" ] || { echo END; exit 0; }
cd "$1" || exit 3
[ -d .git ] || exit 3
t=$(mktemp) || exit 4
trap 'rm -f "$t"' EXIT
# Only this copy's own .git: never a repository found above it.
g() { git --git-dir=.git --work-tree=. "$@"; }
g ls-files -v > "$t" || exit 6
if grep -q '^[a-zS] ' "$t"; then echo unknown; fi  # an index flag hides edits from status
g status --porcelain -z --no-renames -uall > "$t" || exit 5
while IFS= read -r -d '' e; do
  p=${e:3}
  if [ -L "$p" ]; then printf %s "$(readlink "$p")" | git hash-object --stdin || echo unknown
  elif [ -e "$p" ]; then git hash-object -- "$p" 2>/dev/null || echo unknown; fi
done < "$t"
echo END
"""


def _hold_record(record_file: Path):
    """The copy record, opened and locked shared. A sweep that removed the copy while this waited
    unlinked the file, and a lock on an unlinked file protects nothing: open the new one then."""
    while True:
        fh = os.fdopen(os.open(record_file, os.O_RDWR | os.O_CREAT, 0o600), "r+")
        fcntl.flock(fh, fcntl.LOCK_SH)
        try:
            if os.stat(record_file).st_ino == os.fstat(fh.fileno()).st_ino:
                return fh
        except FileNotFoundError:
            pass
        fh.close()


@contextmanager
def tracked_copy(host: Host, project: str, root: str, run=subprocess.run, base: Optional[Path] = None):
    """Note which tree a synced copy came from, so the copy can follow that tree out (B-419), and
    hold the note shared while a run uses the copy, so no sweep removes it meanwhile. Not for the
    project's own checkout, nor for a built tree (`passing_copy` removes that one)."""
    name = os.path.basename(remote_dir(host, project, root))
    main = None if name == project or derived_from(root) is not None else main_checkout(root, run=run)
    record_file = (base or state_dir()) / "synced" / f"{host.name}--{name}"
    if not main and not record_file.exists():
        yield
        return
    try:
        record_file.parent.mkdir(parents=True, exist_ok=True)
        fh = _hold_record(record_file)
    except OSError as exc:
        logger.warning("heavy runs: copy record not written (%s)", type(exc).__name__)
        yield
        return
    with fh:
        if not main:  # an earlier run recorded it: hold that record, change nothing in it
            yield
            return
        # Overwritten in place, never appended: runs sharing the tree write the same bytes.
        fh.write(json.dumps({"project": project, "rdir": remote_dir(host, project, root),
                             "root": os.path.realpath(root), "main": main}))
        fh.truncate()
        fh.flush()
        yield


def unknown_in_copy(host: Host, rdir: str, main: str, run=subprocess.run) -> Optional[int]:
    """How many changed or untracked files of a host copy hold content the repository at `main`
    does not have. None when it could not be measured — never read as zero."""
    try:
        res = run(_ssh(host, f"bash -c {shlex.quote(_COPY_BLOBS)} - {shlex.quote(rdir)}"),
                  capture_output=True, text=True, timeout=300)
        lines = str(res.stdout or "").split()
        if res.returncode != 0 or not lines or lines[-1] != "END":
            return None
        blobs = lines[:-1]
        if not blobs:
            return 0
        # Reachable only: a blob that was added and never committed goes with the next gc.
        known = run(["git", "-C", main, "rev-list", "--objects", "--all"],
                    capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if known.returncode != 0:
        return None
    have = {line.split(" ", 1)[0] for line in str(known.stdout or "").splitlines()}
    return sum(1 for blob in blobs if blob not in have)


def sweep_gone_copies(host: Host, run=subprocess.run, base: Optional[Path] = None) -> None:
    """Remove the copies of trees that are gone from this machine. A copy can hold the only trace of
    a deleted worktree's uncommitted work, so one with content the repository lacks stays, is named
    once, and is not asked about again."""
    for record_file in sorted(((base or state_dir()) / "synced").glob(f"{host.name}--*")):
        try:
            with open(record_file, "r+") as fh:
                try:
                    fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except OSError:
                    continue  # a run is using the copy
                _sweep_one(host, record_file, json.loads(fh.read()), run)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            logger.warning("heavy runs: a synced copy record failed (%s)", type(exc).__name__)


def _sweep_one(host: Host, record_file: Path, entry: Dict[str, Any], run) -> None:
    root, main, rdir = str(entry["root"]), str(entry["main"]), str(entry["rdir"])
    if entry.get("kept") or os.path.isdir(root) or not os.path.isdir(main):
        return
    unknown = unknown_in_copy(host, rdir, main, run=run)
    if unknown is None:
        logger.warning("heavy runs: could not check the copy %s on %s; left there",
                       os.path.basename(rdir), host.name)
    elif unknown:
        print(f"set-run-heavy: {host.name}:{rdir} is kept: its worktree is gone and {unknown} "
              "file(s) there hold content the repository does not have", file=sys.stderr)
        logger.warning("heavy runs: kept %s on %s (%d unknown files)",
                       os.path.basename(rdir), host.name, unknown)
        record_file.write_text(json.dumps({**entry, "kept": True}))
    elif _remove_copy(host, str(entry["project"]), rdir, run):
        logger.info("heavy runs: removed %s from %s; its worktree is gone",
                    os.path.basename(rdir), host.name)
        record_file.unlink()


def check_free_space(host: Host, run=subprocess.run) -> None:
    """TransportError when the host's copies or its /tmp have less than `min_free_gb` free, which
    sends the run to the next host. An answer that cannot be read refuses nothing: a host that is
    really unreachable fails at the sync, with its own message."""
    if host.min_free_gb <= 0:
        return
    # df prints a line for every path that exists, so a missing copy root does not hide the others.
    cmd = f'df -Pk "{_home_path(host.root)}" "$HOME" /tmp 2>/dev/null'
    try:
        res = run(_ssh(host, cmd), capture_output=True, text=True, timeout=PROBE_TIMEOUT_S)
        out = str(getattr(res, "stdout", "") or "")
    except (OSError, subprocess.TimeoutExpired) as exc:
        logger.warning("heavy runs: free space on %s not read (%s)", host.name, type(exc).__name__)
        return
    free = [int(f[3]) for f in (line.split() for line in out.splitlines()) if len(f) >= 6 and f[3].isdigit()]
    if not free:
        logger.warning("heavy runs: free space on %s not read", host.name)
        return
    gb = min(free) / (1024 * 1024)
    if gb < host.min_free_gb:
        raise TransportError(f"{host.name} has only {gb:.1f} GB free (needs {host.min_free_gb:g} GB)")


def make_room(host: Host, keep: str, run=subprocess.run, base: Optional[Path] = None) -> None:
    """check_free_space, and before it refuses: remove idle copies, least recently used first, until
    the host has twice `min_free_gb`. Only a recorded copy whose tree is still here goes, because the
    next run syncs it again; `keep` (this run's own) and a copy a run holds stay."""
    try:
        return check_free_space(host, run=run)
    except TransportError as exc:
        short = exc
    records = sorted(((base or state_dir()) / "synced").glob(f"{host.name}--*"), key=lambda f: f.stat().st_mtime)
    roomy = replace(host, min_free_gb=2 * host.min_free_gb)
    for record_file in records:
        try:
            with open(record_file, "r+") as fh:
                try:
                    fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except OSError:
                    continue
                entry = json.loads(fh.read())
                rdir = str(entry["rdir"])
                if rdir == keep or entry.get("kept") or not os.path.exists(os.path.join(str(entry["root"]), ".git")):
                    continue
                if not _remove_copy(host, str(entry["project"]), rdir, run):
                    continue
                record_file.unlink()
        except (OSError, ValueError, KeyError, TypeError) as exc:
            logger.warning("heavy runs: a synced copy record failed (%s)", type(exc).__name__)
            continue
        print(f"set-run-heavy: {host.name}: removed the idle copy {os.path.basename(rdir)} to make room",
              file=sys.stderr)
        logger.info("heavy runs: removed idle copy %s from %s to make room", os.path.basename(rdir), host.name)
        try:
            return check_free_space(roomy, run=run)
        except TransportError:
            continue
    try:
        check_free_space(host, run=run)
    except TransportError:
        raise short


def _run_remote_inner(host: Host, project: str, root: str, rel: str, argv: Sequence[str], rules: ProjectRules,
                      run=subprocess.run, popen=subprocess.Popen, limit: Optional[float] = None) -> int:
    sweep_pending_stops(host, run=run)  # B-412: kill any runaway run whose earlier stop missed this host
    sweep_copies(host, run=run)
    sweep_gone_copies(host, run=run)  # before the space check: it is what frees the space
    make_room(host, remote_dir(host, project, root), run=run)
    with passing_copy(host, project, root, run=run):
        return _run_on_copy(host, project, root, rel, argv, rules, run=run, popen=popen, limit=limit)


def _run_on_copy(host: Host, project: str, root: str, rel: str, argv: Sequence[str], rules: ProjectRules,
                 run=subprocess.run, popen=subprocess.Popen, limit: Optional[float] = None) -> int:
    with tracked_copy(host, project, root):  # before the sync: a sync that fails halfway left a copy too
        return _run_on_synced(host, project, root, rel, argv, rules, run=run, popen=popen, limit=limit)


def _acquire_copy_lock(fh, mode: int, host: Host, rdir: str, what: str) -> None:
    """Acquire a copy flock, printing/logging once if we have to wait on another run (B-421)."""
    try:
        fcntl.flock(fh, mode | fcntl.LOCK_NB)
        return
    except BlockingIOError:
        pass
    copy = os.path.basename(rdir)
    print(f"set-run-heavy: waiting for {what} on {host.name}:{copy}", file=sys.stderr)
    logger.info("heavy runs: waiting for %s on %s:%s", what, host.name, copy)
    fcntl.flock(fh, mode)


def _run_on_synced(host: Host, project: str, root: str, rel: str, argv: Sequence[str], rules: ProjectRules,
                   run=subprocess.run, popen=subprocess.Popen, limit: Optional[float] = None,
                   base: Optional[Path] = None) -> int:
    rdir = remote_dir(host, project, root)
    lock_file = copy_lock_path(host, rdir, base=base)
    gate_file = prepare_gate_lock_path(host, rdir, base=base)
    lock_file.parent.mkdir(parents=True, exist_ok=True)
    with os.fdopen(os.open(lock_file, os.O_RDWR | os.O_CREAT, 0o600), "r+") as lfh, \
         os.fdopen(os.open(gate_file, os.O_RDWR | os.O_CREAT, 0o600), "r+") as gfh:
        image: Optional[str] = None
        lock_digest: Optional[str] = None
        try:
            # Fast path: hold copy LOCK_SH, sync, and run straight away if no prepare is needed.
            _acquire_copy_lock(lfh, fcntl.LOCK_SH, host, rdir, "an active prepare")
            if rules.prepare:
                lock_digest = _sync_with_lock_hash(host, project, root, rules, run=run)
            else:
                sync(host, project, root, run=run)
            image = (ensure_image(host, project, root, rules, run=run, popen=popen)
                     if host.executor == "docker" else None)
            ready = not rules.prepare
            if not ready:
                key, mark = _prepare_key_and_mark(host, project, root, rules, image, lock_digest=lock_digest)
                ready = _prepare_ready(host, rdir, mark, key, run)

            # Slow path: mark missing or stale. Release copy LOCK_SH BEFORE taking the preparer gate
            # (strict order: gate -> copy) so a peer preparer that already wrote the mark hands us
            # LOCK_SH immediately instead of making us wait on its whole test suite for LOCK_EX (B-421).
            attempts = 0
            while not ready:
                fcntl.flock(lfh, fcntl.LOCK_UN)
                _acquire_copy_lock(gfh, fcntl.LOCK_EX, host, rdir, "a peer prepare")
                try:
                    # Re-check under LOCK_SH first: if a peer just prepared the same key, keep LOCK_SH
                    # and drop the gate so both runs execute their tests concurrently.
                    _acquire_copy_lock(lfh, fcntl.LOCK_SH, host, rdir, "an active prepare")
                    key, mark = _prepare_key_and_mark(host, project, root, rules, image, lock_digest=lock_digest)
                    if _prepare_ready(host, rdir, mark, key, run):
                        ready = True
                        break
                    if attempts >= 3:
                        raise PrepareError(
                            f"prepare mark on {host.name} still did not match after {attempts} attempt(s)",
                            exit_code=1,
                        )
                    # Still needs prepare: drop LOCK_SH, acquire copy LOCK_EX (waiting for active runs),
                    # re-sync stably and recompute image under LOCK_EX, then run prepare with that exact digest.
                    fcntl.flock(lfh, fcntl.LOCK_UN)
                    _acquire_copy_lock(lfh, fcntl.LOCK_EX, host, rdir, "active runs to finish before prepare")
                    try:
                        lock_digest = _sync_with_lock_hash(host, project, root, rules, run=run)
                        image = (ensure_image(host, project, root, rules, run=run, popen=popen)
                                 if host.executor == "docker" else None)
                        prepare(host, project, root, rules, run=run, popen=popen,
                                image=image, lock_digest=lock_digest)
                    finally:
                        fcntl.flock(lfh, fcntl.LOCK_UN)
                    attempts += 1
                    # Re-take copy LOCK_SH BEFORE dropping the preparer gate so the next queued preparer
                    # sees our LOCK_SH and checks the fresh mark immediately without blocking behind us.
                    _acquire_copy_lock(lfh, fcntl.LOCK_SH, host, rdir, "an active prepare")
                    key, mark = _prepare_key_and_mark(host, project, root, rules, image, lock_digest=lock_digest)
                    ready = _prepare_ready(host, rdir, mark, key, run)
                finally:
                    fcntl.flock(gfh, fcntl.LOCK_UN)

            tag = run_tag(project)
            cmd = executor_command(host, rules, rdir, rel, shell_text(argv), name=tag, image=image)
            return run_grouped(host, tag, cmd, run=run, popen=popen, limit=limit)
        except RunLimit:
            return EXIT_TIMEOUT
        except KeyboardInterrupt:
            return EXIT_INTERRUPTED


# --------------------------------------------------------------------------- ledger

def record(entry: Dict[str, Any], base: Optional[Path] = None) -> None:
    base = base or state_dir()
    allowed = {"at", "project", "tree", "host_dir", "where", "why", "wait_s", "run_s", "exit"}
    try:
        base.mkdir(parents=True, exist_ok=True)
        with open(base / "ledger.jsonl", "a", encoding="utf-8") as fh:
            fh.write(json.dumps({k: v for k, v in entry.items() if k in allowed}) + "\n")
    except OSError as exc:
        logger.warning("heavy runs: ledger not written (%s)", type(exc).__name__)


# --------------------------------------------------------------------------- the runner

def _a_host_could_take(project: str, get: Getter, root: str) -> bool:
    """The project opted in and at least one registered host qualifies for it (configuration only)."""
    rules = project_rules(project, get, root)
    return rules.offload and any(host_qualifies(h, rules) is None for h in hosts(get))


def names_local_path(argv: Sequence[str], home: Optional[str] = None, root: Optional[str] = None) -> bool:
    """The command names a path only this machine has: under its home (`~`, `$HOME`), the tree's
    own absolute path, or an existing file under /tmp. No host has it (B-334: a run that `cd`s into a
    local worktree path fails there with "No such file or directory")."""
    text = shell_text(argv)
    home = (home or str(Path.home())).rstrip("/")
    # A bare `~` counts only where it ends a command word, so awk's `$1 ~ /x/` does not.
    patterns_ = [r"(?<![\w.~-])~(?=/|\s*(?:$|[;&|)]))", r"\$\{?HOME\b"]
    patterns_ += [re.escape(p) + r"(?![\w.-])" for p in (home, (root or "").rstrip("/")) if p]
    if any(re.search(p, text) for p in patterns_):
        return True
    return any(os.path.exists(p) for p in re.findall(r"(?<![\w.-])/tmp/[^\s'\";|&()<>]+", text))


def run_heavy(argv: Sequence[str], *, cwd: Optional[str] = None, local_only: bool = False, no_wait: bool = False,
              get: Getter = local_config.get, base: Optional[Path] = None,
              decide_fn: Callable[..., Decision] = decide, sleep=time.sleep, clock=time.time,
              local=run_local, remote=run_remote, because: str = "") -> int:
    cwd = cwd or os.getcwd()
    base = base or state_dir()
    root = repo_root(cwd)
    project = project_name(root or cwd)
    tree = tree_name(project, root) if root else project
    because = " ".join(because.split())[:120]
    ignored = ""  # the ledger's note when --local was given and is not honoured
    if local_only and root is not None and prefers_remote(get) and _a_host_could_take(project, get, root):
        if not names_local_path(argv, root=root):
            # Owner, 2026-12-07: heavy runs go to the host and never wait in the local queue.
            local_only = False
            ignored = "--local ignored" + (f": {because}" if because else "")
            print("set-run-heavy: --local ignored: a host can take this project, so the run is decided like any "
                  "other. The tree you run from (a worktree too) is synced there; ignored files, your environment "
                  "and local services are not, and nothing is copied back. Only a run that cannot work that way "
                  "stays: name the tree by its full path (cd /…/tree && …) with --local --because.", file=sys.stderr)
            logger.info("heavy runs: --local ignored for %s", project)
        elif not because:
            print("set-run-heavy: this command names a path only this machine has, so it cannot run on a "
                  "host.\nRun it from inside the tree with relative paths and without --local, or say why it "
                  "must stay here: --local --because \"<reason>\".", file=sys.stderr)
            return 2
    rel = os.path.relpath(os.path.realpath(cwd), os.path.realpath(root)) if root else "."
    start = clock()
    told = False
    blind_told = False
    skipped: List[str] = []
    last_prepare_err: Optional[PrepareError] = None
    last_prepare_host = ""
    last_prepare_host_dir = ""
    waited = 0.0  # seconds spent WAITING for a busy host or a blind table, summed over the call; an offload's runtime is not wait
    wait_mark: Optional[float] = None
    while True:
        if wait_mark is not None:
            waited += max(0.0, clock() - wait_mark)
            wait_mark = None
        extra = {"waited_s": waited} if waited > 0 else {}
        d = decide_fn(project=project, local_only=local_only, get=get, base=base, can_offload=root is not None,
                      root=root, skip=tuple(skipped), **extra)
        if d.blind and not blind_told:
            blind_told = True  # once per run, not once per poll
            logger.warning("heavy runs: process table unreadable (%s); %s counts the local slots as taken "
                           "(a host, or a wait of at most heavy_runs.max_wait_s)", _blind_cause, project)
        if d.where == "wait" and (d.full or d.blind):
            # Accumulated across the call: a host that frees and then fails its offload neither restarts
            # the bound nor lets the offload's own runtime eat it (max_wait_s bounds time spent waiting).
            wait_mark = clock()
        if last_prepare_err is not None and d.where != "host":
            rules = project_rules(project, get, root) if root is not None else None
            more_hosts = bool(
                rules is not None
                and any(h.name not in skipped and host_qualifies(h, rules) is None for h in hosts(get))
            )
            if d.where == "local" or not more_hosts:
                if d.slot is not None:
                    d.slot.release()
                print(
                    f"set-run-heavy: {last_prepare_err}; no other host could take {project}, "
                    "not falling back to a local run",
                    file=sys.stderr,
                )
                logger.warning(
                    "heavy runs: %s prepare failed on %s (exit %d); refusing local fallback",
                    project, last_prepare_host, last_prepare_err.exit_code,
                )
                record(
                    {"at": clock(), "project": project, "tree": tree,
                     **({"host_dir": last_prepare_host_dir} if last_prepare_host_dir else {}),
                     "where": last_prepare_host,
                     "why": str(last_prepare_err), "wait_s": round(clock() - start, 1),
                     "run_s": 0.0, "exit": last_prepare_err.exit_code},
                    base,
                )
                return last_prepare_err.exit_code
        if d.where == "local":
            cpus = slot_cpus(d.slot.index, int(_num(get, "cpus_per_slot")), measure_machine().cpus)
            logger.info("heavy runs: %s runs locally in slot %d", project, d.slot.index)
            began = clock()
            try:
                code = local(argv, cpus, limit=run_limit(get, project))
            finally:
                d.slot.release()
            why = f"{d.why}: {because}" if local_only and because else d.why
            if ignored:
                why = f"{ignored}; {why}"
            record({"at": began, "project": project, "tree": tree, "where": "local", "why": why,
                    "wait_s": round(began - start, 1), "run_s": round(clock() - began, 1), "exit": code}, base)
            return code
        if d.where == "host":
            lead = d.why if d.why == PREFER_WHY else f"this machine is busy ({d.why})"
            print(f"set-run-heavy: {lead}; running on {d.host.name}", file=sys.stderr)
            began = clock()
            try:
                code = remote(d.host, project, root, rel, argv, project_rules(project, get, root),
                              limit=run_limit(get, project))
            except PrepareError as exc:
                last_prepare_err = exc
                last_prepare_host = d.host.name
                last_prepare_host_dir = remote_dir(d.host, project, root)
                print(f"set-run-heavy: {exc}; trying the next host", file=sys.stderr)
                logger.warning("heavy runs: prepare of %s on %s failed (exit %d)",
                               project, d.host.name, exc.exit_code)
                skipped.append(d.host.name)
                continue
            except (TransportError, OSError, subprocess.TimeoutExpired) as exc:
                # The next registered host gets its chance (a booked box → the VPS), then this machine.
                print(f"set-run-heavy: offload to {d.host.name} failed: {exc or type(exc).__name__}; "
                      f"trying the next host, else this machine", file=sys.stderr)
                logger.warning("heavy runs: offload of %s to %s failed (%s)", project, d.host.name, type(exc).__name__)
                skipped.append(d.host.name)
                continue
            finally:
                if d.slot is not None:
                    d.slot.release()
            record({"at": began, "project": project, "tree": tree,
                    "host_dir": remote_dir(d.host, project, root),
                    "where": d.host.name, "wait_s": round(began - start, 1),
                    "run_s": round(clock() - began, 1), "exit": code, **({"why": ignored} if ignored else {})}, base)
            return code
        if no_wait:
            print(f"set-run-heavy: no room ({d.why}); not waiting", file=sys.stderr)
            return EXIT_NO_WAIT
        if not told:
            print(f"set-run-heavy: waiting for room — {d.why}", file=sys.stderr)
            told = True
        sleep(_num(get, "wait_poll_s"))


# --------------------------------------------------------------------------- the agent gate

def slots_why(n: int, held: int, direct: int) -> str:
    """Why the local slots are full: held through the runner, taken by direct heavy runs, or both."""
    if not direct:
        return f"all {n} local slots are held"
    return f"all {n} local slots are taken ({held} held by the runner, {direct} by direct heavy runs)"


def saturated(get: Getter = local_config.get, machine: Callable[[], Machine] = measure_machine,
              base: Optional[Path] = None, direct_count: Callable[[], Optional[int]] = None) -> Optional[str]:
    if prefers_remote(get):
        return PREFER_WHY
    why = pressure(machine(), get)
    if why:
        return why
    n = int(_num(get, "local_slots"))
    held = held_slots((base or state_dir()) / "local", n)
    if held >= n:
        return slots_why(n, held, 0)
    direct = (direct_count or (lambda: direct_runs(get)))()
    if direct is None:
        logger.warning("heavy runs: process table unreadable (%s); the gate counts this machine as saturated",
                       _blind_cause)
        return BLIND_WHY  # B-339: unreadable counts as saturated
    if held + direct >= n:
        return slots_why(n, held, direct)
    return None


RUNNER = re.compile(r"(^|[\s;&|(])set-run-heavy\b")


_HEREDOC = re.compile(r"<<-?[ \t]*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\1")


def without_heredoc_bodies(command: str) -> str:
    """The command with every heredoc body removed: a body is data handed to a program, not a
    command. Measured 2026-12-05: a handoff note and a spec file written through `cat <<'EOF'` were
    refused because their text named a test runner."""
    lines = command.split("\n")
    out: List[str] = []
    pending: List[str] = []
    for line in lines:
        if pending:
            if line.strip() == pending[0]:
                pending.pop(0)
                out.append(line)
            continue
        out.append(line)
        pending = [m.group(2) for m in _HEREDOC.finditer(line)]
    return "\n".join(out)


#: Commands that only read, print or install their arguments: a runner's name among those arguments
#: is text, never a run. Measured 2026-12-05 under `prefer remote`: `git commit -m "fix the pytest
#: flake"`, `grep -rn pytest`, `pip install pytest`, `command -v pytest` and `echo … npm test` were
#: all refused — and the refusal's own advice, `set-run-heavy -- git commit …`, would have committed
#: in a host's copy of the tree and exited 0. Deliberately absent, because they RUN their arguments:
#: find (-exec), xargs, env, timeout, nice, uv (uv run), bash/sh (-c), make, npx.
INERT_HEADS = frozenset({
    "git", "grep", "egrep", "fgrep", "rg", "echo", "printf", "cat", "less", "head", "tail", "wc",
    "sed", "awk", "jq", "ls", "which", "type", "man", "diff", "sort", "pip", "pip3", "gh", "sac",
    "set-fleet-ask", "set-config", "set-kb",
    "ssh",  # runs its command on another machine: no load here, and the runner would ship the ssh itself
})
#: The word after one of these is a file. `<<<` is absent: its word can be a script (`bash <<<`).
_REDIRECTS = frozenset({">", ">>", ">&", "&>", "&>>", "<", ">|", "<>"})
_SEPARATORS = {";", "&&", "||", "|", "&", "\n", "(", ")", "|&", ";;"}


_TEST_FILE = re.compile(r"(\.(test|spec)\.[cm]?[jt]sx?|(^|/)tests?/[^/]+\.[cm]?[jt]sx?)$")
#: node options whose NEXT word is their value, not a test file.
_NODE_VALUE_FLAGS = frozenset({
    "--import", "--require", "-r", "--loader", "--experimental-loader", "--env-file", "--conditions",
    "--test-reporter", "--test-reporter-destination", "--test-name-pattern", "--test-skip-pattern",
    "--test-concurrency", "--test-timeout", "--test-global-setup",
})
LIGHT_NODE_TEST_FILES = 3


def _light_node_test(body: Sequence[str]) -> bool:
    """`node --test` naming one to three test files: a light one-off, not a suite (B-379). Anything
    unclear — a glob, a directory, a variable, an unknown word, coverage — stays heavy."""
    words = list(body)
    if len(words) > 2 and os.path.basename(words[0]) == "timeout" and re.fullmatch(r"\d+[smh]?", words[1]):
        words = words[2:]
    if not words or os.path.basename(words[0]) != "node" or "--test" not in words:
        return False
    files = 0
    value = False
    for w in words[1:]:
        if "coverage" in w:
            return False
        if value:
            value = False
        elif w.startswith("-"):
            value = w in _NODE_VALUE_FLAGS
        elif w.isdigit():
            continue  # the `2` of `2>&1`
        elif any(c in w for c in "*?[{") or not _TEST_FILE.search(w):
            return False
        else:
            files += 1
    return 1 <= files <= LIGHT_NODE_TEST_FILES


def executed_text(code: str) -> str:
    """The parts of a shell command that may RUN a heavy command: every simple command whose head
    is not in INERT_HEADS, its quotes removed. Unparseable text (an unbalanced quote) is returned
    whole, so the gate judges it as before — an unclear command is never waved through."""
    # bash joins a continued line before it reads it; split, the first half could pass as light.
    code = re.sub(r"(?<!\\)((?:\\\\)*)\\\n", r"\1", code)
    lex = shlex.shlex(code, posix=True, punctuation_chars=True)
    lex.whitespace = " \t\r"   # a newline separates commands, as `;` does
    lex.commenters = ""        # `#` mid-word is not a comment in bash; a merged line could hide a run
    lex.wordchars += ":@+,%$[]{}!^"   # part of a word in bash: split, `check:board` read as `check`
    try:
        tokens = list(lex)
    except ValueError:
        return code
    kept: List[str] = []
    words: List[str] = []

    def flush() -> None:
        body = [w for w in words if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", w)] or [""]
        head = os.path.basename(body[0])
        inert = head in INERT_HEADS and not (head == "git" and "bisect" in body)
        if head == "command" and len(body) > 1 and body[1] in ("-v", "-V"):
            inert = True
        if words and not inert and not _light_node_test(body):
            kept.append(" ".join(words))
        words.clear()

    target = False
    for tok in tokens:
        if target:
            target = False
            if not set(tok) <= set("();<>|&\n"):
                continue
        if tok in _REDIRECTS:
            target = True
        elif tok in _SEPARATORS or set(tok) <= set("();<>|&\n"):
            flush()
        else:
            words.append(tok)
    flush()
    return " ; ".join(kept)


#: A process that IS the runner: its tree holds a slot already. Matched on a process's own command
#: line, where the runner usually appears by its full path.
_RUNNER_PROC = re.compile(r"(^|[\s/;&|(])set-run-heavy\b")
PS_TIMEOUT_S = 2.0
#: A shell is never itself the run: the run is the program it starts, which carries its own command
#: line (`npm test`, `node --test`, `python -m pytest`). Judging the shell instead counted a
#: `bash -c` whose heredoc body merely named a test runner (measured 2026-12-05, live table).
SHELLS = frozenset({"bash", "sh", "dash", "zsh", "ksh", "fish", "-bash", "-sh", "-zsh"})

#: B-333: a recognised tree younger than this is always counted (it may still be starting); an
#: older one is skipped only when its lifetime CPU stayed under the fraction below. Measured:
#: four test-runner trees at 0.0–0.3 % CPU, 6–26 minutes old, filled both local slots at load 0.09.
DIRECT_RUN_MIN_AGE_S = 300.0
DIRECT_RUN_IDLE_CPU_FRACTION = 0.01


def _ps_table() -> Optional[str]:
    try:
        r = subprocess.run(["ps", "-axo", "pid=,ppid=,args="], capture_output=True, text=True,
                           timeout=PS_TIMEOUT_S)
    except (OSError, subprocess.SubprocessError) as exc:
        _note_blind(f"ps failed: {type(exc).__name__}")
        return None
    if r.returncode != 0:
        _note_blind(f"ps exited {r.returncode}")
        return None
    return r.stdout


def is_heavy_text(text: str, pats: Sequence["re.Pattern[str]"]) -> bool:
    """Whether a command line runs a recognised heavy command — the gate's own judgement."""
    if not any(p.search(text) for p in pats):
        return False  # cheap prefilter: most process lines name no runner at all
    code = executed_text(without_heredoc_bodies(text))
    return any(p.search(code) for p in pats)


def _proc_argv(pid: int) -> Optional[str]:
    """A process's exact command line where /proc has it. `ps` prints a newline inside an argument
    as a space, which merges a heredoc body into its command (measured 2026-12-05: a `bash -c` whose
    heredoc body named a test runner read as a run)."""
    try:
        raw = Path(f"/proc/{pid}/cmdline").read_bytes()
    except OSError:
        return None
    parts = [x.decode("utf-8", "replace") for x in raw.split(b"\0") if x]
    if not parts:
        return None
    return " ".join([os.path.basename(parts[0])] + parts[1:])


def _parse_stat(text: str) -> Optional[Tuple[int, int, int]]:
    """(utime, stime, starttime) in clock ticks from the text of /proc/<pid>/stat, or None when it
    is malformed. `comm` may hold spaces and parens, so the fixed-width fields start after the LAST
    ')': state lands at index 0, so utime (field 14) is 11, stime (15) 12, starttime (22) 19."""
    try:
        fields = text[text.rindex(")") + 1:].split()
        return int(fields[11]), int(fields[12]), int(fields[19])
    except (ValueError, IndexError):
        return None


def _proc_cpu_age(pid: int) -> Optional[Tuple[float, float]]:
    """(cpu seconds, age in seconds) of one process from /proc, or None when unreadable — the caller
    then counts the tree (B-333: never under-count on an error). Age is CLOCK_BOOTTIME minus the
    start time, both on the boot clock: no wall-clock term for an NTP step to skew."""
    try:
        parsed = _parse_stat(Path(f"/proc/{pid}/stat").read_text())
        ticks = os.sysconf("SC_CLK_TCK")
        if parsed is None or ticks <= 0:
            return None
        utime, stime, starttime = parsed
        now = time.clock_gettime(time.CLOCK_BOOTTIME)
        return (utime + stime) / ticks, max(0.0, now - starttime / ticks)
    except (OSError, ValueError, AttributeError):  # AttributeError: no CLOCK_BOOTTIME here
        return None


def _idle_tree(cpu_age: Callable[[int], Optional[Tuple[float, float]]], pid: int,
               children: Dict[int, List[int]]) -> bool:
    """Whether the tree under `pid` has been idle its whole life (B-333): the CPU seconds of the
    root and ALL its live descendants, summed, are under DIRECT_RUN_IDLE_CPU_FRACTION of the root's
    age, and the root is at least DIRECT_RUN_MIN_AGE_S old. Any member that cannot be read, or an
    error, answers False — it fails toward 'busy', never toward a free slot."""
    try:
        members, stack = [], [pid]
        seen = {pid}
        while stack and len(members) < 4096:
            q = stack.pop()
            members.append(q)
            for c in children.get(q, ()):
                if c not in seen:
                    seen.add(c)
                    stack.append(c)
        root = cpu_age(pid)
        if root is None:
            return False
        age_s = root[1]
        if age_s < DIRECT_RUN_MIN_AGE_S:
            return False
        total = 0.0
        for m in members:
            read = root if m == pid else cpu_age(m)
            if read is None:
                return False
            total += read[0]
        return total < DIRECT_RUN_IDLE_CPU_FRACTION * age_s
    except Exception as exc:  # noqa: BLE001 — same fail direction as an unreadable /proc
        logger.debug("heavy runs: idle check failed (%s); tree counted", type(exc).__name__)
        return False


_SAFE_WORD = re.compile(r"[A-Za-z0-9._+-]{1,32}")


def _safe_word(first: str) -> str:
    """The command word shown by `--status`: the basename when it is a plain program name, else `?`.
    A path with a space gives a fragment, and a process that rewrites its title can put anything in
    it, so only a short plain word is ever printed."""
    word = os.path.basename(first)
    return word if _SAFE_WORD.fullmatch(word) else "?"


def _direct_run_rows(get: Getter, ps: Callable[[], Optional[str]], self_pid: Optional[int],
                     argv: Callable[[int], Optional[str]],
                     cpu_age: Callable[[int], Optional[Tuple[float, float]]]
                     ) -> Optional[List[Tuple[int, str, Optional[float], bool]]]:
    """One row per recognised direct tree: (pid, command word, age in seconds or None when unreadable,
    skipped as idle). None when the process table is unreadable. May raise; callers fail safe."""
    text = ps()
    if text is None:
        return None
    parent: Dict[int, int] = {}
    args: Dict[int, str] = {}
    for line in text.splitlines():
        parts = line.split(None, 2)
        if len(parts) < 3:
            continue
        try:
            pid, ppid = int(parts[0]), int(parts[1])
        except ValueError:
            continue  # one unreadable line costs that line, not the whole count
        first, _, rest = parts[2].partition(" ")
        parent[pid] = ppid
        args[pid] = (os.path.basename(first) + (" " + rest if rest else "")).strip()
    p = os.getpid() if self_pid is None else self_pid
    mine: set = {p}  # even when the asker is missing from the table (it raced the listing)
    p = parent.get(p, 0)
    while p in parent and p not in mine:
        mine.add(p)
        p = parent[p]
    children: Dict[int, List[int]] = {}
    for c, par in parent.items():
        children.setdefault(par, []).append(c)
    pats = patterns(get)
    heavy = {pid for pid, a in args.items()
             if a.split(" ", 1)[0] not in SHELLS
             and any(x.search(a) for x in pats) and is_heavy_text(argv(pid) or a, pats)}
    rows: List[Tuple[int, str, Optional[float], bool]] = []
    for pid in sorted(heavy):
        chain, q = [], parent.get(pid)
        while q in parent and q not in chain and len(chain) < 256:
            chain.append(q)
            q = parent[q]
        if pid in mine:
            continue  # NOT "an ancestor in mine": every process shares init and the user manager
        if _RUNNER_PROC.search(args[pid]) or any(_RUNNER_PROC.search(args.get(a, "")) for a in chain):
            continue
        if any(a in heavy for a in chain):
            continue  # counted once, at the top of its tree
        idle = _idle_tree(cpu_age, pid, children)
        try:
            read = cpu_age(pid)
        except Exception as exc:  # noqa: BLE001 — the age is only for display
            logger.debug("heavy runs: age of pid %d unreadable (%s)", pid, type(exc).__name__)
            read = None
        word = _safe_word(args[pid].split(" ", 1)[0])
        rows.append((pid, word, read[1] if read else None, idle))
        if idle:
            logger.debug("heavy runs: direct run pid %d idle since it started; not counted", pid)
        else:
            logger.debug("heavy runs: direct run pid %d", pid)
    return rows


def direct_runs(get: Getter = local_config.get, ps: Callable[[], Optional[str]] = _ps_table,
                self_pid: Optional[int] = None,
                argv: Callable[[int], Optional[str]] = _proc_argv,
                cpu_age: Callable[[int], Optional[Tuple[float, float]]] = _proc_cpu_age) -> Optional[int]:
    """Heavy runs going on this machine WITHOUT the runner, one per process tree (B-318).

    Read from the live process table, so a run started seconds ago counts although the one-minute
    load average has not seen it yet. Not counted: a tree under `set-run-heavy` (it holds a slot),
    anything in the asking process's own ancestry (a heavy script that calls the runner must not
    block itself), and — B-333 — a tree older than DIRECT_RUN_MIN_AGE_S whose root and live
    descendants together stayed under DIRECT_RUN_IDLE_CPU_FRACTION of a CPU over its lifetime.

    None — NOT 0 — when the process table cannot be read or judging it fails (B-339): a blind machine
    is not an idle one, and the callers treat None as "no local room". A single unreadable tree member
    still counts that tree (fail toward busy) inside the count."""
    try:
        rows = _direct_run_rows(get, ps, self_pid, argv, cpu_age)
        return None if rows is None else sum(1 for r in rows if not r[3])
    except Exception as exc:  # noqa: BLE001 — the callers decide what unknown means
        _note_blind(f"judging the table failed: {type(exc).__name__}")
        return None


def direct_run_report(get: Getter = local_config.get, ps: Callable[[], Optional[str]] = _ps_table,
                      self_pid: Optional[int] = None,
                      argv: Callable[[int], Optional[str]] = _proc_argv,
                      cpu_age: Callable[[int], Optional[Tuple[float, float]]] = _proc_cpu_age
                      ) -> Tuple[Optional[int], List[str]]:
    """(count, lines) for `set-run-heavy --status`, both from ONE process-table snapshot. The lines
    name each recognised direct tree: pid, command word, age, and for a skipped idle tree that it was
    skipped and why — never a command line, a path or an argument (those can carry private names).
    The count is None when the table could not be read or judging failed: `--status` then says so
    instead of printing a bare 0, and `direct_runs`, which the decision uses, gives None there as well."""
    try:
        rows = _direct_run_rows(get, ps, self_pid, argv, cpu_age)
    except Exception as exc:  # noqa: BLE001
        logger.warning("heavy runs: direct-run listing failed (%s); status reports it unreadable", type(exc).__name__)
        return None, []
    if rows is None:
        return None, []
    out = []
    for pid, word, age, idle in rows:
        shown = f"{age / 60:.0f} min old" if age is not None else "age unreadable"
        if idle:
            out.append(f"pid {pid} {word}, {shown}: skipped, idle since it started "
                       f"(under {DIRECT_RUN_IDLE_CPU_FRACTION:.0%} CPU, older than {DIRECT_RUN_MIN_AGE_S:.0f} s)")
        else:
            out.append(f"pid {pid} {word}, {shown}: counted")
    return sum(1 for r in rows if not r[3]), out


def direct_run_lines(*a, **k) -> List[str]:
    """The lines of `direct_run_report` alone."""
    return direct_run_report(*a, **k)[1]


def gate(command: str, get: Getter = local_config.get, sat: Callable[[], Optional[str]] = None) -> Optional[str]:
    """The refusal text for a direct heavy command while the machine is saturated, else None."""
    if not command or RUNNER.search(command):
        return None
    code = executed_text(without_heredoc_bodies(command))
    if not any(p.search(code) for p in patterns(get)):
        return None
    why = (sat or (lambda: saturated(get)))()
    if not why:
        return None
    # Under `prefer remote` the machine may be idle: "saturated" would state a false reason.
    lead = "This machine sends heavy runs to a host first" if why == PREFER_WHY else f"This machine is saturated ({why})"
    # A build's product stays in the host's copy: an agent that needs it here must be told, or it
    # reads exit 0 as "built" and serves the old files.
    output = ("\nBuilt files are not copied back. If you need them on this machine:\n  set-run-heavy --local "
              "--because \"the built files are needed here\" -- 'cd <full path of the tree> && <command>'"
              if any(re.search(p, code) for p in BUILD_PATTERNS) else "")
    bound = (f", up to {int(_num(get, 'max_wait_s'))} s when no host can take it" if why == BLIND_WHY else "")
    return (f"{lead}. Run the heavy command through the runner, which waits "
            f"for a slot or offloads it to a free host{bound} (do not add --local):\n  set-run-heavy -- {shlex.quote(command)}{output}")
