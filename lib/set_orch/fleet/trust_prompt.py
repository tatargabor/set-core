"""Detect and relay operator approval for startup folder-trust prompts (B-451).

Layer 1 (abstract). When a framework-started agent (`agy` or `claude`) launches
in a directory not yet trusted by its runtime, it stops before `SessionStart` on
an interactive trust prompt (`Do you trust the contents of this project?` /
`Do you trust the files in this folder?`). Because no session record or log
exists yet, plain log-based discovery reads it as `state="unknown"` and hides it
from `waiting-on-you` and `fleet/work`.

This module reads only the tail of the framework-held PTY ring buffer (for
agents with no session log yet) to surface the prompt honestly in Fleet, and
delivers the operator's explicit Fleet UI decision (`allow` or `deny`) through
the PTY under `takeover.terminal_lock` after re-verifying:
  1. the agent still has no session log and `state == "unknown"`,
  2. no decision was already delivered to this `(label, pid)`, and
  3. the trust menu is still at the tail of the terminal with a readable highlight.

Nothing is auto-approved and no runtime config file is mutated here.
"""

from __future__ import annotations

import base64
import logging
import re
import threading
import time
from typing import Any, Callable, Dict, Optional, Tuple

from . import takeover

logger = logging.getLogger(__name__)

_ANSI_RE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[^\[\]]")
_TAIL_LINES = 25
_NAV_PAUSE_S = 0.2
#: Suppress duplicate answers / stale re-detection for the same `(label, pid)` while the runtime boots.
_ANSWERED_TTL_S = 60.0

_YES_SELECTED_RE = re.compile(r"^[>❯▸]\s*(?:1\.\s*)?(?:Yes,\s*I trust this folder|Yes,\s*proceed)\s*$")
_YES_PLAIN_RE = re.compile(r"^(?:1\.\s*)?(?:Yes,\s*I trust this folder|Yes,\s*proceed)\s*$")
_NO_SELECTED_RE = re.compile(r"^[>❯▸]\s*(?:2\.\s*)?(?:No,\s*exit|No)\s*$")
_NO_PLAIN_RE = re.compile(r"^(?:2\.\s*)?(?:No,\s*exit|No)\s*$")

# Known status-bar / footer lines rendered BELOW the trust menu on the live `agy` TUI.
_ALLOWED_FOOTER_RE = re.compile(
    r"^(?:"
    r"↑/↓\s+Navigate.*|"
    r"Enter\s+to\s+confirm.*|"
    r"Gemini\b.*|"
    r"Claude\b.*|"
    r"auto\s*·.*|"
    r"Esc\s+to\s+cancel.*"
    r")$",
    re.IGNORECASE,
)

_ANSWERED_LOCK = threading.Lock()
#: label -> (pid, monotonic_ts)
_ANSWERED: Dict[str, Tuple[Optional[int], float]] = {}


class TrustPromptGone(RuntimeError):
    """Raised when a terminal is no longer standing at an unanswered startup folder-trust prompt."""


def strip_ansi(text: str) -> str:
    return _ANSI_RE.sub("", text)


def was_recently_answered(label: str, pid: Optional[int], *, now: Optional[float] = None) -> bool:
    """True when an approval/denial was already sent to this exact `(label, pid)` recently."""
    ts = time.monotonic() if now is None else now
    with _ANSWERED_LOCK:
        rec = _ANSWERED.get(label)
        if rec is None:
            return False
        rec_pid, rec_ts = rec
        if ts - rec_ts > _ANSWERED_TTL_S or (pid is not None and rec_pid is not None and rec_pid != pid):
            _ANSWERED.pop(label, None)
            return False
        return True


def _record_answered(label: str, pid: Optional[int], *, now: Optional[float] = None) -> None:
    ts = time.monotonic() if now is None else now
    with _ANSWERED_LOCK:
        _ANSWERED[label] = (pid, ts)


def clear_answered_for_tests() -> None:
    with _ANSWERED_LOCK:
        _ANSWERED.clear()


