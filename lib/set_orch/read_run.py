"""Remind a deep session, at the moment it happens, to stop reading one call at a time (change read-run-nudge).

Every API call re-reads the session's whole context. Measured 2026-12-06: most tool-using calls
carry exactly one tool call, and runs of three or more consecutive single read-only calls at a
context of ~190k tokens were roughly half of the main-session cost. A start-up rule is not followed
that deep into a session, so this PostToolUse hook says it when it occurs. It runs through
`bin/set-hook-post-tool` (change post-tool-hook-entry, together with the rule refresh); the standalone
`bin/set-hook-read-run` still works.

Counting. Per session (and per agent) a tiny state file holds the length of the current run of
read-only STEPS. A tool call is read-only when it is Read, Grep, Glob, or a Bash command whose every
segment (split on `|`, `;`, `&`, `&&`, `||`, newlines, parentheses and backticks, quote-aware) starts,
at COMMAND position, with a known reader (`_READERS`, plus the read subcommands of git, sac and set-kb)
and writes nothing through a redirect. UNKNOWN IS WORK: a script, an interpreter, a build or test run,
a network write, an unlisted git subcommand all break the run. A write that is missed reads as
read-only and at worst gives one unneeded reminder; a read that is missed breaks a run and at worst
gives none. Any other tool breaks the run.

An agent is told apart by `agent_id` in the hook input, or, when that is absent, by a `/subagents/`
path in `transcript_path`; both get their own state and never get the read-run reminder (the snapshot
describes the parent). A subagent gets a different notice, the SUBAGENT BOUND: every
`read_run.agent_bound_every_calls` (5) tool calls its own transcript's tail is read, and once its context
is at or above `read_run.agent_bound_tokens` (200000; 0 or `off` disables) it is told to finish the step in
hand and return its report; told again 25 tool calls later if it is still running.

"Came alone" is APPROXIMATED. The hook cannot see how many tool calls an assistant message carried,
so two PostToolUse events of one session less than `read_run.batch_seconds` (BATCH_SECONDS, 1.5 s) apart are treated as one
batched message and count as ONE step; batching is the good behaviour and must not be punished.
Known false negatives: single calls whose next message follows within 1.5 s (measured: a small, fast
model at a tiny context does this) are merged into one step, so no reminder; at a 150k+ context an API
call takes seconds, which is why the window is safe where the hook fires; the opposite error,
a batch whose tools run longer than 1.5 s apart (slow parallel Bash), is counted as separate steps
and can produce a reminder for a session that did batch (the false positive). A write pattern that is missed makes a
write look read-only, which at worst gives one unneeded reminder; a write pattern that matches a
read breaks a run, which at worst gives none.

Firing needs ALL of: run >= `read_run.min_run` (3), context >= `read_run.min_context_tokens`
(150000), no reminder in the last `read_run.cooldown_calls` (12) tool calls. The context size is
looked up ONLY when the run has just reached the threshold: first the statusline snapshot
`<project>/.set/handoff/.context-tokens-<session8>` when at most 120 s old, else the tail (last
256 KB) of the transcript named by the hook input. Unknown means no reminder. A lookup that finds
the context below the floor (or unknown) is not repeated for the next SKIP_LOOKUP_CALLS calls.

Ledger: `<state dir>/ledger.jsonl`, one line per reminder `{at, project, run, context}`, and one
line when the 12-call window after it closes `{at, project, followup_single_reads, of}`. No session
id, no command text; `project` is the project DIRECTORY NAME (local file, mode 0600). The state and
lock FILE NAMES carry the sanitised session and agent id.

Kill switch: `read_run` = off, 0, false or no (case-insensitive), as env `SETCORE_READ_RUN`, in the
project file or in the machine file of the set-core config directory. `bin/set-hook-read-run` and
`bin/set-hook-post-tool` check it BEFORE this module loads, with its own minimal json read (kept in step with `_config_value`; a test
runs both on the same files). A config file that exists but cannot be read or parsed DISABLES the
hook (fail closed). Known limit, as for rule-refresh: the per-project value is looked up by the
project directory's NAME, so a git worktree with another directory name ignores a value set for its
main project.

A busy lock is retried for about 30 ms (`LOCK_ATTEMPTS` x `LOCK_STEP_SECONDS`); an event still
refused after that is dropped: not counted, so a write lost that way cannot break the run.

Never blocks: every exception is swallowed, no output on any error. Stdlib only. The module does not
import `shutil` or `local_config` at load (`json` pulls in `re`, so no claim is made about that).
"""
from __future__ import annotations

