"""Sync the local checkouts with their upstreams, clone allowlisted missing ones, redeploy.

What a run may do to a checkout is deliberately narrow: `git fetch`, `git merge --ff-only`,
`git merge --no-edit` (aborted on conflict), `git clone`. Never push, stash, rebase or reset —
those are the steps that lose somebody's work or, on a consumer, trigger a pipeline.
"""

from __future__ import annotations

import fnmatch
import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

from set_orch.hook_guard import capture_hook_wiring, hook_wiring_changes

logger = logging.getLogger(__name__)

# Outcome kinds. "skip" and "fail" make the run exit 1; the rest are informational.
OK, UPDATED, INFO, SKIP, FAIL = "ok", "updated", "info", "skip", "fail"

HAND_AUTHORED = (".claude/settings.json", "CLAUDE.md")
HOOK_DIRS = (".githooks", ".husky")


@dataclass
class Result:
    name: str
    kind: str
    detail: str
    path: str = ""

    def as_dict(self) -> dict:
        return {"name": self.name, "kind": self.kind, "detail": self.detail, "path": self.path}


@dataclass
class Settings:
    roots: list[Path]
    clone_dir: Path
    allow: list[str]
    ignore: list[str]
    active_days: int
    dry_run: bool = False
    redeploy: bool = True
    clone: bool = True
    fetch_timeout: int = 120


# ── git helpers ──────────────────────────────────────────────────────────────

# User config that would change what a merge does: autoStash stashes (forbidden here).
_SAFE_CONFIG = ("-c", "merge.autoStash=false", "-c", "core.quotePath=false")


class GitError(RuntimeError):
    """A git command the decision depends on failed: the checkout is reported, never guessed."""


def git(repo: Path, *args: str, timeout: int = 120, check: bool = False) -> subprocess.CompletedProcess:
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GIT_MERGE_AUTOEDIT="no")
    r = subprocess.run(["git", *_SAFE_CONFIG, "-C", str(repo), *args], capture_output=True, text=True,
                       timeout=timeout, env=env, errors="surrogateescape")
    if check and r.returncode != 0:
        raise GitError(f"git {' '.join(args[:3])} failed: {_first_line(r.stderr or r.stdout)}")
    return r


def _out(repo: Path, *args: str) -> str:
    """Output of a command whose non-zero exit is itself an answer (no upstream, detached)."""
    return git(repo, *args).stdout.strip()


def _must(repo: Path, *args: str) -> str:
    """Output of a command whose failure must stop the decision (raises GitError)."""
    return git(repo, *args, check=True).stdout


def find_checkouts(roots: list[Path]) -> list[Path]:
    """Direct children of each root that are git checkouts (a `.git` dir; worktrees excluded)."""
    found = []
    for root in roots:
        if not root.is_dir():
            continue
        for child in sorted(root.iterdir()):
            if child.is_dir() and (child / ".git").is_dir():
                found.append(child)
    return found


def remote_slugs(repo: Path) -> set[str]:
    """`owner/name` (lower-case) of every remote of a checkout, for GitHub-style URLs."""
    slugs = set()
    for line in _out(repo, "remote", "-v").splitlines():
        parts = line.split()
        if len(parts) >= 2:
            s = slug_of(parts[1])
            if s:
                slugs.add(s)
    return slugs


def slug_of(url: str) -> str:
    m = re.search(r"[:/]([^/:]+)/([^/]+?)(?:\.git)?/?$", url.strip())
    return f"{m.group(1)}/{m.group(2)}".lower() if m else ""


def _in_progress(repo: Path) -> str:
    gitdir = Path(_out(repo, "rev-parse", "--absolute-git-dir") or repo / ".git")
    for marker, what in (("MERGE_HEAD", "a merge"), ("rebase-merge", "a rebase"),
                         ("rebase-apply", "a rebase"), ("CHERRY_PICK_HEAD", "a cherry-pick"),
                         ("REVERT_HEAD", "a revert")):
        if (gitdir / marker).exists():
            return what
    return ""


def _dirty_paths(repo: Path) -> tuple[set[str], bool]:
    """(every path with uncommitted or untracked content, whether the index has staged changes)."""
    paths, staged = set(), False
    out = _must(repo, "status", "--porcelain=v1", "-z", "--untracked-files=all")
    entries = out.split("\0")
    i = 0
    while i < len(entries):
        e = entries[i]
        i += 1
        if len(e) < 4:
            continue
        x, y, path = e[0], e[1], e[3:]
        paths.add(path)
        if x in "RC" or y in "RC":         # rename/copy: the next entry is the source path
            if i < len(entries):
                paths.add(entries[i])
            i += 1
        if x not in (" ", "?", "!"):
            staged = True
    return paths, staged


