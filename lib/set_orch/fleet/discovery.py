"""Who is running, and where — from process state, never from a command line.

Task 2.1/2.2/2.4 of the `fleet-view` change, plus the parts of findings CB-2 and
CB-8 that touch discovery.

The load-bearing measurement (2026-08-18, this machine): an interactive agent's
command line is the binary and one flag, and names no path at all. Only `cwd`
says which project it is in. A naive match of the binary's name against every
process command line returned **31 false positives** — all of them shell
snapshots whose path happens to contain the word — so identity is read from
`/proc/<pid>/comm`, and the project from `/proc/<pid>/cwd`.

The runtime writes one record per live session under `~/.claude/sessions/<pid>.json`
carrying `pid`, `sessionId`, `cwd`, `procStart`, `name` and `status`. Measured the
same day: **23 records, 23 live processes, one to one, nothing stale.** That record
is therefore the binding between a process and its session log — a recorded fact,
not the 4-of-9 heuristic the design had to allow for. `sources` on each agent says
which of them knew about it, so a session the record missed is visible as such
rather than absent.
"""

from __future__ import annotations

import json
import logging
import os
import re
import sqlite3
import subprocess
from contextlib import closing
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence

from . import procsource

logger = logging.getLogger(__name__)

#: The runtime's per-session records. One file per live session, named by pid.
SESSION_RECORD_DIR = Path.home() / ".claude" / "sessions"

#: Where the runtime keeps one transcript directory per project.
SESSION_LOG_ROOT = Path.home() / ".claude" / "projects"

#: Where `set-hook-agy-session` writes one record per live `agy` session, named by pid.
def agy_session_record_dir() -> Path:
    root = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(root) / "set-core" / "agy-sessions"


#: Where `agy` writes per-conversation transcripts (`<id>/.system_generated/logs/transcript.jsonl`).
AGY_LOG_ROOT = Path.home() / ".gemini" / "antigravity-cli" / "brain"

#: Where `agy` keeps one summary row per conversation, its own "needs you" mark included.
AGY_SUMMARY_DB = AGY_LOG_ROOT.parent / "conversation_summaries.db"

#: `comm` is truncated to 15 characters by the kernel, so match on that basis.
AGENT_COMM = "claude"
AGENT_COMMS = ("claude", "agy")

#: `agy` subcommands that are utilities or protocol servers, never interactive agent sessions.
AGY_SUBCOMMANDS = frozenset({
    "acp", "agent", "agents", "changelog", "conversations", "help", "install",
    "mcp", "mic-serve", "models", "plugin", "plugins", "remote-control",
    "update", "usage",
})

#: Flags that mean "this is a one-shot subprocess, not a session someone is sitting at".
#: Finding CB-8: the framework itself spawns these during every orchestration run, with
#: the project as cwd — exactly what discovery enumerates — and each would otherwise get
#: a tile, reported as waiting the moment it finished its last turn.
NON_INTERACTIVE_FLAGS = ("-p", "--print", "--prompt", "--input-format", "--output-format")


def is_agent_comm(comm: Optional[str]) -> bool:
    """Whether a kernel `comm` names a supported agent harness."""
    return comm in AGENT_COMMS


def harness_of_comm(comm: Optional[str]) -> str:
    """The harness name for a kernel `comm` (`"agy"` or `"claude"`)."""
    return "agy" if comm == "agy" else "claude"

#: Flags that mean the process is not a session at all, though its comm, exe and argv[0]
#: are the agent binary's. Measured 2026-11-23 on the relation map: a `claude
#: --chrome-native-host` process (the browser extension's native messaging host, cwd
#: `~/.claude/chrome`, two days old) was listed as an interactive agent of a project
#: called `chrome`, with "no mandate" — a tile for something nobody can talk to.
NOT_A_SESSION_FLAGS = ("--chrome-native-host",)


#: Every source the fleet asks about an agent. Named here so `sources_missing`
#: is the complement of a stated set rather than of whatever a caller passed —
#: an absence measured against an unstated whole is not a measurement.
CONSULTED_SOURCES = ("process", "session-record", "registry")


@dataclass
class Agent:
    """One live agent session.

    `sources` is not decoration. A session can be alive and unknown to the
    runtime's own records — measured twice on 2026-08-18, from two unrelated
    causes: a session still sitting at its start-up trust prompt, and a session
    that inherited a parent's child-session marker and so writes no transcript
    at all (the default for anything the framework spawns). Both are running
    work. Reporting them with an empty source list is the point.
    """

    pid: int
    cwd: str
    #: Resolved through git, so every worktree of one repository reports one project.
    project_root: Optional[str] = None
    project_name: Optional[str] = None
    branch: Optional[str] = None
    session_id: Optional[str] = None
    session_log: Optional[str] = None
    #: The address the runtime's cross-session channel answers to.
    name: Optional[str] = None
    #: `interactive` for a session someone is sitting at; `oneshot` for a `-p` subprocess.
    kind: str = "interactive"
    #: Which CLI runtime owns this session (`"claude"` or `"agy"`).
    harness: str = "claude"
    #: Which sources knew about this agent: "process", "session-record", "registry".
    sources: List[str] = field(default_factory=list)

    @property
    def sources_missing(self) -> List[str]:
        """Which sources were CONSULTED and did not know about this agent.

        Task 2.8 asks for the sources that lacked it, and a surface cannot derive
        that from `sources` alone: a shorter list is only meaningful against the
        set that was asked. Without this, "known to one source" and "known to one
        of three" render identically — and the second is the one worth looking at.

        Derived from a named constant rather than from whatever happens to be in
        `sources`, so a source that stops being consulted disappears from BOTH
        lists instead of silently becoming a permanent absence.
        """
        return [name for name in CONSULTED_SOURCES if name not in self.sources]
    #: True when the binding to `session_log` came from a record rather than a guess.
    binding_confirmed: bool = False
    #: The runtime's session record, verbatim and uninterpreted. Carried because
    #: `state.read_state` needs the declared status to tell "stopped at a prompt"
    #: from "finished its turn" — the one thing the log cannot distinguish. It is
    #: deliberately NOT part of any API payload: it holds a cwd, a socket path
    #: and a session name, none of which the surface asked for.
    record: Optional[dict] = None

    @property
    def is_interactive(self) -> bool:
        return self.kind == "interactive"


