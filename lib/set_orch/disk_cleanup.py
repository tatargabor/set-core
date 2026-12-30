"""The per-repository disk-cleanup contract (``set-disk``).

A repository DECLARES what may be cleaned; it never deletes. Selection and deletion live
here, so every repository gets the same guards. ``apply`` recomputes the selection at the
moment it deletes: a path that no longer qualifies is skipped, never removed on an old
measurement. Every check that cannot finish means KEEP.

Manifests, both optional, same format:

- ``<repo>/set/disk-cleanup.yaml`` — committed; may name paths inside the repo or under
  ``~/.cache/<dir>/`` only, and may not run commands.
- ``<config-dir>/disk/<project>.yaml`` — machine-local; may name other roots and ``list:``
  commands. A group id here replaces the committed group with the same id.

See docs/reference/disk-cleanup.md.
"""

from __future__ import annotations

import fnmatch
import glob
import json
import logging
import os
import re
import shutil
import stat
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Iterable, Optional

import yaml

from .local_config import config_dir

logger = logging.getLogger(__name__)

SCHEMA = "set-disk/1"
MANIFEST = "set/disk-cleanup.yaml"
TIERS = ("auto", "ask", "look")
LIST_TIMEOUT_S = 15
APPLY_LIST_TIMEOUT_S = 120
CITED_WORKERS = 8
GROUP_KEYS = {"id", "title", "tier", "paths", "list", "older_than_days", "keep_newest", "exclude", "cited", "rebuild"}
# caches shared by every project: a repository's own manifest may not claim them
SHARED_CACHE = re.compile(r"^(uv|pnpm|pip|ms-playwright|google-chrome.*|disk-cleanup.*|claude.*|whisper|huggingface|torch|mozilla)$")


def home() -> str:
    return os.path.expanduser("~")


def keep_file() -> str:
    """Shared with the machine's disk-clean: one absolute path per line, never deleted."""
    return f"{home()}/.cache/disk-cleanup/keep.txt"


def run(cmd: list, timeout: int = 60, cwd: Optional[str] = None, inp: Optional[str] = None) -> tuple:
    """(rc, stdout); never raises. A timeout is rc 124."""
    try:
        r = subprocess.run(cmd, cwd=cwd, input=inp, capture_output=True, text=True, timeout=timeout,
                           errors="replace", env={**os.environ, "LC_ALL": "C"})
        return r.returncode, r.stdout
    except subprocess.TimeoutExpired:
        logger.warning("timeout after %ss: %s", timeout, cmd[0])
        return 124, ""
    except OSError as exc:
        logger.warning("cannot run %s: %s", cmd[0], type(exc).__name__)
        return 127, ""


def inside(path: str, base: str) -> bool:
    return path == base or path.startswith(base.rstrip("/") + "/")


def registry() -> dict:
    """{name: repo root} of the registered projects whose directory exists."""
    path = config_dir() / "projects.json"
    try:
        projects = json.loads(path.read_text()).get("projects", {}).items()
    except (OSError, ValueError, AttributeError) as exc:
        logger.warning("no readable project registry: %s", type(exc).__name__)
        return {}
    return {n: os.path.realpath(v["path"]) for n, v in projects
            if isinstance(v, dict) and v.get("path") and os.path.isdir(v["path"])}


# ---------------------------------------------------------------- manifest

_ESCAPED = re.compile(r"\[([*?\[])\]")


def unescape(path: str) -> str:
    return _ESCAPED.sub(r"\1", path)


def magic(part: str) -> bool:
    return glob.has_magic(_ESCAPED.sub("", part))


def expand(pattern: str, repo: str) -> str:
    """Absolute pattern. The repository and home parts are literal, whatever characters they hold."""
    if pattern == "~" or pattern.startswith("~/"):
        return glob.escape(home()) + pattern[1:]
    return pattern if os.path.isabs(pattern) else f"{glob.escape(repo)}/{pattern}"


def fixed_prefix(pattern: str) -> str:
    parts = []
    for part in pattern.split("/"):
        if magic(part):
            break
        parts.append(unescape(part))
    return "/".join(parts) or "/"