def _incoming_paths(repo: Path, upstream: str) -> set[str]:
    """Paths the upstream commits change relative to the merge base (both sides of renames)."""
    out = _must(repo, "diff", "--name-only", "-z", "--no-renames", f"HEAD...{upstream}")
    return {p for p in out.split("\0") if p}


def _untracked_collisions(repo: Path, incoming: set[str]) -> set[str]:
    """Incoming paths that exist on disk but are not tracked — ignored files included.

    `git status` does not list ignored files, and a merge overwrites an ignored file that
    upstream starts tracking (a local `.env`, say). A parent that is an untracked file
    blocks the path just the same.
    """
    tracked = set(p for p in _must(repo, "ls-files", "-z").split("\0") if p)
    hits = set()
    for p in incoming:
        if p in tracked:
            continue
        parts = p.split("/")
        for i in range(1, len(parts) + 1):
            sub = "/".join(parts[:i])
            target = repo / sub
            if target.is_symlink() or (target.exists() and (i == len(parts) or target.is_file())):
                if sub not in tracked:
                    hits.add(p)
                break
    return hits


def _overlap(dirty: set[str], incoming: set[str]) -> set[str]:
    hits = set()
    for d in dirty:
        if d in incoming:
            hits.add(d)
        elif d.endswith("/"):              # an untracked directory: anything incoming under it
            hits.update(p for p in incoming if p.startswith(d))
    return hits


# ── one checkout ─────────────────────────────────────────────────────────────

def sync_checkout(repo: Path, s: Settings) -> Result:
    name = repo.name
    fetch = git(repo, "fetch", "--prune", "--quiet", timeout=s.fetch_timeout)
    if fetch.returncode != 0:
        return Result(name, FAIL, f"fetch failed: {_first_line(fetch.stderr)}", str(repo))

    busy = _in_progress(repo)
    if busy:
        return Result(name, SKIP, f"{busy} is in progress — left alone", str(repo))

    branch = _out(repo, "symbolic-ref", "--quiet", "--short", "HEAD")
    if not branch:
        return Result(name, INFO, "detached HEAD — not pulled", str(repo))
    upstream = _out(repo, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}")
    if not upstream:
        return Result(name, INFO, f"[{branch}] has no upstream — not pulled", str(repo))

    counts = _must(repo, "rev-list", "--left-right", "--count", f"HEAD...{upstream}").split()
    if len(counts) != 2:
        raise GitError(f"rev-list gave {counts!r}")
    ahead, behind = int(counts[0]), int(counts[1])
    tag = f"[{branch}]"
    if behind == 0:
        if ahead:
            return Result(name, INFO, f"{tag} {ahead} local commit(s) not pushed — never pushed by set-sync", str(repo))
        return Result(name, OK, f"{tag} up to date", str(repo))

    dirty, staged = _dirty_paths(repo)
    incoming = _incoming_paths(repo, upstream)
    hits = _overlap(dirty, incoming) | _untracked_collisions(repo, incoming)
    if hits:
        shown = ", ".join(sorted(hits)[:5]) + (" …" if len(hits) > 5 else "")
        return Result(name, SKIP, f"{tag} {behind} behind, but local uncommitted work overlaps "
                                  f"upstream: {shown} — commit it, then pull", str(repo))

    if ahead == 0:
        if s.dry_run:
            return Result(name, INFO, f"{tag} would fast-forward {behind} commit(s)", str(repo))
        r = _merge(repo, "--ff-only", upstream)
        if r.returncode != 0:
            return Result(name, FAIL, f"{tag} fast-forward failed: {_first_line(r.stderr or r.stdout)}", str(repo))
        logger.info("fast-forwarded %s %s by %d commit(s)", repo, branch, behind)
        return Result(name, UPDATED, f"{tag} fast-forwarded {behind} commit(s)", str(repo))

    # Diverged.
    if staged:
        return Result(name, SKIP, f"{tag} diverged ({ahead} ahead, {behind} behind) and the index has "
                                  f"staged changes — a merge commit would carry them; commit them first",
                      str(repo))
    if s.dry_run:
        return Result(name, INFO, f"{tag} would merge {behind} upstream commit(s) into {ahead} local", str(repo))
    head_before = _out(repo, "rev-parse", "HEAD")
    r = _merge(repo, "--no-ff", "--no-edit", upstream)
    if r.returncode != 0:
        conflicts = _out(repo, "diff", "--name-only", "--diff-filter=U").splitlines()
        git(repo, "merge", "--abort")
        logger.warning("merge of %s into %s conflicted (%s); aborted", upstream, repo, conflicts[:5])
        if _out(repo, "rev-parse", "HEAD") != head_before or _in_progress(repo):
            return Result(name, FAIL, f"{tag} merge failed AND the abort did not restore HEAD — "
                                      f"inspect by hand", str(repo))
        what = ", ".join(conflicts[:5]) or _first_line(r.stderr or r.stdout)
        return Result(name, SKIP, f"{tag} diverged; merge conflicts ({what}) — aborted, nothing changed",
                      str(repo))
    logger.info("merged %d upstream commit(s) into %s %s (%d local)", behind, repo, branch, ahead)
    return Result(name, UPDATED, f"{tag} merged {behind} upstream commit(s) into {ahead} local "
                                 f"(not pushed)", str(repo))


