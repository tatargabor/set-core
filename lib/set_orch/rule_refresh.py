"""Deliver a changed instruction file to a session that is already running (change rule-refresh-hook).

Claude Code loads CLAUDE.md and the always-loaded rules when a session starts. A session that
started before an edit keeps the old text until it is cleared or restarted. This module is the
logic behind `bin/set-hook-rule-refresh`, wired for three events. SessionStart and UserPromptSubmit run
that program; the PostToolUse leg runs through `bin/set-hook-post-tool` (change post-tool-hook-entry), which
calls `handle` below in the same process as the read-run hook, and the standalone program still works:

- SessionStart: record a baseline (path, stat, hash, text) of every always-loaded instruction file.
- PostToolUse and UserPromptSubmit: compare with the baseline; on a change emit the change as
  `hookSpecificOutput.additionalContext` and update the baseline, so a change is delivered once.

Which files count as always-loaded reuses `set_doctor.start_load.frontmatter_keys` (imported only
when a rescan reads a rule's frontmatter): a rule whose frontmatter has a `paths` key loads lazily
by itself and is not tracked.

Context delivery (verified against the hooks reference, 2026-12-06): plain stdout is added as
context for UserPromptSubmit and SessionStart, but the page is silent on PostToolUse, so every
event here uses the documented JSON form `{"hookSpecificOutput": {"hookEventName": <event>,
"additionalContext": <text>}}`. A string is capped at 10 000 characters by Claude Code (a longer
one is moved to a file), hence MAX_DELIVERED_CHARS stays below that.

Baseline files (under the user's state dir, never in a project; dir 0700, files 0600):
  <session>[--<agent>].json   index: project, per-file label, mtime, size, hash (no text)
  <session>.text              the stored text of each tracked file (not written for a subagent)
  <session>.scan              the time of the last directory listing — kept OUT of the index so the
                              no-change path never rewrites the index (a stale rewrite could undo a
                              delivery)
  <session>.lock              held non-blocking while a change is computed and delivered; a busy
                              lock means "the next call delivers", never a wait

The no-change path needs only the stdlib: it reads the small index, stats the recorded files and
compares. `set_doctor` and `difflib` load only when something differs or a listing is due.

Subagents share the parent's session id and carry an `agent_id`; each gets its own baseline that
stores hashes only, so a changed file is announced to a subagent as "re-read <path>". Subagent
baselines are pruned after 24 hours.

Known limit (kept in step by `bin/set-hook-post-tool`, which checks the switch before loading this
module, and by a parity test): the per-project kill switch (`rule_refresh off`) is looked up by the project
directory's NAME, so a git worktree with another directory name ignores a value set for its main
project. Set it machine-wide, through `SETCORE_RULE_REFRESH`, or for the worktree's own name.

Never blocks: every exception is swallowed, no output on any error.
"""
from __future__ import annotations

import json
import os
import sys
import time
from typing import Dict, List, Optional, Tuple

MAX_FILE_BYTES = 200 * 1024
#: Claude Code truncates an additionalContext string at 10 000 characters, so stay under it.
MAX_DELIVERED_CHARS = 9500
RESCAN_SECONDS = 20.0
#: Room kept for the "re-read these" line when the delivered text is cut.
TRAILER_RESERVE = 600
STALE_BASELINE_SECONDS = 14 * 24 * 3600
STALE_AGENT_SECONDS = 24 * 3600
KILL_KEY = "rule_refresh"
USER_LABEL = "~/.claude/CLAUDE.md"
EDIT_TOOLS = ("Edit", "Write", "MultiEdit")

HEADER = (
    "Automatic notice from the rule-refresh hook: an always-loaded instruction file changed while "
    "this session was running. The text below REPLACES what this session loaded at its start for "
    "that file; follow it from now on."
)


