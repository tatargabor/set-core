"""The trace check: a record's trace text, read by script — never a model.

OpenSpec change: thread-ledger-find (tasks 3.1-3.6). The check reads ONLY
records the finder stored (``source == "found"``): a thread a source collects
carries no trace text today, and two writers closing and reopening the same
record would flap. Of those, every record that carries trace text and is open
(``candidate``, ``open`` or ``later``), plus every record this check itself
closed (``closed.kind == "by-trace"`` with ``closed.by == "trace-check"`` —
re-read so it can reopen), is checked against the project's own repository:
the OpenSpec change names and task numbers the trace names, the bug register
at ``threads.bug_register``, file paths inside the project, and the subjects
of commits made after the record's ``first_seen``.

Only a specific trace closes (design D9, narrowed by D9a/D9b); when readings
disagree, open wins (D9a): a record closes only when at least one closing
observation was read and NO named thing reads ``still-open`` or
``unreadable``. A commit closes only through a bug id or bug-id-shaped token
the readable register has no entry for; a commit that names a change is a
hint. The check's only state changes are its own close (``by-trace`` /
``trace-check``, the observation as evidence, the previous state kept under
``was``, a ``later`` record's snooze date under ``was_later_until``) and the
reopen of its own closes. A dropped record, or one another source closed, is
never read.

The LOGGING RULE of this package holds here: log lines and counts carry thread
ids, counts, result classes and reason classes only — never trace text, an
observation, a change name, a bug id or a path. The record itself (the owner's
own data, mode 600 ledger) carries the observation.
"""

from __future__ import annotations

import logging
import math
import re
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from ..fleet.progress_feed import resolve_ref

logger = logging.getLogger(__name__)

KEY_BUG_REGISTER = "threads.bug_register"
DEFAULT_BUG_REGISTER = "openspec/bugs/README.md"

ARCHIVE_DIR = "archive"
CHANGES_REL = "openspec/changes"

#: The count keys of a check's result — also the scan summary's trace line.
COUNT_KEYS: Tuple[str, ...] = ("checked", "closed", "reopened", "still-open",
                               "hint", "no-trace", "unreadable")

#: A trace longer than this is cut before any pattern runs (D9b): the task
#: number pattern is quadratic on a long digit run, and a model-written trace
#: is not trusted with the scan's time budget.
_TRACE_CAP = 2000

GitRunner = Callable[[List[str], Path], Tuple[int, str, Optional[str]]]
Getter = Callable[..., Any]

#: A name occurs as a whole token when no letter, digit, ``_`` or ``-`` touches
#: it — ``fast-login`` inside ``fast-login-v2`` is NOT the change ``fast-login``.
_EDGE = r"[A-Za-z0-9_-]"
#: Bounded (D9b): an unbounded ``\d+`` is quadratic on a long digit run.
_TASK_NUM = r"\d{1,4}(?:\.\d{1,4}){1,3}"
_TASK_NUMBER = re.compile(rf"(?<![\d.]){_TASK_NUM}(?!\d|\.\d)")
_TASK_WORD = re.compile(r"\btasks?\s+", re.I)
_TASK_SEP = re.compile(r"\s*(?:[,;/+]|and|&)\s*", re.I)
#: What follows a task list when a number was left unparsed: a separator or a
#: range word, then a digit (``5.2-5.4``, ``5.2 to 5.4``).
_TASK_TAIL = re.compile(r"\s*(?:[,;/+&–—-]|and|to|through)?\s*\d", re.I)
_BUG_SHAPE = re.compile(r"[A-Za-z]{1,6}-\d+")
_WORD = re.compile(r"[A-Za-z]{4,}")
#: ``^[ \t]*`` — never ``^\s*`` with re.M: ``\s`` crosses the newline the
#: anchor just found, and the backtracking is quadratic on blank runs.
_TASK_LINE = re.compile(r"^[ \t]*[-*][ \t]+\[([ xX])\][ \t]+(" + _TASK_NUM
                        + r")\.?(?![\d.])", re.M)
_CHECKBOX_LINE = re.compile(r"^[ \t]*(?:[-*+]|\d{1,3}[.)])[ \t]+\[(.)\]")
_STATE_LINE = re.compile(r"^[ \t]*-[ \t]*\*{0,2}state\*{0,2}[ \t]*:[ \t]*(.+?)[ \t]*$",
                         re.I)
