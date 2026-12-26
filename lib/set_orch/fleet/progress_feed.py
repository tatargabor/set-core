"""set-progress — one Discord channel for what was finished, across every project.

OpenSpec change: progress-feed.

A milestone is measured, never declared: a change directory that appears under
``openspec/changes/archive/`` on a registered project's default branch, or a new
tag. ``scan`` (run by a user timer every five minutes) posts one short message per
milestone into one Discord channel through the question relay's existing bot and
token — no second bot, no new credential, no new dependency.

Kept readable by construction: the first sight of a project is a silent baseline;
more than ``progress_feed.rollup_over`` milestones of one kind in one project in
one scan become one roll-up message; a milestone another machine already posted
(the channel's first line and commit hash match) is not repeated; a scan posts at
most 20 messages; archived registry entries, ``progress_feed.skip`` patterns and
switched-off kinds (``progress_feed.kinds``) filter the rest.

State lives outside every repository and holds hashes only — no project, change or
tag name ever lands on this machine's disk through the feed (the channel receives
them; that is its purpose and the owner's choice). Log lines carry counts and error
class names only.
"""

from __future__ import annotations

import argparse
import fcntl
import fnmatch
import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

from .. import glm_read, local_config
from ..project_registry import load_projects
from .relay_discord import Discord, DiscordError, Opener, read_token, unit_dir

logger = logging.getLogger(__name__)

KEY_CHANNEL = "progress_feed.channel_id"
KEY_SKIP = "progress_feed.skip"
KEY_KINDS = "progress_feed.kinds"
KEY_ROLLUP = "progress_feed.rollup_over"

DEFAULT_KINDS = "archive,tag,announce"
DEFAULT_ROLLUP = 5
SCAN_KINDS = ("archive", "tag")
ANNOUNCE_KINDS = ("done", "deploy", "release", "milestone")
EMOJI = {"archive": "✅", "tag": "🏷️", "done": "✅", "deploy": "🚀", "release": "🏷️",
         "milestone": "🏁"}

PROPOSAL_LIMIT = 200
LIST_LIMIT = 300
ANNOUNCE_LIMIT = 300
MAX_MESSAGES = 20
GIT_TIMEOUT_S = 15
#: The runner's sentinel for "git could not be started, failed, or timed out" —
#: never a code git itself returns for an ordinary answer such as "ref absent"
#: (git answers 1 there). Callers use it to skip a project instead of reading
#: the failure as "the branch does not exist".
GIT_UNAVAILABLE = 124

ARCHIVE_ROOT = "openspec/changes/archive"
UNIT_NAME = "set-progress"
ENV_STATE_DIR = "SET_PROGRESS_FEED_DIR"
CHANNEL_ID_RE = re.compile(r"^\d{5,25}$")

GitRunner = Callable[[List[str], Path], Tuple[int, str]]
Getter = Callable[..., Any]
#: ``refname`` cannot contain these (git ref format rules), so they are safe field
#: separators for the for-each-ref line format. ``%00`` is passed as TEXT — git expands
#: it to a NUL in the output; an actual NUL cannot ride in argv.
TAG_FIELDS = ("name", "type", "sha", "peeled", "tagger", "subject", "created")
TAG_FORMAT = ("%(refname:short)%00%(objecttype)%00%(objectname)%00%(*objectname)"
              "%00%(taggername)%00%(contents:subject)%00%(creatordate:unix)")


def _text(value: Any) -> str:
    return str(value).strip() if value is not None else ""


# --------------------------------------------------------------------------- #
# state — hashes only, outside every repository
# --------------------------------------------------------------------------- #

def state_dir() -> Path:
    override = os.environ.get(ENV_STATE_DIR)
    if override:
        return Path(override)
    xdg = os.environ.get("XDG_STATE_HOME")
    base = Path(xdg) if xdg else Path.home() / ".local" / "state"
    return base / "set-core" / "progress-feed"


def project_key(path: Path) -> str:
    """SHA-256 of the resolved path, 16 hex — the state never holds a project name."""
    return hashlib.sha256(str(path).encode("utf-8")).hexdigest()[:16]


def milestone_key(kind: str, item: str) -> str:
    """SHA-256 of ``kind:item``, 16 hex — the state never holds a change or tag name."""
    return hashlib.sha256(f"{kind}:{item}".encode("utf-8")).hexdigest()[:16]


def _empty_state() -> Dict[str, Any]:
    return {"projects": {}, "last_scan": None}


def load_state(directory: Path) -> Dict[str, Any]:
    """The seen sets, as sets in memory (a sorted list in the file). A state file that
    exists but cannot be read, decoded, parsed, or is not the expected shape (a project
    value must be a list of strings) is ONE warning with the error class name only, and
    is treated as no state — every project baselines again. A missing file stays
    silent. Creates nothing."""
    path = directory / "state.json"
    try:
        raw = path.read_text(encoding="utf-8")
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError("not a dict")
        projects_in = data.get("projects", {})
        if not isinstance(projects_in, dict):
            raise ValueError("projects is not a dict")
        projects: Dict[str, Set[str]] = {}
        for key, value in projects_in.items():
            if not isinstance(value, list) or not all(isinstance(x, str) for x in value):
                raise ValueError("a seen set is not a list of strings")
            projects[key] = set(value)
    except FileNotFoundError:
        return _empty_state()
    except (OSError, ValueError, TypeError, RecursionError) as exc:
        logger.warning("progress feed: the state file cannot be read or parsed (%s); "
                       "every project baselines again", type(exc).__name__)
        return _empty_state()
    return {"projects": projects, "last_scan": data.get("last_scan")}


def save_state(directory: Path, state: Dict[str, Any]) -> None:
    """Atomic, owner-only: 0700 directory, 0600 file, tmp file + fsync + rename.
    Sets become sorted lists in the file; in memory they stay sets."""
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        os.chmod(directory, 0o700)
    except OSError:
        pass
    serial = dict(state)
    serial["projects"] = {k: sorted(v) if isinstance(v, (set, frozenset)) else v
                          for k, v in (state.get("projects") or {}).items()}
    tmp = directory / "state.json.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(json.dumps(serial, indent=1, sort_keys=True) + "\n")
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, directory / "state.json")
    os.chmod(directory / "state.json", 0o600)
    try:                                   # best effort: make the rename itself durable
        dfd = os.open(directory, os.O_RDONLY)
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)
    except OSError:
        pass


