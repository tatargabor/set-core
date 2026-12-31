"""Remove a linked worktree once its work is in the default branch (``set-worktree``).

Nothing else on the machine does it: a merge has no hook that covers every way a lane gets merged,
so the hourly sweep reads the state instead. Every check that cannot finish means KEEP, and the
branch is never deleted. See openspec/specs/merged-worktree-close.
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import logging
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, Iterator, List, Optional

from . import disk_cleanup as dc

logger = logging.getLogger(__name__)

SCHEMA = "set-worktree/1"
UNIT_NAME = "set-worktree-sweep"
MERGED_QUIET_H = 1.0
NEW_QUIET_H = 24.0
CROSS_DEVICE_MAX_KB = 300 * 1024
GIT_TIMEOUT_S = 60

# folders only a tool makes, at any depth; what git ignores beyond these rules is kept, not deleted
TOOL_MADE = re.compile(
    r"(^|/)(node_modules|__pycache__|\.venv(-?\d[^/]*)?|\.turbo|\.pytest_cache|\.mypy_cache|\.ruff_cache)$"
    r"|(^|/)\.set/(kb|state)$")
# folders a person may name too: rebuildable only where the repository's own ignore rule names them
BUILD_OUTPUT = re.compile(r"(^|/)(\.next(-[^/]*)?|dist|coverage)$")
MADE_FILE = re.compile(r"\.tsbuildinfo$|(^|/)next-env\.d\.ts$|(^|/)\.watcher-alive$")
# touched by a watcher or an index job, so they say nothing about somebody working here
QUIET_NAMES = {".watcher-alive"}
QUIET_DIRS = {"node_modules", ".git", "__pycache__"}
IN_PROGRESS = ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "BISECT_LOG", "rebase-merge", "rebase-apply")


def git(tree: str, *args: str, timeout: int = GIT_TIMEOUT_S) -> tuple:
    return dc.run(["git", "-C", tree, *args], timeout=timeout)


def kept_root() -> Path:
    base = os.environ.get("XDG_DATA_HOME") or os.path.join(dc.home(), ".local", "share")
    return Path(base) / "set-core" / "worktree-kept"


def unit_dir() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or os.path.join(dc.home(), ".config")) / "systemd" / "user"


# ---------------------------------------------------------------- what git says

def worktrees(repo: str) -> Optional[List[Dict[str, Any]]]:
    """Every worktree of a repository, the main checkout first; None when git did not answer."""
    rc, out = git(repo, "worktree", "list", "--porcelain")
    if rc != 0:
        return None
    trees: List[Dict[str, Any]] = []
    for block in out.split("\n\n"):
        fields = dict((line.partition(" ")[0], line.partition(" ")[2]) for line in block.split("\n") if line)
        if fields.get("worktree"):
            trees.append({"path": fields["worktree"], "locked": "locked" in fields, "main": not trees,
                          "branch": fields.get("branch", "").removeprefix("refs/heads/") or None})
    return trees


def default_ref(repo: str) -> Optional[str]:
    """The remote's default branch; a local one only when the repository has no remote at all."""
    rc, out = git(repo, "symbolic-ref", "-q", "refs/remotes/origin/HEAD")
    names = [out.strip()] if rc == 0 and out.strip() else []
    names += ["refs/remotes/origin/main", "refs/remotes/origin/master"]
    rc, remotes = git(repo, "remote")
    if rc != 0:
        return None
    if not remotes.strip():
        names = ["refs/heads/main", "refs/heads/master"]
    return next((n for n in names if git(repo, "rev-parse", "-q", "--verify", f"{n}^{{commit}}")[0] == 0), None)


def merged(tree: str, ref: str, branch: Optional[str]) -> bool:
    rc, out = git(tree, "rev-list", "--count", f"{ref}..HEAD")
    if rc != 0 or not out.strip().isdigit():
        return False
    if out.strip() == "0":
        return True
    if not branch:
        return False  # a detached HEAD's commits have no name that would keep them
    # `git cherry` leaves merge commits out, and one can carry a hand-made resolution
    rc, merges = git(tree, "rev-list", "--count", "--merges", f"{ref}..HEAD")
    if rc != 0 or merges.strip() != "0":
        return False
    rc, out = git(tree, "cherry", ref, "HEAD", timeout=120)
    lines = out.split("\n")[:-1]
    return rc == 0 and bool(lines) and all(line.startswith("- ") for line in lines)