@dataclass
class ProjectEntry:
    """A project the fleet knows about, and which sources knew it."""

    root: str
    name: str
    sources: List[str] = field(default_factory=list)
    agent_pids: List[int] = field(default_factory=list)
    archived: bool = False


# --------------------------------------------------------------------------- #
# process state
# --------------------------------------------------------------------------- #

def _proc_argv(pid: int, proc_root: str = "/proc") -> List[str]:
    """This process's arguments, or `[]` when they could not be read.

    `[]` for unreadable is the shape every caller here already relied on, and it
    is kept: the one consumer is a flag test, and a flag is absent either way.
    The source distinguishes the two — see `procsource` — for the callers that
    act on the difference.
    """
    return procsource.argv(pid, root=proc_root) or []


def _proc_cwd(pid: int, proc_root: str = "/proc") -> Optional[str]:
    return procsource.cwd(pid, root=proc_root)


def _live_agent_pids(proc_root: str = "/proc") -> List[int]:
    """Every live process whose executable identity is a supported agent binary.

    Identity, not substring: matching command lines instead finds every shell
    that happens to have the word in a path — 31 of them on the machine this was
    measured on. Where the identity comes from is the source's business now; it
    was `/proc/<pid>/comm` on one platform and nothing at all on the other, which
    is what this change repaired.

    An unreadable process table yields `[]` here — right for a listing, where an
    empty screen is honest. `live_session_ids()` deliberately does NOT do this;
    see its docstring for the caller that must not be told "nothing" by a reader
    that could not look.
    """
    return list(procsource.live_pids(AGENT_COMMS, root=proc_root) or [])


def _classify_kind(pid: int, proc_root: str = "/proc") -> str:
    """Interactive session, or a one-shot subprocess the framework spawned (CB-8)."""
    return _kind_of(_proc_argv(pid, proc_root))


def _kind_of(argv: Sequence[str]) -> str:
    """The same test, applied to arguments already in hand.

    Split out so the fleet-wide walk can read every argument vector in one go on
    a platform where each read is a process spawn, without asking twice.
    """
    for arg in list(argv)[1:]:
        if arg in NON_INTERACTIVE_FLAGS:
            return "oneshot"
        for flag in NON_INTERACTIVE_FLAGS:
            if arg.startswith(f"{flag}="):
                return "oneshot"
    return "interactive"


def _argv_belies_identity(argv: Sequence[str]) -> bool:
    """True when the argv PROVES the process is not an agent, despite its comm.

    The third identity, found live on 2026-09-11 (B-143): the harness's own tool
    children can wear the agent's comm AND exe while their argv names the tool —
    measured on five Monitor grep stages at once, each with `/proc/<pid>/comm` =
    the agent name, `/proc/<pid>/exe` = the agent binary, and a `cmdline` whose
    argv[0] was the grep's own name. Executable identity cannot refuse them; a
    real session's argv[0] is always the binary path or the bare binary name, so
    the basename is the test — the same structural shape `_is_waiter_argv` uses
    for waiters.

    An UNREADABLE argv proves nothing and excludes nothing: the false direction
    here hides a real session, and a reader who could not see the argv has not
    seen a tool name either.
    """
    if not argv:
        return False
    if any(flag in list(argv)[1:] for flag in NOT_A_SESSION_FLAGS):
        return True
    exe = os.path.basename(argv[0])
    if exe not in AGENT_COMMS:
        return True
    if exe == "agy":
        # Utility subcommands (`agy models`, `agy usage`, `agy acp`, `agy remote-control`, …)
        # share the binary name and are not interactive agent sessions.
        if len(argv) > 1 and argv[1] in AGY_SUBCOMMANDS:
            return True
    return False


# --------------------------------------------------------------------------- #
# the runtime's session records
# --------------------------------------------------------------------------- #

def _read_record_dir(record_dir: Path, records: Dict[int, dict]) -> None:
    if not record_dir.is_dir():
        logger.debug("fleet discovery: no session record dir at %s", record_dir)
        return
    for path in record_dir.glob("*.json"):
        try:
            data = json.loads(path.read_text())
        except (OSError, ValueError) as exc:
            logger.warning("fleet discovery: unreadable session record %s: %s", path.name, exc)
            continue
        pid = data.get("pid")
        if not isinstance(pid, int):
            logger.warning("fleet discovery: session record %s has no pid", path.name)
            continue
        records[pid] = data