class ScanLock:
    """Non-blocking flock on ``<state>/lock``; two scans never overlap. The file is
    opened in the constructor, so an OSError while opening is the caller's to catch."""

    def __init__(self, directory: Path):
        self.path = directory / "lock"
        self.fd: Optional[int] = os.open(self.path, os.O_CREAT | os.O_RDWR, 0o600)

    def __enter__(self) -> bool:
        try:
            fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            os.close(self.fd)
            self.fd = None
            return False
        return True

    def __exit__(self, *exc: Any) -> None:
        if self.fd is not None:
            fcntl.flock(self.fd, fcntl.LOCK_UN)
            os.close(self.fd)
            self.fd = None


# --------------------------------------------------------------------------- #
# git — read-only, injectable, never raising
# --------------------------------------------------------------------------- #

#: Set by git itself when it runs a hook — inherited, they would point every read at
#: the wrong repository.
_GIT_ENV_DROP = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR",
                 "GIT_OBJECT_DIRECTORY", "GIT_NAMESPACE", "GIT_PREFIX")


def _run_git(args: List[str], cwd: Path) -> Tuple[int, str]:
    """(code, stdout). GIT_UNAVAILABLE means git could not be started, failed or timed
    out — a different fact from an ordinary non-zero answer such as "ref absent" (1).
    ``core.quotepath=off`` and an explicit UTF-8 decode keep non-ASCII names intact."""
    env = {k: v for k, v in os.environ.items() if k not in _GIT_ENV_DROP}
    env["GIT_OPTIONAL_LOCKS"] = "0"
    try:
        # BYTES, decoded here: ``encoding=`` would turn on universal newlines and a lone
        # CR in a commit subject or a name would become a newline.
        proc = subprocess.run(["git", "-c", "core.quotepath=off", *args], cwd=str(cwd),
                              capture_output=True, timeout=GIT_TIMEOUT_S, env=env)
        return proc.returncode, proc.stdout.decode("utf-8", errors="replace")
    except (OSError, subprocess.TimeoutExpired) as exc:
        logger.debug("progress feed: git %s failed (%s)", args[0], type(exc).__name__)
        return GIT_UNAVAILABLE, ""


def _ref_exists(git: GitRunner, cwd: Path, ref: str) -> Optional[bool]:
    """True/False for present/absent; None when git itself failed — the caller must
    skip the project, never read that as "the branch does not exist"."""
    code, out = git(["rev-parse", "--verify", "--quiet", ref], cwd)
    if code not in (0, 1):
        return None
    return code == 0 and _text(out) != ""


def resolve_ref(git: GitRunner, cwd: Path) -> Optional[str]:
    """origin/HEAD's branch, used as its LOCAL branch → local main → local master →
    HEAD, as a fully qualified ``refs/heads/<branch>``. None when a git call failed while resolving: the project is skipped for
    this scan; it never falls through to HEAD."""
    code, out = git(["symbolic-ref", "--short", "--quiet", "refs/remotes/origin/HEAD"], cwd)
    if code not in (0, 1):
        return None
    remote = _text(out) if code == 0 else ""
    if "/" in remote:
        branch = remote.split("/", 1)[1]
        exists = _ref_exists(git, cwd, f"refs/heads/{branch}")
        if exists is None:
            return None
        if exists:
            return f"refs/heads/{branch}"    # qualified: a TAG of that name must not win
    for branch in ("main", "master"):
        exists = _ref_exists(git, cwd, f"refs/heads/{branch}")
        if exists is None:
            return None
        if exists:
            return f"refs/heads/{branch}"
    return "HEAD"


def list_archives(git: GitRunner, cwd: Path, ref: str) -> Optional[List[str]]:
    """Directories directly under the archive root in the ref's tree; None = git failed."""
    code, out = git(["ls-tree", "-d", "--name-only", ref, ARCHIVE_ROOT + "/"], cwd)
    if code != 0:
        return None
    names = []
    for line in out.split("\n"):
        name = line.rstrip("/").rsplit("/", 1)[-1].strip()
        if name:
            names.append(name)
    return names


def list_tags(git: GitRunner, cwd: Path) -> Optional[List[Dict[str, str]]]:
    code, out = git(["for-each-ref", "refs/tags", f"--format={TAG_FORMAT}"], cwd)
    if code != 0:
        return None
    tags = []
    for line in out.split("\n"):
        if not line.strip():
            continue
        parts = line.split("\x00")
        if len(parts) != len(TAG_FIELDS):
            continue
        tags.append(dict(zip(TAG_FIELDS, parts)))
    return tags


class DetailUnavailable(Exception):
    """A detail lookup's git call could not run (timeout / not started) — a different
    fact from "ran fine, found nothing". The milestone must stay unseen."""


def _available(code: int) -> None:
    if code == GIT_UNAVAILABLE:
        raise DetailUnavailable()


@dataclass
class Milestone:
    kind: str                      # "archive" | "tag"
    item: str                      # the archive directory's or the tag's name
    date: float = 0.0              # committer date of the adding commit / tag creation
    author: str = ""
    sha: str = ""                  # always the first 8 characters of the full hash
    second: str = ""               # the proposal line / an annotated tag's subject


@dataclass
class ProjectNames:
    """The names a project holds — all a baseline or an unchanged scan ever needs.
    The archive/tag detail lookups run only for milestones that are candidates to
    post, so a baseline of a project with 300 archives costs one ``ls-tree``."""
    ref: str
    archives: List[str]
    tags: List[Dict[str, str]]


def read_names(git: GitRunner, path: Path) -> Optional[ProjectNames]:
    """The project's ref, archive directory names and tag entries, in three cheap git
    calls plus the ref resolution — no ``git log`` and no ``git show``. None when the
    project must be skipped (not a repo root, git failed or timed out)."""
    code, top = git(["rev-parse", "--show-toplevel"], path)
    if code != 0 or not _text(top) or Path(_text(top)).resolve() != path:
        return None                    # a subdirectory of another repository is not a root
    ref = resolve_ref(git, path)
    if ref is None:
        return None
    dirs = list_archives(git, path, ref)
    if dirs is None:
        return None
    tags = list_tags(git, path)
    if tags is None:
        return None
    return ProjectNames(ref=ref, archives=dirs, tags=tags)