def path_problem(pattern: str, repo: str, committed: bool) -> Optional[str]:
    """Why a path pattern is refused; None when it is allowed."""
    if ".." in pattern.split("/") or "**" in pattern:
        return "`..` and `**` are not allowed"
    full = expand(pattern, repo)
    if os.path.normpath(full) != full:
        return "not a normalised path"
    pre = fixed_prefix(full)
    if inside(pre, repo) and (pre != repo or unescape(full) != repo):
        rel = os.path.relpath(full, repo).split("/")
        return "a pattern may not start with a wildcard at the repository root" if glob.has_magic(rel[0]) else (
            "`.git` is never cleanable" if ".git" in rel else None)
    base = home() if inside(pre, home()) else "/"
    depth = 0 if pre == base else len(os.path.relpath(pre, base).split("/"))
    if depth < 2:
        return "too broad: the part before the first wildcard needs two directories"
    if committed:
        cache = f"{home()}/.cache"
        if not inside(pre, cache) or pre == cache:
            return "a committed manifest names only paths in the repository or under ~/.cache/<dir>/"
        if SHARED_CACHE.match(os.path.relpath(pre, cache).split("/")[0]):
            return "that cache is shared by every project"
    return None


def group_problems(g: dict, repo: str, committed: bool) -> list:
    gid = g.get("id") if isinstance(g, dict) else None
    if not isinstance(g, dict) or not isinstance(gid, str) or not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", gid):
        return ["every group needs an `id` of lower-case letters, digits, `-` or `_`"]
    out = [f"unknown key `{k}`" for k in sorted(set(g) - GROUP_KEYS)]
    tier = g.get("tier")
    if tier not in TIERS:
        out.append("`tier` is auto, ask or look")
    if not g.get("title"):
        out.append("`title` is missing")
    paths, cmd = g.get("paths"), g.get("list")
    if not paths and not cmd:
        out.append("needs `paths` or `list`")
    if paths is not None and not (isinstance(paths, list) and all(isinstance(p, str) for p in paths)):
        out.append("`paths` is a list of strings")
    else:
        out += [f"{p}: {why}" for p in paths or [] if (why := path_problem(p, repo, committed))]
    if cmd is not None:
        if committed:
            out.append("`list` runs a command: only the machine-local manifest may declare it")
        elif not (isinstance(cmd, list) and cmd and all(isinstance(a, str) for a in cmd)):
            out.append("`list` is an argument list")
    days = g.get("older_than_days")
    if tier in ("auto", "ask") and not (isinstance(days, (int, float)) and not isinstance(days, bool) and days > 0):
        out.append("`older_than_days` (> 0) is required for auto and ask")
    if tier == "auto" and not g.get("rebuild"):
        out.append("an auto group says in `rebuild` what recreates the files")
    n = g.get("keep_newest", 0)
    if not isinstance(n, int) or n < 0:
        out.append("`keep_newest` is a whole number")
    if not isinstance(g.get("exclude", []), list):
        out.append("`exclude` is a list of name patterns")
    return [f"{gid}: {m}" for m in out]