def _merge(repo: Path, *args: str) -> subprocess.CompletedProcess:
    """A merge; on timeout the half-done merge is aborted before the error goes up."""
    try:
        return git(repo, "merge", "--quiet", *args, timeout=600)
    except subprocess.TimeoutExpired:
        logger.error("merge in %s timed out; aborting it", repo)
        git(repo, "merge", "--abort")
        raise GitError("merge timed out (a slow hook?) — aborted; check the checkout by hand")


def _first_line(text: str) -> str:
    for line in (text or "").splitlines():
        if line.strip():
            return line.strip()[:200]
    return "(no output)"


# ── missing repositories ─────────────────────────────────────────────────────

def owners_of(patterns: list[str]) -> list[str]:
    """The GitHub owners named by the allow patterns. A wildcard owner is not listable."""
    owners = []
    for p in patterns:
        owner = p.split("/", 1)[0]
        if owner and not any(c in owner for c in "*?[") and owner.lower() not in owners:
            owners.append(owner.lower())
    return owners


def matches(slug: str, allow: list[str], ignore: list[str]) -> bool:
    slug = slug.lower()
    if not any(fnmatch.fnmatchcase(slug, p.lower()) for p in allow):
        return False
    return not any(fnmatch.fnmatchcase(slug, p.lower()) for p in ignore)


