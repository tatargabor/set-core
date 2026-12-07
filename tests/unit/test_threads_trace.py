"""The trace check: real temporary git repositories and a ledger built by hand.

Every test is named after the wrong behaviour it holds. Commits carry explicit
GIT_COMMITTER_DATE/GIT_AUTHOR_DATE so "after first_seen" is deterministic: the
record's first_seen is the module's NOW, commits that must count are dated a
minute into the future, commits that must be ignored an hour before NOW (inside
the git log window, so only the per-record first_seen filter excludes them).
"""
from __future__ import annotations

import json
import logging
import os
import subprocess
import time
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from set_orch.threads import trace as ttrace
from set_orch.threads.cli import _run_git

NOW = time.time()


@pytest.fixture(autouse=True)
def _isolated_git(monkeypatch):
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")


class Store(dict):
    def __call__(self, key, project=None, default=None):
        return dict.get(self, key, default)


def g(repo: Path, *args, check=True) -> str:
    env = dict(os.environ, GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1")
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


def commit_at(repo: Path, message: str, when: datetime) -> None:
    """An empty commit at an explicit time, so the committer time is the test's."""
    stamp = when.strftime("%Y-%m-%dT%H:%M:%S")
    env = dict(os.environ, GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1",
               GIT_AUTHOR_DATE=stamp, GIT_COMMITTER_DATE=stamp)
    proc = subprocess.run(
        ["git", "-c", "user.name=ann", "-c", "user.email=ann@example.invalid",
         "-c", "commit.gpgsign=false", "commit", "--allow-empty", "-m", message],
        cwd=repo, capture_output=True, text=True, env=env)
    assert proc.returncode == 0, proc.stderr


def after_now() -> datetime:
    # a minute ahead of the wall clock: strictly after the module's NOW for the
    # whole test run, whatever seconds the session spends before this test
    return datetime.now() + timedelta(seconds=60)


def before_now() -> datetime:
    # an hour before the module's NOW, but inside the git log --since window,
    # so ONLY the per-record first_seen filter can exclude these commits
    return datetime.now() - timedelta(hours=1)


def add_change(repo: Path, name: str, tasks) -> Path:
    """tasks: [(ticked, task number), …] — untracked is fine, the check reads
    the working tree, only the commits go through git."""
    change = repo / "openspec" / "changes" / name
    change.mkdir(parents=True)
    (change / "tasks.md").write_text(
        "".join(f"- [{'x' if ticked else ' '}] {number} work\n" for ticked, number in tasks),
        encoding="utf-8")
    return change


def write_register(repo: Path, entries: dict) -> Path:
    """entries: bug id → state line text, or None for an entry with no state line."""
    path = repo / "openspec" / "bugs" / "README.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = ["# Bug register", ""]
    for bid, state in entries.items():
        lines.append(f"### {bid} — a defect")
        if state is not None:
            lines.append(f"- **state:** {state}")
        lines.append("")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def rec(trace: str, state: str = "candidate", tid: str = "t1", **extra) -> dict:
    record = {"id": tid, "project": "acme-app", "source": "found", "origin": "found",
              "title": "a thread", "state": state, "trace": trace,
              "first_seen": NOW, "last_seen": NOW, "later_until": None, "closed": None}
    record.update(extra)
    return record


def ledger_with(*records: dict) -> dict:
    return {"project": "acme-app", "last_scan": None, "sources": {},
            "threads": {r["id"]: dict(r) for r in records}}


def run_check(ledger: dict, root: Path, get=None, git=None, now: float = NOW) -> dict:
    return ttrace.check(ledger, Path(root).resolve(), "acme-app",
                        get if get is not None else Store(),
                        git if git is not None else _run_git, now)


# --------------------------------------------------------------------------- #
# the closing observations (AC-20 … AC-24)
# --------------------------------------------------------------------------- #

def test_ac20_a_ticked_named_task_closes_with_the_task_observation(tmp_path):
    repo = make_repo(tmp_path, "acme-app")
    add_change(repo, "fast-login", [(True, "5.2")])
    ledger = ledger_with(rec("task 5.2 of fast-login"))
    counts = run_check(ledger, repo)
    assert counts == {**ttrace.empty_counts(), "checked": 1, "closed": 1}
    record = ledger["threads"]["t1"]
    assert record["state"] == "closed"
    assert record["closed"] == {"kind": "by-trace", "by": "trace-check", "at": NOW,
                                "evidence": "task 5.2 ticked", "was": "candidate",
                                "was_later_until": None}
    assert record["trace_result"] == "closed"
    assert record["trace_observation"] == "task 5.2 ticked"
    assert record["trace_checked_at"] == NOW


def test_an_unticked_named_task_is_still_open(tmp_path):
    repo = make_repo(tmp_path, "acme-app")
    add_change(repo, "fast-login", [(True, "5.2"), (False, "5.3")])
    ledger = ledger_with(rec("task 5.3 of fast-login"))
    run_check(ledger, repo)
    record = ledger["threads"]["t1"]
    assert record["state"] == "candidate"
    assert record["trace_result"] == "still-open"
    assert record["trace_observation"] == "task 5.3 open"


def test_every_task_of_a_named_change_ticked_closes(tmp_path):
    repo = make_repo(tmp_path, "acme-app")
    add_change(repo, "fast-login", [(True, "1.1"), (True, "2.1")])
    ledger = ledger_with(rec("work in fast-login"))
    run_check(ledger, repo)
    record = ledger["threads"]["t1"]
    assert record["trace_result"] == "closed"
    assert record["trace_observation"] == "every task of fast-login ticked"
    assert record["state"] == "closed"


def test_a_named_change_with_an_unticked_task_is_still_open(tmp_path):
    repo = make_repo(tmp_path, "acme-app")
    add_change(repo, "fast-login", [(True, "1.1"), (False, "2.1")])
    ledger = ledger_with(rec("work in fast-login"))
    run_check(ledger, repo)
    record = ledger["threads"]["t1"]
    assert record["trace_result"] == "still-open"
    assert record["trace_observation"] == "fast-login has 1 open task(s)"
    assert record["state"] == "candidate"


def test_an_archived_change_closes(tmp_path):
    repo = make_repo(tmp_path, "acme-app")
    archive = repo / "openspec" / "changes" / "archive"
    archive.mkdir(parents=True)
    (archive / "2099-01-01-fast-login").mkdir()     # dated AFTER the record was last seen open
    ledger = ledger_with(rec("work in fast-login"))
    run_check(ledger, repo)
    record = ledger["threads"]["t1"]
    assert record["trace_result"] == "closed"
    assert record["trace_observation"] == "change fast-login archived"
    assert record["state"] == "closed"


def test_ac21_a_register_entry_whose_state_says_open_is_still_open(tmp_path):
    repo = make_repo(tmp_path, "acme-app")
    write_register(repo, {"B-12": "open"})
    ledger = ledger_with(rec("fix for B-12"))
    run_check(ledger, repo)
    record = ledger["threads"]["t1"]
    assert record["state"] == "candidate"
    assert record["trace_result"] == "still-open"
    assert record["trace_observation"] == "register entry B-12 open"


def test_a_register_entry_whose_state_says_fixed_closes(tmp_path):
    repo = make_repo(tmp_path, "acme-app")
    write_register(repo, {"B-12": "**fixed** in 5.2"})
    ledger = ledger_with(rec("fix for B-12"))
    run_check(ledger, repo)
    record = ledger["threads"]["t1"]
    assert record["trace_result"] == "closed"
    assert record["trace_observation"] == "register entry B-12 fixed"
    assert record["state"] == "closed"
    assert record["closed"]["evidence"] == "register entry B-12 fixed"


def test_ac23_an_existing_file_is_a_hint_and_closes_nothing(tmp_path):
    repo = make_repo(tmp_path, "acme-app")
    (repo / "src").mkdir()
    (repo / "src" / "app.py").write_text("x\n", encoding="utf-8")
    ledger = ledger_with(rec("left in src/app.py"))
    run_check(ledger, repo)
    record = ledger["threads"]["t1"]
    assert record["trace_result"] == "hint"
    assert record["trace_observation"] == "src/app.py exists"
    assert record["state"] == "candidate"
    assert record["closed"] is None


def test_ac24_a_later_commit_naming_the_bug_id_closes(tmp_path):
    repo = make_repo(tmp_path, "acme-app")
    write_register(repo, {"B-01": "open"})         # another entry: the register has shape
    commit_at(repo, "fix B-47 properly", after_now())
    ledger = ledger_with(rec("fix for B-47"))
    run_check(ledger, repo)
    record = ledger["threads"]["t1"]
    assert record["state"] == "closed"
    assert record["closed"]["kind"] == "by-trace"
    assert record["closed"]["by"] == "trace-check"
    evidence = record["trace_observation"]
    assert evidence.startswith("commit ") and evidence.endswith(" names B-47")
    sha = evidence.split()[1]
    assert 4 <= len(sha) <= 12                      # a short sha, not a subject word
    assert record["closed"]["evidence"] == evidence


def test_ac22_a_trace_that_names_nothing_is_no_trace(tmp_path):
    repo = make_repo(tmp_path, "acme-app")
    ledger = ledger_with(rec("relay fix"))
    run_check(ledger, repo)
    record = ledger["threads"]["t1"]
    assert record["trace_result"] == "no-trace"
    assert record["trace_observation"] == ""
    assert record["state"] == "candidate"


# --------------------------------------------------------------------------- #
# open wins (D9a)
# --------------------------------------------------------------------------- #

def test_a_commit_naming_the_bug_id_while_the_register_says_open_stays_open(tmp_path):
    repo = make_repo(tmp_path, "acme-app")
    write_register(repo, {"B-12": "open"})
    commit_at(repo, "fix B-12 properly", after_now())
    ledger = ledger_with(rec("fix for B-12"))
    run_check(ledger, repo)
    record = ledger["threads"]["t1"]
    assert record["state"] == "candidate"
    assert record["trace_result"] == "still-open"
    assert record["trace_observation"] == "register entry B-12 open"


def test_a_ticked_task_plus_a_register_entry_that_says_open_stays_open(tmp_path):
    repo = make_repo(tmp_path, "acme-app")
    add_change(repo, "fast-login", [(True, "5.2")])
    write_register(repo, {"B-12": "open"})
    ledger = ledger_with(rec("task 5.2 of fast-login, see B-12"))
    run_check(ledger, repo)
    record = ledger["threads"]["t1"]
    assert record["state"] == "candidate"
    assert record["trace_result"] == "still-open"


def test_ac25_a_commit_matching_a_free_word_is_only_a_hint(tmp_path):
    repo = make_repo(tmp_path, "acme-app")
    commit_at(repo, "relay the setting onward", after_now())
    ledger = ledger_with(rec("relay fix"))
    run_check(ledger, repo)
    record = ledger["threads"]["t1"]
    assert record["trace_result"] == "hint"
    assert record["trace_observation"] == "a commit mentions a word of the trace"
    assert record["state"] == "candidate"


def test_a_change_name_inside_a_longer_token_is_not_a_match(tmp_path):
    repo = make_repo(tmp_path, "acme-app")
    add_change(repo, "fast-login", [(False, "1.1")])   # unticked: would read still-open
    ledger = ledger_with(rec("working on fast-login-v2 now"))
    run_check(ledger, repo)
    record = ledger["threads"]["t1"]
    assert record["trace_result"] == "no-trace"        # fast-login was never named
    assert record["state"] == "candidate"


def test_a_commit_before_first_seen_naming_the_bug_id_does_not_close(tmp_path):
    repo = make_repo(tmp_path, "acme-app")
    write_register(repo, {"B-01": "open"})
    commit_at(repo, "fix B-47 properly", before_now())  # inside the log window
    ledger = ledger_with(rec("fix for B-47"))
    run_check(ledger, repo)
    record = ledger["threads"]["t1"]
    assert record["trace_result"] == "no-trace"
    assert record["state"] == "candidate"


# --------------------------------------------------------------------------- #
# unreadable traces (AC-26) — they leave the record open
# --------------------------------------------------------------------------- #

def test_a_missing_register_with_a_bug_shaped_token_is_unreadable_missing(tmp_path):
    repo = make_repo(tmp_path, "acme-app")            # no register anywhere
    ledger = ledger_with(rec("fix for B-12"))
    run_check(ledger, repo)
    record = ledger["threads"]["t1"]
    assert record["trace_result"] == "unreadable"
    assert record["trace_observation"] == "unreadable: missing"
    assert record["state"] == "candidate"


def test_a_missing_register_with_only_a_file_is_a_hint_not_unreadable(tmp_path):
    repo = make_repo(tmp_path, "acme-app")
    (repo / "src").mkdir()
    (repo / "src" / "app.py").write_text("x\n", encoding="utf-8")
    ledger = ledger_with(rec("left in src/app.py"))
    run_check(ledger, repo)
    record = ledger["threads"]["t1"]
    assert record["trace_result"] == "hint"
    assert record["state"] == "candidate"


def test_ac26_a_register_entry_without_a_state_line_is_shape_not_recognised(tmp_path):
    repo = make_repo(tmp_path, "acme-app")
    write_register(repo, {"B-12": None})              # a heading with no state line
    ledger = ledger_with(rec("fix for B-12"))
    run_check(ledger, repo)
    record = ledger["threads"]["t1"]
    assert record["trace_result"] == "unreadable"
    assert record["trace_observation"] == "unreadable: shape-not-recognised"
    assert record["state"] == "candidate"


def test_a_named_task_number_without_a_task_line_is_shape_not_recognised(tmp_path):
    repo = make_repo(tmp_path, "acme-app")
    add_change(repo, "fast-login", [(True, "1.1")])
    ledger = ledger_with(rec("task 9.9 of fast-login"))
    run_check(ledger, repo)
    record = ledger["threads"]["t1"]
    assert record["trace_result"] == "unreadable"
    assert record["trace_observation"] == "unreadable: shape-not-recognised"
    assert record["state"] == "candidate"


@pytest.mark.parametrize("reason", ["timeout", "git-failed"])
def test_a_git_failure_or_timeout_is_unreadable_and_closes_nothing(tmp_path, reason):
    repo = make_repo(tmp_path, "acme-app")
    write_register(repo, {"B-12": "fixed"})           # the register alone would close
    broken = lambda args, cwd: (124, "", reason)      # noqa: E731
    ledger = ledger_with(rec("fix for B-12"))
    run_check(ledger, repo, git=broken)
    record = ledger["threads"]["t1"]
    assert record["trace_result"] == "unreadable"
    assert record["trace_observation"] == f"unreadable: {reason}"
    assert record["state"] == "candidate"             # open wins over the register's close


def test_a_project_that_is_not_a_repository_reads_not_a_repository(tmp_path):
    plain = tmp_path / "plain"
    plain.mkdir()
    write_register(plain, {"B-12": "fixed"})
    ledger = ledger_with(rec("fix for B-12"))
    run_check(ledger, plain)
    record = ledger["threads"]["t1"]
    assert record["trace_result"] == "unreadable"
    assert record["trace_observation"] == "unreadable: not-a-repository"
    assert record["state"] == "candidate"


def test_a_bug_register_path_escaping_the_project_is_refused(tmp_path):
    """The outside file EXISTS and says fixed — without the refusal it would be
    read and close the record; the assertion proves it was not."""
    repo = make_repo(tmp_path, "acme-app")
    (tmp_path / "outside.md").write_text(
        "### B-12 — a defect\n- **state:** fixed\n", encoding="utf-8")
    ledger = ledger_with(rec("fix for B-12"))
    run_check(ledger, repo, get=Store({"threads.bug_register": "../outside.md"}))
    record = ledger["threads"]["t1"]
    assert record["trace_result"] == "unreadable"
    assert record["trace_observation"] == "unreadable: shape-not-recognised"
    assert record["state"] == "candidate"


def test_the_bug_register_setting_is_read_per_project(tmp_path):
    repo = make_repo(tmp_path, "acme-app")
    write_register(repo, {"B-12": "fixed"})
    elsewhere = repo / "docs" / "register.md"
    elsewhere.parent.mkdir(parents=True)
    elsewhere.write_text("### B-12 — a defect\n- **state:** open\n", encoding="utf-8")
    ledger = ledger_with(rec("fix for B-12"))
    run_check(ledger, repo, get=Store({"threads.bug_register": "docs/register.md"}))
    assert ledger["threads"]["t1"]["trace_observation"] == "register entry B-12 open"


def test_a_file_path_escaping_the_project_is_not_read(tmp_path):
    repo = make_repo(tmp_path, "acme-app")
    (tmp_path / "outside.md").write_text("x\n", encoding="utf-8")   # exists, outside
    ledger = ledger_with(rec("see ../outside.md"))
    run_check(ledger, repo)
    record = ledger["threads"]["t1"]
    assert record["trace_result"] == "no-trace"        # no hint for an outside path
    assert record["state"] == "candidate"


# --------------------------------------------------------------------------- #
# reopening and the records the check never touches (AC-27)
# --------------------------------------------------------------------------- #

def test_ac27_a_task_unticked_again_reopens_to_candidate(tmp_path):
    repo = make_repo(tmp_path, "acme-app")
    change = add_change(repo, "fast-login", [(True, "5.2")])
    ledger = ledger_with(rec("task 5.2 of fast-login"))
    run_check(ledger, repo)
    assert ledger["threads"]["t1"]["state"] == "closed"
    (change / "tasks.md").write_text("- [ ] 5.2 work\n", encoding="utf-8")
    counts = run_check(ledger, repo)
    record = ledger["threads"]["t1"]
    assert record["state"] == "candidate"              # restored from closed.was
    assert record["closed"] is None
    assert record["trace_result"] == "still-open"
    assert counts["reopened"] == 1


def test_an_unreadable_register_after_a_trace_close_keeps_it_closed(tmp_path):
    repo = make_repo(tmp_path, "acme-app")
    write_register(repo, {"B-12": "fixed"})
    ledger = ledger_with(rec("fix for B-12"))
    run_check(ledger, repo)
    assert ledger["threads"]["t1"]["state"] == "closed"
    write_register(repo, {"B-12": None})               # the entry lost its state line
    counts = run_check(ledger, repo)
    record = ledger["threads"]["t1"]
    assert record["trace_result"] == "unreadable"
    assert record["state"] == "closed"                 # only still-open reopens
    assert record["closed"]["by"] == "trace-check"
    assert counts["reopened"] == 0


def test_a_dropped_candidate_with_a_trace_whose_change_is_archived_is_untouched(tmp_path):
    repo = make_repo(tmp_path, "acme-app")
    archive = repo / "openspec" / "changes" / "archive"
    archive.mkdir(parents=True)
    (archive / "2026-12-07-fast-login").mkdir()
    dropped = rec("work in fast-login", state="closed",
                  closed={"kind": "dropped", "at": NOW, "reason": "not wanted"})
    before = json.dumps(dropped, sort_keys=True)
    ledger = ledger_with(dropped)
    counts = run_check(ledger, repo)
    after = json.dumps(ledger["threads"]["t1"], sort_keys=True)
    assert after == before                             # byte-identical, never read
    assert counts["checked"] == 0


def test_a_record_closed_by_its_source_by_trace_is_not_reopened_or_changed(tmp_path):
    repo = make_repo(tmp_path, "acme-app")
    add_change(repo, "fast-login", [(False, "5.2")])   # unticked: would read still-open
    source_closed = rec("task 5.2 of fast-login", state="closed",
                        closed={"kind": "by-trace", "at": NOW,
                                "evidence": "the source closed it"})
    before = json.dumps(source_closed, sort_keys=True)
    ledger = ledger_with(source_closed)
    run_check(ledger, repo)
    assert json.dumps(ledger["threads"]["t1"], sort_keys=True) == before


# --------------------------------------------------------------------------- #
# the logging rule
# --------------------------------------------------------------------------- #

def test_the_log_rule_holds_counts_and_classes_only(tmp_path, caplog):
    repo = make_repo(tmp_path, "acme-app")
    add_change(repo, "zebra-moon-unicorn-fix", [(False, "1.1")])
    write_register(repo, {"Q-777": "open"})
    ledger = ledger_with(rec("zebra-moon-unicorn-fix and Q-777"))
    with caplog.at_level(logging.DEBUG, logger="set_orch.threads"):
        counts = run_check(ledger, repo)
    assert counts["still-open"] == 1
    assert "zebra" not in caplog.text
    assert "Q-777" not in caplog.text
    assert "t1" in caplog.text                         # ids and classes are fine


# --------------------------------------------------------------------------- #
# selection and shape tolerance
# --------------------------------------------------------------------------- #

def test_checked_records_skips_empty_traces_and_keeps_the_by_trace_ones():
    open_rec = rec("a trace")
    no_trace = rec("", tid="t2")
    mine = rec("a trace", state="closed",
               closed={"kind": "by-trace", "by": "trace-check", "at": NOW,
                       "evidence": "x", "was": "candidate"}, tid="t3")
    dropped = rec("a trace", state="closed",
                  closed={"kind": "dropped", "at": NOW, "reason": "x"}, tid="t4")
    later = rec("a trace", state="later", later_until="2035-01-01", tid="t5")
    ledger = ledger_with(open_rec, no_trace, mine, dropped, later)
    picked = [tid for tid, _r in ttrace.checked_records(ledger)]
    assert picked == ["t1", "t3", "t5"]


def test_an_empty_ledger_checks_nothing_and_calls_no_git(tmp_path):
    ledger = ledger_with()
    calls = []

    def counting_git(args, cwd):
        calls.append(list(args))
        return _run_git(args, cwd)

    counts = run_check(ledger, tmp_path, git=counting_git)
    assert counts["checked"] == 0
    assert calls == []                                 # no record: no git at all


# --------------------------------------------------------------------------- #
# an unusable first_seen gets no commit reading at all (review finding 2)
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize("bad", ["not-a-number", None, 0, -5, float("inf")])
def test_an_unusable_first_seen_gets_no_commit_reading_at_all(tmp_path, bad):
    """The wrong pattern this guards: a malformed ``first_seen`` reading as
    0.0, which makes every commit in history "after first_seen" — a years-old
    commit naming the bug id then closed the record. With an unusable value
    there is no close and no hint from commits; the register reading still
    applies."""
    repo = make_repo(tmp_path, "acme-app")
    write_register(repo, {"B-01": "open"})           # another entry: B-47 has none
    commit_at(repo, "fix B-47 properly", after_now())
    ledger = ledger_with(rec("fix for B-47", first_seen=bad))
    counts = run_check(ledger, repo)
    record = ledger["threads"]["t1"]
    assert record["trace_result"] == "no-trace"      # no commit reading happened
    assert record["state"] == "candidate"
    assert counts["closed"] == 0


def test_an_unusable_first_seen_does_not_widen_the_git_window(tmp_path):
    """The record with the unusable ``first_seen`` is not in the window either:
    the ``--since`` handed to git log is the OTHER record's first_seen, not a
    date decades in the past."""
    repo = make_repo(tmp_path, "acme-app")
    write_register(repo, {"B-01": "open"})
    sinces = []

    def spying_git(args, cwd):
        for arg in args:
            if arg.startswith("--since="):
                sinces.append(int(arg.split("=", 1)[1]))
        return _run_git(args, cwd)

    old = rec("fix for B-47", tid="t1", first_seen="not-a-number")
    fresh = rec("fix for B-48", tid="t2")
    run_check(ledger_with(old, fresh), repo, git=spying_git)
    assert sinces and all(since > NOW - 2 * 86400 for since in sinces)


# --------------------------------------------------------------------------- #
# review round 1 (2026-12-07): every checkbox counts; only a registerless bug
# id closes through a commit; a hyphenless name needs backticks; an unusable
# first_seen, an unlistable changes directory, a duplicate register id, a
# number that is not a task — each holds one test here
# --------------------------------------------------------------------------- #

def test_an_unticked_unnumbered_checkbox_keeps_the_change_open(tmp_path):
    """Every numbered task ticked and one unnumbered checkbox unticked: the
    aggregate reading must count EVERY checkbox line, numbered or not, or open
    work is closed as done."""
    repo = make_repo(tmp_path, "acme-app")
    change = add_change(repo, "fast-login", [(True, "1.1")])
    (change / "tasks.md").write_text("- [x] 1.1 work\n- [ ] write the docs\n",
                                     encoding="utf-8")
    ledger = ledger_with(rec("work in fast-login"))
    run_check(ledger, repo)
    record = ledger["threads"]["t1"]
    assert record["trace_result"] == "still-open"
    assert record["trace_observation"] == "fast-login has 1 open task(s)"
    assert record["state"] == "candidate"


def test_only_unnumbered_checkboxes_all_ticked_closes(tmp_path):
    """A tasks.md with no numbered line at all is still a task list: all its
    checkboxes ticked closes, instead of reading as no task list and falling
    through to the commits."""
    repo = make_repo(tmp_path, "acme-app")
    change = add_change(repo, "fast-login", [])
    (change / "tasks.md").write_text("- [x] write the docs\n- [X] ship it\n",
                                     encoding="utf-8")
    ledger = ledger_with(rec("work in fast-login"))
    run_check(ledger, repo)
    record = ledger["threads"]["t1"]
    assert record["trace_result"] == "closed"
    assert record["trace_observation"] == "every task of fast-login ticked"
    assert record["state"] == "closed"


def test_a_trailing_dot_after_the_task_number_is_accepted(tmp_path):
    repo = make_repo(tmp_path, "acme-app")
    change = add_change(repo, "fast-login", [])
    (change / "tasks.md").write_text("- [x] 5.2. work\n", encoding="utf-8")
    ledger = ledger_with(rec("task 5.2 of fast-login"))
    run_check(ledger, repo)
    record = ledger["threads"]["t1"]
    assert record["trace_result"] == "closed"
    assert record["trace_observation"] == "task 5.2 ticked"


def test_a_commit_naming_a_change_without_tasks_md_is_only_a_hint(tmp_path):
    """A commit that names a CHANGE never closes (D9b): the commit that creates
    a change names it too. A change with only a proposal.md and a later commit
    naming it is a hint, and the record stays open."""
    repo = make_repo(tmp_path, "acme-app")
    change = repo / "openspec" / "changes" / "fast-login"
    change.mkdir(parents=True)
    (change / "proposal.md").write_text("x\n", encoding="utf-8")
    commit_at(repo, "work on fast-login", after_now())
    ledger = ledger_with(rec("work in fast-login"))
    run_check(ledger, repo)
    record = ledger["threads"]["t1"]
    assert record["trace_result"] == "hint"
    assert record["trace_observation"] == "a commit names fast-login"
    assert record["state"] == "candidate"
    assert record["closed"] is None


def test_a_commit_naming_an_active_change_with_open_tasks_stays_open(tmp_path):
    repo = make_repo(tmp_path, "acme-app")
    add_change(repo, "fast-login", [(False, "1.1")])
    commit_at(repo, "work on fast-login", after_now())
    ledger = ledger_with(rec("work in fast-login"))
    run_check(ledger, repo)
    record = ledger["threads"]["t1"]
    assert record["trace_result"] == "still-open"       # open wins over the hint
    assert record["trace_observation"] == "fast-login has 1 open task(s)"
    assert record["state"] == "candidate"


def test_a_hyphenless_change_name_in_free_text_is_not_recognised(tmp_path):
    """An archived change named ``relay`` and the trace ``relay fix``: an
    ordinary word of the trace is not a change named — a hyphenless name
    counts only inside backticks (D9b), or the free word closes real work."""
    repo = make_repo(tmp_path, "acme-app")
    archive = repo / "openspec" / "changes" / "archive"
    archive.mkdir(parents=True)
    (archive / "2099-01-01-relay").mkdir()
    ledger = ledger_with(rec("relay fix"))
    run_check(ledger, repo)
    record = ledger["threads"]["t1"]
    assert record["trace_result"] == "no-trace"         # relay was never named
    assert record["state"] == "candidate"


def test_a_hyphenless_change_name_in_backticks_is_recognised(tmp_path):
    repo = make_repo(tmp_path, "acme-app")
    archive = repo / "openspec" / "changes" / "archive"
    archive.mkdir(parents=True)
    (archive / "2099-01-01-relay").mkdir()
    ledger = ledger_with(rec("see `relay` done"))
    run_check(ledger, repo)
    record = ledger["threads"]["t1"]
    assert record["trace_result"] == "closed"
    assert record["trace_observation"] == "change relay archived"


def test_an_unlistable_changes_directory_makes_every_record_unreadable(tmp_path):
    """``openspec/changes`` that exists but cannot be listed (here: it is a
    regular file): nothing closes on a partial view — every checked record of
    the project reads change-unreadable, even one whose trace names a file."""
    repo = make_repo(tmp_path, "acme-app")
    (repo / "src").mkdir()
    (repo / "src" / "app.py").write_text("x\n", encoding="utf-8")
    changes = repo / "openspec" / "changes"
    changes.parent.mkdir(parents=True, exist_ok=True)
    changes.write_text("not a directory\n", encoding="utf-8")
    ledger = ledger_with(rec("fix for B-12", tid="t1"), rec("left in src/app.py", tid="t2"))
    counts = run_check(ledger, repo)
    for tid in ("t1", "t2"):
        record = ledger["threads"][tid]
        assert record["trace_result"] == "unreadable"
        assert record["trace_observation"] == "unreadable: change-unreadable"
        assert record["state"] == "candidate"
    assert counts["unreadable"] == 2


def test_an_unlistable_archive_directory_makes_records_unreadable(tmp_path):
    repo = make_repo(tmp_path, "acme-app")
    archive = repo / "openspec" / "changes" / "archive"
    archive.mkdir(parents=True)
    ledger = ledger_with(rec("work in fast-login"))
    archive.chmod(0o000)
    try:
        run_check(ledger, repo)
    finally:
        archive.chmod(0o755)
    record = ledger["threads"]["t1"]
    assert record["trace_result"] == "unreadable"
    assert record["trace_observation"] == "unreadable: change-unreadable"


def write_register_text(repo: Path, text: str) -> Path:
    path = repo / "openspec" / "bugs" / "README.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_a_register_without_id_shaped_headings_is_shape_not_recognised(tmp_path):
    """A foreign README whose headings are not bug ids (``### Format``) is not
    a register: a bug-id-shaped token then reads shape-not-recognised instead
    of falling through to the commits, where it would close."""
    repo = make_repo(tmp_path, "acme-app")
    write_register_text(repo, "# Notes\n\n### Format\n- **state:** fixed\n\n"
                              "### Open bugs\n- **state:** fixed\n")
    ledger = ledger_with(rec("fix for B-12"))
    run_check(ledger, repo)
    record = ledger["threads"]["t1"]
    assert record["trace_result"] == "unreadable"
    assert record["trace_observation"] == "unreadable: shape-not-recognised"
    assert record["state"] == "candidate"


def test_a_duplicate_register_entry_id_is_shape_not_recognised(tmp_path):
    """The same id under two headings is ambiguous: it reads
    shape-not-recognised, whichever state line came first — keeping the first
    would close on a half-read register."""
    repo = make_repo(tmp_path, "acme-app")
    write_register_text(repo, "### B-12 — one\n- **state:** fixed\n\n"
                              "### B-12 — two\n- **state:** open\n")
    ledger = ledger_with(rec("fix for B-12"))
    run_check(ledger, repo)
    record = ledger["threads"]["t1"]
    assert record["trace_result"] == "unreadable"
    assert record["trace_observation"] == "unreadable: shape-not-recognised"
    assert record["state"] == "candidate"


def test_a_dotted_number_without_the_word_task_is_not_a_task_number(tmp_path):
    """``fast-login adds 5.2 s latency``: a dotted number is a task number only
    after the word task/tasks — otherwise a measurement closes real work
    through a ticked task while another task is open."""
    repo = make_repo(tmp_path, "acme-app")
    add_change(repo, "fast-login", [(True, "5.2"), (False, "1.1")])
    ledger = ledger_with(rec("fast-login adds 5.2 s latency"))
    run_check(ledger, repo)
    record = ledger["threads"]["t1"]
    assert record["trace_result"] == "still-open"
    assert record["trace_observation"] == "fast-login has 1 open task(s)"
    assert record["state"] == "candidate"


def test_numbers_listed_after_tasks_are_all_task_numbers(tmp_path):
    """``tasks 5.2, 5.3 and 6.1`` names all three: an open one in the list is
    still-open, not hidden behind the first number's tick."""
    repo = make_repo(tmp_path, "acme-app")
    add_change(repo, "fast-login", [(True, "5.2"), (True, "5.3"), (False, "6.1")])
    ledger = ledger_with(rec("tasks 5.2, 5.3 and 6.1 of fast-login"))
    run_check(ledger, repo)
    record = ledger["threads"]["t1"]
    assert record["trace_result"] == "still-open"
    assert record["trace_observation"] == "task 6.1 open"


def test_a_number_glued_to_the_word_task_is_not_a_task_number(tmp_path):
    repo = make_repo(tmp_path, "acme-app")
    add_change(repo, "fast-login", [(True, "5.2"), (False, "1.1")])
    ledger = ledger_with(rec("fast-login task5.2 done"))
    run_check(ledger, repo)
    record = ledger["threads"]["t1"]
    assert record["trace_result"] == "still-open"       # the aggregate reading


def test_a_nul_byte_in_one_trace_does_not_blind_the_project(tmp_path):
    """A hostile trace token must not abort the whole project's check: the
    record that carries it still gets a result, and the others still run."""
    repo = make_repo(tmp_path, "acme-app")
    write_register(repo, {"B-12": "fixed"})
    ledger = ledger_with(rec("see src/app\x00.py and fix for B-12", tid="t1"),
                         rec("fix for B-12", tid="t2"))
    counts = run_check(ledger, repo)
    assert ledger["threads"]["t2"]["state"] == "closed"  # t2 closed normally
    assert counts["unreadable"] == 0                     # no record was blinded
    assert ledger["threads"]["t1"]["trace_result"]       # t1 answered, not crashed


def test_a_symlink_loop_in_a_trace_token_does_not_blind_the_project(tmp_path):
    repo = make_repo(tmp_path, "acme-app")
    write_register(repo, {"B-12": "fixed"})
    loop_a = tmp_path / "loop-a"
    loop_b = tmp_path / "loop-b"
    loop_a.symlink_to(loop_b)
    loop_b.symlink_to(loop_a)
    ledger = ledger_with(rec(f"see {loop_a.name}/x and fix for B-12", tid="t1"),
                         rec("fix for B-12", tid="t2"))
    counts = run_check(ledger, repo)
    assert counts["unreadable"] == 0
    assert ledger["threads"]["t1"]["trace_result"] == "closed"   # B-12 read anyway


def test_a_later_record_reopened_by_the_check_gets_its_snooze_back(tmp_path):
    """A `later` record closed by the check and reopened later must return as
    `later` with its date — popping the date on close and forgetting it on
    reopen turned the owner's snooze into an open thread."""
    repo = make_repo(tmp_path, "acme-app")
    change = add_change(repo, "fast-login", [(True, "5.2")])
    ledger = ledger_with(rec("task 5.2 of fast-login", state="later",
                             later_until="2035-01-01"))
    run_check(ledger, repo)
    first = ledger["threads"]["t1"]
    assert first["state"] == "closed"
    assert first["closed"]["was"] == "later"
    assert first["closed"]["was_later_until"] == "2035-01-01"
    assert "later_until" not in first
    (change / "tasks.md").write_text("- [ ] 5.2 work\n", encoding="utf-8")
    counts = run_check(ledger, repo)
    again = ledger["threads"]["t1"]
    assert again["state"] == "later"
    assert again["later_until"] == "2035-01-01"
    assert again["closed"] is None
    assert counts["reopened"] == 1


def test_an_unrecognised_was_value_reopens_to_candidate(tmp_path):
    repo = make_repo(tmp_path, "acme-app")
    add_change(repo, "fast-login", [(False, "5.2")])    # unticked: reads still-open
    stale = rec("task 5.2 of fast-login", state="closed",
                closed={"kind": "by-trace", "by": "trace-check", "at": NOW,
                        "evidence": "x", "was": "weird"})
    ledger = ledger_with(stale)
    counts = run_check(ledger, repo)
    record = ledger["threads"]["t1"]
    assert record["state"] == "candidate"               # not "weird"
    assert record["closed"] is None
    assert record["later_until"] is None
    assert counts["reopened"] == 1


def test_a_source_owned_record_with_a_trace_is_not_checked(tmp_path):
    """The check reads only records the finder stored (source ``found``): a
    source-owned record with trace text is never read, never changed — two
    writers closing and reopening one record would flap every scan."""
    repo = make_repo(tmp_path, "acme-app")
    archive = repo / "openspec" / "changes" / "archive"
    archive.mkdir(parents=True)
    (archive / "2026-12-07-fast-login").mkdir()
    owned = rec("work in fast-login", state="open", tid="t1")
    owned["source"] = "change"
    before = json.dumps(owned, sort_keys=True)
    ledger = ledger_with(owned)
    counts = run_check(ledger, repo)
    assert json.dumps(ledger["threads"]["t1"], sort_keys=True) == before
    assert counts["checked"] == 0


def test_a_symlinked_change_directory_outside_the_project_is_unreadable(tmp_path):
    """A change directory (or tasks.md) reached through a symlink that leaves
    the project is not read: it reads change-unreadable instead of closing on
    a task list that lives outside the project."""
    repo = make_repo(tmp_path, "acme-app")
    outside = tmp_path / "outside-change"
    outside.mkdir()
    (outside / "tasks.md").write_text("- [x] 1.1 done\n", encoding="utf-8")
    changes = repo / "openspec" / "changes"
    changes.mkdir(parents=True)
    (changes / "fast-login").symlink_to(outside)
    ledger = ledger_with(rec("work in fast-login"))
    run_check(ledger, repo)
    record = ledger["threads"]["t1"]
    assert record["trace_result"] == "unreadable"
    assert record["trace_observation"] == "unreadable: change-unreadable"
    assert record["state"] == "candidate"


def test_a_stale_close_on_an_open_record_is_not_reopened(tmp_path):
    """``mine`` requires state == closed: an open record carrying a stale
    closed dict of this check must not have its state overwritten by a
    reopen."""
    repo = make_repo(tmp_path, "acme-app")
    add_change(repo, "fast-login", [(False, "5.2")])
    stale = rec("task 5.2 of fast-login", state="open",
                closed={"kind": "by-trace", "by": "trace-check", "at": NOW,
                        "evidence": "x", "was": "candidate"})
    ledger = ledger_with(stale)
    counts = run_check(ledger, repo)
    record = ledger["threads"]["t1"]
    assert record["state"] == "open"                    # untouched by the reopen
    assert record["closed"]["by"] == "trace-check"      # the stale dict survives
    assert counts["reopened"] == 0


def test_a_state_of_fragments_like_fix_ed_does_not_close(tmp_path):
    """``fix ed`` must not close: stripping ALL whitespace glued the fragments
    into ``fixed``. Only the first word, exactly fixed or closed, closes."""
    repo = make_repo(tmp_path, "acme-app")
    write_register(repo, {"B-12": "fix ed"})
    ledger = ledger_with(rec("fix for B-12"))
    run_check(ledger, repo)
    record = ledger["threads"]["t1"]
    assert record["trace_result"] == "still-open"
    assert record["trace_observation"] == "register entry B-12 open"
    assert record["state"] == "candidate"


def test_a_state_whose_first_word_is_longer_than_fixed_does_not_close(tmp_path):
    repo = make_repo(tmp_path, "acme-app")
    write_register(repo, {"B-12": "fixedly in progress"})
    ledger = ledger_with(rec("fix for B-12"))
    run_check(ledger, repo)
    record = ledger["threads"]["t1"]
    assert record["trace_result"] == "still-open"
    assert record["state"] == "candidate"


def test_a_state_of_fixed_with_punctuation_closes(tmp_path):
    repo = make_repo(tmp_path, "acme-app")
    write_register(repo, {"B-12": "Fixed."})
    ledger = ledger_with(rec("fix for B-12"))
    run_check(ledger, repo)
    record = ledger["threads"]["t1"]
    assert record["trace_result"] == "closed"
    assert record["state"] == "closed"


def test_a_trace_is_capped_at_2000_characters(tmp_path):
    """A model-written trace is cut before any pattern runs: a name past the
    cap is not read (and a long digit run cannot stall the scan)."""
    repo = make_repo(tmp_path, "acme-app")
    write_register(repo, {"B-12": "open"})
    trace = ("word " * 500) + " and then fix for B-12" + ("1" * 4000)
    ledger = ledger_with(rec(trace))
    run_check(ledger, repo)
    record = ledger["threads"]["t1"]
    assert record["trace_result"] == "no-trace"         # B-12 sat beyond the cap


def test_git_is_not_called_when_no_record_needs_a_commit_reading(tmp_path):
    """A trace that names nothing and holds no hintable word needs no commits:
    git is not called at all — one old record must not open a git window for
    every record of the project."""
    repo = make_repo(tmp_path, "acme-app")
    (repo / "src").mkdir()
    (repo / "src" / "app.py").write_text("x\n", encoding="utf-8")
    calls = []

    def counting_git(args, cwd):
        calls.append(list(args))
        return _run_git(args, cwd)

    counts = run_check(ledger_with(rec("src/app.py")), repo, git=counting_git)
    assert counts["hint"] == 1                          # the file hint
    assert calls == []                                  # but no git was run


def test_a_file_only_trace_under_a_git_failure_is_a_hint_not_unreadable(tmp_path):
    """A record that could at most hint on a file is not made unreadable by a
    git failure: the commit reading was never needed for it."""
    repo = make_repo(tmp_path, "acme-app")
    (repo / "src").mkdir()
    (repo / "src" / "app.py").write_text("x\n", encoding="utf-8")
    broken = lambda args, cwd: (124, "", "git-failed")  # noqa: E731
    ledger = ledger_with(rec("src/app.py"))
    run_check(ledger, repo, git=broken)
    record = ledger["threads"]["t1"]
    assert record["trace_result"] == "hint"
    assert record["trace_observation"] == "src/app.py exists"
    assert record["state"] == "candidate"


def _staged_git(root: Path, *, log_code=0, log_reason=None, ref_ok=True):
    """A runner that answers the ref-resolution calls itself and fails exactly
    where a test wants: at the git log, or while resolving the ref."""
    root = Path(root).resolve()

    def runner(args, cwd):
        if args[:2] == ["rev-parse", "--show-toplevel"]:
            return 0, f"{root}\n", None
        if args[0] == "symbolic-ref":
            return 1, "", None                          # no origin: fine
        if args[:3] == ["rev-parse", "--verify", "--quiet"]:
            return (0, "refs/heads/main\n", None) if ref_ok else (128, "", None)
        if args[0] == "log":
            return log_code, "", log_reason
        return _run_git(args, cwd)

    return runner


def test_a_git_log_failure_is_unreadable_git_failed(tmp_path):
    """rev-parse and the ref resolve, the log itself fails: the reason is
    git-failed, and a record that would otherwise close stays open."""
    repo = make_repo(tmp_path, "acme-app")
    write_register(repo, {"B-01": "open"})              # B-47 has no entry
    ledger = ledger_with(rec("fix for B-47"))
    run_check(ledger, repo, git=_staged_git(repo, log_code=128))
    record = ledger["threads"]["t1"]
    assert record["trace_result"] == "unreadable"
    assert record["trace_observation"] == "unreadable: git-failed"
    assert record["state"] == "candidate"


def test_a_ref_resolution_failure_is_unreadable(tmp_path):
    """The ref cannot be resolved (every rev-parse --verify fails): the reason
    is git-failed, not a crash and not a silent empty commit list."""
    repo = make_repo(tmp_path, "acme-app")
    write_register(repo, {"B-01": "open"})
    ledger = ledger_with(rec("fix for B-47"))
    run_check(ledger, repo, git=_staged_git(repo, ref_ok=False))
    record = ledger["threads"]["t1"]
    assert record["trace_result"] == "unreadable"
    assert record["trace_observation"] == "unreadable: git-failed"


def test_a_change_only_trace_under_a_git_failure_is_unreadable(tmp_path):
    repo = make_repo(tmp_path, "acme-app")
    change = repo / "openspec" / "changes" / "fast-login"
    change.mkdir(parents=True)
    (change / "proposal.md").write_text("x\n", encoding="utf-8")
    broken = lambda args, cwd: (124, "", "timeout")     # noqa: E731
    ledger = ledger_with(rec("work in fast-login"))
    run_check(ledger, repo, git=broken)
    record = ledger["threads"]["t1"]
    assert record["trace_result"] == "unreadable"
    assert record["trace_observation"] == "unreadable: timeout"
    assert record["state"] == "candidate"


def test_a_bug_id_that_is_a_prefix_of_another_in_a_subject_does_not_close(tmp_path):
    """``B-47`` must not match the ``B-471`` in a subject: the whole-token
    check has to hold inside commit subjects too."""
    repo = make_repo(tmp_path, "acme-app")
    write_register(repo, {"B-01": "open"})
    commit_at(repo, "fix B-471 as well", after_now())
    ledger = ledger_with(rec("fix for B-47"))
    run_check(ledger, repo)
    record = ledger["threads"]["t1"]
    assert record["trace_result"] == "no-trace"
    assert record["state"] == "candidate"


def test_an_absolute_bug_register_path_outside_the_project_is_refused(tmp_path):
    repo = make_repo(tmp_path, "acme-app")
    outside = tmp_path / "outside.md"
    outside.write_text("### B-12 — a defect\n- **state:** fixed\n", encoding="utf-8")
    ledger = ledger_with(rec("fix for B-12"))
    run_check(ledger, repo, get=Store({"threads.bug_register": str(outside)}))
    record = ledger["threads"]["t1"]
    assert record["trace_result"] == "unreadable"
    assert record["trace_observation"] == "unreadable: shape-not-recognised"
    assert record["state"] == "candidate"


def test_a_symlinked_bug_register_outside_the_project_is_refused(tmp_path):
    repo = make_repo(tmp_path, "acme-app")
    outside = tmp_path / "outside.md"
    outside.write_text("### B-12 — a defect\n- **state:** fixed\n", encoding="utf-8")
    inside = repo / "docs" / "register.md"
    inside.parent.mkdir(parents=True)
    inside.symlink_to(outside)
    ledger = ledger_with(rec("fix for B-12"))
    run_check(ledger, repo, get=Store({"threads.bug_register": "docs/register.md"}))
    record = ledger["threads"]["t1"]
    assert record["trace_result"] == "unreadable"
    assert record["trace_observation"] == "unreadable: shape-not-recognised"
    assert record["state"] == "candidate"


# --------------------------------------------------------------------------- #
# second review round, fixed by hand (2026-12-07) — every one a CLOSE that must not happen
# --------------------------------------------------------------------------- #

_T = 1_800_000_000.0          # the reference time of these tests


def _facts2(root, active=(), archived=(), register=None, register_text="",
            archived_dates=None, state=None):
    import types
    return types.SimpleNamespace(
        root=root.resolve(), active=set(active), archived=set(archived),
        register=dict(register or {}), register_duplicates=set(),
        register_state=state or ("ok" if register else "missing"),
        register_text=register_text, archived_dates=dict(archived_dates or {}))


def _tasks2(root, name, text):
    folder = root / "openspec" / "changes" / name
    folder.mkdir(parents=True)
    (folder / "tasks.md").write_text(text)


def _run2(trace, facts, commits=(), ref=_T):
    from set_orch.threads import trace as _trace
    return _trace._analyse(trace, ref, facts, list(commits), None)


def test_a_sentence_final_dot_does_not_drop_the_last_task_of_a_list(tmp_path):
    """Wrong pattern: `tasks 5.2 and 5.3.` read only 5.2 and closed on its tick."""
    _tasks2(tmp_path, "fast-login", "- [x] 5.2 a\n- [ ] 5.3 b\n")
    facts = _facts2(tmp_path, active=["fast-login"])
    assert _run2("fast-login tasks 5.2 and 5.3.", facts)[0] == "still-open"


def test_a_task_range_the_parser_cannot_read_does_not_close_on_its_first_number(tmp_path):
    _tasks2(tmp_path, "fast-login", "- [x] 5.2 a\n- [ ] 5.3 b\n- [ ] 5.4 c\n")
    facts = _facts2(tmp_path, active=["fast-login"])
    assert _run2("fast-login tasks 5.2-5.4", facts)[0] == "unreadable"
    assert _run2("fast-login tasks 5.2 to 5.4", facts)[0] == "unreadable"
    assert _run2("fast-login task 5.2", facts) == ("closed", "task 5.2 ticked")   # the control


def test_a_token_like_utf_8_is_not_a_bug_id_a_commit_can_close(tmp_path):
    facts = _facts2(tmp_path, register={"B-12": "open"}, register_text="### B-12 — x\n")
    commits = [(_T + 10, "abc1234", "switch the reader to utf-8")]
    assert _run2("the utf-8 handling of the reader", facts, commits)[0] != "closed"
    commits = [(_T + 10, "abc1234", "sha-256 for the digest, tier-1 only")]
    assert _run2("use sha-256 in tier-1", facts, commits)[0] != "closed"


def test_a_lower_case_bug_id_reads_the_register_entry_instead_of_closing_on_a_commit(tmp_path):
    facts = _facts2(tmp_path, register={"B-12": "open"}, register_text="### B-12 — x\n")
    commits = [(_T + 10, "abc1234", "more notes on b-12")]
    assert _run2("b-12 follow-up", facts, commits) == ("still-open", "register entry B-12 open")


def test_an_id_the_register_mentions_outside_an_entry_heading_is_not_absent(tmp_path):
    text = "### B-12 — x\n- **state:** open\n\n### Bug B-13 in another shape\n- **state:** open\n"
    facts = _facts2(tmp_path, register={"B-12": "open"}, register_text=text)
    assert _run2("B-13", facts, [(_T + 10, "abc1234", "fix B-13")])[0] == "unreadable"
    # the control: an id of the register's shape that it names nowhere closes on the commit
    assert _run2("B-99", facts, [(_T + 10, "abc1234", "fix B-99")]) \
        == ("closed", "commit abc1234 names B-99")


def test_a_state_that_starts_with_fixed_but_takes_it_back_does_not_close():
    from set_orch.threads import trace as _trace
    for text in ("fixed-pending", "fixed_x", "fixed (partially)", "closed, reopened 2026-12-01",
                 "fixed — reverted in abc", "fixedish", "closed/open"):
        assert _trace._state_closes(text) is False, text
    for text in ("fixed", "**closed** 2026-11-23 — implemented in abc", "closed (`abc1234`)",
                 "Fixed.", "closed: see the commit"):
        assert _trace._state_closes(text) is True, text


def test_a_task_number_written_twice_is_ticked_only_when_both_lines_are(tmp_path):
    _tasks2(tmp_path, "fast-login", "- [ ] 5.2 the real one\n- [x] 5.2 a copy\n")
    facts = _facts2(tmp_path, active=["fast-login"])
    assert _run2("fast-login task 5.2", facts) == ("still-open", "task 5.2 open")


def test_an_archive_of_the_same_day_or_earlier_is_a_hint_and_a_later_one_closes(tmp_path):
    import time as _time
    day = _time.strftime("%Y-%m-%d", _time.localtime(_T))
    later = _time.strftime("%Y-%m-%d", _time.localtime(_T + 2 * 86400))
    earlier = _time.strftime("%Y-%m-%d", _time.localtime(_T - 5 * 86400))
    for date, expected in ((day, "hint"), (earlier, "hint"), (later, "closed")):
        facts = _facts2(tmp_path, archived=["fast-login"], archived_dates={"fast-login": date})
        assert _run2("archive fast-login", facts)[0] == expected, date


def test_the_reference_time_is_the_end_of_the_session_not_the_night_it_was_read():
    """Wrong pattern: measured against first_seen (the night the finder ran), the
    commit or archive that finished the work between the session and that night was
    'before' and closed nothing."""
    from set_orch.threads import trace as _trace
    assert _trace._reference_of({"session_end": _T, "first_seen": _T + 5 * 86400}) == _T
    assert _trace._reference_of({"first_seen": _T}) == _T
    assert _trace._reference_of({"session_end": "soon", "first_seen": _T}) == _T
    assert _trace._reference_of({"session_end": float("inf")}) is None
    assert _trace._reference_of({"first_seen": 10 ** 400}) is None


def test_the_cap_does_not_cut_a_token_into_a_different_token():
    from set_orch.threads import trace as _trace
    text = "x " * 998 + "B-123456 and more"
    capped = _trace._cap(text)
    assert len(text) > _trace._TRACE_CAP and "B-12" not in capped
    assert _trace._cap("short trace") == "short trace"


def test_every_checkbox_form_counts_and_anything_but_x_is_unticked():
    from set_orch.threads import trace as _trace
    assert _trace._checkbox_counts("+ [ ] a\n1. [ ] b\n- [~] c\n- [x] d\n2) [X] e\n") == (2, 3)


def test_a_candidate_carries_the_end_of_its_session(tmp_path):
    from set_orch.threads import finder as _finder, ledger as _ledger
    state = tmp_path / "state"
    state.mkdir(mode=0o700)
    cand = {"session": "s1", "title": "zebra", "state": "never-started",
            "quote": "finish the zebra rollout tonight", "trace": ""}
    assert _finder._store(state, "pk", "acme-app", "m", 100.0, [cand],
                          session_ends={"s1": 55.0})[0] == "ok"
    records = list(_ledger.load_ledger(state, "pk")["threads"].values())
    assert len(records) == 1 and records[0]["session_end"] == 55.0