def _load_session_records(
    record_dir: Path = SESSION_RECORD_DIR,
    agy_record_dir: Optional[Path] = None,
) -> Dict[int, dict]:
    """pid -> record, for records that are readable and name their own pid."""
    records: Dict[int, dict] = {}
    _read_record_dir(record_dir, records)
    extra_dir = agy_record_dir if agy_record_dir is not None else (
        agy_session_record_dir() if record_dir == SESSION_RECORD_DIR else None
    )
    if extra_dir is not None and extra_dir != record_dir:
        _read_record_dir(extra_dir, records)
    return records


#: Flags that explicitly name the resumed session/conversation id on a process's argv.
_RESUME_SESSION_FLAGS = ("--resume", "--conversation", "-r")


def _resumed_session_from_argv(argv: Sequence[str]) -> Optional[str]:
    """Explicit session/conversation id passed via `--resume` / `--conversation` / `-r`.

    Measured 2026-12-22 after `set-fleet-owner-restart`: `agy --resume <uuid>`
    does not fire `SessionStart` until the user sends a turn, so no per-PID
    record exists under `agy-sessions/` yet. Without reading the explicit id
    from the process's own argv, every resumed `agy` agent showed `state=unknown`,
    `last_human_input_seconds=None` (breaking `latest` mode order), and `? ?`
    (unmeasured cache + unconfirmed binding). A live session record always takes
    precedence (e.g. after `/clear` switches the session id on the same PID).
    """
    args = list(argv)[1:]
    for i, tok in enumerate(args):
        if tok in _RESUME_SESSION_FLAGS:
            if i + 1 < len(args):
                val = args[i + 1].strip()
                if val and not val.startswith("-"):
                    return val
        for flag in ("--resume=", "--conversation="):
            if tok.startswith(flag):
                val = tok[len(flag):].strip()
                if val:
                    return val
    return None


def _agy_subagent_running(session_id: str, started_ms: Any, db_path: Path) -> bool:
    """Is a subagent that this `agy` conversation started still working?

    B-474. A parent ends its own turn while it waits for its subagent, so its record and its own
    row both say idle. The runtime keeps the subagent's row: measured 2027-01-02 (agy 1.6.4), of
    240 such rows only the one at work said RUNNING, and every killed one said IDLE. A subagent can
    start its own (5 such rows), and then waits idle itself, so every level below is asked.

    A process that is killed leaves its subagent's row at RUNNING for good (measured the same day),
    and a resumed parent would read busy for ever. So a row counts only when it changed after this
    process started.
    """
    since = ""
    if isinstance(started_ms, (int, float)):
        # The runtime writes `2027-01-01 23:34:16.118089972+00:00`, always in UTC: text order is time order.
        since = datetime.fromtimestamp(started_ms / 1000, timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    try:
        with closing(sqlite3.connect(f"{db_path.as_uri()}?mode=ro", uri=True, timeout=0.2)) as db:
            return db.execute(
                "WITH RECURSIVE below(id, status, killed, at) AS ("
                " SELECT conversation_id, status, killed, last_modified_time FROM conversation_summaries"
                " WHERE spawner_conversation_id = ? AND spawner_conversation_id != ''"
                " UNION SELECT c.conversation_id, c.status, c.killed, c.last_modified_time FROM conversation_summaries c"
                " JOIN below ON c.spawner_conversation_id = below.id AND c.spawner_conversation_id != '')"
                " SELECT 1 FROM below WHERE killed = 0 AND status = 'CASCADE_RUN_STATUS_RUNNING'"
                " AND at >= ? LIMIT 1",
                (session_id, since),
            ).fetchone() is not None
    except (sqlite3.Error, ValueError) as exc:
        logger.debug("fleet discovery: agy subagents not readable: %s", type(exc).__name__)
        return False


def _with_agy_runtime_status(record: Optional[dict], db_path: Optional[Path] = None) -> Optional[dict]:
    """The `agy` hook's record, corrected by the runtime; busy while its subagent works."""
    corrected = _with_agy_own_status(record, db_path)
    if not corrected or corrected.get("harness") != "agy" or corrected.get("status") != "idle":
        return corrected
    path = AGY_SUMMARY_DB if db_path is None else db_path
    if not corrected.get("sessionId") or not path.is_file():
        return corrected
    running = _agy_subagent_running(corrected["sessionId"], corrected.get("startedAt"), path)
    return {**corrected, "status": "busy"} if running else corrected


def _with_agy_own_status(record: Optional[dict], db_path: Optional[Path] = None) -> Optional[dict]:
    """The `agy` hook's record, corrected by what the runtime says about the same conversation.

    B-407. No hook tells of a permission prompt or a question, and none runs when a person refuses
    one with Esc: the record says `busy` through the wait and for ever after the refusal. The
    runtime's own row has both. Measured 2026-12-24 (agy 1.6.4): `has_waiting_steps` is 1 while a
    prompt or a question is open and 0 once it is answered; after an Esc the status is `IDLE`.

    The row wins where it is not older than the record, and an open prompt wins over `busy` at any
    age: a call made in parallel with the one that waits finishes, and its hook writes `busy` after
    the prompt opened (measured: 34 ms after). A mark left over from an earlier turn is caught in
    `state.py`, which knows when the open call was made. Any failure to read it leaves the
    record as it was: this is a second source, never a precondition.
    """
    if not record or record.get("harness") != "agy" or not record.get("sessionId"):
        return record
    path = AGY_SUMMARY_DB if db_path is None else db_path
    if not path.is_file():
        return record
    try:
        with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True, timeout=0.2)) as db:
            row = db.execute(
                "SELECT has_waiting_steps, status, last_modified_time FROM conversation_summaries"
                " WHERE conversation_id = ?",
                (record["sessionId"],),
            ).fetchone()
        if row is None:
            return record
        waiting, status = bool(row[0]), str(row[1])
        # Nine decimals in the runtime's stamp, fewer when it ends in zeros; six always parse.
        stamp = re.sub(r"\.(\d+)", lambda m: "." + m[1][:6].ljust(6, "0"), str(row[2]), count=1)
        changed_ms = int(datetime.fromisoformat(stamp).timestamp() * 1000)
    except (sqlite3.Error, ValueError) as exc:
        logger.debug("fleet discovery: agy summary not readable: %s", type(exc).__name__)
        return record
    recorded_ms = record.get("statusUpdatedAt")
    older = isinstance(recorded_ms, (int, float)) and changed_ms < recorded_ms
    if older and not (waiting and record.get("status") == "busy"):
        return record
    if waiting:
        return {**record, "status": "waiting", "waitingFor": "permission prompt",
                "statusUpdatedAt": changed_ms}
    if status == "CASCADE_RUN_STATUS_IDLE" and record.get("status") != "idle":
        corrected = {**record, "status": "idle", "statusUpdatedAt": changed_ms}
        corrected.pop("waitingFor", None)
        return corrected
    return record