import json
import math
import os
import sys
import time
from typing import Optional

BATCH_SECONDS = 1.5
WINDOW_CALLS = 12
SNAPSHOT_FRESH_SECONDS = 120
TAIL_BYTES = 256 * 1024
SKIP_LOOKUP_CALLS = 10
STALE_STATE_SECONDS = 14 * 24 * 3600
STALE_AGENT_SECONDS = 24 * 3600
LOCK_ATTEMPTS = 16
LOCK_STEP_SECONDS = 0.002  # 15 sleeps of 2 ms: about 30 ms before an event is dropped
KILL_KEY = "read_run"
OFF_WORDS = ("off", "0", "false", "no")
DEFAULTS = {"min_run": 3, "min_context_tokens": 150000, "cooldown_calls": 12, "batch_seconds": BATCH_SECONDS,
            "agent_bound_tokens": 200000, "agent_bound_every_calls": 5}
#: After a hand-back notice a subagent is told again only this many tool calls later.
AGENT_REPEAT_CALLS = 25
READ_TOOLS = ("Read", "Grep", "Glob")

# ── what counts as read-only: an ALLOWLIST at command position; unknown is work ───────────────────
_READERS = frozenset((
    "cat ls grep egrep fgrep rg head tail wc stat file find jq sed diff sort echo printf pwd which cut tr nl "
    "basename dirname realpath readlink du cd tree curl uniq column date ps df uname id md5sum sha256sum zcat").split())
_READER_DIRS = ("/bin/", "/usr/bin/", "/usr/local/bin/")  # an allowlisted reader by absolute path
_GIT_READ = frozenset(("log show diff status blame ls-files ls-tree rev-parse rev-list describe shortlog "
                       "cat-file name-rev").split())
_GIT_VALUE_OPTIONS = ("-C", "-c", "--git-dir", "--work-tree", "--namespace")
_GIT_BRANCH_FLAGS = ("-a", "-r", "-v", "-vv", "--all", "--remotes", "--verbose")
_GIT_BRANCH_WRITE = ("-d", "-D", "-m", "-M", "-c", "-C", "-f", "-u", "--delete", "--move", "--copy", "--force",
                     "--edit-description", "--unset-upstream")
_GIT_TAG_WRITE = ("-d", "--delete", "-a", "-s", "-f", "--force", "-m", "-F", "-u", "--annotate", "--sign")
_FIND_WRITE = ("-delete", "-exec", "-execdir", "-ok", "-okdir", "-fls")
_CURL_VALUE_FLAGS = "HAeuxKmwbcCrzyYEUQt"  # the rest of a short cluster after one of these is its value
_CURL_WRITE_SHORT = "dFToOcDK"  # data, form, upload, output, cookie jar, dump header, config file
_CURL_WRITE_LONG = ("--data", "--form", "--upload-file", "--output", "--remote-name", "--json", "--dump-header",
                    "--cookie-jar", "--stderr", "--trace", "--config", "--libcurl", "--etag-save", "--hsts", "--alt-svc")


def project_name(project: str) -> str:
    """The project directory's NAME, also for a path with a trailing slash."""
    return os.path.basename(project.rstrip("/"))


