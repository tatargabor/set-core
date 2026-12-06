"""Source `change`: an OpenSpec change with open tasks and no commit for a while.

A change directory under ``openspec/changes/`` (outside ``archive/``) whose ``tasks.md``
holds at least one unticked task is a thread when the last commit that touched the
directory on the project's default ref (resolved exactly as the progress feed resolves
it) is older than ``threads.stale_days`` (default 14) days. Uncommitted edits in the
directory — including an untracked, never-committed change — are activity now and
produce no thread.

Staleness is measured on the committer time of the last commit, never on a file date:
a checkout resets mtimes and would make every change look fresh (design D2). Every git
call goes through the injectable runner with a timeout; a failure or timeout makes the
whole source unreadable — its existing threads stay open.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from ...fleet.progress_feed import resolve_ref
from . import Finding, SourceResult, days_setting, read, unreadable

logger = logging.getLogger(__name__)

KEY_STALE_DAYS = "threads.stale_days"
DEFAULT_STALE_DAYS = 14.0

ARCHIVE_DIR = "archive"
CHANGES_REL = "openspec/changes"

OPEN_TASK = re.compile(r"^- \[ \]", re.MULTILINE)
TICKED_TASK = re.compile(r"^- \[[xX]\]", re.MULTILINE)


class _GitUnavailable(Exception):
    """A git call could not run or timed out while the source was reading."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class _TasksUnreadable(Exception):
    """A change directory that still exists has a tasks.md that cannot be read."""


def _git(ctx_git: Callable, args: List[str], cwd: Path) -> Tuple[int, str]:
    code, out, reason = ctx_git(args, cwd)
    if reason is not None:
        raise _GitUnavailable(reason)
    return code, out


def _git_checked(ctx_git: Callable, args: List[str], cwd: Path) -> str:
    """A git call whose SUCCESS is part of the observation: a nonzero exit code is a
    failure of the instrument, never an empty answer to read a close out of."""
    code, out, reason = ctx_git(args, cwd)
    if reason is not None:
        raise _GitUnavailable(reason)
    if code != 0:
        raise _GitUnavailable("git-failed")
    return out


def _ref(ctx_git: Callable, path: Path) -> str:
    """The project's default ref through progress_feed's resolver, adapted to this
    runner's (code, out, reason) shape. Raises _GitUnavailable when git failed."""
    last = {"reason": "git-failed"}

    def adapted(args: List[str], cwd: Path) -> Tuple[int, str]:
        code, out, reason = ctx_git(args, cwd)
        if reason is not None:
            last["reason"] = reason
            return 124, ""
        return code, out

    ref = resolve_ref(adapted, path)
    if ref is None:
        raise _GitUnavailable(last["reason"])
    return ref


def _tasks(path: Path) -> Optional[Tuple[int, int]]:
    """(ticked, open) counts of a change's tasks.md. None when the directory holds no
    tasks.md (an existing change without one has no open task); a tasks.md that exists
    but cannot be read raises :class:`_TasksUnreadable` — a failed read is not "no
    open task"."""
    try:
        text = (path / "tasks.md").read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise _TasksUnreadable() from exc
    return len(TICKED_TASK.findall(text)), len(OPEN_TASK.findall(text))


def _archived(root: Path, key: str) -> bool:
    """Whether the change sits under ``archive/``. ``openspec archive`` writes
    ``archive/<date>-<name>``, so both the plain name and the dated form count. The
    dated form is matched ANCHORED: ``archive/2026-12-06-fast-login`` is an archive
    of ``fast-login``, never of a change called ``login``."""
    archive = root / ARCHIVE_DIR
    if (archive / key).is_dir():
        return True
    dated = re.compile(r"^\d{4}-\d{2}-\d{2}-" + re.escape(key) + r"$")
    try:
        return any(dated.match(entry.name) and entry.is_dir()
                   for entry in archive.iterdir())
    except OSError:
        return False        # the archive cannot be listed: claiming "archived" would
                            # be evidence nobody read; the later checks decide