def state_dir(env=None) -> str:
    env = os.environ if env is None else env
    base = env.get("XDG_STATE_HOME") or os.path.join(env.get("HOME") or os.path.expanduser("~"), ".local", "state")
    return os.path.join(base, "set-core", "rule-refresh")


def _safe(part: str) -> str:
    return "".join(c if (c.isascii() and (c.isalnum() or c in "._-")) else "_" for c in part)[:120] or "x"


def baseline_path(session_id: str, agent_id: str = "", directory=None) -> str:
    """The index file of a baseline. The sidecars share its stem."""
    name = _safe(session_id) + (("--" + _safe(agent_id)) if agent_id else "")
    return os.path.join(str(directory or state_dir()), name + ".json")


def _stem(path: str) -> str:
    return path[:-5] if path.endswith(".json") else path


# ── private file writes ───────────────────────────────────────────────────────────────────────

def _ensure_dir(directory: str) -> None:
    os.makedirs(directory, mode=0o700, exist_ok=True)
    os.chmod(directory, 0o700)


def _write_private(path: str, data: str) -> None:
    tmp = f"{path}.{os.getpid()}.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(data)
    os.replace(tmp, path)


def _read_json(path: str):
    try:
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return None


def load_index(path: str) -> Optional[dict]:
    data = _read_json(path)
    if not isinstance(data, dict) or not isinstance(data.get("files"), dict):
        return None
    return data


def load_texts(path: str) -> Dict[str, str]:
    data = _read_json(_stem(path) + ".text")
    return data if isinstance(data, dict) else {}


def save_baseline(path: str, index: dict, texts: Optional[Dict[str, str]]) -> None:
    _ensure_dir(os.path.dirname(path))
    if texts is not None:
        _write_private(_stem(path) + ".text", json.dumps(texts))
    _write_private(path, json.dumps(index))


def read_scan(path: str) -> float:
    try:
        with open(_stem(path) + ".scan", encoding="utf-8") as handle:
            return float(handle.read().strip())
    except (OSError, ValueError):
        return 0.0


def write_scan(path: str, now: float) -> None:
    _ensure_dir(os.path.dirname(path))
    _write_private(_stem(path) + ".scan", repr(now))


def _prune_stale(directory: str, now: float) -> None:
    try:
        for name in os.listdir(directory):
            full = os.path.join(directory, name)
            limit = STALE_AGENT_SECONDS if "--" in name else STALE_BASELINE_SECONDS
            if now - os.stat(full).st_mtime > limit:
                os.unlink(full)
    except OSError:
        pass


# ── which files are tracked ───────────────────────────────────────────────────────────────────

def _frontmatter_scoped(path: str) -> bool:
    """True when the rule's frontmatter has a `paths:` key (lazy rule, not tracked)."""
    from set_doctor.start_load import frontmatter_keys

    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            head = handle.read(4096)
    except OSError:
        return True
    return "paths" in frontmatter_keys(head)


def _within(path: str, root: str) -> bool:
    return path == root or path.startswith(root.rstrip(os.sep) + os.sep)


def _link_ok(path: str, roots: Tuple[str, ...]) -> bool:
    """A symlink is tracked only when it resolves inside the project or the home's .claude."""
    if not os.path.islink(path):
        return True
    real = os.path.realpath(path)
    return any(_within(real, root) for root in roots)


def tracked_files(project: str, home: str, known: Optional[dict] = None) -> Dict[str, str]:
    """{absolute path: display label} of the always-loaded instruction files that exist now.

    `known` is the baseline's file map: a rule whose stat is unchanged is not re-read for its frontmatter."""
    roots = (os.path.realpath(project), os.path.realpath(os.path.join(home, ".claude")))
    found: Dict[str, str] = {}
    for rel in ("CLAUDE.md", "CLAUDE.local.md", os.path.join(".claude", "CLAUDE.md")):
        path = os.path.join(project, rel)
        if os.path.isfile(path) and _link_ok(path, roots):
            found[path] = rel
    for root, _dirs, names in os.walk(os.path.join(project, ".claude", "rules")):
        for name in names:
            if not name.endswith(".md"):
                continue
            path = os.path.join(root, name)
            if not _link_ok(path, roots):
                continue
            prev = known.get(path) if known else None
            if not (prev and _stat_changed(path, prev) is False) and _frontmatter_scoped(path):
                continue
            found[path] = os.path.relpath(path, project)
    user = os.path.join(home, ".claude", "CLAUDE.md")
    if os.path.isfile(user):
        found[user] = USER_LABEL
    return found


