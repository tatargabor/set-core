"""A merged worktree goes, everything else stays — on real git repositories."""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from set_orch import disk_cleanup as dc
from set_orch import worktree_close as wc

ROOT = Path(__file__).resolve().parents[2]
TAG = "Signature: 8a477f597d28d172789f06886806bc55\n"


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
                          check=True, capture_output=True, text=True).stdout.strip()


def age(tree, hours):
    """Make the tree look untouched for `hours`, its git records included."""
    old = time.time() - hours * 3600
    git_dir = git(tree, "rev-parse", "--absolute-git-dir")
    for base in (str(tree), git_dir):
        for root, dirs, files in os.walk(base, topdown=False):
            for n in dirs + files:
                os.utime(os.path.join(root, n), (old, old), follow_symlinks=False)


@pytest.fixture
def env(tmp_path, monkeypatch):
    tmp_path = Path(os.path.realpath(tmp_path))
    home, conf, remote = tmp_path / "home", tmp_path / "conf", tmp_path / "remote.git"
    repo = home / "code" / "app"
    repo.mkdir(parents=True)
    conf.mkdir()
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(remote)], check=True)
    git(repo, "init", "-q", "-b", "main")
    (repo / ".gitignore").write_text("ignored/\ntarget/\nnode_modules\n*.mp4\n")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "first")
    git(repo, "remote", "add", "origin", str(remote))
    git(repo, "push", "-q", "origin", "main")
    (conf / "projects.json").write_text(json.dumps({"projects": {"app": {"path": str(repo)}}}))
    for key, value in {"HOME": home, "SET_CONFIG_DIR": conf, "XDG_CONFIG_HOME": home / ".config",
                       "XDG_DATA_HOME": home / ".local/share", "XDG_STATE_HOME": home / ".local/state"}.items():
        monkeypatch.setenv(key, str(value))
    monkeypatch.setattr(dc.shutil, "which", lambda _: None)  # no docker
    return home, repo


def lane(repo, name="lane", commit=True, merge=True, hours=2):
    tree = repo.parent / name
    git(repo, "worktree", "add", "-q", "-b", name, str(tree))
    if commit:
        (tree / f"{name}.txt").write_text(name)
        git(tree, "add", ".")
        git(tree, "commit", "-qm", f"work on {name}")
    if merge:
        git(repo, "merge", "-q", name)
        git(repo, "push", "-q", "origin", "main")
    age(tree, hours)
    return tree


def rebased(repo, tree, hours=2):
    """The lane's commit lands on main under another sha, after a commit of somebody else."""
    (repo / "other.txt").write_text("x")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "other")
    git(repo, "cherry-pick", tree.name)
    git(repo, "push", "-q", "origin", "main")
    age(tree, hours)


def verdict(tree, apply=False):
    rows = [t for t in wc.sweep(apply=apply)["trees"] if t["path"] == str(tree)]
    assert len(rows) == 1
    return rows[0]


def test_a_lane_merged_an_hour_ago_goes_and_its_branch_stays(env):
    _, repo = env
    tree = lane(repo)
    assert verdict(tree)["why"] is None and tree.exists()  # the dry run changes nothing
    assert verdict(tree, apply=True)["removed"]
    assert not tree.exists() and git(repo, "branch", "--list", "lane")


def test_merged_by_rebase_counts_as_merged(env):
    _, repo = env
    tree = lane(repo, merge=False)
    rebased(repo, tree)
    assert git(repo, "rev-list", "--count", "origin/main..lane") == "1"
    assert verdict(tree)["why"] is None


def test_a_rebased_merge_on_a_detached_head_stays(env):
    _, repo = env
    tree = lane(repo, merge=False)
    rebased(repo, tree)
    git(tree, "checkout", "-q", "--detach")
    age(tree, 48)
    assert verdict(tree)["why"] == "unmerged"


def test_unmerged_work_stays(env):
    assert verdict(lane(env[1], merge=False, hours=999), apply=True)["why"] == "unmerged"


