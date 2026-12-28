"""Relay an interactive agent's blocking question to a chat channel, and the answer back.

The carrier is a `PreToolUse` hook on `AskUserQuestion` (`bin/set-hook-question-relay`).
Measured on the runtime before this was built (2026-10-10/11, interactive sessions):

- the hook can ANSWER the question: `permissionDecision: "allow"` plus the original input
  with `answers` added, and no picker appears; a hook waited 700 s and still delivered;
- a hook that exits 0 with NO output RELEASES it: the normal picker appears, and the
  question is then in the transcript like any other;
- while the hook waits, the session reads as busy and the question is not in the
  transcript — so this module keeps a waiting record, or the fleet could not see it.

Three rules shape everything below, and each is a rule, not a taste:

- **Fail-open to the terminal.** Every failure releases. The relay never answers with a
  default, and a question it has released it never answers afterwards.
- **The framework never completes a configuration by guess.** The outbound, its command or
  URL, and the audience come from this machine's local config; a missing key is reported by
  name and the question is released.
- **No question text in anything this module persists or logs.** The waiting record holds
  counts and identities; the text stays in the transcript and with the outbound.
"""

from __future__ import annotations

import hashlib
import inspect
import json
import logging
import os
import re
import shlex
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from .. import local_config

logger = logging.getLogger(__name__)

TARGETS = ("command", "webhook")
DEFAULT_TIMEOUT_S = 3300          # below the hook entry's own 3600 s, so this fires first
POLL_S = 3.0
ANSWER_RETENTION_S = 7 * 24 * 3600
TOOL = "AskUserQuestion"

KEY_ENABLED = "question_relay.enabled"
KEY_TARGET = "question_relay.target"
KEY_COMMAND = "question_relay.command"
KEY_AUDIENCE = "question_relay.audience"
KEY_WEBHOOK = "question_relay.webhook_url"
KEY_DETAIL = "question_relay.webhook_detail"
KEY_TIMEOUT = "question_relay.timeout_s"
#: One-way notification of the blocking messages that are not questions (B-184): a
#: permission prompt or a waiting-for-input notice cannot be answered through the
#: channel, so it takes its own outbound — a command that posts, or the webhook.
KEY_NOTIFY_COMMAND = "question_relay.notify_command"
#: `auto_answer.KEY_ENABLED`; that module imports this one, so the name is repeated here.
KEY_AUTO = "auto_answer.enabled"

#: What the carriers do on this machine (change local-auto-mode): `relay` = blocking points go to
#: the configured outbound; `local` = the relay is off and automatic answers are on, so they are
#: decided here or left to the terminal, and nothing is sent out; `off` = nothing happens.
MODE_RELAY, MODE_LOCAL, MODE_OFF = "relay", "local", "off"
TARGET_LOCAL = "local"
#: How long the question hook may hide the picker in local mode: two decisions of 45 s (the asker's
#: conversation, then its lead's), the veto window (10 s), the lookups and the worker's start. On the relay a dead worker costs nothing, because
#: the question is on the channel; here it would hide the question for 55 minutes.
LOCAL_TIMEOUT_S = 150.0

#: What each target cannot work without. The framework supplies none of these.
REQUIRED = {
    "command": (KEY_COMMAND, KEY_AUDIENCE),
    "webhook": (KEY_WEBHOOK,),
}

Getter = Callable[..., Any]


# --------------------------------------------------------------------------- #
# configuration
# --------------------------------------------------------------------------- #

