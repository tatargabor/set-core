"""Detect and relay operator approval for startup folder-trust prompts (B-451).

Layer 1 (abstract). When a framework-started agent (`agy` or `claude`) launches
in a directory not yet trusted by its runtime, it stops before `SessionStart` on
an interactive trust prompt (`Do you trust the contents of this project?` /
`Do you trust the files in this folder?`). Because no session record or log
exists yet, plain log-based discovery reads it as `state="unknown"` and hides it
from `waiting-on-you` and `fleet/work`.

This module reads only the tail of the framework-held PTY ring buffer (for
agents with no session log yet) to surface the prompt honestly in Fleet, and
delivers either:
  - an explicit operator Fleet UI decision (`allow` or `deny`), or
  - when explicitly opted in via `fleet.auto_trust_worktrees` (default off),
    automatic `allow` ONLY for git-verified worktrees owned by the current user
    whose registered parent project's main tree is already trusted by the same
    harness and whose runtime config/hook/plugin/skill/agent/command roots
    (`.mcp.json`, `.claude/settings*.json`, `.claude/hooks/`, `.claude/skills/`,
    `.claude/agents/`, `.claude/commands/`, `.claude/plugins/`, `.gemini/`,
    `.agents/`, `.agent/`, `_agents/`, `_agent/`) do not add, symlink, or diverge
    from the parent main tree.

Security boundaries to know before enabling `fleet.auto_trust_worktrees`:
  - Once approved through the prompt, the runtime itself persists that folder in
    its trust store (`~/.gemini/antigravity-cli/settings.json` or `~/.claude.json`),
    so it stays trusted even if the flag is later disabled.
  - Only files present in the worktree are compared (deleting a tracked config
    file, or editing project-local scripts *outside* those directories that a
    trusted parent's hooks invoke, is not blocked). Enable this flag only for
    projects whose worktrees are created from trusted local branches, not
    untrusted external forks or PRs.
  - This module never mutates runtime config files directly.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import re
import stat
import subprocess
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Set, Tuple, Union

from .. import local_config
from . import takeover

logger = logging.getLogger(__name__)

KEY_AUTO_TRUST_WORKTREES = "fleet.auto_trust_worktrees"
WORKTREE_TRUST_INTERVAL_SECONDS = 10.0
_WORKTREE_TRUST_INITIAL_DELAY_S = 3.0
_GIT_WORKTREE_TIMEOUT_S = 10.0
_MAX_GITFILE_BYTES = 4096
#: Single runtime hook/MCP config files that a worktree must not add or diverge from main tree (W2).
_RUNTIME_CONFIG_RELPATHS = (
    ".mcp.json",
    os.path.join(".claude", "settings.json"),
    os.path.join(".claude", "settings.local.json"),
)
#: Recursive runtime hook/plugin/skill/agent/command/customization directories for Claude Code & agy.
_RUNTIME_CONFIG_RELDIRS = (
    os.path.join(".claude", "hooks"),
    os.path.join(".claude", "skills"),
    os.path.join(".claude", "agents"),
    os.path.join(".claude", "commands"),
    os.path.join(".claude", "plugins"),
    ".gemini",
    ".agents",
    ".agent",
    "_agents",
    "_agent",
)
_FILE_DIVERGES = "worktree file diverges at "
_SKIP_LOG_LOCK = threading.Lock()
_SKIP_LOGGED: Dict[str, str] = {}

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
    r"Claude\s+Code\b.*|"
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
    with _SKIP_LOG_LOCK:
        _SKIP_LOGGED.clear()


def _log_skip_once(label: str, reason: str) -> None:
    """Log why a parked trust prompt was skipped for auto-approval once per `(label, reason)`."""
    with _SKIP_LOG_LOCK:
        if _SKIP_LOGGED.get(label) == reason:
            return
        _SKIP_LOGGED[label] = reason
    logger.info("fleet trust sweep: skipping %s (%s)", label, reason)


def skip_reason(label: str) -> Optional[str]:
    """Why the sweep last refused to approve this agent's prompt, or None when it did not look.

    Safe to type into another agent's terminal: a file name out of the worktree is the one part of
    a reason that whoever wrote the worktree chooses, so only the folder it lies in is named.
    """
    with _SKIP_LOG_LOCK:
        reason = _SKIP_LOGGED.get(label)
    # The marker can stand inside a longer reason: the re-check before an approval adds its own words.
    head, found, rel = (reason or "").partition(_FILE_DIVERGES)
    if found:
        folder = next((d for d in _RUNTIME_CONFIG_RELDIRS if rel.startswith(d + os.sep)), "its runtime config")
        return f"{head}a file under {folder} differs from the main checkout"
    return reason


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
    # Refuse if both options appear highlighted (ambiguous repaint / S3).
    yes_selected = False
    no_selected = False
    yes_idx = -1
    no_idx = -1
    for idx in range(q_idx + 1, len(tail)):
        line = tail[idx]
        if _YES_SELECTED_RE.match(line):
            yes_idx = idx
            yes_selected = True
        elif _YES_PLAIN_RE.match(line) and yes_idx < 0:
            yes_idx = idx
        elif _NO_SELECTED_RE.match(line):
            no_idx = idx
            no_selected = True
        elif _NO_PLAIN_RE.match(line) and no_idx < 0:
            no_idx = idx

    if yes_idx < 0 or no_idx < 0 or yes_selected == no_selected:
        return None
    selected = "yes" if yes_selected else "no"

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
    expected_folder: Optional[str] = None,
    source: str = "operator",
    require_selected_match: bool = False,
) -> Dict[str, Any]:
    """Deliver a trust decision (`allow` or `deny`) to a held terminal under `takeover.terminal_lock`.

    Under `takeover.terminal_lock(label)`:
      1. Runs `verify_unstarted()` (when supplied) to confirm the agent still has no session
         log, no session id, and `state == "unknown"`, returning its live pid.
      2. Refuses duplicate answers for the same `(label, pid)`.
      3. Re-reads the PTY tail (propagating owner outages so callers return 503, not 409)
         and verifies the active trust menu, its highlighted option, and (when supplied)
         that the prompt's folder still matches `expected_folder`.
      4. When `require_selected_match=True` (used by automatic worktree inheritance), refuses
         unless the desired option is already highlighted (never moves off a user-selected No).
      5. Sends the exact navigation + Enter keys needed for `decision` from `selected`.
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
        if expected_folder is not None:
            prompt_folder = detected.get("folder") or ""
            if not prompt_folder or os.path.realpath(prompt_folder) != os.path.realpath(expected_folder):
                raise TrustPromptGone("trust prompt folder no longer matches expected worktree")
        selected = detected.get("selected")
        if selected not in ("yes", "no"):
            raise TrustPromptGone("cannot determine highlighted trust menu option")
        want = "yes" if decision == "allow" else "no"
        if require_selected_match and selected != want:
            raise TrustPromptGone("trust menu highlight does not match automatic decision")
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
    logger.info("fleet trust prompt: %s %s for %s (%s)", source, decision, label, detected.get("harness"))
    return {
        "ok": True,
        "label": label,
        "decision": decision,
        "source": source,
        "folder": detected.get("folder") or "",
        "harness": detected.get("harness") or "",
    }