def test_merged_only_on_this_machine_stays(env):
    _, repo = env
    tree = lane(repo, merge=False)
    git(repo, "merge", "-q", "lane")
    assert verdict(tree)["why"] == "unmerged"


def test_an_unmerged_merge_commit_stays(env):
    """`git cherry` does not list merge commits: one with a hand-made resolution must not vanish."""
    _, repo = env
    tree = lane(repo)
    git(repo, "checkout", "-q", "-b", "side")
    (repo / "side.txt").write_text("s")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "side")
    git(tree, "merge", "-q", "--no-ff", "-m", "merge side", "side")
    git(repo, "checkout", "-q", "main")
    (repo / "other.txt").write_text("x")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "other")
    git(repo, "cherry-pick", "side")
    git(repo, "push", "-q", "origin", "main")
    age(tree, 48)
    assert verdict(tree)["why"] == "unmerged"


@pytest.mark.parametrize("commit,hours,why", [
    (True, 0.5, "recent"), (True, 2, None), (False, 2, "recent"), (False, 25, None)])
def test_a_new_worktree_waits_longer_than_a_merged_one(env, commit, hours, why):
    assert verdict(lane(env[1], commit=commit, merge=commit, hours=hours))["why"] == why


def test_a_file_written_now_keeps_it_and_a_watcher_mark_does_not(env):
    tree = lane(env[1])
    (tree / "ignored").mkdir()
    (tree / "ignored" / ".watcher-alive").write_text("")
    assert verdict(tree)["why"] is None
    (tree / "ignored" / "notes").write_text("now")
    assert verdict(tree)["why"] == "recent"


def test_dirty_untracked_and_locked_stay(env):
    _, repo = env
    a, b, c = lane(repo, "a"), lane(repo, "b"), lane(repo, "c")
    (a / "a.txt").write_text("changed")
    (b / "new.txt").write_text("new")
    git(repo, "worktree", "lock", str(c))
    assert [verdict(t)["why"] for t in (a, b, c)] == ["dirty", "dirty", "locked"]


def test_a_merge_in_progress_stays(env):
    tree = lane(env[1])
    Path(git(tree, "rev-parse", "--absolute-git-dir"), "MERGE_HEAD").write_text("x")
    assert verdict(tree)["why"] == "in the middle of a git operation"


def test_a_process_inside_keeps_it(env):
    tree = lane(env[1])
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], cwd=tree)
    try:
        assert verdict(tree, apply=True)["why"] == "in use"
    finally:
        child.kill()
        child.wait()


def test_a_unit_that_names_it_keeps_it_while_stopped(env):
    home, repo = env
    tree, longer = lane(repo, "svc"), lane(repo, "svc-2")
    units = home / ".config/systemd/user"
    units.mkdir(parents=True)
    (units / "svc.service").write_text(f"[Service]\nExecStart=%h/code/{longer.name}/run\n")
    assert verdict(longer)["why"] == "named by a systemd unit"
    assert verdict(tree)["why"] is None  # a longer name is not this tree


def test_an_open_mandate_keeps_it_and_an_unreadable_record_keeps_all(env):
    from set_orch.fleet.mandate import MandateStore
    _, repo = env
    tree = lane(repo)
    store = MandateStore()
    mid = store.create(goal="g", project="app", cwd=str(tree), label="l", requested_by="x")["id"]
    assert verdict(tree)["why"] == "an open mandate works in it"
    store.end(mid, "agent-done")
    assert verdict(tree)["why"] is None
    Path(store.path).write_text("{broken")
    assert verdict(tree, apply=True)["why"] == "the open mandates cannot be read"


def test_pins_keep_it(env):
    home, repo = env
    tree = lane(repo)
    pins = home / ".cache/disk-cleanup"
    pins.mkdir(parents=True)
    (pins / "keep.txt").write_text(f"{tree}\n")
    assert verdict(tree)["why"] == "pinned"