def _tokenize(command: str):
    """Split a shell line into segments of words, quote-aware. None when it cannot be judged read-only:
    an unclosed quote, ANSI-C quoting (`$'...'`, `$"..."`), a command substitution inside double quotes,
    a heredoc, or a redirect that writes."""
    segments: list = []
    words: list = []
    cur: list = []
    started = False

    def end_word():
        nonlocal started
        if started:
            words.append("".join(cur))
        cur.clear()
        started = False

    def end_segment():
        nonlocal words
        end_word()
        if words:
            segments.append(words)
        words = []

    i, n = 0, len(command)
    while i < n:
        c = command[i]
        if c == "\\":
            if i + 1 < n:
                cur.append(command[i + 1])
                started = True
            i += 2
        elif c == "'":
            j = command.find("'", i + 1)
            if j < 0:
                return None
            cur.append(command[i + 1:j])
            started = True
            i = j + 1
        elif c == '"':
            i += 1
            started = True
            while True:
                if i >= n:
                    return None
                d = command[i]
                if d == '"':
                    i += 1
                    break
                if d == "\\" and i + 1 < n:
                    cur.append(command[i + 1])
                    i += 2
                    continue
                if d == "`" or (d == "$" and command[i + 1:i + 2] == "("):
                    return None
                cur.append(d)
                i += 1
        elif c == "$" and command[i + 1:i + 2] in ("'", '"'):
            return None  # `$'\''` is a quoted quote to the shell, not to this scanner: it cannot be followed
        elif c in " \t":
            end_word()
            i += 1
        elif c in "|;\n()`":
            end_segment()
            i += 1
        elif c == "&":
            if command[i + 1:i + 2] == ">":  # `&>file`: the redirect branch decides
                cur.append("&")
                started = True
            else:
                end_segment()
            i += 1
        elif c == "<":
            if command.startswith("<<", i):
                return None
            cur.append(c)
            started = True
            i += 1
        elif c == ">":
            prefix = "".join(cur)
            if started and not (prefix.isdigit() or prefix == "&"):
                end_word()
            else:
                cur.clear()
                started = False
            j = i + 1
            if command[j:j + 1] == ">":
                j += 1
            if command[j:j + 1] == "&":  # `>&2`, `2>&1`, `>&-` duplicate a descriptor; `>&file` writes
                j += 1
                k = j
                while k < n and command[k].isdigit():
                    k += 1
                if command[k:k + 1] == "-" and k == j:
                    k += 1
                if k == j or (k < n and command[k] not in " \t\n;|&)<>"):
                    return None
                i = k
                continue
            if command[j:j + 1] == "|":
                j += 1
            while j < n and command[j] in " \t":
                j += 1
            k = j
            while k < n and command[k] not in " \t\n|;&<>()":
                k += 1
            if command[j:k].strip("'\"") != "/dev/null":
                return None
            i = k
        else:
            cur.append(c)
            started = True
            i += 1
    end_segment()
    return segments


def _cluster(word: str) -> str:
    """The letters of a short-option cluster (`-sSo` -> `sSo`), or '' for anything else."""
    return word[1:] if word.startswith("-") and not word.startswith("--") else ""


def _curl_read(args: list) -> bool:
    for i, arg in enumerate(args):
        if arg.startswith("--"):
            name = arg.split("=", 1)[0]
            if name.startswith(_CURL_WRITE_LONG):
                return False
            if name == "--request":
                value = arg.split("=", 1)[1] if "=" in arg else (args[i + 1] if i + 1 < len(args) else "")
                if value.upper() not in ("GET", "HEAD"):
                    return False
            continue
        letters = _cluster(arg)
        for pos, ch in enumerate(letters):
            if ch in _CURL_WRITE_SHORT:
                return False
            if ch == "X":
                value = letters[pos + 1:] or (args[i + 1] if i + 1 < len(args) else "")
                if value.upper() not in ("GET", "HEAD"):
                    return False
                break
            if ch in _CURL_VALUE_FLAGS:
                break
    return True