def _close_evidence(path: Path, key: str, ctx_git: Callable, ref: str,
                    stale_days: float, now: float) -> Optional[str]:
    """What was observed about a change whose thread was open and is now gone, or None
    when the directory is still there and nothing was observed (for example it has no
    commit on the default ref): an unmeasured absence is not evidence, and the thread
    stays open."""
    root = path / CHANGES_REL
    rel = f"{CHANGES_REL}/{key}"
    if not (root / key).is_dir():
        # A change directory that still exists is never "archived", whatever the
        # archive holds — the archive match runs only for a directory that is gone.
        if _archived(root, key):
            return "change archived"
        out = _git_checked(ctx_git, ["status", "--porcelain", "--", rel], path)
        if out.strip():
            return "uncommitted work in the change"    # e.g. a deletion not committed
        return "the change directory is gone"
    counts = _tasks(root / key)
    if counts is None:
        return "the change has no open task"           # an existing change, no tasks.md
    if counts[1] == 0:
        return "every task is ticked" if counts[0] >= 1 else "the change has no open task"
    out = _git_checked(ctx_git, ["status", "--porcelain", "--", rel], path)
    if out.strip():
        return "uncommitted work in the change"
    out = _git_checked(ctx_git, ["log", "-1", "--format=%ct", ref, "--", rel], path)
    if out.strip() and (now - float(out.strip())) / 86400.0 < stale_days:
        return "a commit touched the change"
    return None


def collect(path: Path, name: str, open_threads: Dict[str, Dict[str, Any]],
            ctx: Any) -> SourceResult:
    if not path.is_dir():
        return unreadable("missing")
    try:
        code, top = _git(ctx.git, ["rev-parse", "--show-toplevel"], path)
    except _GitUnavailable as exc:
        return unreadable(exc.reason)
    top_text = str(top).strip()
    if code != 0 or not top_text or Path(top_text).resolve() != path:
        return unreadable("not-a-repository")
    try:
        ref = _ref(ctx.git, path)
    except _GitUnavailable as exc:
        return unreadable(exc.reason)
    stale_days = days_setting(ctx.get, KEY_STALE_DAYS, DEFAULT_STALE_DAYS)
    now = ctx.now()
    changes_root = path / CHANGES_REL
    findings: List[Finding] = []
    try:
        if changes_root.is_dir():
            for entry in sorted(changes_root.iterdir()):
                if not entry.is_dir() or entry.name == ARCHIVE_DIR:
                    continue
                counts = _tasks(entry)
                if counts is None or counts[1] < 1:
                    continue                        # no tasks.md, or no open task
                rel = f"{CHANGES_REL}/{entry.name}"
                try:
                    out = _git_checked(ctx.git, ["status", "--porcelain", "--", rel], path)
                except _GitUnavailable as exc:
                    return unreadable(exc.reason)
                if out.strip():
                    continue                        # uncommitted work: active now
                try:
                    out = _git_checked(ctx.git, ["log", "-1", "--format=%ct", ref, "--", rel],
                                       path)
                except _GitUnavailable as exc:
                    return unreadable(exc.reason)
                committed_at = float(out.strip() or 0)
                if committed_at <= 0:
                    continue                        # no commit, no uncommitted files
                age_days = (now - committed_at) / 86400.0
                if age_days < stale_days:
                    continue
                ticked, open_count = counts
                findings.append(Finding(
                    source_key=entry.name,
                    title=(f"{entry.name}: {ticked} of {ticked + open_count} tasks, "
                           f"no commit for {int(age_days)} days"),
                    pointer=f"{rel}/tasks.md",
                    pointer_kind="file"))
    except OSError as exc:
        logger.warning("threads: the change source could not list a directory (%s)",
                       type(exc).__name__)
        return unreadable("missing")
    except _TasksUnreadable:
        return unreadable("missing")
    evidence: Dict[str, str] = {}
    try:
        for tid, rec in open_threads.items():
            if any(f.source_key == rec.get("source_key") for f in findings):
                continue
            key = str(rec.get("source_key"))
            line = _close_evidence(path, key, ctx.git, ref, stale_days, now)
            if line is None:
                # The directory exists and no closing observation holds: the thread
                # is re-emitted as a finding (with its current title) and stays open.
                findings.append(Finding(
                    source_key=key,
                    title=str(rec.get("title") or ""),
                    pointer=str(rec.get("pointer") or ""),
                    pointer_kind=str(rec.get("pointer_kind") or "id")))
            else:
                evidence[key] = line
    except _GitUnavailable as exc:
        return unreadable(exc.reason)
    except _TasksUnreadable:
        return unreadable("missing")
    return read(findings, evidence)