# --------------------------------------------------------------------------- #
# Opt-in worktree trust inheritance (B-451)
# --------------------------------------------------------------------------- #

def auto_trust_policy(get: Callable[..., Any] = local_config.get) -> Optional[Union[str, Set[str]]]:
    """Read `fleet.auto_trust_worktrees`. Fail-closed: returns `"all"`, a non-empty set of
    registered project names, or `None` (disabled).

    Default is disabled (`None`) so public installations never auto-approve folder trust
    without explicit operator authorization.
    """
    raw = get(KEY_AUTO_TRUST_WORKTREES, default=None)
    if raw is None or raw is False:
        return None
    if raw is True:
        return "all"
    if isinstance(raw, (list, tuple, set)):
        names = {str(x).strip() for x in raw if isinstance(x, str) and x.strip()}
        return names or None
    if isinstance(raw, str):
        word = raw.strip()
        low = word.lower()
        if not low or low in ("false", "0", "off", "no"):
            return None
        if low in ("true", "1", "on", "yes", "all"):
            return "all"
        if word.startswith("["):
            try:
                parsed = json.loads(word)
            except ValueError:
                logger.warning("fleet trust prompt: invalid JSON in %s; disabled", KEY_AUTO_TRUST_WORKTREES)
                return None
            if isinstance(parsed, list):
                names = {str(x).strip() for x in parsed if isinstance(x, str) and x.strip()}
                return names or None
        logger.warning("fleet trust prompt: unrecognised value for %s; disabled", KEY_AUTO_TRUST_WORKTREES)
        return None
    logger.warning("fleet trust prompt: unsupported type for %s; disabled", KEY_AUTO_TRUST_WORKTREES)
    return None