def load_file(path: Path, repo: str, committed: bool) -> dict:
    """One manifest. `unreadable`: its pins are unknown, so nothing may be deleted anywhere.
    A rejected group is dropped, but its paths stay `claimed` and its id shadows the committed one."""
    res = {"groups": [], "keep": [], "problems": [], "claimed": [], "rejected": set(), "unreadable": False}
    if not os.path.lexists(path):
        return res

    def unreadable(why: str) -> dict:
        res.update(groups=[], unreadable=True)
        res["problems"].append(f"{path}: {why}")
        return res

    try:
        data = yaml.safe_load(path.read_text())
    except (OSError, ValueError, yaml.YAMLError) as exc:
        return unreadable(f"unreadable ({type(exc).__name__})")
    if not isinstance(data, dict) or data.get("version") != 1:
        return unreadable("`version: 1` is required")
    unknown = sorted(str(k) for k in set(data) - {"version", "groups", "keep"})
    if unknown:
        return unreadable(f"unknown key `{unknown[0]}`")
    keep, groups = data.get("keep") or [], data.get("groups") or []
    if not (isinstance(keep, list) and all(isinstance(k, str) for k in keep)):
        return unreadable("`keep` is a list of path patterns")
    if not isinstance(groups, list):
        return unreadable("`groups` is a list")
    res["keep"] = [expand(k.rstrip("/"), repo) for k in keep]
    if any(".." in k.split("/") or "**" in k or os.path.normpath(k) != k for k in res["keep"]):
        return unreadable("a `keep` pattern is not a normalised path (no `.`, `..`, `**` or `//`): it would pin nothing")
    seen: set = set()
    for g in groups:
        if isinstance(g, dict) and isinstance(g.get("paths"), list):
            res["claimed"] += [expand(p, repo) for p in g["paths"] if isinstance(p, str)]
        bad = group_problems(g, repo, committed)
        gid = g.get("id") if isinstance(g, dict) and isinstance(g.get("id"), str) else None
        if not bad and gid in seen:
            bad = [f"{gid}: declared twice"]
        if bad:
            res["problems"] += [f"{path}: {m}" for m in bad]
            res["rejected"].add(gid)
            paths = g.get("paths") if isinstance(g, dict) else None
            if not isinstance(g, dict) or "list" in g or (paths is not None and not (
                    isinstance(paths, list) and all(isinstance(p, str) for p in paths))):
                res["unreadable"] = True  # what the refused group claims cannot be told
            continue
        seen.add(gid)
        res["groups"].append(g)
    return res


def load(project: str, repo: str) -> dict:
    """The two manifests of a project, merged."""
    a = load_file(Path(repo) / MANIFEST, repo, committed=True)
    b = load_file(config_dir() / "disk" / f"{project}.yaml", repo, committed=False)
    merged = {g["id"]: g for g in a["groups"] if g["id"] not in b["rejected"]}
    merged.update({g["id"]: g for g in b["groups"]})
    if None in b["rejected"] or b["unreadable"]:
        merged = {}  # which committed group the owner meant to override cannot be told
    return {"groups": list(merged.values()), "keep": a["keep"] + b["keep"], "claimed": a["claimed"] + b["claimed"],
            "problems": a["problems"] + b["problems"], "unreadable": a["unreadable"] or b["unreadable"]}


# ---------------------------------------------------------------- guards

class Live:
    """What running processes and containers hold."""

    def __init__(self):
        self.paths: set = set()
        self.blind: Optional[str] = None
        if shutil.which("docker"):
            rc, ids = run(["docker", "ps", "-q"], timeout=20)
            if rc != 0:
                self.blind = "docker did not answer, so what its containers mount is unknown"
            elif ids.split():
                rc, out = run(["docker", "inspect", "-f", "{{range .Mounts}}{{.Source}}\n{{end}}", *ids.split()],
                              timeout=30)
                if rc != 0:
                    self.blind = "docker inspect failed, so what its containers mount is unknown"
                self.paths |= {m.rstrip("/") or "/" for m in out.split("\n") if m.startswith("/")}
        self.mounts = set(self.paths)
        me = str(os.getpid())
        for pid in os.listdir("/proc"):
            if not pid.isdigit() or pid == me:
                continue
            base = f"/proc/{pid}"
            links = [f"{base}/cwd", f"{base}/exe"]
            try:
                links += [f"{base}/fd/{fd}" for fd in os.listdir(f"{base}/fd")]
            except OSError:
                pass
            for link in links:
                try:
                    target = os.readlink(link)
                except OSError:
                    continue
                if target.startswith("/") and not target.startswith(("/dev/", "/proc/", "/sys/")):
                    self.paths.add(target.removesuffix(" (deleted)"))

    def under(self, path: str) -> bool:
        return any(inside(p, path) for p in self.paths) or any(inside(path, m) for m in self.mounts)


def pins() -> list:
    try:
        with open(keep_file()) as f:
            return [line.strip().rstrip("/") for line in f if line.startswith("/")]
    except FileNotFoundError:
        return []
    except OSError:
        return ["/"]  # unreadable pins: everything is pinned


def pinned(path: str, literal: Iterable, patterns: Iterable) -> bool:
    """True when a pin names the path, something inside it, or a folder it lies in."""
    if any(inside(path, k) or inside(k, path) for k in literal):
        return True
    parts = path.split("/")
    return any(all(fnmatch.fnmatchcase(a, b) for a, b in zip(parts, pat.rstrip("/").split("/")))
               for pat in patterns)