def _agy_session_log_for(
    session_id: Optional[str],
    record: Optional[dict],
    agy_log_root: Optional[Path] = None,
) -> Optional[str]:
    if record and isinstance(record.get("transcriptPath"), str) and record["transcriptPath"]:
        recorded = Path(record["transcriptPath"])
        # Prefer the compact `transcript.jsonl` sibling over `transcript_full.jsonl`
        # when present: measured ~2x smaller with identical turn/token metadata, so
        # bounded 256 KB tail reads cover twice as many turns and keep excerpts visible.
        if recorded.name == "transcript_full.jsonl":
            compact = recorded.with_name("transcript.jsonl")
            if compact.is_file():
                return str(compact)
        return str(recorded)
    if not session_id:
        return None
    root = AGY_LOG_ROOT if agy_log_root is None else agy_log_root
    candidate = root / session_id / ".system_generated" / "logs" / "transcript.jsonl"
    if candidate.is_file():
        return str(candidate)
    full = root / session_id / ".system_generated" / "logs" / "transcript_full.jsonl"
    return str(full) if full.is_file() else None


def _session_log_for(session_id: str, log_root: Optional[Path] = None) -> Optional[str]:
    """The transcript for a session id, or None.

    A missing log is reported as missing. There is deliberately no fallback to
    "the newest log in this project" — measured at 4 correct of 9, and its
    failures are confident wrong answers rather than absences.

    One lookup walks every project directory under the root (measured 2026-09-06:
    ~3000 of them, ~8 ms warm), which is the right price for a single question —
    and pure waste for a caller that must answer many ids at once. That caller
    should build `session_log_index()` once and read it; the two agree on every
    id, including which path wins when two projects hold the same session id.
    """
    if not session_id:
        return None
    root = SESSION_LOG_ROOT if log_root is None else log_root
    matches = sorted(root.glob(f"*/{session_id}.jsonl"))
    if matches:
        return str(matches[0])
    if log_root is None or root == SESSION_LOG_ROOT:
        return _agy_session_log_for(session_id, None)
    return None


def _index_agy_logs(agy_log_root: Path, index: Dict[str, str]) -> None:
    try:
        entries = list(os.scandir(agy_log_root))
    except OSError:
        return
    for entry in entries:
        try:
            if not entry.is_dir():
                continue
            sid = entry.name
            if sid in index:
                continue
            logs_dir = Path(entry.path) / ".system_generated" / "logs"
            compact = logs_dir / "transcript.jsonl"
            if compact.is_file():
                index[sid] = str(compact)
                continue
            full = logs_dir / "transcript_full.jsonl"
            if full.is_file():
                index[sid] = str(full)
        except OSError:
            continue


def session_log_index(log_root: Optional[Path] = None) -> Dict[str, str]:
    """Every transcript under the root, keyed by session id — one scan.

    Selection matches `_session_log_for` exactly: when two project directories
    hold the same session id, the lexicographically first path wins, which is
    what that function's `sorted(...)[0]` picks. Measured 2026-09-06 (B-139): a
    full scan of ~3000 project directories costs ~14 ms, against ~8 ms PER ID
    for the per-id glob — a roster read over 380 entries paid 380 scans for one
    scan's worth of answer.
    """
    root = SESSION_LOG_ROOT if log_root is None else log_root
    index: Dict[str, str] = {}
    try:
        root_entries = list(os.scandir(root))
    except OSError:
        root_entries = []
    for entry in root_entries:
        try:
            if not entry.is_dir():
                continue
            for child in os.scandir(entry.path):
                name = child.name
                if name.endswith(".jsonl"):
                    session_id = name[:-len(".jsonl")]
                    path = child.path
                    if session_id not in index or path < index[session_id]:
                        index[session_id] = path
        except OSError:
            continue  # a directory that cannot be read holds no answer we owe
    if log_root is None or root == SESSION_LOG_ROOT:
        _index_agy_logs(AGY_LOG_ROOT, index)
    return index