def _clean_git_env() -> Dict[str, str]:
    """Strip inherited `GIT_*` variables so `git -C` cannot be redirected (S1)."""
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def _parse_porcelain_worktrees(raw: bytes | str, *, nul_delimited: bool) -> List[Dict[str, Any]]:
    """Parse `git worktree list --porcelain [-z]` into stanza dicts `{path, prunable}`."""
    if isinstance(raw, bytes):
        text = raw.decode("utf-8", errors="strict")
    else:
        text = raw
    tokens = text.split("\0") if nul_delimited else [line.rstrip("\r") for line in text.split("\n")]
    stanzas: List[Dict[str, Any]] = []
    cur: Dict[str, Any] = {}
    for token in tokens:
        if token == "":
            if cur.get("path"):
                stanzas.append(cur)
            cur = {}
            continue
        if token.startswith("worktree "):
            cur["path"] = token[len("worktree "):]
        elif token == "prunable" or token.startswith("prunable "):
            cur["prunable"] = True
    if cur.get("path"):
        stanzas.append(cur)
    return stanzas


def _bidirectional_worktree_gitlink_ok(real_folder: str, real_root: str) -> bool:
    """Confirm `<folder>/.git` is a regular file pointing into `<root>/.git/worktrees/<id>`
    whose `gitdir` file points back to `<folder>/.git` (C1).

    Prevents a deleted-then-recreated directory or git clone at an old worktree path from
    masquerading as a live linked worktree. Reads plain text only; never invokes git in `folder`.
    """
    folder_git = os.path.join(real_folder, ".git")
    try:
        st = os.lstat(folder_git)
    except OSError:
        return False
    if not stat.S_ISREG(st.st_mode) or st.st_size <= 0 or st.st_size > _MAX_GITFILE_BYTES:
        return False
    try:
        with open(folder_git, encoding="utf-8") as fh:
            first_line = fh.readline().rstrip("\r\n")
    except (OSError, UnicodeDecodeError):
        return False
    if not first_line.startswith("gitdir:"):
        return False
    target = first_line[len("gitdir:"):].strip()
    if not target:
        return False
    if not os.path.isabs(target):
        target = os.path.join(real_folder, target)
    real_gitdir = os.path.realpath(target)
    real_worktrees_dir = os.path.realpath(os.path.join(real_root, ".git", "worktrees"))
    if not os.path.isdir(real_worktrees_dir) or os.path.dirname(real_gitdir) != real_worktrees_dir:
        return False
    back_file = os.path.join(real_gitdir, "gitdir")
    try:
        back_st = os.lstat(back_file)
        if not stat.S_ISREG(back_st.st_mode) or back_st.st_size > _MAX_GITFILE_BYTES:
            return False
        with open(back_file, encoding="utf-8") as fh:
            back_target = fh.readline().rstrip("\r\n").strip()
    except (OSError, UnicodeDecodeError):
        return False
    if not back_target:
        return False
    if not os.path.isabs(back_target):
        back_target = os.path.join(real_gitdir, back_target)
    return os.path.realpath(back_target) == os.path.realpath(folder_git)