def quiet_hours(tree: str) -> Optional[float]:
    """How long the tree has to be quiet: short when work was committed since its last checkout."""
    rc, out = git(tree, "log", "-g", "--format=%gs", "HEAD")
    if rc != 0:
        return None
    for line in out.split("\n"):  # newest first
        if line.startswith(("commit", "cherry-pick")):
            return MERGED_QUIET_H
        if line.startswith(("checkout:", "reset:", "merge ", "pull")):
            break  # moved to other work since
    return NEW_QUIET_H


def hidden_edits(tree: str) -> bool:
    """A tracked file git was told not to look at: its edits never show as dirty. True when unknown."""
    rc, out = git(tree, "ls-files", "-v", "-z")
    if rc != 0:
        return True
    return any(e[0].islower() or (e[0] == "S" and os.path.lexists(f"{tree}/{e[2:]}")) for e in out.split("\0") if e)


def save_lone_commits(tree: str, branch: Optional[str], name: str) -> bool:
    """Name the commits only this worktree's own HEAD log reaches: the log goes with the tree."""
    rc, out = git(tree, "log", "-g", "--format=%H", "HEAD")
    if rc != 0:
        return False
    seen = sorted(set(out.split()))
    known: List[str] = []
    if branch:
        rc, log = git(tree, "log", "-g", "--format=%H", f"refs/heads/{branch}")
        known = sorted(set(log.split())) if rc == 0 else []
    rc, out = git(tree, "rev-list", *seen, "--not", "--branches", "--tags", "--remotes", "--glob=refs/set-kept/*", *known)
    if rc != 0:
        return False
    lone = [h for h in seen if h in set(out.split())]
    if not lone:
        return True
    rc, out = git(tree, "merge-base", "--independent", *lone)
    if rc != 0:
        return False
    tips = out.split()
    logger.info("worktree %s: %d commit(s) kept under refs/set-kept/%s", os.path.basename(tree), len(tips), name)
    return bool(tips) and all(git(tree, "update-ref", f"refs/set-kept/{name}/{h}", h)[0] == 0 for h in tips)


def active_within(tree: str, git_dir: str, hours: float) -> bool:
    """A commit, a checkout or a written file in the last `hours`; True when that cannot be told."""
    cutoff = time.time() - hours * 3600
    try:
        if any(os.path.getmtime(f"{git_dir}/{n}") >= cutoff for n in ("HEAD", "logs/HEAD") if os.path.exists(f"{git_dir}/{n}")):
            return True
        dev = os.lstat(tree).st_dev
        stack = [tree]
        while stack:
            with os.scandir(stack.pop()) as it:
                for entry in it:
                    if entry.name in QUIET_NAMES:
                        continue
                    st = entry.stat(follow_symlinks=False)
                    if entry.is_dir(follow_symlinks=False):
                        if entry.name not in QUIET_DIRS and st.st_dev == dev:
                            stack.append(entry.path)
                    elif st.st_mtime >= cutoff:
                        return True
    except OSError:
        return True
    return False


# ---------------------------------------------------------------- who else needs the tree

def units_text() -> Optional[str]:
    """The text of the user's systemd units; None when one cannot be read."""
    base = unit_dir()
    if not base.is_dir():
        return ""
    parts = []
    try:
        for path in sorted(base.rglob("*")):
            parts.append(os.path.realpath(path))  # a unit can be a link into the tree
            if path.is_file():
                parts.append(path.read_text(errors="replace"))
    except OSError as exc:
        logger.warning("systemd units not readable: %s", type(exc).__name__)
        return None
    return "\n".join(parts).replace("%h", dc.home())


def mandate_dirs() -> Optional[List[str]]:
    """The directories open mandates work in; None when the record cannot be read."""
    try:
        from .fleet.mandate import MandateStore
        return [os.path.realpath(r["cwd"]) for r in MandateStore().all().values() if r.get("ended") is None and r.get("cwd")]
    except Exception as exc:  # noqa: BLE001 — unknown means keep
        logger.warning("mandates not readable: %s", type(exc).__name__)
        return None