def _git_read(args: list) -> bool:
    i = 0
    while i < len(args) and args[i].startswith("-"):
        i += 2 if args[i] in _GIT_VALUE_OPTIONS else 1
    if i >= len(args):
        return False
    sub, rest = args[i], args[i + 1:]
    if any(a.startswith("--output") or a in ("--ext-diff", "--textconv") for a in rest):
        return False
    if sub in _GIT_READ:
        return True
    if sub == "branch":
        if any(a in _GIT_BRANCH_WRITE or a.startswith("--set-upstream") for a in rest):
            return False
        if any(a in ("--list", "-l", "--show-current", "--contains", "--no-contains", "--merged", "--no-merged")
               for a in rest):
            return True
        return all(a in _GIT_BRANCH_FLAGS for a in rest)
    if sub == "remote":
        return all(a in ("-v", "--verbose") for a in rest) or (bool(rest) and rest[0] == "get-url")
    if sub == "worktree":
        return bool(rest) and rest[0] == "list"
    if sub == "stash":
        return bool(rest) and rest[0] in ("list", "show")
    if sub == "tag":
        if any(a in _GIT_TAG_WRITE for a in rest):
            return False
        return not rest or any(a in ("-l", "--list") for a in rest)
    if sub == "config":
        return bool(rest) and rest[0] in ("--get", "--get-all", "--get-regexp", "--list", "-l")
    return False


def _sed_script_writes(script: str) -> bool:
    """A `w file` or `e cmd` command, or an `s///w` / `s///e` flag: a `w` or `e` that ends a word,
    after nothing, a separator, an address or the flags of an `s` command. Over-cautious on purpose."""
    for i, ch in enumerate(script):
        if ch in "we" and script[i + 1:i + 2] in ("", " ", "\t", ";", "}", "\n"):
            prev = script[i - 1:i] if i else ""
            if prev == "" or not prev.isalnum() or prev in "gpiImM0123456789":
                return True
    return False


def _sed_read(args: list) -> bool:
    scripts: list = []
    script_from_arg = True  # the first plain argument is the script unless -e gave one
    i = 0
    while i < len(args):
        a = args[i]
        letters = _cluster(a)
        if a.startswith("--in-place") or "i" in letters or a.startswith("--file") or "f" in letters:
            return False  # in place, or a script file whose content is unknown
        if a.startswith("--expression="):
            scripts.append(a.split("=", 1)[1])
            script_from_arg = False
        elif a == "--expression" or (letters and letters.endswith("e")):
            if i + 1 < len(args):
                scripts.append(args[i + 1])
                i += 1
            script_from_arg = False
        elif not a.startswith("-") and script_from_arg:
            scripts.append(a)
            script_from_arg = False
        i += 1
    return not any(_sed_script_writes(t) for t in scripts)


def _uniq_read(args: list) -> bool:
    return len([a for a in args if not a.startswith("-")]) <= 1  # the second operand is an OUTPUT file


def _segment_is_read(words: list) -> bool:
    k = 0
    while k < len(words) and "=" in words[k] and words[k].split("=", 1)[0].isidentifier():
        k += 1  # leading VAR=value assignments
    if k == len(words):
        return True
    cmd, args = words[k], words[k + 1:]
    if cmd.startswith("/") and cmd.rsplit("/", 1)[0] + "/" in _READER_DIRS:
        cmd = cmd.rsplit("/", 1)[1]
    if cmd == "git":
        return _git_read(args)
    if cmd == "sac":
        return bool(args) and args[0] in ("inbox", "history")
    if cmd == "set-kb":
        return bool(args) and args[0] in ("search", "get")
    if cmd not in _READERS:
        return False
    if cmd == "find":
        return not any(a in _FIND_WRITE or a.startswith("-fprint") for a in args)
    if cmd == "sed":
        return _sed_read(args)
    if cmd == "sort":
        return not any("o" in _cluster(a) or a.startswith(("--output", "--compress-program")) for a in args)
    if cmd == "tree":
        return not any("o" in _cluster(a) or a.startswith("--output") for a in args)
    if cmd == "file":
        return not any("C" in _cluster(a) or a == "--compile" for a in args)
    if cmd == "rg":
        return not any(a.startswith("--pre") for a in args)
    if cmd == "uniq":
        return _uniq_read(args)
    if cmd == "date":
        return not any("s" in _cluster(a) or a.startswith("--set") for a in args)
    if cmd == "curl":
        return _curl_read(args)
    return True