def _regular_files_identical(wt_path: str, main_path: str) -> bool:
    """True iff both paths are non-symlink regular files with identical byte contents."""
    try:
        wt_st = os.lstat(wt_path)
        main_st = os.lstat(main_path)
    except OSError:
        return False
    if not (stat.S_ISREG(wt_st.st_mode) and stat.S_ISREG(main_st.st_mode)):
        return False
    if wt_st.st_size != main_st.st_size:
        return False
    try:
        with open(wt_path, "rb") as wf, open(main_path, "rb") as mf:
            return wf.read() == mf.read()
    except OSError:
        return False


def _gitlink_parent_root(folder: str) -> Optional[str]:
    """Best-effort hint: read `<folder>/.git` (`gitdir: <parent>/.git/worktrees/<id>`) to prioritize
    the matching registered project without invoking git on unrelated projects (Issue 3).

    This is purely a candidate-ordering hint; security still rests on `_verify_worktree_of`.
    """
    if not folder or not os.path.isdir(folder):
        return None
    real_folder = os.path.realpath(folder)
    folder_git = os.path.join(real_folder, ".git")
    try:
        st = os.lstat(folder_git)
        if not stat.S_ISREG(st.st_mode) or st.st_size <= 0 or st.st_size > _MAX_GITFILE_BYTES:
            return None
        with open(folder_git, encoding="utf-8") as fh:
            first_line = fh.readline().rstrip("\r\n")
    except (OSError, UnicodeDecodeError):
        return None
    if not first_line.startswith("gitdir:"):
        return None
    target = first_line[len("gitdir:"):].strip()
    if not target:
        return None
    if not os.path.isabs(target):
        target = os.path.join(real_folder, target)
    real_gitdir = os.path.realpath(target)
    worktrees_dir = os.path.dirname(real_gitdir)
    if os.path.basename(worktrees_dir) != "worktrees":
        return None
    dot_git = os.path.dirname(worktrees_dir)
    if os.path.basename(dot_git) != ".git":
        return None
    parent = os.path.dirname(dot_git)
    return os.path.realpath(parent) if parent and os.path.isdir(parent) else None


def _has_symlink_ancestor(base_dir: str, rel_path: str) -> bool:
    """True if any path component of `rel_path` inside `base_dir` is a symlink (Issue 2)."""
    parts = [p for p in rel_path.split(os.sep) if p and p != "."]
    cur = base_dir
    for part in parts:
        cur = os.path.join(cur, part)
        if os.path.islink(cur):
            return True
    return False