def fresh(path: str, days: float) -> bool:
    """Written within `days` — the entry itself or any file inside; True when that cannot be told."""
    cutoff = time.time() - days * 86400
    try:
        root_st = os.lstat(path)
    except OSError:
        return True
    if root_st.st_mtime >= cutoff:
        return True
    if not stat.S_ISDIR(root_st.st_mode):
        return False
    root_dev = root_st.st_dev
    stack = [path]
    while stack:
        cur = stack.pop()
        try:
            with os.scandir(cur) as it:
                for entry in it:
                    est = entry.stat(follow_symlinks=False)
                    if est.st_mtime >= cutoff:
                        return True
                    if stat.S_ISDIR(est.st_mode) and est.st_dev == root_dev:
                        stack.append(entry.path)
        except OSError:
            return True
    return False


def _holds_git_checkout(path: str) -> bool:
    """True if `path` contains any `.git` entry (pruning `node_modules`, staying on one device) or is unreadable."""
    try:
        root_dev = os.lstat(path).st_dev
    except OSError:
        return True
    stack = [path]
    while stack:
        cur = stack.pop()
        try:
            with os.scandir(cur) as it:
                for entry in it:
                    if entry.name == ".git":
                        return True
                    est = entry.stat(follow_symlinks=False)
                    if stat.S_ISDIR(est.st_mode):
                        if entry.name == "node_modules" or est.st_dev != root_dev:
                            continue
                        stack.append(entry.path)
        except OSError:
            return True
    return False


def _tracked_in_repo(repo: str, tracked_cache: dict) -> Optional[tuple]:
    """(tracked_files, tracked_dir_prefixes) for `repo`, or None if git ls-files failed.

    Reads raw bytes and decodes via `os.fsdecode` so non-UTF-8 paths and embedded `\\r` match
    `os.path.relpath` / `glob` surrogate-escaped strings instead of failing open with U+FFFD.
    """
    if repo in tracked_cache:
        return tracked_cache[repo]
    try:
        r = subprocess.run(["git", "-C", repo, "ls-files", "-z"], capture_output=True, timeout=60,
                           env={**os.environ, "LC_ALL": "C"})
    except (subprocess.TimeoutExpired, OSError) as exc:
        logger.warning("git ls-files failed for %s: %s", repo, type(exc).__name__)
        tracked_cache[repo] = None
        return None
    if r.returncode != 0:
        logger.warning("git ls-files exited %s for %s", r.returncode, repo)
        tracked_cache[repo] = None
        return None
    files: set = set()
    dirs: set = set()
    for raw in r.stdout.split(b"\0"):
        if not raw:
            continue
        rel = os.fsdecode(raw)
        files.add(rel)
        d = os.path.dirname(rel)
        while d and d not in dirs:
            dirs.add(d)
            d = os.path.dirname(d)
    res = (files, dirs)
    tracked_cache[repo] = res
    return res


def mount_points() -> Optional[list]:
    try:
        with open("/proc/self/mountinfo") as f:
            return [line.split()[4].replace("\\040", " ") for line in f if len(line.split()) > 4]
    except OSError:
        return None


def nested_checkout(path: str, repo: str) -> bool:
    """A git checkout between the candidate and the repository (or home): its work is not ours to judge."""
    d = os.path.dirname(path)
    while d not in (repo, home(), "/"):
        if os.path.lexists(f"{d}/.git"):
            return True
        d = os.path.dirname(d)
    return False