#: The state closes only when its first word (markup and leading spaces
#: stripped) is exactly ``fixed`` or ``closed``, followed by the end or a
#: non-letter — ``fix ed`` and ``fix ed``-style fragments do not close (D9b).
_CLOSING_STATE = re.compile(r"^[*_` \t]*(?:fixed|closed)(?=$|[\s.,;:)(*`])", re.I)
#: ... and nothing near the start takes it back (``fixed (partially)``, ``closed, reopened``).
_NOT_REALLY = re.compile(r"\b(?:partial\w*|reverted|reopen\w*|pending|not\s+(?:yet|fixed|closed))\b",
                         re.I)
_DATE_PREFIX = re.compile(r"^\d{4}-\d{2}-\d{2}-")
_DOT_EXT = re.compile(r"\.[A-Za-z][A-Za-z0-9]{0,9}$")
_TOKEN_STRIP = ".,;:!?\"'()"


def _cap(text: str) -> str:
    """The trace cut at the cap, at the last whitespace before it: a cut inside a
    token made ``B-1234`` read as ``B-12`` and ``fast-login-v2`` as ``fast-login``."""
    if len(text) <= _TRACE_CAP:
        return text
    cut = text[:_TRACE_CAP]
    edge = max(cut.rfind(" "), cut.rfind("\n"), cut.rfind("\t"))
    return cut[:edge] if edge > 0 else ""


def empty_counts() -> Dict[str, int]:
    return {key: 0 for key in COUNT_KEYS}


def checked_records(ledger: Dict[str, Any]) -> List[Tuple[str, Dict[str, Any]]]:
    """The records the check reads: the finder's own (``source == "found"``,
    D9b — a source-owned record is never fought over) with non-empty ``trace``
    and either an open state (``candidate``, ``open``, ``later``) or a close of
    THIS check (re-read, so a condition that no longer holds reopens it).
    Everything else — a dropped record, a close another source wrote — is never
    touched."""
    out: List[Tuple[str, Dict[str, Any]]] = []
    for tid, rec in (ledger.get("threads") or {}).items():
        if not isinstance(rec, dict):
            continue
        if rec.get("source") != "found":
            continue
        trace = rec.get("trace")
        if not isinstance(trace, str) or not trace.strip():
            continue
        state = rec.get("state")
        if state in ("candidate", "open", "later"):
            out.append((tid, rec))
            continue
        closed = rec.get("closed") if state == "closed" else None
        if isinstance(closed, dict) and closed.get("kind") == "by-trace" \
                and closed.get("by") == "trace-check":
            out.append((tid, rec))
    return out


# --------------------------------------------------------------------------- #
# what the project holds — enumerated once per scan
# --------------------------------------------------------------------------- #

def _enumerate_changes(root: Path) -> Tuple[Set[str], Set[str], bool]:
    """(active change names, archived change names, unreadable). An archive
    directory's leading ``YYYY-MM-DD-`` is removed, so
    ``archive/2026-12-07-fast-login`` archives the change ``fast-login``. A
    listing that fails for any reason other than the directory not existing
    marks the whole project's changes unreadable: nothing closes on a partial
    view (D9b) — every checked record then reads ``change-unreadable``."""
    active: Set[str] = set()
    archived: Set[str] = set()
    changes = root / CHANGES_REL
    try:
        if changes.exists() and not changes.resolve().is_relative_to(root.resolve()):
            return set(), set(), True        # a link out of the project: not this project's
        archive = changes / ARCHIVE_DIR
        if archive.exists() and not archive.resolve().is_relative_to(root.resolve()):
            return set(), set(), True
    except (OSError, ValueError, RuntimeError):
        return set(), set(), True
    try:
        entries = list(changes.iterdir())
    except FileNotFoundError:
        return active, archived, False       # no changes at all: nothing is named
    except OSError as exc:
        logger.warning("threads trace: the changes directory could not be listed (%s)",
                       type(exc).__name__)
        return set(), set(), True
    for entry in entries:
        try:
            if not entry.is_dir():
                continue
        except (OSError, ValueError, RuntimeError):
            continue
        if entry.name == ARCHIVE_DIR:
            try:
                subs = list(entry.iterdir())
            except OSError as exc:
                logger.warning("threads trace: the archive could not be listed (%s)",
                               type(exc).__name__)
                return set(), set(), True
            for sub in subs:
                try:
                    if sub.is_dir():
                        archived.add(_DATE_PREFIX.sub("", sub.name, count=1))
                except (OSError, ValueError, RuntimeError):
                    continue
        else:
            active.add(entry.name)
    return active, archived, False