# --------------------------------------------------------------------------- #
# project resolution
# --------------------------------------------------------------------------- #

def _git_common_dir(cwd: str) -> Optional[str]:
    """The shared `.git` every worktree of one repository writes through."""
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "--git-common-dir"],
            cwd=cwd, capture_output=True, text=True, timeout=10,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        logger.debug("fleet discovery: git-common-dir failed in %s: %s", cwd, exc)
        return None
    if proc.returncode != 0:
        return None
    raw = proc.stdout.strip()
    if not raw:
        return None
    path = Path(raw)
    if not path.is_absolute():
        path = (Path(cwd) / path).resolve()
    return str(path)


def _git_branch(cwd: str) -> Optional[str]:
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"],
            cwd=cwd, capture_output=True, text=True, timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    return proc.stdout.strip() or None


def resolve_project(cwd: str) -> tuple[Optional[str], Optional[str]]:
    """(project_root, project_name) for a working directory, through git.

    Every worktree of one repository resolves to the same project, because the
    common git directory is shared. A directory that is not in a repository
    resolves to nothing rather than to itself — the caller decides what to do
    with an agent whose project is unknown.
    """
    common = _git_common_dir(cwd)
    if not common:
        return None, None
    root = os.path.dirname(common) if os.path.basename(common) == ".git" else common
    return root, os.path.basename(root.rstrip("/")) or None


# --------------------------------------------------------------------------- #
# public entry points
# --------------------------------------------------------------------------- #

def discover_agents(
    *,
    include_oneshot: bool = False,
    proc_root: str = "/proc",
    record_dir: Path = SESSION_RECORD_DIR,
    log_root: Path = SESSION_LOG_ROOT,
    registry_pids: Optional[Iterable[int]] = None,
) -> List[Agent]:
    """Every live agent session on this machine.

    `include_oneshot` defaults to False: the framework's own short-lived
    subprocesses run with a project as their cwd and are indistinguishable from
    a session by cwd alone (finding CB-8). They are classified, not guessed at —
    excluded by default and available on request.
    """
    records = _load_session_records(record_dir)
    registry = set(registry_pids or ())
    agents: List[Agent] = []

    # Read cwd and arguments for every candidate in ONE call each rather than two
    # per agent. On `/proc` this is the same file reads in a different order; on a
    # platform where each read is a process spawn it is the difference between
    # three subprocesses per pass and two per agent. The batch answers for every
    # pid it was asked about, with an unreadable one mapped to None individually —
    # so a process that exits mid-pass costs its own row, not the whole reading.
    pids = sorted(_live_agent_pids(proc_root))
    cwds = procsource.cwds(pids, root=proc_root)
    argvs = procsource.argvs(pids, root=proc_root) or {}
    # One scan for every agent, never one glob per agent — the rule
    # `_session_log_for` states for many-id callers, and this is one. Measured
    # 2026-09-21 on ~6400 transcript directories: 10 per-id globs cost 205 ms
    # warm and 0.8 s under load, the index 31 ms, same path for every id. This
    # function runs on every fleet poll AND inside the file panel's root check,
    # so the per-id cost was paid several times a second per open dashboard.
    # Built lazily: a pass with no session record pays nothing.
    log_index: Optional[Dict[str, str]] = None

    for pid in pids:
        cwd = cwds.get(pid)
        if cwd is None:
            logger.debug("fleet discovery: pid %s has no readable cwd, skipping", pid)
            continue
        argv = argvs.get(pid, [])
        # Refused on the argv's positive testimony, never on a missing record —
        # a session at its start-up trust prompt has neither argv trouble nor a
        # record, and must stay visible (measured, see _argv_belies_identity).
        if _argv_belies_identity(argv):
            logger.debug(
                "fleet discovery: pid %s wears the agent identity but argv names %s, skipping",
                pid, argv[0],
            )
            continue
        kind = _kind_of(argv)
        if kind != "interactive" and not include_oneshot:
            continue

        sources = ["process"]
        record = _with_agy_runtime_status(records.get(pid))
        session_id = None
        name = None
        exe_harness = (
            "agy"
            if (argv and os.path.basename(argv[0]) == "agy")
            or (record and record.get("harness") == "agy")
            or procsource.comm(pid, root=proc_root) == "agy"
            else "claude"
        )
        resumed_from_argv = False
        if record is not None:
            sources.append("session-record")
            session_id = record.get("sessionId")
            name = record.get("name")
        else:
            resumed_id = _resumed_session_from_argv(argv)
            if resumed_id:
                session_id = resumed_id
                resumed_from_argv = True
        if pid in registry:
            sources.append("registry")

        if exe_harness == "agy":
            session_log = _agy_session_log_for(session_id, record)
        else:
            if session_id and log_index is None:
                log_index = session_log_index(log_root)
            session_log = log_index.get(session_id) if session_id and log_index is not None else None
        root, project_name = resolve_project(cwd)
        agents.append(
            Agent(
                pid=pid,
                cwd=cwd,
                project_root=root,
                project_name=project_name,
                branch=_git_branch(cwd),
                session_id=session_id,
                session_log=session_log,
                name=name,
                kind=kind,
                harness=exe_harness,
                sources=sources,
                binding_confirmed=(record is not None) or (resumed_from_argv and session_log is not None),
                record=record,
            )
        )

    _log_summary(len(agents), sum(1 for a in agents if not a.binding_confirmed))
    return agents