def structural_problem(path: str, repo: str, repos: dict, mounts: Optional[list],
                       tracked_cache: Optional[dict] = None) -> Optional[str]:
    """Why a candidate may never be deleted, whatever its age."""
    if os.path.islink(path) or os.path.realpath(path) != path or os.path.ismount(path):
        return "not a plain path"
    if ".git" in path.split("/"):
        return "git's own files"
    if nested_checkout(path, repo):
        return "inside a git checkout"
    if mounts is None or any(m.startswith(path + "/") for m in mounts):
        return "holds a mount"
    if inside(repo, path) or inside(home(), path):
        return "contains the repository or the home directory"
    for other in repos.values():
        if other != repo and (inside(other, path) or (inside(path, other) and not inside(repo, other))):
            return "belongs to another project"
    if os.path.isdir(path):
        if _holds_git_checkout(path):
            return "holds a git checkout"
    if inside(path, repo):
        rel = os.path.relpath(path, repo)
        if tracked_cache is not None:
            tracked = _tracked_in_repo(repo, tracked_cache)
            if tracked is None or rel in tracked[0] or rel in tracked[1]:
                return "holds tracked files"
        else:
            rc, out = run(["git", "-C", repo, "ls-files", "--", rel])
            if rc != 0 or out.strip():
                return "holds tracked files"
    return None


def _cited_in_repo(repo: str, names: set, patterns: str, candidates: set) -> Optional[set]:
    found: set = set()
    if os.path.exists(f"{repo}/.git"):
        spec = ["."] + [f":(exclude,literal){os.path.relpath(d, repo)}" for d in sorted(candidates) if inside(d, repo) and d != repo]
        rc, out = run(["git", "-C", repo, "grep", "-I", "--untracked", "-ohF", "-f", "-", "--", *spec],
                      timeout=180, inp=patterns)
        if rc not in (0, 1):
            return None
        found |= set(out.split("\n")) & names
    notes = f"{repo}/.set/handoff"
    if os.path.isdir(notes):
        rc, out = run(["grep", "-rIohF", "-f", "-", notes], timeout=60, inp=patterns)
        if rc not in (0, 1):
            return None
        found |= set(out.split("\n")) & names
    return found


def cited(names: set, repos: dict, candidates: set) -> Optional[set]:
    """The names some file of some registered repository mentions; None when a search failed."""
    if not names:
        return set()
    unique_repos = sorted(set(repos.values()))
    if not unique_repos:
        return set()
    patterns = "\n".join(sorted(names)) + "\n"
    found: set = set()
    workers = min(CITED_WORKERS, len(unique_repos))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(lambda r: _cited_in_repo(r, names, patterns, candidates), unique_repos))
    for part in results:
        if part is None:
            return None
        found |= part
    return found


# ---------------------------------------------------------------- selection

def _run_list_command(cmd: list, repo: str, list_cache: Optional[dict],
                      timeout: int = LIST_TIMEOUT_S) -> tuple:
    key = (repo, tuple(cmd))
    if list_cache is not None and key in list_cache:
        return list_cache[key]
    rc, out = run(cmd, cwd=repo, timeout=timeout)
    if rc == 124:
        res = ([], f"`list` command timed out after {timeout}s (not measured)")
    elif rc != 0:
        res = ([], f"`list` command failed (exit {rc})")
    else:
        found: list = []
        err: Optional[str] = None
        for line in filter(None, (x.strip() for x in out.splitlines())):
            if not os.path.isabs(line) or path_problem(glob.escape(line), repo, False):
                err = "`list` printed a path that is not allowed"
                break
            if os.path.lexists(line):
                found.append(line)
        res = ([], err) if err else (found, None)
    if list_cache is not None:
        list_cache[key] = res
    return res


def matches(group: dict, repo: str, excluding: bool = True, list_cache: Optional[dict] = None,
            list_timeout: int = LIST_TIMEOUT_S) -> tuple:
    """(candidate paths, error). `list` output is one absolute path per line."""
    found: set = set()
    for pattern in group.get("paths") or []:
        full = expand(pattern, repo)
        if any(magic(part) for part in full.split("/")):
            found |= set(glob.glob(full))
        elif os.path.lexists(unescape(full)):
            found.add(unescape(full))
    if group.get("list"):
        listed, err = _run_list_command(group["list"], repo, list_cache, timeout=list_timeout)
        if err:
            return [], err
        found |= set(listed)
    excl = (group.get("exclude") or []) if excluding else []
    return sorted(p for p in found if not any(fnmatch.fnmatchcase(os.path.basename(p), e) for e in excl)), None