def _truthy(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("1", "true", "yes", "on")


def _text(value: Any) -> str:
    return str(value).strip() if value is not None else ""


def readiness(get: Getter = local_config.get) -> Dict[str, Any]:
    """Whether the relay is on, which outbound it uses, and what is missing.

    The hook and the fleet both call this, so the screen's "not ready" and the hook's
    release are one decision, not two copies of it.
    """
    target = _text(get(KEY_TARGET))
    missing: List[str] = []
    if target not in TARGETS:
        missing.append(KEY_TARGET)
    else:
        missing.extend(k for k in REQUIRED[target] if not _text(get(k)))
    # The notify outbound is a separate gate on purpose: a machine that relays questions
    # but has not configured notifications must not lose the questions — it gets its own
    # named gap, which readiness surfaces without touching `ready` for questions.
    notify_missing: List[str] = []
    if _truthy(get(KEY_ENABLED, default=False)) and not (_text(get(KEY_NOTIFY_COMMAND)) or _text(get(KEY_WEBHOOK))):
        notify_missing.append(KEY_NOTIFY_COMMAND)
    return {
        "enabled": _truthy(get(KEY_ENABLED, default=False)),
        "target": target or None,
        "missing": missing,
        "ready": not missing,
        "notify_missing": notify_missing,
    }


RELAY_HOOK = "set-hook-question-relay"
WAIT_HOOK = "set-hook-wait-detect"
NOTIFY_HOOK = "set-hook-notify-relay"
PERMISSION_HOOK = "set-hook-permission-relay"
CONTINUE_HOOK = "set-hook-continue-relay"
SUPERSEDE_HOOK = "set-hook-relay-supersede"
#: Every hook the relay needs in a project, in the order the unwired list names them.
ALL_HOOKS = (RELAY_HOOK, WAIT_HOOK, NOTIFY_HOOK, PERMISSION_HOOK, CONTINUE_HOOK, SUPERSEDE_HOOK)
#: A PreToolUse matcher that covers AskUserQuestion: the tool's own name, or a match-all.
_ASK_MATCHERS = (TOOL, "", "*", None)


def _runs(hook: Any, name: str) -> bool:
    """Whether one hook entry runs the relay hook `name`: by bare name, or by a path to it.

    Measured 2026-12-06: set-core wires its own hooks as `"$CLAUDE_PROJECT_DIR/bin/<hook>"`
    (B-322), and an exact-name comparison listed it as unwired while its relay worked — and
    wiring it from that list would have added a second relay hook that posts every question twice.
    """
    if not isinstance(hook, dict):
        return False
    cmd = str(hook.get("command") or "").strip()
    if not cmd:
        return False
    if cmd[0] in "\"'":
        end = cmd.find(cmd[0], 1)
        program = cmd[1:end] if end > 0 else cmd[1:]
    else:
        program = cmd.split()[0]
    return program.rsplit("/", 1)[-1] == name


def _hooks_in(settings: Any) -> set:
    """Which of the relay hooks one settings document wires (B-182)."""
    found: set = set()
    hooks = settings.get("hooks") if isinstance(settings, dict) else None
    if not isinstance(hooks, dict):
        return found
    for entry in hooks.get("PreToolUse") or []:
        if not isinstance(entry, dict) or entry.get("matcher") not in _ASK_MATCHERS:
            continue
        if any(_runs(h, RELAY_HOOK) for h in entry.get("hooks") or []):
            found.add(RELAY_HOOK)
    for entry in hooks.get("Stop") or []:
        if not isinstance(entry, dict):
            continue
        if any(_runs(h, WAIT_HOOK) for h in entry.get("hooks") or []):
            found.add(WAIT_HOOK)
    for event, name in (("Notification", NOTIFY_HOOK), ("PermissionRequest", PERMISSION_HOOK),
                        ("UserPromptSubmit", SUPERSEDE_HOOK)):
        for entry in hooks.get(event) or []:
            if not isinstance(entry, dict):
                continue
            if any(_runs(h, name) for h in entry.get("hooks") or []):
                found.add(name)
    for entry in hooks.get("Stop") or []:
        if not isinstance(entry, dict):
            continue
        # Only the ASYNC entry counts: run synchronously it would hold the idle session
        # for the whole wait, which is exactly what it must never do.
        if any(_runs(h, CONTINUE_HOOK) and h.get("asyncRewake") is True
               for h in entry.get("hooks") or []):
            found.add(CONTINUE_HOOK)
    return found


def _settings_hooks(path: Path) -> set:
    try:
        return _hooks_in(json.loads(path.read_text()))
    except FileNotFoundError:
        return set()
    except (OSError, ValueError) as exc:
        # Unreadable counts as unwired: a hook the runtime cannot parse does not run either.
        logger.warning("question relay: settings %s unreadable: %s", path, type(exc).__name__)
        return set()


def unwired_projects(projects: Optional[List[Dict[str, Any]]] = None,
                     user_settings: Optional[Path] = None) -> List[Dict[str, Any]]:
    """Registered projects whose sessions would bypass the relay — B-182.

    `readiness()` measures this machine's config; it cannot see that a project's own
    settings never wired the hook, so a question asked there stays in its terminal while
    the switch says ready. Measured 2026-11-17: 47 of 48 registered projects wired both
    hooks, the one that did not keeps a hand-authored hook chain, and its question was
    shown only in the terminal. A hook in the user-level settings covers every project.
    """
    if projects is None:
        from ..project_registry import load_projects
        projects = load_projects()
    user = _settings_hooks(user_settings or (Path.home() / ".claude" / "settings.json"))
    out: List[Dict[str, Any]] = []
    for proj in projects:
        if not isinstance(proj, dict) or proj.get("archived"):
            continue
        root = Path(str(proj.get("path") or ""))
        if not str(proj.get("path") or "") or not root.is_dir():
            continue
        found = set(user)
        found |= _settings_hooks(root / ".claude" / "settings.json")
        found |= _settings_hooks(root / ".claude" / "settings.local.json")
        missing = [h for h in ALL_HOOKS if h not in found]
        if missing:
            out.append({"project": proj.get("name") or root.name, "missing": missing})
    return out


_RELAY_ENTRY = {"matcher": TOOL, "hooks": [{"type": "command", "command": RELAY_HOOK, "timeout": 3600}]}
_WAIT_ENTRY = {"matcher": "", "hooks": [{"type": "command", "command": WAIT_HOOK, "timeout": 60}]}
_NOTIFY_ENTRY = {"matcher": "", "hooks": [{"type": "command", "command": NOTIFY_HOOK, "timeout": 30}]}
# Above the relay's own 3300 s wait, so the carrier's release always fires first.
_PERMISSION_ENTRY = {"matcher": "", "hooks": [{"type": "command", "command": PERMISSION_HOOK, "timeout": 3700}]}
_CONTINUE_ENTRY = {"matcher": "", "hooks": [{"type": "command", "command": CONTINUE_HOOK, "timeout": 3700,
                                             "asyncRewake": True}]}
_SUPERSEDE_ENTRY = {"matcher": "", "hooks": [{"type": "command", "command": SUPERSEDE_HOOK, "timeout": 5}]}


def _exclude_from_git(root: Path, rel: str) -> None:
    """Keep a machine-local file out of git without touching a tracked file.

    `.git/info/exclude` is per-clone and never committed, so the repository's own
    `.gitignore` — which belongs to its owner — stays as it was.
    """
    try:
        probe = subprocess.run(["git", "-C", str(root), "check-ignore", "-q", rel],
                               capture_output=True, timeout=10)
        if probe.returncode == 0:
            return
        gitdir = subprocess.run(["git", "-C", str(root), "rev-parse", "--git-common-dir"],
                                capture_output=True, text=True, timeout=10)
        if gitdir.returncode != 0:
            return  # not a repository: nothing can commit the file
        info = Path(gitdir.stdout.strip())
        if not info.is_absolute():
            info = root / info
        exclude = info / "info" / "exclude"
        exclude.parent.mkdir(parents=True, exist_ok=True)
        text = exclude.read_text() if exclude.exists() else ""
        if rel not in text.splitlines():
            exclude.write_text(text + ("" if text.endswith("\n") or not text else "\n") + rel + "\n")
            logger.info("question relay: %s excluded from git in %s", rel, root)
    except (OSError, subprocess.SubprocessError) as exc:
        logger.warning("question relay: could not exclude %s in %s: %s", rel, root, type(exc).__name__)


def wire_project(root: Path, user_settings: Optional[Path] = None) -> List[str]:
    """Wire whatever relay hook a project lacks into its MACHINE-LOCAL settings.

    Returns the hooks added (empty when nothing was missing). Writes only
    `.claude/settings.local.json`, merging into what is there: the project's own
    `settings.json` is its owner's, a project registered without deploy must not get
    tracked set-core files, and the relay switch itself is machine-local config. A hook
    already wired at any level is never added twice — two relay hooks would post every
    question twice.
    """
    root = Path(root)
    found = _settings_hooks(user_settings or (Path.home() / ".claude" / "settings.json"))
    found |= _settings_hooks(root / ".claude" / "settings.json")
    local = root / ".claude" / "settings.local.json"
    found |= _settings_hooks(local)
    missing = [h for h in ALL_HOOKS if h not in found]
    if not missing:
        return []
    data: Dict[str, Any] = {}
    if local.exists():
        try:
            data = json.loads(local.read_text())
        except (OSError, ValueError) as exc:
            # Never overwrite a file we cannot read: that would destroy its owner's content.
            logger.warning("question relay: %s unreadable (%s); not wired", local, type(exc).__name__)
            raise
        if not isinstance(data, dict):
            raise ValueError(f"{local} is not a JSON object")
    hooks = data.setdefault("hooks", {})
    if RELAY_HOOK in missing:
        hooks.setdefault("PreToolUse", []).append(json.loads(json.dumps(_RELAY_ENTRY)))
    if WAIT_HOOK in missing:
        hooks.setdefault("Stop", []).append(json.loads(json.dumps(_WAIT_ENTRY)))
    for name, event, entry in ((NOTIFY_HOOK, "Notification", _NOTIFY_ENTRY),
                               (PERMISSION_HOOK, "PermissionRequest", _PERMISSION_ENTRY),
                               (CONTINUE_HOOK, "Stop", _CONTINUE_ENTRY),
                               (SUPERSEDE_HOOK, "UserPromptSubmit", _SUPERSEDE_ENTRY)):
        if name in missing:
            hooks.setdefault(event, []).append(json.loads(json.dumps(entry)))
    local.parent.mkdir(parents=True, exist_ok=True)
    tmp = local.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    os.replace(tmp, local)
    _exclude_from_git(root, ".claude/settings.local.json")
    logger.info("question relay: wired %s into %s", ", ".join(missing), local)
    return missing


def mode(get: Getter = local_config.get) -> str:
    """The one decision every carrier acts on. An incomplete relay is not a relay."""
    state = readiness(get)
    if state["enabled"] and state["ready"]:
        return MODE_RELAY
    return MODE_LOCAL if _truthy(get(KEY_AUTO, default=False)) else MODE_OFF


def still_on(target: Any, get: Getter = local_config.get) -> bool:
    """Whether a blocking point handed over to `target` may go on waiting.

    One that went to the channel ends with the relay, also while automatic answers stay on: its
    answer can no longer arrive. A local one ends when both switches are off.
    """
    if target == TARGET_LOCAL:
        return mode(get) != MODE_OFF
    return bool(readiness(get)["enabled"])


def local_command() -> str:
    """The built-in decider: local mode never runs a configured outbound."""
    return shlex.quote(str(Path(__file__).resolve().parents[3] / "bin" / "set-auto-answer"))


def set_enabled(enabled: bool, get: Getter = local_config.get) -> Dict[str, Any]:
    """Turn the relay on or off. Turning it on is refused while the configuration is incomplete."""
    state = readiness(get)
    if enabled and not state["ready"]:
        raise ValueError("not ready: missing " + ", ".join(state["missing"]))
    local_config.set_value(KEY_ENABLED, bool(enabled))
    return readiness(get)


def timeout_s(get: Getter = local_config.get) -> float:
    try:
        value = float(get(KEY_TIMEOUT, default=DEFAULT_TIMEOUT_S))
    except (TypeError, ValueError):
        logger.warning("question relay: %s is not a number; using %s", KEY_TIMEOUT, DEFAULT_TIMEOUT_S)
        return float(DEFAULT_TIMEOUT_S)
    return max(1.0, min(value, float(DEFAULT_TIMEOUT_S)))


# --------------------------------------------------------------------------- #
# state directory
# --------------------------------------------------------------------------- #

def state_dir() -> Path:
    override = os.environ.get("SET_QUESTION_RELAY_DIR")
    if override:
        return Path(override)
    return Path.home() / ".local" / "share" / "set-core" / "question-relay"


def _safe_id(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9-]", "", value or "")


def waiting_path(session_id: str, base: Optional[Path] = None) -> Path:
    return (base or state_dir()) / "waiting" / f"{_safe_id(session_id)}.json"


def release_path(session_id: str, base: Optional[Path] = None) -> Path:
    return (base or state_dir()) / "waiting" / f"{_safe_id(session_id)}.release"


def _write_json(path: Path, data: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _write_json_private(path: Path, data: Dict[str, Any]) -> None:
    """Like `_write_json`, but the file is created with mode 0600 (it holds command text)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    # A name of its own per write (created 0600, exclusively): two writers of one target —
    # a double click on the panel — must not truncate each other's temp file.
    fd, name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    tmp = Path(name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            fd = -1
            handle.write(json.dumps(data, indent=1) + "\n")
        os.replace(tmp, path)
    except BaseException:
        # A write that failed must not leave its temp file: it holds command text.
        try:
            tmp.unlink()
        except OSError:
            pass
        raise
    finally:
        if fd >= 0:
            os.close(fd)


#: What a live relay carrier's command line contains. A carrier missing here has its record
#: read as orphaned and removed — which the bridge takes as a release and closes the post
#: mid-wait. B-192: a list of carrier NAMES is a copy held by a different, long-lived
#: process (set-web), so a reader started before a new carrier shipped deleted every one of
#: its records. The shared `set-hook-` prefix covers any carrier, present or future; the
#: check only guards against a reused pid, which a `set-hook-` process almost never is.
#: `relay-backfill` is the carrier of a question pulled in at switch-on (fleet-relay-backfill),
#: which runs as `set-relay-backfill --carry`, or as the module when the script is missing.
_CARRIER_MARKS = (b"set-hook-", b"question-relay", b"question_relay", b"relay-backfill", b"relay_backfill")


def _hook_alive(pid: Any) -> bool:
    """Whether the hook process that wrote a record still runs.

    B-159: the hook clears its record in a `finally:`, which a killed process never reaches
    (the session interrupted or closed), so a record can outlive its wait. A record without
    a pid predates the fix and is trusted as before.
    """
    if not isinstance(pid, int) or pid <= 0:
        return True
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    try:
        cmdline = Path(f"/proc/{pid}/cmdline").read_bytes()
    except OSError:
        return True          # no /proc (macOS): the pid alone answers
    return any(name in cmdline for name in _CARRIER_MARKS)


def list_waiting(base: Optional[Path] = None, *, prune: bool = True) -> List[Dict[str, Any]]:
    """Every question waiting on a two-way outbound. A broken record is skipped and logged;
    a record whose hook process is gone is removed (B-159) — or, with `prune=False`, left in
    place and not listed."""
    folder = (base or state_dir()) / "waiting"
    out: List[Dict[str, Any]] = []
    if not folder.is_dir():
        return out
    for path in sorted(folder.glob("*.json")):
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            logger.warning("question relay: waiting record %s unreadable: %s", path.name, type(exc).__name__)
            continue
        if isinstance(record, dict) and not _hook_alive(record.get("pid")):
            if not prune:
                continue
            logger.warning("question relay: waiting record %s has no live hook (pid %s); removed",
                           path.name, record.get("pid"))
            # No ended record here (W2): `_hook_alive` misjudging a live carrier must not
            # turn a wrongly dropped record into an at-once deletion of a live post.
            _clear_waiting(str(record.get("session_id", path.stem)), base or state_dir(),
                           record_end=False)
            continue
        if isinstance(record, dict):
            record["release_requested"] = release_path(record.get("session_id", ""), base).exists()
            out.append(record)
    return out


def request_release(session_id: str, base: Optional[Path] = None) -> bool:
    """Ask the waiting hook of this session to hand its question back to the terminal."""
    if not waiting_path(session_id, base).exists():
        return False
    path = release_path(session_id, base)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(str(time.time()), encoding="utf-8")
    logger.info("question relay: release requested for session %s", _safe_id(session_id)[:8])
    return True


SESSION_RECORDS = Path.home() / ".claude" / "sessions"


def release_on_terminal_enter(agent_pid: int, base: Optional[Path] = None,
                              records: Path = SESSION_RECORDS) -> Optional[str]:
    """The operator pressed Enter in the asking agent's terminal: hand its held question back.

    B-214, measured 2026-11-24: a relayed AskUserQuestion holds the turn inside the hook, so
    a message typed in the terminal only QUEUES behind it ("Queued · ctrl+x ctrl+s") and the
    agent sat for 16 min until the fleet's "answer here instead". A person typing into that
    terminal is at the machine, which is the same fact that button states. A continuation is
    left alone — there the turn has ended and the typed prompt already supersedes it.
    Returns the released session id, or None.
    """
    data = None
    candidates = [records / f"{int(agent_pid)}.json"]
    if records == SESSION_RECORDS:
        from . import discovery
        candidates.append(discovery.agy_session_record_dir() / f"{int(agent_pid)}.json")
    for path in candidates:
        try:
            parsed = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            continue
        if isinstance(parsed, dict) and parsed.get("sessionId"):
            data = parsed
            break
    if data is None:
        return None
    session_id = str(data.get("sessionId") or "") if isinstance(data, dict) else ""
    if not session_id:
        return None
    record = waiting_record(session_id, base)
    if not record or record.get("release_requested") or record.get("kind") == "continuation":
        return None
    if release_path(session_id, base).exists():
        return None
    if request_release(session_id, base):
        logger.info("question relay [%s]: Enter typed in its terminal; question handed back there",
                    _safe_id(session_id)[:8])
        return session_id
    return None


#: How long an ended-call record is kept (relay-discord-forum-delete): the bridge reads it
#: to skip the two-minute grace, so a day covers any poll gap while bounded.
ENDED_RETENTION_S = 24 * 3600
#: The prune pass runs at most this often (review N1): the hook's exit path calls
#: `record_ended` on every ended wait, and it must not glob and parse the whole folder
#: each time. A marker file's mtime decides — real time, never the injectable clock.
ENDED_PRUNE_S = 3600.0
_PRUNE_MARKER = ".prune"


def ended_path(call_id: str, base: Optional[Path] = None) -> Path:
    return (base or state_dir()) / "ended" / f"{_safe_id(call_id)}.json"


def _prune_ended(folder: Path, now: float, real: float) -> None:
    """Drop ended records older than a day — by the time each record carries, or, when a
    file is unreadable or carries no time, by the file's own mtime against real time (a
    file's mtime is a real-world fact; the caller's `now` may be an injected clock)."""
    for old in folder.glob("*.json"):
        try:
            data = json.loads(old.read_text(encoding="utf-8"))
        except Exception:  # NOTE-2: OverflowError (a 400-digit integer), RecursionError
            logger.warning("question relay: ended record %s unreadable (%s); pruned by its mtime",
                           old.name[:-5] if old.name.endswith(".json") else old.name, "malformed")
            data = None
        ended = data.get("ended") if isinstance(data, dict) else None
        try:
            stale = now - float(ended) > ENDED_RETENTION_S
        except (TypeError, ValueError, OverflowError):
            try:
                stale = real - old.stat().st_mtime > ENDED_RETENTION_S
            except OSError:
                continue
        if stale:
            try:
                old.unlink()
            except OSError:
                pass


def _prune_remember(folder: Path, real: float) -> None:
    """Drop kept-rule sidecars a day old: the leftovers of a hook that was killed before it
    could clean up, its temp file (`<id>.json.tmp`) included. A younger file is never
    touched; never raises."""
    try:
        for old in folder.glob("*.json*"):
            try:
                if real - old.stat().st_mtime > ENDED_RETENTION_S:
                    old.unlink()
            except OSError:
                continue
    except Exception as exc:  # never raises over bookkeeping
        logger.warning("question relay: could not prune kept rules (%s)", type(exc).__name__)


def record_ended(call_id: str, base: Optional[Path] = None,
                 wall: Callable[[], float] = time.time) -> None:
    """Record that a call's wait ended — the id and the time ONLY, never any text.

    The Discord bridge reads this to close a post without the two-minute grace, which
    exists only for a post whose waiting record is not written yet; a call recorded here
    is past that (relay-discord-forum-delete). Prunes records older than a day, at most
    once an hour (a marker file's mtime decides, so the hook's exit path stays cheap).
    Never raises: a hook must not fail over its bookkeeping.
    """
    cid = _safe_id(str(call_id or ""))
    if not cid:
        return
    base = base or state_dir()
    try:
        folder = base / "ended"
        folder.mkdir(parents=True, exist_ok=True)
        now = wall()
        _write_json(ended_path(cid, base), {"id": cid, "ended": now})
        real = time.time()
        marker = folder / _PRUNE_MARKER
        try:
            age = real - marker.stat().st_mtime
            # NOTE-2: a marker whose mtime is in the future (a clock step, a copied tree)
            # is stale, not fresh — otherwise pruning waits until the clock catches up.
            due = age >= ENDED_PRUNE_S or age < 0
        except OSError:
            due = True                      # no marker yet: the pass is due
        if due:
            _prune_ended(folder, now, real)
            _prune_remember(base / "remember", real)
            try:
                marker.touch()
            except OSError:
                pass
    except Exception as exc:  # NOTE-2: never raises, whatever a file in the folder holds
        logger.warning("question relay: could not record an ended call (%s)", type(exc).__name__)


def forget_ended(call_id: str, base: Optional[Path] = None) -> None:
    """Drop a call's ended record: a call whose waiting record is about to be (re)written
    is not ended, and a stale record under a reused id would close its NEW post without
    the grace (review C1). Best effort, never raises."""
    try:
        ended_path(str(call_id or ""), base).unlink(missing_ok=True)
    except Exception as exc:  # NOTE-2: never raises
        logger.warning("question relay: could not drop an ended record (%s)", type(exc).__name__)


def _clear_waiting(session_id: str, base: Path, record_end: bool = True) -> None:
    # The ended record is written BEFORE the waiting record goes, so a reader never sees a
    # call as gone-and-not-ended: the bridge closes a post whose call is recorded as ended
    # without the grace (relay-discord-forum-delete). `record_end=False` is for the orphan
    # removal in `list_waiting` — a judgement that a hook died is NOT knowledge that the
    # wait ended, and it must not shorten a live post's end (review W2).
    try:
        record = json.loads(waiting_path(session_id, base).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        record = None
    if record_end and isinstance(record, dict) and record.get("id"):
        record_ended(str(record["id"]), base)
    # relay-permission-remember: the kept suggested rules live exactly as long as the waiting
    # record — every path that removes the record removes them with it (answered, handed
    # back, timeout, replaced, orphaned). The id is taken from the record being removed, so
    # a successor's sidecar is never touched.
    if isinstance(record, dict) and record.get("id"):
        try:
            remember_path(str(record["id"]), base).unlink(missing_ok=True)
        except OSError as exc:
            logger.warning("question relay: could not remove the kept rules of %s: %s",
                           _safe_id(str(record["id"])), type(exc).__name__)
    for path in (waiting_path(session_id, base), release_path(session_id, base)):
        try:
            path.unlink()
        except FileNotFoundError:
            pass
        except OSError as exc:
            logger.warning("question relay: could not remove %s: %s", path.name, type(exc).__name__)


def clear_waiting_for(session_id: str, cid: str, base: Path) -> None:
    """Clear the session's waiting record before writing one for `cid` (a hand-over).

    WARNING-1: when the record still on disk is for the SAME call id, it must not be
    recorded as ended on the way. Between the waiting record's removal and its rewrite
    the ended record is the only fact on disk, and it is never older than the post the
    outbound is creating now — a poll in that window would delete the live post at once.
    A record for ANOTHER call of the session is still ended (W1: that wait is over)."""
    try:
        current = json.loads(waiting_path(session_id, base).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        current = None
    _clear_waiting(session_id, base, record_end=not (isinstance(current, dict) and current.get("id") == cid))


#: How long a channel answer is kept for an identical re-ask from the same session
#: after a parallel PreToolUse hook denied the first call (B-287).
REASK_CACHE_TTL_S = 600.0


def _reask_key(tool_input: Dict[str, Any]) -> str:
    """Stable hash of the question texts, headers, option labels/descriptions, and multiSelect flags."""
    canon = [
        {
            "header": str(q.get("header") or ""),
            "question": str(q.get("question") or ""),
            "multiSelect": bool(q.get("multiSelect")),
            "options": [
                {
                    "label": str(o.get("label") or ""),
                    "description": str(o.get("description") or ""),
                }
                for o in (q.get("options") or [])
                if isinstance(o, dict)
            ],
        }
        for q in questions_of(tool_input)
    ]
    blob = json.dumps(canon, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()[:24]


def _recent_path(session_id: str, q_key: str, base: Path) -> Path:
    return base / "recent" / f"{_safe_id(session_id)}__{q_key}.json"


def _save_recent_answer(session_id: str, q_key: str, tool_use_id: str,
                        texts: List[str], sources: List[Optional[str]],
                        base: Path, now: float) -> None:
    if not session_id or not tool_use_id:
        return
    try:
        _write_json_private(_recent_path(session_id, q_key, base), {
            "session_id": session_id,
            "q_key": q_key,
            "tool_use_id": tool_use_id,
            "texts": list(texts),
            "sources": list(sources),
            "answered_at": float(now),
        })
    except OSError as exc:
        logger.debug("question relay: could not cache recent answer: %s", type(exc).__name__)


def _tool_result_text(block: Dict[str, Any]) -> str:
    content = block.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(
            str(part.get("text") or "")
            for part in content
            if isinstance(part, dict) and part.get("type") == "text"
        )
    return ""


def _previous_call_denied_by_hook(transcript_path: Any, prev_tool_use_id: str) -> bool:
    """True only when the transcript positively proves `prev_tool_use_id` received an error
    tool_result from a PreToolUse hook (B-287).

    Fail direction: missing/unreadable transcript, evicted tail, non-error result, or a
    non-hook error all return False so the question is handed over normally instead of
    replaying a stale approval.
    """
    if not transcript_path or not prev_tool_use_id:
        return False
    for entry in transcript_entries(transcript_path):
        for block in _blocks(entry, "tool_result"):
            if str(block.get("tool_use_id") or "") != prev_tool_use_id:
                continue
            if not bool(block.get("is_error")):
                return False
            text = _tool_result_text(block).lstrip().lower()
            return text.startswith("pretooluse:askuserquestion hook")
    return False


def _take_recent_answer(session_id: str, q_key: str, transcript_path: Any,
                        base: Path, now: float) -> Optional[Tuple[List[str], List[Optional[str]]]]:
    """Consume a recent channel answer for an identical re-ask from `session_id` (B-287).

    Replays ONLY when the transcript positively proves the earlier call was denied by a
    PreToolUse hook, and consumes the cache file atomically (`unlink()` without
    `missing_ok`) so at most one concurrent caller can win and a failed delete never
    replays twice.
    """
    if not session_id:
        return None
    path = _recent_path(session_id, q_key, base)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        try:
            path.unlink()
        except OSError:
            pass
        return None
    answered_at = data.get("answered_at")
    if not isinstance(answered_at, (int, float)) or now - float(answered_at) > REASK_CACHE_TTL_S:
        try:
            path.unlink()
        except OSError:
            pass
        return None
    texts = data.get("texts")
    sources = data.get("sources")
    prev_tool_use_id = str(data.get("tool_use_id") or "")
    if not prev_tool_use_id or not isinstance(texts, list) or not all(isinstance(t, str) for t in texts):
        try:
            path.unlink()
        except OSError:
            pass
        return None
    if not isinstance(sources, list) or len(sources) != len(texts):
        sources = [None] * len(texts)
    if not _previous_call_denied_by_hook(transcript_path, prev_tool_use_id):
        return None
    try:
        path.unlink()
    except OSError as exc:
        logger.warning("question relay: could not consume recent answer (%s); not replaying",
                       type(exc).__name__)
        return None
    return texts, [s if isinstance(s, str) else None for s in sources]


def prune_answers(base: Path, now: float) -> int:
    """Answers that arrived for released questions are never read; drop them after a week."""
    folder = base / "answers"
    removed = 0
    if folder.is_dir():
        for path in folder.glob("*.json"):
            try:
                if now - path.stat().st_mtime > ANSWER_RETENTION_S:
                    path.unlink()
                    removed += 1
            except OSError:
                continue
    recent = base / "recent"
    if recent.is_dir():
        for path in recent.glob("*.json"):
            try:
                if now - path.stat().st_mtime > REASK_CACHE_TTL_S:
                    path.unlink()
                    removed += 1
            except OSError:
                continue
    if removed:
        logger.info("question relay: pruned %d stale answer file(s)", removed)
    return removed


# --------------------------------------------------------------------------- #
# the envelope and the answer
# --------------------------------------------------------------------------- #

def call_id(session_id: str, tool_use_id: str) -> str:
    """One id per tool call: `relay-<session 8>-<hash 8>`. Safe in a file name and a chat post."""
    digest = hashlib.sha256(f"{session_id}:{tool_use_id}".encode()).hexdigest()[:8]
    return f"relay-{_safe_id(session_id)[:8]}-{digest}"


def questions_of(tool_input: Dict[str, Any]) -> List[Dict[str, Any]]:
    qs = tool_input.get("questions") if isinstance(tool_input, dict) else None
    return [q for q in qs if isinstance(q, dict)] if isinstance(qs, list) else []


def build_envelope(tool_input: Dict[str, Any], cid: str, audience: str, source: str,
                   answer_dir: Path) -> Dict[str, Any]:
    """The question list in the shape the existing chat bridge speaks (field names verbatim)."""
    entries = []
    for i, q in enumerate(questions_of(tool_input), start=1):
        options = [str(o.get("label", "")) for o in q.get("options", []) if isinstance(o, dict)]
        entries.append({
            "id": cid,
            "key": f"Q{i}",
            "question": str(q.get("question", "")),
            "optionsList": [o for o in options if o],
            "multi": bool(q.get("multiSelect", False)),
            "audience": audience,
            "source": source,
            "valasz_tar": str(answer_dir),
        })
    return {"questions": entries}


def answer_file(answer_dir: Path, cid: str, key: str) -> Path:
    # The bridge names the file from `<id>#<key>` with `#` → `__`; the id is already safe.
    return answer_dir / f"{cid}__{key}.json"


def answer_by(answer_dir: Path, cid: str, key: str) -> Optional[str]:
    """Who wrote an answer file, when it says so (`"auto-answer"`); None for the operator's."""
    try:
        data = json.loads(answer_file(answer_dir, cid, key).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    by = data.get("by") if isinstance(data, dict) else None
    return by if isinstance(by, str) and by.strip() else None


#: The mark `deliver_answers` writes beside a `remember` it wrote. The hook honours a
#: `remember` only from a file that carries exactly this, so no other writer of an answer
#: file (the chat bridge, the automatic writers) can reach the rule path.
REMEMBER_VIA = "fleet-api"


def read_answer(answer_dir: Path, cid: str, key: str) -> Optional[Dict[str, Any]]:
    """One parse of an answer file: `{"text", "by", "via", "rules"}`, or None without usable text.

    `rules` is the `remember.rules` list, and only when the SAME file carries
    `via == REMEMBER_VIA` and names no writer (`by`); otherwise None. Loose on purpose: the
    hook re-checks every entry with `check_rules` before acting on it.
    """
    path = answer_file(answer_dir, cid, key)
    try:
        if not path.exists():
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        logger.warning("question relay: answer %s unreadable: %s", path.name, type(exc).__name__)
        return None
    if not isinstance(data, dict):
        return None
    value = data.get("valasz")
    if not isinstance(value, str) or not value.strip():
        return None
    by = data.get("by")
    by = by if isinstance(by, str) and by.strip() else None
    via = data.get("via")
    via = via if isinstance(via, str) else None
    remember = data.get("remember")
    rules = remember.get("rules") if isinstance(remember, dict) else None
    if not (isinstance(rules, list) and via == REMEMBER_VIA and by is None):
        rules = None
    return {"text": value.strip(), "by": by, "via": via, "rules": rules}


# ── the kept permission rules (relay-permission-remember) ──────────────────────────────
#
# A relayed permission prompt keeps Claude Code's own suggested allow rule while it waits,
# so the panel can offer "Allow + remember": the operator allows the call and the rule is
# stored in the project's local settings by the runtime itself. The rules are command text,
# so they live in a sidecar of the waiting record — never in the record, which stays free of
# command text on purpose.

#: At most this many kept rules, and this many accepted by one answer.
RULES_MAX = 8
#: A rule's tool name must match this, and its specifier must stay within this many characters.
RULE_TOOL_RE = re.compile(r"[A-Za-z0-9_-]{1,200}\Z")
RULE_SPEC_MAX = 2000
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")
#: A sidecar bigger than this is not read (8 rules of 2000 characters fit with room to spare).
REMEMBER_FILE_MAX = 256 * 1024


def remember_path(call_id: str, base: Optional[Path] = None) -> Path:
    return (base or state_dir()) / "remember" / f"{_safe_id(call_id)}.json"


def write_remember(call_id: str, tool: str, rules: List[Dict[str, str]],
                   base: Optional[Path] = None, derived: bool = False) -> None:
    """Keep a permission prompt's rules beside its waiting record.

    Written for every permission prompt, kept rules or not: the route that checks an
    operator-sent rule needs the prompt's own tool name, and the record must not carry it
    (it names a tool, the sidecar is the per-call folder's business). Removed with the
    waiting record, on every path. Never raises over bookkeeping.

    `derived` marks rules that `derive_rules` worked out because Claude Code suggested none;
    they are only a prefill and get no privilege a suggestion has.
    """
    try:
        data: Dict[str, Any] = {"tool": str(tool or ""), "rules": rules}
        if derived:
            data["derived"] = True
        _write_json_private(remember_path(call_id, base), data)
    except OSError as exc:
        logger.warning("question relay [%s]: could not keep the suggested rules (%s)",
                       _safe_id(call_id)[-12:], type(exc).__name__)


def read_remember(call_id: str, base: Optional[Path] = None) -> Optional[Dict[str, Any]]:
    """The sidecar of a waiting permission prompt, sanitised; None when there is none.

    Returns `{"tool": str, "rules": [...]}`: the tool a string, the rules only the dicts
    holding a string `toolName` and a string `ruleContent`, at most `RULES_MAX`. The file is
    the hook's own, but anything else in that folder must not be able to break a reader.
    Never raises (a directory, a list, a huge or non-JSON file all read as None).
    """
    try:
        path = remember_path(call_id, base)
        if path.stat().st_size > REMEMBER_FILE_MAX:
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # OSError, ValueError, RecursionError, a directory
        return None
    if not isinstance(data, dict):
        return None
    tool = data.get("tool")
    raw = data.get("rules")
    rules: List[Dict[str, str]] = []
    if isinstance(raw, list):
        for r in raw:
            if (isinstance(r, dict) and isinstance(r.get("toolName"), str)
                    and isinstance(r.get("ruleContent"), str)):
                rules.append({"toolName": r["toolName"], "ruleContent": r["ruleContent"]})
                if len(rules) >= RULES_MAX:
                    break
    return {"tool": tool if isinstance(tool, str) else "", "rules": rules,
            "derived": data.get("derived") is True}


#: Programs a derived rule never covers: navigation and read-only filters need no rule.
_DERIVE_SKIP = frozenset("cd pwd echo true tail head wc sort uniq cut tr cat grep".split())
#: Wrappers, interpreters and destructive programs: a prefix rule would allow anything, so a
#: prompt holding one gets no derived rule at all. Shell keywords are in for the same reason.
_DERIVE_REFUSE = frozenset((
    "sudo su doas env xargs parallel bash sh zsh dash ksh fish eval exec nohup setsid timeout time nice ionice "
    "stdbuf flock watch script strace chroot busybox tmux screen at crontab "
    "python python3 node deno bun perl ruby php lua awk gawk find npx uvx ssh docker kubectl "
    "rm rmdir dd shred mkfs truncate "
    "if for while until case select function ! { } [[ source . command builtin").split())
#: Subcommands that run whatever follows them: `uv run`, `pnpm exec`, `yarn dlx`.
_DERIVE_WRAPPER_SUBS = frozenset("exec dlx run".split())
_SCRIPT_RUNNERS = frozenset("npm pnpm yarn".split())
#: Programs whose bare name covers every subcommand, push and delete ones included.
_DERIVE_NEEDS_SUBCOMMAND = frozenset("git gh npm pnpm yarn cargo uv pip make".split())
_SUBCOMMAND_RE = re.compile(r"[a-z0-9][a-z0-9_.-]*\Z")
_ASSIGN_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=")
_REDIR_DUP_RE = re.compile(r"(?:\d*|&)(?:>>?|<)(?:&\d+|-)\Z")
_REDIR_BARE_RE = re.compile(r"(?:\d*|&)(?:>>?|<)\Z")
_REDIR_ATTACHED_RE = re.compile(r"(?:\d*|&)(?:>>?|<).+\Z")
DERIVE_MAX_RULES = 4
_DERIVE_COMMAND_MAX = 5000
_DERIVE_BAD = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]|`|\$\(|<<|<\(|>\(")
_HOST_RE = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?\Z")


def _split_shell(command: str) -> Optional[List[List[tuple]]]:
    """Simple commands of a shell line as lists of `(text, quoted)` words; None when unsure.

    Quote-aware, on `;`, `&&`, `||`, `|`, a background `&` and newlines. A grouping bracket
    or brace, an unbalanced quote, or a trailing backslash is None.
    """
    segments: List[List[tuple]] = []
    words: List[tuple] = []
    cur: List[str] = []
    quoted = False
    has = False

    def end_word() -> None:
        nonlocal cur, quoted, has
        if has:
            words.append(("".join(cur), quoted))
        cur, quoted, has = [], False, False

    def end_segment() -> None:
        nonlocal words
        end_word()
        if words:
            segments.append(words)
        words = []

    n = len(command)
    i = 0
    while i < n:
        c = command[i]
        if c in " \t":
            end_word()
        elif c in "\n;|":
            end_segment()
        elif c == "&":
            nxt = command[i + 1] if i + 1 < n else ""
            if nxt == "&":
                end_segment()
                i += 1
            elif (cur and cur[-1] in "<>") or nxt == ">":
                cur.append(c)
                has = True
            else:
                end_segment()
        elif c in "(){}":
            return None
        elif c == "#" and not has:
            return None  # a comment: what follows it never runs, so it must not earn a rule
        elif c == "\\":
            if i + 1 >= n:
                return None
            cur.append(command[i + 1])
            quoted = has = True
            i += 1
        elif c == "'":
            j = command.find("'", i + 1)
            if j < 0:
                return None
            cur.append(command[i + 1:j])
            quoted = has = True
            i = j
        elif c == '"':
            j = i + 1
            buf: List[str] = []
            while True:
                if j >= n:
                    return None
                d = command[j]
                if d == "\\" and j + 1 < n:
                    buf.append(command[j + 1])
                    j += 2
                    continue
                if d == '"':
                    break
                buf.append(d)
                j += 1
            cur.append("".join(buf))
            quoted = has = True
            i = j
        else:
            cur.append(c)
            has = True
        i += 1
    end_segment()
    return segments


def _strip_words(words: List[tuple]) -> List[tuple]:
    """Leading `VAR=value` words and every unquoted redirection (with its target) removed."""
    out: List[tuple] = []
    skip_next = False
    for text, q in words:
        if skip_next:
            skip_next = False
            continue
        if not q and not out and _ASSIGN_RE.match(text):
            continue
        if not q:
            if _REDIR_DUP_RE.match(text):
                continue
            if _REDIR_BARE_RE.match(text):
                skip_next = True
                continue
            if _REDIR_ATTACHED_RE.match(text):
                continue
        out.append((text, q))
    return out


def _derive_bash(command: Any) -> List[str]:
    if not isinstance(command, str) or not command.strip() or len(command) > _DERIVE_COMMAND_MAX:
        return []
    if _DERIVE_BAD.search(command):
        return []
    segments = _split_shell(command)
    if segments is None:
        return []
    specs: List[str] = []
    for words in segments:
        words = _strip_words(words)
        if not words:
            continue
        program, pq = words[0]
        if pq or not program or any(ch in program for ch in "$*?~"):
            return []
        base = program.rsplit("/", 1)[-1]
        if program in _DERIVE_SKIP:
            continue
        if base in _DERIVE_REFUSE or re.match(r"(python|pip)[0-9.]*\Z", base) and base not in ("pip", "pip3"):
            return []
        second = words[1] if len(words) > 1 else None
        sub = second[0] if second and not second[1] and _SUBCOMMAND_RE.match(second[0]) else None
        if base == "git" and any(t == "push" for t, _ in words[1:]):
            return []
        if sub is None and base in _DERIVE_NEEDS_SUBCOMMAND:
            return []
        if sub in _DERIVE_WRAPPER_SUBS:
            # `npm run <script>` names a script of the project; every other "run" runs anything.
            third = words[2] if len(words) > 2 else None
            if (base in _SCRIPT_RUNNERS and sub == "run" and third and not third[1]
                    and _SUBCOMMAND_RE.match(third[0])):
                sub = f"run {third[0]}"
            else:
                return []
        spec = f"{program} {sub}:*" if sub else f"{program}:*"
        if spec not in specs:
            specs.append(spec)
    return specs


def derive_rules(tool: Any, tool_input: Any) -> List[Dict[str, str]]:
    """Rules worked out from a call when Claude Code suggested none (relay-permission-remember).

    Used ONLY for a prompt with no suggestion, as the panel's prefill. The fail direction
    is the whole design: a derived rule never covers more than the operator can read in the
    call, and when in doubt it derives NOTHING. Bash: the simple commands of the line, each
    as `program subcommand:*` (or `program:*`), navigation and read-only filters skipped;
    a backtick, `$(`, a here-document, an unbalanced quote, a wrapper or interpreter, `rm`
    or a `git push` anywhere empties the whole list. WebFetch: the URL's host. Any other
    tool: nothing. At most `DERIVE_MAX_RULES`, deduplicated, each within the shape limits.
    Never raises.
    """
    try:
        if not isinstance(tool, str) or not isinstance(tool_input, dict):
            return []
        specs: List[str] = []
        name = ""
        if tool == "Bash":
            name = "Bash"
            specs = _derive_bash(tool_input.get("command"))
        elif tool == "WebFetch":
            name = "WebFetch"
            url = tool_input.get("url")
            if isinstance(url, str) and len(url) <= 2000:
                from urllib.parse import urlparse
                parsed = urlparse(url.strip())
                host = parsed.hostname
                if parsed.scheme in ("http", "https") and host and _HOST_RE.match(host):
                    specs = [f"domain:{host}"]
        out: List[Dict[str, str]] = []
        for spec in specs:
            if (not RULE_TOOL_RE.match(name) or len(spec) > RULE_SPEC_MAX or _CONTROL_RE.search(spec)
                    or not spec.strip("*: ")):
                continue
            rule = {"toolName": name, "ruleContent": spec}
            if rule not in out:
                out.append(rule)
            if len(out) >= DERIVE_MAX_RULES:
                break
        return out
    except Exception:
        return []


def kept_rules(hook_input: Any) -> List[Dict[str, str]]:
    """The allow rules Claude Code itself suggested for a permission prompt.

    From `permission_suggestions`, the `addRules` entries with behavior `allow` only, as
    `{"toolName", "ruleContent"}` pairs: at most `RULES_MAX` in all, a rule whose tool name
    or specifier is not a string dropped, a specifier over `RULE_SPEC_MAX` characters
    dropped. An absent `ruleContent` key counts as an empty specifier (a rule that names a
    tool and nothing else); a key that is PRESENT but not a string is dropped — the runtime
    wrote something it does not stand behind. Anything malformed keeps nothing and never
    raises: a broken suggestion must not break the relay.
    """
    suggestions = hook_input.get("permission_suggestions") if isinstance(hook_input, dict) else None
    if not isinstance(suggestions, list):
        return []
    out: List[Dict[str, str]] = []
    for entry in suggestions:
        if not isinstance(entry, dict) or entry.get("type") != "addRules" or entry.get("behavior") != "allow":
            continue  # entries of any other kind (a mode change, a directory grant) are not kept
        rules = entry.get("rules")
        if not isinstance(rules, list):
            continue
        for rule in rules:
            if len(out) >= RULES_MAX:
                break
            if not isinstance(rule, dict):
                continue
            name = rule.get("toolName")
            if not isinstance(name, str):
                continue
            if "ruleContent" in rule:
                content = rule["ruleContent"]
                if not isinstance(content, str):
                    continue
            else:
                content = ""
            if len(content) > RULE_SPEC_MAX:
                continue
            out.append({"toolName": name, "ruleContent": content})
    return out


def check_rules(rules: Any, tool: str, kept: Any) -> Optional[str]:
    """Whether an answer's rules may be sent to the runtime; None when every one passes.

    The one check the route and the hook share, returning a fixed reason word the panel can
    show: `rule-count` (not 1..8 rules), `rule-shape` (a rule that is not two strings, a
    tool name outside `[A-Za-z0-9_-]{1,200}`, a specifier over 2000 characters, a control character in an edited specifier), `rule-tool`
    (a rule naming a tool other than the prompt's), `rule-too-broad` (a rule, for any tool, whose
    specifier is empty or made only of `*`, `:` and spaces). A rule equal to a kept rule
    character for character is what the terminal's own dialog would have stored, so it
    passes the tool and breadth checks — the shape check still applies to it.
    """
    if not isinstance(rules, list) or not (1 <= len(rules) <= RULES_MAX):
        return "rule-count"
    kept_pairs = set()
    if isinstance(kept, list):
        for r in kept:
            if (isinstance(r, dict) and isinstance(r.get("toolName"), str)
                    and isinstance(r.get("ruleContent"), str)):
                kept_pairs.add((r["toolName"], r["ruleContent"]))
    for rule in rules:
        if not isinstance(rule, dict):
            return "rule-shape"
        name = rule.get("toolName")
        if not isinstance(name, str) or not RULE_TOOL_RE.match(name):
            return "rule-shape"
        content = rule["ruleContent"] if "ruleContent" in rule else ""
        if not isinstance(content, str) or len(content) > RULE_SPEC_MAX:
            return "rule-shape"
        if (name, content) in kept_pairs:
            continue  # as the terminal's own dialog would have stored it, line breaks included
        if _CONTROL_RE.search(content):
            return "rule-shape"
        if isinstance(tool, str) and tool and name != tool:
            return "rule-tool"
        if not content.strip("*: "):
            return "rule-too-broad"
    return None


def collect_answers(answer_dir: Path, cid: str, count: int) -> List[Optional[str]]:
    """Each question's answer text, or None where it has not arrived (or is unreadable/empty)."""
    out: List[Optional[str]] = []
    for i in range(1, count + 1):
        path = answer_file(answer_dir, cid, f"Q{i}")
        text: Optional[str] = None
        if path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                value = data.get("valasz") if isinstance(data, dict) else None
                if isinstance(value, str) and value.strip():
                    text = value.strip()
            except (OSError, ValueError) as exc:
                logger.warning("question relay: answer %s unreadable: %s", path.name, type(exc).__name__)
        out.append(text)
    return out


#: Provenance suffix appended to `AskUserQuestion` answers written by the auto-answer
#: decider (`by: "auto-answer"`), shared with `state.py` and `auto_answer.py` (B-418, B-362).
AUTO_ANSWER_SUFFIX = "[via auto-answer]"
_AUTO_ANSWER_TAG_RE = re.compile(r"\[via auto-answer(?: — [^\]]+)?\]\Z")
_BACKFILL_ANSWER_PREFIXES = (
    "[fleet] Your question was answered on the relay channel ",
    "[fleet] Your questions were answered on the relay channel ",
)
_BACKFILL_ANSWER_PART = re.compile(
    r"Q\d+\s+“.*?”:\s*(.*?)(?=\s+\|\s+Q\d+\s+“|\s+—\s+continue with (?:this answer|these answers)\.\s*\Z)"
)
_PASTED_RE = re.compile(r"^<pasted_content[^>]*>\s*(.*?)\s*(?:</pasted_content[^>]*>\s*(.*))?$", re.DOTALL)
_REASON_MAX_CHARS = 200


def is_auto_answer_text(text: str) -> bool:
    """True when a delivered answer carries the auto-answer provenance tag (with or without reason)."""
    return bool(isinstance(text, str) and _AUTO_ANSWER_TAG_RE.search(text.rstrip()))


def extract_human_backfill_answers(text: str) -> Optional[List[str]]:
    """If `text` is a pulled-in `[fleet] Your question(s) ... answered` line (possibly wrapped
    in `<pasted_content>`), return ONLY the answers not tagged as auto-answer plus any text
    the person typed below the paste (may be empty); return None for any other text (B-362)."""
    if not isinstance(text, str):
        return None
    inner = text.strip()
    below = ""
    pasted = _PASTED_RE.match(inner)
    if pasted is not None:
        inner = pasted.group(1).strip()
        below = (pasted.group(2) or "").strip()
    if not inner.startswith(_BACKFILL_ANSWER_PREFIXES):
        return None
    vals = [m.strip() for m in _BACKFILL_ANSWER_PART.findall(inner) if m.strip()]
    out = [v for v in vals if not is_auto_answer_text(v)]
    if below:
        out.append(below)
    return out


def _clean_reason(raw: Any) -> str:
    if not isinstance(raw, str):
        return ""
    cleaned = " ".join(raw.replace("]", ")").replace("[", "(").replace('"', "'").split())
    if len(cleaned) > _REASON_MAX_CHARS:
        cleaned = cleaned[:_REASON_MAX_CHARS - 1].rstrip() + "…"
    return cleaned


def collect_sources(answer_dir: Path, cid: str, count: int) -> List[Optional[str]]:
    """Each question's provenance (`forras`, or `by` such as `"auto-answer"` with optional
    `reason`), else None.

    Optional: an outbound that knows where its answers come from writes `forras` beside
    `valasz`, and automated writers write `by` (and `reason` for B-362); an operator answer
    that writes `valasz` alone yields None, so it is delivered verbatim.
    """
    out: List[Optional[str]] = []
    for i in range(1, count + 1):
        source: Optional[str] = None
        try:
            data = json.loads(answer_file(answer_dir, cid, f"Q{i}").read_text(encoding="utf-8"))
            if isinstance(data, dict):
                value = data.get("forras")
                from_by = False
                if not (isinstance(value, str) and value.strip()):
                    value = data.get("by")
                    from_by = True
                if isinstance(value, str) and value.strip():
                    source = value.strip()
                    if from_by and source == "auto-answer":
                        why = _clean_reason(data.get("reason"))
                        if why:
                            source = f"{source} — {why}"
        except (OSError, ValueError):
            pass
        out.append(source)
    return out


def waiting_record(session_id: str, base: Optional[Path] = None) -> Optional[Dict[str, Any]]:
    """The live waiting record for one session, or None."""
    for record in list_waiting(base):
        if record.get("session_id") == session_id:
            return record
    return None


def deliver_answers(session_id: str, texts: List[str], base: Optional[Path] = None,
                    remember: Optional[Dict[str, Any]] = None,
                    call_id: Optional[str] = None) -> Optional[str]:
    """Answer a waiting call — every question of it — through the relay's own answer store.

    The same files the chat bridge writes (`answers/<id>__Q<n>.json`, `{"valasz": …}`): the
    waiting carrier reads them within one poll and answers the tool call. Returns None on
    success, else the reason nothing was written. The operator's own answer, so no exclusion
    applies. (The free-text route refuses a permission prompt itself; the send button's
    one-click Allow/Deny comes through here and stays allowed.) Logs carry the session and
    the count, never the text.

    `remember` (relay-permission-remember) is the rules an Allow + remember answer carries,
    written beside `valasz` for a PERMISSION call only — the caller has already checked them;
    this guard keeps a rule out of any other kind of answer whatever called this.

    `call_id` is the call the caller looked at. The record is read again here, and a session
    can have moved to its NEXT prompt between the caller's check and this write: without the
    comparison a rule checked against one prompt would be stored for another, which nobody
    saw. A caller that names the call gets a refusal instead.
    """
    record = waiting_record(session_id, base)
    if record is None:
        return "no relayed question is waiting for that agent"
    if call_id is not None and str(record.get("id") or "") != call_id:
        return "the agent has moved on to another question"
    if record.get("release_requested"):
        return "the question was already handed back to the terminal"
    if remember is not None and record.get("kind") != KIND_PERMISSION:
        return "only a permission prompt can be answered with a rule"
    count = int(record.get("questions") or 0)
    cleaned = [t.strip() for t in texts if isinstance(t, str)]
    if count != len(cleaned):
        return f"the call has {count} question(s) and {len(cleaned)} answer(s) were given"
    if not all(cleaned):
        return "every question needs an answer"
    cid = str(record.get("id") or "")
    if not cid:
        return "nothing to deliver"
    answer_dir = (base or state_dir()) / "answers"
    for i, text in enumerate(cleaned, start=1):
        payload: Dict[str, Any] = {"valasz": text}
        if remember is not None:
            # The positive mark: the hook honours `remember` only from a file that says it
            # came through this route. The file holds command text, so it is private.
            payload["remember"] = remember
            payload["via"] = REMEMBER_VIA
            _write_json_private(answer_file(answer_dir, cid, f"Q{i}"), payload)
        else:
            _write_json(answer_file(answer_dir, cid, f"Q{i}"), payload)
    logger.info("question relay [%s]: %d answer(s) handed over from the fleet (%s)",
                _safe_id(session_id)[:8], count, cid)
    return None


def deliver_answer(session_id: str, text: str, base: Optional[Path] = None,
                   call_id: Optional[str] = None) -> Optional[str]:
    """Answer a waiting single-question call (`deliver_answers` with one text).

    A call with more than one question is refused — one text cannot answer several
    questions honestly. When `call_id` is passed (B-346), delivery is refused if the
    session has already moved on to a different prompt.
    """
    record = waiting_record(session_id, base)
    if record is None:
        return "no relayed question is waiting for that agent"
    if call_id is not None and str(record.get("id") or "") != call_id:
        return "the agent has moved on to another question"
    if int(record.get("questions") or 0) != 1 and not record.get("release_requested"):
        return "the agent asked several questions at once; answer them in its terminal"
    if not (text or "").strip():
        return "nothing to deliver"
    return deliver_answers(session_id, [text], base, call_id=call_id)


def answer_output(tool_input: Dict[str, Any], texts: List[str],
                  sources: Optional[List[Optional[str]]] = None) -> Dict[str, Any]:
    """The hook result that answers the tool call: allow, with `answers` added to the input.

    A question whose answer file carried a `forras` (e.g. `discord`) or `by` (e.g.
    `auto-answer`) gets a short `[via <source>]` provenance suffix, so the session's
    transcript can tell channel and decider answers from ones typed at the terminal
    (B-243, B-418). Without a source the answer is delivered verbatim.
    """
    answers = {}
    for i, (q, t) in enumerate(zip(questions_of(tool_input), texts)):
        src = sources[i] if sources and i < len(sources) else None
        answers[str(q.get("question", ""))] = f"{t} [via {src}]" if src else t
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "allow",
            "updatedInput": {**tool_input, "answers": answers},
        }
    }


# --------------------------------------------------------------------------- #
# the webhook
# --------------------------------------------------------------------------- #

def webhook_message(project: str, session_id: str, tool_input: Dict[str, Any], detail: str) -> str:
    qs = questions_of(tool_input)
    head = f"❓ An agent is waiting for an answer — {project} · {_safe_id(session_id)[:8]}"
    lines = [head]
    for q in qs:
        header = str(q.get("header", "")).strip() or "question"
        if detail == "full":
            lines.append(f"• **{header}** — {q.get('question', '')}")
            for o in q.get("options", []):
                if isinstance(o, dict) and o.get("label"):
                    lines.append(f"    – {o['label']}")
        else:
            lines.append(f"• {header}")
    lines.append("Answer it at the agent's terminal or in the fleet.")
    return "\n".join(lines)[:1900]


def post_webhook(url: str, content: str, timeout: float = 10.0) -> None:
    body = json.dumps({"content": content, "allowed_mentions": {"parse": []}}).encode()
    req = urllib.request.Request(url, data=body, method="POST",
                                 headers={"Content-Type": "application/json",
                                          "User-Agent": "set-core-question-relay"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - operator-configured URL
        resp.read()


def webhook_forward(payload: str, *, get: Getter = local_config.get,
                    post: Callable[[str, str], None] = post_webhook,
                    environ: Optional[Dict[str, str]] = None) -> int:
    """A command-shaped outbound that posts the relay's envelope to the webhook.

    The relay's two targets are exclusive: `command` (which the auto-answer decider must
    be) or `webhook`. This is what lets a webhook channel — a Discord one, say — sit
    BEHIND the decider as its `auto_answer.forward_command`, or serve as
    `question_relay.command` / `notify_command` directly. One way only: the answer is
    still given at the terminal or in the fleet.

    Exit codes are the contract the caller acts on: 0 posted; non-zero means the operator
    did not see it, so the decider hands the question back instead of writing an answer.
    """
    env = os.environ if environ is None else environ
    url = _text(get(KEY_WEBHOOK))
    if not url:
        logger.warning("webhook forward: %s is not set; nothing posted", KEY_WEBHOOK)
        return 2
    try:
        envelope = json.loads(payload)
    except ValueError:
        logger.warning("webhook forward: the envelope is not JSON (%d chars)", len(payload))
        return 2
    if not isinstance(envelope, dict):
        logger.warning("webhook forward: the envelope is a %s, not an object", type(envelope).__name__)
        return 2
    if envelope.get("kind") == "notification":
        content = f"⚠ {envelope.get('agent') or envelope.get('project') or 'agent'}\n{envelope.get('message', '')}"[:1900]
    else:
        entries = [e for e in envelope.get("questions") or [] if isinstance(e, dict)]
        if not entries:
            logger.warning("webhook forward: the envelope carries no question; nothing posted")
            return 2
        project = _project_name(env.get(ENV_CWD, "")) if env.get(ENV_CWD) else (
            str(entries[0].get("source") or "").split(" · ")[0] or "agent")
        session = env.get(ENV_SESSION, "") or str(entries[0].get("source") or "").split(" · ")[-1]
        # The envelope's option lists are labels only; rebuild the hook's tool_input shape
        # so the message is the same one the webhook target posts.
        tool_input = {"questions": [{"header": e.get("key") or "question",
                                     "question": e.get("question", ""),
                                     "options": [{"label": o} for o in e.get("optionsList") or []]}
                                    for e in entries]}
        detail = _text(get(KEY_DETAIL)) or "summary"
        content = webhook_message(project, session, tool_input, detail)
        if detail != "full" and any("🤖" in str(e.get("question", "")) for e in entries):
            # A summary hides the question text, and the proposal rides inside it — say
            # that one exists, without its content, so a timed write is never a surprise.
            content = (content + "\n🤖 An automatic answer is proposed — see the fleet's Automatic answers panel.")[:1900]
    try:
        post(url, content)
    except Exception as exc:
        logger.warning("webhook forward: post failed (%s)", type(exc).__name__)
        return 1
    logger.info("webhook forward: posted (%d chars)", len(content))
    return 0


# --------------------------------------------------------------------------- #
# the decision loop
# --------------------------------------------------------------------------- #

def _repo_root_by_walk(cwd: str) -> Optional[str]:
    """The nearest ancestor holding `.git` (a directory, or a worktree's file) — no subprocess."""
    p = Path(cwd).resolve() if cwd else None
    while p is not None:
        if (p / ".git").exists():
            return str(p)
        p = p.parent if p.parent != p else None
    return None


def _project_name(cwd: str) -> str:
    try:
        from ..paths import resolve_project_name
        name = resolve_project_name(cwd)
        if name and name != "_global":
            return name
    except Exception as exc:  # a project name is a label; never let it stop the relay
        # Measured 2026-11-24: in a Stop hook this raised and the fallback named a session
        # after its CURRENT directory ("lib") — logged at debug, so nobody saw why.
        logger.warning("question relay: project name unresolved (%s); walking up for .git", type(exc).__name__)
    root = _repo_root_by_walk(cwd)
    return os.path.basename(root) if root else (os.path.basename(cwd.rstrip("/")) or "unknown")


#: What the relay tells its outbound about the call, beside the envelope (fleet-auto-answer
#: D3). The envelope is what a chat bridge posts verbatim, so a local path or a session id
#: in it would reach a channel; the environment reaches only the outbound process.
ENV_KIND = "SET_RELAY_KIND"
ENV_SESSION = "SET_RELAY_SESSION"
ENV_CWD = "SET_RELAY_CWD"
KIND_ASK = "ask"


def relay_env(kind: str, session_id: str, cwd: str) -> Dict[str, str]:
    """The three variables the outbound receives: which blocking point, whose, where."""
    return {ENV_KIND: kind, ENV_SESSION: session_id, ENV_CWD: cwd}


def _takes_env(run: Callable[..., int]) -> bool:
    try:
        return "env" in inspect.signature(run).parameters
    except (TypeError, ValueError):
        return False


def _hand(run: Callable[..., int], command: str, payload: str, env: Dict[str, str]) -> int:
    """Run the outbound, with the call's environment when the runner can take it.

    A runner injected without an `env` parameter (an older test double, a caller's own
    runner) is called exactly as before, so the hand-over contract stays two-argument.
    """
    if _takes_env(run):
        return run(command, payload, env=env)
    return run(command, payload)


def _run_command(command: str, payload: str, env: Optional[Dict[str, str]] = None) -> int:
    # No output pipe is held, on purpose. With a pipe, `run` waits until EVERY holder of
    # it has closed it — and a bridge that leaves a background child running (a poller, a
    # delayed sender) keeps it open, so the hand-off itself blocks and nothing waits in
    # the record the fleet reads. Measured on the first live run: "handed over" and
    # "answered" logged in the same millisecond, after the child had finished. The
    # bridge's own output is its own log's business; the exit code is what decides here.
    return subprocess.run(shlex.split(command), input=payload, text=True,
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                          env={**os.environ, **env} if env else None,
                          timeout=120).returncode


# --------------------------------------------------------------------------- #
# notifications: the blocking messages that are not questions (B-184)
# --------------------------------------------------------------------------- #

NOTIFY_TIMEOUT_S = 25


def _run_notify(command: str, payload: str) -> int:
    # The same no-pipe rule as _run_command (a bridge that leaves a child running must
    # not hold the hand-off open); the shorter timeout is the point — a notification
    # must never hold a hook slot the way a held question may.
    return subprocess.run(shlex.split(command), input=payload, text=True,
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                          timeout=NOTIFY_TIMEOUT_S).returncode


def _tool_summary(block: Dict[str, Any]) -> str:
    """One line naming what is actually being asked, or '' when it says nothing."""
    name = str(block.get("name") or "")
    inp = block.get("input") if isinstance(block.get("input"), dict) else {}
    if name == "Bash":
        command = _text(inp.get("command")).replace("\n", " ; ")
        return f"Bash: {command[:160]}" if command else ""
    if name in ("Edit", "Write", "Read", "NotebookEdit"):
        target = _text(inp.get("file_path"))
        return f"{name}: {target[:120]}" if target else ""
    if name == TOOL:
        return ""  # a question tool's ask is the OTHER carrier's job — never double-report
    return name


def enrich_message(hook_input: Dict[str, Any]) -> str:
    """The runtime's notification text plus WHAT is being asked, from the transcript.

    The notification event itself carries only a generic sentence ("Claude needs your
    permission to use Bash"), measured 2026-11-19 as 32 characters on a real prompt —
    the owner cannot act on that from the channel. The transcript's most recent
    tool_use is the thing the prompt is about; its summary is appended. Best effort:
    any unreadable transcript returns the message unchanged, and a newest tool_use
    that is a question tool returns the message unchanged too (the question relay
    owns that ask, and an older tool_use is not the pending one).
    """
    message = _text(hook_input.get("message"))
    path = hook_input.get("transcript_path")
    if not path:
        return message
    try:
        with open(str(path), "rb") as handle:
            handle.seek(0, 2)
            size = handle.tell()
            handle.seek(max(0, size - 65536))
            tail = handle.read().decode("utf-8", "replace")
    except OSError as exc:
        logger.debug("question relay notify: transcript unreadable: %s", type(exc).__name__)
        return message
    for line in reversed([ln for ln in tail.split("\n") if ln.strip()]):
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        content = entry.get("message", {}).get("content") if isinstance(entry, dict) else None
        if not isinstance(content, list):
            continue
        newest = next((b for b in reversed(content)
                       if isinstance(b, dict) and b.get("type") == "tool_use"), None)
        if newest is None:
            continue
        if newest.get("name") == TOOL:
            return message
        summary = _tool_summary(newest)
        if summary and summary not in message:
            return f"{message} — {summary}" if message else summary
        return message
    return message


#: A notification for a session whose blocking point the relay already holds as an
#: answerable question would be a second, unanswerable copy of it on the channel.
NOTIFY_GRACE_S = 3.0
_HELD_KINDS = ("permission", "continuation")


def _held(session_id: str, base: Optional[Path]) -> bool:
    try:
        record = json.loads(waiting_path(session_id, base).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(record, dict) and record.get("kind") in _HELD_KINDS


def notify(hook_input: Dict[str, Any], *,
           get: Getter = local_config.get,
           run: Callable[[str, str], int] = _run_notify,
           post: Callable[[str, str], None] = post_webhook,
           project_name: Callable[[str], str] = _project_name,
           sleep: Callable[[float], None] = time.sleep,
           base: Optional[Path] = None) -> Optional[str]:
    """Deliver one non-question blocking message. One attempt, never waits.

    Permission prompts and waiting-for-input notices reach the outbound one way:
    there is no answer to bring back, so there is nothing to hold the session on.
    Returns None when the notification went out, else the drop reason — a log
    line, never anything the session could feel: a notify that fails must say so
    somewhere, or it reproduces exactly the silence this exists to end (B-184).
    Nothing derived from the message is persisted — no record, no file; the log
    line carries the reason and the session label, never the message text.
    """
    state = readiness(get)
    if not state["enabled"] or mode(get) == MODE_LOCAL:
        return None  # local mode sends nothing off this machine (local-auto-mode)
    message = enrich_message(hook_input)
    session_id = str(hook_input.get("session_id") or "")
    sid = _safe_id(session_id)[:8] or "unknown"
    if state["target"] == "command" and _safe_id(session_id):
        # The record is written only after the outbound accepted the question, so a
        # notification fired at the same moment checks once more after a short grace.
        held = _held(session_id, base)
        if not held:
            sleep(NOTIFY_GRACE_S)
            held = _held(session_id, base)
        if held:
            logger.info("question relay notify [%s]: skipped — the relay holds this as an answerable question", sid)
            return None
    if not message:
        logger.warning("question relay notify [%s]: dropped — nothing to say: no message and no pending call readable", sid)
        return "nothing to say: no message and no pending call readable"
    command = _text(get(KEY_NOTIFY_COMMAND))
    webhook = _text(get(KEY_WEBHOOK))
    if not command and not webhook:
        logger.warning("question relay notify [%s]: dropped — %s is not set (and neither is %s)",
                       sid, KEY_NOTIFY_COMMAND, KEY_WEBHOOK)
        return f"missing {KEY_NOTIFY_COMMAND}"
    project = project_name(str(hook_input.get("cwd") or os.getcwd()))
    if command:
        envelope = {"kind": "notification", "project": project, "agent": f"{project} · {sid}",
                    "session_id": session_id, "message": message}
        try:
            code = run(command, json.dumps(envelope, ensure_ascii=False))
        except Exception as exc:
            logger.warning("question relay notify [%s]: outbound could not run (%s)", sid, type(exc).__name__)
            return f"outbound could not run ({type(exc).__name__})"
        if code != 0:
            logger.warning("question relay notify [%s]: outbound exited %s", sid, code)
            return f"outbound exited {code}"
    else:
        # Unlike a question, a notification HAS no options to hide behind a detail
        # setting: the message is the whole content, so it goes out in every shape.
        try:
            post(webhook, f"⚠ {project} · {sid}\n{message}"[:1900])
        except Exception as exc:
            logger.warning("question relay notify [%s]: webhook post failed (%s)", sid, type(exc).__name__)
            return f"webhook post failed ({type(exc).__name__})"
    logger.info("question relay notify [%s]: delivered (%d chars)", sid, len(message))
    return None

# --------------------------------------------------------------------------- #
# parked questions — what went to the terminal unrelayed (fleet-relay-backfill)
# --------------------------------------------------------------------------- #

#: How long a parked question is kept when nothing pulls it in. A question that old has an
#: owner who came back to the terminal, or a session that ended.
PARK_RETENTION_S = 24 * 3600


def parked_path(session_id: str, base: Optional[Path] = None) -> Path:
    return (base or state_dir()) / "parked" / f"{_safe_id(session_id)}.json"


def park(hook_input: Dict[str, Any], base: Optional[Path] = None, wall: Callable[[], float] = time.time) -> bool:
    """Record a question that went to the terminal without the relay, so a switch-on finds it.

    Measured 2026-11-24 on runtime 2.1.331: an open `AskUserQuestion` whose hook did nothing
    is NOT in the transcript until it resolves, so a later scan cannot see it. The hook is
    the one place that holds the call. The record carries the question (mode 600, beside
    the relay's other private state, never in a repository) and is removed when pulled in,
    when the session asks again, or after `PARK_RETENTION_S`. Never raises.
    """
    try:
        if hook_input.get("tool_name") != TOOL:
            return False
        tool_input = hook_input.get("tool_input") or {}
        session_id = str(hook_input.get("session_id") or "")
        tool_use_id = str(hook_input.get("tool_use_id") or "")
        if not (session_id and tool_use_id and questions_of(tool_input)):
            return False
        base = base or state_dir()
        folder = base / "parked"
        folder.mkdir(parents=True, exist_ok=True)
        now = wall()
        for old in folder.glob("*.json"):
            try:
                if now - old.stat().st_mtime > PARK_RETENTION_S:
                    old.unlink()
            except OSError:
                continue
        path = parked_path(session_id, base)
        tmp = path.with_suffix(".tmp")
        fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump({"session_id": session_id, "tool_use_id": tool_use_id, "tool_input": tool_input,
                       "cwd": str(hook_input.get("cwd") or ""), "transcript": str(hook_input.get("transcript_path") or ""),
                       "parked": now}, fh, ensure_ascii=False)
        os.replace(tmp, path)
        logger.info("question relay [%s]: left to the terminal; parked for a switch-on", _safe_id(session_id)[:8])
        return True
    except Exception as exc:
        logger.warning("question relay: could not park a question (%s)", type(exc).__name__)
        return False


def unpark(session_id: str, base: Optional[Path] = None) -> None:
    try:
        parked_path(session_id, base).unlink()
    except FileNotFoundError:
        pass
    except OSError as exc:
        logger.warning("question relay: could not remove a parked question (%s)", type(exc).__name__)


def list_parked(base: Optional[Path] = None) -> List[Dict[str, Any]]:
    folder = (base or state_dir()) / "parked"
    out: List[Dict[str, Any]] = []
    if not folder.is_dir():
        return out
    for path in sorted(folder.glob("*.json")):
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(record, dict) and record.get("session_id") and record.get("tool_use_id"):
            out.append(record)
    return out


def relay(hook_input: Dict[str, Any], *, repull: Optional[Callable[[str], Any]] = None,
          **kwargs: Any) -> Optional[Dict[str, Any]]:
    """Decide one `AskUserQuestion` call. Returns the hook output to print, or None to release.

    A question released to the terminal is parked, so the next switch-on can pull it in.

    `repull` is called when the hook let go ONLY because its own time ran out
    (`question_relay.timeout_s`, bounded by the runtime's hook limit): the question is still
    open and the relay still on, so it must not drop off the panel and the channel. Measured
    2026-11-26 20:34–20:41: three questions the owner had not answered yet left the relay this
    way, the panel's hourglass vanished, and they sat in terminals nobody was looking at.
    The hook passes the backfill's pull-in, whose carrier has no hook limit.
    """
    note: Dict[str, Any] = {"carried_on": repull is not None}
    out = _relay(hook_input, note=note, **kwargs)
    if out is None and hook_input.get("tool_name") == TOOL:
        park(hook_input, kwargs.get("base"), kwargs.get("wall") or time.time)
        if repull is not None and note.get("timed_out"):
            sid = _safe_id(str(hook_input.get("session_id") or ""))[:8]
            try:
                repull(str(hook_input.get("session_id") or ""))
                logger.info("question relay [%s]: the hook's time ran out; handed to a carrier to keep it on the relay", sid)
            except Exception as exc:
                logger.warning("question relay [%s]: re-pull after the hook's timeout failed (%s); left in the terminal",
                               sid, type(exc).__name__)
    return out


def _relay(hook_input: Dict[str, Any], *,
          get: Getter = local_config.get,
          run: Callable[..., int] = _run_command,
          post: Callable[[str, str], None] = post_webhook,
          project_name: Callable[[str], str] = _project_name,
          clock: Callable[[], float] = time.monotonic,
          wall: Callable[[], float] = time.time,
          sleep: Callable[[float], None] = time.sleep,
          base: Optional[Path] = None,
          note: Optional[Dict[str, Any]] = None,
          opted_out: Optional[Callable[[str], Optional[str]]] = None) -> Optional[Dict[str, Any]]:
    """Decide one `AskUserQuestion` call. Returns the hook output to print, or None to release."""
    if hook_input.get("tool_name") != TOOL:
        return None
    state = readiness(get)
    local = mode(get) == MODE_LOCAL
    if not state["enabled"] and not local:
        return None
    session_id = str(hook_input.get("session_id") or "")
    sid = _safe_id(session_id)[:8] or "unknown"
    tool_input = hook_input.get("tool_input") or {}
    count = len(questions_of(tool_input))
    if count == 0:
        logger.warning("question relay [%s]: no questions in the call; released", sid)
        return None
    if not state["ready"] and not local:
        logger.warning("question relay [%s]: not ready, missing %s; released", sid, ", ".join(state["missing"]))
        return None
    if local:
        from . import auto_answer
        if (opted_out or (lambda s: auto_answer.agent_off(s, get)))(session_id):
            logger.info("question relay [%s]: automatic answers are off for this agent; left to the terminal", sid)
            return None

    cwd = str(hook_input.get("cwd") or os.getcwd())
    project = project_name(cwd)
    base = base or state_dir()

    if state["target"] == "webhook" and not local:
        detail = "full" if _text(get(KEY_DETAIL)) == "full" else "minimal"
        try:
            post(_text(get(KEY_WEBHOOK)), webhook_message(project, session_id, tool_input, detail))
            logger.info("question relay [%s]: webhook notified (%d question(s), %s); released", sid, count, detail)
        except Exception as exc:
            logger.warning("question relay [%s]: webhook post failed (%s); released", sid, type(exc).__name__)
        return None

    # target == "command": hand over, then wait. A parked question of this session is
    # obsolete: the session has moved on to this one.
    unpark(session_id, base)
    answer_dir = base / "answers"
    answer_dir.mkdir(parents=True, exist_ok=True)
    now_ts = wall()
    prune_answers(base, now_ts)
    q_key = _reask_key(tool_input)
    cached = _take_recent_answer(session_id, q_key, hook_input.get("transcript_path"), base, now_ts)
    if cached is not None:
        cached_texts, cached_sources = cached
        if len(cached_texts) == count:
            logger.info("question relay [%s]: reusing recent channel answer for identical re-ask (B-287)", sid)
            return answer_output(tool_input, cached_texts, cached_sources)
    cid = call_id(session_id, str(hook_input.get("tool_use_id") or now_ts))
    envelope = build_envelope(tool_input, cid, _text(get(KEY_AUDIENCE)), f"{project} · {sid}", answer_dir)
    target = TARGET_LOCAL if local else "command"
    try:
        code = _hand(run, local_command() if local else _text(get(KEY_COMMAND)), json.dumps(envelope, ensure_ascii=False),
                     relay_env(KIND_ASK, session_id, cwd))
    except Exception as exc:
        logger.warning("question relay [%s]: outbound could not run (%s); released", sid, type(exc).__name__)
        return None
    if code != 0:
        logger.warning("question relay [%s]: outbound exited %s; released", sid, code)
        return None

    clear_waiting_for(session_id, cid, base)
    # A stale ended record under this id (an earlier hook timed out and the call is being
    # handed over again) says nothing about the post the outbound is creating now (C1).
    forget_ended(cid, base)
    _write_json(waiting_path(session_id, base), {
        "session_id": session_id, "id": cid, "project": project, "cwd": cwd,
        "questions": count, "target": target, "started": wall(), "pid": os.getpid(),
    })
    logger.info("question relay [%s]: %d question(s) handed over as %s (%s); waiting", sid, count, cid, target)

    limit = min(timeout_s(get), LOCAL_TIMEOUT_S) if local else timeout_s(get)
    deadline = clock() + limit
    try:
        while True:
            texts = collect_answers(answer_dir, cid, count)
            if all(t is not None for t in texts):
                logger.info("question relay [%s]: answered on the channel (%s)", sid, cid)
                sources = collect_sources(answer_dir, cid, count)
                clean_texts = [t for t in texts if t is not None]
                _save_recent_answer(
                    session_id, q_key, str(hook_input.get("tool_use_id") or ""),
                    clean_texts, sources, base, wall(),
                )
                for i in range(1, count + 1):
                    answer_file(answer_dir, cid, f"Q{i}").unlink(missing_ok=True)
                return answer_output(tool_input, clean_texts, sources)
            if not still_on(target, get):
                logger.info("question relay [%s]: switch turned off while waiting; released", sid)
                return None
            if release_path(session_id, base).exists():
                logger.info("question relay [%s]: released from the fleet", sid)
                return None
            if local and mode(get) == MODE_RELAY:
                # Asked without the channel; the switch-on's own pull-in ran while this hook held
                # the question. Let it go as an unfinished wait, so the pull-in takes it now.
                logger.info("question relay [%s]: the relay was switched on; handed over to it", sid)
                if note is not None:
                    note["timed_out"] = True
                return None
            if clock() >= deadline:
                logger.info("question relay [%s]: no answer within %.0f s; released", sid, limit)
                if note is not None and not local:
                    note["timed_out"] = True
                return None
            sleep(POLL_S)
    finally:
        # Only our OWN record (W1): a successor carrier may have replaced it with a live
        # call, and clearing that would write an ended record for a call still waiting —
        # whose post the bridge would then close and delete at once.
        # CRITICAL-1 (1): a wait that goes on through another carrier is not an end —
        # when the hook's time ran out and the call is parked to be pulled in again
        # (`relay()` calls `repull`), the record is cleared WITHOUT an ended record.
        clear_own({"session_id": session_id, "id": cid, "pid": os.getpid()}, base,
                  record_end=not (note is not None and note.get("timed_out") and note.get("carried_on")))


# --------------------------------------------------------------------------- #
# answerable blocking points that are not questions (B-188, B-190)
# --------------------------------------------------------------------------- #

KIND_PERMISSION = "permission"
KIND_CONTINUATION = "continuation"
PERMISSION_OPTIONS = ("Allow", "Deny")
TRANSCRIPT_TAIL = 262144


def hand_over_one(hook_input: Dict[str, Any], kind: str, question: str, options: List[str], *,
                  get: Getter, run: Callable[..., int], project_name: Callable[[str], str],
                  wall: Callable[[], float], base: Path) -> Optional[Dict[str, Any]]:
    """Hand ONE question to the two-way outbound and write its waiting record.

    The envelope and the record keep the question hook's shapes exactly (plus `kind` on
    the record), because the bridge reads both: the envelope to post, the record's
    disappearance to close the post. Returns the record, or None when nothing was handed
    over (the caller then releases). No question text is written anywhere here.
    """
    session_id = str(hook_input.get("session_id") or "")
    sid = _safe_id(session_id)[:8] or "unknown"
    state = readiness(get)
    # Only a permission prompt is held in local mode, and no outbound runs for it: the decider
    # never answers one (0 of 146 in 30 days), so the verdict pass is all there is to run.
    local = kind == KIND_PERMISSION and mode(get) == MODE_LOCAL
    if not local and (not (state["enabled"] and state["ready"]) or state["target"] != "command"):
        return None
    cwd = str(hook_input.get("cwd") or os.getcwd())
    project = project_name(cwd)
    answer_dir = base / "answers"
    answer_dir.mkdir(parents=True, exist_ok=True)
    prune_answers(base, wall())
    cid = call_id(session_id, f"{kind}:{hook_input.get('prompt_id') or ''}:{wall()}")
    envelope = build_envelope({"questions": [{"question": question, "multiSelect": False,
                                              "options": [{"label": o} for o in options]}]},
                              cid, _text(get(KEY_AUDIENCE)), f"{project} · {sid}", answer_dir)
    try:
        code = 0 if local else _hand(run, _text(get(KEY_COMMAND)), json.dumps(envelope, ensure_ascii=False),
                                     relay_env(kind, session_id, cwd))
    except Exception as exc:
        logger.warning("question relay %s [%s]: outbound could not run (%s); released", kind, sid, type(exc).__name__)
        return None
    if code != 0:
        logger.warning("question relay %s [%s]: outbound exited %s; released", kind, sid, code)
        return None
    record = {"session_id": session_id, "id": cid, "project": project, "cwd": cwd, "questions": 1,
              "target": TARGET_LOCAL if local else "command", "started": wall(), "pid": os.getpid(), "kind": kind}
    clear_waiting_for(session_id, cid, base)
    # The id may be reused (the same blocking point handed over again): a stale ended
    # record under it must not close the post this hand-over is creating (C1).
    forget_ended(cid, base)
    # Log before writing the waiting record so no I/O sits between record creation and
    # the caller's `try: ... finally:` cleanup block (B-286).
    logger.info("question relay %s [%s]: handed over as %s; waiting", kind, sid, cid)
    _write_json(waiting_path(session_id, base), record)
    return record


def record_is_own(record: Dict[str, Any], base: Path) -> bool:
    """Whether the session's waiting record is still the one this carrier wrote.

    WARNING-2: when the record on disk carries a pid, the caller's pid must match too —
    a second hook that overwrote the record under the SAME call id is not this one, and
    the old hook's exit must neither clear the new record nor end the call. A record
    without a pid keeps the id-only rule."""
    try:
        current = json.loads(waiting_path(str(record.get("session_id")), base).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if not (isinstance(current, dict) and current.get("id") == record.get("id")):
        return False
    pid = current.get("pid")
    if isinstance(pid, int) and pid > 0:
        mine = record.get("pid")
        return isinstance(mine, int) and mine == pid
    return True


def clear_own(record: Dict[str, Any], base: Path, record_end: bool = True) -> None:
    """Remove the waiting record only while it is still this carrier's own."""
    if record_is_own(record, base):
        _clear_waiting(str(record.get("session_id")), base, record_end=record_end)


def wait_one(record: Dict[str, Any], *, get: Getter, clock: Callable[[], float],
             sleep: Callable[[float], None], base: Path,
             stale: Callable[[], Optional[str]] = lambda: None,
             timeout: Optional[float] = None, note: Optional[Dict[str, Any]] = None) -> Optional[str]:
    """Poll for the one answer. Returns its text, or None when released (reason logged).

    `timeout` overrides the relay's own (a carrier is not a hook and has no runtime limit);
    `note["timed_out"]` is set when the release was ONLY for lack of time (B-250), so the
    caller can hand the item to a carrier instead of letting it drop off the relay.

    `stale` names a reason the item no longer stands (answered in the terminal, superseded)
    or returns None; it is asked every poll and once more after an answer arrived, so an
    answer racing a terminal action never acts.
    """
    sid = _safe_id(str(record.get("session_id")))[:8] or "unknown"
    kind = record.get("kind", "?")
    cid = str(record.get("id"))
    answer_dir = base / "answers"
    limit = timeout_s(get) if timeout is None else timeout
    deadline = clock() + limit
    while True:
        reason = stale()
        if reason:
            logger.info("question relay %s [%s]: %s; released", kind, sid, reason)
            return None
        answer = read_answer(answer_dir, cid, "Q1")
        text = answer["text"] if answer is not None else None
        if text is not None:
            if note is not None:
                # One parse decides everything: who wrote the answer and what rules it carries
                # come from the same read as its text. `remember` is None unless the file
                # carries the route's mark (relay-permission-remember).
                note["by"] = answer["by"]
                note["remember"] = answer["rules"]
            answer_file(answer_dir, cid, "Q1").unlink(missing_ok=True)
            reason = stale()
            if reason:
                logger.info("question relay %s [%s]: answer arrived but %s; dropped", kind, sid, reason)
                return None
            logger.info("question relay %s [%s]: answered on the channel (%s)", kind, sid, cid)
            return text
        if not record_is_own(record, base):
            logger.info("question relay %s [%s]: waiting record replaced or removed; released", kind, sid)
            return None
        if not still_on(record.get("target"), get):
            logger.info("question relay %s [%s]: switch turned off while waiting; released", kind, sid)
            return None
        if release_path(str(record.get("session_id")), base).exists():
            logger.info("question relay %s [%s]: released from the fleet", kind, sid)
            return None
        if clock() >= deadline:
            logger.info("question relay %s [%s]: no answer within %.0f s; released", kind, sid, limit)
            if note is not None:
                note["timed_out"] = True
            return None
        sleep(POLL_S)


def transcript_entries(path: Any, tail: int = TRANSCRIPT_TAIL) -> List[Dict[str, Any]]:
    """The parseable entries in the last `tail` bytes of a transcript ([] when unreadable)."""
    if not path:
        return []
    try:
        with open(str(path), "rb") as handle:
            handle.seek(0, 2)
            size = handle.tell()
            handle.seek(max(0, size - tail))
            raw = handle.read().decode("utf-8", "replace")
    except OSError as exc:
        logger.debug("question relay: transcript unreadable: %s", type(exc).__name__)
        return []
    out = []
    for line in raw.split("\n"):
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict):
            out.append(entry)
    return out


def _blocks(entry: Dict[str, Any], kind: str) -> List[Dict[str, Any]]:
    content = entry.get("message", {}).get("content") if isinstance(entry.get("message"), dict) else None
    if not isinstance(content, list):
        return []
    return [b for b in content if isinstance(b, dict) and b.get("type") == kind]


def resolved_calls(entries: List[Dict[str, Any]], tool_name: str, tool_input: Any) -> set:
    """Ids of tool_use blocks matching (name, input) that already have a tool_result.

    Measured 2026-11-22: a dialog answered in the terminal writes a tool_result for the
    pending call either way (allowed → the result; refused → `is_error: true`). The hook
    is not stopped when that happens, so the result's appearance is its only signal.
    """
    matching = {b.get("id") for e in entries for b in _blocks(e, "tool_use")
                if b.get("name") == tool_name and b.get("input") == tool_input}
    results = {b.get("tool_use_id") for e in entries for b in _blocks(e, "tool_result")}
    return {i for i in matching & results if i}


# ── the asking hook's reason (change relay-permission-reason, B-188 a) ─────────────────
#
# The runtime's PermissionRequest payload carries no word from the PreToolUse hook that
# raised the `ask` (measured 2026-11-22), and no transcript carries hook output. So the
# asking hook hands its reason over itself (`set-hook-notify-relay --ask-reason`), keyed by
# the session and the EXACT call: a reason can only ever reach the post of the call it was
# written for, and an unmatched one fails toward today's post (no reason line).

ASK_REASON_WINDOW_S = 600
ASK_REASON_MAX = 600
PERMISSION_COMMAND_MAX = 1200


def ask_reason_key(tool_name: str, tool_input: Any) -> str:
    canon = json.dumps(tool_input, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(f"{tool_name}\0{canon}".encode("utf-8")).hexdigest()[:24]


def _ask_reason_dir(base: Optional[Path]) -> Path:
    return (base or state_dir()) / "ask-reasons"


def _prune_ask_reasons(folder: Path, now: float) -> None:
    try:
        entries = list(folder.glob("*.json"))
    except OSError:
        return
    for path in entries:
        try:
            if now - path.stat().st_mtime > ASK_REASON_WINDOW_S:
                path.unlink()
                logger.debug("question relay: stale ask reason %s removed", path.name[:8])
        except OSError:
            continue


def store_ask_reason(hook_input: Dict[str, Any], base: Optional[Path] = None,
                     wall: Callable[[], float] = time.time) -> bool:
    """Store a hook's reason for the call it asked about. True when stored. Logs no content."""
    if not isinstance(hook_input, dict):
        return False
    session = _safe_id(str(hook_input.get("session_id") or ""))
    tool = _text(hook_input.get("tool_name"))
    reason = _text(hook_input.get("reason"))
    sid = session[:8] or "unknown"
    if not (session and tool and reason):
        logger.info("question relay ask reason [%s]: incomplete input; not stored", sid)
        return False
    folder = _ask_reason_dir(base)
    now = wall()
    _prune_ask_reasons(folder, now)
    path = folder / f"{session}-{ask_reason_key(tool, hook_input.get('tool_input'))}.json"
    _write_json(path, {"reason": reason[:ASK_REASON_MAX], "source": _text(hook_input.get("source"))[:80],
                       "at": now})
    logger.info("question relay ask reason [%s]: stored", sid)
    return True


def take_ask_reason(session_id: str, tool_name: str, tool_input: Any, base: Optional[Path] = None,
                    wall: Callable[[], float] = time.time) -> Optional[Dict[str, Any]]:
    """The fresh reason stored for exactly this call, consumed; None when there is none."""
    session = _safe_id(session_id or "")
    if not (session and tool_name):
        return None
    folder = _ask_reason_dir(base)
    now = wall()
    _prune_ask_reasons(folder, now)
    path = folder / f"{session}-{ask_reason_key(tool_name, tool_input)}.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as exc:
        logger.warning("question relay ask reason [%s]: unreadable (%s)", session[:8], type(exc).__name__)
        return None
    try:
        path.unlink()
    except OSError:
        pass
    at = data.get("at") if isinstance(data, dict) else None
    if not isinstance(at, (int, float)) or now - at > ASK_REASON_WINDOW_S or not _text(data.get("reason")):
        return None
    return data


def _permission_command(tool: str, tool_input: Dict[str, Any]) -> str:
    if tool != "Bash":
        return _tool_summary({"name": tool, "input": tool_input}) or tool
    command = _text(tool_input.get("command"))
    if not command:
        return tool
    if len(command) > PERMISSION_COMMAND_MAX:
        left = len(command) - PERMISSION_COMMAND_MAX
        command = f"{command[:PERMISSION_COMMAND_MAX]}… [+{left} chars cut]"
    return f"Bash: {command}"


def permission_question(project: str, sid: str, hook_input: Dict[str, Any],
                        base: Optional[Path] = None, wall: Callable[[], float] = time.time, *,
                        why: Optional[Dict[str, Any]] = None) -> str:
    tool = str(hook_input.get("tool_name") or "a tool")
    tool_input = hook_input.get("tool_input") if isinstance(hook_input.get("tool_input"), dict) else {}
    lines = [f"🔐 Permission asked — {project} · {sid}", _permission_command(tool, tool_input)]
    if why is None:
        why = take_ask_reason(str(hook_input.get("session_id") or ""), tool, hook_input.get("tool_input"),
                              base, wall)
    if why:
        source = _text(why.get("source")) or "a hook"
        lines.append(f"Why it asks ({source}): {_text(why.get('reason'))}")
    lines.append("Allow runs it once; Deny refuses it. Free text refuses it and passes your words to the agent.")
    return "\n".join(lines)


def permission_output(text: str, *, cid: str = "", tool: str = "", by: Optional[str] = None,
                      remember: Optional[List[Any]] = None,
                      kept: Optional[List[Dict[str, str]]] = None) -> Dict[str, Any]:
    """Fail closed: only the literal Allow option allows.

    With `remember` (relay-permission-remember): an Allow that names no writer (`by` empty —
    every automatic writer names itself) and whose rules pass `check_rules` carries one
    permission update, so the runtime stores the rules in the project's local settings and
    stops asking for the calls they cover. A refused rule keeps the plain Allow and logs a
    warning with the reason word only — never the rule's text, which is command text. Deny
    and any other answer never carry an update, whatever the answer file holds. Without
    `remember` the decision is byte-for-byte what it was before.
    """
    answer = text.strip()
    if answer == PERMISSION_OPTIONS[0]:
        decision: Dict[str, Any] = {"behavior": "allow"}
        if isinstance(remember, list) and remember and not (by or "").strip():
            try:
                reason = check_rules(remember, tool, kept or [])
                if reason is None:
                    update = [{
                        "type": "addRules",
                        "rules": [{"toolName": r["toolName"], "ruleContent": r.get("ruleContent", "")}
                                  for r in remember],
                        "behavior": "allow", "destination": "localSettings"}]
                    logger.info("question relay permission [%s]: allow with %d remembered rule(s)",
                                _safe_id(cid)[-12:] or "-", len(remember))
                    decision["updatedPermissions"] = update
                else:
                    logger.warning("question relay permission [%s]: remembered rule refused (%s); "
                                   "allowed without a rule", _safe_id(cid)[-12:] or "-", reason)
            except Exception as exc:  # the hook runs on every prompt: odd input is a plain Allow
                logger.warning("question relay permission [%s]: remembered rule unusable (%s); "
                               "allowed without a rule", _safe_id(cid)[-12:] or "-", type(exc).__name__)
    elif answer == PERMISSION_OPTIONS[1]:
        decision = {"behavior": "deny", "message": "The owner denied this from the relay channel."}
    else:
        decision = {"behavior": "deny",
                    "message": f"The owner answered from the relay channel instead of allowing it: \"{answer}\""}
    return {"hookSpecificOutput": {"hookEventName": "PermissionRequest", "decision": decision}}


def permission(hook_input: Dict[str, Any], *,
               get: Getter = local_config.get,
               run: Callable[..., int] = _run_command,
               project_name: Callable[[str], str] = _project_name,
               clock: Callable[[], float] = time.monotonic,
               wall: Callable[[], float] = time.time,
               sleep: Callable[[float], None] = time.sleep,
               read_entries: Callable[[Any], List[Dict[str, Any]]] = transcript_entries,
               base: Optional[Path] = None,
               verdict: Optional[Callable[..., Any]] = None,
               opted_out: Optional[Callable[[str], Optional[str]]] = None) -> Optional[Dict[str, Any]]:
    """Decide one `PermissionRequest`. Returns the hook output, or None to leave it to the terminal.

    The dialog is drawn while this waits (measured), so the terminal stays live; whichever
    side answers first wins, and a terminal answer is noticed from the transcript.
    """
    tool = hook_input.get("tool_name")
    if not tool or tool == TOOL:
        return None  # the question tool is the question relay's own
    state = readiness(get)
    if mode(get) != MODE_LOCAL and (not (state["enabled"] and state["ready"]) or state["target"] != "command"):
        return None  # off, incomplete, or a webhook that cannot bring an answer back
    base = base or state_dir()
    tool_input = hook_input.get("tool_input")
    transcript = hook_input.get("transcript_path")
    baseline = resolved_calls(read_entries(transcript), str(tool), tool_input)
    session_id = str(hook_input.get("session_id") or "")
    sid = _safe_id(session_id)[:8] or "unknown"
    project = project_name(str(hook_input.get("cwd") or os.getcwd()))
    # Taken once, before the hand-over consumes it: the question and the verdict pass read
    # the same reason (the permission verdict pass, `relay-permission-autoallow`).
    why = take_ask_reason(session_id, str(tool), tool_input, base, wall)
    record = hand_over_one(hook_input, KIND_PERMISSION,
                           permission_question(project, sid, hook_input, base, wall, why=why),
                           list(PERMISSION_OPTIONS), get=get, run=run,
                           project_name=lambda _cwd: project, wall=wall, base=base)
    if record is None:
        return None
    def stale() -> Optional[str]:
        if resolved_calls(read_entries(transcript), str(tool), tool_input) - baseline:
            return "answered in the terminal first"
        return None

    # The record exists from here on, so the `finally:` must open HERE. Measured 2026-12-05 on a
    # slower host: a signal during the verdict pass (its first import is slow on a cold tree)
    # raised SystemExit before the old `try:` around the wait and left the record behind.
    note: Dict[str, Any] = {}
    kept: List[Dict[str, str]] = []
    try:
        try:
            # relay-permission-remember: keep the runtime's own suggested allow rules beside
            # the record (the record itself stays free of command text). Bookkeeping only:
            # whatever fails here, the prompt is relayed exactly as before.
            kept = kept_rules(hook_input)
            # No suggestion: a rule worked out from the call is only the panel's prefill. It is
            # NOT put in `kept`, so the check of an answer gives it no suggestion's privilege.
            shown = kept or derive_rules(str(tool), tool_input)
            write_remember(str(record.get("id")), str(tool), shown, base, derived=not kept and bool(shown))
        except Exception as exc:
            kept = []
            logger.warning("question relay permission [%s]: kept rules unavailable (%s)",
                           sid, type(exc).__name__)
        try:  # the verdict pass may only ADD an Allow; any failure of its own leaves the human
            from . import auto_answer, permission_verdict
            # At the desk an agent on the off list keeps its prompts to the person.
            if record.get("target") == TARGET_LOCAL \
                    and (opted_out or (lambda s: auto_answer.agent_off(s, get)))(session_id):
                verdict = lambda *_a, **_k: None  # noqa: E731
            command = _text(tool_input.get("command")) if isinstance(tool_input, dict) \
                and str(tool) == "Bash" else _permission_command(str(tool), tool_input)
            (verdict or permission_verdict.consider)(record, str(tool), command, why,
                                                     base=base, get=get, wall=wall)
        except Exception as exc:
            logger.warning("question relay permission [%s]: verdict pass failed (%s); left to the human",
                           sid, type(exc).__name__)
        text = wait_one(record, get=get, clock=clock, sleep=sleep, base=base, stale=stale, note=note)
    finally:
        clear_own(record, base)
        # The sidecar never outlives its call, whether or not the waiting record is still
        # this hook's own. The id is unique per call, so this cannot be another call's.
        try:
            remember_path(str(record.get("id")), base).unlink(missing_ok=True)
        except OSError as exc:
            logger.warning("question relay permission [%s]: could not remove the kept rules (%s)",
                           sid, type(exc).__name__)
    if text is None:
        return None
    return permission_output(text, cid=str(record.get("id")), tool=str(tool),
                             by=note.get("by"), remember=note.get("remember"), kept=kept)