def archive_detail(git: GitRunner, cwd: Path, ref: str, name: str) -> Milestone:
    """The oldest commit that added a file under the archive directory, and the proposal
    line. Called only for a milestone that is a candidate to post — never for a seen
    one and never during a baseline.

    The oldest, not the newest: an archive finished with ``git mv`` shows as an add
    under a path-limited log, and the first add is the moment the work was finished.
    When that yields nothing (a history rewritten past the add), the newest commit
    touching the directory is used — a milestone with a later author is better than a
    milestone with none.
    """
    path = f"{ARCHIVE_ROOT}/{name}"
    ms = Milestone("archive", name)
    code, out = git(["log", "--diff-filter=A", "--format=%H%x09%an%x09%ct", ref, "--", path], cwd)
    _available(code)
    lines = [l for l in (out.split("\n") if code == 0 else []) if l.strip()]
    if not lines:
        code, out = git(["log", "-1", "--format=%H%x09%an%x09%ct", ref, "--", path], cwd)
        _available(code)
        lines = [l for l in (out.split("\n") if code == 0 else []) if l.strip()]
    if lines:
        parts = lines[-1].split("\t")           # the LAST line is the oldest add
        if len(parts) == 3:
            ms.sha, ms.author, ms.date = parts[0][:8], parts[1], float(parts[2] or 0)
    code, text = git(["show", "--no-textconv", f"{ref}:{path}/proposal.md"], cwd)
    _available(code)
    if code == 0:
        ms.second = proposal_line(text)
    return ms


def tag_detail(git: GitRunner, cwd: Path, tag: Dict[str, str]) -> Milestone:
    """Only an annotated tag carries a subject — a lightweight tag's `contents:subject`
    is the commit's, which is NOT a tag subject and must not become the message's
    second line. A subject equal to the tag's own name (stripped, case-insensitive)
    is not repeated either. The hash is the peeled commit's, cut to 8 here — never
    git's own abbreviation, whose length differs between clones."""
    annotated = tag.get("type") == "tag"
    name = _text(tag.get("name"))
    ms = Milestone("tag", name, date=float(tag.get("created") or 0),
                   author=_text(tag.get("tagger")),
                   sha=(_text(tag.get("peeled")) or _text(tag.get("sha")))[:8])
    if annotated and _text(tag.get("subject")) \
            and _text(tag.get("subject")).lower() != name.lower():
        ms.second = _text(tag.get("subject"))
    if not ms.author and ms.sha:
        code, out = git(["log", "-1", "--format=%H%x09%an", ms.sha, "--"], cwd)
        _available(code)
        if code == 0 and "\t" in out:
            sha, author = out.split("\t", 1)
            ms.sha = ms.sha or sha.strip()[:8]
            ms.author = author.strip()
    return ms


# --------------------------------------------------------------------------- #
# messages — pure
# --------------------------------------------------------------------------- #

_DATE_PREFIX = re.compile(r"^\d{4}-\d{2}-\d{2}-")
_LIST_ITEM = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+(.*)$")


def neutralise(text: str) -> str:
    """Project-controlled text that sits MID-LINE (project name, item names, roll-up
    lists, announce text, author): newlines removed, a run of three or more backticks
    collapsed to one (so no code fence can swallow the author line), and ``](`` escaped
    so no masked link is formed. NOTHING else — a tag ``1.2.0`` stays ``1.2.0``. Single
    and double backticks stay: inline code renders fine."""
    text = one_line(text)
    text = re.sub(r"`{3,}", "`", text)
    return text.replace("](", "]\\(")


def neutralise_line_start(text: str) -> str:
    """Text that STARTS a line (the proposal line, an annotated tag's subject): all of
    :func:`neutralise`, plus the escape of a line start Discord would read as a list,
    heading, quote or small text — ``1.`` becomes ``1\\.`` and a leading ``#``, ``>``,
    ``-``, ``*``, ``+`` gets a backslash in front."""
    text = neutralise(text)
    if re.match(r"^\d+\.\s", text):          # an ordered-list marker, not a version `1.2.0`
        return re.sub(r"^(\d+)\.", lambda m: m.group(1) + "\\.", text)
    # Only a real block marker: `# `, `## `, `### `, `> `, `>>> `, `-# `, `- `, `* `, `+ `.
    # A line that merely STARTS with the character (`**bold**`, `-flag`, `#123`) is left
    # alone — escaping it shows a stray backslash-star and breaks the bold.
    if re.match(r"^(?:#{1,3}|>|>>>|-#|[-*+])\s", text):
        return "\\" + text
    return text


def display_name(item: str) -> str:
    """The change name with its leading ``YYYY-MM-DD-`` removed."""
    return _DATE_PREFIX.sub("", item)


def display_item(kind: str, item: str) -> str:
    """How an item is shown: the date prefix is stripped for archives only — a tag
    name is shown whole — and the name is neutralised like any project text."""
    name = display_name(item) if kind == "archive" else item
    return neutralise(name)


def one_line(text: str) -> str:
    return " ".join(text.split())


def cut(text: str, limit: int) -> str:
    """One line, at most `limit` characters INCLUDING the trailing ``…``, cut on a word boundary."""
    text = one_line(text)
    if len(text) <= limit:
        return text
    head = text[:limit - 1]
    idx = head.rfind(" ")
    if idx > 0:
        head = head[:idx]
    return head.rstrip() + "…"


def proposal_line(text: str) -> str:
    """The first item under ``## What Changes`` — the project's own words, lines joined, marker
    removed. Empty when the proposal or the section is absent."""
    lines = text.split("\n")
    for i, line in enumerate(lines):
        if line.startswith("##"):
            if not line.strip().lower().startswith("## what changes"):
                continue
            for j in range(i + 1, len(lines)):
                cont = lines[j]
                if cont.lstrip().startswith("#"):
                    break                          # the next section
                m = _LIST_ITEM.match(cont)
                if m:
                    parts = [m.group(1)]
                    for follow in lines[j + 1:]:
                        if not follow.strip() or follow.lstrip().startswith("#") or _LIST_ITEM.match(follow):
                            break
                        parts.append(follow.strip())
                    return one_line(" ".join(parts))
            return ""                              # the section holds no list item
    return ""


def first_line(kind: str, project: str, item: str) -> str:
    return f"{EMOJI[kind]} **{neutralise(project)}** · {display_item(kind, item)}"


def milestone_message(project: str, ms: Milestone) -> str:
    lines = [first_line(ms.kind, project, ms.item)]
    if ms.second:
        lines.append(cut(neutralise_line_start(ms.second), PROPOSAL_LIMIT))
    author = neutralise(ms.author)
    sha = (ms.sha or "")[:8]
    if author and sha:
        lines.append(f"-# {author} · {sha}")
    elif author or sha:
        lines.append(f"-# {author or sha}")
    return "\n".join(lines)                        # the author line is always the last