#: The last summary logged at INFO. B-310: the dashboard discovers every ~1.5 s, and an INFO line
#: each time (15 319 in six hours) evicted the night from a 256 MB journal — including the start
#: of an incident. A summary is news only when it changed.
_last_summary: Optional[tuple] = None


def _log_summary(count: int, unbound: int) -> None:
    global _last_summary
    summary = (count, unbound)
    level = logging.DEBUG if summary == _last_summary else logging.INFO
    _last_summary = summary
    logger.log(level, "fleet discovery: %d agent(s), %d without a session record", count, unbound)


def _ppid(pid: int, proc_root: str = "/proc") -> Optional[int]:
    """The parent pid, or None when it could not be read.

    The parse that makes this safe on `/proc` — start after the LAST `)`, because
    field 2 is a `comm` in parentheses and a comm may contain spaces and
    parentheses — now lives in the source's Linux backend, next to the platform
    it is a fact about.
    """
    return procsource.ppid(pid, root=proc_root)


def parent_seat(
    pid: int,
    *,
    proc_root: str = "/proc",
    record_dir: Path = SESSION_RECORD_DIR,
    max_depth: int = 40,
) -> Optional[Dict[str, Any]]:
    """The first agent ANCESTOR of a process, reported by seat rather than by pid.

    Task 2.5. The walk climbs through non-agent processes — an agent that runs
    `claude` from its own shell is two links away, not one — and stops at the
    first ancestor whose `comm` is the agent binary.

    **By seat, never by pid, and the returned dict says so:** a pid is reused, so
    a remembered one may name something else entirely by the time anyone reads
    it. The seat is the runtime's own session identity.

    ⚠ **MEASURED 2026-08-19, and it bounds what this can ever answer: 0 of 23
    live agents had an agent ancestor.** More decisively, an agent started from
    the fleet screen has the OWNER — a plain python process — as its parent, and
    systemd above that. So process ancestry cannot express "which agent asked for
    this one", and never will for anything the framework starts. That relation
    has to be RECORDED at the moment of starting; see `OwnedAgent.requested_by`.
    This function answers the other half honestly, and returns `None` rather than
    guessing when there is no agent above.
    """
    records = _load_session_records(record_dir)
    current = _ppid(pid, proc_root)
    depth = 0
    while current and current > 1 and depth < max_depth:
        comm = procsource.comm(current, root=proc_root)
        if comm is not None and is_agent_comm(comm):
            record = records.get(current) or {}
            return {
                "seat": record.get("name"),
                "session_id": record.get("sessionId"),
                # Named so a reader can tell a measured relation from a recorded
                # one; they answer different questions and can disagree.
                "source": "ancestry",
                # Present only because a pid with no record has no seat at all,
                # and reporting nothing would lose the relation entirely.
                "pid_without_seat": None if record else current,
            }
        current = _ppid(current, proc_root)
        depth += 1
    return None


def live_session_ids(
    proc_root: str = "/proc",
    record_dir: Path = SESSION_RECORD_DIR,
) -> Optional[set]:
    """Session ids that a live process is currently bound to, or **None**.

    `None` means the question could not be answered, and it is a different value
    from the empty set on purpose. Every other reader in this module treats an
    unreadable process table as "no agents" and logs a warning, which is right
    for a listing — an empty screen is honest when nothing can be seen.

    It is exactly wrong for the caller this exists for. Task 5.7 refuses to
    resume a session that something is already running, and there the empty set
    means *go ahead*: a table that could not be read would clear the way for a
    resume onto a live session, which forks its conversation silently (design
    §6.1). So the failure is surfaced rather than flattened, and the caller
    treats undeterminable liveness as live.
    """
    pids = procsource.live_pids(AGENT_COMMS, root=proc_root)
    if pids is None:
        # The one place in this module that must NOT flatten to empty. Before the
        # process source existed this function carried its own platform branch,
        # because `/proc` does not exist on macOS and the walk below could only
        # ever return None there — "liveness undeterminable", permanently, which
        # the caller reads as "the session is live". Safe for a resume and
        # useless for everything else.
        return None
    live_pids = set(pids)

    try:
        records = _load_session_records(record_dir)
    except OSError as exc:
        logger.warning("fleet discovery: cannot read the session records: %s", exc)
        return None

    bound = {
        str(record.get("sessionId"))
        for pid, record in records.items()
        if pid in live_pids and record.get("sessionId")
    }
    # A process launched with `--resume X` stays X's lineage after a /clear, but its
    # record then names the NEW session id. Measured 2026-11-29: two restore rounds
    # 36 s apart, both round-1 sessions auto-cleared in between, and round 2 resumed
    # X a second time beside the running process — two copies of one conversation.
    # So the resume target counts as bound too. This only ever ADDS ids, which is
    # the safe direction for every caller (fewer resumes, never more).
    bound |= _resume_targets(sorted(live_pids), proc_root)
    return bound