def parse_trust_prompt(raw: bytes | str) -> Optional[Dict[str, str]]:
    """Detect an active startup folder-trust prompt at the tail of a PTY buffer.

    Requires:
      - whole-line match on the trust question and both menu choices,
      - an unambiguous highlighted choice (`>` / `❯` / `▸`) so keystrokes can be chosen safely,
      - no non-footer content painted after the menu (so an already-answered prompt or
        running agent output printing these strings never matches).

    Measured live on Antigravity CLI (`agy`); Claude Code's whole-line menu shape is also
    supported when an explicit highlight marker is present.
    """
    if isinstance(raw, bytes):
        text = raw.decode("utf-8", errors="ignore")
    else:
        text = str(raw or "")
    if not text:
        return None
    cleaned = strip_ansi(text).replace("\r", "\n")
    lines = [line.strip() for line in cleaned.splitlines() if line.strip()]
    if not lines:
        return None
    tail = lines[-_TAIL_LINES:]

    # Find the LAST trust question line in the tail.
    q_idx = -1
    harness = ""
    prompt_text = ""
    for idx, line in enumerate(tail):
        if line == "Do you trust the contents of this project?":
            q_idx, harness, prompt_text = idx, "agy", line
        elif line in (
            "Do you trust the files in this folder?",
            "Quick safety check: Is this a project you created or one you trust?",
        ):
            q_idx, harness, prompt_text = idx, "claude", line
    if q_idx < 0:
        return None

    # Parse Yes / No menu lines strictly AFTER the question, with exact highlight detection.
    selected: Optional[str] = None
    yes_idx = -1
    no_idx = -1
    for idx in range(q_idx + 1, len(tail)):
        line = tail[idx]
        if _YES_SELECTED_RE.match(line):
            yes_idx = idx
            selected = "yes"
        elif _YES_PLAIN_RE.match(line) and yes_idx < 0:
            yes_idx = idx
        elif _NO_SELECTED_RE.match(line):
            no_idx = idx
            selected = "no"
        elif _NO_PLAIN_RE.match(line) and no_idx < 0:
            no_idx = idx

    if yes_idx < 0 or no_idx < 0 or selected is None:
        return None

    # Ensure nothing except known TUI footer/status lines was painted after the menu.
    menu_end = max(yes_idx, no_idx)
    for trailing in tail[menu_end + 1:]:
        if not _ALLOWED_FOOTER_RE.match(trailing):
            return None

    folder = ""
    if harness == "agy":
        for idx in range(q_idx - 1, -1, -1):
            line = tail[idx]
            if line.startswith("Accessing workspace:"):
                rest = line[len("Accessing workspace:"):].strip()
                if rest:
                    folder = rest
                elif idx + 1 < q_idx and tail[idx + 1].startswith("/"):
                    folder = tail[idx + 1]
                break
    else:
        for idx in range(q_idx - 1, -1, -1):
            line = tail[idx]
            if line.startswith("/") and " " not in line:
                folder = line
                break

    return {
        "harness": harness,
        "folder": folder,
        "prompt": prompt_text,
        "selected": selected,
    }


def detect_trust_prompt(
    label: str,
    *,
    client: Any = None,
    max_bytes: int = 4096,
    raise_owner_errors: bool = False,
) -> Optional[Dict[str, str]]:
    """Inspect a framework-held terminal's PTY tail for an active startup trust prompt."""
    if not label:
        return None
    if client is None:
        from .owner_client import OwnerClient
        client = OwnerClient()
    try:
        res = client.tail(label, max_bytes=max_bytes)
    except Exception as exc:  # noqa: BLE001
        if raise_owner_errors:
            raise
        logger.debug("fleet trust prompt: tail failed for %s (%s)", label, type(exc).__name__)
        return None
    b64 = res.get("data_b64") if isinstance(res, dict) else None
    if not isinstance(b64, str) or not b64:
        return None
    try:
        raw = base64.b64decode(b64)
    except Exception:  # noqa: BLE001
        return None
    return parse_trust_prompt(raw)


def approve_trust_prompt(
    label: str,
    decision: str = "allow",
    *,
    client: Any = None,
    sleep: Callable[[float], None] = time.sleep,
    verify_unstarted: Optional[Callable[[], Optional[int]]] = None,
) -> Dict[str, Any]:
    """Deliver an explicit operator trust decision (`allow` or `deny`) to a held terminal.

    Under `takeover.terminal_lock(label)`:
      1. Runs `verify_unstarted()` (when supplied) to confirm the agent still has no session
         log and `state == "unknown"`, returning its live pid.
      2. Refuses duplicate answers for the same `(label, pid)`.
      3. Re-reads the PTY tail (propagating owner outages so callers return 503, not 409)
         and verifies the active trust menu and its highlighted option.
      4. Sends the exact navigation + Enter keys needed for `decision` from `selected`.
    """
    if decision not in ("allow", "deny"):
        raise ValueError(f"unsupported trust decision {decision!r}")
    if client is None:
        from .owner_client import OwnerClient
        client = OwnerClient()
    with takeover.terminal_lock(label):
        pid: Optional[int] = None
        if verify_unstarted is not None:
            pid = verify_unstarted()
        if was_recently_answered(label, pid):
            raise TrustPromptGone("folder trust decision was already sent to this terminal")
        detected = detect_trust_prompt(label, client=client, raise_owner_errors=True)
        if detected is None:
            raise TrustPromptGone("terminal is no longer waiting at a folder trust prompt")
        selected = detected.get("selected")
        if selected not in ("yes", "no"):
            raise TrustPromptGone("cannot determine highlighted trust menu option")
        want = "yes" if decision == "allow" else "no"
        if selected == want:
            client.write(label, b"\r")
        elif want == "no":
            client.write(label, b"\x1b[B")
            sleep(_NAV_PAUSE_S)
            client.write(label, b"\r")
        else:
            client.write(label, b"\x1b[A")
            sleep(_NAV_PAUSE_S)
            client.write(label, b"\r")
        _record_answered(label, pid)
    logger.info("fleet trust prompt: operator %s for %s (%s)", decision, label, detected.get("harness"))
    return {
        "ok": True,
        "label": label,
        "decision": decision,
        "folder": detected.get("folder") or "",
        "harness": detected.get("harness") or "",
    }
