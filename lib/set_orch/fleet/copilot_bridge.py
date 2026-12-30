"""Bridge between the Fleet UI and per-session `set-copilot` capture/meeting state.

Uses the exact same runtime directory layout as `/ds`, `/dd`, `/meeting-copilot`, and
`wait_detect.DICTATION_PID`: `<cwd>/.set/copilot/<session_id>` (or `shared` when no
safe session id is known). That guarantees manual slash commands and Fleet UI buttons
see and control the exact same capture without colliding across sessions.

Layer 1: domain-free, never persists or logs transcripts or secrets.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence
from urllib.parse import urlparse

logger = logging.getLogger(__name__)

_SAFE_SESSION_RE = re.compile(r"^[A-Za-z0-9._-]{1,128}$")
_TOOLING_PREFIX = "[set-copilot]"
# Generic bracketed tooling status lines emitted by `stop --print` (also covers CLI forks
# without hardcoding private brand names in this public repository).
_GENERIC_TOOLING_RE = re.compile(
    r"^\[[A-Za-z0-9._-]{2,32}\]\s+"
    r"(?:Stopped capture|No capture running|Capture already stopped|Transcript saved:|"
    r"Readable:|Structured:|Saved to the repo:|Not saved to the repo|To commit:|"
    r"Nothing to hand over|handover:|WARNING:)",
    re.IGNORECASE,
)
_MAX_MINUTES_MIN = 1
_MAX_MINUTES_MAX = 360
_ALLOWED_MEETING_MODES = ("default", "lite", "zero")


class CopilotError(RuntimeError):
    """Raised when invoking `set-copilot` fails."""

    def __init__(self, message: str, *, text: str = "") -> None:
        super().__init__(message)
        self.text = text


class CopilotUnavailable(CopilotError):
    """Raised when the `set-copilot` executable is not installed on PATH."""


class CopilotConflict(CopilotError):
    """Raised when an active capture mode conflicts with the requested action."""


def copilot_bin(which: Callable[[str], Optional[str]] = shutil.which) -> Optional[str]:
    """Return the path to the `set-copilot` binary, or None when unavailable."""
    return which("set-copilot")


def safe_session_slug(session_id: Optional[str]) -> str:
    """Return a path-safe session directory name, defaulting to `shared`."""
    raw = str(session_id or "").strip()
    if raw and raw not in (".", "..") and _SAFE_SESSION_RE.match(raw):
        return raw
    return "shared"


def session_dir(cwd: str, session_id: Optional[str]) -> Path:
    """Return `<cwd>/.set/copilot/<session_id|shared>` matching `/ds`, `/dd`, and `/meeting-copilot`."""
    return Path(cwd) / ".set" / "copilot" / safe_session_slug(session_id)


def _default_pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def _default_read_cmdline(pid: int) -> str:
    proc_path = Path(f"/proc/{pid}/cmdline")
    try:
        raw = proc_path.read_bytes()
        return raw.replace(b"\0", b" ").decode("utf-8", errors="replace").strip()
    except OSError:
        pass
    # Portable fallback (e.g. macOS where /proc does not exist).
    try:
        out = subprocess.run(
            ["ps", "-o", "args=", "-p", str(pid)],
            capture_output=True, text=True, timeout=2.0, check=False,
        )
        if out.returncode == 0:
            return (out.stdout or "").strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return ""


def _looks_like_capture_cmdline(cmdline: str) -> bool:
    """Confirm a live PID belongs to a capture process rather than an unrelated reused PID."""
    low = cmdline.lower()
    if not low:
        return True  # unreadable cmdline on an alive PID — caller classifies mode as "unknown"
    tokens = low.split()
    return "capture" in tokens and any(
        hint in low for hint in ("copilot", "node", "tsx", "cli.js", "--mic-only")
    )


def _read_pid_file(path: Path) -> Optional[int]:
    try:
        text = path.read_text(encoding="utf-8", errors="replace").strip()
        return int(text.splitlines()[0].strip()) if text else None
    except (OSError, ValueError):
        return None


def safe_http_url(raw: Optional[str]) -> Optional[str]:
    """Accept only http/https URLs with a non-empty hostname; reject javascript:/file:/data:."""
    text = str(raw or "").strip()
    if not text:
        return None
    first = text.splitlines()[0].strip()
    try:
        parsed = urlparse(first)
    except ValueError:
        return None
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return None
    return first


def inspect_dir(
    runtime_dir: Path,
    *,
    pid_alive: Callable[[int], bool] = _default_pid_alive,
    read_cmdline: Callable[[int], str] = _default_read_cmdline,
) -> Dict[str, Any]:
    """Read live capture / wall / mirror state from one `set-copilot` runtime directory."""
    cap_pid_path = runtime_dir / "capture.pid"
    cap_pid = _read_pid_file(cap_pid_path)
    active = False
    mode: Optional[str] = None
    started_at: Optional[float] = None
    if cap_pid and pid_alive(cap_pid):
        cmdline = read_cmdline(cap_pid)
        if _looks_like_capture_cmdline(cmdline):
            active = True
            if not cmdline:
                mode = "unknown"
            elif "--mic-only" in cmdline.split():
                mode = "dictation"
            else:
                mode = "meeting"
            try:
                started_at = cap_pid_path.stat().st_mtime
            except OSError:
                started_at = None

    wall_pid = _read_pid_file(runtime_dir / "wall.pid")
    wall_alive = bool(wall_pid and pid_alive(wall_pid))
    wall_url: Optional[str] = None
    if wall_alive:
        try:
            wall_url = safe_http_url((runtime_dir / "wall.url").read_text(encoding="utf-8", errors="replace"))
        except OSError:
            wall_url = None

    mirror_pid = _read_pid_file(runtime_dir / "mirror.pid")
    mirror = bool(
        wall_alive
        and (runtime_dir / "wall-mirror.enabled").is_file()
        and mirror_pid
        and pid_alive(mirror_pid)
    )

    return {
        "active": active,
        "mode": mode,
        "started_at": started_at,
        "wall_url": wall_url,
        "mirror": mirror,
    }


def is_meeting_capture(pid: int) -> bool:
    """Whether `pid` is a live capture that records a meeting (not a dictation, not a reused pid)."""
    if not _default_pid_alive(pid):
        return False
    cmdline = _default_read_cmdline(pid)
    return _looks_like_capture_cmdline(cmdline) and "--mic-only" not in cmdline.split()


def meeting_capture_pid(cwd: str, session_id: Optional[str]) -> Optional[int]:
    """The live meeting capture of this session, or None."""
    pid = _read_pid_file(session_dir(cwd, session_id) / "capture.pid")
    return pid if pid and is_meeting_capture(pid) else None


def agent_copilot_state(
    cwd: Optional[str],
    session_id: Optional[str],
    *,
    pid_alive: Callable[[int], bool] = _default_pid_alive,
    read_cmdline: Callable[[int], str] = _default_read_cmdline,
) -> Dict[str, Any]:
    """Inspect this session's scoped runtime dir (uses `shared` only when `session_id` is absent)."""
    if not cwd:
        return {"active": False, "mode": None, "started_at": None, "wall_url": None, "mirror": False}
    return inspect_dir(session_dir(cwd, session_id), pid_alive=pid_alive, read_cmdline=read_cmdline)