def _worktree_runtime_configs_match_main(real_folder: str, real_root: str) -> Tuple[bool, str]:
    """`(True, "")` iff `folder` does not add, symlink, or modify runtime config/hook/plugin files
    relative to `root`; else `(False, reason)`.

    Covers single config files (`.mcp.json`, `.claude/settings*.json`) AND recursive
    hook/skill/agent/command/plugin/customization directories for both Claude Code
    (`.claude/hooks/`, `.claude/skills/`, `.claude/agents/`, `.claude/commands/`, `.claude/plugins/`)
    and Antigravity CLI (`.gemini/`, `.agents/`, `.agent/`, `_agents/`, `_agent/`).
    Any symlinked ancestor or file, unlistable directory, or extra/modified file fails closed.
    """
    for rel in _RUNTIME_CONFIG_RELPATHS:
        if _has_symlink_ancestor(real_folder, rel):
            return False, f"symlink in config path {rel}"
        wt_path = os.path.join(real_folder, rel)
        if not os.path.lexists(wt_path):
            continue
        if not _regular_files_identical(wt_path, os.path.join(real_root, rel)):
            return False, f"worktree config diverges at {rel}"

    def _raise_walk(exc: OSError) -> None:
        raise exc

    for rel_dir in _RUNTIME_CONFIG_RELDIRS:
        if _has_symlink_ancestor(real_folder, rel_dir):
            return False, f"symlink in config dir {rel_dir}"
        wt_dir = os.path.join(real_folder, rel_dir)
        if not os.path.lexists(wt_dir):
            continue
        try:
            dir_st = os.lstat(wt_dir)
        except OSError:
            return False, f"cannot stat config dir {rel_dir}"
        if not stat.S_ISDIR(dir_st.st_mode):
            return False, f"config root {rel_dir} is not a directory"
        try:
            for cur_root, dirs, files in os.walk(wt_dir, followlinks=False, onerror=_raise_walk):
                rel_cur = os.path.relpath(cur_root, real_folder)
                for d in dirs:
                    if os.path.islink(os.path.join(cur_root, d)):
                        return False, f"symlink directory under {rel_dir}"
                for fname in files:
                    wt_file = os.path.join(cur_root, fname)
                    rel_file = os.path.join(rel_cur, fname)
                    if not _regular_files_identical(wt_file, os.path.join(real_root, rel_file)):
                        return False, f"{_FILE_DIVERGES}{rel_file}"
        except OSError:
            return False, f"unreadable config dir {rel_dir}"
    return True, ""


def _verify_worktree_of(
    folder: str,
    project_root: str,
    *,
    runner: Callable[..., Any] = subprocess.run,
) -> Tuple[bool, str]:
    """`(True, "")` iff `folder` is a live, current-user-owned linked git worktree of main tree
    `project_root` with matching runtime configs; else `(False, reason)`."""
    if not folder or not project_root:
        return False, "empty folder or project root"
    if not (os.path.isdir(folder) and os.path.isdir(project_root)):
        return False, "folder or project root does not exist"
    real_folder = os.path.realpath(folder)
    real_root = os.path.realpath(project_root)
    if real_folder == real_root:
        return False, "folder is main project root, not a worktree"
    try:
        if os.stat(real_folder).st_uid != os.geteuid():
            return False, "worktree folder is not owned by current user"
    except OSError:
        return False, "cannot stat worktree folder"
    nul_delimited = True
    try:
        done = runner(
            ["git", "-C", real_root, "worktree", "list", "--porcelain", "-z"],
            capture_output=True,
            timeout=_GIT_WORKTREE_TIMEOUT_S,
            env=_clean_git_env(),
        )
        # Git < 2.36 (e.g. Ubuntu 22.04 git 2.34.1) exits 129 for `-z` on `worktree list`.
        if getattr(done, "returncode", 1) == 129:
            if "\n" in real_folder or "\n" in real_root:
                return False, "newline in path unsupported without git -z"
            nul_delimited = False
            done = runner(
                ["git", "-C", real_root, "worktree", "list", "--porcelain"],
                capture_output=True,
                timeout=_GIT_WORKTREE_TIMEOUT_S,
                env=_clean_git_env(),
            )
    except (OSError, subprocess.SubprocessError) as exc:
        return False, f"git worktree list failed ({type(exc).__name__})"
    if getattr(done, "returncode", 1) != 0:
        return False, f"git worktree list exited {getattr(done, 'returncode', '?')}"
    try:
        stanzas = _parse_porcelain_worktrees(getattr(done, "stdout", b"") or b"", nul_delimited=nul_delimited)
    except (ValueError, UnicodeDecodeError):
        return False, "git worktree list output unparseable"
    if not stanzas:
        return False, "git worktree list empty"
    # W1: `real_root` must be the main worktree (first entry), never a subfolder or linked worktree.
    if os.path.realpath(stanzas[0]["path"]) != real_root:
        return False, "project root is not git main worktree"
    matched = None
    for stanza in stanzas[1:]:
        if os.path.realpath(stanza["path"]) == real_folder:
            matched = stanza
            break
    if matched is None:
        return False, "folder not registered as linked worktree"
    if matched.get("prunable"):
        return False, "worktree registration is prunable"
    if not _bidirectional_worktree_gitlink_ok(real_folder, real_root):
        return False, "bidirectional worktree .git link verification failed"
    return _worktree_runtime_configs_match_main(real_folder, real_root)