def rollup_message(project: str, kind: str, items: Sequence[str]) -> str:
    noun = "changes archived" if kind == "archive" else "tags"
    names = cut(", ".join(display_item(kind, i) for i in sorted(items)), LIST_LIMIT)
    return f"{EMOJI[kind]} **{neutralise(project)}** · {len(items)} {noun}\n{names}"


def announce_message(project: str, text: str, author: str, kind: str) -> str:
    lines = [f"{EMOJI[kind]} **{neutralise(project)}** · {cut(neutralise(text), ANNOUNCE_LIMIT)}"]
    author = neutralise(author)
    if author:
        lines.append(f"-# {author}")
    return "\n".join(lines)


# --------------------------------------------------------------------------- #
# config
# --------------------------------------------------------------------------- #

def skip_patterns(get: Getter) -> List[str]:
    raw = _text(get(KEY_SKIP))
    return [p.strip() for p in raw.split(",") if p.strip()]


def skipped(name: str, get: Getter) -> bool:
    return any(fnmatch.fnmatchcase(name, pattern) for pattern in skip_patterns(get))


def enabled_kinds(get: Getter) -> Set[str]:
    raw = _text(get(KEY_KINDS))
    known = {k.strip() for k in DEFAULT_KINDS.split(",")}
    items = {k.strip().lower() for k in raw.split(",") if k.strip()} if raw else set()
    unknown = items - known
    if unknown:
        logger.warning("progress feed: %s holds %d unknown kind(s); ignored", KEY_KINDS, len(unknown))
    return (items & known) or known


def rollup_over(get: Getter) -> int:
    raw = _text(get(KEY_ROLLUP))
    try:
        value = int(raw)
    except ValueError:
        if raw:
            logger.warning("progress feed: %s is not a number; using %s", KEY_ROLLUP, DEFAULT_ROLLUP)
        return DEFAULT_ROLLUP
    return value if value >= 1 else DEFAULT_ROLLUP


# --------------------------------------------------------------------------- #
# the world — every outside seam injectable
# --------------------------------------------------------------------------- #

@dataclass
class World:
    get: Getter = local_config.get
    set_value: Callable[[str, Any], Any] = local_config.set_value
    projects: Callable[[], List[dict]] = load_projects
    git: GitRunner = _run_git
    now: Callable[[], float] = time.time
    client: Optional[Discord] = None
    opener: Optional[Opener] = None            # used when a client must be built here
    systemctl: Callable[..., Any] = subprocess.run
    state_dir: Optional[Path] = None
    units: Optional[Path] = None                # where the timer files land; None = the real unit dir
    out: Callable[[str], None] = print

    def discord(self) -> Optional[Discord]:
        """The relay's client when a token is configured; None when it is not."""
        if self.client is not None:
            return self.client
        token = read_token()
        if not token:
            return None
        return Discord(token, opener=self.opener) if self.opener is not None else Discord(token)


class RegistryUnreadable(Exception):
    """The project registry loader raised."""


def watched_projects(w: World) -> Tuple[List[dict], int]:
    """The registry entries a scan reads — not archived, not skip-matched — and the
    filtered count. A loader that raises is one warning and RegistryUnreadable."""
    watched, filtered = [], 0
    try:
        registry = list(w.projects() or [])
    except Exception as exc:
        logger.warning("progress feed: the project registry cannot be read (%s)",
                       type(exc).__name__)
        raise RegistryUnreadable() from exc
    denied_names, denied_paths = glm_read.denied_registry_sets(registry, get=w.get)
    for p in registry:
        name = _text(p.get("name"))
        path_text = _text(p.get("path"))
        if (p.get("archived") or skipped(name, w.get)
                or glm_read.is_denied(name, path_text or None,
                                      denied_names=denied_names,
                                      denied_paths=denied_paths, get=w.get)):
            filtered += 1
        else:
            watched.append(p)
    return watched, filtered


# --------------------------------------------------------------------------- #
# scan
# --------------------------------------------------------------------------- #

def _collect(state: Dict[str, Any], w: World, kinds: Set[str], mark_all: bool = False
             ) -> Tuple[List[Tuple[str, Milestone, str, str]], Dict[str, Set[str]], Dict[str, int]]:
    """One pass over the watched projects: the posting candidates (with their detail
    lookups done here, ONLY for them), the seen-set updates (baseline and off-kind
    milestones are seen immediately), and the counts. A baseline and an unchanged
    project cost no ``git log`` and no ``git show``.

    ``mark_all`` (the setup baseline): every milestone currently present in every
    watched project is recorded as seen — names only, also for a project the state
    already knows — and nothing becomes a candidate.

    A detail lookup whose git call could not run (or raised) defers the milestone: it
    is neither a candidate nor seen, so the next scan tries again; it is counted."""
    candidates: List[Tuple[str, Milestone, str, str]] = []   # (name, milestone, project key, milestone key)
    updates: Dict[str, Set[str]] = {}
    counts = {"found": 0, "posted": 0, "failed": 0, "skipped": 0, "baselined": 0, "duplicates": 0,
              "deferred": 0}
    seen_paths: Set[Path] = set()                 # two registry names, one path: read once, first wins
    try:
        watched = watched_projects(w)[0]
    except RegistryUnreadable:
        counts["failed"] += 1                    # the scan exits 1
        return candidates, updates, counts
    for p in watched:
        name = _text(p.get("name"))
        path_text = _text(p.get("path"))
        if not path_text:
            counts["skipped"] += 1
            continue
        raw = Path(path_text)
        if not raw.is_dir():
            # One debug line at most — never a warning per git call for a missing path.
            logger.debug("progress feed: a registered path is not a directory; skipped")
            counts["skipped"] += 1
            continue
        try:
            resolved = raw.resolve()
            if resolved in seen_paths:
                continue
            seen_paths.add(resolved)
            names = read_names(w.git, resolved)
            if names is None:
                counts["skipped"] += 1
                continue
            pkey = project_key(resolved)
            seen = state["projects"].get(pkey)
            if seen is None or mark_all:
                # First sight: a silent baseline. Everything the project already holds
                # is seen — names only, no detail lookups — so only work finished
                # AFTER the project was registered reaches the channel.
                updates[pkey] = ({milestone_key("archive", n) for n in names.archives}
                                 | {milestone_key("tag", _text(t.get("name"))) for t in names.tags})
                counts["baselined"] += 1
                continue
            for n in names.archives:
                mkey = milestone_key("archive", n)
                if mkey in seen:
                    continue
                if "archive" not in kinds:
                    # A kind that is off is still recorded as seen — switching it on
                    # later must not replay the history it missed.
                    updates.setdefault(pkey, set()).add(mkey)
                    continue
                try:
                    ms = archive_detail(w.git, resolved, names.ref, n)
                except Exception as exc:          # unavailable: stays unseen, tried again
                    logger.warning("progress feed: an archive detail was deferred (%s)",
                                   type(exc).__name__)
                    counts["deferred"] += 1
                    continue
                candidates.append((name, ms, pkey, mkey))
            for t in names.tags:
                tname = _text(t.get("name"))
                if not tname:
                    continue
                mkey = milestone_key("tag", tname)
                if mkey in seen:
                    continue
                if "tag" not in kinds:
                    updates.setdefault(pkey, set()).add(mkey)
                    continue
                try:
                    ms = tag_detail(w.git, resolved, t)
                except Exception as exc:
                    logger.warning("progress feed: a tag detail was deferred (%s)",
                                   type(exc).__name__)
                    counts["deferred"] += 1
                    continue
                candidates.append((name, ms, pkey, mkey))
        except Exception as exc:                  # one odd project must not stick
            logger.warning("progress feed: a project was skipped (%s)", type(exc).__name__)
            counts["skipped"] += 1
            continue
    counts["found"] = len(candidates)
    return candidates, updates, counts