class Context:
    """What holds for the whole machine, read once per run; `error` means nothing may be removed."""

    def __init__(self) -> None:
        self.repos = dc.registry()
        shared = dc.contracts(self.repos, list_timeout=dc.APPLY_LIST_TIMEOUT_S)
        self.keep = shared["keep"]
        self.units = units_text()
        self.mandates = mandate_dirs()
        self.live = dc.Live()
        self.error = (shared["error"] or self.live.blind
                      or ("the systemd units cannot be read" if self.units is None else None)
                      or ("the open mandates cannot be read" if self.mandates is None else None))


def _named_in(text: str, path: str) -> bool:
    return re.search(re.escape(path) + r"(?![\w.-])", text) is not None


# ---------------------------------------------------------------- the ignored files

def _cache_tagged(path: str) -> bool:
    try:
        with open(f"{path}/CACHEDIR.TAG", "rb") as f:
            return f.read(43) == b"Signature: 8a477f597d28d172789f06886806bc55"
    except OSError:
        return False


def _rebuilt(path: str, name: str, own_rule: bool) -> bool:
    """`own_rule`: git's ignore rule names this entry itself, not a folder above it."""
    if os.path.islink(path):
        return True
    if not os.path.isdir(path):
        return MADE_FILE.search(name) is not None
    return bool(TOOL_MADE.search(name) or (own_rule and BUILD_OUTPUT.search(name)) or _cache_tagged(path))


def _own_in(tree: str, name: str, own_rule: bool = False) -> tuple:
    """(entries of `name` to keep, True when something rebuildable was left out of it)."""
    path = f"{tree}/{name}"
    if _rebuilt(path, name, own_rule):
        return [], True
    if not os.path.isdir(path):
        return [name], False
    parts = [_own_in(tree, f"{name}/{n}") for n in os.listdir(path)]
    if any(left_out for _, left_out in parts):
        return [n for own, _ in parts for n in own], True
    return [name], False


def own_files(tree: str) -> tuple:
    """(ignored entries no command rebuilds, why the tree must stay or None)."""
    # `normal` is said out loud: with status.showUntrackedFiles=no git lists no ignored file at all
    rc, out = git(tree, "status", "--porcelain", "--ignored", "--untracked-files=normal", "-z", timeout=120)
    if rc != 0:
        return [], "its ignored files cannot be listed"
    own: List[str] = []
    for name in (e[3:].rstrip("/") for e in out.split("\0") if e.startswith("!! ")):
        path = f"{tree}/{name}"
        # before the rebuildable rules: an editable install keeps a checkout inside .venv
        if os.path.isdir(path) and not os.path.islink(path) and dc._holds_git_checkout(path):
            return [], "a git checkout is inside it"
        try:
            # git also reports a folder whose every file is ignored for its own sake: `*.mp4` in dist/
            named = git(tree, "check-ignore", "-q", "--", name)[0] == 0
            own += _own_in(tree, name, own_rule=named)[0]
        except OSError:
            return [], "its ignored files cannot be read"
    return sorted(own), None


def _existing_parent(path: Path) -> Path:
    while not path.exists():
        path = path.parent
    return path


def _same_device(tree: str, dest: Path) -> bool:
    return os.lstat(tree).st_dev == os.stat(_existing_parent(dest)).st_dev


def cannot_keep(tree: str, own: List[str]) -> Optional[str]:
    if not own:
        return None
    try:
        if _same_device(tree, kept_root()):
            return None
    except OSError:
        return "the kept folder cannot be read"
    sizes = dc.sizes([f"{tree}/{n}" for n in own])
    if len(sizes) != len(own):
        return "its ignored files cannot be measured"
    kb = sum(sizes.values())
    return f"{kb // 1024} MB of its own ignored files are on another disk" if kb > CROSS_DEVICE_MAX_KB else None


def keep_files(tree: str, own: List[str], dest: Path, branch: Optional[str]) -> bool:
    """Bring `own` to `dest`; True when they were moved, False when copied (another disk: git deletes the
    originals with the tree). On a failure the tree is as it was and the error is raised."""
    dest.mkdir(parents=True, mode=0o700)
    (dest / "kept.json").write_text(json.dumps({
        "schema": SCHEMA, "from": tree, "branch": branch, "head": git(tree, "rev-parse", "HEAD")[1].strip(),
        "files": own}, indent=1) + "\n")
    move = _same_device(tree, dest)
    done: List[str] = []
    try:
        for name in own:
            source, target = f"{tree}/{name}", dest / "files" / name
            target.parent.mkdir(parents=True, exist_ok=True)
            if move:
                os.rename(source, target)
            elif os.path.isdir(source):
                shutil.copytree(source, target, symlinks=True)
            else:
                shutil.copy2(source, target)
            done.append(name)
    except (OSError, shutil.Error) as exc:
        if undo(tree, dest, done, move):
            raise OSError(str(exc)) from exc
        raise OSError(f"some of its files stay in {dest}") from exc
    return move


