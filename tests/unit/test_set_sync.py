"""set-sync on real temporary git repositories — every guard of the repo-sync spec."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))

from set_sync import core  # noqa: E402
from set_sync.core import FAIL, INFO, OK, SKIP, UPDATED, Settings  # noqa: E402

ENV = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
           GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid",
           GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1")


def sh(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, env=ENV, check=True, capture_output=True,
                          text=True).stdout.strip()


def commit(repo, path, text, msg="c"):
    p = Path(repo) / path
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    sh(repo, "add", path)
    sh(repo, "commit", "-qm", msg)


@pytest.fixture(autouse=True)
def _git_env(monkeypatch):
    for k, v in ENV.items():
        monkeypatch.setenv(k, v)


@pytest.fixture
def pair(tmp_path):
    """(upstream working clone, local clone) sharing a bare origin."""
    bare = tmp_path / "origin.git"
    sh(tmp_path, "init", "-q", "--bare", "-b", "main", str(bare))
    up = tmp_path / "up"
    sh(tmp_path, "clone", "-q", str(bare), str(up))
    sh(up, "checkout", "-qb", "main")
    commit(up, "a.txt", "1\n")
    commit(up, "b.txt", "1\n")
    sh(up, "push", "-q", "origin", "main")
    root = tmp_path / "projects"
    root.mkdir()
    local = root / "local"
    sh(tmp_path, "clone", "-q", str(bare), str(local))
    return up, local


def settings(tmp_path, **kw):
    base = dict(roots=[tmp_path / "projects"], clone_dir=tmp_path / "projects", allow=[], ignore=[],
                active_days=7)
    base.update(kw)
    return Settings(**base)


def upstream_change(up, path="a.txt", text="2\n"):
    commit(up, path, text)
    sh(up, "push", "-q", "origin", "main")


def head(repo):
    return sh(repo, "rev-parse", "HEAD")


def test_up_to_date(pair, tmp_path):
    _, local = pair
    assert core.sync_checkout(local, settings(tmp_path)).kind == OK


def test_fast_forward(pair, tmp_path):
    up, local = pair
    upstream_change(up)
    r = core.sync_checkout(local, settings(tmp_path))
    assert r.kind == UPDATED and head(local) == head(up)


def test_dry_run_changes_nothing(pair, tmp_path):
    up, local = pair
    upstream_change(up)
    before = head(local)
    r = core.sync_checkout(local, settings(tmp_path, dry_run=True))
    assert r.kind == INFO and "would fast-forward" in r.detail and head(local) == before


def test_dirty_overlap_is_skipped(pair, tmp_path):
    up, local = pair
    upstream_change(up, "a.txt")
    (local / "a.txt").write_text("local edit\n")
    before = head(local)
    r = core.sync_checkout(local, settings(tmp_path))
    assert r.kind == SKIP and "a.txt" in r.detail
    assert head(local) == before and (local / "a.txt").read_text() == "local edit\n"


def test_untracked_file_upstream_would_create_is_overlap(pair, tmp_path):
    up, local = pair
    upstream_change(up, "new/c.txt")
    (local / "new").mkdir()
    (local / "new" / "c.txt").write_text("mine\n")
    r = core.sync_checkout(local, settings(tmp_path))
    assert r.kind == SKIP and (local / "new" / "c.txt").read_text() == "mine\n"


def test_dirty_without_overlap_still_pulls(pair, tmp_path):
    up, local = pair
    upstream_change(up, "a.txt")
    (local / "b.txt").write_text("local edit\n")
    r = core.sync_checkout(local, settings(tmp_path))
    assert r.kind == UPDATED and (local / "b.txt").read_text() == "local edit\n"


def test_diverged_merges(pair, tmp_path):
    up, local = pair
    upstream_change(up, "a.txt")
    commit(local, "b.txt", "local\n")
    r = core.sync_checkout(local, settings(tmp_path))
    assert r.kind == UPDATED and "merged" in r.detail
    assert sh(local, "rev-list", "--count", "HEAD..@{u}") == "0"


def test_diverged_with_staged_index_is_skipped(pair, tmp_path):
    up, local = pair
    upstream_change(up, "a.txt")
    commit(local, "b.txt", "local\n")
    (local / "z.txt").write_text("staged\n")
    sh(local, "add", "z.txt")
    before = head(local)
    r = core.sync_checkout(local, settings(tmp_path))
    assert r.kind == SKIP and "staged" in r.detail and head(local) == before


def test_conflicting_merge_is_aborted(pair, tmp_path):
    up, local = pair
    upstream_change(up, "a.txt", "upstream\n")
    commit(local, "a.txt", "local\n")
    before = head(local)
    r = core.sync_checkout(local, settings(tmp_path))
    assert r.kind == SKIP and "conflict" in r.detail
    assert head(local) == before
    assert not (local / ".git" / "MERGE_HEAD").exists()
    assert (local / "a.txt").read_text() == "local\n"


def test_ahead_only_is_never_pushed(pair, tmp_path):
    up, local = pair
    commit(local, "b.txt", "local\n")
    r = core.sync_checkout(local, settings(tmp_path))
    assert r.kind == INFO and "not pushed" in r.detail
    sh(up, "fetch", "-q")
    assert sh(up, "rev-list", "--count", "HEAD..origin/main") == "0"


def test_merge_in_progress_is_left_alone(pair, tmp_path):
    up, local = pair
    upstream_change(up)
    (local / ".git" / "MERGE_HEAD").write_text(head(local) + "\n")
    before = head(local)
    r = core.sync_checkout(local, settings(tmp_path))
    assert r.kind == SKIP and head(local) == before


# ── missing repositories ─────────────────────────────────────────────────────

def test_slug_of():
    assert core.slug_of("git@github.com:Org/Repo.git") == "org/repo"
    assert core.slug_of("https://github.com/org/repo") == "org/repo"


def test_no_allowlist_clones_nothing(tmp_path):
    called = []
    out = core.missing_repos(settings(tmp_path), set(), lister=lambda o: called.append(o) or [])
    assert called == [] and out[0].kind == INFO


def test_allowlist_filters_and_clones(tmp_path, pair):
    up, _ = pair
    bare = str(tmp_path / "origin.git")
    repos = [
        {"nameWithOwner": "own/set-new", "isArchived": False, "sshUrl": bare},
        {"nameWithOwner": "own/site-web", "isArchived": False, "sshUrl": bare},
        {"nameWithOwner": "own/set-old", "isArchived": True, "sshUrl": bare},
        {"nameWithOwner": "own/set-ignored", "isArchived": False, "sshUrl": bare},
        {"nameWithOwner": "own/set-have", "isArchived": False, "sshUrl": bare},
    ]
    s = settings(tmp_path, allow=["own/set-*"], ignore=["own/set-ignored"])
    out = core.missing_repos(s, {"own/set-have"}, lister=lambda o: repos)
    assert [(r.name, r.kind) for r in out] == [("own/set-new", UPDATED)]
    assert (tmp_path / "projects" / "set-new" / "a.txt").exists()


def test_taken_directory_is_not_cloned(tmp_path):
    (tmp_path / "projects" / "set-new").mkdir(parents=True)
    repos = [{"nameWithOwner": "own/set-new", "isArchived": False, "sshUrl": "x"}]
    out = core.missing_repos(settings(tmp_path, allow=["own/*"]), set(), lister=lambda o: repos)
    assert out[0].kind == SKIP and "taken" in out[0].detail


def test_wildcard_owner_is_not_listed():
    assert core.owners_of(["*/x", "own/*", "Own/y"]) == ["own"]


# ── redeploy ─────────────────────────────────────────────────────────────────

class _Done:
    def __init__(self, rc=0):
        self.returncode, self.stdout, self.stderr = rc, "", ""


def gitproj(tmp_path):
    p = tmp_path / "proj"
    p.mkdir()
    sh(p, "init", "-q")
    return p


def test_redeploy_flags_hand_authored_change(tmp_path):
    p = gitproj(tmp_path)
    (p / "CLAUDE.md").write_text("mine\n")

    def runner(path):
        (path / "CLAUDE.md").write_text("clobbered\n")
        return _Done()

    r = core.redeploy("proj", p, settings(tmp_path), runner=runner)
    assert r.kind == FAIL and "CLAUDE.md" in r.detail


def test_redeploy_flags_new_hook_script(tmp_path):
    p = gitproj(tmp_path)
    (p / ".githooks").mkdir()

    def runner(path):
        (path / ".githooks" / "pre-push").write_text("exit 0\n")
        return _Done()

    assert core.redeploy("proj", p, settings(tmp_path), runner=runner).kind == FAIL


def test_redeploy_clean(tmp_path):
    p = gitproj(tmp_path)
    (p / "CLAUDE.md").write_text("mine\n")
    assert core.redeploy("proj", p, settings(tmp_path), runner=lambda path: _Done()).kind == UPDATED


def test_redeploy_dry_run_does_not_run(tmp_path):
    ran = []
    r = core.redeploy("proj", tmp_path, settings(tmp_path, dry_run=True), runner=lambda p: ran.append(p))
    assert r.kind == INFO and ran == []


def test_redeploy_flags_git_hooks_dir_change(tmp_path):
    p = gitproj(tmp_path)

    def runner(path):
        hook = path / ".git" / "hooks" / "pre-push"
        hook.write_text("exit 0\n")
        return _Done()

    r = core.redeploy("proj", p, settings(tmp_path), runner=runner)
    assert r.kind == FAIL and "pre-push" in r.detail


def test_redeploy_flags_hookspath_change(tmp_path):
    p = gitproj(tmp_path)

    def runner(path):
        sh(path, "config", "core.hooksPath", "/dev/null")
        return _Done()

    r = core.redeploy("proj", p, settings(tmp_path), runner=runner)
    assert r.kind == FAIL and "hooksPath" in r.detail


# ── review findings (2026-12-22) ─────────────────────────────────────────────

def test_ignored_file_upstream_starts_tracking_is_overlap(pair, tmp_path):
    up, local = pair
    (local / ".git" / "info" / "exclude").write_text(".env\n")
    (local / ".env").write_text("SECRET=local\n")
    upstream_change(up, ".env", "SECRET=upstream\n")
    r = core.sync_checkout(local, settings(tmp_path))
    assert r.kind == SKIP and ".env" in r.detail
    assert (local / ".env").read_text() == "SECRET=local\n"


def test_ignored_file_overlap_also_blocks_merge(pair, tmp_path):
    up, local = pair
    (local / ".git" / "info" / "exclude").write_text(".env\n")
    (local / ".env").write_text("SECRET=local\n")
    commit(local, "b.txt", "local\n")
    upstream_change(up, ".env", "SECRET=upstream\n")
    r = core.sync_checkout(local, settings(tmp_path))
    assert r.kind == SKIP and (local / ".env").read_text() == "SECRET=local\n"


def test_non_ascii_path_overlap(pair, tmp_path):
    up, local = pair
    commit(up, "é.txt", "1\n")
    sh(up, "push", "-q", "origin", "main")
    sh(local, "pull", "-q")
    upstream_change(up, "é.txt", "2\n")
    (local / "é.txt").unlink()
    r = core.sync_checkout(local, settings(tmp_path))
    assert r.kind == SKIP and "é.txt" in r.detail and not (local / "é.txt").exists()


def test_failing_git_is_fail_not_up_to_date(pair, tmp_path, monkeypatch):
    _, local = pair
    real = core.git

    def broken(repo, *args, **kw):
        if args[:1] == ("rev-list",):
            args = ("rev-list", "--no-such-flag")
        return real(repo, *args, **kw)

    monkeypatch.setattr(core, "git", broken)
    with pytest.raises(core.GitError):
        core.sync_checkout(local, settings(tmp_path))


def test_worktree_rename_source_is_tracked_as_dirty(pair, tmp_path):
    up, local = pair
    upstream_change(up, "a.txt", "upstream\n")
    sh(local, "mv", "a.txt", "a2.txt")
    sh(local, "reset", "-q")                  # unstage: worktree-side state only
    sh(local, "add", "-N", "a2.txt")
    dirty, _ = core._dirty_paths(local)
    assert "a.txt" in dirty


def test_skipped_checkout_is_not_redeployed(pair, tmp_path, monkeypatch):
    up, local = pair
    upstream_change(up, "a.txt")
    (local / "a.txt").write_text("local edit\n")
    reg = tmp_path / "projects.json"
    reg.write_text('{"projects": {"local": {"path": "%s"}}}' % local)
    deployed = []
    monkeypatch.setattr(core, "redeploy", lambda *a, **k: deployed.append(a))
    monkeypatch.setattr(core, "missing_repos", lambda *a, **k: [])
    out = core.run(settings(tmp_path), reg)
    assert deployed == [] and out["redeploy"][0]["kind"] == SKIP and out["exit"] == 1


def test_archived_and_nodeploy_projects_are_not_active(pair, tmp_path):
    _, local = pair
    reg = tmp_path / "projects.json"
    reg.write_text('{"projects": {"a": {"path": "%s", "archived": true}, '
                   '"b": {"path": "%s", "deploy": false}, "c": {"path": "%s"}}}' % (local, local, local))
    assert [n for n, _ in core.active_projects(reg, 3650)] == ["c"]


# ── settings.json: set-core may ADD its own hooks, nothing else ─────────────

def _settings(*cmds, extra=None):
    d = {"hooks": {"Stop": [{"matcher": "", "hooks": [{"type": "command", "command": c} for c in cmds]}]}}
    d.update(extra or {})
    return __import__("json").dumps(d)


@pytest.mark.parametrize("before,after,ok", [
    (_settings("mine"), _settings("mine", "set-hook-rule-refresh"), True),
    (_settings("mine"), _settings("mine", "other-tool"), False),
    (_settings("mine"), _settings("set-hook-x"), False),
    (_settings("mine"), _settings("mine", extra={"permissions": {}}), False),
    (_settings("mine"), "{not json", False),
])
def test_settings_change_is_set_core_only(before, after, ok):
    assert core.settings_change_is_set_core_only(before, after) is ok


def test_redeploy_accepts_additive_set_core_hooks(tmp_path):
    p = gitproj(tmp_path)
    (p / ".claude").mkdir()
    (p / ".claude" / "settings.json").write_text(_settings("mine"))

    def runner(path):
        (path / ".claude" / "settings.json").write_text(_settings("mine", "set-hook-post-tool"))
        return _Done()

    r = core.redeploy("proj", p, settings(tmp_path), runner=runner)
    assert r.kind == UPDATED and "additive" in r.detail


def test_redeploy_rejects_removed_project_hook(tmp_path):
    p = gitproj(tmp_path)
    (p / ".claude").mkdir()
    (p / ".claude" / "settings.json").write_text(_settings("mine"))

    def runner(path):
        (path / ".claude" / "settings.json").write_text(_settings("set-hook-post-tool"))
        return _Done()

    assert core.redeploy("proj", p, settings(tmp_path), runner=runner).kind == FAIL


# ── services ─────────────────────────────────────────────────────────────────

class _Ctl:
    def __init__(self, active="active", rc=0):
        self.calls, self.active, self.rc = [], active, rc

    def __call__(self, *args):
        self.calls.append(args)
        r = _Done(self.rc if args[0] == "restart" else 0)
        r.stdout = self.active + "\n"
        return r


def _core(tmp_path):
    p = gitproj(tmp_path)
    commit(p, "x", "1")
    return p, int(sh(p, "log", "-1", "--format=%ct"))


def test_stale_set_web_is_restarted_owner_only_flagged(tmp_path):
    core_repo, t = _core(tmp_path)
    ctl = _Ctl()
    out = core.services(core_repo, settings(tmp_path), systemctl=ctl, start_epoch=lambda u: t - 100)
    kinds = {r.name: r.kind for r in out}
    assert kinds == {"set-web.service": UPDATED, "set-agent-owner.service": INFO}
    assert ("restart", "set-web.service") in ctl.calls
    assert not any("set-agent-owner.service" in c for c in ctl.calls)


def test_current_services_are_not_restarted(tmp_path):
    core_repo, t = _core(tmp_path)
    ctl = _Ctl()
    out = core.services(core_repo, settings(tmp_path), systemctl=ctl, start_epoch=lambda u: t + 5)
    assert all(r.kind == OK for r in out) and ctl.calls == []


def test_dry_run_does_not_restart(tmp_path):
    core_repo, t = _core(tmp_path)
    ctl = _Ctl()
    core.services(core_repo, settings(tmp_path, dry_run=True), systemctl=ctl, start_epoch=lambda u: t - 100)
    assert ctl.calls == []


def test_failed_restart_is_fail(tmp_path):
    core_repo, t = _core(tmp_path)
    out = core.services(core_repo, settings(tmp_path), systemctl=_Ctl(active="failed"),
                        start_epoch=lambda u: t - 100)
    assert out[0].kind == FAIL
