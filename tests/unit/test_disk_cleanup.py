"""The disk-cleanup contract: what a manifest may name, and what the guards keep."""
import json
import os
import subprocess
import time

import pytest
import yaml

from set_orch import disk_cleanup as dc

OLD = time.time() - 30 * 86400


def git(repo, *args):
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
                   check=True, capture_output=True)


def age(path):
    for root, dirs, files in os.walk(path, topdown=False):
        for n in dirs + files:
            os.utime(os.path.join(root, n), (OLD, OLD), follow_symlinks=False)
    os.utime(path, (OLD, OLD))


@pytest.fixture
def env(tmp_path, monkeypatch):
    home = tmp_path / "home"
    repo = home / "code" / "app"
    other = home / "code" / "other"
    for r in (repo, other):
        r.mkdir(parents=True)
        git(r, "init", "-q")
    conf = tmp_path / "conf"
    conf.mkdir()
    (conf / "projects.json").write_text(json.dumps(
        {"projects": {"app": {"path": str(repo)}, "other": {"path": str(other)}}}))
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("SET_CONFIG_DIR", str(conf))
    monkeypatch.setattr(dc.shutil, "which", lambda _: None)  # no docker
    return home, repo, other, conf


def manifest(path, **group):
    g = {"id": "runs", "title": "runs", "tier": "ask", "paths": ["runs/*"], "older_than_days": 7, **group}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump({"version": 1, "groups": [g]}))


def make_run(base, name):
    d = base / name
    d.mkdir(parents=True)
    (d / "log").write_text("x")
    age(d)
    return str(d)


def selected(project="app"):
    return [p for g in dc.scan(project)["groups"] for p in g["paths"]]


@pytest.mark.parametrize("pattern", ["*", "*/x", "../x", "~/*", "~/Documents/*", "/etc/*", "~/.cache/*",
                                     "~/.cache/uv/x", "/data/cache/runs/*", ".git/objects", "a/**"])
def test_committed_manifest_refuses_broad_or_foreign_paths(env, pattern):
    assert dc.path_problem(pattern, str(env[1]), committed=True)


def test_local_manifest_may_name_other_roots_but_committed_may_not_run_commands(env):
    home, repo, _, conf = env
    assert dc.path_problem("/data/cache/runs/*", str(repo), committed=False) is None
    assert dc.path_problem("/data/*", str(repo), committed=False)
    manifest(repo / dc.MANIFEST, paths=None, list=["true"])
    spec = dc.load("app", str(repo))
    groups, problems = spec["groups"], spec["problems"]
    assert not groups and "machine-local" in problems[0]


def test_only_old_idle_unpinned_untracked_runs_are_selected_and_deleted(env):
    home, repo, _, _ = env
    manifest(repo / dc.MANIFEST)
    old = make_run(repo / "runs", "old")
    new = repo / "runs" / "new"
    new.mkdir()
    deep = make_run(repo / "runs", "deep-write")
    (repo / "runs" / "deep-write" / "log").write_text("again")  # the folder stays old, a file is new
    clone = make_run(repo / "runs", "clone")
    git(repo / "runs" / "clone", "init", "-q")
    age(clone)
    tracked = make_run(repo / "runs", "tracked")
    git(repo, "add", "runs/tracked/log")
    pinned = make_run(repo / "runs", "pinned")
    keep = home / ".cache" / "disk-cleanup" / "keep.txt"
    keep.parent.mkdir(parents=True)
    keep.write_text(pinned + "\n")
    assert selected() == [old]

    res = dc.apply("app", "runs", [old, deep, clone, tracked, pinned, str(new)])
    assert res["done"] == 1 and res["skipped"] == {"no longer qualifies": 5}
    assert not os.path.exists(old) and os.path.exists(deep) and os.path.exists(tracked)