def select(group: dict, repo: str, repos: dict, live: Live, keep: list,
           list_cache: Optional[dict] = None, tracked_cache: Optional[dict] = None,
           list_timeout: int = LIST_TIMEOUT_S) -> tuple:
    """(eligible paths, {reason kept: count}, error)."""
    found, error = matches(group, repo, list_cache=list_cache, list_timeout=list_timeout)
    if error:
        return [], {}, error
    kept: dict = {}

    def stays(why: str) -> None:
        kept[why] = kept.get(why, 0) + 1

    n = group.get("keep_newest", 0)
    if n:
        by_dir: dict = {}
        for p in found:
            by_dir.setdefault(os.path.dirname(p), []).append(p)
        newest = set()
        for ps in by_dir.values():
            newest |= set(sorted(ps, key=lambda p: os.lstat(p).st_mtime if os.path.lexists(p) else 0)[-n:])
        for _ in newest:
            stays("newest")
        found = [p for p in found if p not in newest]
    if group["tier"] == "look":
        return found, kept, None
    literal, mounts, out = pins(), mount_points(), []
    local_tracked: dict = {} if tracked_cache is None else tracked_cache
    for p in found:
        if pinned(p, literal, keep):
            stays("pinned")
        elif live.under(p):
            stays("in use")
        elif fresh(p, group["older_than_days"]):
            stays("recent")
        elif why := structural_problem(p, repo, repos, mounts, tracked_cache=local_tracked):
            stays(why)
        else:
            out.append(p)
    if group.get("cited") and out:
        hits = cited({os.path.basename(p) for p in out}, repos, set(out))
        for p in list(out):
            if hits is None or os.path.basename(p) in hits:
                stays("cited")
                out.remove(p)
    return out, kept, None


def sizes(paths: list) -> dict:
    if not paths:
        return {}
    _, out = run(["du", "-sxk", "--files0-from=-"], timeout=600, inp="\0".join(paths))
    res = {}
    for line in out.splitlines():
        kb, _, p = line.partition("\t")
        if kb.isdigit():
            res[p] = int(kb)
    return res


def registry_error() -> Optional[str]:
    """A registry that exists and cannot be read hides every project's pins."""
    path = config_dir() / "projects.json"
    if not os.path.lexists(path):
        return None
    try:
        if isinstance(json.loads(path.read_text()).get("projects"), dict):
            return None
    except (OSError, ValueError, AttributeError):
        pass
    return "the project registry cannot be read, so the repositories' pins are unknown"


def contracts(repos: dict, list_cache: Optional[dict] = None,
              list_timeout: int = LIST_TIMEOUT_S) -> dict:
    """Every registered project's pins and claims: they bind all projects and the machine's own rules.
    `error`: something could not be read, so nothing may be deleted."""
    res = {"keep": [], "declared": [], "error": registry_error()}
    cache = {} if list_cache is None else list_cache
    loaded = [(name, repo, load(name, repo)) for name, repo in sorted(repos.items())]
    # Run distinct `list:` commands concurrently so slow/timed-out commands do not stack serially.
    list_jobs = []
    seen_keys = set()
    for _name, repo, spec in loaded:
        for g in spec["groups"]:
            cmd = g.get("list")
            if cmd:
                key = (repo, tuple(cmd))
                if key not in cache and key not in seen_keys:
                    seen_keys.add(key)
                    list_jobs.append((cmd, repo))
    if len(list_jobs) > 1:
        with ThreadPoolExecutor(max_workers=min(CITED_WORKERS, len(list_jobs))) as pool:
            futs = [((repo, tuple(cmd)), pool.submit(_run_list_command, cmd, repo, None, list_timeout))
                    for cmd, repo in list_jobs]
            for key, fut in futs:
                cache[key] = fut.result()
    for name, repo, spec in loaded:
        res["keep"] += spec["keep"]
        res["declared"] += spec["claimed"]
        if spec["unreadable"]:
            res["error"] = f"{name}: a manifest cannot be read, so its pins are unknown"
        for g in spec["groups"]:
            if g.get("list"):
                found, error = matches(g, repo, excluding=False, list_cache=cache,
                                       list_timeout=list_timeout)  # excluded from deletion is still claimed
                if error:
                    res["error"] = f"{name}: {g['id']}: {error}"
                res["declared"] += [glob.escape(p) for p in found]
    res["declared"] = sorted(set(res["declared"]))
    return res