def list_remote(owner: str) -> list[dict]:
    r = subprocess.run(["gh", "repo", "list", owner, "--limit", "1000", "--json",
                        "nameWithOwner,isArchived,sshUrl,url"],
                       capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        raise RuntimeError(_first_line(r.stderr))
    return json.loads(r.stdout or "[]")


def missing_repos(s: Settings, local_slugs: set[str], lister=list_remote) -> list[Result]:
    if not s.allow:
        return [Result("missing repos", INFO, "no allowlist (set-config set sync.allow …) — "
                                              "nothing is cloned or flagged")]
    results = []
    for owner in owners_of(s.allow):
        try:
            repos = lister(owner)
        except Exception as e:  # noqa: BLE001 — one owner failing must not stop the rest
            logger.warning("listing repositories of %s failed: %s", owner, e)
            results.append(Result(owner, FAIL, f"listing failed: {e}"))
            continue
        for repo in repos:
            slug = repo["nameWithOwner"].lower()
            if repo.get("isArchived") or slug in local_slugs or not matches(slug, s.allow, s.ignore):
                continue
            results.append(_clone(repo, s))
    return results


def _clone(repo: dict, s: Settings) -> Result:
    slug = repo["nameWithOwner"]
    target = s.clone_dir / slug.split("/", 1)[1]
    if target.exists():
        held = ", ".join(sorted(remote_slugs(target))) if (target / ".git").exists() else "not a git checkout"
        return Result(slug, SKIP, f"missing locally, but {target} is taken ({held}) — not cloned", str(target))
    if s.dry_run or not s.clone:
        return Result(slug, INFO, f"missing locally — would clone into {target}", str(target))
    url = repo.get("sshUrl") or repo.get("url")
    try:
        r = subprocess.run(["git", "clone", "--quiet", url, str(target)], capture_output=True, text=True,
                           timeout=900, env=dict(os.environ, GIT_TERMINAL_PROMPT="0"))
    except subprocess.TimeoutExpired:
        # The directory did not exist before this call (checked above), so it is ours to remove.
        shutil.rmtree(target, ignore_errors=True)
        logger.error("clone of %s timed out; partial %s removed", slug, target)
        return Result(slug, FAIL, "clone timed out; the partial directory was removed", str(target))
    if r.returncode != 0:
        return Result(slug, FAIL, f"clone failed: {_first_line(r.stderr)}", str(target))
    logger.info("cloned %s into %s", slug, target)
    return Result(slug, UPDATED, f"cloned into {target}", str(target))


# ── redeploy ─────────────────────────────────────────────────────────────────

def hand_authored_hashes(project: Path) -> dict[str, str]:
    files = [project / f for f in HAND_AUTHORED]
    for d in HOOK_DIRS:
        if (project / d).is_dir():
            files += [p for p in sorted((project / d).rglob("*")) if p.is_file()]
    hashes = {}
    for f in files:
        if f.is_file():
            try:
                hashes[str(f.relative_to(project))] = hashlib.sha256(f.read_bytes()).hexdigest()
            except OSError:
                hashes[str(f.relative_to(project))] = "<unreadable>"
    return hashes


def _hook_entries(settings: dict) -> list[tuple[str, str, str]]:
    out = []
    for event, groups in (settings.get("hooks") or {}).items():
        for g in groups or []:
            for h in (g or {}).get("hooks") or []:
                out.append((event, str((g or {}).get("matcher", "")), json.dumps(h, sort_keys=True)))
    return out


def settings_change_is_set_core_only(before_text: str | None, after_text: str | None) -> bool:
    """True when `.claude/settings.json` only GAINED set-core's own hooks.

    `set-project init` legitimately merges `set-hook-*` entries into a project's settings.
    Anything else — a removed or edited entry, another changed key, a hook that is not
    set-core's, an unparsable file — is not set-core's to make, and stays a failure.
    """
    if before_text is None or after_text is None:
        return False
    try:
        before, after = json.loads(before_text), json.loads(after_text)
    except ValueError:
        return False
    if not isinstance(before, dict) or not isinstance(after, dict):
        return False
    if {k: v for k, v in before.items() if k != "hooks"} != {k: v for k, v in after.items() if k != "hooks"}:
        return False
    remaining = list(_hook_entries(after))
    for entry in _hook_entries(before):
        if entry not in remaining:
            return False                      # an existing hook was removed or edited
        remaining.remove(entry)
    return all("set-hook-" in json.loads(cmd).get("command", "") for _, _, cmd in remaining)


def _read_text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return None


def active_projects(registry: Path, days: int) -> list[tuple[str, Path]]:
    """Registered, deployable, not archived, with a commit in the last `days` days."""
    try:
        data = json.loads(registry.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    since = f"--since={days} days ago"
    out = []
    for name, entry in sorted((data.get("projects") or {}).items()):
        path = Path(entry.get("path", ""))
        if entry.get("archived") or entry.get("deploy") is False or not (path / ".git").exists():
            continue
        if _out(path, "log", "-1", "--format=%H", since):
            out.append((name, path))
    return out


def redeploy(project_name: str, path: Path, s: Settings, runner=None) -> Result:
    if s.dry_run:
        return Result(project_name, INFO, "would run set-project init", str(path))
    before = hand_authored_hashes(path)
    settings_before = _read_text(path / ".claude" / "settings.json")
    wiring_before = capture_hook_wiring(path)
    if not wiring_before:
        return Result(project_name, SKIP, "cannot fingerprint the git hook wiring — not deployed", str(path))
    run = runner or (lambda p: subprocess.run(["set-project", "init", "--name", project_name], cwd=str(p),
                                              capture_output=True, text=True, timeout=900))
    r = run(path)
    after = hand_authored_hashes(path)
    changed = sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))
    if ".claude/settings.json" in changed and settings_change_is_set_core_only(
            settings_before, _read_text(path / ".claude" / "settings.json")):
        changed.remove(".claude/settings.json")
        note = "; set-core hooks merged into .claude/settings.json (additive only)"
    else:
        note = ""
    changed += hook_wiring_changes(wiring_before, capture_hook_wiring(path))
    if changed:
        logger.error("set-project init in %s changed hand-authored files: %s", path, changed)
        return Result(project_name, FAIL, f"set-project init changed hand-authored file(s): "
                                          f"{', '.join(changed)} — review with git diff", str(path))
    if r.returncode != 0:
        return Result(project_name, FAIL, f"set-project init exited {r.returncode}: "
                                          f"{_first_line(r.stderr or r.stdout)}", str(path))
    return Result(project_name, UPDATED, f"set-core redeployed; hand-authored files unchanged{note}", str(path))


# ── long-lived services ──────────────────────────────────────────────────────
# A pulled commit is not a running system: a service holds the code it started with.
# set-web is only the dashboard, so a stale one is restarted. set-agent-owner holds every
# fleet terminal, and a plain restart would kill them — it is flagged with its safe path.