def parse_register(text: str) -> Tuple[Dict[str, Optional[str]], Set[str]]:
    """(the register's entries, duplicate ids). A heading is an entry only when
    its first token matches the id shape ``[A-Za-z]{1,6}-\\d+`` (D9b) — a
    foreign ``### Format`` heading is not an entry. An entry's state is the
    text of the first ``- **state:**`` line before the next heading, or None
    when the entry has no state line at all. An id that appears twice is
    returned in the duplicate set: it reads ``shape-not-recognised``, whichever
    state line came first."""
    entries: Dict[str, Optional[str]] = {}
    duplicates: Set[str] = set()
    current: Optional[str] = None
    for line in text.splitlines():
        heading = re.match(r"^###\s+(\S+)", line)
        if heading:
            bid = heading.group(1).rstrip("—–-:")
            if bid and _BUG_SHAPE.fullmatch(bid):
                if bid in entries:
                    duplicates.add(bid)
                    current = None          # ambiguous: a later state line resolves nothing
                else:
                    entries.setdefault(bid, None)
                    current = bid
            else:
                current = None
            continue
        if current is None:
            continue
        if line.startswith("#"):
            current = None                  # a heading of another level ends the entry
            continue
        if entries[current] is None:
            state = _STATE_LINE.match(line)
            if state:
                entries[current] = state.group(1)
    return entries, duplicates


def _load_register(root: Path, get: Getter, name: str
                   ) -> Tuple[str, Dict[str, Optional[str]], Set[str]]:
    """(state, entries, duplicates) with state one of ok / missing / no-headings /
    refused. A configured path that escapes the project is refused — the
    register is the project's own file, never a window outside it."""
    raw = get(KEY_BUG_REGISTER, project=name)
    value = str(raw) if raw not in (None, "") else DEFAULT_BUG_REGISTER
    try:
        resolved = (root / Path(value)).resolve()
        if not resolved.is_relative_to(root):
            return "refused", {}, set()
    except (OSError, ValueError, RuntimeError):
        return "refused", {}, set()
    try:
        text = resolved.read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return "missing", {}, set()
    except OSError:
        return "no-headings", {}, set()     # exists but cannot be read: not a register
    entries, duplicates = parse_register(text)
    if not entries:
        return "no-headings", {}, set()
    return "ok", entries, duplicates


def _archive_dates(root: Path) -> Dict[str, str]:
    """change name → the LATEST ``YYYY-MM-DD`` an archive directory of it carries."""
    out: Dict[str, str] = {}
    try:
        subs = list((root / CHANGES_REL / ARCHIVE_DIR).iterdir())
    except OSError:
        return out
    for sub_dir in subs:
        match = _DATE_PREFIX.match(sub_dir.name)
        if match:
            name = sub_dir.name[match.end():]
            date = match.group(0)[:10]
            if date > out.get(name, ""):
                out[name] = date
    return out


def _register_text(root: Path, get: Getter, name: str) -> str:
    """The register's text, for the "is this id mentioned anywhere" question — the
    same path rule as :func:`_load_register`; anything unreadable reads as empty."""
    raw = get(KEY_BUG_REGISTER, project=name)
    value = str(raw) if raw not in (None, "") else DEFAULT_BUG_REGISTER
    try:
        resolved = (root / Path(value)).resolve()
        if not resolved.is_relative_to(root):
            return ""
        return resolved.read_text(encoding="utf-8", errors="replace")
    except (OSError, ValueError, RuntimeError):
        return ""


class _ProjectFacts:
    """Everything the check enumerates once per project: the change names and
    the bug register. The repository (commits) is read separately, once."""

    def __init__(self, root: Path, get: Getter, name: str):
        self.root = root
        self.active, self.archived, self.changes_unreadable = _enumerate_changes(root)
        self.register_state, self.register, self.register_duplicates = \
            _load_register(root, get, name)
        self.archived_dates = _archive_dates(root)
        self.register_text = _register_text(root, get, name) \
            if self.register_state == "ok" else ""