def is_verified_worktree_of(
    folder: str,
    project_root: str,
    *,
    runner: Callable[..., Any] = subprocess.run,
) -> bool:
    """True iff `folder` is a live, current-user-owned linked git worktree of main tree `project_root`."""
    ok, _ = _verify_worktree_of(folder, project_root, runner=runner)
    return ok


def _worktree_trust_match(
    folder: str,
    *,
    harness: str,
    agent_cwd: Optional[str],
    projects: List[Dict[str, Any]],
    agent_harness: Optional[str] = None,
    hint_project: Optional[str] = None,
    get: Callable[..., Any] = local_config.get,
    trusted: Optional[Callable[..., Optional[bool]]] = None,
    runner: Callable[..., Any] = subprocess.run,
) -> Tuple[Optional[Tuple[str, str]], str]:
    """Return `((project_name, project_root), "")` if `folder` may inherit trust, else `(None, reason)`."""
    policy = auto_trust_policy(get)
    if policy is None:
        return None, "policy disabled"
    if not folder or not agent_cwd:
        return None, "missing folder or agent cwd"
    if os.path.realpath(folder) != os.path.realpath(agent_cwd):
        return None, "prompt folder does not match agent cwd"
    if harness not in ("agy", "claude"):
        return None, f"unsupported harness {harness!r}"
    if agent_harness is not None and agent_harness != harness:
        return None, "agent harness does not match prompt harness"
    if trusted is None:
        from . import desk as fleet_desk
        trusted = fleet_desk.trusted_by_runtime

    candidates: List[Dict[str, Any]] = []
    for p in projects:
        if not isinstance(p, dict) or p.get("archived"):
            continue
        name = p.get("name")
        root = p.get("path") or p.get("root")
        if not (isinstance(name, str) and name and isinstance(root, str) and root):
            continue
        if policy != "all" and name not in policy:
            continue
        candidates.append({"name": name, "root": root, "real_root": os.path.realpath(root)})

    # S1: bidirectional `.git` link verification requires `<folder>/.git` to point into
    # `<parent>/.git/worktrees/<id>`, so only registered projects matching `hint_root` can ever
    # pass. Filtering early avoids running `git` on unrelated projects every 10 s on a refusal.
    hint_root = _gitlink_parent_root(folder)
    if not hint_root:
        return None, "folder has no linked worktree .git pointer"
    candidates = [c for c in candidates if c["real_root"] == hint_root]
    if not candidates:
        return None, "worktree parent project is not registered or not allowed by policy"

    for item in candidates:
        ok, why = _verify_worktree_of(folder, item["root"], runner=runner)
        if not ok:
            return None, why
        if trusted(item["root"], harness=harness) is True:
            return (item["name"], item["root"]), ""
        return None, f"parent project {item['name']} is not trusted by {harness}"
    return None, "no matching registered project"


def worktree_trust_owner(
    folder: str,
    *,
    harness: str,
    agent_cwd: Optional[str],
    projects: List[Dict[str, Any]],
    agent_harness: Optional[str] = None,
    hint_project: Optional[str] = None,
    get: Callable[..., Any] = local_config.get,
    trusted: Optional[Callable[..., Optional[bool]]] = None,
    runner: Callable[..., Any] = subprocess.run,
) -> Optional[str]:
    """Return the trusted parent project name if `folder` may inherit trust, else `None`."""
    match, _ = _worktree_trust_match(
        folder,
        harness=harness,
        agent_cwd=agent_cwd,
        projects=projects,
        agent_harness=agent_harness,
        hint_project=hint_project,
        get=get,
        trusted=trusted,
        runner=runner,
    )
    return match[0] if match is not None else None