def _message_plan(candidates: List[Tuple[str, Milestone, str, str]], get: Getter
                  ) -> List[Tuple[str, List[Tuple[str, Milestone, str, str]]]]:
    """The messages of a scan, oldest work first: one per milestone, or one roll-up per
    (project, kind) burst above the roll-up threshold."""
    limit = rollup_over(get)
    groups: Dict[Tuple[str, str], List[Tuple[str, Milestone, str, str]]] = {}
    order: List[Tuple[str, str]] = []
    for entry in candidates:
        key = (entry[0], entry[1].kind)
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(entry)
    plan: List[Tuple[str, List[Tuple[str, Milestone, str, str]]]] = []
    for key in order:
        group = groups[key]
        if len(group) > limit:
            plan.append((rollup_message(key[0], key[1], [e[1].item for e in group]), group))
        else:
            for entry in sorted(group, key=lambda e: e[1].date):
                plan.append((milestone_message(key[0], entry[1]), [entry]))
    return plan


#: The hash at the end of the last line: after the author (`· <hash>`) or alone
#: (`-# <hash>`, written when the author is unknown). 8 hex characters or more.
_HASH_TAIL = re.compile(r"(?<!\S)(?:·|-#) ([0-9a-f]{8,40})\s*$")


def _parse_history(messages: List[str]) -> List[Tuple[str, Optional[str]]]:
    """(first line, the 8-character hash on the author line) per channel message."""
    parsed = []
    for m in messages:
        parts = m.split("\n")
        last = parts[-1] if parts else ""
        match = _HASH_TAIL.search(last)
        parsed.append((parts[0] if parts else "", match.group(1)[:8] if match else None))
    return parsed


def _is_duplicate(first: str, sha: str, parsed: List[Tuple[str, Optional[str]]]) -> bool:
    """A single milestone is a duplicate when a channel message has the same first line
    AND its author line carries the same 8-character hash; only an unknown milestone
    hash lets the first line alone decide. A channel message without a hash (an
    announcement that happens to share the first line) never swallows a milestone."""
    for pfirst, phash in parsed:
        if pfirst != first:
            continue
        if not sha or phash == sha[:8]:
            return True
    return False


def _channel_history(client: Discord, channel: str) -> Optional[List[str]]:
    """The channel's most recent 100 message contents; None when unreadable (best effort)."""
    try:
        msgs = client.call("GET", f"/channels/{channel}/messages?limit=100")
    except Exception as exc:
        status = f", status {exc.status}" if isinstance(exc, DiscordError) else ""
        logger.warning("progress feed: channel history unreadable (%s%s); "
                       "posting without the duplicate check", type(exc).__name__, status)
        return None
    if not isinstance(msgs, list):
        return []
    return [_text(m.get("content")) for m in msgs if isinstance(m, dict)]


def _commit(state: Dict[str, Any], updates: Dict[str, Set[str]]) -> None:
    for pkey, keys in updates.items():
        merged = set(state["projects"].get(pkey) or [])
        merged |= keys
        state["projects"][pkey] = merged


def scan(args: argparse.Namespace, w: World) -> int:
    directory = w.state_dir or state_dir()
    dry = bool(getattr(args, "dry_run", False))
    if dry:
        # Touches nothing: no directory, no lock, no Discord call. The state is read
        # when it exists (a missing file is silence, not a warning).
        return _scan_body(w, directory, load_state(directory), dry=True)
    try:
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(directory, 0o700)
    except OSError as exc:
        logger.error("progress feed: the state directory cannot be created (%s)",
                     type(exc).__name__)
        return 1
    try:
        lock = ScanLock(directory)
    except OSError as exc:
        logger.error("progress feed: the lock file cannot be opened (%s)", type(exc).__name__)
        w.out("✗ the scan lock cannot be opened")
        return 1
    # The lock is held for the WHOLE scan — reading, posting and every state write.
    # Released after the state was loaded, two scans would both post the same milestone.
    with lock as mine:
        if not mine:
            w.out("another scan holds the lock; nothing done")
            return 0
        return _scan_body(w, directory, load_state(directory), dry=False)