def _ref(git: GitRunner, root: Path) -> Tuple[Optional[str], Optional[str]]:
    """(ref, failure reason) — the same resolver and failure reasons the change
    source uses, adapted to this runner's (code, out, reason) shape."""
    last = {"reason": "git-failed"}

    def adapted(args: List[str], cwd: Path) -> Tuple[int, str]:
        code, out, reason = git(args, cwd)
        if reason is not None:
            last["reason"] = reason
            return 124, ""
        return code, out

    ref = resolve_ref(adapted, root)
    if ref is None:
        return None, last["reason"]
    return ref, None


def _load_commits(git: GitRunner, root: Path, earliest: float
                  ) -> Tuple[List[Tuple[float, str, str]], Optional[str]]:
    """(commits as (committer time, short sha, subject), failure reason). One
    ``git log`` for the whole project, newest first, from a day before the
    earliest ``first_seen`` that needs it; the exact per-record filter runs in
    the analysis. A failure reason is one of the fixed unreadable reasons."""
    code, out, reason = git(["rev-parse", "--show-toplevel"], root)
    if reason is not None:
        return [], reason
    top = str(out).strip()
    if code != 0 or not top:
        return [], "not-a-repository"
    try:
        if Path(top).resolve() != root:
            return [], "not-a-repository"
    except (OSError, ValueError, RuntimeError):
        return [], "not-a-repository"
    ref, ref_reason = _ref(git, root)
    if ref is None:
        return [], ref_reason
    since = max(0, int(earliest) - 86400)       # a day of slack; %ct decides exactly
    code, out, reason = git(["log", f"--since={since}", "--format=%ct|%h|%s", ref], root)
    if reason is not None:
        return [], reason
    if code != 0:
        return [], "git-failed"
    commits: List[Tuple[float, str, str]] = []
    for line in out.splitlines():
        parts = line.split("|", 2)
        if len(parts) != 3:
            continue
        try:
            commits.append((float(parts[0]), parts[1], parts[2]))
        except ValueError:
            continue
    return commits, None


# --------------------------------------------------------------------------- #
# what one trace names — pure functions
# --------------------------------------------------------------------------- #

def _whole_in(text: str, name: str, flags: int = 0) -> bool:
    return re.search(rf"(?<!{_EDGE}){re.escape(name)}(?!{_EDGE})", text, flags) is not None


def _named_changes(trace: str, active: Set[str], archived: Set[str]) -> List[Tuple[str, bool]]:
    """The change names the trace names, in order of first occurrence, each with
    whether it is ACTIVE (a name present in both places counts as active). A
    name with a hyphen occurs as a whole token; a name WITHOUT one is
    recognised only inside backticks (D9b) — an ordinary word of the trace is
    not a change named."""
    found: List[Tuple[int, str]] = []
    for name in sorted(active | archived):
        if not name:
            continue
        if "-" in name:
            match = re.search(rf"(?<!{_EDGE}){re.escape(name)}(?!{_EDGE})", trace)
        else:
            match = re.search(rf"`{re.escape(name)}`", trace)
        if match:
            found.append((match.start(), name))
    found.sort()
    return [(name, name in active) for _pos, name in found]


def _task_numbers(trace: str) -> List[str]:
    """A number is a task number only directly after the word ``task`` or
    ``tasks`` (case-insensitive, whitespace between), plus the numbers of the
    list that follows it — ``tasks 5.2, 5.3 and 6.1`` names all three (D9b)."""
    out: List[str] = []
    for word in _TASK_WORD.finditer(trace):
        pos = word.end()
        first = True
        while pos <= len(trace):
            match = _TASK_NUMBER.match(trace, pos)
            if match:
                if match.group(0) not in out:
                    out.append(match.group(0))
                pos = match.end()
                first = False
                continue
            sep = _TASK_SEP.match(trace, pos)
            if not first and sep and _TASK_NUMBER.match(trace, sep.end()):
                pos = sep.end()
                continue
            break
    return out