def sweep_worktree_trust(
    *,
    get: Callable[..., Any] = local_config.get,
    client: Any = None,
    discover_one: Optional[Callable[[int], Any]] = None,
    state_reader: Optional[Callable[..., Any]] = None,
    projects: Optional[Callable[[], List[Dict[str, Any]]]] = None,
    trusted: Optional[Callable[..., Optional[bool]]] = None,
    off_agents: Optional[Callable[[], Set[str]]] = None,
    runner: Callable[..., Any] = subprocess.run,
    sleep: Callable[[float], None] = time.sleep,
) -> Dict[str, Any]:
    """Auto-approve startup folder-trust prompts for verified worktrees of already-trusted projects."""
    policy = auto_trust_policy(get)
    if policy is None:
        with _SKIP_LOG_LOCK:
            _SKIP_LOGGED.clear()  # nobody looks any more, so no reason holds for the next prompt
        return {"enabled": False, "approved": [], "skipped": [], "reasons": {}}
    if client is None:
        from .owner_client import OwnerClient
        client = OwnerClient()
    if discover_one is None:
        from . import discovery as fleet_discovery
        discover_one = fleet_discovery.discover_agent
    if state_reader is None:
        from . import state as fleet_state
        state_reader = fleet_state.read_state
    if projects is None:
        from ..project_registry import load_projects
        projects = load_projects
    if trusted is None:
        from . import desk as fleet_desk
        trusted = fleet_desk.trusted_by_runtime
    if off_agents is None:
        from . import auto_answer as fleet_auto_answer
        off_agents = fleet_auto_answer.off_agents

    try:
        held_rows = client.list_agents()
    except Exception as exc:  # noqa: BLE001
        logger.debug("fleet trust sweep: owner list failed (%s)", type(exc).__name__)
        return {"enabled": True, "approved": [], "skipped": [], "reasons": {}, "unmeasured": True}

    owned_by_pid: Dict[int, Dict[str, Any]] = {}
    for row in held_rows:
        if isinstance(row, dict) and isinstance(row.get("pid"), int) and isinstance(row.get("label"), str) and row["label"]:
            owned_by_pid[int(row["pid"])] = row
    if not owned_by_pid:
        return {"enabled": True, "approved": [], "skipped": [], "reasons": {}}

    registered: Optional[List[Dict[str, Any]]] = None
    off_set: Optional[Set[str]] = None
    approved: List[str] = []
    skipped: List[str] = []
    reasons: Dict[str, str] = {}

    # S7: inspect only owned pids via discover_one instead of scanning the entire host process table.
    for pid, row in owned_by_pid.items():
        lbl = str(row["label"])
        agent = discover_one(pid)
        if agent is None or agent.session_log is not None or getattr(agent, "session_id", None) is not None:
            continue
        st = state_reader(agent.session_log, record=agent.record)
        if st.state != "unknown":
            continue
        if was_recently_answered(lbl, agent.pid):
            continue
        if off_set is None:
            off_set = set(off_agents())
        if f"label:{lbl}" in off_set:
            reason = "auto-answer off for agent"
            _log_skip_once(lbl, reason)
            skipped.append(lbl)
            reasons[lbl] = reason
            continue
        tp = detect_trust_prompt(lbl, client=client)
        if tp is None:
            continue
        if registered is None:
            registered = projects()
        hint_project = row.get("project") if isinstance(row.get("project"), str) else agent.project_name
        match, match_reason = _worktree_trust_match(
            tp.get("folder") or "",
            harness=tp.get("harness") or "",
            agent_cwd=agent.cwd,
            projects=registered,
            agent_harness=getattr(agent, "harness", None),
            hint_project=hint_project,
            get=get,
            trusted=trusted,
            runner=runner,
        )
        if match is None:
            _log_skip_once(lbl, match_reason)
            skipped.append(lbl)
            reasons[lbl] = match_reason
            continue

        owner_project, owner_root = match
        expected_folder = tp.get("folder") or ""
        expected_pid = agent.pid
        expected_harness = tp.get("harness") or ""

        def _verify(
            lbl_in: str = lbl,
            pid_in: int = expected_pid,
            folder_in: str = expected_folder,
            harness_in: str = expected_harness,
            owner_in: str = owner_project,
            root_in: str = owner_root,
        ) -> int:
            # S5 + Finding 5: re-check policy, off_agents, agent state, worktree integrity,
            # config match, and parent trust inside the lock to narrow the TOCTOU window.
            fresh_policy = auto_trust_policy(get)
            if fresh_policy is None or (fresh_policy != "all" and owner_in not in fresh_policy):
                raise TrustPromptGone("worktree auto-trust disabled before approval")
            if f"label:{lbl_in}" in set(off_agents()):
                raise TrustPromptGone("agent opted out of auto-answer before approval")
            fresh_held = client.list_agents()
            held_match = next((r for r in fresh_held if isinstance(r, dict) and r.get("label") == lbl_in), None)
            if not held_match or held_match.get("pid") != pid_in:
                raise TrustPromptGone("held terminal pid changed before auto-approval")
            fresh_agent = discover_one(pid_in)
            if (fresh_agent is None or fresh_agent.session_log is not None
                    or getattr(fresh_agent, "session_id", None) is not None):
                raise TrustPromptGone("agent already started or exited")
            if getattr(fresh_agent, "harness", None) != harness_in:
                raise TrustPromptGone("agent harness does not match prompt")
            fresh_st = state_reader(fresh_agent.session_log, record=fresh_agent.record)
            if fresh_st.state != "unknown":
                raise TrustPromptGone("agent left startup state")
            if not fresh_agent.cwd or os.path.realpath(fresh_agent.cwd) != os.path.realpath(folder_in):
                raise TrustPromptGone("agent cwd no longer matches worktree")
            ok_wt, wt_why = _verify_worktree_of(folder_in, root_in, runner=runner)
            if not ok_wt:
                raise TrustPromptGone(f"worktree re-verification failed: {wt_why}")
            if trusted(root_in, harness=harness_in) is not True:
                raise TrustPromptGone("parent project is no longer trusted by this harness")
            return pid_in

        try:
            approve_trust_prompt(
                lbl,
                "allow",
                client=client,
                sleep=sleep,
                verify_unstarted=_verify,
                expected_folder=expected_folder,
                source="worktree-sweep",
                require_selected_match=True,
            )
            with _SKIP_LOG_LOCK:
                _SKIP_LOGGED.pop(lbl, None)
            approved.append(lbl)
            logger.info(
                "fleet trust sweep: auto-approved verified worktree for %s (project=%s, harness=%s)",
                lbl, owner_project, expected_harness,
            )
        except TrustPromptGone as exc:
            reason = str(exc)
            _log_skip_once(lbl, reason)
            skipped.append(lbl)
            reasons[lbl] = reason
        except Exception as exc:  # noqa: BLE001
            reason = f"auto-approve raised {type(exc).__name__}"
            _log_skip_once(lbl, reason)
            skipped.append(lbl)
            reasons[lbl] = reason

    return {"enabled": True, "approved": approved, "skipped": skipped, "reasons": reasons}


async def worktree_trust_loop(interval: float = WORKTREE_TRUST_INTERVAL_SECONDS) -> None:
    """Periodic lifespan carrier for `sweep_worktree_trust`."""
    await asyncio.sleep(_WORKTREE_TRUST_INITIAL_DELAY_S)
    while True:
        try:
            await asyncio.to_thread(sweep_worktree_trust)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.warning("fleet trust sweep: a round failed (%s)", type(exc).__name__)
        await asyncio.sleep(interval)
