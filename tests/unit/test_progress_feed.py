"""progress-feed: milestones from real temporary git repositories, a fake Discord channel.

Every test builds real git repositories (`git init -b main`) in tmp_path, fakes Discord
through the opener argument (every request recorded, 200 with a JSON body, switchable to
fail), sandboxes config in an in-memory store and state in a tmp directory, and records
systemctl calls instead of running them. The real ~/.config, the real registry, the real
systemd and the network are never touched.
"""
from __future__ import annotations

import fcntl
import json
import logging
import os
import subprocess
import time
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from set_orch.fleet import progress_feed as pf
from set_orch.fleet import relay_discord as rd

CHANNEL = "1111111111"
AUTHOR = ("ann", "ann@example.invalid")


@pytest.fixture(autouse=True)
def _isolated_git(monkeypatch):
    """T1: git never sees the machine's config — neither in the helpers nor in the
    code under test (whose runner copies os.environ)."""
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")

PROPOSAL = """## Why

Sessions are slow.

## What Changes

- Login takes one step.
- Cookies last a year.

## Impact

- None.
"""


# --------------------------------------------------------------------------- #
# helpers — config, Discord, systemd, git, the world
# --------------------------------------------------------------------------- #

class Store(dict):
    """A dict that is also called like `local_config.get`, and written like `set_value`."""

    def __call__(self, key, project=None, default=None):
        return dict.get(self, key, default)

    def set_value(self, key, value, project=None):
        self[key] = value


class FakeChannel:
    """An opener that records every request and answers like a readable Discord channel.

    `fail_after` makes every POST AFTER that many accepted ones fail — the
    "second post fails" shape; `post_attempts` counts the attempts, not the successes."""

    def __init__(self, history=None, fail_history=False, fail_posts=False, fail_after=None):
        self.history = [h for h in (history or [])]      # newest first, as Discord returns them
        self.fail_history = fail_history
        self.fail_posts = fail_posts
        self.fail_after = fail_after
        self.requests = []                                # (method, path)
        self.sent = []                                    # accepted message contents
        self.post_attempts = 0

    def __call__(self, req, timeout):
        method = req.get_method()
        path = req.full_url.replace(rd.API, "")
        self.requests.append((method, path))
        if method == "POST" and path.startswith("/channels/") and "/messages" in path:
            self.post_attempts += 1
            if self.fail_posts or (self.fail_after is not None and len(self.sent) >= self.fail_after):
                return 503, b'{"message": "Service Unavailable"}', {}
            content = json.loads(req.data)["content"]
            self.sent.append(content)
            self.history.insert(0, content)
            return 200, json.dumps({"id": str(len(self.sent))}).encode(), {}
        if method == "GET" and "/messages?limit=100" in path:
            if self.fail_history:
                return 403, b"{}", {}
            body = [{"id": str(i), "content": c} for i, c in enumerate(self.history)]
            return 200, json.dumps(body).encode(), {}
        if method == "GET" and path.startswith("/channels/"):
            return 200, b'{"id": "1", "type": 0}', {}
        return 200, b"{}", {}


def disc(fake: FakeChannel) -> rd.Discord:
    return rd.Discord("t", opener=fake, sleep=lambda s: None)


class Sysctl:
    """A systemctl recorder; `is-active` answers from a set flag."""

    def __init__(self, active=True):
        self.calls = []
        self.active = active

    def __call__(self, args, **kw):
        self.calls.append(list(args))
        if "is-active" in args:
            return SimpleNamespace(returncode=0, stdout=("active\n" if self.active else "inactive\n"))
        return SimpleNamespace(returncode=0, stdout="")