def clean_dictation_output(stdout: str) -> str:
    """Strip tooling status lines from `set-copilot stop --print` stdout."""
    kept: List[str] = []
    for line in (stdout or "").splitlines():
        stripped = line.lstrip()
        if stripped.startswith(_TOOLING_PREFIX) or _GENERIC_TOOLING_RE.match(stripped):
            continue
        kept.append(line)
    return "\n".join(kept).strip()


def _default_run(
    argv: Sequence[str],
    *,
    cwd: str,
    env: Dict[str, str],
    timeout: float,
) -> subprocess.CompletedProcess:
    return subprocess.run(
        list(argv),
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def _require_bin(which: Callable[[str], Optional[str]]) -> str:
    binary = copilot_bin(which)
    if not binary:
        raise CopilotUnavailable("set-copilot is not installed on PATH")
    return binary


def start_dictation(
    cwd: str,
    session_id: Optional[str],
    *,
    max_minutes: int = 30,
    which: Callable[[str], Optional[str]] = shutil.which,
    run: Callable[..., Any] = _default_run,
    pid_alive: Callable[[int], bool] = _default_pid_alive,
    read_cmdline: Callable[[int], str] = _default_read_cmdline,
) -> Dict[str, Any]:
    """Start detached mic-only dictation in the agent's exact `/ds` runtime dir."""
    binary = _require_bin(which)
    minutes = max(_MAX_MINUTES_MIN, min(_MAX_MINUTES_MAX, int(max_minutes)))
    rdir = session_dir(cwd, session_id)
    current = inspect_dir(rdir, pid_alive=pid_alive, read_cmdline=read_cmdline)
    if current["active"]:
        if current["mode"] == "meeting":
            raise CopilotConflict("a meeting capture is already active in this session")
        return {"ok": True, "already_active": True, "state": current}

    rdir.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "SET_COPILOT_DIR": str(rdir)}
    try:
        proc = run(
            [binary, "capture", "--mic-only", "--max-minutes", str(minutes), "--detach"],
            cwd=cwd,
            env=env,
            timeout=15.0,
        )
    except subprocess.TimeoutExpired as exc:
        logger.warning("copilot bridge: capture start timed out for session %s", safe_session_slug(session_id))
        raise CopilotError("set-copilot capture timed out while starting") from exc
    except OSError as exc:
        logger.warning("copilot bridge: capture start error (%s)", type(exc).__name__)
        raise CopilotError(f"could not start set-copilot ({type(exc).__name__})") from exc

    if proc.returncode != 0:
        detail = _short_error(proc.stderr or proc.stdout or f"exit {proc.returncode}")
        logger.warning("copilot bridge: capture exited %s", proc.returncode)
        raise CopilotError(f"set-copilot capture failed: {detail}")

    state = inspect_dir(rdir, pid_alive=pid_alive, read_cmdline=read_cmdline)
    logger.info("copilot bridge: dictation started for session %s", safe_session_slug(session_id))
    return {"ok": True, "already_active": False, "state": state}