def undo(tree: str, dest: Path, names: Iterable[str], moved: bool) -> bool:
    """Give the files back to a tree that stays; False when some of them are still in `dest`."""
    left = 0
    for name in names if moved else ():
        try:
            os.makedirs(os.path.dirname(f"{tree}/{name}"), exist_ok=True)
            if os.path.lexists(f"{tree}/{name}"):
                raise FileExistsError(name)  # written again meanwhile: neither copy may replace the other
            os.rename(dest / "files" / name, f"{tree}/{name}")
        except OSError as exc:
            left += 1
            logger.error("worktree %s: a file stays in %s (%s)", os.path.basename(tree), dest, type(exc).__name__)
    if not left:
        shutil.rmtree(dest, ignore_errors=True)
    return not left


@contextlib.contextmanager
def only_one() -> Iterator[bool]:
    """True for the one run that may remove; two at once would each delete what the other gave back."""
    root = kept_root()
    root.mkdir(parents=True, mode=0o700, exist_ok=True)
    with open(root / ".lock", "w") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            yield False
            return
        yield True


# ---------------------------------------------------------------- judge and close

def judge(repo: str, wt: Dict[str, Any], ref: Optional[str], ctx: Context) -> Optional[str]:
    """Why the worktree stays; None when it can go."""
    tree = wt["path"]
    if wt["main"]:
        return "the main checkout"
    if not os.path.isdir(tree):
        return "missing"
    if os.path.realpath(tree) != tree:
        return "not a plain path"
    if wt["locked"]:
        return "locked"
    if dc.pinned(tree, dc.pins(), ctx.keep):
        return "pinned"
    if ctx.units is None or _named_in(ctx.units, tree):
        return "named by a systemd unit"
    if ctx.live.under(tree):
        return "in use"
    mounts = dc.mount_points()
    if mounts is None or any(m.startswith(tree + "/") for m in mounts):
        return "holds a mount"
    if ctx.mandates is None or any(dc.inside(d, tree) for d in ctx.mandates):
        return "an open mandate works in it"
    rc, git_dir = git(tree, "rev-parse", "--absolute-git-dir")
    git_dir = git_dir.strip()
    if rc != 0 or not git_dir:
        return "git does not answer"
    if any(os.path.exists(f"{git_dir}/{n}") for n in IN_PROGRESS):
        return "in the middle of a git operation"
    rc, out = git(tree, "status", "--porcelain", "--untracked-files=normal")
    if rc != 0:
        return "git does not answer"
    if out.strip():
        return "dirty"
    if hidden_edits(tree):
        return "files hidden from git status"
    if not ref:
        return "no default branch"
    if not merged(tree, ref, wt["branch"]):
        return "unmerged"
    hours = quiet_hours(tree)
    if hours is None or active_within(tree, git_dir, hours):
        return "recent"
    own, why = own_files(tree)
    return why or cannot_keep(tree, own)