# ── baseline ──────────────────────────────────────────────────────────────────────────────────

def _sha256(raw: bytes) -> str:
    import hashlib
    return hashlib.sha256(raw).hexdigest()


def _entry(path: str, label: str, keep_text: bool = True) -> Optional[Tuple[dict, Optional[str]]]:
    """(index entry, text or None) for a file, or None when unreadable."""
    try:
        st = os.stat(path)
        with open(path, "rb") as handle:
            raw = handle.read(MAX_FILE_BYTES + 1)
    except OSError:
        return None
    too_large = len(raw) > MAX_FILE_BYTES
    entry = {
        "label": label, "mtime_ns": st.st_mtime_ns, "size": st.st_size,
        "hash": _sha256(raw) if not too_large else f"large-{st.st_size}-{st.st_mtime_ns}",
        "too_large": too_large,
    }
    text = None if too_large else raw.decode("utf-8", errors="replace")
    return entry, (text if keep_text else None)


def build_baseline(project: str, home: str, keep_text: bool = True,
                   listing: Optional[Dict[str, str]] = None) -> Tuple[dict, Dict[str, str]]:
    files: Dict[str, dict] = {}
    texts: Dict[str, str] = {}
    for path, label in (tracked_files(project, home) if listing is None else listing).items():
        got = _entry(path, label, keep_text)
        if got:
            files[path] = got[0]
            if got[1] is not None:
                texts[path] = got[1]
    return {"v": 2, "project": project, "keep_text": keep_text, "files": files}, texts


# ── comparison ────────────────────────────────────────────────────────────────────────────────