def test_unknown_containers_remove_nothing(env, monkeypatch):
    tree = lane(env[1])

    class Blind(dc.Live):
        def __init__(self):
            super().__init__()
            self.blind = "docker did not answer"

    monkeypatch.setattr(dc, "Live", Blind)
    assert verdict(tree, apply=True)["why"] == "docker did not answer" and tree.exists()


def test_build_output_goes_and_a_recording_is_kept(env):
    _, repo = env
    tree = lane(repo)
    for name, text in {"crates/x/target/CACHEDIR.TAG": TAG, "crates/x/target/big.o": "o", "node_modules/m/i.js": "m",
                       "ignored/notes.db": "k", "take.mp4": "film",
                       "ignored/build/plan.txt": "by hand"}.items():
        (tree / name).parent.mkdir(parents=True, exist_ok=True)
        (tree / name).write_text(text)
    age(tree, 2)
    row = verdict(tree, apply=True)
    kept = Path(row["kept_files"])
    record = json.loads((kept / "kept.json").read_text())
    assert not tree.exists()
    assert (kept / "files/take.mp4").read_text() == "film"
    assert (kept / "files/ignored/build/plan.txt").read_text() == "by hand"  # a person's word, not a tool's
    assert record["files"] == ["ignored", "take.mp4"] and record["from"] == str(tree) and record["branch"] == "lane"


def test_a_target_folder_without_the_tag_is_kept(env):
    tree = lane(env[1])
    (tree / "target").mkdir()
    (tree / "target" / "letter.txt").write_text("mine")
    age(tree, 2)
    assert (Path(verdict(tree, apply=True)["kept_files"]) / "files/target/letter.txt").read_text() == "mine"


def test_a_checkout_inside_keeps_it(env):
    tree = lane(env[1])
    subprocess.run(["git", "init", "-q", str(tree / "ignored" / "clone")], check=True)
    age(tree, 2)
    assert verdict(tree)["why"] == "a git checkout is inside it"


def test_over_the_cross_device_limit_the_dry_run_says_kept(env, monkeypatch):
    tree = lane(env[1])
    (tree / "take.mp4").write_text("film" * 4096)
    age(tree, 2)
    monkeypatch.setattr(wc, "CROSS_DEVICE_MAX_KB", 8)
    assert verdict(tree)["why"] is None  # on the same disk a move costs nothing
    monkeypatch.setattr(wc, "_same_device", lambda a, b: False)
    assert "on another disk" in verdict(tree)["why"]


@pytest.mark.parametrize("fail", ["move", "copy", "git"])
def test_a_failed_removal_gives_the_files_back(env, monkeypatch, fail):
    tree = lane(env[1])
    (tree / "a.mp4").write_text("a")
    (tree / "b.mp4").write_text("b")
    age(tree, 2)

    def failing(real):
        def call(src, dst, **k):
            if str(src).endswith("b.mp4") and str(src).startswith(str(tree)):
                raise OSError("disk full")
            return real(src, dst, **k)
        return call
    if fail == "move":
        monkeypatch.setattr(wc.os, "rename", failing(os.rename))
    elif fail == "copy":
        monkeypatch.setattr(wc, "_same_device", lambda a, b: False)
        monkeypatch.setattr(wc.shutil, "copy2", failing(wc.shutil.copy2))
    else:
        real_git = wc.git
        monkeypatch.setattr(wc, "git", lambda t, *a, **k:
                            (1, "") if a[:2] == ("worktree", "remove") else real_git(t, *a, **k))
    row = verdict(tree, apply=True)
    assert not row["removed"] and row["why"]
    assert (tree / "a.mp4").read_text() == "a" and (tree / "b.mp4").read_text() == "b"


def test_files_on_another_disk_are_copied_before_the_tree_goes(env, monkeypatch):
    tree = lane(env[1])
    (tree / "ignored").mkdir()
    (tree / "ignored" / "a").write_text("a")
    age(tree, 2)
    monkeypatch.setattr(wc, "_same_device", lambda a, b: False)
    row = verdict(tree, apply=True)
    assert row["removed"] and (Path(row["kept_files"]) / "files/ignored/a").read_text() == "a"