def _task_tail_unparsed(trace: str) -> bool:
    """Whether a task list in the trace goes on with a number this parser did not
    read (a range, an unknown separator). The first version stopped quietly, so
    ``tasks 5.2-5.4`` read as task 5.2 alone and closed on its tick while 5.3 and
    5.4 were open. An unread tail makes the reading unreadable instead."""
    for word in _TASK_WORD.finditer(trace):
        pos = word.end()
        first = True
        while pos <= len(trace):
            match = _TASK_NUMBER.match(trace, pos)
            if match:
                pos = match.end()
                first = False
                continue
            sep = _TASK_SEP.match(trace, pos)
            if not first and sep and _TASK_NUMBER.match(trace, sep.end()):
                pos = sep.end()
                continue
            break
        if not first and _TASK_TAIL.match(trace, pos):
            return True
    return False


def _bug_tokens(trace: str, register_state: str,
                register: Dict[str, Optional[str]]) -> Tuple[List[str], List[str]]:
    """(bug ids — tokens that equal a register heading —, bug-id-shaped tokens
    that the register does not hold). With no readable register every shaped
    token is shaped: nothing can be a heading id."""
    ids: List[str] = []
    shaped: List[str] = []
    for match in _BUG_SHAPE.finditer(trace):
        token = match.group(0)
        before = trace[match.start() - 1] if match.start() else ""
        after = trace[match.end()] if match.end() < len(trace) else ""
        if re.match(_EDGE, before) or re.match(_EDGE, after):
            continue
        if register_state == "ok":
            # The register decides what an id looks like. A token that equals an
            # entry in any letter case IS that entry (a lower-case ``b-12`` used to
            # read as absent, and a commit then closed it while the register said
            # open); a token whose prefix no entry uses (``utf-8``, ``sha-256``,
            # ``tier-1``) is not a bug id at all.
            entry = next((bid for bid in register if bid.lower() == token.lower()), None)
            if entry is not None:
                if entry not in ids:
                    ids.append(entry)
                continue
            if token.split("-", 1)[0] not in {bid.split("-", 1)[0] for bid in register}:
                continue
        elif not token.split("-", 1)[0].isupper():
            continue                # without a register only an UPPER-CASE prefix reads as an id
        if token not in shaped:
            shaped.append(token)
    return ids, shaped


def _file_tokens(trace: str, root: Path) -> List[Tuple[str, Path]]:
    """Whitespace tokens that contain ``/`` or end in a dot-extension, resolved
    against the project root and kept only when they stay inside it — ``..``
    escapes and absolute paths outside the project are not read at all."""
    out: List[Tuple[str, Path]] = []
    for raw in trace.split():
        token = raw.strip(_TOKEN_STRIP)
        if not token:
            continue
        if "/" not in token and not _DOT_EXT.search(token):
            continue
        try:
            resolved = (root / Path(token)).resolve()
        except (OSError, ValueError, RuntimeError):
            continue
        if resolved.is_relative_to(root):
            out.append((token, resolved))
    return out


def _task_map(text: str) -> Dict[str, bool]:
    """task number → ticked, off the ``- [ ] <number>`` / ``- [x] <number>``
    lines of a change's tasks.md. A trailing dot after the number
    (``- [ ] 5.2. work``) is accepted (D9b)."""
    out: Dict[str, bool] = {}
    for match in _TASK_LINE.finditer(text):
        ticked = match.group(1) in ("x", "X")
        out[match.group(2)] = out.get(match.group(2), True) and ticked
    return out


def _checkbox_counts(text: str) -> Tuple[int, int]:
    """(ticked, unticked) over EVERY checkbox line of a tasks.md, numbered or
    not (D9b) — an unnumbered open checkbox is open work, not invisible."""
    ticked = unticked = 0
    for line in text.splitlines():
        match = _CHECKBOX_LINE.match(line)
        if not match:
            continue
        if match.group(1) in ("x", "X"):
            ticked += 1
        else:
            unticked += 1
    return ticked, unticked


def _first_word(state_text: str) -> str:
    words = state_text.strip().lstrip("*_` ").split()
    return (words[0].strip("*_`") if words else "").strip() or "open"


def _state_closes(state_text: str) -> bool:
    return _CLOSING_STATE.match(state_text) is not None \
        and _NOT_REALLY.search(state_text[:80]) is None