def is_read_only(event: dict) -> bool:
    """True when this PostToolUse event is a read-only lookup that can join a run."""
    tool = event.get("tool_name")
    if tool in READ_TOOLS:
        return True
    if tool != "Bash":
        return False
    tool_input = event.get("tool_input")
    command = tool_input.get("command") if isinstance(tool_input, dict) else None
    if not isinstance(command, str) or not command.strip():
        return False
    segments = _tokenize(command)
    return bool(segments) and all(_segment_is_read(words) for words in segments)


# ── paths and private files ───────────────────────────────────────────────────────────────────

def state_dir(env=None) -> str:
    env = os.environ if env is None else env
    base = env.get("XDG_STATE_HOME") or os.path.join(env.get("HOME") or os.path.expanduser("~"), ".local", "state")
    return os.path.join(base, "set-core", "read-run")


def _safe(part: str) -> str:
    return "".join(c if (c.isascii() and (c.isalnum() or c in "._-")) else "_" for c in part)[:120] or "x"


def state_path(session_id: str, agent_id: str = "", directory=None) -> str:
    name = _safe(session_id) + (("--" + _safe(agent_id)) if agent_id else "")
    return os.path.join(str(directory or state_dir()), name + ".json")


def _ensure_dir(directory: str) -> None:
    os.makedirs(directory, mode=0o700, exist_ok=True)
    os.chmod(directory, 0o700)


def _write_private(path: str, data: str) -> None:
    tmp = f"{path}.{os.getpid()}.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(data)
    os.replace(tmp, path)


def _fresh_state() -> dict:
    # calls_since: tool calls since the last reminder (huge = never); skip: calls to skip a lookup;
    # window/singles: the follow-up window after a reminder.
    # agent_calls / agent_next / agent_fired: a subagent's tool calls, the call at which its context is
    # looked up next, and how many hand-back notices it has had (the subagent bound).
    return {"run": 0, "last_at": 0.0, "calls_since": 10 ** 9, "skip": 0, "window": 0, "singles": 0,
            "agent_calls": 0, "agent_next": 0, "agent_fired": 0}