def remove(project: str, repo: str, wt: Dict[str, Any], ref: Optional[str], ctx: Context) -> Dict[str, Any]:
    """Judge again with fresh process data, keep the files, remove. Never raises, never forces."""
    tree, base = wt["path"], os.path.basename(wt["path"])

    def stays(why: str) -> Dict[str, Any]:
        return {"removed": False, "why": why}

    ctx.live = dc.Live()
    why = ctx.live.blind or judge(repo, wt, ref, ctx)
    if why:
        return stays(why)
    own, why = own_files(tree)
    if why or (why := cannot_keep(tree, own)):
        return stays(why)
    name = f"{re.sub(r'[^A-Za-z0-9_-]', '-', base)}-{time.strftime('%Y%m%d-%H%M%S')}-{os.getpid()}"
    if not save_lone_commits(tree, wt["branch"], name):
        return stays("commits only its own log reaches could not be saved")
    dest = kept_root() / project / name
    moved = False
    if own:
        try:
            moved = keep_files(tree, own, dest, wt["branch"])
        except OSError as exc:
            logger.warning("worktree %s: files not kept (%s)", base, exc)
            return stays(f"its ignored files could not be kept; look in {dest}" if dest.exists()
                         else "its ignored files could not be kept")
    # git deletes ignored files without a word, so anything written since the list was made counts
    now, why = own_files(tree)
    hours, git_dir = quiet_hours(tree), git(tree, "rev-parse", "--absolute-git-dir")[1].strip()
    if why or now != ([] if moved else own) or hours is None or not git_dir or active_within(tree, git_dir, hours):
        back = not own or undo(tree, dest, own, moved)
        return stays("written to while it was being closed" + ("" if back else f"; look in {dest}"))
    rc, _ = git(repo, "worktree", "remove", tree, timeout=600)
    if rc != 0:
        listed = any(w["path"] == tree for w in worktrees(repo) or [])
        # git may have deleted some originals before it stopped: then a copy is the only one left
        whole = moved and listed and os.path.exists(f"{tree}/.git")
        if own and not (whole and undo(tree, dest, own, moved)):
            return stays(f"git did not finish removing it (exit {rc}); its own files are in {dest}")
        return stays(f"git refused to remove it (exit {rc})")
    logger.info("worktree removed: %s %s branch=%s kept=%s", project, base, wt["branch"], bool(own))
    return {"removed": True, "why": None, "kept_files": str(dest) if own else None}


def sweep(project: Optional[str] = None, *, apply: bool = False, only: Optional[str] = None,
          context: Callable[[], Context] = Context) -> Dict[str, Any]:
    """Every linked worktree of the registered projects, or the one at `only`."""
    if not apply:
        return _sweep(project, False, only, context())
    with only_one() as mine:
        ctx = context()
        if not mine:
            ctx.error = "another run is removing worktrees now"
        return _sweep(project, True, only, ctx)


def _sweep(project: Optional[str], apply: bool, only: Optional[str], ctx: Context) -> Dict[str, Any]:
    res: Dict[str, Any] = {"schema": SCHEMA, "applied": apply, "error": ctx.error, "trees": []}
    seen: set = set()
    for name, repo in sorted(ctx.repos.items()):
        if (project and name != project) or repo in seen:
            continue
        seen.add(repo)
        trees = worktrees(repo) if os.path.exists(f"{repo}/.git") else []
        if trees is None:
            logger.warning("worktrees of %s not listed: git did not answer", name)
            continue
        ref = default_ref(repo) if len(trees) > 1 else None
        for wt in trees:
            if wt["main"] or (only and wt["path"] != only):
                continue
            row = {"project": name, "path": wt["path"], "branch": wt["branch"], "removed": False}
            why = ctx.error or judge(repo, wt, ref, ctx)
            if why is None and apply:
                row.update(remove(name, repo, wt, ref, ctx))
            else:
                row["why"] = why
            res["trees"].append(row)
    return res


# ---------------------------------------------------------------- the timer

def install_timer(command: str, directory: Optional[Path] = None,
                  systemctl: Callable[..., Any] = subprocess.run) -> Path:
    """The unit gets the PATH of the shell that installs it: with systemd's own short one a project's
    `list:` command does not start, and a pin that cannot be read keeps every tree."""
    base = directory or unit_dir()
    path = os.environ.get("PATH", os.defpath).replace("%", "%%")
    base.mkdir(parents=True, exist_ok=True)
    (base / f"{UNIT_NAME}.service").write_text(
        "[Unit]\nDescription=Remove worktrees whose work is merged\n\n[Service]\nType=oneshot\n"
        f'Environment="PATH={path}"\n'
        f"ExecStart={command}\n", encoding="utf-8")
    (base / f"{UNIT_NAME}.timer").write_text(
        "[Unit]\nDescription=Remove merged worktrees every hour\n\n[Timer]\nOnBootSec=900\nOnUnitActiveSec=3600\n"
        "AccuracySec=60\n\n[Install]\nWantedBy=timers.target\n", encoding="utf-8")
    systemctl(["systemctl", "--user", "daemon-reload"], check=True)
    systemctl(["systemctl", "--user", "enable", "--now", f"{UNIT_NAME}.timer"], check=True)
    logger.info("worktree sweep: hourly timer installed in %s", base)
    return base