def test_a_removal_that_stops_half_way_leaves_the_files_in_the_kept_folder(env, monkeypatch):
    _, repo = env
    tree = lane(repo)
    (tree / "a.mp4").write_text("a")
    age(tree, 2)
    real_git = wc.git

    def half(t, *a, **k):
        if a[:2] == ("worktree", "remove"):
            real_git(t, *a, **k)
            tree.mkdir()  # what git could not delete
            return 255, ""
        return real_git(t, *a, **k)
    monkeypatch.setattr(wc, "git", half)
    why = verdict(tree, apply=True)["why"]
    assert Path(why.split(" are in ")[1], "files/a.mp4").read_text() == "a" and not (tree / "a.mp4").exists()


def test_a_copy_is_never_dropped_once_git_began_to_delete(env, monkeypatch):
    tree = lane(env[1])
    (tree / "a.mp4").write_text("a")
    age(tree, 2)
    real_git = wc.git

    def killed(t, *a, **k):
        if a[:2] == ("worktree", "remove"):
            (tree / "a.mp4").unlink()
            return 124, ""
        return real_git(t, *a, **k)
    monkeypatch.setattr(wc, "git", killed)
    monkeypatch.setattr(wc, "_same_device", lambda a, b: False)
    why = verdict(tree, apply=True)["why"]
    assert Path(why.split(" are in ")[1], "files/a.mp4").read_text() == "a"


def test_a_recording_in_a_folder_no_rule_names_is_kept(env):
    """Only *.mp4 is ignored here, yet git reports the whole folder as ignored."""
    tree = lane(env[1])
    (tree / "dist").mkdir()
    (tree / "dist" / "take.mp4").write_text("film")
    age(tree, 2)
    assert (Path(verdict(tree, apply=True)["kept_files"]) / "files/dist/take.mp4").read_text() == "film"


def test_a_file_written_into_a_tree_with_nothing_to_keep_counts_too(env, monkeypatch):
    tree = lane(env[1])
    real = wc.save_lone_commits

    def slow(*args):
        (tree / "late.mp4").write_text("late")
        return real(*args)
    monkeypatch.setattr(wc, "save_lone_commits", slow)
    assert verdict(tree, apply=True)["why"] == "written to while it was being closed"
    assert (tree / "late.mp4").exists()


def test_a_file_written_while_closing_keeps_the_tree(env, monkeypatch):
    tree = lane(env[1])
    (tree / "a.mp4").write_text("a")
    age(tree, 2)
    real = wc.keep_files

    def slow(*args):
        res = real(*args)
        (tree / "late.mp4").write_text("late")
        return res
    monkeypatch.setattr(wc, "keep_files", slow)
    assert verdict(tree, apply=True)["why"] == "written to while it was being closed"
    assert (tree / "a.mp4").exists() and (tree / "late.mp4").exists()


def test_a_second_run_at_the_same_time_removes_nothing(env):
    tree = lane(env[1])
    with wc.only_one() as mine:
        assert mine
        assert verdict(tree, apply=True)["why"] == "another run is removing worktrees now"
    assert verdict(tree, apply=True)["removed"]


def test_ignored_files_are_seen_whatever_the_git_config_says(env):
    _, repo = env
    tree = lane(repo)
    git(repo, "config", "status.showUntrackedFiles", "no")
    (tree / "take.mp4").write_text("film")
    age(tree, 2)
    assert (Path(verdict(tree, apply=True)["kept_files"]) / "files/take.mp4").exists()


def test_a_checkout_inside_a_rebuildable_folder_keeps_it(env):
    _, repo = env
    (repo / ".git/info/exclude").write_text(".venv\n")
    tree = lane(repo)
    subprocess.run(["git", "init", "-q", str(tree / ".venv/src/pkg")], check=True)
    age(tree, 2)
    assert verdict(tree)["why"] == "a git checkout is inside it"