def load_state(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        state = _fresh_state()
        for key in state:
            value = data.get(key)
            if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
                state[key] = value
        return state
    except (OSError, ValueError, AttributeError):
        return _fresh_state()


def _prune_stale(directory: str, now: float) -> None:
    try:
        for name in os.listdir(directory):
            if name == "ledger.jsonl":
                continue
            full = os.path.join(directory, name)
            limit = STALE_AGENT_SECONDS if "--" in name else STALE_STATE_SECONDS
            if name.endswith(".lock"):  # a lock is never rewritten: it lives as long as its state file is fresh
                try:
                    if now - os.stat(full[:-5] + ".json").st_mtime <= limit:
                        continue
                except OSError:
                    pass
            if now - os.stat(full).st_mtime > limit:
                os.unlink(full)
    except OSError:
        pass


def _ledger(directory: str, record: dict) -> None:
    _ensure_dir(directory)
    fd = os.open(os.path.join(directory, "ledger.jsonl"), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    with os.fdopen(fd, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=True) + "\n")


# ── configuration: kill switch and thresholds ────────────────────────────────────────────────

class _ConfigUnreadable(Exception):
    """A config file exists and cannot be read or parsed: the kill switch may be in it."""


def _config_dir(env) -> str:
    """Mirrors `local_config.config_dir()`: SET_CONFIG_DIR, then XDG_CONFIG_HOME, then ~/.config/set-core."""
    if env.get("SET_CONFIG_DIR"):
        return env["SET_CONFIG_DIR"]
    if env.get("XDG_CONFIG_HOME"):
        return os.path.join(env["XDG_CONFIG_HOME"], "set-core")
    return os.path.join(env.get("HOME") or os.path.expanduser("~"), ".config", "set-core")


def _read_config_file(path: str) -> Optional[dict]:
    """None when the file is absent; the parsed dict otherwise; raises when it exists and is unusable."""
    try:
        handle = open(path, encoding="utf-8")
    except (FileNotFoundError, NotADirectoryError):
        return None
    except OSError as exc:
        raise _ConfigUnreadable(path) from exc
    try:
        with handle:
            data = json.load(handle)
    except (OSError, ValueError) as exc:  # UnicodeDecodeError is a ValueError
        raise _ConfigUnreadable(path) from exc
    if not isinstance(data, dict):
        raise _ConfigUnreadable(path)
    return data


def _config_value(key: str, env, files: list):
    """Resolution of `local_config.get`: env `SETCORE_<KEY>`, the project file, the machine file."""
    name = "SETCORE_" + "".join(c if (c.isascii() and c.isalnum()) else "_" for c in key).upper()
    if env.get(name) is not None:
        return env[name]
    for data in files:
        if data is not None and data.get(key) is not None:
            return data[key]
    return None


def is_off(raw) -> bool:
    return str(raw).strip().lower() in OFF_WORDS


def settings(project: str, env=None) -> Optional[dict]:
    """The thresholds, or None when the kill switch is on or a config file cannot be read (fail closed)."""
    env = os.environ if env is None else env
    values = dict(DEFAULTS)
    try:
        base = _config_dir(env)
        files = [_read_config_file(os.path.join(base, "projects", project_name(project) + ".json")),
                 _read_config_file(os.path.join(base, "config.json"))]
    except _ConfigUnreadable:
        return None
    raw_switch = _config_value(KILL_KEY, env, files)
    if raw_switch is not None and is_off(raw_switch):
        return None
    for key, default in DEFAULTS.items():
        raw = _config_value(f"{KILL_KEY}.{key}", env, files)
        try:
            if raw is None:
                continue
            if key == "agent_bound_tokens":  # 0 or an off word switches the subagent bound off
                values[key] = 0 if is_off(raw) else max(0, int(raw))
            else:
                values[key] = max(0.0, float(raw)) if key == "batch_seconds" else max(1, int(raw))
        except (TypeError, ValueError, OverflowError):
            values[key] = default
    return values


# ── context size ──────────────────────────────────────────────────────────────────────────────

def _session8(session_id: str) -> str:
    return "".join(c for c in session_id if c.isascii() and c.isalnum())[:8]


def _epoch(stamp) -> Optional[float]:
    from datetime import datetime, timezone

    try:
        parsed = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.timestamp()
    except ValueError:
        return None


def _tokens_from_snapshot(project: str, session_id: str, now: float) -> Optional[int]:
    s8 = _session8(session_id)
    if not s8:
        return None
    try:
        with open(os.path.join(project, ".set", "handoff", f".context-tokens-{s8}"), encoding="utf-8") as handle:
            rec = json.load(handle)
        when = _epoch(rec.get("updatedAt"))
        total = rec.get("totalInputTokens")
        if when is not None and isinstance(total, (int, float)) and abs(now - when) <= SNAPSHOT_FRESH_SECONDS:
            return int(total)
    except (OSError, ValueError, AttributeError):
        pass
    return None


def _tokens_from_transcript(path) -> Optional[int]:
    if not isinstance(path, str) or not path:
        return None
    try:
        size = os.path.getsize(path)
        start = max(0, size - TAIL_BYTES)
        with open(path, "rb") as handle:
            handle.seek(start)
            raw = handle.read()
    except OSError:
        return None
    lines = raw.decode("utf-8", errors="replace").splitlines()
    if start > 0:
        lines = lines[1:]  # the first line is a partial one
    for line in reversed(lines):
        if '"usage"' not in line:
            continue
        try:
            usage = (json.loads(line).get("message") or {}).get("usage")
        except (ValueError, AttributeError):
            continue
        if isinstance(usage, dict):
            total = sum(int(usage.get(k) or 0) for k in
                        ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
            if total > 0:
                return total
    return None


def context_tokens(event: dict, project: str, now: float) -> Optional[int]:
    got = _tokens_from_snapshot(project, event.get("session_id") or "", now)
    return got if got is not None else _tokens_from_transcript(event.get("transcript_path"))


# ── the reminder ──────────────────────────────────────────────────────────────────────────────

REMINDER = (
    "Automatic notice from the read-run hook: the last {n} calls were single read-only lookups, each in its own "
    "message, and each one re-read this session's whole context (about {k}k tokens). Ways out, best first: "
    "(1) put independent lookups into ONE message as parallel tool calls, or join shell commands in one Bash call; "
    "(2) hand a longer investigation to {agent} and take back only the conclusion;{glm} "
    "Carry on with the task."
)
GLM_LINE = ' (3) for bulk reading run `set-glm-read "<question>" <paths>`.'
AGENT_CHECK_RUNNER = "the `check-runner` subagent"
AGENT_DEFAULT = "a `sonnet` Explore or general-purpose subagent"


def reminder_text(run: int, tokens: int, project: str, which=None) -> str:
    if which is None:
        import shutil

        which = shutil.which
    agent = AGENT_CHECK_RUNNER if os.path.isfile(os.path.join(project, ".claude", "agents", "check-runner.md")) else AGENT_DEFAULT
    return REMINDER.format(n=run, k=round(tokens / 1000), agent=agent, glm=GLM_LINE if which("set-glm-read") else "")


# ── the subagent bound ────────────────────────────────────────────────────────────────────────
#
# Measured 2026-12-07 over 24 h of subagent transcripts: none started above 150k tokens, and the 36 that
# grew past 200k were 63 % of the subagent spend; the costliest made 105-172 requests and peaked at
# 362-499k. Nothing told them. This notice does, once the subagent's OWN context passes the bound.

AGENT_NOTICE = (
    "Automatic notice from the read-run hook: you are a subagent and your context is now about {k}k tokens; "
    "every further call re-reads all of it. Finish the step you are in the middle of, then return your report "
    "now: what is done (file paths, commands run and their results), what remains, and what the next agent "
    "needs to know to continue. Do not begin another piece of work: the parent session continues it with a "
    "fresh agent."
)


def agent_transcript(event: dict) -> Optional[str]:
    """The subagent's own transcript: named by the hook input, else derived from the parent's path."""
    transcript = event.get("agent_transcript_path") or event.get("transcript_path")
    if not isinstance(transcript, str) or not transcript:
        return None
    if "/subagents/" in transcript.replace("\\", "/"):
        return transcript
    agent = event.get("agent_id")
    if not agent or _safe(str(agent)) != str(agent):
        return None
    base = transcript[:-6] if transcript.endswith(".jsonl") else transcript
    return os.path.join(base, "subagents", f"agent-{agent}.jsonl")


def _agent_bound(event, st, cfg, project, now, records):
    bound = cfg["agent_bound_tokens"]
    if bound <= 0:
        return None
    st["agent_calls"] = min(st["agent_calls"] + 1, 10 ** 9)
    if st["agent_calls"] < st["agent_next"]:
        return None
    tokens = _tokens_from_transcript(agent_transcript(event))
    if tokens is None or tokens < bound:
        st["agent_next"] = st["agent_calls"] + cfg["agent_bound_every_calls"]
        return None
    st["agent_fired"] += 1
    st["agent_next"] = st["agent_calls"] + AGENT_REPEAT_CALLS
    records.append({"at": int(now), "project": project_name(project), "agent_bound": tokens, "notice": st["agent_fired"]})
    return _output(AGENT_NOTICE.format(k=round(tokens / 1000)))


def _output(text: str) -> dict:
    return {"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": text}}


# ── the hook ──────────────────────────────────────────────────────────────────────────────────

def _lock(handle) -> bool:
    """Take the state lock, retrying for about 30 ms: a busy lock must not drop a write event."""
    import fcntl

    for attempt in range(LOCK_ATTEMPTS):
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            if attempt + 1 < LOCK_ATTEMPTS:
                time.sleep(LOCK_STEP_SECONDS)
    return False


def _agent_key(event: dict) -> str:
    agent = event.get("agent_id")
    if agent:
        return str(agent)
    transcript = event.get("transcript_path")
    if isinstance(transcript, str) and "/subagents/" in transcript.replace("\\", "/"):
        return "sub-" + os.path.splitext(os.path.basename(transcript.replace("\\", "/")))[0]
    return ""


def handle(event: dict, env: Optional[dict] = None, directory=None, now: Optional[float] = None,
           which=None) -> Optional[dict]:
    """The hook decision. Returns the JSON object to print, or None for no output."""
    env = os.environ if env is None else env
    session = event.get("session_id") or ""
    if event.get("hook_event_name") != "PostToolUse" or not session or not event.get("tool_name"):
        return None
    switch = env.get("SETCORE_READ_RUN")
    if switch is not None and is_off(switch):
        return None
    project = env.get("CLAUDE_PROJECT_DIR") or event.get("cwd") or ""
    if not project or not os.path.isdir(project):
        return None
    cfg = settings(project, env)
    if cfg is None:
        return None
    directory = str(directory or state_dir(env))
    now = time.time() if now is None else now
    agent = _agent_key(event)
    path = state_path(session, agent, directory)
    fresh = not os.path.exists(path)
    _ensure_dir(directory)
    with os.fdopen(os.open(path[:-5] + ".lock", os.O_WRONLY | os.O_CREAT, 0o600), "a") as lock:
        if not _lock(lock):
            return None  # busy for ~30 ms: this call is not counted, never waited for longer
        st = load_state(path)
        records: list = []
        out = _step(event, st, cfg, project, agent, now, which, records)
        if agent and out is None:
            out = _agent_bound(event, st, cfg, project, now, records)
        _write_private(path, json.dumps(st))  # the state first: a failing ledger must not repeat its line
        for record in records:
            try:
                _ledger(directory, record)
            except OSError:
                break
    if fresh:
        _prune_stale(directory, now)
    return out


def _step(event, st, cfg, project, agent, now, which, records):
    name = project_name(project)
    batched = st["last_at"] > 0 and 0 <= now - st["last_at"] < cfg["batch_seconds"]
    st["last_at"] = now
    read_only = is_read_only(event)
    new_step = not batched
    st["calls_since"] = min(st["calls_since"] + 1, 10 ** 9)
    st["skip"] = max(0, st["skip"] - 1)
    if st["window"] > 0:  # follow-up window after a reminder
        if read_only and new_step:
            st["singles"] += 1
        st["window"] -= 1
        if st["window"] == 0:
            records.append({"at": int(now), "project": name, "followup_single_reads": st["singles"], "of": WINDOW_CALLS})
            st["singles"] = 0
    if not read_only:
        st["run"] = 0
        return None
    if new_step:
        st["run"] += 1
    if not (new_step and st["run"] >= cfg["min_run"] and st["calls_since"] >= cfg["cooldown_calls"]
            and not agent and st["skip"] == 0):
        return None
    tokens = context_tokens(event, project, now)
    if tokens is None or tokens < cfg["min_context_tokens"]:
        st["skip"] = SKIP_LOOKUP_CALLS
        return None
    run = st["run"]
    text = reminder_text(run, tokens, project, which)
    st.update(run=0, calls_since=0, window=WINDOW_CALLS, singles=0)
    records.append({"at": int(now), "project": name, "run": run, "context": tokens})
    return _output(text)


def main(stdin=None, stdout=None) -> int:
    try:
        event = json.load(stdin or sys.stdin)
        out = handle(event if isinstance(event, dict) else {})
        if out:
            print(json.dumps(out, ensure_ascii=True), file=stdout or sys.stdout)
    except Exception as exc:  # noqa: BLE001 — never block or fail a tool call
        if os.environ.get("SET_LOG_LEVEL", "").upper() == "DEBUG":
            print(f"read-run failed open: {type(exc).__name__}: {exc}", file=sys.stderr)
    return 0