def scan(project: Optional[str] = None, list_timeout: int = LIST_TIMEOUT_S) -> dict:
    """`list_timeout`: a caller about to delete can wait longer for the pins than one that only looks."""
    repos = registry()
    list_cache: dict = {}
    tracked_cache: dict = {}
    shared = contracts(repos, list_cache=list_cache, list_timeout=list_timeout)
    live = Live()
    groups, problems, seen = [], [], set()
    for name, repo in sorted(repos.items()):
        if (project and name != project) or repo in seen:
            continue
        seen.add(repo)
        spec = load(name, repo)
        problems += [f"{name}: {m}" for m in spec["problems"]]
        for g in spec["groups"]:
            paths, kept, error = select(g, repo, repos, live, shared["keep"],
                                        list_cache=list_cache, tracked_cache=tracked_cache,
                                        list_timeout=list_timeout)
            if error:
                problems.append(f"{name}: {g['id']}: {error}")
                continue
            if not paths:
                continue
            size = sizes(paths)
            groups.append({"project": name, "group": g["id"], "tier": g["tier"], "title": g["title"],
                           "older_than_days": g.get("older_than_days"), "paths": paths, "kept": kept,
                           "kb": sum(size.values())})
    return {"schema": SCHEMA, "blind": live.blind, "groups": groups, "problems": problems, **shared}


def still_free(path: str, group: dict, repo: str, repos: dict, keep: list) -> Optional[str]:
    """The quick checks again, right before this one path goes: deleting the earlier ones takes time."""
    if pinned(path, pins(), keep):
        return "pinned"
    live = Live()
    if live.blind or live.under(path):
        return "in use"
    if fresh(path, group["older_than_days"]):
        return "recent"
    return structural_problem(path, repo, repos, mount_points())


def apply(project: str, group_id: str, wanted: list, dry_run: bool = False) -> dict:
    """Delete those of `wanted` that the group selects NOW."""
    res = {"schema": SCHEMA, "done": 0, "failed": 0, "skipped": {}, "error": None}

    def skip(why: str) -> None:
        res["skipped"][why] = res["skipped"].get(why, 0) + 1

    repos = registry()
    repo = repos.get(project)
    group = next((g for g in load(project, repo)["groups"] if g["id"] == group_id), None) if repo else None
    if not group or group["tier"] == "look":
        res["error"] = "no such cleanable group"
        return res
    list_cache: dict = {}
    shared = contracts(repos, list_cache=list_cache, list_timeout=APPLY_LIST_TIMEOUT_S)
    live = Live()
    res["error"] = shared["error"] or live.blind
    if res["error"]:
        return res
    now, _, res["error"] = select(group, repo, repos, live, shared["keep"],
                                  list_cache=list_cache, list_timeout=APPLY_LIST_TIMEOUT_S)
    if res["error"]:
        return res
    for p in wanted:
        if p not in now:
            skip("gone" if not os.path.lexists(p) else "no longer qualifies")
            continue
        if not dry_run:
            why = still_free(p, group, repo, repos, shared["keep"])
            if why:
                skip(why)
                continue
            try:
                if os.path.isdir(p):
                    shutil.rmtree(p)
                else:
                    os.unlink(p)
            except OSError as exc:
                logger.warning("delete failed: %s", type(exc).__name__)
                res["failed"] += 1
                continue
        res["done"] += 1
    logger.info("apply %s/%s: done=%d failed=%d skipped=%s dry=%s", project, group_id, res["done"], res["failed"],
                res["skipped"], dry_run)
    return res


TEMPLATE = """# Disk-cleanup contract (set-disk). Declares what MAY be cleaned; set-core deletes, with guards.
# Docs: set-core docs/reference/disk-cleanup.md — check with `set-disk validate`.
version: 1
groups: []
#  - id: e2e-runs
#    title: end-to-end run folders
#    tier: ask                  # auto (rebuilt by a command) | ask (the owner decides) | look (sized only)
#    paths: ["test-results/*", "~/.cache/<project>-e2e/*"]
#    older_than_days: 7         # required for auto and ask; measured over every file inside
#    keep_newest: 3
#    cited: true                # keep a folder whose name some repository mentions
#    rebuild: ""                # required for auto
keep: []
"""