def g(repo: Path, *args, author=AUTHOR, when=None, check=True) -> str:
    """T1: isolated from the machine's git config, and no gpg signing on commits/tags."""
    env = dict(os.environ, GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1")
    if when:
        env["GIT_AUTHOR_DATE"] = when
        env["GIT_COMMITTER_DATE"] = when
    proc = subprocess.run(
        ["git", "-c", f"user.name={author[0]}", "-c", f"user.email={author[1]}",
         "-c", "commit.gpgsign=false", "-c", "tag.gpgsign=false", *args],
        cwd=repo, capture_output=True, text=True, env=env)
    if check and proc.returncode:
        raise AssertionError(f"git {args} failed: {proc.stderr}")
    return proc.stdout


def make_repo(base: Path, name: str) -> Path:
    repo = base / name
    repo.mkdir(parents=True)
    g(repo, "init", "-b", "main")
    (repo / "README.md").write_text("x\n")
    g(repo, "add", "-A")
    g(repo, "commit", "-m", "init")
    return repo


def archive(repo: Path, name: str, proposal: str | None = None, author=AUTHOR, when=None) -> None:
    d = repo / "openspec" / "changes" / "archive" / name
    d.mkdir(parents=True)
    if proposal is not None:
        (d / "proposal.md").write_text(proposal, encoding="utf-8")
    else:
        (d / "tasks.md").write_text("- [x] all done\n")   # git tracks no empty directory
    g(repo, "add", "-A")
    g(repo, "commit", "-m", f"archive {name}", author=author, when=when)


def tag(repo: Path, name: str, annotated=False, message=None) -> None:
    args = ["tag"]
    if annotated:
        args += ["-a", "-m", message or f"{name} release"]
    g(repo, *args, name)


def world(tmp_path: Path, *, get=None, projects=None, client=None, opener=None,
          systemctl=None, state=None, git=None, units=None) -> tuple[pf.World, list[str]]:
    """A World whose every seam is a test double; tests that need Discord pass client=disc(fake)."""
    outs: list[str] = []
    store = get if get is not None else Store({pf.KEY_CHANNEL: CHANNEL})
    w = pf.World(
        get=store,
        set_value=store.set_value,
        projects=projects or (lambda: []),
        git=git or pf._run_git,
        client=client,
        opener=opener,
        systemctl=systemctl or Sysctl(),
        state_dir=state or (tmp_path / "feed-state"),
        units=units,
        now=time.time,
        out=outs.append)
    return w, outs


def feed(tmp_path: Path, repo: Path, name="shop", fake: FakeChannel | None = None,
         get=None, **kw) -> tuple[pf.World, list[str], FakeChannel]:
    """A world watching one project called `shop` through a fake channel."""
    fake = fake if fake is not None else FakeChannel()
    w, outs = world(tmp_path, get=get, projects=lambda: [{"name": name, "path": str(repo)}],
                    client=disc(fake), **kw)
    return w, outs, fake


def sha8(repo: Path) -> str:
    """F8: the first 8 characters of the FULL hash — never git's own abbreviation,
    whose length differs between clones."""
    return g(repo, "rev-parse", "HEAD").strip()[:8]


# --------------------------------------------------------------------------- #
# AC-1 … AC-23
# --------------------------------------------------------------------------- #

def test_ac1_an_archived_change_is_committed(tmp_path):
    """AC-1: the default branch gains an archive directory and a scan runs → one archive milestone is found."""
    repo = make_repo(tmp_path, "shop")
    w, outs, fake = feed(tmp_path, repo)
    assert pf.main(["scan"], w) == 0 and fake.sent == []          # first sight = baseline
    archive(repo, "2026-12-06-fast-login", PROPOSAL)
    assert pf.main(["scan"], w) == 0
    assert len(fake.sent) == 1
    assert fake.sent[0].splitlines()[0] == "✅ **shop** · fast-login"
    assert pf.load_state(w.state_dir)["last_scan"]["found"] == 1


def test_ac2_an_archive_that_is_not_committed(tmp_path):
    """AC-2: the archive directory exists only in the working tree → no milestone is found."""
    repo = make_repo(tmp_path, "shop")
    w, outs, fake = feed(tmp_path, repo)
    assert pf.main(["scan"], w) == 0
    d = repo / "openspec" / "changes" / "archive" / "2026-12-06-fast-login"
    d.mkdir(parents=True)
    (d / "proposal.md").write_text(PROPOSAL)
    assert pf.main(["scan"], w) == 0
    assert fake.sent == []
    assert pf.load_state(w.state_dir)["last_scan"]["found"] == 0


def test_ac3_a_registry_entry_marked_archived(tmp_path):
    """AC-3: a project with `archived: true` in the registry is not read."""
    repo = make_repo(tmp_path, "shop")
    tag(repo, "v1.0.0")
    fake = FakeChannel()
    w, outs = world(tmp_path, projects=lambda: [
        {"name": "shop", "path": str(repo), "archived": True}], client=disc(fake))
    assert pf.main(["scan"], w) == 0
    assert fake.sent == [] and fake.requests == []
    assert pf.load_state(w.state_dir)["projects"] == {}          # never even read


def test_ac4_a_broken_project(tmp_path):
    """AC-4: one project's path does not exist, another has a new tag → the tag is posted, one skipped reported."""
    repo = make_repo(tmp_path, "shop")
    fake = FakeChannel()
    w, outs = world(tmp_path, projects=lambda: [
        {"name": "gone", "path": str(tmp_path / "does-not-exist")},
        {"name": "shop", "path": str(repo)}], client=disc(fake))
    assert pf.main(["scan"], w) == 0
    tag(repo, "v1.4.0")
    assert pf.main(["scan"], w) == 0
    assert [m.splitlines()[0] for m in fake.sent] == ["🏷️ **shop** · v1.4.0"]
    assert any("skipped 1" in line for line in outs)


def test_ac5_first_sight_is_a_silent_baseline(tmp_path):
    """AC-5: a project with history is scanned for the first time → nothing posted; a change archived afterwards is."""
    repo = make_repo(tmp_path, "shop")
    for i in range(3):
        archive(repo, f"2026-11-0{i + 1}-old-change-{i}", PROPOSAL)
    w, outs, fake = feed(tmp_path, repo)
    assert pf.main(["scan"], w) == 0
    assert fake.sent == []
    archive(repo, "2026-12-06-fast-login", PROPOSAL)
    assert pf.main(["scan"], w) == 0
    assert [m.splitlines()[0] for m in fake.sent] == ["✅ **shop** · fast-login"]


def test_ac6_an_archived_change_with_a_proposal(tmp_path):
    """AC-6: the message has the three fixed lines — first line, proposal line, author line."""
    repo = make_repo(tmp_path, "shop")
    w, outs, fake = feed(tmp_path, repo)
    assert pf.main(["scan"], w) == 0
    archive(repo, "2026-12-06-fast-login", PROPOSAL)
    assert pf.main(["scan"], w) == 0
    assert fake.sent == [f"✅ **shop** · fast-login\nLogin takes one step.\n-# ann · {sha8(repo)}"]


def test_ac7_no_proposal(tmp_path):
    """AC-7: the archived directory holds no proposal.md → first line and author line only."""
    repo = make_repo(tmp_path, "shop")
    w, outs, fake = feed(tmp_path, repo)
    assert pf.main(["scan"], w) == 0
    archive(repo, "2026-12-06-bare")                      # no proposal
    assert pf.main(["scan"], w) == 0
    assert fake.sent == [f"✅ **shop** · bare\n-# ann · {sha8(repo)}"]


def test_ac8_a_lightweight_tag(tmp_path):
    """AC-8: a lightweight tag → the tag line and the author line, no subject line."""
    repo = make_repo(tmp_path, "shop")
    w, outs, fake = feed(tmp_path, repo)
    assert pf.main(["scan"], w) == 0
    sha = sha8(repo)
    tag(repo, "v1.4.0")                                   # lightweight: no -a, no message
    assert pf.main(["scan"], w) == 0
    assert fake.sent == [f"🏷️ **shop** · v1.4.0\n-# ann · {sha}"]


def test_ac9_a_pull_brings_twelve_archives(tmp_path):
    """AC-9: twelve archives between two scans → one roll-up message, all twelve seen."""
    repo = make_repo(tmp_path, "shop")
    w, outs, fake = feed(tmp_path, repo)
    assert pf.main(["scan"], w) == 0
    for i in range(12):
        archive(repo, f"2026-12-06-change-{i:02d}", PROPOSAL)
    assert pf.main(["scan"], w) == 0
    assert len(fake.sent) == 1
    names = ", ".join(f"change-{i:02d}" for i in range(12))
    assert fake.sent[0] == f"✅ **shop** · 12 changes archived\n{names}"
    assert pf.main(["scan"], w) == 0                      # all twelve seen: nothing more posts
    assert len(fake.sent) == 1


def test_ac10_five_archives_are_five_messages(tmp_path):
    """AC-10: five archives between two scans → five messages (the roll-up starts above five)."""
    repo = make_repo(tmp_path, "shop")
    w, outs, fake = feed(tmp_path, repo)
    assert pf.main(["scan"], w) == 0
    for i in range(5):
        archive(repo, f"2026-12-06-change-{i:02d}", PROPOSAL)
    assert pf.main(["scan"], w) == 0
    assert len(fake.sent) == 5
    assert {m.splitlines()[0] for m in fake.sent} == {f"✅ **shop** · change-{i:02d}" for i in range(5)}


def test_ac11_discord_is_down(tmp_path):
    """AC-11: the post fails → the milestone is not recorded, the scan exits non-zero, the next scan posts it."""
    repo = make_repo(tmp_path, "shop")
    down = FakeChannel(fail_posts=True)
    store = Store({pf.KEY_CHANNEL: CHANNEL})
    w1, _ = world(tmp_path, get=store, projects=lambda: [{"name": "shop", "path": str(repo)}],
                  client=disc(down))
    assert pf.main(["scan"], w1) == 0                     # baseline needs no Discord
    archive(repo, "2026-12-06-fast-login", PROPOSAL)
    assert pf.main(["scan"], w1) == 1
    assert down.sent == []
    state = pf.load_state(w1.state_dir)
    pkey = pf.project_key(repo.resolve())
    mkey = pf.milestone_key("archive", "2026-12-06-fast-login")
    assert mkey not in (state["projects"].get(pkey) or [])
    up = FakeChannel()                                    # the next scan, Discord back
    w2, outs2 = world(tmp_path, get=store, state=w1.state_dir,
                      projects=lambda: [{"name": "shop", "path": str(repo)}], client=disc(up))
    assert pf.main(["scan"], w2) == 0
    assert [m.splitlines()[0] for m in up.sent] == ["✅ **shop** · fast-login"]


def test_ac12_dry_run(tmp_path):
    """AC-12: `scan --dry-run` prints both messages, posts nothing, changes no state; a real scan still posts both."""
    repo = make_repo(tmp_path, "shop")
    w, outs, fake = feed(tmp_path, repo)
    assert pf.main(["scan"], w) == 0
    archive(repo, "2026-12-06-fast-login", PROPOSAL)
    tag(repo, "v1.4.0")
    before = (w.state_dir / "state.json").read_text()
    outs.clear()
    assert pf.main(["scan", "--dry-run"], w) == 0
    assert fake.requests == []                            # Discord is called for nothing
    assert (w.state_dir / "state.json").read_text() == before
    printed = "\n".join(outs)
    assert "✅ **shop** · fast-login" in printed and "🏷️ **shop** · v1.4.0" in printed
    assert pf.main(["scan"], w) == 0                      # the real scan still posts both
    assert len(fake.sent) == 2


def test_ac13_another_machine_posted_it_first(tmp_path):
    """AC-13/F9: the channel holds the first line AND the same 8-char hash → nothing
    posted, the milestone is seen."""
    repo = make_repo(tmp_path, "shop")
    w, outs, fake = feed(tmp_path, repo)
    assert pf.main(["scan"], w) == 0                       # baseline
    archive(repo, "2026-12-06-fast-login", PROPOSAL)
    seeded = FakeChannel(history=[
        f"✅ **shop** · fast-login\nLogin takes one step.\n-# someone · {sha8(repo)}"])
    w2, outs2, fake2 = feed(tmp_path, repo, fake=seeded, state=w.state_dir)
    assert pf.main(["scan"], w2) == 0
    assert fake2.sent == []
    state = pf.load_state(w2.state_dir)
    pkey = pf.project_key(repo.resolve())
    assert pf.milestone_key("archive", "2026-12-06-fast-login") in state["projects"][pkey]
    assert pf.main(["scan"], w2) == 0 and fake2.sent == []  # and it stays seen


def test_ac14_history_is_not_readable(tmp_path):
    """AC-14: reading the channel's history fails and a milestone is found → the milestone is posted."""
    repo = make_repo(tmp_path, "shop")
    fake = FakeChannel(fail_history=True)
    w, outs, fake = feed(tmp_path, repo, fake=fake)
    assert pf.main(["scan"], w) == 0
    archive(repo, "2026-12-06-fast-login", PROPOSAL)
    assert pf.main(["scan"], w) == 0                      # best effort: post anyway
    assert [m.splitlines()[0] for m in fake.sent] == ["✅ **shop** · fast-login"]


def test_ac15_a_deploy_is_announced(tmp_path, monkeypatch):
    """AC-15: an agent in the project runs announce --kind deploy → the 🚀 line and the author line."""
    repo = make_repo(tmp_path, "shop-dir")                # the directory name differs…
    g(repo, "config", "user.name", "ann")
    monkeypatch.chdir(repo)
    w, outs, fake = feed(tmp_path, repo, name="registry-shop")   # …from the registry name
    rc = pf.main(["announce", "fast-login is live on the test system", "--kind", "deploy"], w)
    assert rc == 0
    assert fake.sent == ["🚀 **registry-shop** · fast-login is live on the test system\n-# ann"]


def test_ac16_announce_with_no_channel(tmp_path):
    """AC-16: announce on a machine with no progress_feed.channel_id → exit 3, how to set one up, nothing posted."""
    repo = make_repo(tmp_path, "shop")
    w, outs, fake = feed(tmp_path, repo, get=Store())
    rc = pf.main(["announce", "fast-login is live", "--kind", "deploy"], w)
    assert rc == 3
    assert fake.sent == []
    assert any("setup" in line for line in outs)


def test_ac17_a_project_is_skipped(tmp_path):
    """AC-17: progress_feed.skip is `scratch-*` and scratch-lab archives a change → nothing posted."""
    repo = make_repo(tmp_path, "scratch-lab")
    store = Store({pf.KEY_CHANNEL: CHANNEL, pf.KEY_SKIP: "scratch-*"})
    w, outs, fake = feed(tmp_path, repo, name="scratch-lab", get=store)
    assert pf.main(["scan"], w) == 0
    archive(repo, "2026-12-06-fast-login", PROPOSAL)
    assert pf.main(["scan"], w) == 0
    assert fake.sent == []


def test_ac18_tags_switched_off_then_on(tmp_path):
    """AC-18: tags off, a tag created, tags on → that tag is never posted, a later one is."""
    repo = make_repo(tmp_path, "shop")
    store = Store({pf.KEY_CHANNEL: CHANNEL, pf.KEY_KINDS: "archive,announce"})
    w, outs, fake = feed(tmp_path, repo, get=store)
    assert pf.main(["scan"], w) == 0
    tag(repo, "v1.0.0")
    assert pf.main(["scan"], w) == 0                      # recorded as seen without a post
    assert fake.sent == []
    store[pf.KEY_KINDS] = "archive,tag,announce"
    tag(repo, "v1.1.0")
    assert pf.main(["scan"], w) == 0
    assert [m.splitlines()[0] for m in fake.sent] == ["🏷️ **shop** · v1.1.0"]


def test_ac19_preview_tuning_before_switching_on(tmp_path):
    """AC-19: preview --days 3 with no channel configured → the last three days' milestones, exit 0."""
    repo = make_repo(tmp_path, "shop")
    old = (datetime.now() - timedelta(days=40)).strftime("%Y-%m-%dT%H:%M:%S")
    archive(repo, "2026-10-01-ancient-change", PROPOSAL, when=old)   # dated where it sits in history:
    archive(repo, "2026-12-06-fresh-change", PROPOSAL)               # git log --since prunes the walk
    tag(repo, "v9.0.0")                                              # at the first too-old commit

    fake = FakeChannel()
    w, outs, fake = feed(tmp_path, repo, fake=fake, get=Store())
    assert pf.main(["preview", "--days", "3"], w) == 0
    printed = "\n".join(outs)
    assert "✅ **shop** · fresh-change" in printed
    assert "🏷️ **shop** · v9.0.0" in printed
    assert "ancient-change" not in printed
    assert fake.requests == []                            # Discord is called for nothing
    assert not (w.state_dir / "state.json").exists()      # and no state is read or written


def test_ac20_setup_without_the_relay_bot(tmp_path, monkeypatch):
    """AC-20: setup --channel with no relay bot token → exit 2, names set-relay-discord setup, stores nothing."""
    monkeypatch.setenv("SET_CONFIG_DIR", str(tmp_path / "cfg"))   # no relay-discord.token there
    repo = make_repo(tmp_path, "shop")
    store = Store()
    w, outs = world(tmp_path, get=store, projects=lambda: [{"name": "shop", "path": str(repo)}],
                    client=disc(FakeChannel()), units=tmp_path / "units")
    assert pf.main(["setup", "--channel", CHANNEL], w) == 2
    assert any("set-relay-discord setup" in line for line in outs)
    assert pf.KEY_CHANNEL not in store
    assert not (tmp_path / "units").exists()              # nothing was installed either


def test_ac21_setup(tmp_path, monkeypatch):
    """AC-21: setup --channel with a working bot → the channel is stored, nothing is posted, the timer is active."""
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    token = cfg / "relay-discord.token"
    token.write_text("bot-token-value\n")
    os.chmod(token, 0o600)
    monkeypatch.setenv("SET_CONFIG_DIR", str(cfg))
    repo = make_repo(tmp_path, "shop")
    archive(repo, "2026-11-01-old-change", PROPOSAL)
    store = Store()
    sysctl = Sysctl()
    units = tmp_path / "units"
    fake = FakeChannel()
    w, outs, fake = feed(tmp_path, repo, fake=fake, get=store)
    w.systemctl, w.units = sysctl, units
    assert pf.main(["setup", "--channel", CHANNEL], w) == 0
    assert store[pf.KEY_CHANNEL] == CHANNEL
    assert fake.sent == []                                # the baseline posts nothing
    assert (units / "set-progress.timer").exists()
    assert any("enable" in c and f"{pf.UNIT_NAME}.timer" in c for c in sysctl.calls)
    outs.clear()
    assert pf.main(["status"], w) == 0
    assert any("timer: active" in line for line in outs)
    archive(repo, "2026-12-06-fast-login", PROPOSAL)      # the next archived change…
    assert pf.main(["scan"], w) == 0                      # …is posted (within five minutes by the timer)
    assert [m.splitlines()[0] for m in fake.sent] == ["✅ **shop** · fast-login"]


def test_ac22_remove(tmp_path, monkeypatch):
    """AC-22: setup --remove → the timer is gone, status says no channel, a later setup posts no old milestone."""
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    token = cfg / "relay-discord.token"
    token.write_text("bot-token-value\n")
    os.chmod(token, 0o600)
    monkeypatch.setenv("SET_CONFIG_DIR", str(cfg))
    repo = make_repo(tmp_path, "shop")
    archive(repo, "2026-11-01-old-change", PROPOSAL)
    store = Store()
    sysctl = Sysctl()
    units = tmp_path / "units"
    fake = FakeChannel()
    w, outs, fake = feed(tmp_path, repo, fake=fake, get=store)
    w.systemctl, w.units = sysctl, units
    assert pf.main(["setup", "--channel", CHANNEL], w) == 0
    archive(repo, "2026-12-06-fast-login", PROPOSAL)      # finished while the feed was off
    assert pf.main(["setup", "--remove"], w) == 0
    assert not (units / "set-progress.timer").exists()
    assert any("disable" in c and f"{pf.UNIT_NAME}.timer" in c for c in sysctl.calls)
    outs.clear()
    assert pf.main(["status"], w) == 0
    assert any("channel: not set" in line for line in outs)
    assert pf.main(["setup", "--channel", CHANNEL], w) == 0       # a later setup…
    assert fake.sent == []                                        # …posts no old milestone
    assert pf.main(["scan"], w) == 0
    assert fake.sent == []          # the change finished while the feed was off stays unposted
    archive(repo, "2026-12-07-after-setup", PROPOSAL)
    assert pf.main(["scan"], w) == 0
    assert [m.splitlines()[0] for m in fake.sent] == ["✅ **shop** · after-setup"]  # only the new one


def test_ac23_the_state_after_a_scan(tmp_path, caplog):
    """AC-23/T17: after a scan posted a milestone, neither the project name nor the
    change name occurs in the state directory OR in the scan's log records."""
    repo = make_repo(tmp_path, "shop")
    w, outs, fake = feed(tmp_path, repo)
    with caplog.at_level(logging.DEBUG, logger="set_orch.fleet.progress_feed"):
        assert pf.main(["scan"], w) == 0
        archive(repo, "2026-12-06-fast-login", PROPOSAL)
        assert pf.main(["scan"], w) == 0
    assert fake.sent
    blob = "\n".join(p.read_text() for p in w.state_dir.iterdir() if p.is_file())
    assert "shop" not in blob and "fast-login" not in blob
    assert "shop" not in caplog.text and "fast-login" not in caplog.text


# --------------------------------------------------------------------------- #
# the extra checks the tasks ask for beyond the ACs
# --------------------------------------------------------------------------- #

def test_the_proposal_line_is_cut_at_200_on_a_word_boundary(tmp_path):
    """A first What-Changes item longer than 200 characters is cut on a word boundary with `…`."""
    repo = make_repo(tmp_path, "shop")
    long_item = " ".join(f"word{i}" for i in range(60))
    w, outs, fake = feed(tmp_path, repo)
    assert pf.main(["scan"], w) == 0
    archive(repo, "2026-12-06-long-one", f"## What Changes\n\n- {long_item}\n")
    assert pf.main(["scan"], w) == 0
    second = fake.sent[0].splitlines()[1]
    assert len(second) <= 200 and second.endswith("…")
    head = second[:-1]
    assert long_item.startswith(head)
    assert long_item[len(head)] == " "                     # a word boundary, not a split word


def test_a_project_whose_git_call_raises_does_not_stop_the_scan(tmp_path):
    """A git runner that raises for one project: that project is skipped and counted, the rest is posted."""
    repo_a, repo_b = make_repo(tmp_path, "a"), make_repo(tmp_path, "b")
    projects = lambda: [{"name": "a", "path": str(repo_a)}, {"name": "b", "path": str(repo_b)}]  # noqa: E731
    fake = FakeChannel()
    w, outs = world(tmp_path, projects=projects, client=disc(fake))
    assert pf.main(["scan"], w) == 0
    archive(repo_a, "2026-12-06-aaa", PROPOSAL)
    tag(repo_b, "v2.0.0")

    def raising(args, cwd):
        if Path(cwd).resolve() == repo_a.resolve():
            raise RuntimeError("git exploded")
        return pf._run_git(args, cwd)

    w.git = raising
    outs.clear()
    assert pf.main(["scan"], w) == 0
    assert [m.splitlines()[0] for m in fake.sent] == ["🏷️ **b** · v2.0.0"]
    assert any("skipped 1" in line for line in outs)


def test_a_second_scan_while_the_lock_is_held_exits_zero_without_scanning(tmp_path):
    """Two scans never overlap: a scan that finds the lock held exits 0 without scanning."""
    repo = make_repo(tmp_path, "shop")
    w, outs, fake = feed(tmp_path, repo)
    assert pf.main(["scan"], w) == 0
    archive(repo, "2026-12-06-fast-login", PROPOSAL)
    w.state_dir.mkdir(parents=True, exist_ok=True)
    fd = os.open(w.state_dir / "lock", os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        outs.clear()
        assert pf.main(["scan"], w) == 0
        assert fake.sent == []
        assert any("another scan" in line for line in outs)
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)
    assert pf.main(["scan"], w) == 0                       # and with the lock free it posts
    assert len(fake.sent) == 1


def test_the_bot_token_never_appears_in_output_or_logs(tmp_path, monkeypatch, caplog):
    """The token is read through the relay's reader and never printed or logged."""
    token = "SuperSecretTokenValue987654"
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    tfile = cfg / "relay-discord.token"
    tfile.write_text(token + "\n")
    os.chmod(tfile, 0o600)
    monkeypatch.setenv("SET_CONFIG_DIR", str(cfg))
    repo = make_repo(tmp_path, "shop")
    fake = FakeChannel()
    w, outs, fake = feed(tmp_path, repo, fake=fake)
    w.client, w.opener = None, fake                       # force the real token through the fake opener
    with caplog.at_level(logging.DEBUG, logger="set_orch.fleet.progress_feed"):
        assert pf.main(["scan"], w) == 0                   # baseline
        archive(repo, "2026-12-06-fast-login", PROPOSAL)
        assert pf.main(["scan"], w) == 0                   # posts through the token
    assert len(fake.sent) == 1                             # the token WAS used…
    assert token not in "\n".join(outs)                    # …and appears nowhere else
    assert token not in caplog.text


# --------------------------------------------------------------------------- #
# the review fixes: F1 … F19
# --------------------------------------------------------------------------- #

def test_an_unchanged_project_with_30_seen_archives_runs_no_log_and_no_show(tmp_path):
    """F1: detail lookups happen only for candidates to post — a baseline and an
    unchanged scan of a project with 30 seen archives run no `git log`, no `git show`."""
    repo = make_repo(tmp_path, "shop")
    for i in range(30):
        archive(repo, f"2026-11-01-change-{i:02d}", PROPOSAL)
    calls: list[str] = []

    def counting(args, cwd):
        calls.append(args[0])
        return pf._run_git(args, cwd)

    w, outs, fake = feed(tmp_path, repo, git=counting)
    assert pf.main(["scan"], w) == 0                       # the baseline
    assert not any(c in ("log", "show") for c in calls)
    calls.clear()
    assert pf.main(["scan"], w) == 0                       # unchanged
    assert not any(c in ("log", "show") for c in calls)
    assert fake.sent == []


def test_the_second_post_fails(tmp_path):
    """T2/spec "the second post fails": first seen, second unseen, exactly two send
    attempts for three milestones, exit 1; a later working scan posts the remaining two."""
    repo = make_repo(tmp_path, "shop")
    w, outs, fake = feed(tmp_path, repo)
    assert pf.main(["scan"], w) == 0
    for i in range(3):
        archive(repo, f"2026-12-06-change-{i:02d}", PROPOSAL)
    flaky = FakeChannel(fail_after=1)
    w2, outs2 = world(tmp_path, state=w.state_dir,
                      projects=lambda: [{"name": "shop", "path": str(repo)}], client=disc(flaky))
    assert pf.main(["scan"], w2) == 1
    assert flaky.post_attempts == 2                        # the second failed, no third was tried
    assert [m.split("\n")[0] for m in flaky.sent] == ["✅ **shop** · change-00"]
    state = pf.load_state(w2.state_dir)
    pkey = pf.project_key(repo.resolve())
    seen = state["projects"][pkey]
    assert pf.milestone_key("archive", "2026-12-06-change-00") in seen
    assert pf.milestone_key("archive", "2026-12-06-change-01") not in seen
    assert pf.milestone_key("archive", "2026-12-06-change-02") not in seen
    up = FakeChannel()
    w3, outs3 = world(tmp_path, state=w2.state_dir,
                      projects=lambda: [{"name": "shop", "path": str(repo)}], client=disc(up))
    assert pf.main(["scan"], w3) == 0                      # the next scan posts the rest
    assert [m.split("\n")[0] for m in up.sent] == ["✅ **shop** · change-01", "✅ **shop** · change-02"]


def test_a_rollup_whose_post_fails_sees_none_of_its_milestones(tmp_path):
    """T3: when a roll-up's post fails, none of its milestones is seen — the whole
    burst goes out with a later scan."""
    repo = make_repo(tmp_path, "shop")
    w, outs, fake = feed(tmp_path, repo)
    assert pf.main(["scan"], w) == 0
    for i in range(12):
        archive(repo, f"2026-12-06-change-{i:02d}", PROPOSAL)
    down = FakeChannel(fail_posts=True)
    w2, _ = world(tmp_path, state=w.state_dir,
                  projects=lambda: [{"name": "shop", "path": str(repo)}], client=disc(down))
    assert pf.main(["scan"], w2) == 1
    assert down.sent == []
    state = pf.load_state(w2.state_dir)
    seen = state["projects"][pf.project_key(repo.resolve())]
    assert not any(pf.milestone_key("archive", f"2026-12-06-change-{i:02d}") in seen
                   for i in range(12))


def test_scan_with_no_channel_keeps_milestones_unseen(tmp_path):
    """T4: a scan with no channel configured exits non-zero and keeps the milestone
    unseen; a later configured scan posts it."""
    repo = make_repo(tmp_path, "shop")
    store = Store()                                        # no channel
    fake = FakeChannel()
    w, outs = world(tmp_path, get=store, projects=lambda: [{"name": "shop", "path": str(repo)}],
                    client=disc(fake))
    assert pf.main(["scan"], w) == 0                       # baseline needs no channel
    archive(repo, "2026-12-06-fast-login", PROPOSAL)
    fake.requests.clear()
    assert pf.main(["scan"], w) == 1
    assert fake.requests == []                             # Discord was called for nothing
    state = pf.load_state(w.state_dir)
    assert pf.milestone_key("archive", "2026-12-06-fast-login") \
        not in state["projects"][pf.project_key(repo.resolve())]
    store[pf.KEY_CHANNEL] = CHANNEL
    assert pf.main(["scan"], w) == 0
    assert [m.split("\n")[0] for m in fake.sent] == ["✅ **shop** · fast-login"]


def test_scan_with_no_token_keeps_milestones_unseen(tmp_path, monkeypatch):
    """T4: a scan with no relay bot token exits non-zero and keeps the milestone
    unseen; a later scan with the token posts it."""
    monkeypatch.setenv("SET_CONFIG_DIR", str(tmp_path / "cfg"))    # no token file there
    repo = make_repo(tmp_path, "shop")
    fake = FakeChannel()
    w, outs = world(tmp_path, get=Store({pf.KEY_CHANNEL: CHANNEL}), client=None, opener=None,
                    projects=lambda: [{"name": "shop", "path": str(repo)}])
    assert pf.main(["scan"], w) == 0                       # baseline: no candidates, no client
    archive(repo, "2026-12-06-fast-login", PROPOSAL)
    assert pf.main(["scan"], w) == 1
    state = pf.load_state(w.state_dir)
    assert pf.milestone_key("archive", "2026-12-06-fast-login") \
        not in state["projects"][pf.project_key(repo.resolve())]
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    token = cfg / "relay-discord.token"
    token.write_text("bot-token-value\n")
    os.chmod(token, 0o600)
    w.opener = fake                                        # client is still None: built from the token
    assert pf.main(["scan"], w) == 0
    assert [m.split("\n")[0] for m in fake.sent] == ["✅ **shop** · fast-login"]


def test_the_20_message_cap(tmp_path):
    """T5: 25 single milestones over several projects → 20 posted, 5 unseen, the next
    scan posts the 5. Pins the `counts["posted"] >= MAX_MESSAGES` break in scan()."""
    repos = [make_repo(tmp_path, f"p{i}") for i in range(5)]
    projects = lambda: [{"name": f"p{i}", "path": str(r)} for i, r in enumerate(repos)]  # noqa: E731
    fake = FakeChannel()
    w, outs = world(tmp_path, projects=projects, client=disc(fake))
    assert pf.main(["scan"], w) == 0                       # baseline
    for repo in repos:
        for i in range(5):
            archive(repo, f"2026-12-06-change-{i:02d}", PROPOSAL)
    assert pf.main(["scan"], w) == 0                       # the cap does not fail the scan
    assert len(fake.sent) == 20
    state = pf.load_state(w.state_dir)
    for i, repo in enumerate(repos):
        seen = state["projects"][pf.project_key(repo.resolve())]
        unseen = [j for j in range(5)
                  if pf.milestone_key("archive", f"2026-12-06-change-{j:02d}") not in seen]
        assert unseen == ([0, 1, 2, 3, 4] if i == 4 else [])
    assert pf.main(["scan"], w) == 0
    assert len(fake.sent) == 25


def test_state_file_and_directory_modes(tmp_path):
    """T6/F18: the state directory is 0700 and state.json 0600 — pins the chmod calls
    in save_state() and scan(). Run under umask 0 with a wide pre-existing directory and
    a stale wide tmp file, so only the explicit chmods can produce the modes."""
    repo = make_repo(tmp_path, "shop")
    w, outs, fake = feed(tmp_path, repo)
    old = os.umask(0)
    try:
        w.state_dir.mkdir(parents=True)
        os.chmod(w.state_dir, 0o777)
        stale = w.state_dir / "state.json.tmp"
        stale.write_text("{}")
        os.chmod(stale, 0o666)
        assert pf.main(["scan"], w) == 0
        archive(repo, "2026-12-06-fast-login", PROPOSAL)
        assert pf.main(["scan"], w) == 0
        assert w.state_dir.stat().st_mode & 0o777 == 0o700
        assert (w.state_dir / "state.json").stat().st_mode & 0o777 == 0o600
    finally:
        os.umask(old)


def test_a_corrupt_state_file_is_one_warning_and_a_fresh_baseline(tmp_path, caplog):
    """T7/F4: a state file that does not parse logs ONE warning (error class name
    only), posts nothing, baselines everything again; a later archive is posted."""
    repo = make_repo(tmp_path, "shop")
    w, outs, fake = feed(tmp_path, repo)
    assert pf.main(["scan"], w) == 0
    archive(repo, "2026-12-06-fast-login", PROPOSAL)
    (w.state_dir / "state.json").write_text("this is not json{", encoding="utf-8")
    with caplog.at_level(logging.WARNING, logger="set_orch.fleet.progress_feed"):
        assert pf.main(["scan"], w) == 0                   # treated as no state → baseline again
    assert fake.sent == []
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert "JSONDecodeError" in warnings[0].getMessage()
    archive(repo, "2026-12-06-newer-one", PROPOSAL)
    assert pf.main(["scan"], w) == 0
    assert [m.split("\n")[0] for m in fake.sent] == ["✅ **shop** · newer-one"]


def test_annotated_tag_details(tmp_path):
    """T8/F8/F11/F7: an annotated tag shows the tagger, the peeled commit's 8-char
    hash and its subject; a subject equal to the name is not repeated; a dated tag
    name is shown whole."""
    repo = make_repo(tmp_path, "shop")
    w, outs, fake = feed(tmp_path, repo)
    assert pf.main(["scan"], w) == 0
    g(repo, "tag", "-a", "v2.0.0", "-m", "Second release")
    g(repo, "tag", "-a", "v3.0.0", "-m", "V3.0.0")               # subject equals the name
    g(repo, "tag", "-a", "2026-01-01-release", "-m", "yearly cut")
    assert pf.main(["scan"], w) == 0
    by_first = {m.split("\n")[0]: m for m in fake.sent}
    assert by_first[f"🏷️ **shop** · v2.0.0"] == \
        f"🏷️ **shop** · v2.0.0\nSecond release\n-# ann · {sha8(repo)}"
    assert by_first["🏷️ **shop** · v3.0.0"] == \
        f"🏷️ **shop** · v3.0.0\n-# ann · {sha8(repo)}"          # no second line
    assert "🏷️ **shop** · 2026-01-01-release" in by_first       # the date prefix is kept
    assert "yearly cut" in by_first["🏷️ **shop** · 2026-01-01-release"]


def test_announce_exit_1_when_the_post_fails(tmp_path):
    """T9: announce exits 1 when Discord refuses the post."""
    repo = make_repo(tmp_path, "shop")
    down = FakeChannel(fail_posts=True)
    w, outs = world(tmp_path, client=disc(down),
                    projects=lambda: [{"name": "shop", "path": str(repo)}])
    assert pf.main(["announce", "a deploy", "--kind", "deploy", "--project", "shop"], w) == 1
    assert down.sent == []


def test_announce_exit_2_on_empty_text(tmp_path):
    """T9: an empty announcement text exits 2 and posts nothing."""
    repo = make_repo(tmp_path, "shop")
    w, outs, fake = feed(tmp_path, repo)
    assert pf.main(["announce", ""], w) == 2
    assert fake.sent == []


def test_announce_filtered_by_skip(tmp_path):
    """T9: an announcement for a skip-matched project exits 0, filtered, nothing sent."""
    repo = make_repo(tmp_path, "shop")
    store = Store({pf.KEY_CHANNEL: CHANNEL, pf.KEY_SKIP: "shop"})
    w, outs, fake = feed(tmp_path, repo, get=store)
    assert pf.main(["announce", "a thing", "--project", "shop"], w) == 0
    assert fake.sent == [] and fake.requests == []
    assert any("filtered" in line for line in outs)


def test_announce_filtered_by_kinds(tmp_path):
    """T9: an announcement with the announce kind switched off exits 0, nothing sent."""
    repo = make_repo(tmp_path, "shop")
    store = Store({pf.KEY_CHANNEL: CHANNEL, pf.KEY_KINDS: "archive,tag"})
    w, outs, fake = feed(tmp_path, repo, get=store)
    assert pf.main(["announce", "a thing", "--project", "shop"], w) == 0
    assert fake.sent == [] and fake.requests == []


def test_status_shows_only_the_last_four_digits(tmp_path):
    """T10: status prints the channel's last four digits and never the whole id."""
    repo = make_repo(tmp_path, "shop")
    whole = "7" * 15 + "3334"                  # built here: no long digit run in the source
    store = Store({pf.KEY_CHANNEL: whole})
    w, outs = world(tmp_path, get=store,
                    projects=lambda: [{"name": "shop", "path": str(repo)}])
    assert pf.main(["status"], w) == 0
    joined = "\n".join(outs)
    assert "channel: set (…3334)" in joined
    assert whole not in joined


def test_preview_prints_newest_first(tmp_path):
    """T11: preview prints the newest milestone first — pins the reverse date sort."""
    repo = make_repo(tmp_path, "shop")
    old = (datetime.now() - timedelta(days=3)).strftime("%Y-%m-%dT%H:%M:%S")
    archive(repo, "2026-12-03-older-change", PROPOSAL, when=old)
    archive(repo, "2026-12-06-newer-change", PROPOSAL)
    tag(repo, "v1.0.0")
    w, outs = world(tmp_path, get=Store(),                   # no channel configured
                    projects=lambda: [{"name": "shop", "path": str(repo)}])
    assert pf.main(["preview", "--days", "7"], w) == 0
    joined = "\n".join(outs)
    # only pairs whose dates differ by more than the tag/archive second-tie:
    # newer archive before older archive, tag (created now) before the 3-day-old archive
    assert joined.index("✅ **shop** · newer-change") < joined.index("✅ **shop** · older-change")
    assert joined.index("🏷️ **shop** · v1.0.0") < joined.index("✅ **shop** · older-change")


def test_unit_texts(tmp_path, monkeypatch):
    """T12/F12: Type=oneshot, OnUnitActiveSec=300, a quoted absolute ExecStart ending
    in ` scan` (a path with a space stays one argument), and escaped Environment values."""
    texts = pf.unit_texts(pf.progress_command("scan"))
    service = texts[f"{pf.UNIT_NAME}.service"]
    timer = texts[f"{pf.UNIT_NAME}.timer"]
    assert "Type=oneshot" in service
    assert "OnBootSec=120" in timer and "OnUnitActiveSec=300" in timer
    exec_line = next(l for l in service.split("\n") if l.startswith("ExecStart="))
    assert exec_line.startswith("ExecStart=\"") and exec_line.endswith("\" scan")
    assert exec_line.count('"') == 2                        # the path is one argument
    monkeypatch.setattr(pf.shutil, "which", lambda name: "/opt/tools with space/set-progress")
    assert pf.progress_command("scan") == '"/opt/tools with space/set-progress" scan'
    monkeypatch.setattr(pf.shutil, "which", lambda name: "/opt/100%/bin/set-progress")
    assert pf.progress_command("scan").startswith('"/opt/100%%/bin/set-progress"')  # % doubled
    env_service = pf.unit_texts("x", {"SET_CONFIG_DIR": 'a"b%c'})[f"{pf.UNIT_NAME}.service"]
    assert 'Environment="SET_CONFIG_DIR=a\\"b%%c"' in env_service


def test_same_first_line_with_a_different_hash_is_posted(tmp_path):
    """T13/F9: the same change name archived again under another date has the same
    first line but a different hash → it IS posted (the first line alone must not
    swallow it)."""
    repo = make_repo(tmp_path, "shop")
    w, outs, fake = feed(tmp_path, repo)
    assert pf.main(["scan"], w) == 0
    archive(repo, "2026-12-06-fast-login", PROPOSAL)
    other = "aaaaaaaa"                                      # a real 8-char hash, not this commit's
    seeded = FakeChannel(history=[f"✅ **shop** · fast-login\n-# someone · {other}"])
    w2, _o, fake2 = feed(tmp_path, repo, fake=seeded, state=w.state_dir)
    assert pf.main(["scan"], w2) == 0
    assert [m.split("\n")[0] for m in fake2.sent] == ["✅ **shop** · fast-login"]


def test_an_identical_rollup_in_the_channel_is_skipped(tmp_path):
    """T13/F9: a roll-up is a duplicate only when a channel message equals it whole."""
    repo = make_repo(tmp_path, "shop")
    w, outs, fake = feed(tmp_path, repo)
    assert pf.main(["scan"], w) == 0
    for i in range(12):
        archive(repo, f"2026-12-06-change-{i:02d}", PROPOSAL)
    names = ", ".join(f"change-{i:02d}" for i in range(12))
    seeded = FakeChannel(history=[f"✅ **shop** · 12 changes archived\n{names}"])
    w2, _o, fake2 = feed(tmp_path, repo, fake=seeded, state=w.state_dir)
    assert pf.main(["scan"], w2) == 0
    assert fake2.sent == []
    state = pf.load_state(w2.state_dir)
    seen = state["projects"][pf.project_key(repo.resolve())]
    assert all(pf.milestone_key("archive", f"2026-12-06-change-{i:02d}") in seen
               for i in range(12))


def test_a_triple_backtick_proposal_cannot_swallow_the_author_line(tmp_path):
    """T14/F10: a proposal item that opens a code fence is neutralised — no triple
    backtick in the sent content, and the author line is still the last line."""
    repo = make_repo(tmp_path, "shop")
    w, outs, fake = feed(tmp_path, repo)
    assert pf.main(["scan"], w) == 0
    archive(repo, "2026-12-06-fency",
            "## What Changes\n\n- ```fix the login flow``` maybe\n- second item\n")
    assert pf.main(["scan"], w) == 0
    content = fake.sent[0]
    assert "```" not in content
    lines = content.split("\n")
    assert lines[-1] == f"-# ann · {sha8(repo)}"           # the author line is the last
    assert "`fix the login flow` maybe" in lines[1]


def test_an_item_starting_with_a_hash_is_escaped(tmp_path):
    """T14/F10: an item starting with `# ` gets a backslash in front, so Discord does
    not render it as a heading."""
    repo = make_repo(tmp_path, "shop")
    w, outs, fake = feed(tmp_path, repo)
    assert pf.main(["scan"], w) == 0
    archive(repo, "2026-12-06-hashy", "## What Changes\n\n- # heading-like item\n")
    assert pf.main(["scan"], w) == 0
    assert "\\# heading-like item" in fake.sent[0]
    assert "\n#" not in fake.sent[0]


def test_setup_rejects_a_non_numeric_channel(tmp_path, monkeypatch):
    """T15/F13: --channel abc (or missing) exits 2 before any side effect."""
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    token = cfg / "relay-discord.token"
    token.write_text("bot-token-value\n")
    os.chmod(token, 0o600)
    monkeypatch.setenv("SET_CONFIG_DIR", str(cfg))
    repo = make_repo(tmp_path, "shop")
    store = Store()
    w, outs = world(tmp_path, get=store, projects=lambda: [{"name": "shop", "path": str(repo)}],
                    client=disc(FakeChannel()), units=tmp_path / "units")
    assert pf.main(["setup", "--channel", "abc"], w) == 2
    assert pf.KEY_CHANNEL not in store
    assert not (tmp_path / "units").exists()
    assert pf.main(["setup"], w) == 2                      # missing and no --remove
    assert pf.KEY_CHANNEL not in store


def test_a_failing_timer_install_exits_one_without_a_traceback(tmp_path, monkeypatch):
    """T15/F13: a systemctl that raises exits 1 with one clean line, no traceback."""

    class Boom:
        def __call__(self, args, **kw):
            raise subprocess.CalledProcessError(1, args)

    cfg = tmp_path / "cfg"
    cfg.mkdir()
    token = cfg / "relay-discord.token"
    token.write_text("bot-token-value\n")
    os.chmod(token, 0o600)
    monkeypatch.setenv("SET_CONFIG_DIR", str(cfg))
    repo = make_repo(tmp_path, "shop")
    store = Store()
    w, outs = world(tmp_path, get=store, projects=lambda: [{"name": "shop", "path": str(repo)}],
                    client=disc(FakeChannel()), systemctl=Boom(), units=tmp_path / "units")
    assert pf.main(["setup", "--channel", CHANNEL], w) == 1  # returns, does not raise
    assert any("✗" in line and "timer" in line for line in outs)


def test_dry_run_on_a_fresh_sandbox_creates_nothing(tmp_path):
    """T16/F17: `scan --dry-run` creates no state directory, no lock file, nothing."""
    repo = make_repo(tmp_path, "shop")
    archive(repo, "2026-12-06-fast-login", PROPOSAL)
    w, outs, fake = feed(tmp_path, repo)
    assert pf.main(["scan", "--dry-run"], w) == 0
    assert not w.state_dir.exists()
    assert fake.requests == []


def test_a_subdirectory_of_a_repository_is_skipped(tmp_path):
    """T18/F14: a registered path below a repository root is skipped and counted,
    never read as a project of its own."""
    repo = make_repo(tmp_path, "shop")
    (repo / "sub").mkdir()
    archive(repo, "2026-12-06-fast-login", PROPOSAL)
    fake = FakeChannel()
    w, outs = world(tmp_path, projects=lambda: [{"name": "sub", "path": str(repo / "sub")}],
                    client=disc(fake))
    assert pf.main(["scan"], w) == 0
    assert fake.sent == []
    assert any("skipped 1" in line for line in outs)
    assert pf.load_state(w.state_dir)["projects"] == {}


def test_two_names_for_one_path_produce_one_message(tmp_path):
    """T18/F14: the same path under two registry names is read once — the first name
    wins, so one milestone means one message."""
    repo = make_repo(tmp_path, "shop")
    projects = lambda: [{"name": "shop", "path": str(repo)},
                        {"name": "shop-again", "path": str(repo)}]  # noqa: E731
    fake = FakeChannel()
    w, outs = world(tmp_path, projects=projects, client=disc(fake))
    assert pf.main(["scan"], w) == 0
    archive(repo, "2026-12-06-fast-login", PROPOSAL)
    assert pf.main(["scan"], w) == 0
    assert [m.split("\n")[0] for m in fake.sent] == ["✅ **shop** · fast-login"]


def test_a_non_ascii_archive_name_survives_the_scan(tmp_path):
    """F6: an archive directory named with a non-ASCII letter is found, its message
    shows the real name, and its author and hash are read (core.quotepath=off)."""
    repo = make_repo(tmp_path, "shop")
    w, outs, fake = feed(tmp_path, repo)
    assert pf.main(["scan"], w) == 0
    archive(repo, "2026-12-06-gyors-belépés", PROPOSAL)
    assert pf.main(["scan"], w) == 0
    assert [m.split("\n")[0] for m in fake.sent] == ["✅ **shop** · gyors-belépés"]
    assert fake.sent[0].split("\n")[-1] == f"-# ann · {sha8(repo)}"


@pytest.mark.parametrize("failing", ["symbolic-ref", "rev-parse-verify"])
def test_a_resolution_failure_never_falls_through_to_HEAD(tmp_path, failing):
    """F5: when git itself fails while the ref is being resolved (not "absent"), the
    project is skipped — HEAD is never silently read instead. Only the one resolution
    call fails (the project passes `--show-toplevel`), and HEAD sits on a feature branch
    holding an extra archive, so a fall-through to HEAD would post it."""
    repo = make_repo(tmp_path, "shop")
    w, outs, fake = feed(tmp_path, repo)
    assert pf.main(["scan"], w) == 0
    g(repo, "checkout", "-b", "feature")
    archive(repo, "2026-12-06-on-feature", PROPOSAL)

    def unavailable(args, cwd):
        if failing == "symbolic-ref" and args[0] == "symbolic-ref":
            return pf.GIT_UNAVAILABLE, ""                  # git failed, not "ref absent"
        if failing == "rev-parse-verify" and args[0] == "rev-parse" and "--verify" in args:
            return pf.GIT_UNAVAILABLE, ""
        return pf._run_git(args, cwd)

    w.git = unavailable
    outs.clear()
    assert pf.main(["scan"], w) == 0
    assert fake.sent == []
    assert any("skipped 1" in line for line in outs)


def test_rollup_over_below_one_falls_back_to_five(tmp_path):
    """F16: progress_feed.rollup_over of 0 or garbage falls back to the default 5,
    so a 5-archive burst stays five messages."""
    assert pf.rollup_over(Store({pf.KEY_ROLLUP: "0"})) == 5
    assert pf.rollup_over(Store({pf.KEY_ROLLUP: "-3"})) == 5
    assert pf.rollup_over(Store({pf.KEY_ROLLUP: "six"})) == 5
    assert pf.rollup_over(Store({})) == 5
    assert pf.rollup_over(Store({pf.KEY_ROLLUP: "7"})) == 7
    repo = make_repo(tmp_path, "shop")
    w, outs, fake = feed(tmp_path, repo, get=Store({pf.KEY_CHANNEL: CHANNEL, pf.KEY_ROLLUP: "0"}))
    assert pf.main(["scan"], w) == 0
    for i in range(5):
        archive(repo, f"2026-12-06-change-{i:02d}", PROPOSAL)
    assert pf.main(["scan"], w) == 0
    assert len(fake.sent) == 5                             # five messages, not a roll-up


def test_the_state_directory_is_chmodded_when_it_already_exists(tmp_path):
    """F18: a pre-existing state directory is chmod-ed to 0700 by a scan."""
    repo = make_repo(tmp_path, "shop")
    w, outs, fake = feed(tmp_path, repo)
    w.state_dir.mkdir(parents=True, mode=0o755)
    os.chmod(w.state_dir, 0o755)
    assert pf.main(["scan"], w) == 0
    assert w.state_dir.stat().st_mode & 0o777 == 0o700


def test_status_does_not_crash_on_a_hand_edited_state(tmp_path):
    """F18: status prints `unknown` for hand-edited last-scan values instead of raising."""
    repo = make_repo(tmp_path, "shop")
    w, outs, fake = feed(tmp_path, repo)
    assert pf.main(["scan"], w) == 0
    state = json.loads((w.state_dir / "state.json").read_text(encoding="utf-8"))
    state["last_scan"] = {"time": "not a number", "found": "many", "posted": None,
                          "failed": [], "skipped": {}, "baselined": "1"}
    (w.state_dir / "state.json").write_text(json.dumps(state), encoding="utf-8")
    assert pf.main(["status"], w) == 0
    joined = "\n".join(outs)
    assert "unknown" in joined


def test_the_lock_is_held_while_a_message_is_posted(tmp_path):
    """The lock covers the whole scan, not only the state read: at the moment a message
    is posted, a second process cannot take it. Pins `with lock as mine:` around
    `_scan_body` — released early, two scans both post the same milestone."""
    repo = make_repo(tmp_path, "shop")
    seen_free = []

    class Probing(FakeChannel):
        def __call__(self, req, timeout):
            if req.get_method() == "POST":
                fd = os.open(tmp_path / "feed-state" / "lock", os.O_CREAT | os.O_RDWR, 0o600)
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    seen_free.append(True)             # the scan did NOT hold the lock
                    fcntl.flock(fd, fcntl.LOCK_UN)
                except OSError:
                    seen_free.append(False)
                finally:
                    os.close(fd)
            return super().__call__(req, timeout)

    w, outs, fake = feed(tmp_path, repo, fake=Probing())
    assert pf.main(["scan"], w) == 0
    archive(repo, "2026-12-06-fast-login", PROPOSAL)
    assert pf.main(["scan"], w) == 0
    assert len(fake.sent) == 1
    assert seen_free == [False]


def test_an_announcement_with_the_same_first_line_does_not_swallow_a_milestone(tmp_path):
    """A channel message with the milestone's first line but NO hash on its last line (an
    announcement) is not a duplicate of a milestone whose hash is known."""
    repo = make_repo(tmp_path, "shop")
    fake = FakeChannel(history=["✅ **shop** · fast-login\n-# ann"])
    w, outs, fake = feed(tmp_path, repo, fake=fake)
    assert pf.main(["scan"], w) == 0
    archive(repo, "2026-12-06-fast-login", PROPOSAL)
    assert pf.main(["scan"], w) == 0
    assert len(fake.sent) == 1


# --------------------------------------------------------------------------- #
# the second review: fail direction, persistence, escaping, preview, setup
# --------------------------------------------------------------------------- #

class StubClient:
    """A Discord client double: history reads fine, the n-th send raises `exc`."""

    def __init__(self, fail_on=None, exc=RuntimeError("boom"), history_exc=None):
        self.fail_on, self.exc, self.history_exc = fail_on, exc, history_exc
        self.sent = []

    def call(self, method, path, body=None):
        if self.history_exc:
            raise self.history_exc
        return []

    def send(self, channel, content, reply_to=None):
        if self.fail_on is not None and len(self.sent) + 1 == self.fail_on:
            raise self.exc
        self.sent.append(content)
        return {"id": str(len(self.sent))}

    def channel(self, channel_id):
        raise self.exc


def test_baseline_keys_are_on_disk_before_the_first_post(tmp_path, monkeypatch):
    """F2: a scan that crashes before its first Discord call still leaves the first-sight
    baseline of project A on disk (project B has a new archive and is a candidate)."""
    repo_a, repo_b = make_repo(tmp_path, "a"), make_repo(tmp_path, "b")
    archive(repo_a, "2026-11-01-already-there", PROPOSAL)
    only_b = lambda: [{"name": "b", "path": str(repo_b)}]  # noqa: E731
    both = lambda: [{"name": "a", "path": str(repo_a)}, {"name": "b", "path": str(repo_b)}]  # noqa: E731
    w, outs = world(tmp_path, projects=only_b, client=disc(FakeChannel()))
    assert pf.main(["scan"], w) == 0                       # B baselined
    archive(repo_b, "2026-12-06-new-in-b", PROPOSAL)
    w.projects, w.client = both, None

    def crash():
        raise RuntimeError("no client")

    monkeypatch.setattr(pf, "read_token", crash)
    with pytest.raises(RuntimeError):
        pf.main(["scan"], w)                               # dies before any Discord call
    state = pf.load_state(w.state_dir)
    assert pf.milestone_key("archive", "2026-11-01-already-there") in \
        state["projects"][pf.project_key(repo_a.resolve())]


def test_a_send_that_raises_anything_exits_one_and_keeps_earlier_posts(tmp_path, caplog):
    """F3: a RuntimeError out of send is handled like a DiscordError — exit 1, no
    traceback in the log, the accepted post seen, the rest unseen."""
    repo = make_repo(tmp_path, "shop")
    client = StubClient(fail_on=2)
    w, outs = world(tmp_path, projects=lambda: [{"name": "shop", "path": str(repo)}], client=client)
    assert pf.main(["scan"], w) == 0
    for i in range(3):
        archive(repo, f"2026-12-06-change-{i:02d}", PROPOSAL)
    with caplog.at_level(logging.DEBUG, logger="set_orch.fleet.progress_feed"):
        assert pf.main(["scan"], w) == 1
    assert len(client.sent) == 1
    assert not any(r.exc_info for r in caplog.records)
    assert "boom" not in caplog.text and "RuntimeError" in caplog.text
    seen = pf.load_state(w.state_dir)["projects"][pf.project_key(repo.resolve())]
    assert pf.milestone_key("archive", "2026-12-06-change-00") in seen
    assert pf.milestone_key("archive", "2026-12-06-change-01") not in seen


def test_an_unreadable_history_of_any_kind_posts_without_the_check(tmp_path):
    """F3: a history read that raises a non-Discord error still posts."""
    repo = make_repo(tmp_path, "shop")
    client = StubClient(history_exc=ValueError("bad json"))
    w, outs = world(tmp_path, projects=lambda: [{"name": "shop", "path": str(repo)}], client=client)
    assert pf.main(["scan"], w) == 0
    archive(repo, "2026-12-06-fast-login", PROPOSAL)
    assert pf.main(["scan"], w) == 0
    assert len(client.sent) == 1


def test_announce_and_setup_survive_a_client_that_raises(tmp_path, monkeypatch):
    """F3: announce and the setup channel check exit 1 with one clean line, no traceback."""
    repo = make_repo(tmp_path, "shop")
    client = StubClient(fail_on=1)
    w, outs = world(tmp_path, projects=lambda: [{"name": "shop", "path": str(repo)}], client=client)
    assert pf.main(["announce", "a deploy", "--kind", "deploy", "--project", "shop"], w) == 1
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    (cfg / "relay-discord.token").write_text("bot-token-value\n")
    os.chmod(cfg / "relay-discord.token", 0o600)
    monkeypatch.setenv("SET_CONFIG_DIR", str(cfg))
    outs.clear()
    assert pf.main(["setup", "--channel", CHANNEL], w) == 1
    assert len(outs) == 1 and outs[0].startswith("✗")


@pytest.mark.parametrize("content", ['{"projects":{"k":[[1]]}}', b"\xff\xfe", '{"projects":{"k":"x"}}',
                                     "[" * 100000])
def test_a_malformed_state_file_is_one_warning_and_a_baseline(tmp_path, caplog, content):
    """F4: undecodable, wrongly shaped (a project value that is not a list of strings)
    or absurdly nested → one warning, no crash, treated as no state."""
    repo = make_repo(tmp_path, "shop")
    w, outs, fake = feed(tmp_path, repo)
    assert pf.main(["scan"], w) == 0
    archive(repo, "2026-12-06-fast-login", PROPOSAL)
    sf = w.state_dir / "state.json"
    sf.write_bytes(content if isinstance(content, bytes) else content.encode())
    with caplog.at_level(logging.WARNING, logger="set_orch.fleet.progress_feed"):
        assert pf.main(["scan"], w) == 0
    assert fake.sent == []
    assert len([r for r in caplog.records if r.levelno == logging.WARNING]) == 1
    assert pf.main(["status"], w) == 0


def test_status_survives_a_huge_last_scan_time(tmp_path):
    """F4: a last_scan time that cannot be formatted prints unknown, not a traceback."""
    repo = make_repo(tmp_path, "shop")
    w, outs, fake = feed(tmp_path, repo)
    assert pf.main(["scan"], w) == 0
    sf = w.state_dir / "state.json"
    sf.write_text('{"projects": {}, "last_scan": {"time": 1e999, "skipped": 4}}')
    outs.clear()
    assert pf.main(["status"], w) == 0
    joined = "\n".join(outs)
    assert "last scan: unknown" in joined
    assert "· 4 filtered or skipped" in joined             # the last scan's skipped count is in


def test_a_detail_that_cannot_run_defers_the_milestone(tmp_path):
    """F1: git unavailable for `log` → the new archive is NOT posted, NOT seen, counted
    deferred; with git healthy the next scan posts it with author and hash."""
    repo = make_repo(tmp_path, "shop")
    w, outs, fake = feed(tmp_path, repo)
    assert pf.main(["scan"], w) == 0
    archive(repo, "2026-12-06-fast-login", PROPOSAL)
    healthy = w.git

    def no_log(args, cwd):
        return (pf.GIT_UNAVAILABLE, "") if args[0] == "log" else healthy(args, cwd)

    w.git = no_log
    outs.clear()
    assert pf.main(["scan"], w) == 0
    assert fake.sent == []
    assert any("deferred 1" in line for line in outs)
    assert pf.load_state(w.state_dir)["last_scan"]["deferred"] == 1
    seen = pf.load_state(w.state_dir)["projects"][pf.project_key(repo.resolve())]
    assert pf.milestone_key("archive", "2026-12-06-fast-login") not in seen
    w.git = healthy
    assert pf.main(["scan"], w) == 0
    assert fake.sent == [f"✅ **shop** · fast-login\nLogin takes one step.\n-# ann · {sha8(repo)}"]


def test_a_tag_shown_as_is_and_only_a_line_start_is_escaped(tmp_path):
    """F6: a tag `1.2.0` is `1.2.0` on the first line and in a roll-up; a proposal line
    starting `1. First` is sent as `1\\. First`."""
    repo = make_repo(tmp_path, "shop")
    w, outs, fake = feed(tmp_path, repo)
    assert pf.main(["scan"], w) == 0
    tag(repo, "1.2.0")
    archive(repo, "2026-12-06-numbered", "## What Changes\n\n- 1. First step\n")
    assert pf.main(["scan"], w) == 0
    by_first = {m.split("\n")[0]: m for m in fake.sent}
    assert "🏷️ **shop** · 1.2.0" in by_first
    assert by_first["✅ **shop** · numbered"].split("\n")[1] == "1\\. First step"
    for i in range(6):
        tag(repo, f"1.3.{i}")
    assert pf.main(["scan"], w) == 0
    assert fake.sent[-1] == "🏷️ **shop** · 6 tags\n" + ", ".join(f"1.3.{i}" for i in range(6))
    assert pf.neutralise("a](b) ```x```") == "a]\\(b) `x`"
    assert pf.neutralise_line_start("- x") == "\\- x" and pf.neutralise_line_start("+ x") == "\\+ x"
    assert pf.neutralise_line_start("> q") == "\\> q" and pf.neutralise_line_start("2026 x") == "2026 x"


def test_a_mistyped_kinds_value_falls_back_to_the_default(tmp_path, caplog):
    """F5: `archives` (a typo) is ignored with one warning; the default kinds apply, so
    the new archive IS posted rather than recorded as seen without a post."""
    repo = make_repo(tmp_path, "shop")
    store = Store({pf.KEY_CHANNEL: CHANNEL, pf.KEY_KINDS: "archives"})
    w, outs, fake = feed(tmp_path, repo, get=store)
    assert pf.main(["scan"], w) == 0
    archive(repo, "2026-12-06-fast-login", PROPOSAL)
    with caplog.at_level(logging.WARNING, logger="set_orch.fleet.progress_feed"):
        assert pf.main(["scan"], w) == 0
    assert [m.splitlines()[0] for m in fake.sent] == ["✅ **shop** · fast-login"]
    assert any("unknown kind" in r.getMessage() for r in caplog.records)
    assert "archives" not in caplog.text


def test_a_dry_run_while_another_process_holds_the_lock_still_prints(tmp_path):
    """A dry run takes no lock: it prints and exits 0 although a scan holds it."""
    repo = make_repo(tmp_path, "shop")
    w, outs, fake = feed(tmp_path, repo)
    assert pf.main(["scan"], w) == 0
    archive(repo, "2026-12-06-fast-login", PROPOSAL)
    fd = os.open(w.state_dir / "lock", os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        outs.clear()
        assert pf.main(["scan", "--dry-run"], w) == 0
    finally:
        os.close(fd)
    assert any("✅ **shop** · fast-login" in line for line in outs)


def test_a_tag_named_like_the_default_branch_does_not_hide_its_archives(tmp_path):
    """F7: a tag `main` on an older commit must not win git's name lookup — the branch
    is read as `refs/heads/main`."""
    repo = make_repo(tmp_path, "shop")
    g(repo, "tag", "main")                                 # points at the first commit
    w, outs, fake = feed(tmp_path, repo)
    assert pf.main(["scan"], w) == 0
    archive(repo, "2026-12-06-fast-login", PROPOSAL)
    assert pf.main(["scan"], w) == 0
    assert [m.splitlines()[0] for m in fake.sent] == ["✅ **shop** · fast-login"]
    assert pf.resolve_ref(pf._run_git, repo) == "refs/heads/main"


def _cfg_with_token(tmp_path, monkeypatch):
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    token = cfg / "relay-discord.token"
    token.write_text("bot-token-value\n")
    os.chmod(token, 0o600)
    monkeypatch.setenv("SET_CONFIG_DIR", str(cfg))


def test_setup_after_remove_baselines_a_project_the_state_already_knows(tmp_path, monkeypatch):
    """F12: setup → remove → archive → setup → scan posts nothing for the archive made
    while the feed was off (the known project's names are all marked seen)."""
    _cfg_with_token(tmp_path, monkeypatch)
    repo = make_repo(tmp_path, "shop")
    w, outs, fake = feed(tmp_path, repo, get=Store())
    w.systemctl, w.units = Sysctl(), tmp_path / "units"
    assert pf.main(["setup", "--channel", CHANNEL], w) == 0
    assert pf.main(["setup", "--remove"], w) == 0
    archive(repo, "2026-12-06-while-off", PROPOSAL)
    tag(repo, "v7.7.7")
    assert pf.main(["setup", "--channel", CHANNEL], w) == 0
    assert pf.main(["scan"], w) == 0
    assert fake.sent == []


def test_setup_stops_when_the_state_directory_cannot_be_created(tmp_path, monkeypatch):
    """F12: no state directory → exit 1, one clean line, no channel stored, no timer."""
    _cfg_with_token(tmp_path, monkeypatch)
    blocker = tmp_path / "afile"
    blocker.write_text("x")
    repo = make_repo(tmp_path, "shop")
    store = Store()
    sysctl = Sysctl()
    w, outs, fake = feed(tmp_path, repo, get=store, state=blocker / "state")
    w.systemctl, w.units = sysctl, tmp_path / "units"
    assert pf.main(["setup", "--channel", CHANNEL], w) == 1
    assert pf.KEY_CHANNEL not in store
    assert not (tmp_path / "units").exists() and sysctl.calls == []
    assert [l for l in outs if l.startswith("✗")]


def test_preview_skips_a_subdirectory_and_an_old_archive_that_gained_a_file(tmp_path):
    """F8: a registered subdirectory is not previewed; an archive added 30 days ago that
    gained a file yesterday is NOT inside `--days 3` (its oldest add decides)."""
    repo = make_repo(tmp_path, "shop")
    (repo / "sub").mkdir()
    old = (datetime.now() - timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%S")
    yesterday = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%S")
    archive(repo, "2026-11-06-old-change", PROPOSAL, when=old)
    (repo / "openspec/changes/archive/2026-11-06-old-change/extra.md").write_text("late\n")
    g(repo, "add", "-A")
    g(repo, "commit", "-m", "late file", when=yesterday)
    archive(repo, "2026-12-06-fresh-change", PROPOSAL)
    w, outs = world(tmp_path, get=Store(), projects=lambda: [
        {"name": "sub", "path": str(repo / "sub")}])
    assert pf.main(["preview", "--days", "3"], w) == 0
    assert not any("fresh-change" in l for l in outs)       # a subdirectory is skipped
    w.projects = lambda: [{"name": "shop", "path": str(repo)}]
    outs.clear()
    assert pf.main(["preview", "--days", "3"], w) == 0
    printed = "\n".join(outs)
    assert "fresh-change" in printed and "old-change" not in printed


def test_run_git_ignores_an_inherited_git_dir(tmp_path, monkeypatch):
    """F10: GIT_DIR / GIT_WORK_TREE inherited from a hook point at the wrong repository;
    the runner removes them."""
    repo = make_repo(tmp_path, "shop")
    monkeypatch.setenv("GIT_DIR", str(tmp_path / "bogus"))
    monkeypatch.setenv("GIT_WORK_TREE", str(tmp_path / "bogus"))
    code, out = pf._run_git(["rev-parse", "--show-toplevel"], repo)
    assert code == 0 and Path(out.strip()).resolve() == repo.resolve()


def test_a_lone_carriage_return_is_not_turned_into_a_newline(tmp_path):
    """F10: output is decoded from bytes — a lone CR in a commit subject stays a CR."""
    repo = make_repo(tmp_path, "shop")
    (repo / "f.txt").write_text("1\n")
    g(repo, "add", "-A")
    g(repo, "commit", "-m", "a\rb")
    code, out = pf._run_git(["log", "-1", "--format=%s"], repo)
    assert code == 0 and "\r" in out


def test_a_hash_alone_on_the_last_line_is_found_by_the_duplicate_check():
    """F9: `-# <hash>` (author unknown) and `· <hash>` both parse; 8 hex or more."""
    parsed = pf._parse_history(["x\n-# abcdef1234", "y\n-# ann · 0123456789abcdef", "z\n-# abc"])
    assert [h for _f, h in parsed] == ["abcdef12", "01234567", None]
    assert pf.milestone_message("shop", pf.Milestone("tag", "v1", sha="abcdef12")) \
        == "🏷️ **shop** · v1\n-# abcdef12"


def test_the_unit_text_escapes_quotes_and_backslashes_and_carries_xdg_state_home(monkeypatch):
    """F11: a `"` or `\\` in the ExecStart path is escaped; XDG_STATE_HOME is carried."""
    monkeypatch.setattr(pf.shutil, "which", lambda name: '/opt/we"ird\\dir/set-progress')
    assert pf.progress_command("scan") == '"/opt/we\\"ird\\\\dir/set-progress" scan'
    service = pf.unit_texts("x", {"XDG_STATE_HOME": '/x/"y'})[f"{pf.UNIT_NAME}.service"]
    assert 'Environment="XDG_STATE_HOME=/x/\\"y"' in service


def test_a_registry_that_raises_is_one_warning_zero_projects_and_exit_one(tmp_path, caplog):
    """F13: a loader that raises → one warning, nothing watched, scan exits 1, status
    and preview do not crash."""
    def boom():
        raise OSError("registry gone")

    w, outs = world(tmp_path, projects=boom, client=disc(FakeChannel()))
    with caplog.at_level(logging.WARNING, logger="set_orch.fleet.progress_feed"):
        assert pf.main(["scan"], w) == 1
    assert len([r for r in caplog.records if r.levelno == logging.WARNING]) == 1
    assert pf.main(["status"], w) == 0 and pf.main(["preview"], w) == 0


def test_announce_with_a_deleted_cwd_asks_for_a_project(tmp_path, monkeypatch):
    """F13: no usable cwd and no --project → exit 2, one line, no traceback."""
    gone = tmp_path / "gone"
    gone.mkdir()
    monkeypatch.chdir(gone)
    gone.rmdir()
    w, outs = world(tmp_path, client=disc(FakeChannel()))
    assert pf.main(["announce", "a deploy"], w) == 2
    assert len(outs) == 1 and "--project" in outs[0]


def test_a_proposal_line_that_starts_bold_is_not_escaped():
    """Measured on the first real post: a proposal item starting `**A new tool**` was sent
    as a backslash plus the stars, which shows a stray star and breaks the bold. Only a
    block marker followed by a space is escaped."""
    assert pf.neutralise_line_start("**A new tool** that posts") == "**A new tool** that posts"
    assert pf.neutralise_line_start("-flag is refused") == "-flag is refused"
    assert pf.neutralise_line_start("#123 is fixed") == "#123 is fixed"
    assert pf.neutralise_line_start("* a list item") == "\\* a list item"
    assert pf.neutralise_line_start("- a list item") == "\\- a list item"
    assert pf.neutralise_line_start("# heading") == "\\# heading"
    assert pf.neutralise_line_start("-# small") == "\\-# small"
    assert pf.neutralise_line_start("> quote") == "\\> quote"
    assert pf.neutralise_line_start("1.2.0 is out") == "1.2.0 is out"
    assert pf.neutralise_line_start("1. First") == "1\\. First"