def test_names_that_only_look_generated_are_kept(env):
    _, repo = env
    (repo / ".git/info/exclude").write_text("build\ntest-results\n.next*\n.venv*\ncoverage\n")
    tree = lane(repo)
    for name in ("build/icon", "test-results/proof", ".next-env/x", ".nextcloud/x", ".venv-notes/x", ".next/x"):
        (tree / name).parent.mkdir(parents=True, exist_ok=True)
        (tree / name).write_text("x")
    (tree / "coverage").write_text("a plain file")
    age(tree, 2)
    kept = Path(verdict(tree, apply=True)["kept_files"], "files")
    assert sorted(p.name for p in kept.iterdir()) == [".nextcloud", ".venv-notes", "build", "coverage", "test-results"]


@pytest.mark.parametrize("bit", ["--assume-unchanged", "--skip-worktree"])
def test_an_edit_hidden_from_status_keeps_it(env, bit):
    tree = lane(env[1])
    git(tree, "update-index", bit, "lane.txt")
    (tree / "lane.txt").write_text("local edit")
    age(tree, 2)
    assert verdict(tree)["why"] == "files hidden from git status"


def test_commits_only_the_head_log_reaches_get_a_name(env):
    _, repo = env
    tree = lane(repo)
    git(tree, "checkout", "-q", "--detach")
    (tree / "lone.txt").write_text("lone")
    git(tree, "add", ".")
    git(tree, "commit", "-qm", "lone work")
    lone = git(tree, "rev-parse", "HEAD")
    git(tree, "checkout", "-q", "--detach", "origin/main")
    age(tree, 25)
    assert verdict(tree, apply=True)["removed"]
    assert git(repo, "for-each-ref", "--format=%(objectname)", "refs/set-kept/") == lone


@pytest.mark.parametrize("move", [["checkout", "-q", "-b", "next"], ["reset", "-q", "--hard", "HEAD~1"]])
def test_a_reused_worktree_waits_as_long_as_a_new_one(env, move):
    _, repo = env
    tree = lane(repo)
    git(tree, *move)
    age(tree, 2)
    assert verdict(tree)["why"] == "recent"
    age(tree, 25)
    assert verdict(tree)["why"] is None


def test_a_unit_linked_from_inside_the_tree_keeps_it(env):
    home, repo = env
    tree = lane(repo)
    units = home / ".config/systemd/user"
    units.mkdir(parents=True)
    (units / "svc.service").symlink_to(tree / "lane.txt")
    assert verdict(tree)["why"] == "named by a systemd unit"


def test_the_command_closes_one_tree_and_leaves_the_other(env, tmp_path):
    _, repo = env
    a, b = lane(repo, "a"), lane(repo, "b")
    path = tmp_path / "bin"  # git only: a PATH without docker
    path.mkdir()
    (path / "git").symlink_to(subprocess.check_output(["which", "git"], text=True).strip())
    (path / "du").symlink_to(subprocess.check_output(["which", "du"], text=True).strip())

    def run(*args):
        return subprocess.run([sys.executable, str(ROOT / "bin/set-worktree"), *args], capture_output=True, text=True,
                              env={**os.environ, "PATH": str(path)})
    assert run("close", str(a), "--dry-run").stdout.startswith("would remove") and a.exists()
    done = run("close", str(a))
    assert done.returncode == 0, done.stdout + done.stderr
    assert not a.exists() and b.exists()
    assert run("close", str(repo)).returncode == 1


def test_the_timer_runs_the_sweep_every_hour(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setenv("PATH", "/opt/node/bin:/usr/bin")
    wc.install_timer("/x/set-worktree sweep --apply", tmp_path, systemctl=lambda cmd, check: calls.append(cmd))
    assert "ExecStart=/x/set-worktree sweep --apply" in (tmp_path / "set-worktree-sweep.service").read_text()
    assert 'Environment="PATH=/opt/node/bin:/usr/bin"' in (tmp_path / "set-worktree-sweep.service").read_text()
    assert "OnUnitActiveSec=3600" in (tmp_path / "set-worktree-sweep.timer").read_text()
    assert calls[-1][-1] == "set-worktree-sweep.timer"