def test_apply_rechecks_and_dry_run_deletes_nothing(env):
    _, repo, _, _ = env
    manifest(repo / dc.MANIFEST)
    old = make_run(repo / "runs", "old")
    assert dc.apply("app", "runs", [old], dry_run=True)["done"] == 1
    assert os.path.exists(old)
    with open(os.path.join(old, "log"), "w") as f:
        f.write("written after the scan")
    assert dc.apply("app", "runs", [old])["done"] == 0
    assert os.path.exists(old)


def test_a_cited_run_is_kept_even_when_another_repository_cites_it(env):
    _, repo, other, _ = env
    manifest(repo / dc.MANIFEST, cited=True)
    make_run(repo / "runs", "run-aaa")
    free = make_run(repo / "runs", "run-bbb")
    (other / "notes.md").write_text("measured in run-aaa\n")
    assert selected() == [free]


def test_a_failed_citation_search_keeps_everything(env, monkeypatch):
    _, repo, _, _ = env
    manifest(repo / dc.MANIFEST, cited=True)
    make_run(repo / "runs", "run-aaa")
    monkeypatch.setattr(dc, "cited", lambda *a: None)
    assert selected() == []


def test_keep_newest_symlinks_and_another_projects_tree(env):
    home, repo, other, conf = env
    cache = home / ".cache" / "app-e2e"
    a = make_run(cache, "a")
    b = make_run(cache, "b")
    os.utime(b, (OLD + 60, OLD + 60))
    os.symlink(str(other), str(cache / "link"))
    theirs = make_run(other / "out", "theirs")
    manifest(repo / dc.MANIFEST, paths=["~/.cache/app-e2e/[ab]"], keep_newest=1)
    assert selected() == [a]
    manifest(conf / "disk" / "app.yaml", paths=["~/.cache/app-e2e/link", str(other / "out" / "*")])
    assert selected() == []
    assert os.path.exists(theirs)


def test_list_command_and_look_tier(env):
    home, repo, _, conf = env
    old = make_run(repo / "runs", "old")
    manifest(conf / "disk" / "app.yaml", paths=None, list=["echo", old])
    assert selected() == [old]
    manifest(conf / "disk" / "app.yaml", paths=None, list=["false"])
    assert selected() == [] and "failed" in dc.scan("app")["problems"][0]
    manifest(conf / "disk" / "app.yaml", tier="look")
    assert dc.apply("app", "runs", [old])["error"]
    assert os.path.exists(old)


def test_scan_reports_declared_and_pinned_patterns_of_every_project(env):
    _, repo, other, _ = env
    manifest(repo / dc.MANIFEST)
    manifest(other / dc.MANIFEST)
    data = dc.scan("app")
    assert data["declared"] == [f"{repo}/runs/*", f"{other}/runs/*"]
    assert data["keep"] == []


# -- the fail-open paths the review of 2026-12-14 found ----------------------

def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def test_a_wildcard_pin_inside_a_candidate_protects_it(env):
    _, repo, _, _ = env
    make_run(repo / "runs" / "a", "golden")
    age(repo / "runs" / "a")
    manifest(repo / dc.MANIFEST)
    with open(repo / dc.MANIFEST, "a") as f:
        f.write("keep: ['runs/*/golden']\n")
    assert selected() == []


@pytest.mark.parametrize("where", ["app", "other"])
def test_an_unreadable_manifest_anywhere_stops_apply(env, where):
    _, repo, other, conf = env
    manifest(repo / dc.MANIFEST)
    old = make_run(repo / "runs", "old")
    write(conf / "disk" / f"{where}.yaml", "keep: [x\n")
    assert dc.apply("app", "runs", [old])["done"] == 0
    assert os.path.exists(old)


def test_a_rejected_local_override_does_not_fall_back_to_the_committed_group(env):
    _, repo, _, conf = env
    manifest(repo / dc.MANIFEST, tier="auto", rebuild="make")
    make_run(repo / "runs", "old")
    manifest(conf / "disk" / "app.yaml", tier="look", typo=1)
    assert selected() == []


