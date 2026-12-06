"""`set-threads` end to end: real temporary git repositories, a fake session store,
fake fleet stores, a recorded systemctl — never the real state directory.

These hold the command-level acceptance criteria (AC-9, AC-11 … AC-16, AC-20): the
two-scan identity, the scan's writing nothing into a project, the lock, list, status,
drop, later, the timer, the threads.* settings and the logging rule.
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

from set_orch.fleet.close_record import CloseStoreUnreadable
from set_orch.fleet.engagement import EngagementStoreUnreadable
from set_orch.fleet.mandate import MandateStoreUnreadable
from set_orch.threads import cli as tcli
from set_orch.threads import ledger as th

NOW = time.time()


@pytest.fixture(autouse=True)
def _isolated_git(monkeypatch):
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")


class Store(dict):
    def __call__(self, key, project=None, default=None):
        return dict.get(self, key, default)


class FakeCloseStore:
    def __init__(self, closes=None, dismissed=None):
        self._closes = closes or {}
        self._dismissed = dismissed or {}

    def closes(self):
        return dict(self._closes)

    def dismissed(self):
        return dict(self._dismissed)


class FakeEngagementStore:
    def __init__(self, records=None):
        self._records = records or {}

    def all(self):
        return dict(self._records)


class FakeMandateStore:
    def __init__(self, records=None):
        self._records = records or {}

    def all(self):
        return dict(self._records)


class Sysctl:
    def __init__(self, active=True):
        self.calls = []
        self.active = active

    def __call__(self, args, **kw):
        self.calls.append(list(args))
        if "is-active" in args:
            return SimpleNamespace(returncode=0, stdout=("active\n" if self.active else "inactive\n"))
        return SimpleNamespace(returncode=0, stdout="")


def g(repo: Path, *args, when=None, check=True) -> str:
    env = dict(os.environ, GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1")
    if when:
        env["GIT_AUTHOR_DATE"] = when
        env["GIT_COMMITTER_DATE"] = when
    proc = subprocess.run(
        ["git", "-c", "user.name=ann", "-c", "user.email=ann@example.invalid",
         "-c", "commit.gpgsign=false", *args],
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


def add_stale_change(repo: Path, name: str, ticked: int = 1, open_count: int = 1,
                     days_ago: float = 20.5) -> None:
    """20.5 days, not 20: the half-day of slack keeps `int(age) == 20` stable against
    the seconds between the module's NOW and this test's git commit."""
    change = repo / "openspec" / "changes" / name
    change.mkdir(parents=True)
    tasks = "".join("- [x] done\n" for _ in range(ticked)) + \
            "".join("- [ ] todo\n" for _ in range(open_count))
    (change / "tasks.md").write_text(tasks, encoding="utf-8")
    when = (datetime.now() - timedelta(days=days_ago)).strftime("%Y-%m-%dT%H:%M:%S")
    g(repo, "add", "-A")
    g(repo, "commit", "-m", f"change {name}", when=when)


def world(tmp_path: Path, *, repo: Path = None, name: str = "acme-app", get=None,
          projects=None, sessions=None, close=None, engagements=None, mandates=None,
          state: Path = None) -> tuple:
    outs: list = []
    clock = [NOW]
    sessions_root = sessions if sessions is not None else tmp_path / "sessions"
    sessions_root.mkdir(parents=True, exist_ok=True)   # a real store root exists
    w = tcli.World(
        get=get if get is not None else Store(),
        projects=projects or (lambda: [{"name": name, "path": str(repo)}]),
        git=tcli._run_git,
        now=lambda: clock[0],
        close_store=lambda: close if close is not None else FakeCloseStore(),
        engagement_store=lambda: engagements if engagements is not None else FakeEngagementStore(),
        mandate_store=lambda: mandates if mandates is not None else FakeMandateStore(),
        sessions_root=sessions_root,
        state_dir=state if state is not None else tmp_path / "threads-state",
        units=tmp_path / "units",
        systemctl=Sysctl(),
        out=outs.append)
    return w, outs, clock


def threads_of(w) -> dict:
    directory = w.state_dir
    out = {}
    for file in sorted(directory.glob("*.json")):
        if file.name == "transcript-facts.json":
            continue
        out.update(th.load_ledger_file(file)["threads"])
    return out


def one_thread(w) -> tuple:
    threads = threads_of(w)
    assert len(threads) == 1, threads
    return next(iter(threads.items()))


# --------------------------------------------------------------------------- #
# scan
# --------------------------------------------------------------------------- #

def test_ac9_two_scans_one_thread_first_seen_kept(tmp_path):
    repo = make_repo(tmp_path, "acme-app")
    add_stale_change(repo, "fast-login")
    w, outs, clock = world(tmp_path, repo=repo)
    assert tcli.main(["scan"], w) == 0
    tid, rec = one_thread(w)
    first = rec["first_seen"]
    assert rec["title"] == "fast-login: 1 of 2 tasks, no commit for 20 days"
    clock[0] += 86400
    assert tcli.main(["scan"], w) == 0
    threads = threads_of(w)
    assert len(threads) == 1 and tid in threads
    assert threads[tid]["first_seen"] == first
    assert threads[tid]["last_seen"] == clock[0]
    assert threads[tid]["title"] == "fast-login: 1 of 2 tasks, no commit for 21 days"


def test_ac13_a_scan_writes_nothing_into_the_project_and_logs_no_title(tmp_path, caplog):
    repo = make_repo(tmp_path, "acme-app")
    add_stale_change(repo, "fast-login")
    before = g(repo, "status", "--porcelain")
    w, outs, _ = world(tmp_path, repo=repo)
    with caplog.at_level(logging.DEBUG, logger="set_orch.threads"):
        assert tcli.main(["scan"], w) == 0
    assert g(repo, "status", "--porcelain") == before == ""
    summary = "\n".join(outs)
    assert "fast-login" not in summary and "fast-login" not in caplog.text
    assert "change: found 1" in summary                     # counts, sources, states, ids only
    assert any("threads: scan projects=1" in r.getMessage() for r in caplog.records)


def test_the_logging_rule_holds_for_every_source_and_the_summary(tmp_path, caplog):
    """A distinctive change name, handoff slug and close id appear in the LEDGER and
    in `list` (the owner's own screen) — never in a log record or the scan summary."""
    repo = make_repo(tmp_path, "acme-app")
    add_stale_change(repo, "zebra-moon-unicorn-fix")
    handoff_dir = repo / ".set" / "handoff"
    handoff_dir.mkdir(parents=True)
    handoff_file = handoff_dir / "1206-9c3d--zebra-moon-unicorn.md"
    handoff_file.write_text("# HANDOFF: zebra — 2026-12-06   ·   ID: 1206-9c3d\n")
    stamp = NOW - 5 * 86400
    os.utime(handoff_file, (stamp, stamp))
    # the session that wrote the handoff is known — without it the file is not judged
    from set_orch.threads import transcripts as _tr
    writer_dir = tmp_path / "sessions" / _tr.session_slug(repo.resolve())
    writer_dir.mkdir(parents=True)
    (writer_dir / "writer.jsonl").write_text(json.dumps({
        "type": "assistant", "timestamp": "2026-12-01T10:00:00Z",
        "message": {"content": [{"type": "tool_use", "id": "t1", "name": "Write", "input": {
            "file_path": str(handoff_file), "content": "x"}}]}}) + "\n")
    close = {"c-zebra1": {"project": "acme-app", "at": NOW - 3600, "reason": "stopped",
                          "open_work": {"value": {"change": "zebra-moon-unicorn-fix",
                                                  "unticked": 2, "ticked": 0}}}}
    w, outs, _ = world(tmp_path, repo=repo, close=FakeCloseStore(closes=close))
    with caplog.at_level(logging.DEBUG, logger="set_orch.threads"):
        assert tcli.main(["scan"], w) == 0
    joined_out = "\n".join(outs)
    for secret in ("zebra", "fast-login"):
        assert secret not in joined_out
        assert secret not in caplog.text
    assert len(threads_of(w)) == 3                           # they ARE in the ledger…
    tcli.main(["list"], w)                                   # …and on the owner's screen
    assert "zebra-moon-unicorn-fix" in "\n".join(outs)


def test_ac14_a_second_scan_while_the_lock_is_held_writes_nothing(tmp_path):
    repo = make_repo(tmp_path, "acme-app")
    add_stale_change(repo, "fast-login")
    w, outs, _ = world(tmp_path, repo=repo)
    assert tcli.main(["scan"], w) == 0
    ledger_files = sorted(p for p in w.state_dir.glob("*.json"))
    blobs = [p.read_text() for p in ledger_files]
    fd = os.open(w.state_dir / "lock", os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        outs.clear()
        assert tcli.main(["scan"], w) == 0
        assert any("scan already running" in line for line in outs)
        assert [p.read_text() for p in ledger_files] == blobs
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)
    assert tcli.main(["scan"], w) == 0                        # free again: it scans


def test_threads_skip_and_archived_projects_are_not_read(tmp_path):
    repo = make_repo(tmp_path, "scratch-lab")
    add_stale_change(repo, "fast-login")
    w, outs, _ = world(tmp_path, repo=repo, name="scratch-lab",
                       get=Store({"threads.skip": "scratch-*"}))
    assert tcli.main(["scan"], w) == 0
    assert threads_of(w) == {}
    assert "1 skipped" in "\n".join(outs)
    w2, outs2, _ = world(tmp_path, repo=repo,
                         projects=lambda: [{"name": "acme-app", "path": str(repo),
                                            "archived": True}])
    assert tcli.main(["scan"], w2) == 0
    assert threads_of(w2) == {}


def test_threads_sources_switches_the_rest_off(tmp_path):
    repo = make_repo(tmp_path, "acme-app")
    add_stale_change(repo, "fast-login")
    w, outs, _ = world(tmp_path, repo=repo, get=Store({"threads.sources": "change"}))
    assert tcli.main(["scan"], w) == 0
    (tid, rec) = one_thread(w)
    assert rec["source"] == "change"
    status_outs: list = []
    w.out = status_outs.append
    assert tcli.main(["status"], w) == 0
    joined = "\n".join(status_outs)
    assert "handoff: 0 open · off" in joined
    assert "session: 0 open · off" in joined


def test_one_path_under_two_names_is_read_once(tmp_path):
    repo = make_repo(tmp_path, "acme-app")
    add_stale_change(repo, "fast-login")
    projects = lambda: [{"name": "acme-app", "path": str(repo)},
                        {"name": "acme-again", "path": str(repo)}]  # noqa: E731
    w, outs, _ = world(tmp_path, repo=repo, projects=projects)
    assert tcli.main(["scan"], w) == 0
    threads = threads_of(w)
    assert len(threads) == 1
    (rec,) = threads.values()
    assert rec["project"] == "acme-app"                       # the first name wins


def test_a_missing_project_path_reports_its_sources_unreadable(tmp_path):
    w, outs, _ = world(tmp_path, repo=tmp_path / "gone")
    assert tcli.main(["scan"], w) == 0
    ledgers = [p for p in w.state_dir.glob("*.json") if p.name != "transcript-facts.json"]
    assert len(ledgers) == 1
    data = json.loads(ledgers[0].read_text())
    assert data["sources"]["change"]["state"] == "unreadable:missing"
    assert data["sources"]["handoff"]["state"] == "unreadable:missing"
    assert data["sources"]["session"]["state"] == "unreadable:missing"
    assert data["sources"]["close"]["state"] == "read"
    assert data["sources"]["request"]["state"] == "read"


def test_an_unreadable_close_store_does_not_fail_the_scan(tmp_path):
    repo = make_repo(tmp_path, "acme-app")
    add_stale_change(repo, "fast-login")

    class Broken:
        def closes(self):
            raise CloseStoreUnreadable("nope")

        def dismissed(self):
            raise CloseStoreUnreadable("nope")

    w, outs, _ = world(tmp_path, repo=repo, close=Broken())
    assert tcli.main(["scan"], w) == 0
    (tid, rec) = one_thread(w)
    ledgers = json.loads(sorted(
        p for p in w.state_dir.glob("*.json") if p.name != "transcript-facts.json")[0].read_text())
    assert ledgers["sources"]["close"]["state"] == "unreadable:missing"


def test_an_unreadable_mandate_store_does_not_fail_the_scan(tmp_path):
    """The mandate-store twin of the close-store test: a store that raises its
    unreadable error marks only the mandate source unreadable, and the scan (and the
    other sources' threads) survive it."""
    repo = make_repo(tmp_path, "acme-app")
    add_stale_change(repo, "fast-login")

    class Broken:
        def all(self):
            raise MandateStoreUnreadable("nope")

    w, outs, _ = world(tmp_path, repo=repo, mandates=Broken())
    assert tcli.main(["scan"], w) == 0
    (tid, rec) = one_thread(w)
    assert rec["source"] == "change"                      # the other sources still ran
    ledgers = json.loads(sorted(
        p for p in w.state_dir.glob("*.json") if p.name != "transcript-facts.json")[0].read_text())
    assert ledgers["sources"]["mandate"]["state"] == "unreadable:missing"


def test_a_crashing_source_is_unreadable_and_the_project_survives(tmp_path, caplog,
                                                                  monkeypatch):
    """The wrong pattern held (review finding 2): an exception raised inside a
    source's collect — not its own unreadable return — escaped to the project loop,
    the whole project was skipped and the ledger was not saved: the scan stopped for
    the sake of one source. Any exception reads as THAT source being unreadable for
    that project; the others still run, the ledger is still saved, and the log carries
    the source name and the exception class name only."""
    repo = make_repo(tmp_path, "acme-app")
    add_stale_change(repo, "fast-login")
    w, outs, _ = world(tmp_path, repo=repo)

    def boom(path, name, open_threads, ctx):
        raise RuntimeError("boom")

    monkeypatch.setattr(tcli, "SOURCES", tuple(
        ("change", boom) if source == "change" else (source, collect)
        for source, collect in tcli.SOURCES))
    with caplog.at_level(logging.WARNING, logger="set_orch.threads"):
        assert tcli.main(["scan"], w) == 0
    joined = "\n".join(outs)
    assert "1 project(s) read · 0 skipped" in joined       # the project was not skipped
    assert "change: found 0" in joined                     # and the summary reports it
    ledgers = json.loads(sorted(
        p for p in w.state_dir.glob("*.json") if p.name != "transcript-facts.json")[0].read_text())
    assert ledgers["sources"]["change"]["state"] == "unreadable:shape-not-recognised"
    assert ledgers["sources"]["session"]["state"] == "read"
    assert threads_of(w) == {}                             # nothing else was lost
    assert "RuntimeError" in caplog.text                   # the class name only
    assert "boom" not in caplog.text                       # never the message text


# --------------------------------------------------------------------------- #
# list, status
# --------------------------------------------------------------------------- #

def test_ac15_list_groups_by_project_and_source_oldest_first(tmp_path):
    repo_a = make_repo(tmp_path, "acme-app")
    add_stale_change(repo_a, "older-change")
    repo_b = make_repo(tmp_path, "beta-app")
    add_stale_change(repo_b, "beta-change")
    projects = lambda: [{"name": "acme-app", "path": str(repo_a)},
                        {"name": "beta-app", "path": str(repo_b)}]  # noqa: E731
    w, outs, clock = world(tmp_path, repo=repo_a, projects=projects)
    assert tcli.main(["scan"], w) == 0
    clock[0] += 3 * 86400
    add_stale_change(repo_a, "newer-change")
    assert tcli.main(["scan"], w) == 0
    outs.clear()
    assert tcli.main(["list"], w) == 0
    joined = "\n".join(outs)
    assert joined.index("acme-app · change") < joined.index("beta-app · change")
    assert joined.index("older-change") < joined.index("newer-change")
    # a file pointer is printed as an ABSOLUTE path
    assert str((repo_a / "openspec" / "changes" / "older-change" / "tasks.md")) in joined
    assert f"{len(threads_of(w))} thread(s)" in joined
    outs.clear()
    assert tcli.main(["list", "--project", "beta-app"], w) == 0
    joined = "\n".join(outs)
    assert "beta-change" in joined and "older-change" not in joined


def test_list_json_and_all(tmp_path):
    repo = make_repo(tmp_path, "acme-app")
    add_stale_change(repo, "fast-login")
    w, outs, _ = world(tmp_path, repo=repo)
    assert tcli.main(["scan"], w) == 0
    (tid, _rec) = one_thread(w)
    assert tcli.main(["drop", tid, "--reason", "not wanted"], w) == 0
    outs.clear()
    assert tcli.main(["list"], w) == 0
    assert "0 thread(s)" in "\n".join(outs)
    outs.clear()
    assert tcli.main(["list", "--all"], w) == 0
    assert "fast-login" in "\n".join(outs) and "[closed]" in "\n".join(outs)
    outs.clear()
    assert tcli.main(["list", "--all", "--json"], w) == 0
    payload = json.loads("\n".join(outs))
    assert len(payload) == 1 and payload[0]["id"] == tid
    assert payload[0]["pointer"].startswith(str(repo))


def test_ac16_status_names_an_unreadable_source_with_its_reason(tmp_path):
    repo = make_repo(tmp_path, "acme-app")
    add_stale_change(repo, "fast-login")
    w, outs, _ = world(tmp_path, repo=repo)
    assert tcli.main(["scan"], w) == 0
    assert tcli.main(["status"], w) == 0
    assert "change: 1 open" in "\n".join(outs)             # the healthy project is healthy
    # a registered path that no longer exists: its file-reading sources say so
    w2, outs2, _ = world(tmp_path, repo=tmp_path / "gone",
                         projects=lambda: [{"name": "gone-app", "path": str(tmp_path / "gone")}],
                         state=tmp_path / "threads-state-2")
    assert tcli.main(["scan"], w2) == 0
    assert tcli.main(["status"], w2) == 0
    joined = "\n".join(outs2)
    assert "session: 0 open · unreadable:missing" in joined
    assert "handoff: 0 open · unreadable:missing" in joined
    assert "last scan" in joined


# --------------------------------------------------------------------------- #
# drop, later
# --------------------------------------------------------------------------- #

def test_ac11_drop_without_a_reason_refuses_and_keeps_the_thread(tmp_path):
    repo = make_repo(tmp_path, "acme-app")
    add_stale_change(repo, "fast-login")
    w, outs, _ = world(tmp_path, repo=repo)
    assert tcli.main(["scan"], w) == 0
    (tid, _rec) = one_thread(w)
    assert tcli.main(["drop", tid], w) == 2
    assert tcli.main(["drop", tid, "--reason", "   "], w) == 2
    assert threads_of(w)[tid]["state"] == "open"
    assert tcli.main(["drop", "no-such-id", "--reason", "x"], w) == 1


def test_ac12_a_dropped_thread_found_again_stays_closed(tmp_path):
    repo = make_repo(tmp_path, "acme-app")
    add_stale_change(repo, "fast-login")
    w, outs, _ = world(tmp_path, repo=repo)
    assert tcli.main(["scan"], w) == 0
    (tid, rec) = one_thread(w)
    assert tcli.main(["drop", tid, "--reason", "not wanted"], w) == 0
    assert tcli.main(["scan"], w) == 0
    rec = threads_of(w)[tid]
    assert rec["state"] == "closed"
    assert rec["closed"]["kind"] == "dropped"
    assert rec["closed"]["reason"] == "not wanted"
    outs.clear()
    assert tcli.main(["list"], w) == 0
    assert "0 thread(s)" in "\n".join(outs)


def test_bulk_drop_by_source_and_project(tmp_path):
    repo = make_repo(tmp_path, "acme-app")
    add_stale_change(repo, "change-one")
    add_stale_change(repo, "change-two")
    w, outs, _ = world(tmp_path, repo=repo)
    assert tcli.main(["scan"], w) == 0
    assert len(threads_of(w)) == 2
    rc = tcli.main(["drop", "--source", "change", "--project", "acme-app",
                    "--reason", "noise"], w)
    assert rc == 0
    assert all(r["state"] == "closed" and r["closed"]["kind"] == "dropped"
               for r in threads_of(w).values())
    assert tcli.main(["drop", "--source", "change", "--reason", "x"], w) == 2


def test_later_hides_until_the_date_then_shows_again(tmp_path):
    repo = make_repo(tmp_path, "acme-app")
    add_stale_change(repo, "fast-login")
    w, outs, _ = world(tmp_path, repo=repo)
    assert tcli.main(["scan"], w) == 0
    (tid, _rec) = one_thread(w)
    assert tcli.main(["later", tid, "--until", "2035-01-01"], w) == 0
    outs.clear()
    assert tcli.main(["list"], w) == 0
    assert "0 thread(s)" in "\n".join(outs)
    assert threads_of(w)[tid]["state"] == "later"
    assert tcli.main(["later", tid, "--until", "not-a-date"], w) == 2
    assert tcli.main(["later", tid, "--until", "2001-01-01"], w) == 0
    outs.clear()
    assert tcli.main(["list"], w) == 0
    assert "1 thread(s)" in "\n".join(outs)                 # the date has passed


# --------------------------------------------------------------------------- #
# setup — the hourly timer
# --------------------------------------------------------------------------- #

def test_ac20_setup_install_and_remove(tmp_path):
    repo = make_repo(tmp_path, "acme-app")
    add_stale_change(repo, "fast-login")
    w, outs, _ = world(tmp_path, repo=repo)
    sysctl = Sysctl()
    w.systemctl = sysctl
    assert tcli.main(["setup"], w) == 0
    assert (w.units / "set-threads.timer").exists()
    assert (w.units / "set-threads.service").exists()
    assert any("enable" in c and "set-threads.timer" in c for c in sysctl.calls)
    service = (w.units / "set-threads.service").read_text()
    exec_line = next(l for l in service.split("\n") if l.startswith("ExecStart="))
    assert exec_line.startswith('ExecStart="') and exec_line.endswith(" scan")
    assert exec_line.count('"') == 2                        # the path is one argument
    timer = (w.units / "set-threads.timer").read_text()
    assert "OnUnitActiveSec=3600" in timer and "Type=oneshot" not in timer
    assert "Type=oneshot" in service
    outs.clear()
    assert tcli.main(["scan"], w) == 0
    assert tcli.main(["setup", "--status"], w) == 0
    joined = "\n".join(outs)
    assert "timer: active" in joined and "last scan:" in joined
    assert tcli.main(["setup", "--remove"], w) == 0
    assert not (w.units / "set-threads.timer").exists()
    assert not (w.units / "set-threads.service").exists()
    assert any("disable" in c and "set-threads.timer" in c for c in sysctl.calls)


def test_the_carried_environment_reaches_the_timer(tmp_path, monkeypatch):
    monkeypatch.setenv("SET_CONFIG_DIR", "/tmp/threads-cfg-test")
    monkeypatch.setenv("SET_THREADS_DIR", "/tmp/threads-state-test")
    texts = tcli.unit_texts("x")
    service = texts["set-threads.service"]
    assert 'Environment="SET_CONFIG_DIR=/tmp/threads-cfg-test"' in service
    assert 'Environment="SET_THREADS_DIR=/tmp/threads-state-test"' in service


def test_a_failing_timer_install_exits_one(tmp_path):
    class Boom:
        def __call__(self, args, **kw):
            raise subprocess.CalledProcessError(1, args)

    repo = make_repo(tmp_path, "acme-app")
    w, outs, _ = world(tmp_path, repo=repo)
    w.systemctl = Boom()
    assert tcli.main(["setup"], w) == 1
    assert any("✗" in line and "timer" in line for line in outs)


# --------------------------------------------------------------------------- #
# an unreadable ledger is never merged into (2026-12-06 review) — held
# --------------------------------------------------------------------------- #

def test_a_scan_moves_a_corrupt_ledger_aside_and_skips_the_project(tmp_path):
    """The wrong pattern held: a ledger file that failed to parse read as empty and
    the next save overwrote it — every dropped thread of the project reopened."""
    repo = make_repo(tmp_path, "acme-app")
    add_stale_change(repo, "fast-login")
    w, outs, _ = world(tmp_path, repo=repo)
    pkey = th.project_key(repo.resolve())
    w.state_dir.mkdir(parents=True, exist_ok=True)
    (w.state_dir / f"{pkey}.json").write_text("{not json")
    assert tcli.main(["scan"], w) == 0
    joined = "\n".join(outs)
    assert "0 project(s) read" in joined and "1 skipped" in joined
    aside = list(w.state_dir.glob(f"{pkey}.unreadable-*"))
    assert len(aside) == 1 and aside[0].read_text() == "{not json"
    assert not (w.state_dir / f"{pkey}.json").exists()    # moved aside, not overwritten
    # the next scan reads the project again from scratch
    assert tcli.main(["scan"], w) == 0
    assert len(threads_of(w)) == 1


def test_drop_and_later_refuse_an_unreadable_ledger(tmp_path):
    repo = make_repo(tmp_path, "acme-app")
    add_stale_change(repo, "fast-login")
    w, outs, _ = world(tmp_path, repo=repo)
    assert tcli.main(["scan"], w) == 0
    (tid, _rec) = one_thread(w)
    ledger = [p for p in w.state_dir.glob("*.json") if p.name != "transcript-facts.json"][0]
    ledger.write_text("broken{")
    outs.clear()
    assert tcli.main(["drop", tid, "--reason", "x"], w) == 1
    assert any("cannot be read" in line for line in outs)
    outs.clear()
    assert tcli.main(["later", tid, "--until", "2035-01-01"], w) == 1
    assert any("cannot be read" in line for line in outs)
    outs.clear()
    assert tcli.main(["drop", "--source", "change", "--project", "acme-app",
                      "--reason", "x"], w) == 1
    assert ledger.read_text() == "broken{"                # nothing overwrote it


def test_later_accepts_only_exact_iso_dates(tmp_path):
    """The wrong pattern held: date.fromisoformat also accepts compact and week forms
    (20260101, 2026-W01-1); the raw string was stored and the TEXT compare in
    open_for_display then kept the thread hidden long after the date passed."""
    repo = make_repo(tmp_path, "acme-app")
    add_stale_change(repo, "fast-login")
    w, outs, _ = world(tmp_path, repo=repo)
    assert tcli.main(["scan"], w) == 0
    (tid, _rec) = one_thread(w)
    assert tcli.main(["later", tid, "--until", "20260101"], w) == 2
    assert tcli.main(["later", tid, "--until", "2026-W01-1"], w) == 2
    assert threads_of(w)[tid]["state"] == "open"
    assert tcli.main(["later", tid, "--until", "2035-1-1"], w) == 0
    assert threads_of(w)[tid]["later_until"] == "2035-01-01"     # normalised on storage


def test_later_refuses_a_dropped_thread(tmp_path):
    """The wrong pattern held: later on a dropped thread set state=later and popped
    the close — the drop and its reason were erased and the thread reopened when the
    date passed."""
    repo = make_repo(tmp_path, "acme-app")
    add_stale_change(repo, "fast-login")
    w, outs, _ = world(tmp_path, repo=repo)
    assert tcli.main(["scan"], w) == 0
    (tid, _rec) = one_thread(w)
    assert tcli.main(["drop", tid, "--reason", "not wanted"], w) == 0
    assert tcli.main(["later", tid, "--until", "2035-01-01"], w) == 1
    rec = threads_of(w)[tid]
    assert rec["state"] == "closed"
    assert rec["closed"] == {"kind": "dropped", "at": NOW, "reason": "not wanted"}


def test_drop_on_an_already_dropped_thread_keeps_the_original_reason(tmp_path):
    """The wrong pattern held: dropping an already dropped thread overwrote the
    original reason and time."""
    repo = make_repo(tmp_path, "acme-app")
    add_stale_change(repo, "fast-login")
    w, outs, _ = world(tmp_path, repo=repo)
    assert tcli.main(["scan"], w) == 0
    (tid, _rec) = one_thread(w)
    assert tcli.main(["drop", tid, "--reason", "first reason"], w) == 0
    outs.clear()
    assert tcli.main(["drop", tid, "--reason", "second reason"], w) == 0
    assert any("already dropped" in line for line in outs)
    rec = threads_of(w)[tid]
    assert rec["closed"]["reason"] == "first reason"
    assert rec["closed"]["at"] == NOW


def test_bulk_drop_rejects_an_unknown_source_and_reports_nothing_dropped(tmp_path):
    """The wrong pattern held: `drop --source typo` printed "dropped 0" and exited 0
    as if the work had been done, and a bulk drop that matched nothing did too."""
    repo = make_repo(tmp_path, "acme-app")
    add_stale_change(repo, "fast-login")
    w, outs, _ = world(tmp_path, repo=repo)
    assert tcli.main(["scan"], w) == 0
    assert tcli.main(["drop", "--source", "typo", "--project", "acme-app",
                      "--reason", "x"], w) == 2
    assert all(r["state"] == "open" for r in threads_of(w).values())
    assert tcli.main(["drop", "--source", "handoff", "--project", "acme-app",
                      "--reason", "x"], w) == 1           # nothing matched: not a success


# --------------------------------------------------------------------------- #
# the scan's git never runs the project's own config (2026-12-06 review)
# --------------------------------------------------------------------------- #

def test_the_scans_git_never_runs_the_projects_fsmonitor_or_hooks(tmp_path, monkeypatch):
    """core.fsmonitor executes a command set in the scanned project's .git/config with
    the user's rights, and GIT_OPTIONAL_LOCKS=0 does not cover it; the scan SHALL NOT
    run a project's hooks."""
    seen = {}

    def fake_run(cmd, **kw):
        seen["cmd"] = list(cmd)
        return SimpleNamespace(returncode=0, stdout=b"")

    monkeypatch.setattr(tcli.subprocess, "run", fake_run)
    tcli._run_git(["status", "--porcelain"], tmp_path)
    cmd = seen["cmd"]
    assert cmd[:2] == ["git", "-c"]
    assert "core.fsmonitor=false" in cmd
    assert "core.hooksPath=/dev/null" in cmd


# --------------------------------------------------------------------------- #
# list and status follow the registry (2026-12-06 review)
# --------------------------------------------------------------------------- #

def test_list_and_status_hide_threads_of_projects_the_scan_would_not_read(tmp_path):
    """The wrong pattern held: list and status read every ledger file, so threads.skip
    and `archived` hid a project from the scan but not its existing threads, and a
    project taken out of the registry went on being listed."""
    repo = make_repo(tmp_path, "acme-app")
    add_stale_change(repo, "fast-login")
    state = tmp_path / "threads-state"
    w, _outs, _ = world(tmp_path, repo=repo, state=state)
    assert tcli.main(["scan"], w) == 0
    assert len(threads_of(w)) == 1
    cases = [
        (lambda: [], None),                                        # out of the registry
        (lambda: [{"name": "acme-app", "path": str(repo), "archived": True}], None),
        (lambda: [{"name": "acme-app", "path": str(repo)}], Store({"threads.skip": "acme-*"})),
    ]
    for projects, get in cases:
        hw, houts, _ = world(tmp_path, repo=repo, projects=projects, get=get, state=state)
        houts.clear()
        assert tcli.main(["list"], hw) == 0
        assert "0 thread(s)" in "\n".join(houts)
        houts.clear()
        assert tcli.main(["status"], hw) == 0
        assert "acme-app" not in "\n".join(houts)
    # hiding changed no record
    (rec,) = threads_of(w).values()
    assert rec["state"] == "open" and rec["project"] == "acme-app"


def test_a_renamed_project_resolves_through_the_registry_path(tmp_path):
    """The wrong pattern held: a file pointer was resolved through the record's stored
    project NAME — after a rename the pointer printed relative (unopenable), and even
    a rescan did not refresh `project`, so `list --project NEW` found nothing."""
    repo = make_repo(tmp_path, "acme-app")
    add_stale_change(repo, "fast-login")
    state = tmp_path / "threads-state"
    w, _outs, _ = world(tmp_path, repo=repo, state=state)
    assert tcli.main(["scan"], w) == 0
    (tid, _rec) = one_thread(w)
    w2, outs2, _ = world(tmp_path, repo=repo, name="beta-app", state=state,
                         projects=lambda: [{"name": "beta-app", "path": str(repo)}])
    outs2.clear()
    assert tcli.main(["list"], w2) == 0
    joined = "\n".join(outs2)
    assert "1 thread(s)" in joined                    # the PATH is still registered
    assert str(repo / "openspec" / "changes" / "fast-login" / "tasks.md") in joined
    assert tcli.main(["scan"], w2) == 0               # the rescan refreshes the name
    assert threads_of(w2)[tid]["project"] == "beta-app"
    outs2.clear()
    assert tcli.main(["list", "--project", "beta-app"], w2) == 0
    assert "1 thread(s)" in "\n".join(outs2)


# --------------------------------------------------------------------------- #
# an unreadable ledger or state directory is an error, not a zero (review O2/O3)
# --------------------------------------------------------------------------- #

def test_list_and_status_count_unreadable_ledger_files_and_exit_one(tmp_path):
    """The wrong pattern held (review O2): a corrupt ledger was skipped with only a
    log line, `list` printed a lower count with exit 0 and `status` omitted the
    project — an incomplete answer reported as a complete one."""
    repo = make_repo(tmp_path, "acme-app")
    add_stale_change(repo, "fast-login")
    w, outs, _ = world(tmp_path, repo=repo)
    assert tcli.main(["scan"], w) == 0
    ledger = [p for p in w.state_dir.glob("*.json") if p.name != "transcript-facts.json"][0]
    ledger.write_text("{not json")
    outs.clear()
    assert tcli.main(["list"], w) == 1
    joined = "\n".join(outs)
    assert "1 ledger file(s) unreadable" in joined
    assert "0 thread(s)" in joined                      # nothing was hidden as present
    outs.clear()
    assert tcli.main(["status"], w) == 1
    assert "1 ledger file(s) unreadable" in "\n".join(outs)


def test_list_and_status_count_a_ledger_the_scan_moved_aside(tmp_path):
    """The wrong pattern held (review round 4, finding 1): a ledger the scan
    quarantined (``*.unreadable-<ts>``) is not a ``*.json`` file, so `list` and
    `status` passed over it in silence — the project was missing from the answer
    and the unreadable count said 0."""
    repo = make_repo(tmp_path, "acme-app")
    add_stale_change(repo, "fast-login")
    w, outs, _ = world(tmp_path, repo=repo)
    assert tcli.main(["scan"], w) == 0
    ledger = [p for p in w.state_dir.glob("*.json") if p.name != "transcript-facts.json"][0]
    (w.state_dir / f"{ledger.stem}.unreadable-123").write_text(ledger.read_text())
    ledger.unlink()      # moved aside and not re-created yet; once it is, the count ends
    outs.clear()
    assert tcli.main(["list"], w) == 1
    joined = "\n".join(outs)
    assert "1 ledger file(s) unreadable" in joined
    assert "0 thread(s)" in joined                      # its project is missing, and the count says so
    outs.clear()
    assert tcli.main(["status"], w) == 1
    assert "1 ledger file(s) unreadable" in "\n".join(outs)


def test_status_names_a_quarantined_only_state_directory(tmp_path):
    """The same count when no readable ledger is left at all: `status` used to say
    "no scan has run yet" — a dressed-up first-run machine — instead of the
    quarantined file it was standing beside."""
    repo = make_repo(tmp_path, "acme-app")
    add_stale_change(repo, "fast-login")
    w, outs, _ = world(tmp_path, repo=repo)
    assert tcli.main(["scan"], w) == 0
    ledger = [p for p in w.state_dir.glob("*.json") if p.name != "transcript-facts.json"][0]
    aside = w.state_dir / f"{ledger.stem}.unreadable-123"
    os.replace(ledger, aside)
    outs.clear()
    assert tcli.main(["status"], w) == 1
    joined = "\n".join(outs)
    assert "no scan has run yet" not in joined
    assert "1 ledger file(s) unreadable" in joined


def test_an_unreadable_state_directory_is_an_error_not_no_scan(tmp_path):
    """The wrong pattern held (review O2): a state directory that could not be listed
    read as an empty one, and `status` printed "no scan has run yet" — a permission
    error dressed as a first-run machine."""
    if os.geteuid() == 0:
        pytest.skip("running as root: permission bits do not deny")
    repo = make_repo(tmp_path, "acme-app")
    add_stale_change(repo, "fast-login")
    w, outs, _ = world(tmp_path, repo=repo)
    assert tcli.main(["scan"], w) == 0
    os.chmod(w.state_dir, 0)
    try:
        outs.clear()
        assert tcli.main(["status"], w) == 1
        joined = "\n".join(outs)
        assert "no scan has run yet" not in joined
        assert any("state directory" in line for line in outs)
        outs.clear()
        assert tcli.main(["list"], w) == 1
        assert any("state directory" in line for line in outs)
        outs.clear()
        assert tcli.main(["drop", "an-id", "--reason", "x"], w) == 1
    finally:
        os.chmod(w.state_dir, 0o700)


def test_a_scan_leaves_a_ledger_it_cannot_read_in_place(tmp_path):
    """The wrong pattern held (review O3): a ledger whose READ failed with a plain
    OSError (EIO, EACCES — maybe transient) was renamed aside, so the next scan
    started from an empty ledger and every dropped thread reopened — the very failure
    the quarantine was built to prevent. Only a parse or shape error moves a file."""
    if os.geteuid() == 0:
        pytest.skip("running as root: permission bits do not deny")
    repo = make_repo(tmp_path, "acme-app")
    add_stale_change(repo, "fast-login")
    w, outs, _ = world(tmp_path, repo=repo)
    assert tcli.main(["scan"], w) == 0
    (tid, _rec) = one_thread(w)
    assert tcli.main(["drop", tid, "--reason", "not wanted"], w) == 0
    pkey = th.project_key(repo.resolve())
    ledger_file = w.state_dir / f"{pkey}.json"
    os.chmod(ledger_file, 0)
    try:
        outs.clear()
        assert tcli.main(["scan"], w) == 0
        joined = "\n".join(outs)
        assert "0 project(s) read" in joined and "1 skipped" in joined
        assert ledger_file.exists()                     # left in place, not renamed
        assert list(w.state_dir.glob(f"{pkey}.unreadable-*")) == []
    finally:
        os.chmod(ledger_file, 0o600)
    assert tcli.main(["scan"], w) == 0                  # readable again: it scans
    threads = threads_of(w)
    assert threads[tid]["state"] == "closed"            # the drop survived
    assert threads[tid]["closed"]["kind"] == "dropped"


# --------------------------------------------------------------------------- #
# source mandate through the scan
# --------------------------------------------------------------------------- #

def test_a_scan_lists_a_mandate_thread_and_keeps_the_logging_rule(tmp_path, caplog):
    """The mandate source through the whole command: the thread is listed, and the
    label and the goal — the operator's own words — never reach a log record or the
    scan summary (the ledger and the owner's own screen may carry them)."""
    repo = make_repo(tmp_path, "acme-app")              # no stale change: mandate only
    from set_orch.threads import transcripts as _tr
    writer_dir = tmp_path / "sessions" / _tr.session_slug(repo.resolve())
    writer_dir.mkdir(parents=True)
    transcript = writer_dir / "sess-m1.jsonl"
    transcript.write_text(json.dumps({
        "type": "user", "timestamp": "2026-12-06T10:00:00Z", "promptSource": "sdk",
        "message": {"role": "user", "content": "carry on"}}) + "\n")
    stamp = NOW - 3 * 3600                              # unchanged since the end
    os.utime(transcript, (stamp, stamp))
    mandates = {"m-ab12cd": {
        "id": "m-ab12cd", "kind": "work", "goal": "finish the zebra rollout tonight",
        "project": "acme-app", "label": "zebra-moon-unicorn", "session_ids": ["sess-m1"],
        "ended": {"at": NOW - 2 * 3600, "reason": "ended",
                  "closing": {"open_work": {"value": {"change": "fast-login",
                                                      "unticked": 1, "ticked": 15}}}}}}
    w, outs, _ = world(tmp_path, repo=repo, mandates=FakeMandateStore(mandates))
    with caplog.at_level(logging.DEBUG, logger="set_orch.threads"):
        assert tcli.main(["scan"], w) == 0
    joined = "\n".join(outs)
    assert "mandate: found 1" in joined                  # counts and source names only
    assert "scan projects=" in caplog.text               # the capture itself works
    assert "zebra" not in joined and "zebra" not in caplog.text
    (tid, rec) = one_thread(w)
    assert rec["source"] == "mandate"
    assert rec["title"] == ("zebra-moon-unicorn: ended (ended) 2 h ago, not continued · "
                            "1 open task(s) in fast-login")
    outs.clear()
    assert tcli.main(["list"], w) == 0                   # the owner's own screen
    joined = "\n".join(outs)
    assert "zebra-moon-unicorn" in joined and "1 thread(s)" in joined