# --------------------------------------------------------------------------- #
# one record's readings
# --------------------------------------------------------------------------- #

def _analyse(trace: str, first_seen: Optional[float], facts: _ProjectFacts,
             commits: List[Tuple[float, str, str]], git_reason: Optional[str]
             ) -> Tuple[str, str]:
    """(result, observation) of one trace, D9a's order deciding: any
    ``still-open`` wins, then any ``unreadable``, then any ``closed``, then any
    ``hint``; the stored observation is the deciding reading that comes first in
    the stable order change → task → register → commit → file. A record without
    a usable ``first_seen`` gets no commit reading at all (D9b)."""
    trace = _cap(trace)
    named = _named_changes(trace, facts.active, facts.archived)
    numbers = _task_numbers(trace) if len(named) == 1 else []
    bug_ids, bug_shaped = _bug_tokens(trace, facts.register_state, facts.register)
    files = _file_tokens(trace, facts.root)
    # D9b: a commit closes ONLY through a bug id or bug-id-shaped token the
    # readable register has no entry for; a commit that names a change — active
    # or archived — is a hint (an archived change closes through the archive
    # reading anyway).
    register_text = getattr(facts, "register_text", "") or ""
    mentioned = [token for token in bug_shaped if facts.register_state == "ok"
                 and _whole_in(register_text, token, flags=re.IGNORECASE)]
    close_tokens = [token for token in bug_shaped
                    if facts.register_state == "ok" and token not in mentioned]
    tail_unparsed = bool(numbers) and _task_tail_unparsed(trace)

    readings: List[Tuple[int, str, str]] = []   # (category order, class, observation)

    for change_name, is_active in named:
        if not is_active:
            date = (getattr(facts, "archived_dates", None) or {}).get(change_name)
            if first_seen is not None and date and \
                    date <= time.strftime("%Y-%m-%d", time.localtime(first_seen)):
                # Archived on the day the work was last seen open, or before it: the
                # session knew of that archive and still left something open.
                readings.append((0, "hint", f"change {change_name} was archived by "
                                            f"the day this was last seen open"))
            else:
                readings.append((0, "closed", f"change {change_name} archived"))
            continue
        try:
            resolved = (facts.root / CHANGES_REL / change_name / "tasks.md").resolve()
            if not resolved.is_relative_to(facts.root):
                readings.append((1, "unreadable", "unreadable: change-unreadable"))
                continue
            text = resolved.read_text(encoding="utf-8", errors="replace")
        except FileNotFoundError:
            text = None
        except (OSError, ValueError, RuntimeError):
            readings.append((1, "unreadable", "unreadable: change-unreadable"))
            continue
        if numbers:
            # A named task is the reading of its change; the aggregate does not apply.
            tasks = _task_map(text) if text is not None else {}
            for num in numbers:
                ticked = tasks.get(num)
                if ticked is None:
                    readings.append((1, "unreadable", "unreadable: shape-not-recognised"))
                elif ticked:
                    readings.append((1, "closed", f"task {num} ticked"))
                else:
                    readings.append((1, "still-open", f"task {num} open"))
            if tail_unparsed:
                readings.append((1, "unreadable", "unreadable: shape-not-recognised"))
            continue
        ticked, unticked = _checkbox_counts(text) if text is not None else (0, 0)
        if ticked + unticked:
            if unticked:
                readings.append((0, "still-open",
                                 f"{change_name} has {unticked} open task(s)"))
            else:
                readings.append((0, "closed", f"every task of {change_name} ticked"))
        # no tasks.md, or no checkbox line: no reading from the tasks

    if bug_shaped and facts.register_state != "ok":
        reason = "missing" if facts.register_state == "missing" else "shape-not-recognised"
        readings.append((2, "unreadable", f"unreadable: {reason}"))
    else:
        if mentioned:
            # The register names this id somewhere that is not an entry heading the
            # parser recognises (another heading level, ``### Bug B-12``): it is not
            # absent, and its state was not read.
            readings.append((2, "unreadable", "unreadable: shape-not-recognised"))
        for bid in bug_ids:
            if bid in facts.register_duplicates:
                readings.append((2, "unreadable", "unreadable: shape-not-recognised"))
                continue
            state_text = facts.register.get(bid)
            if state_text is None:
                readings.append((2, "unreadable", "unreadable: shape-not-recognised"))
            elif _state_closes(state_text):
                readings.append((2, "closed",
                                 f"register entry {bid} {_first_word(state_text)}"))
            else:
                readings.append((2, "still-open", f"register entry {bid} open"))

    if first_seen is not None and (named or bug_ids or bug_shaped
                                   or _WORD.search(trace)):
        # A record without a usable first_seen gets no commit reading at all —
        # not a close, not a hint, not a git failure (D9b). And a git failure
        # reads unreadable only for a record whose trace names a change, a bug
        # id or a bug-id-shaped token: for one that could at most have hinted
        # on a free word, a hint nobody could read is not an unreadable trace.
        if git_reason is not None:
            if named or bug_ids or bug_shaped:
                readings.append((3, "unreadable", f"unreadable: {git_reason}"))
        else:
            close_obs: Optional[str] = None
            name_hint: Optional[str] = None
            word_hint: Optional[str] = None
            skip = {token.lower() for token in bug_ids + bug_shaped}
            skip.update(name.lower() for name, _active in named)
            words: List[str] = []
            for word in _WORD.findall(trace):
                lowered = word.lower()
                if lowered not in skip and lowered not in words:
                    words.append(lowered)
            for ct, sha, subject in commits:
                if ct <= first_seen:
                    continue                # only commits after this record began
                if close_obs is None:
                    for token in close_tokens:
                        if _whole_in(subject, token):
                            close_obs = f"commit {sha} names {token}"
                            break
                if name_hint is None:
                    for name, _active in named:
                        if _whole_in(subject, name):
                            name_hint = f"a commit names {name}"
                            break
                if word_hint is None:
                    for lowered in words:
                        if _whole_in(subject, lowered, flags=re.IGNORECASE):
                            word_hint = "a commit mentions a word of the trace"
                            break
                if close_obs is not None and name_hint is not None \
                        and word_hint is not None:
                    break
            if close_obs is not None:
                readings.append((3, "closed", close_obs))
            if name_hint is not None:
                readings.append((3, "hint", name_hint))
            if word_hint is not None:
                readings.append((3, "hint", word_hint))

    for token, path in files:
        try:
            if path.exists():
                readings.append((4, "hint", f"{token} exists"))
        except (OSError, ValueError, RuntimeError):
            continue

    classes = {cls for _order, cls, _obs in readings}
    for cls in ("still-open", "unreadable", "closed", "hint"):
        if cls in classes:
            observation = next(obs for _order, c, obs in readings if c == cls)
            return cls, observation
    return "no-trace", ""