@pytest.mark.parametrize("pattern,checkout", [("vendor/lib/src", "vendor/lib"), ("sub/.[g]it/objects", "sub")])
def test_nothing_inside_a_nested_checkout_goes(env, pattern, checkout):
    _, repo, _, _ = env
    (repo / checkout).mkdir(parents=True)
    git(repo / checkout, "init", "-q")
    (repo / checkout / "src").mkdir()
    age(repo / checkout)
    manifest(repo / dc.MANIFEST, paths=[pattern])
    assert selected() == []


def test_list_results_are_claimed_and_a_failing_list_stops_apply(env):
    _, repo, _, conf = env
    old = make_run(repo / "runs", "old")
    manifest(conf / "disk" / "app.yaml", paths=None, list=["echo", old])
    assert dc.scan()["declared"] == [old]
    manifest(conf / "disk" / "other.yaml", paths=None, list=["false"])
    assert dc.scan()["error"] and dc.apply("app", "runs", [old])["done"] == 0


def test_a_citation_beside_the_candidate_counts(env):
    _, repo, _, _ = env
    manifest(repo / dc.MANIFEST, cited=True, paths=["runs/run-*"])
    make_run(repo / "runs", "run-7")
    (repo / "runs" / "README.md").write_text("see run-7\n")
    assert selected() == []


def test_each_path_is_checked_again_right_before_it_goes(env, monkeypatch):
    _, repo, _, _ = env
    manifest(repo / dc.MANIFEST)
    a, b = make_run(repo / "runs", "a"), make_run(repo / "runs", "b")
    real = dc.shutil.rmtree

    def rmtree(p):
        real(p)
        with open(os.path.join(b, "log"), "w") as f:
            f.write("resumed")

    monkeypatch.setattr(dc.shutil, "rmtree", rmtree)
    res = dc.apply("app", "runs", [a, b])
    assert res["done"] == 1 and os.path.exists(b)


def test_glob_characters_in_the_repository_path_are_literal(env, tmp_path):
    repo = tmp_path / "home" / "code" / "app[1]"
    make_run(repo / "runs", "a")
    group = {"paths": ["runs/*"]}
    assert dc.matches(group, str(repo))[0] == [str(repo / "runs" / "a")]
    assert dc.pinned(str(repo / "runs" / "a"), [], [dc.expand("runs/a", str(repo))])


# -- second review pass ------------------------------------------------------

@pytest.mark.parametrize("bad", [{"paths": None, "list": ["true"], "typo": 1}, {"paths": "runs/*"}])
def test_a_refused_group_of_unknown_claims_stops_apply(env, bad):
    _, _, _, conf = env
    manifest(conf / "disk" / "other.yaml", **bad)
    assert dc.scan()["error"]


def test_a_corrupt_registry_is_an_error(env):
    conf = env[3]
    (conf / "projects.json").write_text("{")
    assert dc.scan()["error"]


@pytest.mark.parametrize("pin", ["./runs/a", "runs//a", "runs/../runs/a"])
def test_a_pin_that_would_match_nothing_is_an_error(env, pin):
    _, repo, _, _ = env
    write(repo / dc.MANIFEST, f"version: 1\nkeep: ['{pin}']\n")
    assert dc.scan()["error"]


def test_an_excluded_list_entry_stays_claimed(env):
    _, repo, _, conf = env
    old = make_run(repo / "runs", "baseline")
    manifest(conf / "disk" / "app.yaml", paths=None, list=["echo", old], exclude=["base*"])
    assert selected() == [] and dc.scan()["declared"] == [old]


def test_a_bracket_in_a_folder_name_is_not_a_pathspec_glob(env):
    _, repo, _, _ = env
    manifest(repo / dc.MANIFEST, cited=True, paths=["out/*"])
    make_run(repo / "out", "run[1]")
    wanted = make_run(repo / "out", "zzz-cited")
    (repo / "out" / "run1").mkdir()
    (repo / "out" / "run1" / "notes.md").write_text("see zzz-cited\n")
    assert wanted not in selected()