def stop_dictation(
    cwd: str,
    session_id: Optional[str],
    *,
    which: Callable[[str], Optional[str]] = shutil.which,
    run: Callable[..., Any] = _default_run,
    pid_alive: Callable[[int], bool] = _default_pid_alive,
    read_cmdline: Callable[[int], str] = _default_read_cmdline,
) -> Dict[str, Any]:
    """Stop active dictation in the agent's `/ds` dir and return clean spoken text."""
    binary = _require_bin(which)
    rdir = session_dir(cwd, session_id)
    current = inspect_dir(rdir, pid_alive=pid_alive, read_cmdline=read_cmdline)
    if current["active"] and current["mode"] == "meeting":
        raise CopilotConflict("active capture is a meeting, not dictation — use Meeting Copilot Stop")

    env = {**os.environ, "SET_COPILOT_DIR": str(rdir)}
    try:
        proc = run(
            [binary, "stop", "--print"],
            cwd=cwd,
            env=env,
            timeout=20.0,
        )
    except subprocess.TimeoutExpired as exc:
        logger.warning("copilot bridge: stop timed out for session %s", safe_session_slug(session_id))
        raw_out = exc.stdout.decode("utf-8", errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        recovered = clean_dictation_output(raw_out)
        raise CopilotError("set-copilot stop timed out", text=recovered) from exc
    except OSError as exc:
        logger.warning("copilot bridge: stop error (%s)", type(exc).__name__)
        raise CopilotError(f"could not run set-copilot stop ({type(exc).__name__})") from exc

    if proc.returncode != 0:
        detail = _short_error(proc.stderr or proc.stdout or f"exit {proc.returncode}")
        recovered = clean_dictation_output(proc.stdout or "")
        logger.warning("copilot bridge: stop exited %s", proc.returncode)
        raise CopilotError(f"set-copilot stop failed: {detail}", text=recovered)

    text = clean_dictation_output(proc.stdout or "")
    logger.info("copilot bridge: dictation stopped for session %s (%d chars)", safe_session_slug(session_id), len(text))
    return {"ok": True, "text": text, "empty": not bool(text)}


def meeting_command(
    action: str,
    *,
    mode: str = "default",
    wall: bool = True,
    mirror: bool = False,
) -> str:
    """Build the `/meeting-copilot` skill command for an agent terminal."""
    if action == "stop":
        return "/meeting-copilot stop"
    if action != "start":
        raise ValueError(f"unsupported meeting action: {action}")
    if mode not in _ALLOWED_MEETING_MODES:
        raise ValueError(f"unsupported meeting mode: {mode}")
    parts = ["/meeting-copilot", "start"]
    if mode == "lite":
        parts.append("--lite")
    elif mode == "zero":
        parts.append("--zero")
    if wall:
        parts.append("wall")
        if mirror:
            parts.append("mirror")
    return " ".join(parts)


def remote_mic_hint(wall: bool) -> str:
    """What a session must know when a browser on another device is its microphone.

    Without it a session took the virtual source for a fault and started a recording of its own,
    which counts as a dictation, so the browser was never connected.
    """
    hint = (
        "The person speaks into the microphone of another device: the dashboard feeds it into your capture "
        "by itself, within a second of its start, through a virtual source named set_remote_mic_*. That is "
        "expected, not a fault. Start the capture exactly as the skill says, as a full meeting capture, "
        "never microphone-only, and start no other recording."
    )
    if wall:
        hint += " Over Tailscale they open its page with the link in the dashboard's Meeting panel, without a tunnel."
    return hint


def _short_error(raw: str) -> str:
    lines = [ln.strip() for ln in (raw or "").splitlines() if ln.strip()]
    tail = lines[-1] if lines else "unknown error"
    return tail[:240]