def unbound_agy_live(
    proc_root: str = "/proc",
    record_dir: Path = SESSION_RECORD_DIR,
) -> bool:
    """True when any live `agy` process has no recorded session id, or liveness cannot be read.

    Fail-closed companion to `live_session_ids()`: if an `agy` process is running without a
    session record naming its conversation id, that id is absent from `live_session_ids()`, so
    an `agy` waiter carrying `ANTIGRAVITY_CONVERSATION_ID` must be treated as alive rather than
    orphaned.
    """
    pids = procsource.live_pids(frozenset({"agy"}), root=proc_root)
    if pids is None:
        return True
    if not pids:
        return False
    try:
        records = _load_session_records(record_dir)
    except OSError as exc:
        logger.warning("fleet discovery: cannot read the session records: %s", exc)
        return True
    argvs = procsource.argvs(sorted(pids), root=proc_root) or {}
    for pid in pids:
        argv = argvs.get(pid) or []
        if len(argv) > 1 and argv[1] in AGY_SUBCOMMANDS:
            continue
        rec = records.get(pid)
        if not (rec and rec.get("sessionId")):
            return True
    return False


def _resume_targets(pids: Sequence[int], proc_root: str = "/proc") -> set:
    """The session ids these processes were started to resume (`--resume X`,
    `--resume=X`, `-r X`, `--session-id X`). Unreadable arguments add nothing."""
    argvs = procsource.argvs(pids, root=proc_root) or {}
    targets = set()
    for argv in argvs.values():
        for i, arg in enumerate(argv or []):
            if arg in ("--resume", "-r", "--session-id", "--conversation") and i + 1 < len(argv):
                value = argv[i + 1]
            elif arg.startswith(("--resume=", "--session-id=", "--conversation=")):
                value = arg.split("=", 1)[1]
            else:
                continue
            if value and not value.startswith("-"):
                targets.add(value)
    return targets


def is_agent_process(pid: int, proc_root: str = "/proc") -> bool:
    """Whether THIS pid is a live agent, asked of the pid rather than of a list.

    Identity, not a substring: `comm` is what the kernel records as the program's
    name, and matching command lines finds every shell whose path happens to
    contain the word — 31 of them on the machine this was measured on.
    """
    return is_agent_comm(procsource.comm(pid, root=proc_root))


def discover_agent(
    pid: int,
    *,
    proc_root: str = "/proc",
    record_dir: Path = SESSION_RECORD_DIR,
    log_root: Path = SESSION_LOG_ROOT,
    resolve_git: bool = False,
) -> Optional[Agent]:
    """One agent by pid, without enumerating or resolving the whole fleet.

    Exists because the per-agent routes were paying for the whole inventory to
    answer about one session: opening a log ran `discover_agents()`, which asks
    git for the project root and the branch of **every** agent — two subprocesses
    each, ~44 on the machine this was measured on — and the surface polls an open
    log every 5 seconds. Task 6.2's rule, stated the other way round: listing
    every agent must not read every log, and reading one log must not list every
    agent.

    `resolve_git` is off by default and that is the whole saving. A caller that
    wants the log or the state needs the session binding, not the branch; a
    caller that wants to display the agent asks for it explicitly.

    **The pid is still re-verified rather than trusted**, which is why this
    returns `Optional` instead of taking the caller's word: pids are reused, and
    answering with whatever log a stale pid maps to would serve one session's
    conversation under another's name.
    """
    if not is_agent_process(pid, proc_root):
        return None
    cwd = _proc_cwd(pid, proc_root)
    if cwd is None:
        logger.debug("fleet discovery: pid %s has no readable cwd", pid)
        return None

    record = _with_agy_runtime_status(_load_session_records(record_dir).get(pid))
    argv = _proc_argv(pid, proc_root)
    resumed_from_argv = False
    if record is not None:
        session_id = record.get("sessionId")
    else:
        session_id = _resumed_session_from_argv(argv)
        resumed_from_argv = session_id is not None
    sources = ["process"] + (["session-record"] if record else [])
    root, project_name = resolve_project(cwd) if resolve_git else (None, None)
    exe_harness = harness_of_comm(procsource.comm(pid, root=proc_root))
    if record and record.get("harness") == "agy":
        exe_harness = "agy"
    if exe_harness == "agy":
        session_log = _agy_session_log_for(session_id, record)
    else:
        session_log = _session_log_for(session_id, log_root) if session_id else None

    return Agent(
        pid=pid,
        cwd=cwd,
        project_root=root,
        project_name=project_name,
        branch=_git_branch(cwd) if resolve_git else None,
        session_id=session_id,
        session_log=session_log,
        name=record.get("name") if record else None,
        kind=_classify_kind(pid, proc_root),
        harness=exe_harness,
        sources=sources,
        binding_confirmed=(record is not None) or (resumed_from_argv and session_log is not None),
        record=record,
    )


# --------------------------------------------------------------------------- #
# the third source — the messaging registry
# --------------------------------------------------------------------------- #

#: Where the messaging system keeps its registry. The env var is the one that
#: system itself honours, so an isolated store is isolated for this reader too.
MESSAGING_DIR_ENV = "SET_AGENT_COMM_DIR"


def messaging_registry_path() -> str:
    """The bus registry, resolved exactly as the bus resolves its store — env, then
    XDG_DATA_HOME, then the default. A second machine with XDG_DATA_HOME set otherwise
    reads an empty default and silently loses every bus-only project."""
    from .channels import resolve_store_root
    return os.path.join(str(resolve_store_root()), "registry.json")