def _scan_body(w: World, directory: Path, state: Dict[str, Any], *, dry: bool) -> int:
    def accept(pkey: str, mkey: str) -> None:
        """Seen, and the record written right now — not once at the end of the scan."""
        updates.setdefault(pkey, set()).add(mkey)
        _commit(state, updates)
        save_state(directory, state)

    kinds = enabled_kinds(w.get)
    channel = _text(w.get(KEY_CHANNEL))
    candidates, updates, counts = _collect(state, w, kinds)

    if updates and not dry:
        # The first-sight baselines and the off-kind milestones are persisted BEFORE any
        # Discord call: a crash before the first accepted message must not lose them,
        # or the next scan would baseline over work archived in between.
        _commit(state, updates)
        save_state(directory, state)

    if dry:
        for content, _group in _message_plan(candidates, w.get):
            w.out(content)
            w.out("")
        w.out(f"dry run: {counts['found']} milestone(s) would be posted; "
              "nothing was posted, no state was changed")
        return 0

    if candidates:
        client = w.discord()
        if not channel or client is None:
            # Fail direction: a milestone posted late, never one lost. Every candidate
            # stays unseen so the next scan — with a channel and a token — picks them up.
            counts["failed"] += len(candidates)
            logger.warning("progress feed: cannot post (%s)",
                           "no channel" if not channel else "no bot token")
            w.out("✗ cannot post: no channel or no bot token is configured")
        else:
            history = _channel_history(client, channel)
            remaining = list(candidates)
            if history is not None:
                parsed = _parse_history(history)
                whole = set(history)
                remaining = []
                for entry in candidates:
                    if _is_duplicate(first_line(entry[1].kind, entry[0], entry[1].item),
                                     entry[1].sha, parsed):
                        counts["duplicates"] += 1
                        accept(entry[2], entry[3])
                    else:
                        remaining.append(entry)
            plan = _message_plan(remaining, w.get)
            for idx, (content, group) in enumerate(plan):
                if counts["posted"] >= MAX_MESSAGES:
                    break               # the rest stay unseen; the next scan posts them
                if history is not None and content in whole:
                    # An identical roll-up is already in the channel.
                    counts["duplicates"] += len(group)
                    for _name, _ms, pkey, mkey in group:
                        accept(pkey, mkey)
                    continue
                try:
                    client.send(channel, content)
                except Exception as exc:
                    # Stop at the first failure: a refused Discord fails every later
                    # post too. This milestone and all not-yet-posted ones stay unseen.
                    status = f", status {exc.status}" if isinstance(exc, DiscordError) else ""
                    logger.warning("progress feed: a post failed (%s%s)",
                                   type(exc).__name__, status)
                    counts["failed"] += sum(len(g) for _c, g in plan[idx:])
                    break
                counts["posted"] += 1
                for _name, _ms, pkey, mkey in group:
                    accept(pkey, mkey)

    _commit(state, updates)
    state["last_scan"] = {"time": w.now(), **counts}
    save_state(directory, state)
    w.out("scan: " + " · ".join(f"{k} {counts[k]}" for k in
                                ("found", "posted", "failed", "skipped", "baselined", "deferred")))
    logger.info("progress feed: scan %s", ", ".join(f"{k}={counts[k]}" for k in sorted(counts)))
    return 1 if counts["failed"] else 0


def baseline(w: World, directory: Path) -> Optional[int]:
    """Record every milestone every watched project holds right now as seen — also for a
    project the state already knows — from names only, posting nothing. Returns the
    number of projects read, or None when the state directory cannot be created, the
    lock cannot be taken, or the state cannot be written: ``setup`` must then stop."""
    try:
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(directory, 0o700)
    except OSError as exc:
        logger.error("progress feed: the state directory cannot be created (%s)",
                     type(exc).__name__)
        return None
    try:
        lock = ScanLock(directory)
    except OSError as exc:
        logger.error("progress feed: the lock file cannot be opened (%s)", type(exc).__name__)
        return None
    with lock as mine:
        if not mine:
            logger.warning("progress feed: a scan holds the lock; the baseline was not taken")
            return None
        try:
            state = load_state(directory)
            _candidates, updates, counts = _collect(state, w, enabled_kinds(w.get), mark_all=True)
            _commit(state, updates)
            save_state(directory, state)
        except OSError as exc:
            logger.error("progress feed: the baseline cannot be saved (%s)", type(exc).__name__)
            return None
        return counts["baselined"]


# --------------------------------------------------------------------------- #
# announce
# --------------------------------------------------------------------------- #

def announce_project(w: World) -> Optional[str]:
    """--project, else the registry entry whose path holds the cwd, else the repository's
    directory name. None when the cwd is gone — the caller asks for --project."""
    try:
        cwd = Path.cwd()
    except OSError as exc:
        logger.warning("progress feed: the current directory is unavailable (%s)",
                       type(exc).__name__)
        return None
    best_name, best_depth = None, -1
    try:
        registry = list(w.projects() or [])
    except Exception as exc:
        logger.warning("progress feed: the project registry cannot be read (%s)",
                       type(exc).__name__)
        registry = []
    for p in registry:
        path_text = _text(p.get("path"))
        if not path_text:
            continue
        try:
            resolved = Path(path_text).resolve()
        except OSError:
            continue
        if cwd == resolved or resolved in cwd.parents:
            depth = len(resolved.parts)
            if depth > best_depth:
                best_name, best_depth = _text(p.get("name")), depth
    if best_name:
        return best_name
    try:
        code, out = w.git(["rev-parse", "--show-toplevel"], cwd)
        if code == 0 and _text(out):
            return Path(_text(out)).name
    except Exception:
        pass
    return cwd.name


def announce_author(w: World) -> str:
    try:
        code, out = w.git(["config", "user.name"], Path.cwd())
        if code == 0 and _text(out):
            return _text(out)
    except Exception:
        pass
    try:
        import getpass
        return getpass.getuser()
    except Exception:
        return os.environ.get("USER") or "unknown"


def announce(args: argparse.Namespace, w: World) -> int:
    text = one_line(args.text or "")
    if not text:
        w.out("✗ the text is empty")
        return 2
    if args.kind not in ANNOUNCE_KINDS:
        w.out(f"✗ unknown kind {args.kind!r}; choose one of {', '.join(ANNOUNCE_KINDS)}")
        return 2
    name = _text(args.project) or announce_project(w)
    if not name:
        w.out("✗ the project cannot be determined here; pass --project <registry name>")
        return 2
    if skipped(name, w.get):
        w.out(f"filtered: {name} matches {KEY_SKIP}")
        return 0
    if "announce" not in enabled_kinds(w.get):
        w.out(f"filtered: the announce kind is off in {KEY_KINDS}")
        return 0
    channel = _text(w.get(KEY_CHANNEL))
    client = w.discord() if channel else None
    if not channel or client is None:
        w.out("✗ no channel or no bot token is configured — run "
              "`set-progress setup --channel <id>` (the bot token comes from "
              "`set-relay-discord setup --token-stdin`)")
        return 3
    try:
        client.send(channel, announce_message(name, text, announce_author(w), args.kind))
    except Exception as exc:
        status = f", status {exc.status}" if isinstance(exc, DiscordError) else ""
        logger.warning("progress feed: announce failed (%s%s)", type(exc).__name__, status)
        w.out(f"✗ the post failed ({type(exc).__name__}{status})")
        return 1
    return 0