# --------------------------------------------------------------------------- #
# the check — analyse everything, then mutate (an exception changes no record)
# --------------------------------------------------------------------------- #

def _first_seen_of(rec: Dict[str, Any]) -> Optional[float]:
    """A positive finite number, or None when the record's ``first_seen`` is
    missing or unusable (D9b): with None the record gets no commit reading at
    all — ``0.0`` would make every commit in history "after first_seen"."""
    return _usable_time(rec.get("first_seen"))


def _usable_time(raw: Any) -> Optional[float]:
    try:
        value = float(raw)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(value) or value <= 0:
        return None
    return value


def _reference_of(rec: Dict[str, Any]) -> Optional[float]:
    """The time "after which" an observation counts for this record: the END OF THE
    SESSION the candidate came from when the record carries it, else ``first_seen``.
    A session is read hours or weeks after it ended, and the work is often finished
    in between — measured against ``first_seen`` (the night the finder ran) that
    finishing commit or archive would be "before" and close nothing."""
    end = _usable_time(rec.get("session_end"))
    return end if end is not None else _first_seen_of(rec)


def _needs_commits(trace: str, facts: _ProjectFacts) -> bool:
    """Whether a record could get ANY commit reading — it names a change, a bug
    id or a bug-id-shaped token, or it holds a word a subject could hint on.
    These are the records the one ``git log`` is loaded for (D9b: the window is
    computed only over these, and git is not called when there is none)."""
    named = _named_changes(trace, facts.active, facts.archived)
    bug_ids, bug_shaped = _bug_tokens(trace, facts.register_state, facts.register)
    return bool(named or bug_ids or bug_shaped or _WORD.search(trace))