SERVICES = (
    ("set-web.service", "restart"),
    ("set-agent-owner.service", "flag"),
)


def _systemctl(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["systemctl", "--user", *args], capture_output=True, text=True, timeout=60)


def _unit_start_epoch(unit: str) -> int | None:
    r = _systemctl("show", unit, "-p", "ActiveState", "-p", "ExecMainStartTimestamp")
    props = dict(line.split("=", 1) for line in r.stdout.splitlines() if "=" in line)
    if r.returncode != 0 or props.get("ActiveState") != "active" or not props.get("ExecMainStartTimestamp"):
        return None
    d = subprocess.run(["date", "-d", props["ExecMainStartTimestamp"], "+%s"], capture_output=True, text=True)
    return int(d.stdout.strip()) if d.returncode == 0 and d.stdout.strip().isdigit() else None


def services(core_repo: Path, s: Settings, systemctl=_systemctl, start_epoch=_unit_start_epoch) -> list[Result]:
    head = _out(core_repo, "log", "-1", "--format=%ct")
    if not head.isdigit():
        return [Result("services", FAIL, "cannot read set-core's HEAD commit time")]
    head_time, out = int(head), []
    for unit, action in SERVICES:
        started = start_epoch(unit)
        if started is None:
            out.append(Result(unit, INFO, "not running as a user service — nothing to do"))
            continue
        if started >= head_time:
            out.append(Result(unit, OK, "running the current set-core"))
            continue
        if action == "flag":
            out.append(Result(unit, INFO, "running set-core older than HEAD — restart it without losing the "
                                          "fleet: set-fleet-owner-restart --dry-run, then set-fleet-owner-restart"))
            continue
        if s.dry_run:
            out.append(Result(unit, INFO, "running set-core older than HEAD — would restart"))
            continue
        r = systemctl("restart", unit)
        if r.returncode != 0 or systemctl("is-active", unit).stdout.strip() != "active":
            logger.error("restart of %s failed: %s", unit, _first_line(r.stderr))
            out.append(Result(unit, FAIL, f"restart failed: {_first_line(r.stderr)} — "
                                          f"systemctl --user status {unit}"))
            continue
        logger.info("restarted %s (started before set-core HEAD)", unit)
        out.append(Result(unit, UPDATED, "restarted onto the current set-core"))
    return out


# ── the run ──────────────────────────────────────────────────────────────────

def run(s: Settings, registry: Path, core_repo: Path | None = None) -> dict:
    started = time.time()
    checkouts = find_checkouts(s.roots)
    # set-core first: the redeploy below deploys whatever it now holds.
    if core_repo:
        checkouts.sort(key=lambda p: p.resolve() != core_repo.resolve())
    repos = []
    local_slugs: set[str] = set()
    unsafe: set[Path] = set()
    for repo in checkouts:
        try:
            local_slugs |= remote_slugs(repo)
            res = sync_checkout(repo, s)
        except subprocess.TimeoutExpired:
            res = Result(repo.name, FAIL, "git timed out", str(repo))
        except (GitError, OSError, UnicodeError) as e:
            logger.warning("sync of %s failed: %s", repo, e)
            res = Result(repo.name, FAIL, str(e), str(repo))
        repos.append(res)
        if res.kind in (SKIP, FAIL):
            unsafe.add(repo.resolve())

    missing = missing_repos(s, local_slugs)

    deploys = []
    if s.redeploy:
        for name, path in active_projects(registry, s.active_days):
            if path.resolve() in unsafe:
                deploys.append(Result(name, SKIP, "its checkout was skipped or failed above — not deployed",
                                      str(path)))
                continue
            try:
                deploys.append(redeploy(name, path, s))
            except subprocess.TimeoutExpired:
                deploys.append(Result(name, FAIL, "set-project init timed out", str(path)))
            except (OSError, UnicodeError) as e:
                deploys.append(Result(name, FAIL, f"set-project init could not run: {e}", str(path)))

    svc = services(core_repo, s) if core_repo and s.redeploy else []

    sections = {"repositories": repos, "missing": missing, "redeploy": deploys, "services": svc}
    bad = any(r.kind in (SKIP, FAIL) for rs in sections.values() for r in rs)
    return {
        "schema": "set-sync/1",
        "dry_run": s.dry_run,
        "seconds": round(time.time() - started, 1),
        "exit": 1 if bad else 0,
        **{k: [r.as_dict() for r in v] for k, v in sections.items()},
    }