# --------------------------------------------------------------------------- #
# preview
# --------------------------------------------------------------------------- #

def _preview_archives(w: World, path: Path, names: ProjectNames, cutoff: float) -> List[Milestone]:
    """Archives whose adding commit — the OLDEST one, as in the scan — is inside the
    window. ``git log --since`` only finds candidate directory names cheaply (an old
    archive that gained a file lately shows up there too); each candidate that exists
    in the ref's tree is then confirmed with :func:`archive_detail`, whose date decides."""
    code, out = w.git(["log", f"--since=@{int(cutoff)}", "--diff-filter=A", "--name-only",
                       "--format=", names.ref, "--", ARCHIVE_ROOT + "/"], path)
    if code != 0:
        return []
    present = set(names.archives)
    candidates: List[str] = []
    for line in out.split("\n"):
        if line.startswith(ARCHIVE_ROOT + "/"):
            name = line[len(ARCHIVE_ROOT) + 1:].split("/", 1)[0]
            if name in present and name not in candidates:
                candidates.append(name)
    found: List[Milestone] = []
    for name in candidates:
        try:
            ms = archive_detail(w.git, path, names.ref, name)
        except Exception as exc:
            logger.warning("progress feed: a preview detail was skipped (%s)", type(exc).__name__)
            continue
        if ms.date >= cutoff:
            found.append(ms)
    return found


def preview(args: argparse.Namespace, w: World) -> int:
    cutoff = w.now() - args.days * 86400.0
    kinds = enabled_kinds(w.get)
    entries: List[Tuple[float, str]] = []      # (date, message), printed newest first
    try:
        watched = watched_projects(w)[0]
    except RegistryUnreadable:
        watched = []
    seen_paths: Set[Path] = set()              # one read per resolved path, first name wins
    for p in watched:
        path_text = _text(p.get("path"))
        name = _text(p.get("name"))
        if not path_text:
            continue
        raw = Path(path_text)
        if not raw.is_dir():
            logger.debug("progress feed: a registered path is not a directory; skipped")
            continue
        try:
            path = raw.resolve()
            if path in seen_paths:
                continue
            seen_paths.add(path)
            names = read_names(w.git, path)    # the scan's own checks: repo root, ref, names
            if names is None:
                continue
            if "archive" in kinds:
                for ms in _preview_archives(w, path, names, cutoff):
                    entries.append((ms.date, milestone_message(name, ms)))
            if "tag" in kinds:
                for entry in names.tags:
                    created = float(entry.get("created") or 0)
                    if created < cutoff:
                        continue
                    try:
                        entries.append((created, milestone_message(name, tag_detail(w.git, path, entry))))
                    except DetailUnavailable:
                        logger.warning("progress feed: a preview detail was skipped (DetailUnavailable)")
        except Exception as exc:
            logger.warning("progress feed: preview skipped a project (%s)", type(exc).__name__)
    entries.sort(key=lambda e: e[0], reverse=True)
    for date, message in entries:
        w.out(time.strftime("%Y-%m-%d %H:%M", time.localtime(date)))
        w.out(message)
        w.out("")
    w.out(f"preview: {len(entries)} milestone(s) in the last {args.days} day(s)")
    return 0


# --------------------------------------------------------------------------- #
# setup, status — the timer mirrors the relay's
# --------------------------------------------------------------------------- #

def progress_command(sub: str) -> str:
    """The ExecStart command: the absolute path of the executable, quoted so a path
    with a space stays one argument, with `%` doubled for systemd."""
    here = Path(__file__).resolve().parents[3] / "bin" / "set-progress"
    exe = os.path.abspath(shutil.which("set-progress") or str(here))
    escaped = exe.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%")
    return f'"{escaped}" {sub}'


#: Carried into the unit when set at setup time, so the timer reads the same state and
#: config the interactive command does (a timer started by systemd has no shell environment).
CARRIED_ENV = ("SET_CONFIG_DIR", "SET_PROGRESS_FEED_DIR", "XDG_STATE_HOME")


def _env_escape(value: str) -> str:
    """A value inside `Environment="K=V"`: `\\`, `"` and `%` escaped."""
    return value.replace("\\", "\\\\").replace("%", "%%").replace('"', '\\"')