def test_b396_list_command_runs_once_per_scan_and_timeout_reports_not_measured(env, monkeypatch):
    """B-396: scan() caches `list:` commands across contracts() and select(), and a timed-out
    list command fails fast with a 'not measured' problem while still reporting other groups."""
    _, repo, other, conf = env
    old_app = make_run(repo / "runs", "old-app")
    old_other = make_run(other / "runs", "old-other")
    calls = []
    real_run = dc.run

    def spy_run(cmd, timeout=60, cwd=None, inp=None):
        if cmd == ["echo", old_app]:
            calls.append(cmd)
        elif cmd == ["slow-list"]:
            return 124, ""
        return real_run(cmd, timeout=timeout, cwd=cwd, inp=inp)

    monkeypatch.setattr(dc, "run", spy_run)
    manifest(conf / "disk" / "app.yaml", paths=None, list=["echo", old_app])
    manifest(conf / "disk" / "other.yaml", paths=None, list=["slow-list"])

    data = dc.scan()
    assert len(calls) == 1, f"expected list command to run once per scan, got {len(calls)}"
    assert any("timed out" in p and "not measured" in p for p in data["problems"])
    assert any(g["project"] == "app" and g["paths"] == [old_app] for g in data["groups"])
    assert not any(g["project"] == "other" for g in data["groups"])
    assert data["error"] and "timed out" in data["error"]
    assert os.path.exists(old_other)


def test_b396_fresh_and_git_checkout_fail_closed_on_unreadable_dir(env):
    """B-396: in-process scandir guards fail closed when a subdirectory is unreadable,
    and fresh() treats a recently modified nested directory as recent."""
    _, repo, _, _ = env
    d = make_run(repo / "runs", "locked")
    sub = os.path.join(d, "secret")
    os.mkdir(sub)
    age(d)
    # Recent mtime on a nested empty directory counts as fresh.
    os.utime(sub, (time.time(), time.time()))
    assert dc.fresh(d, 7) is True
    age(d)
    os.chmod(sub, 0)
    try:
        assert dc.fresh(d, 7) is True
        assert dc._holds_git_checkout(d) is True
    finally:
        os.chmod(sub, 0o700)


def test_b396_tracked_cache_keeps_non_utf8_tracked_files_and_apply_uses_longer_list_timeout(env, monkeypatch):
    """B-396: raw-byte `git ls-files -z` with os.fsdecode protects non-UTF-8 tracked paths in scan(),
    and apply() passes APPLY_LIST_TIMEOUT_S (> LIST_TIMEOUT_S) to list commands."""
    _, repo, _, conf = env
    manifest(repo / dc.MANIFEST)
    bad = os.fsdecode(os.path.join(os.fsencode(repo / "runs"), b"bad-\xff"))
    os.makedirs(bad)
    with open(os.path.join(bad, "log"), "w") as f:
        f.write("x")
    git(repo, "add", "runs")
    age(bad)
    assert selected() == []

    d = make_run(repo / "runs", "ascii-run")
    seen_timeouts = []
    real_run = dc.run

    def spy_run(cmd, timeout=60, cwd=None, inp=None):
        if cmd == ["echo", d]:
            seen_timeouts.append(timeout)
        return real_run(cmd, timeout=timeout, cwd=cwd, inp=inp)

    monkeypatch.setattr(dc, "run", spy_run)
    manifest(conf / "disk" / "app.yaml", paths=None, list=["echo", d])
    dc.apply("app", "runs", [d], dry_run=True)
    assert seen_timeouts and all(t == dc.APPLY_LIST_TIMEOUT_S for t in seen_timeouts)

    # B-455: a caller that asks for the pins in order to delete may wait as long as apply does.
    seen_timeouts.clear()
    dc.scan()
    assert set(seen_timeouts) == {dc.LIST_TIMEOUT_S}
    seen_timeouts.clear()
    dc.scan(list_timeout=dc.APPLY_LIST_TIMEOUT_S)
    assert set(seen_timeouts) == {dc.APPLY_LIST_TIMEOUT_S}