def check(ledger: Dict[str, Any], root: Path, name: str, get: Getter, git: GitRunner,
          now: float) -> Dict[str, int]:
    """Run the trace check on one project's ledger (in place) and return the
    counts. The analysis of every record completes before any record is
    touched, so an exception leaves the ledger exactly as it was — the scan's
    caller counts the checked records as unreadable and changes nothing. Each
    record's analysis runs in its own try: one record that raises reads
    ``unreadable: shape-not-recognised`` and the others still run."""
    root = Path(root).resolve()
    records = checked_records(ledger)
    counts = empty_counts()
    counts["checked"] = len(records)
    if not records:
        return counts
    facts = _ProjectFacts(root, get, name)
    if facts.changes_unreadable:
        # Nothing closes on a partial view of the project's changes (D9b):
        # every checked record reads change-unreadable.
        for _tid, rec in records:
            rec["trace_result"] = "unreadable"
            rec["trace_observation"] = "unreadable: change-unreadable"
            rec["trace_checked_at"] = now
            counts["unreadable"] += 1
        logger.info("threads trace: checked=%d unreadable=%d (change-unreadable)",
                    counts["checked"], counts["unreadable"])
        return counts
    prepared: List[Tuple[str, Dict[str, Any], str, Optional[float]]] = []
    for tid, rec in records:
        prepared.append((tid, rec, _cap(str(rec.get("trace") or "")),
                         _reference_of(rec)))
    needs = [first_seen is not None and _needs_commits(trace, facts)
             for _tid, _rec, trace, first_seen in prepared]
    commits: List[Tuple[float, str, str]] = []
    git_reason: Optional[str] = None
    if any(needs):
        earliest = min(first_seen for pos, (_tid, _rec, _trace, first_seen)
                       in enumerate(prepared) if needs[pos])
        commits, git_reason = _load_commits(git, root, earliest)
    analysed: List[Tuple[str, Dict[str, Any], str, str]] = []
    for pos, (tid, rec, trace, first_seen) in enumerate(prepared):
        try:
            result, observation = _analyse(trace, first_seen, facts, commits, git_reason)
        except Exception as exc:             # noqa: BLE001 — one record must not sink the project
            logger.warning("threads trace: a record could not be analysed (%s)",
                           type(exc).__name__)
            result, observation = "unreadable", "unreadable: shape-not-recognised"
        analysed.append((tid, rec, result, observation))
    for tid, rec, result, observation in analysed:
        rec["trace_result"] = result
        rec["trace_observation"] = observation
        rec["trace_checked_at"] = now
        counts[result] += 1
        state = rec.get("state")
        mine = state == "closed" \
            and isinstance(rec.get("closed"), dict) \
            and rec["closed"].get("kind") == "by-trace" \
            and rec["closed"].get("by") == "trace-check"
        if result == "closed" and state in ("candidate", "open", "later"):
            rec["state"] = "closed"
            rec["closed"] = {"kind": "by-trace", "by": "trace-check", "at": now,
                             "evidence": observation, "was": state,
                             "was_later_until": rec.get("later_until")}
            rec.pop("later_until", None)
        elif result == "still-open" and mine:
            # Only still-open reopens: a hint, an unreadable or a no-trace on a
            # record this check closed leaves it closed. A `later` record gets
            # its snooze date back, so the owner's postponement survives the
            # round trip (D9b); a `was` nobody recognises reopens as candidate.
            was = rec["closed"].get("was")
            if was not in ("candidate", "open", "later"):
                was = "candidate"
            if was == "later" and not rec["closed"].get("was_later_until"):
                was = "candidate"            # a snooze with no date would show as open
            rec["state"] = was
            rec["later_until"] = rec["closed"].get("was_later_until") \
                if was == "later" else None
            rec["closed"] = None
            counts["reopened"] += 1
        logger.debug("threads trace: %s %s", tid, result)
    logger.info("threads trace: checked=%d closed=%d reopened=%d still-open=%d hint=%d "
                "no-trace=%d unreadable=%d", counts["checked"], counts["closed"],
                counts["reopened"], counts["still-open"], counts["hint"],
                counts["no-trace"], counts["unreadable"])
    return counts