def unit_texts(command: str, env: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    env = {k: v for k, v in (env if env is not None else os.environ).items() if k in CARRIED_ENV and v}
    lines = "".join(f'Environment="{k}={_env_escape(v)}"\n' for k, v in sorted(env.items()))
    service = ("[Unit]\nDescription=Post finished milestones to the progress channel\n\n"
               "[Service]\nType=oneshot\n"
               f"{lines}ExecStart={command}\n")
    timer = ("[Unit]\nDescription=Scan every project for finished milestones every five minutes\n\n"
             "[Timer]\nOnBootSec=120\nOnUnitActiveSec=300\nAccuracySec=5\n\n"
             "[Install]\nWantedBy=timers.target\n")
    return {f"{UNIT_NAME}.service": service, f"{UNIT_NAME}.timer": timer}


def install_timer(systemctl: Callable[..., Any] = subprocess.run, folder: Optional[Path] = None) -> Path:
    folder = folder or unit_dir()
    folder.mkdir(parents=True, exist_ok=True)
    for name, text in unit_texts(progress_command("scan")).items():
        (folder / name).write_text(text, encoding="utf-8")
    systemctl(["systemctl", "--user", "daemon-reload"], check=True)
    systemctl(["systemctl", "--user", "enable", "--now", f"{UNIT_NAME}.timer"], check=True)
    logger.info("progress feed: timer installed in %s", folder)
    return folder


def remove_timer(systemctl: Callable[..., Any] = subprocess.run, folder: Optional[Path] = None) -> None:
    folder = folder or unit_dir()
    systemctl(["systemctl", "--user", "disable", "--now", f"{UNIT_NAME}.timer"], check=False)
    for name in unit_texts("x"):
        try:
            (folder / name).unlink()
        except FileNotFoundError:
            pass
    systemctl(["systemctl", "--user", "daemon-reload"], check=False)


def setup(args: argparse.Namespace, w: World, *, units: Optional[Path] = None) -> int:
    directory = w.state_dir or state_dir()
    units = units or w.units
    if args.remove:
        try:
            remove_timer(w.systemctl, units)
        except (subprocess.CalledProcessError, FileNotFoundError, OSError) as exc:
            # Even without systemctl the channel is cleared — that part cannot wait.
            logger.warning("progress feed: the timer could not be removed (%s)",
                           type(exc).__name__)
        # An empty string reads as unset everywhere the key is consumed; the state is kept,
        # so a later setup posts nothing the machine has already seen.
        w.set_value(KEY_CHANNEL, "")
        w.out(f"timer {UNIT_NAME}.timer removed; the channel was cleared; the state was kept")
        return 0
    channel = _text(args.channel)
    if not CHANNEL_ID_RE.match(channel):
        # Before any side effect — also when --channel is missing without --remove.
        w.out("✗ --channel must be a Discord channel id (5 to 25 digits); nothing was changed")
        return 2
    token = read_token()
    if not token:
        w.out("✗ no relay bot token on this machine — set it up first: "
              "set-relay-discord setup --token-stdin")
        return 2
    client = w.client or (Discord(token, opener=w.opener) if w.opener is not None else Discord(token))
    try:
        client.channel(channel)
    except Exception as exc:
        status = f", status {exc.status}" if isinstance(exc, DiscordError) else ""
        logger.warning("progress feed: the bot cannot read the channel (%s%s)",
                       type(exc).__name__, status)
        w.out(f"✗ the bot cannot read the channel ({type(exc).__name__}{status})")
        return 1
    taken = baseline(w, directory)
    if taken is None:
        # Before anything is stored or installed: without the baseline a timer would
        # post everything that already exists.
        w.out("✗ the baseline could not be taken (state directory or scan lock); "
              "nothing was changed")
        return 1
    w.set_value(KEY_CHANNEL, channel)
    w.out(f"✓ {KEY_CHANNEL} set")
    w.out(f"baseline taken for {taken} project(s); nothing was posted")
    if not args.no_timer:
        try:
            install_timer(w.systemctl, units)
        except (subprocess.CalledProcessError, FileNotFoundError, OSError) as exc:
            logger.warning("progress feed: the timer install failed (%s)", type(exc).__name__)
            w.out(f"✗ the timer could not be installed ({type(exc).__name__})")
            return 1
        w.out(f"✓ timer {UNIT_NAME}.timer installed — scan every five minutes")
    return 0


def _safe_count(value: Any) -> str:
    return str(value) if isinstance(value, (int, float)) else "unknown"


def status(w: World) -> int:
    channel = _text(w.get(KEY_CHANNEL))
    w.out(f"channel: set (…{channel[-4:]})" if channel else "channel: not set")
    try:
        res = w.systemctl(["systemctl", "--user", "is-active", f"{UNIT_NAME}.timer"],
                          capture_output=True, text=True, check=False)
        w.out(f"timer: {(res.stdout or '').strip() or 'unknown'}")
    except (OSError, TypeError):
        w.out("timer: unknown")
    state = load_state(w.state_dir or state_dir())
    last = state.get("last_scan")
    try:
        watched, filtered = watched_projects(w)
    except RegistryUnreadable:
        watched, filtered = [], 0
    last_skipped = last.get("skipped") if isinstance(last, dict) else None
    if isinstance(last_skipped, int) and not isinstance(last_skipped, bool) and last_skipped > 0:
        filtered += last_skipped
    w.out(f"projects: {len(watched)} watched · {filtered} filtered or skipped")
    if isinstance(last, dict):
        try:
            when = time.strftime("%Y-%m-%d %H:%M", time.localtime(float(last.get("time") or 0)))
        except (OverflowError, OSError, ValueError, TypeError):
            when = "unknown"
        w.out(f"last scan: {when} · found {_safe_count(last.get('found'))} · "
              f"posted {_safe_count(last.get('posted'))} · failed {_safe_count(last.get('failed'))}")
    else:
        w.out("last scan: none yet")
    return 0


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #

USAGE = """\
the flow:
  set-progress preview --days 7        what the feed would have shown (no posting, no state)
  set-progress setup --channel <id>    baseline every project + a timer scanning every 5 min
  set-progress status                  channel (last four digits), timer, projects, last scan
  set-progress scan [--dry-run]        what the timer runs; --dry-run prints without posting
  set-progress announce "<text>" --kind done|deploy|release|milestone
                                       what git cannot show — a deploy, above all

the bot is the question relay's (set-relay-discord setup --token-stdin); one token per
machine, no second bot. filters: set-config set progress_feed.skip 'scratch-*' (registry
name patterns), progress_feed.kinds archive,tag,announce (a kind switched off is recorded
as seen, so switching it on does not replay history), progress_feed.rollup_over 5.
state: hashes only, under ~/.local/state/set-core/progress-feed/. setup --remove stops it.
"""


def main(argv: Optional[List[str]] = None, w: Optional[World] = None) -> int:
    parser = argparse.ArgumentParser(prog="set-progress", description=__doc__.split("\n\n")[0],
                                     formatter_class=argparse.RawDescriptionHelpFormatter, epilog=USAGE)
    sub = parser.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("scan", help="post every newly finished milestone (the timer runs this)")
    s.add_argument("--dry-run", action="store_true",
                   help="print the messages, post nothing, change no state")
    a = sub.add_parser("announce", help="post one message for what git cannot show")
    a.add_argument("text", help="the announcement, one line")
    a.add_argument("--kind", choices=list(ANNOUNCE_KINDS), default="done",
                   help="done ✅ (default), deploy 🚀, release 🏷️, milestone 🏁")
    a.add_argument("--project", help="the registry name; else derived from the current directory")
    p = sub.add_parser("preview", help="print what the feed would have shown, newest first")
    p.add_argument("--days", type=int, default=7)
    t = sub.add_parser("setup", help="wire this machine to a channel, or unwire it")
    t.add_argument("--channel", help="the Discord channel id")
    t.add_argument("--no-timer", action="store_true", help="store the channel and baseline only")
    t.add_argument("--remove", action="store_true", help="stop and remove the timer, clear the channel")
    sub.add_parser("status", help="what is configured and what the last scan found")
    args = parser.parse_args(argv)
    w = w or World()
    if args.cmd == "scan":
        return scan(args, w)
    if args.cmd == "announce":
        return announce(args, w)
    if args.cmd == "preview":
        return preview(args, w)
    if args.cmd == "setup":
        return setup(args, w)
    return status(w)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