def read_messaging_projects(path: Optional[str] = None) -> List[Dict[str, Any]]:
    """The projects the messaging registry knows about — the union's third source.

    Measured 2026-08-19: **8 of 49** project roots were known ONLY here. They are
    not exotic — every one of the eight is a directory that exists on disk, with a
    seat enrolled against it. A surface that calls itself an inventory and cannot
    see a sixth of the estate is the false-absence class at the level of the whole
    screen: nothing is marked missing, the list simply stops.

    Fails **open** — an absent, unreadable or reshaped registry yields an empty
    list rather than an exception, because this is one contributor to a union and
    the other two must still answer. The cost of that choice is stated where it
    lands: an empty result and an absent registry are indistinguishable here, so
    the caller learns "the messaging registry named no project", never "there is
    no messaging registry".

    Nothing read here is logged. The registry names projects outside this
    framework, and the confidentiality boundary is persistence rather than
    naming — a count is safe to log, a path is not.
    """
    target = path or messaging_registry_path()
    try:
        with open(target, "r", encoding="utf-8", errors="replace") as fh:
            raw = json.load(fh)
    except (OSError, ValueError) as exc:
        logger.debug("fleet: messaging registry unreadable (%s)", type(exc).__name__)
        return []
    agents = raw.get("agents") if isinstance(raw, dict) else None
    if not isinstance(agents, dict):
        logger.debug("fleet: messaging registry has no agents map")
        return []
    found: Dict[str, Dict[str, Any]] = {}
    for name, record in agents.items():
        if not isinstance(record, dict):
            continue
        root = str(record.get("project") or "").rstrip("/")
        if not root:
            continue
        entry = found.setdefault(root, {"root": root, "name": str(name), "seats": []})
        entry["seats"].append(str(name))
    logger.debug("fleet: messaging registry named %d project(s)", len(found))
    return list(found.values())


def _folder_is_gone(root: str) -> bool:
    """True only when the filesystem says the folder is not there.

    Any other failure (no permission, an I/O error, a stale mount) is not an
    answer about existence, and must not take a project off the screen.
    """
    try:
        os.stat(root)
    except (FileNotFoundError, NotADirectoryError):
        return True
    except (OSError, ValueError):
        return False
    return False


def discover_projects(
    agents: Sequence[Agent],
    *,
    registered: Optional[Sequence[dict]] = None,
    messaging: Optional[Sequence[dict]] = None,
) -> List[ProjectEntry]:
    """The project list as a union of its sources, naming them per entry.

    Finding CB-3: an `archived` project is excluded by every other surface in
    this framework, so it is excluded here too — but the flag is carried rather
    than dropped, so a caller that wants them can ask.

    Entries are keyed by the RESOLVED path, not by the string a source wrote.
    Measured 2026-10-28: a project registered through a symlink
    (`~/code2/<p>` -> `/data/code2/<p>`) came out as TWO entries with one name,
    because the registry holds the symlink spelling while a running session's
    cwd — and so its git root — is the resolved one. The screen selected the
    registry entry and said "no running agent" while three were running. The
    displayed `root` stays the first source's spelling (the registry's, when it
    has one), so nothing a person registered changes under them.

    An entry ONLY the messaging registry names is left out once its folder is
    gone. That registry keeps every seat it ever saw, so each removed worktree
    and each temporary folder stayed a row for good: measured 2026-12-31, 270 of
    398 entries. A registered project whose folder is missing stays, because a
    person put it there and its absence is news; so does one a live process
    runs in.
    """
    by_root: Dict[str, ProjectEntry] = {}

    def _key(root: str) -> str:
        try:
            return os.path.realpath(root)
        except (OSError, ValueError):
            return root

    for entry in registered or ():
        root = entry.get("path") or entry.get("root")
        if not root:
            continue
        root = str(root).rstrip("/")
        by_root[_key(root)] = ProjectEntry(
            root=root,
            name=entry.get("name") or os.path.basename(root),
            sources=["registry"],
            archived=bool(entry.get("archived")),
        )

    # The messaging registry, added second so a registered project keeps the
    # registry's name and archived flag while still gaining this source. A
    # project only this source knows about is NOT archived by omission — it is a
    # project no one registered, which is a different thing and renders as one.
    for entry in messaging or ():
        root = str(entry.get("root") or "").rstrip("/")
        if not root:
            continue
        found = by_root.get(_key(root))
        if found is None:
            found = ProjectEntry(
                root=root,
                name=str(entry.get("name") or os.path.basename(root) or root),
                sources=[],
            )
            by_root[_key(root)] = found
        if "messaging" not in found.sources:
            found.sources.append("messaging")

    for agent in agents:
        root = (agent.project_root or agent.cwd).rstrip("/")
        found = by_root.get(_key(root))
        if found is None:
            found = ProjectEntry(
                root=root,
                name=agent.project_name or os.path.basename(root) or root,
                sources=[],
            )
            by_root[_key(root)] = found
        if "process" not in found.sources:
            found.sources.append("process")
        found.agent_pids.append(agent.pid)

    gone = [key for key, entry in by_root.items()
            if entry.sources == ["messaging"] and _folder_is_gone(entry.root)]
    for key in gone:
        del by_root[key]
    if gone:
        logger.debug("fleet: %d messaging-only project(s) left out, folder gone", len(gone))

    return sorted(by_root.values(), key=lambda p: p.name.lower())