def _stat_changed(path: str, entry: dict) -> Optional[bool]:
    """True when (mtime, size) differs, False when equal, None when the file is gone."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    return (st.st_mtime_ns, st.st_size) != (entry.get("mtime_ns"), entry.get("size"))


def quick_check(index: dict, force_scan: bool, project: str, home: str, now: float,
                last_scan: float) -> Tuple[bool, Optional[Dict[str, str]]]:
    """Cheap pass: (maybe_changed, listing or None). Stats the known files; lists at most every 20 s."""
    files = index["files"]
    maybe = any(_stat_changed(p, e) is not False for p, e in files.items())
    if maybe:
        return True, None  # the caller lists once, under the lock
    if force_scan or now - last_scan >= RESCAN_SECONDS:
        listing = tracked_files(project, home, files)
        return set(listing) != set(files), listing
    return False, None


def compute_changes(index: dict, texts: Dict[str, str], listing: Dict[str, str],
                    skip: frozenset = frozenset()) -> Tuple[List[dict], dict, Dict[str, str]]:
    """(changes, new index, new texts). The caller holds the lock. A path in `skip` is updated silently."""
    keep_text = index.get("keep_text", True)
    old = index["files"]
    new_files: Dict[str, dict] = {}
    new_texts: Dict[str, str] = {}
    changes: List[dict] = []
    for path, label in listing.items():
        prev = old.get(path)
        if prev and _stat_changed(path, prev) is False:
            new_files[path] = prev
            if path in texts:
                new_texts[path] = texts[path]
            continue
        got = _entry(path, label, keep_text)
        if got is None:
            continue
        entry, text = got
        new_files[path] = entry
        if text is not None:
            new_texts[path] = text
        if path in skip:
            continue
        old_view = dict(prev, text=texts.get(path)) if prev else None
        new_view = dict(entry, text=text if text is not None else None, readable=True)
        if prev is None:
            changes.append({"kind": "added", "label": label, "new": new_view, "old": None, "keep_text": keep_text})
        elif prev.get("hash") != entry["hash"]:
            changes.append({"kind": "changed", "label": label, "new": new_view, "old": old_view, "keep_text": keep_text})
    for path, prev in old.items():
        if path not in listing:
            changes.append({"kind": "removed", "label": prev.get("label", path), "new": None, "old": prev,
                            "keep_text": keep_text})
    new = {"v": 2, "project": index.get("project"), "keep_text": keep_text, "files": new_files}
    changes.sort(key=lambda c: c["label"])
    return changes, new, new_texts


# ── rendering ─────────────────────────────────────────────────────────────────────────────────

def _render_one(change: dict) -> str:
    label, kind, new, old = change["label"], change["kind"], change["new"], change["old"]
    if kind == "removed":
        return f"### {label}\nThis file was removed (or is now scoped with paths:). Disregard what it said at session start."
    if new["too_large"]:
        return f"### {label}\nChanged, too large to show: re-read {label}."
    text = new["text"]
    if text is None:
        return f"### {label}\nChanged: re-read {label}."
    if kind == "changed" and old and old.get("text") is not None:
        import difflib
        diff = "".join(difflib.unified_diff(old["text"].splitlines(True), text.splitlines(True),
                                            f"a/{label}", f"b/{label}", n=2))
        if diff and len(diff) < len(text):
            return f"### {label}\nChanged since session start. Unified diff against the text this session loaded:\n```diff\n{diff.rstrip()}\n```"
    elif kind == "changed" and not change.get("keep_text", True):
        return f"### {label}\nChanged: re-read {label}."
    verb = "New" if kind == "added" else "Changed"
    return f"### {label}\n{verb} file. Full current text:\n```\n{text.rstrip()}\n```"


def render(changes: List[dict], limit: int = MAX_DELIVERED_CHARS) -> str:
    out = HEADER
    over: List[str] = []
    for change in changes:
        block = _render_one(change)
        if len(out) + len(block) + 2 > limit - TRAILER_RESERVE:
            over.append(change["label"])
        else:
            out += "\n\n" + block
    if over:
        out += "\n\nAlso changed, too long to include here: re-read " + ", ".join(over) + "."
    return out[:limit] if len(out) > limit else out


# ── the hook ──────────────────────────────────────────────────────────────────────────────────

def _load_local_config():
    """local_config loaded by file path: importing the `set_orch` package would cost ~20 ms per call."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("_rule_refresh_local_config",
                                                  os.path.join(os.path.dirname(os.path.abspath(__file__)), "local_config.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _config_may_hold_a_value(project: str) -> bool:
    """Pre-filter only: does a config file that could hold `rule_refresh` exist? Skips the logging
    import of local_config (the real resolver) on a machine with no such file."""
    env = os.environ
    if "SETCORE_RULE_REFRESH" in env:
        return True
    base = env.get("SET_CONFIG_DIR") or (os.path.join(env["XDG_CONFIG_HOME"], "set-core") if env.get("XDG_CONFIG_HOME")
                                         else os.path.join(os.path.expanduser("~"), ".config", "set-core"))
    return (os.path.isfile(os.path.join(base, "config.json"))
            or os.path.isfile(os.path.join(base, "projects", os.path.basename(project) + ".json")))


def _disabled(project: str) -> bool:
    try:
        if not _config_may_hold_a_value(project):
            return False
        value = _load_local_config().get(KILL_KEY, project=os.path.basename(project))
        return str(value or "").strip().lower() == "off"
    except Exception:  # noqa: BLE001
        return False


def _output(event_name: str, text: str) -> dict:
    return {"hookSpecificOutput": {"hookEventName": event_name, "additionalContext": text}}


def _own_edit(event: dict) -> frozenset:
    """The real path of the file this very tool call edited, so the agent's own edit is not echoed back."""
    if event.get("tool_name") not in EDIT_TOOLS:
        return frozenset()
    target = (event.get("tool_input") or {}).get("file_path")
    return frozenset([os.path.realpath(target)]) if isinstance(target, str) and target else frozenset()


def handle(event: dict, env: Optional[dict] = None, home: Optional[str] = None,
           directory=None, now: Optional[float] = None) -> Optional[dict]:
    """The hook decision. Returns the JSON object to print, or None for no output."""
    env = os.environ if env is None else env
    name = event.get("hook_event_name") or ""
    session = event.get("session_id") or ""
    if name not in ("SessionStart", "PostToolUse", "UserPromptSubmit") or not session:
        return None
    project = env.get("CLAUDE_PROJECT_DIR") or event.get("cwd") or ""
    if not project or not os.path.isdir(project):
        return None
    if _disabled(project):
        return None
    home = home or env.get("HOME") or os.path.expanduser("~")
    directory = str(directory or state_dir(env))
    now = time.time() if now is None else now
    agent = event.get("agent_id") or ""
    path = baseline_path(session, agent, directory)

    def rebaseline() -> None:
        index, texts = build_baseline(project, home, keep_text=not agent)
        save_baseline(path, index, texts if not agent else None)
        write_scan(path, now)

    if name == "SessionStart":
        if agent:
            return None
        rebaseline()
        _prune_stale(directory, now)
        return None

    index = load_index(path)
    if index is None or index.get("project") != project:
        # Session older than this hook, a subagent, or the project moved: baseline silently.
        rebaseline()
        return None

    maybe, listing = quick_check(index, name == "UserPromptSubmit", project, home, now, read_scan(path))
    if not maybe:
        if listing is not None:
            write_scan(path, now)
        return None

    _ensure_dir(directory)
    with open(_stem(path) + ".lock", "a") as lock:
        try:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return None  # busy: the next call delivers
        index = load_index(path)
        if index is None:
            return None
        if listing is None:
            listing = tracked_files(project, home, index["files"])
        changes, new, new_texts = compute_changes(index, load_texts(path), listing, _own_edit(event))
        save_baseline(path, new, new_texts if new.get("keep_text", True) else None)
        write_scan(path, now)
    if not changes:
        return None
    return _output(name, render(changes))


def _with_routes(event: dict, out: Optional[dict], env: Optional[dict] = None) -> Optional[dict]:
    """At a session's start, add which model does which work on this machine (change work-routing). The deployed rule
    cannot carry that: it is one committed file, and two developers' machines answer differently. An agent the fleet
    started gets the same text with its mandate, so it is left out here."""
    if event.get("hook_event_name") != "SessionStart" or (os.environ if env is None else env).get("SET_FLEET_MANDATE"):
        return out
    try:
        from set_orch import routing
        text = routing.brief(event.get("cwd"))
    except Exception as exc:  # noqa: BLE001 — a session start must not fail for it
        text = f"Which model does which work could not be read ({type(exc).__name__}); run `set-route show`."
    told = ((out or {}).get("hookSpecificOutput") or {}).get("additionalContext")
    return _output("SessionStart", f"{told}\n\n{text}" if told else text)


def main(stdin=None, stdout=None) -> int:
    try:
        event = json.load(stdin or sys.stdin)
        event = event if isinstance(event, dict) else {}
        out = _with_routes(event, handle(event))
        if out:
            print(json.dumps(out, ensure_ascii=True), file=stdout or sys.stdout)
    except Exception as exc:  # noqa: BLE001 — never block or fail a tool call
        if os.environ.get("SET_LOG_LEVEL", "").upper() == "DEBUG":
            print(f"rule-refresh failed open: {type(exc).__name__}: {exc}", file=sys.stderr)
    return 0
