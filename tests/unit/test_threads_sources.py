"""The five sources: real temporary git repositories and real transcript fixtures.

The change source runs against `git init` repositories (isolated from the machine's git
config); the handoff and session sources run against `.jsonl` transcript fixtures in a
fake session store, reduced through the real transcripts reader; close and request run
against plain store dicts. Every wrong pattern the research measured is held here.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from set_orch.threads import ledger as th
from set_orch.threads import transcripts
from set_orch.threads.cli import _run_git
from set_orch.threads.sources import STORE_UNREADABLE, Ctx, Finding
from set_orch.threads.sources import change as src_change
from set_orch.threads.sources import close as src_close
from set_orch.threads.sources import handoff as src_handoff
from set_orch.threads.sources import mandate as src_mandate
from set_orch.threads.sources import request as src_request
from set_orch.threads.sources import session as src_session

NOW = time.time()


@pytest.fixture(autouse=True)
def _isolated_git(monkeypatch):
    """git never sees the machine's config — in the helpers nor in the runner under
    test (whose env is copied from os.environ)."""
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")


class Store(dict):
    def __call__(self, key, project=None, default=None):
        return dict.get(self, key, default)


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


def tasks_md(ticked: int, open_count: int) -> str:
    return "".join("- [x] done\n" for _ in range(ticked)) + \
           "".join("- [ ] todo\n" for _ in range(open_count))


def add_change(repo: Path, name: str, ticked: int, open_count: int,
               days_ago: float = 20.5, commit: bool = True) -> Path:
    """The default 20.5 days keeps `int(age) == 20` in titles stable against the
    seconds between the module's NOW and this test's git commit."""
    change = repo / "openspec" / "changes" / name
    change.mkdir(parents=True)
    (change / "tasks.md").write_text(tasks_md(ticked, open_count), encoding="utf-8")
    if commit:
        when = (datetime.now() - timedelta(days=days_ago)).strftime("%Y-%m-%dT%H:%M:%S")
        g(repo, "add", "-A")
        g(repo, "commit", "-m", f"change {name}", when=when)
    return change


def ctx(tmp_path: Path, *, facts=None, get=None, git=None, close_data=None,
        engagements=None, mandates=None, now=None) -> Ctx:
    return Ctx(
        get=get if get is not None else Store(),
        git=git if git is not None else _run_git,
        now=now or (lambda: NOW),
        facts=facts if callable(facts) else (lambda: facts or []),
        close_data=close_data,
        engagements=engagements,
        mandates=mandates)


COLLECT = {"change": src_change.collect, "handoff": src_handoff.collect,
           "close": src_close.collect, "mandate": src_mandate.collect,
           "request": src_request.collect, "session": src_session.collect}


def run_source(ledger: dict, source: str, path: Path, project: str, context: Ctx,
               pkey: str = "abc123def4567890"):
    """One source against one ledger, the way the scan drives it."""
    open_threads = th.open_threads_of(ledger, source)
    result = COLLECT[source](path, project, open_threads, context)
    ledger.setdefault("sources", {})[source] = {"state": result.state, "at": NOW}
    if result.state == "read":
        th.merge_source(ledger, source, result.findings, result.evidence, pkey, project, NOW)
    return result


# --------------------------------------------------------------------------- #
# transcript fixtures
# --------------------------------------------------------------------------- #

def days_ago_iso(days: float) -> str:
    # UTC on both sides: the record's timestamp parses back as UTC, so the age the
    # source measures is exactly `days`, whatever the machine's local timezone.
    return (datetime.fromtimestamp(NOW, tz=timezone.utc) - timedelta(days=days)) \
        .strftime("%Y-%m-%dT%H:%M:%S.000Z")


def r_user(text: str, days: float, source="typed") -> dict:
    record = {"type": "user", "timestamp": days_ago_iso(days),
              "message": {"role": "user", "content": text}}
    if source is not None:
        record["promptSource"] = source
    return record


def r_assistant_text(text: str, days: float) -> dict:
    return {"type": "assistant", "timestamp": days_ago_iso(days),
            "message": {"role": "assistant", "content": [{"type": "text", "text": text}]}}


def r_tool_use(name: str, tool_input: dict, days: float, tool_id: str = "t1") -> dict:
    return {"type": "assistant", "timestamp": days_ago_iso(days),
            "message": {"role": "assistant", "content": [
                {"type": "tool_use", "id": tool_id, "name": name, "input": tool_input}]}}


def r_tool_result(text: str, days: float, tool_id: str = "t1") -> dict:
    return {"type": "user", "timestamp": days_ago_iso(days),
            "message": {"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": tool_id, "content": text}]}}


def r_attachment(text: str, days: float) -> dict:
    return {"type": "attachment", "timestamp": days_ago_iso(days),
            "message": {"role": "user", "content": text}}


def write_transcript(sessions: Path, project: Path, name: str, records) -> Path:
    directory = sessions / transcripts.session_slug(project)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{name}.jsonl"
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records),
                    encoding="utf-8")
    return path


def facts_of(tmp_path: Path, sessions: Path, project: Path):
    return lambda: transcripts.read_facts(tmp_path / "threads", project, sessions, NOW)


HANDOFF_ID = "0726-3f9a"
HANDOFF_FILE = f"{HANDOFF_ID}--fix-login.md"
HANDOFF_HEADER_LINE = "HANDOFF: fix-login — 2026-07-26   ·   ID: 0726-3f9a"


def write_handoff(project: Path, slug_file: str = HANDOFF_FILE, days: float = 5.0) -> Path:
    directory = project / ".set" / "handoff"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / slug_file
    path.write_text(f"# {HANDOFF_HEADER_LINE}\n\n## State\n- mid work\n", encoding="utf-8")
    stamp = NOW - days * 86400
    os.utime(path, (stamp, stamp))
    return path


# --------------------------------------------------------------------------- #
# source change
# --------------------------------------------------------------------------- #

def test_ac1_a_change_with_open_tasks_and_no_recent_commit(tmp_path):
    repo = make_repo(tmp_path, "acme-app")
    # 20.5, not 20: `now` is the module's import-time NOW, so any delay between
    # import and this test's git commit truncates an exact-20-day age to 19 —
    # the same trap the CLI tests' helper documents.
    add_change(repo, "fast-login", ticked=15, open_count=1, days_ago=20.5)
    result = src_change.collect(repo.resolve(), "acme-app", {}, ctx(tmp_path))
    assert result.state == "read" and len(result.findings) == 1
    finding = result.findings[0]
    assert finding.source_key == "fast-login"
    assert finding.title == "fast-login: 15 of 16 tasks, no commit for 20 days"
    assert finding.pointer == "openspec/changes/fast-login/tasks.md"
    assert finding.pointer_kind == "file"


def test_ac2_uncommitted_work_is_activity_now(tmp_path):
    repo = make_repo(tmp_path, "acme-app")
    change = add_change(repo, "fast-login", ticked=2, open_count=3, days_ago=20)
    (change / "tasks.md").write_text(tasks_md(2, 4), encoding="utf-8")   # uncommitted edit
    result = src_change.collect(repo.resolve(), "acme-app", {}, ctx(tmp_path))
    assert result.state == "read" and result.findings == []


def test_a_change_with_only_untracked_files_is_active_now(tmp_path):
    repo = make_repo(tmp_path, "acme-app")
    add_change(repo, "never-committed", ticked=0, open_count=2, commit=False)
    result = src_change.collect(repo.resolve(), "acme-app", {}, ctx(tmp_path))
    assert result.findings == []


def test_a_recent_commit_or_a_fresh_change_is_not_stale(tmp_path):
    repo = make_repo(tmp_path, "acme-app")
    add_change(repo, "fresh-change", ticked=1, open_count=1, days_ago=2)
    add_change(repo, "all-ticked", ticked=4, open_count=0, days_ago=20)
    add_change(repo, "stale-one", ticked=1, open_count=1, days_ago=20)
    result = src_change.collect(repo.resolve(), "acme-app", {}, ctx(tmp_path))
    assert [f.source_key for f in result.findings] == ["stale-one"]


def test_archived_changes_are_not_enumerated(tmp_path):
    repo = make_repo(tmp_path, "acme-app")
    add_change(repo, "old-one", ticked=1, open_count=1, days_ago=20)
    (repo / "openspec" / "changes" / "archive").mkdir(parents=True)
    g(repo, "mv", "openspec/changes/old-one", "openspec/changes/archive/old-one")
    g(repo, "commit", "-m", "archive old-one")
    result = src_change.collect(repo.resolve(), "acme-app", {}, ctx(tmp_path))
    assert result.findings == []


def test_stale_days_setting_moves_the_threshold(tmp_path):
    repo = make_repo(tmp_path, "acme-app")
    add_change(repo, "fast-login", ticked=1, open_count=1, days_ago=20)
    strict = ctx(tmp_path, get=Store({"threads.stale_days": "30"}))
    assert src_change.collect(repo.resolve(), "acme-app", {}, strict).findings == []
    loose = ctx(tmp_path, get=Store({"threads.stale_days": "7"}))
    assert len(src_change.collect(repo.resolve(), "acme-app", {}, loose).findings) == 1


def test_ac10_evidence_when_the_change_was_archived(tmp_path):
    repo = make_repo(tmp_path, "acme-app")
    add_change(repo, "fast-login", ticked=1, open_count=1, days_ago=20)
    path = repo.resolve()
    ledger = th.load_ledger(tmp_path / "threads", "pk")
    run_source(ledger, "change", path, "acme-app", ctx(tmp_path))
    (repo / "openspec" / "changes" / "archive").mkdir(parents=True)
    g(repo, "mv", "openspec/changes/fast-login", "openspec/changes/archive/fast-login")
    g(repo, "commit", "-m", "archive fast-login")
    result = run_source(ledger, "change", path, "acme-app", ctx(tmp_path))
    assert result.evidence == {"fast-login": "change archived"}
    (rec,) = ledger["threads"].values()
    assert rec["state"] == "closed"
    assert rec["closed"] == {"kind": "by-trace", "at": NOW, "evidence": "change archived"}


def test_evidence_when_every_task_is_ticked(tmp_path):
    repo = make_repo(tmp_path, "acme-app")
    change = add_change(repo, "fast-login", ticked=1, open_count=1, days_ago=20)
    path = repo.resolve()
    ledger = th.load_ledger(tmp_path / "threads", "pk")
    run_source(ledger, "change", path, "acme-app", ctx(tmp_path))
    (change / "tasks.md").write_text(tasks_md(2, 0), encoding="utf-8")
    g(repo, "add", "-A")
    g(repo, "commit", "-m", "tick the last task")
    result = run_source(ledger, "change", path, "acme-app", ctx(tmp_path))
    assert result.evidence == {"fast-login": "every task is ticked"}


def test_evidence_when_a_commit_touched_the_change(tmp_path):
    repo = make_repo(tmp_path, "acme-app")
    change = add_change(repo, "fast-login", ticked=1, open_count=1, days_ago=20)
    path = repo.resolve()
    ledger = th.load_ledger(tmp_path / "threads", "pk")
    run_source(ledger, "change", path, "acme-app", ctx(tmp_path))
    (change / "notes.md").write_text("progress\n", encoding="utf-8")
    g(repo, "add", "-A")
    g(repo, "commit", "-m", "notes")
    result = run_source(ledger, "change", path, "acme-app", ctx(tmp_path))
    assert result.evidence == {"fast-login": "a commit touched the change"}


@pytest.mark.parametrize("reason", ["timeout", "git-failed"])
def test_ac7_a_git_failure_keeps_the_threads_open(tmp_path, reason):
    repo = make_repo(tmp_path, "acme-app")
    add_change(repo, "fast-login", ticked=1, open_count=1, days_ago=20)
    path = repo.resolve()
    ledger = th.load_ledger(tmp_path / "threads", "pk")
    run_source(ledger, "change", path, "acme-app", ctx(tmp_path))
    broken = ctx(tmp_path, git=lambda args, cwd: (124, "", reason))
    result = run_source(ledger, "change", path, "acme-app", broken)
    assert result.state == f"unreadable:{reason}"
    assert result.findings == [] and result.evidence == {}
    (rec,) = ledger["threads"].values()
    assert rec["state"] == "open"                    # an unreadable source closed nothing


def test_missing_and_not_a_repository(tmp_path):
    missing = tmp_path / "gone"
    result = src_change.collect(missing, "acme-app", {}, ctx(tmp_path))
    assert result.state == "unreadable:missing"
    plain = tmp_path / "plain"
    (plain / "openspec" / "changes" / "x").mkdir(parents=True)
    (plain / "openspec" / "changes" / "x" / "tasks.md").write_text("- [ ] one\n")
    result = src_change.collect(plain, "acme-app", {}, ctx(tmp_path))
    assert result.state == "unreadable:not-a-repository"


def test_a_subdirectory_of_a_repository_is_not_the_project(tmp_path):
    repo = make_repo(tmp_path, "acme-app")
    (repo / "sub").mkdir()
    result = src_change.collect((repo / "sub").resolve(), "acme-app", {}, ctx(tmp_path))
    assert result.state == "unreadable:not-a-repository"


# --------------------------------------------------------------------------- #
# source handoff
# --------------------------------------------------------------------------- #

def writer_records() -> list:
    return [
        r_user("save the thread", 6),
        r_tool_use("Write", {"file_path": "/x/acme-app/.set/handoff/" + HANDOFF_FILE,
                             "content": "# " + HANDOFF_HEADER_LINE}, 5.5),
        r_tool_result("wrote", 5.5),
        r_user("done", 5),
    ]


def test_ac3_a_handoff_only_an_ls_mentioned_is_a_thread(tmp_path):
    project = tmp_path / "acme-app"
    project.mkdir()
    sessions = tmp_path / "sessions"
    write_handoff(project)
    write_transcript(sessions, project, "writer", writer_records())
    # another session listed the folder: the file NAME rode in a tool_result,
    # never the header line — the first measured wrong pattern.
    write_transcript(sessions, project, "lister", [
        r_user("list the handoffs", 4),
        r_tool_use("Bash", {"command": "ls .set/handoff/"}, 4),
        r_tool_result(HANDOFF_FILE + "\n", 4),
        r_assistant_text("one handoff there", 4),
    ])
    result = src_handoff.collect(project, "acme-app", {}, ctx(
        tmp_path, facts=facts_of(tmp_path, sessions, project)))
    assert result.state == "read" and len(result.findings) == 1
    finding = result.findings[0]
    assert finding.source_key == HANDOFF_ID
    assert finding.title == "handoff fix-login: nobody took it up for 5 days"
    assert finding.pointer == f".set/handoff/{HANDOFF_FILE}"
    assert finding.pointer_kind == "file"


def test_ac4_a_hook_injected_header_counts_as_taken_up(tmp_path):
    project = tmp_path / "acme-app"
    project.mkdir()
    sessions = tmp_path / "sessions"
    write_handoff(project)
    write_transcript(sessions, project, "writer", writer_records())
    # a later session received the header through an attachment record and never
    # called Read — the second measured wrong pattern, in the OTHER direction.
    write_transcript(sessions, project, "successor", [
        r_attachment(HANDOFF_HEADER_LINE + "\ncontinue from here", 2),
        r_assistant_text("picking it up", 2),
    ])
    result = src_handoff.collect(project, "acme-app", {}, ctx(
        tmp_path, facts=facts_of(tmp_path, sessions, project)))
    assert result.findings == []
    assert result.evidence == {HANDOFF_ID: "the handoff's header entered another session"}


def test_a_handoff_younger_than_the_threshold_is_no_thread(tmp_path):
    project = tmp_path / "acme-app"
    project.mkdir()
    sessions = tmp_path / "sessions"
    write_handoff(project, days=1)
    write_transcript(sessions, project, "writer", writer_records())
    result = src_handoff.collect(project, "acme-app", {}, ctx(
        tmp_path, facts=facts_of(tmp_path, sessions, project)))
    assert result.findings == [] and result.evidence == {}


def test_evidence_when_the_handoff_file_is_gone(tmp_path):
    project = tmp_path / "acme-app"
    project.mkdir()
    sessions = tmp_path / "sessions"
    handoff = write_handoff(project)
    write_transcript(sessions, project, "writer", writer_records())
    ledger = th.load_ledger(tmp_path / "threads", "pk")
    context = ctx(tmp_path, facts=facts_of(tmp_path, sessions, project))
    run_source(ledger, "handoff", project, "acme-app", context)
    handoff.unlink()
    result = run_source(ledger, "handoff", project, "acme-app", context)
    assert result.evidence == {HANDOFF_ID: "the handoff file is gone"}
    (rec,) = ledger["threads"].values()
    assert rec["state"] == "closed"


def test_handoff_days_setting(tmp_path):
    project = tmp_path / "acme-app"
    project.mkdir()
    sessions = tmp_path / "sessions"
    write_handoff(project, days=5)
    write_transcript(sessions, project, "writer", writer_records())
    strict = ctx(tmp_path, facts=facts_of(tmp_path, sessions, project),
                 get=Store({"threads.handoff_days": "10"}))
    assert src_handoff.collect(project, "acme-app", {}, strict).findings == []


def test_a_handoff_loaded_by_read_result_counts_as_taken_up(tmp_path):
    project = tmp_path / "acme-app"
    project.mkdir()
    sessions = tmp_path / "sessions"
    write_handoff(project)
    write_transcript(sessions, project, "writer", writer_records())
    write_transcript(sessions, project, "reader", [
        r_user("load it", 2),
        r_tool_use("Read", {"file_path": "/x/acme-app/.set/handoff/" + HANDOFF_FILE}, 2),
        r_tool_result("# " + HANDOFF_HEADER_LINE + "\n## State\n- mid work\n", 2),
    ])
    result = src_handoff.collect(project, "acme-app", {}, ctx(
        tmp_path, facts=facts_of(tmp_path, sessions, project)))
    assert result.findings == [] and HANDOFF_ID in result.evidence


def test_the_writer_session_alone_does_not_take_up_its_own_handoff(tmp_path):
    project = tmp_path / "acme-app"
    project.mkdir()
    sessions = tmp_path / "sessions"
    write_handoff(project)
    # the writer session echoes the whole file back (a tool_result with the header)
    records = writer_records() + [r_tool_result("# " + HANDOFF_HEADER_LINE, 4)]
    write_transcript(sessions, project, "writer", records)
    result = src_handoff.collect(project, "acme-app", {}, ctx(
        tmp_path, facts=facts_of(tmp_path, sessions, project)))
    assert len(result.findings) == 1


# --------------------------------------------------------------------------- #
# source session
# --------------------------------------------------------------------------- #

def cut_off_records(prompts: int = 3, days: float = 2.0, source="typed") -> list:
    records = []
    for i in range(prompts):
        records.append(r_user(f"do step {i}", days + 0.1, source=source))
        records.append(r_assistant_text(f"step {i} done", days + 0.1))
    records.append(r_tool_use("Bash", {"command": "pytest"}, days))
    return records


def test_ac6_a_persons_session_cut_off_two_days_ago(tmp_path):
    project = tmp_path / "acme-app"
    project.mkdir()
    sessions = tmp_path / "sessions"
    write_transcript(sessions, project, "sess-cut", cut_off_records())
    result = src_session.collect(project, "acme-app", {}, ctx(
        tmp_path, facts=facts_of(tmp_path, sessions, project)))
    assert result.state == "read" and len(result.findings) == 1
    finding = result.findings[0]
    assert finding.source_key == "sess-cut"
    assert finding.title == "session ended inside a tool call, 2 days ago"
    assert finding.pointer == "sess-cut" and finding.pointer_kind == "id"


def test_a_session_ended_on_an_unanswered_prompt(tmp_path):
    project = tmp_path / "acme-app"
    project.mkdir()
    sessions = tmp_path / "sessions"
    write_transcript(sessions, project, "sess-q", [
        r_user("first", 3), r_assistant_text("ok", 3),
        r_user("and now what", 2),
    ])
    result = src_session.collect(project, "acme-app", {}, ctx(
        tmp_path, facts=facts_of(tmp_path, sessions, project)))
    assert [f.title for f in result.findings] == \
        ["session ended on an unanswered prompt, 2 days ago"]


def test_ac5_an_sdk_driven_cut_off_session_is_no_thread(tmp_path):
    project = tmp_path / "acme-app"
    project.mkdir()
    sessions = tmp_path / "sessions"
    write_transcript(sessions, project, "sess-sdk", cut_off_records(source="sdk"))
    result = src_session.collect(project, "acme-app", {}, ctx(
        tmp_path, facts=facts_of(tmp_path, sessions, project)))
    assert result.state == "read" and result.findings == []


def test_one_typed_prompt_is_not_a_persons_session(tmp_path):
    project = tmp_path / "acme-app"
    project.mkdir()
    sessions = tmp_path / "sessions"
    write_transcript(sessions, project, "sess-one", cut_off_records(prompts=1))
    result = src_session.collect(project, "acme-app", {}, ctx(
        tmp_path, facts=facts_of(tmp_path, sessions, project)))
    assert result.findings == []


@pytest.mark.parametrize("days", [0.5, 40])
def test_the_24_hour_and_30_day_bounds(tmp_path, days):
    project = tmp_path / "acme-app"
    project.mkdir()
    sessions = tmp_path / "sessions"
    # the mtime stays now, so the reader always reads it; only the record age moves
    write_transcript(sessions, project, "sess-b", cut_off_records(days=days))
    result = src_session.collect(project, "acme-app", {}, ctx(
        tmp_path, facts=facts_of(tmp_path, sessions, project)))
    assert result.state == "read" and result.findings == []


def test_ac8_no_prompt_source_anywhere_is_shape_not_recognised(tmp_path):
    project = tmp_path / "acme-app"
    project.mkdir()
    sessions = tmp_path / "sessions"
    write_transcript(sessions, project, "sess-old-format", [
        {"type": "user", "timestamp": days_ago_iso(2),
         "message": {"role": "user", "content": "old format prompt"}},
        {"type": "assistant", "timestamp": days_ago_iso(2),
         "message": {"role": "assistant", "content": [{"type": "text", "text": "hi"}]}},
        {"type": "user", "timestamp": days_ago_iso(2),
         "message": {"role": "user", "content": "another"}},
    ])
    result = src_session.collect(project, "acme-app", {}, ctx(
        tmp_path, facts=facts_of(tmp_path, sessions, project)))
    assert result.state == "unreadable:shape-not-recognised"
    assert result.findings == [] and result.evidence == {}


def test_no_transcripts_at_all_is_read_with_zero_but_a_vanished_directory_is_not(tmp_path):
    """A project that never had a session is a REAL absence: it reads with zero, never
    as an error. The other half of the same rule is held here too: a directory the
    cache still holds facts for that the store no longer shows is an error, never a
    zero — without that guard every cached transcript would read as gone."""
    project = tmp_path / "acme-app"
    project.mkdir()
    sessions = tmp_path / "sessions"
    sessions.mkdir()                         # the store root exists, the project never had a session
    result = src_session.collect(project, "acme-app", {}, ctx(
        tmp_path, facts=facts_of(tmp_path, sessions, project)))
    assert result.state == "read" and result.findings == []
    write_transcript(sessions, project, "sess-cut", cut_off_records())
    facts = facts_of(tmp_path, sessions, project)
    assert len(src_session.collect(project, "acme-app", {}, ctx(
        tmp_path, facts=facts)).findings) == 1
    shutil.rmtree(sessions / transcripts.session_slug(project))
    with pytest.raises(transcripts.FactsUnreadable):
        facts()


def test_a_missing_project_path_is_unreadable_missing(tmp_path):
    result = src_session.collect(tmp_path / "gone", "acme-app", {}, ctx(tmp_path))
    assert result.state == "unreadable:missing"


def test_evidence_when_the_session_grew(tmp_path):
    project = tmp_path / "acme-app"
    project.mkdir()
    sessions = tmp_path / "sessions"
    path = write_transcript(sessions, project, "sess-cut", cut_off_records())
    ledger = th.load_ledger(tmp_path / "threads", "pk")
    context = ctx(tmp_path, facts=facts_of(tmp_path, sessions, project))
    run_source(ledger, "session", project, "acme-app", context)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(r_tool_result("finished", 1.5)) + "\n")
    os.utime(path, (NOW - 1.5 * 86400, NOW - 1.5 * 86400))
    result = run_source(ledger, "session", project, "acme-app", context)
    assert result.evidence == {"sess-cut": "the session grew"}
    (rec,) = ledger["threads"].values()
    assert rec["state"] == "closed"


# --------------------------------------------------------------------------- #
# source close
# --------------------------------------------------------------------------- #

def a_close(unticked: int = 2, **extra) -> dict:
    record = {"label": "agent-1", "project": "acme-app", "cwd": "/x/acme-app",
              "at": NOW - 7200, "reason": "stopped", "session_id": "sess-9",
              "open_work": {"value": {"change": "fix-login", "unticked": unticked,
                                      "ticked": 3}}}
    record.update(extra)
    return record


def test_a_close_with_open_work_is_a_thread(tmp_path):
    project = tmp_path / "acme-app"
    project.mkdir()
    close_data = ({"c-1234": a_close()}, {})
    result = src_close.collect(project, "acme-app", {}, ctx(tmp_path, close_data=close_data))
    assert result.state == "read" and len(result.findings) == 1
    finding = result.findings[0]
    assert finding.source_key == "c-1234"
    assert finding.title == "close c-1234: 2 open task(s) in change fix-login"
    assert finding.pointer == "c-1234" and finding.pointer_kind == "id"


def test_a_dismissed_or_resumed_close_closes_the_thread(tmp_path):
    project = tmp_path / "acme-app"
    project.mkdir()
    ledger = th.load_ledger(tmp_path / "threads", "pk")
    context = ctx(tmp_path, close_data=({"c-1234": a_close()}, {}))
    run_source(ledger, "close", project, "acme-app", context)
    dismissed = ctx(tmp_path, close_data=({"c-1234": a_close()}, {"c-1234": NOW}))
    result = run_source(ledger, "close", project, "acme-app", dismissed)
    assert result.findings == []
    assert result.evidence == {"c-1234": "the closing record was dismissed or resumed"}
    (rec,) = ledger["threads"].values()
    assert rec["state"] == "closed"
    # resumed closes the same way
    ledger2 = th.load_ledger(tmp_path / "threads", "pk2")
    context2 = ctx(tmp_path, close_data=({"c-5678": a_close()}, {}))
    run_source(ledger2, "close", project, "acme-app", context2)
    # The store keeps no resume marker, so "resumed" is measured: the closed session's
    # transcript changed after the close. A transcript last written AT the close is not it.
    at_close = [{"session": "sess-9", "mtime": NOW - 7200 + 30}]
    still = ctx(tmp_path, facts=at_close, close_data=({"c-5678": a_close()}, {}))
    assert len(run_source(ledger2, "close", project, "acme-app", still).findings) == 1
    grown = [{"session": "sess-9", "mtime": NOW - 600}]
    resumed = ctx(tmp_path, facts=grown, close_data=({"c-5678": a_close()}, {}))
    result2 = run_source(ledger2, "close", project, "acme-app", resumed)
    assert result2.evidence == {"c-5678": "the closing record was dismissed or resumed"}


def test_a_field_named_resumed_on_the_record_is_not_read(tmp_path):
    """The wrong pattern held: the first version waited for a `resumed_at` field that
    nothing writes, so a resumed close would have stayed a thread for ever."""
    project = tmp_path / "acme-app"
    project.mkdir()
    context = ctx(tmp_path, close_data=({"c-1": a_close(resumed_at=NOW - 60)}, {}))
    assert len(src_close.collect(project, "acme-app", {}, context).findings) == 1


def test_a_close_of_another_project_is_ignored_and_zero_work_closes(tmp_path):
    project = tmp_path / "acme-app"
    project.mkdir()
    close_data = ({"c-1": a_close(project="other-app"), "c-2": a_close(unticked=0)}, {})
    result = src_close.collect(project, "acme-app", {}, ctx(tmp_path, close_data=close_data))
    assert result.findings == []
    assert result.evidence == {"c-2": "the closing record was dismissed or resumed"}


def test_an_unreadable_close_store_is_unreadable_missing(tmp_path):
    project = tmp_path / "acme-app"
    project.mkdir()
    ledger = th.load_ledger(tmp_path / "threads", "pk")
    context = ctx(tmp_path, close_data=({"c-1234": a_close()}, {}))
    run_source(ledger, "close", project, "acme-app", context)
    broken = ctx(tmp_path, close_data=STORE_UNREADABLE)
    result = run_source(ledger, "close", project, "acme-app", broken)
    assert result.state == "unreadable:missing"
    (rec,) = ledger["threads"].values()
    assert rec["state"] == "open"


def test_unreadable_facts_make_a_close_not_resumed_and_stay_a_thread(tmp_path):
    """The close source's own rule (missing test of the 2026-12-06 review): "resumed"
    is measured on the transcript facts, so when they cannot be read the record is
    treated as NOT resumed — the source stays readable, the thread stays, and nothing
    closes on an absent measurement."""
    project = tmp_path / "acme-app"
    project.mkdir()
    ledger = th.load_ledger(tmp_path / "threads", "pk")
    context = ctx(tmp_path, close_data=({"c-1234": a_close()}, {}))
    run_source(ledger, "close", project, "acme-app", context)

    def broken():
        raise transcripts.FactsUnreadable("the store is not readable")

    result = run_source(ledger, "close", project, "acme-app",
                        ctx(tmp_path, facts=broken, close_data=({"c-1234": a_close()}, {})))
    assert result.state == "read" and len(result.findings) == 1
    assert result.evidence == {}
    (rec,) = ledger["threads"].values()
    assert rec["state"] == "open"


# --------------------------------------------------------------------------- #
# source request
# --------------------------------------------------------------------------- #

def an_engagement(state: str, **extra) -> dict:
    record = {"id": "e-1", "asker": "acme-app#f00d", "project": "other-app",
              "kind": "REQUEST", "state": state, "subject": "roll out the fix",
              "opened_at": NOW - 10 * 86400}
    record.update(extra)
    return record


def test_a_recently_failed_request_is_a_thread_of_the_asker(tmp_path):
    project = tmp_path / "acme-app"
    project.mkdir()
    engagements = {"e-1": an_engagement("failed", closed_at=NOW - 5 * 86400,
                                        reason="send-failed")}
    result = src_request.collect(project, "acme-app", {}, ctx(tmp_path, engagements=engagements))
    assert result.state == "read" and len(result.findings) == 1
    finding = result.findings[0]
    assert finding.source_key == "e-1"
    assert finding.title == "request to other-app: roll out the fix"
    assert finding.pointer == "e-1" and finding.pointer_kind == "id"


def test_an_old_failure_or_a_short_hold_is_no_thread(tmp_path):
    project = tmp_path / "acme-app"
    project.mkdir()
    engagements = {
        "e-old": an_engagement("failed", closed_at=NOW - 40 * 86400),
        "e-held-short": an_engagement("held", opened_at=NOW - 2 * 86400),
    }
    result = src_request.collect(project, "acme-app", {}, ctx(tmp_path, engagements=engagements))
    assert result.findings == []
    # the age of the failure is the evidence — not a claim that it was answered
    assert result.evidence == {"e-old": "the failure is older than 30 days"}


def test_a_long_hold_is_a_thread_whatever_its_mode(tmp_path):
    project = tmp_path / "acme-app"
    project.mkdir()
    engagements = {"e-held": an_engagement("held", opened_at=NOW - 8 * 86400,
                                           hold_mode="release")}
    result = src_request.collect(project, "acme-app", {}, ctx(tmp_path, engagements=engagements))
    assert [f.source_key for f in result.findings] == ["e-held"]


def test_an_answered_request_closes_the_thread(tmp_path):
    project = tmp_path / "acme-app"
    project.mkdir()
    ledger = th.load_ledger(tmp_path / "threads", "pk")
    failed = {"e-1": an_engagement("failed", closed_at=NOW - 5 * 86400)}
    run_source(ledger, "request", project, "acme-app", ctx(tmp_path, engagements=failed))
    answered = {"e-1": an_engagement("answered", closed_at=NOW - 60,
                                     answer_ts="2026-12-06T10:00:00Z")}
    result = run_source(ledger, "request", project, "acme-app",
                        ctx(tmp_path, engagements=answered))
    assert result.evidence == {"e-1": "the request was answered or withdrawn"}
    (rec,) = ledger["threads"].values()
    assert rec["state"] == "closed"


def test_the_title_copies_no_free_text_over_80_characters(tmp_path):
    project = tmp_path / "acme-app"
    project.mkdir()
    long_subject = " ".join(f"word{i}" for i in range(40))
    engagements = {"e-1": an_engagement("failed", closed_at=NOW - 5 * 86400,
                                        subject=long_subject)}
    result = src_request.collect(project, "acme-app", {}, ctx(tmp_path, engagements=engagements))
    assert len(result.findings[0].title) <= 80
    assert long_subject[:40] in result.findings[0].title


def test_an_unreadable_engagement_store_is_unreadable_missing(tmp_path):
    project = tmp_path / "acme-app"
    project.mkdir()
    result = src_request.collect(project, "acme-app", {}, ctx(tmp_path,
                                                              engagements=STORE_UNREADABLE))
    assert result.state == "unreadable:missing"


def test_requests_of_other_askers_are_ignored(tmp_path):
    project = tmp_path / "acme-app"
    project.mkdir()
    engagements = {"e-1": an_engagement("failed", closed_at=NOW - 5 * 86400,
                                        asker="other-app#f00d")}
    result = src_request.collect(project, "acme-app", {}, ctx(tmp_path, engagements=engagements))
    assert result.findings == [] and result.evidence == {}


# --------------------------------------------------------------------------- #
# the transcript reader itself
# --------------------------------------------------------------------------- #

def test_the_slug_replaces_every_non_alphanumeric_character():
    assert transcripts.session_slug(Path("/x/acme app_v2")) == "-x-acme-app-v2"


def test_an_unchanged_transcript_is_not_read_again(tmp_path, monkeypatch):
    project = tmp_path / "acme-app"
    project.mkdir()
    sessions = tmp_path / "sessions"
    write_transcript(sessions, project, "sess-cut", cut_off_records())
    state = tmp_path / "threads"
    first = transcripts.read_facts(state, project, sessions, NOW)
    assert len(first) == 1 and first[0]["typed_prompts"] == 3
    assert first[0]["end_state"] == "inside-a-tool-call"
    assert (state / transcripts.FACTS_NAME).exists()

    def no_parse(path):
        raise AssertionError("an unchanged transcript must not be parsed again")

    monkeypatch.setattr(transcripts, "parse_transcript", no_parse)
    again = transcripts.read_facts(state, project, sessions, NOW)
    assert again == first


def test_an_old_transcript_is_read_too(tmp_path):
    """The wrong pattern held: the first version read only the last 30 days on a first
    run, which left every older handoff without a known writer session."""
    project = tmp_path / "acme-app"
    project.mkdir()
    sessions = tmp_path / "sessions"
    old = write_transcript(sessions, project, "sess-old", writer_records())
    stamp = NOW - 50 * 86400
    os.utime(old, (stamp, stamp))
    (facts,) = transcripts.read_facts(tmp_path / "threads", project, sessions, NOW)
    assert facts["handoff_written"] == [HANDOFF_ID]


def test_the_facts_hold_ids_and_counts_only(tmp_path):
    project = tmp_path / "acme-app"
    project.mkdir()
    sessions = tmp_path / "sessions"
    path = write_transcript(sessions, project, "sess-x", [
        r_user("a secret sentence about a client", 3),
        r_assistant_text("another secret", 3),
    ])
    facts = transcripts.parse_transcript(path)
    blob = json.dumps(facts)
    assert "secret" not in blob
    assert set(facts) == {"session", "typed_prompts", "has_prompt_source", "end_state",
                          "last_ts", "mtime", "handoff_written", "handoff_headers"}


def test_sidechain_records_are_skipped(tmp_path):
    project = tmp_path / "acme-app"
    project.mkdir()
    sessions = tmp_path / "sessions"
    path = write_transcript(sessions, project, "sess-s", [
        {"type": "user", "timestamp": days_ago_iso(2), "isSidechain": True,
         "promptSource": "typed", "message": {"role": "user", "content": "side"}},
        r_user("real", 2),
    ])
    facts = transcripts.parse_transcript(path)
    assert facts["typed_prompts"] == 1


# --------------------------------------------------------------------------- #
# what the first real scan got wrong (2026-12-06) — the wrong patterns, held
# --------------------------------------------------------------------------- #

def test_a_handoff_with_no_known_writer_session_is_not_judged(tmp_path):
    """237 handoff threads on the first real scan, 217 of them files older than the
    session store reaches back: no transcript was left to say who took them up. A file
    whose writer session is unknown is not judged — that is not "nobody took it up"."""
    project = tmp_path / "acme-app"
    project.mkdir()
    sessions = tmp_path / "sessions"
    write_handoff(project, days=90)
    write_transcript(sessions, project, "unrelated", [r_user("hello", 2), r_user("again", 2)])
    result = src_handoff.collect(project, "acme-app", {}, ctx(
        tmp_path, facts=facts_of(tmp_path, sessions, project)))
    assert result.state == "read" and result.findings == [] and result.evidence == {}


def test_an_open_handoff_thread_stays_open_when_its_writer_ages_out(tmp_path):
    project = tmp_path / "acme-app"
    project.mkdir()
    sessions = tmp_path / "sessions"
    write_handoff(project)
    writer = write_transcript(sessions, project, "writer", writer_records())
    ledger = th.load_ledger(tmp_path / "threads", "pk")
    facts = facts_of(tmp_path, sessions, project)
    run_source(ledger, "handoff", project, "acme-app", ctx(tmp_path, facts=facts))
    assert [r["state"] for r in ledger["threads"].values()] == ["open"]
    writer.unlink()                              # the store's retention removed it
    result = run_source(ledger, "handoff", project, "acme-app", ctx(tmp_path, facts=facts))
    assert len(result.findings) == 1
    assert [r["state"] for r in ledger["threads"].values()] == ["open"]


def test_a_deleted_transcript_keeps_its_cached_facts(tmp_path):
    project = tmp_path / "acme-app"
    project.mkdir()
    sessions = tmp_path / "sessions"
    writer = write_transcript(sessions, project, "writer", writer_records())
    state = tmp_path / "threads"
    (first,) = transcripts.read_facts(state, project, sessions, NOW)
    assert first["handoff_written"] == [HANDOFF_ID] and not first.get("gone")
    writer.unlink()
    (after,) = transcripts.read_facts(state, project, sessions, NOW)
    assert after["handoff_written"] == [HANDOFF_ID] and after["gone"] is True


def test_a_deleted_transcript_is_no_session_thread(tmp_path):
    project = tmp_path / "acme-app"
    project.mkdir()
    sessions = tmp_path / "sessions"
    gone = write_transcript(sessions, project, "sess-1", cut_off_records(days=2))
    facts = facts_of(tmp_path, sessions, project)
    assert len(src_session.collect(project, "acme-app", {}, ctx(tmp_path, facts=facts)).findings) == 1
    gone.unlink()
    assert src_session.collect(project, "acme-app", {}, ctx(tmp_path, facts=facts)).findings == []


# --------------------------------------------------------------------------- #
# an unreadable session store is not an empty one (2026-12-06 review) — held
# --------------------------------------------------------------------------- #

def test_a_missing_session_store_root_closes_no_session_thread(tmp_path):
    """The wrong pattern held: a missing (unmounted, moved) store root made `glob`
    return nothing, every transcript read as gone and every session thread closed
    with "the transcript is gone" — a zero nobody measured."""
    project = tmp_path / "acme-app"
    project.mkdir()
    sessions = tmp_path / "sessions"
    write_transcript(sessions, project, "sess-cut", cut_off_records())
    ledger = th.load_ledger(tmp_path / "threads", "pk")
    facts = facts_of(tmp_path, sessions, project)
    run_source(ledger, "session", project, "acme-app", ctx(tmp_path, facts=facts))
    unmounted = tmp_path / "nowhere"                     # the store root is gone
    broken = ctx(tmp_path, facts=lambda: transcripts.read_facts(
        tmp_path / "threads", project, unmounted, NOW))
    result = run_source(ledger, "session", project, "acme-app", broken)
    assert result.state == "unreadable:missing"
    assert result.findings == [] and result.evidence == {}
    (rec,) = ledger["threads"].values()
    assert rec["state"] == "open"


def test_a_deleted_project_directory_with_cached_facts_is_not_readable(tmp_path):
    """The wrong pattern held: a project directory the cache still holds facts for
    read as an empty directory, the cached transcripts were marked gone and their
    threads closed. A directory the store no longer shows means the store moved,
    not that every session ended."""
    project = tmp_path / "acme-app"
    project.mkdir()
    sessions = tmp_path / "sessions"
    write_transcript(sessions, project, "sess-cut", cut_off_records())
    ledger = th.load_ledger(tmp_path / "threads", "pk")
    facts = facts_of(tmp_path, sessions, project)
    run_source(ledger, "session", project, "acme-app", ctx(tmp_path, facts=facts))
    shutil.rmtree(sessions / transcripts.session_slug(project))
    result = run_source(ledger, "session", project, "acme-app", ctx(tmp_path, facts=facts))
    assert result.state == "unreadable:missing"
    (rec,) = ledger["threads"].values()
    assert rec["state"] == "open"


def test_an_unlistable_project_directory_is_not_readable(tmp_path):
    """The wrong pattern held (review O1): ``Path.glob`` swallows the OSError of a
    directory that cannot be listed, so a permission-denied session directory read as
    EMPTY, every cached transcript was marked gone and every session thread closed
    with "the transcript is gone". Measured with a real chmod, not a patched seam —
    a patched ``_list_transcripts`` is exactly the code path that never sees glob's
    behaviour."""
    if os.geteuid() == 0:
        pytest.skip("running as root: permission bits do not deny")
    project = tmp_path / "acme-app"
    project.mkdir()
    sessions = tmp_path / "sessions"
    write_transcript(sessions, project, "sess-cut", cut_off_records())
    locked = sessions / transcripts.session_slug(project)
    os.chmod(locked, 0)
    try:
        with pytest.raises(transcripts.FactsUnreadable):
            transcripts.read_facts(tmp_path / "threads", project, sessions, NOW)
    finally:
        os.chmod(locked, 0o755)


def test_a_path_check_that_raises_outside_facts_unreadable(tmp_path, monkeypatch):
    """The wrong pattern held (review finding 1): on Python 3.12 pathlib re-raises
    EACCES from the path checks before the listing (a store root with no search
    permission), and no collector caught it — a bare PermissionError sank the whole
    project scan instead of the read reporting itself unreadable. This interpreter's
    pathlib swallows EACCES in exists(), so the raise is forced at the exact call
    site the fix guards: `session_dir.exists()`."""
    project = tmp_path / "acme-app"
    project.mkdir()
    sessions = tmp_path / "sessions"
    write_transcript(sessions, project, "sess-cut", cut_off_records())
    session_dir = sessions / transcripts.session_slug(project)
    real_exists = Path.exists

    def denied(self, **kw):
        if self == session_dir:
            raise PermissionError(13, "Permission denied")
        return real_exists(self, **kw)

    monkeypatch.setattr(Path, "exists", denied)
    with pytest.raises(transcripts.FactsUnreadable):
        transcripts.read_facts(tmp_path / "threads", project, sessions, NOW)


def test_a_transcript_that_cannot_be_measured_is_not_readable(tmp_path, monkeypatch):
    """The wrong pattern held (review O4): a listed transcript whose ``stat`` failed
    was silently dropped — present but with no facts, so the session source closed its
    thread with "the transcript is gone" on a file it could not even measure."""
    project = tmp_path / "acme-app"
    project.mkdir()
    sessions = tmp_path / "sessions"
    write_transcript(sessions, project, "sess-cut", cut_off_records())
    real_stat = Path.stat

    def denied(self, **kw):
        if self.name == "sess-cut.jsonl":
            raise PermissionError(13, "Permission denied")
        return real_stat(self, **kw)

    monkeypatch.setattr(Path, "stat", denied)
    with pytest.raises(transcripts.FactsUnreadable):
        transcripts.read_facts(tmp_path / "threads", project, sessions, NOW)


def test_an_unreadable_session_store_closes_no_handoff_thread(tmp_path):
    """Same wrong pattern on the handoff side: with the store unreadable the source
    still returned `read`, judged nobody had taken the handoff up and kept the thread
    only by accident of the open-thread rule."""
    project = tmp_path / "acme-app"
    project.mkdir()
    sessions = tmp_path / "sessions"
    write_handoff(project)
    write_transcript(sessions, project, "writer", writer_records())
    ledger = th.load_ledger(tmp_path / "threads", "pk")
    facts = facts_of(tmp_path, sessions, project)
    run_source(ledger, "handoff", project, "acme-app", ctx(tmp_path, facts=facts))
    unmounted = tmp_path / "nowhere"
    broken = ctx(tmp_path, facts=lambda: transcripts.read_facts(
        tmp_path / "threads", project, unmounted, NOW))
    result = run_source(ledger, "handoff", project, "acme-app", broken)
    assert result.state == "unreadable:missing"
    (rec,) = ledger["threads"].values()
    assert rec["state"] == "open"


def test_an_unreadable_transcript_is_not_cached_and_makes_the_scan_unreadable(
        tmp_path, monkeypatch):
    """The wrong pattern held: an OSError while opening a transcript read as an EMPTY
    transcript and was cached under the file's current size and mtime — the next scans
    trusted the cache and the session read as "the session grew", closing the thread."""
    project = tmp_path / "acme-app"
    project.mkdir()
    sessions = tmp_path / "sessions"
    path = write_transcript(sessions, project, "sess-cut", cut_off_records())
    ledger = th.load_ledger(tmp_path / "threads", "pk")
    facts = facts_of(tmp_path, sessions, project)
    run_source(ledger, "session", project, "acme-app", ctx(tmp_path, facts=facts))
    # the file changes (a rotation): the cache misses and it must be read again
    path.write_text(json.dumps(r_tool_result("resumed", 1.5)) + "\n", encoding="utf-8")
    stamp = NOW - 1.5 * 86400
    os.utime(path, (stamp, stamp))

    def denied(p):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(transcripts, "parse_transcript", denied)
    with pytest.raises(transcripts.FactsUnreadable):
        facts()
    result = run_source(ledger, "session", project, "acme-app", ctx(tmp_path, facts=facts))
    assert result.state == "unreadable:missing"
    (rec,) = ledger["threads"].values()
    assert rec["state"] == "open"


def test_a_person_prompt_after_assistant_text_clears_a_pending_tool_call(tmp_path):
    """The wrong pattern held: a lone boolean `pending_tool` was cleared by ANY
    tool_result and by nothing else — after a crash-and-resume the person came back
    and typed again, yet the session still read as cut off inside the old tool call."""
    project = tmp_path / "acme-app"
    project.mkdir()
    sessions = tmp_path / "sessions"
    path = write_transcript(sessions, project, "sess-cr", [
        r_user("go", 3),
        r_assistant_text("working", 3),
        r_tool_use("Bash", {"command": "pytest"}, 3),
        r_user("picked it up again after the crash", 2),
        r_assistant_text("carrying on", 2),
    ])
    facts = transcripts.parse_transcript(path)
    assert facts["typed_prompts"] == 2
    assert facts["end_state"] is None


def test_parallel_tool_calls_stay_pending_until_every_result_arrives(tmp_path):
    """The other half of the same wrong pattern: two parallel tool calls, one result
    arrived — the boolean said "settled" and the session read as finished."""
    project = tmp_path / "acme-app"
    project.mkdir()
    sessions = tmp_path / "sessions"
    path = write_transcript(sessions, project, "sess-par", [
        r_user("go", 2),
        r_assistant_text("two calls", 2),
        r_tool_use("Bash", {"command": "a"}, 2, tool_id="t1"),
        r_tool_use("Read", {"file_path": "x"}, 2, tool_id="t2"),
        r_tool_result("a done", 2, tool_id="t1"),
    ])
    facts = transcripts.parse_transcript(path)
    assert facts["end_state"] == "inside-a-tool-call"


# --------------------------------------------------------------------------- #
# the change source: no close without a real observation (2026-12-06 review)
# --------------------------------------------------------------------------- #

def test_a_failing_git_status_is_unreadable_not_a_finding(tmp_path):
    """The wrong pattern held: a `git status` exit code was ignored, so a failed call
    read as "clean" and a stale change went on being listed (or, in the close-evidence
    path, as "the change directory is gone"). A failed instrument is not a clean one.
    The status call fails only where the fix lives: the main loop's call (the first)
    still answers, so the change stops being a finding and the close-evidence path —
    whose status call is the second — is the one that must refuse."""
    repo = make_repo(tmp_path, "acme-app")
    change = add_change(repo, "fast-login", ticked=1, open_count=1, days_ago=20)
    path = repo.resolve()
    ledger = th.load_ledger(tmp_path / "threads", "pk")
    run_source(ledger, "change", path, "acme-app", ctx(tmp_path))
    # uncommitted work in the change: the main loop's status sees it, so the change is
    # no longer a finding and the close-evidence path runs for the open thread
    (change / "notes.md").write_text("wip\n", encoding="utf-8")
    calls = {"status": 0}

    def status_fails_the_close_evidence_call(args, cwd):
        if args[:1] == ["status"]:
            calls["status"] += 1
            if calls["status"] >= 2:
                return (1, "", None)                    # git ran and failed
        return _run_git(args, cwd)

    result = run_source(ledger, "change", path, "acme-app",
                        ctx(tmp_path, git=status_fails_the_close_evidence_call))
    assert result.state == "unreadable:git-failed"
    assert calls["status"] == 2
    (rec,) = ledger["threads"].values()
    assert rec["state"] == "open"


def test_an_unreadable_tasks_md_of_a_live_change_is_unreadable(tmp_path):
    """The wrong pattern held: tasks.md that could not be read was not a finding, and
    the open thread then closed with "the change directory is gone" — false: the
    directory was there, only the instrument could not read it. Measured with a real
    chmod so the read itself, not a patched return value, is what fails."""
    if os.geteuid() == 0:
        pytest.skip("running as root: permission bits do not deny")
    repo = make_repo(tmp_path, "acme-app")
    change = add_change(repo, "fast-login", ticked=1, open_count=1, days_ago=20)
    path = repo.resolve()
    ledger = th.load_ledger(tmp_path / "threads", "pk")
    run_source(ledger, "change", path, "acme-app", ctx(tmp_path))
    os.chmod(change / "tasks.md", 0)
    try:
        result = run_source(ledger, "change", path, "acme-app", ctx(tmp_path))
        assert result.state == "unreadable:missing"
        (rec,) = ledger["threads"].values()
        assert rec["state"] == "open"
    finally:
        os.chmod(change / "tasks.md", 0o644)


def test_an_empty_tasks_md_closes_with_no_open_task(tmp_path):
    """The wrong pattern held (review O6): a tasks.md with neither a ticked nor an
    open task fell through every close check and the thread was re-emitted forever."""
    repo = make_repo(tmp_path, "acme-app")
    change = add_change(repo, "fast-login", ticked=1, open_count=1, days_ago=20)
    path = repo.resolve()
    ledger = th.load_ledger(tmp_path / "threads", "pk")
    run_source(ledger, "change", path, "acme-app", ctx(tmp_path))
    (change / "tasks.md").write_text("", encoding="utf-8")
    when = (datetime.now() - timedelta(days=20)).strftime("%Y-%m-%dT%H:%M:%S")
    g(repo, "add", "-A")
    g(repo, "commit", "-m", "empty the tasks", when=when)
    result = run_source(ledger, "change", path, "acme-app", ctx(tmp_path))
    assert result.evidence == {"fast-login": "the change has no open task"}
    (rec,) = ledger["threads"].values()
    assert rec["state"] == "closed"


def test_a_change_directory_without_tasks_md_closes_with_no_open_task(tmp_path):
    """The wrong pattern held (review O6): an existing change directory whose tasks.md
    was gone made the whole source unreadable on every scan, so it could close
    nothing at all."""
    repo = make_repo(tmp_path, "acme-app")
    change = add_change(repo, "fast-login", ticked=1, open_count=1, days_ago=20)
    path = repo.resolve()
    ledger = th.load_ledger(tmp_path / "threads", "pk")
    run_source(ledger, "change", path, "acme-app", ctx(tmp_path))
    (change / "tasks.md").unlink()
    when = (datetime.now() - timedelta(days=20)).strftime("%Y-%m-%dT%H:%M:%S")
    g(repo, "add", "-A")
    g(repo, "commit", "-m", "drop the tasks", when=when)
    result = run_source(ledger, "change", path, "acme-app", ctx(tmp_path))
    assert result.evidence == {"fast-login": "the change has no open task"}
    (rec,) = ledger["threads"].values()
    assert rec["state"] == "closed"


def test_ac10_evidence_when_the_change_was_archived_under_its_dated_name(tmp_path):
    """``openspec archive`` writes ``archive/<date>-<name>``, not ``archive/<name>``
    (review O7): without the dated form the thread closed with the wrong evidence
    ("the change directory is gone")."""
    repo = make_repo(tmp_path, "acme-app")
    add_change(repo, "fast-login", ticked=1, open_count=1, days_ago=20)
    path = repo.resolve()
    ledger = th.load_ledger(tmp_path / "threads", "pk")
    run_source(ledger, "change", path, "acme-app", ctx(tmp_path))
    (repo / "openspec" / "changes" / "archive").mkdir(parents=True)
    g(repo, "mv", "openspec/changes/fast-login",
      "openspec/changes/archive/2026-12-06-fast-login")
    g(repo, "commit", "-m", "archive fast-login")
    result = run_source(ledger, "change", path, "acme-app", ctx(tmp_path))
    assert result.evidence == {"fast-login": "change archived"}
    (rec,) = ledger["threads"].values()
    assert rec["state"] == "closed"
    assert rec["closed"]["evidence"] == "change archived"


def test_no_commit_on_the_default_ref_keeps_the_thread_open(tmp_path):
    """The wrong pattern held: a change committed only on another branch (an empty
    `git log` on the default ref, a clean status) fell through to "the change
    directory is gone" and closed the thread although the directory existed."""
    repo = make_repo(tmp_path, "acme-app")
    (repo / ".gitignore").write_text("openspec/changes/ghost-change/\n", encoding="utf-8")
    when = (datetime.now() - timedelta(days=20)).strftime("%Y-%m-%dT%H:%M:%S")
    g(repo, "add", "-A")
    g(repo, "commit", "-m", "ignore a change", when=when)
    change = repo / "openspec" / "changes" / "ghost-change"
    change.mkdir(parents=True)
    (change / "tasks.md").write_text(tasks_md(1, 1), encoding="utf-8")
    ledger = th.load_ledger(tmp_path / "threads", "pk")
    th.merge_source(ledger, "change", [Finding(
        "ghost-change", "ghost-change: 1 of 2 tasks, no commit for 20 days",
        "openspec/changes/ghost-change/tasks.md", "file")], {}, "pk", "acme-app", NOW)
    result = run_source(ledger, "change", repo.resolve(), "acme-app", ctx(tmp_path), pkey="pk")
    assert result.state == "read" and result.evidence == {}
    (rec,) = ledger["threads"].values()
    assert rec["state"] == "open"
    assert rec["title"] == "ghost-change: 1 of 2 tasks, no commit for 20 days"


def test_a_colliding_archive_name_does_not_archive_a_live_change(tmp_path):
    """The wrong pattern held (review finding 3): the dated archive match was an
    unanchored `endswith`, and it ran before the live-directory check — an open change
    `login` beside `archive/2026-12-06-fast-login` closed its thread with "change
    archived", a false close with a false line for a directory that still exists."""
    repo = make_repo(tmp_path, "acme-app")
    # a live change `login` with no commit on the default ref (the ghost-change shape:
    # nothing else observes it, so only the archive check could close it)
    (repo / ".gitignore").write_text("openspec/changes/login/\n", encoding="utf-8")
    when = (datetime.now() - timedelta(days=20)).strftime("%Y-%m-%dT%H:%M:%S")
    g(repo, "add", "-A")
    g(repo, "commit", "-m", "ignore a change", when=when)
    change = repo / "openspec" / "changes" / "login"
    change.mkdir(parents=True)
    (change / "tasks.md").write_text(tasks_md(1, 1), encoding="utf-8")
    archive = repo / "openspec" / "changes" / "archive"
    archive.mkdir(parents=True)
    (archive / "2026-12-06-fast-login").mkdir()      # ends with "-login", not `login`
    ledger = th.load_ledger(tmp_path / "threads", "pk")
    th.merge_source(ledger, "change", [Finding(
        "login", "login: 1 of 2 tasks, no commit for 20 days",
        "openspec/changes/login/tasks.md", "file")], {}, "pk", "acme-app", NOW)
    result = run_source(ledger, "change", repo.resolve(), "acme-app", ctx(tmp_path),
                        pkey="pk")
    assert result.state == "read" and result.evidence == {}
    (rec,) = ledger["threads"].values()
    assert rec["state"] == "open"


# --------------------------------------------------------------------------- #
# request and close: the evidence must say what was actually seen (2026-12-06)
# --------------------------------------------------------------------------- #

def test_a_pruned_close_record_is_no_longer_in_the_store(tmp_path):
    """The wrong pattern held: a record the store's retention pruned closed its thread
    with "dismissed or resumed" — neither had happened."""
    project = tmp_path / "acme-app"
    project.mkdir()
    ledger = th.load_ledger(tmp_path / "threads", "pk")
    context = ctx(tmp_path, close_data=({"c-1234": a_close()}, {}))
    run_source(ledger, "close", project, "acme-app", context)
    pruned = ctx(tmp_path, close_data=({}, {}))         # the retention removed the record
    result = run_source(ledger, "close", project, "acme-app", pruned)
    assert result.evidence == {"c-1234": "the record is no longer in the store"}
    (rec,) = ledger["threads"].values()
    assert rec["state"] == "closed"


def test_a_close_record_of_a_renamed_project_closes_nothing(tmp_path):
    """The wrong pattern held (review finding 4): a record whose `project` no longer
    equals the scanned name (a registry rename) was never judged by the loop, yet its
    open thread still closed with "dismissed or resumed" — evidence for a record
    nobody looked at. No evidence line is given, and the merge keeps the thread."""
    project = tmp_path / "acme-app"
    project.mkdir()
    ledger = th.load_ledger(tmp_path / "threads", "pk")
    context = ctx(tmp_path, close_data=({"c-1234": a_close()}, {}))
    run_source(ledger, "close", project, "acme-app", context)
    assert [r["state"] for r in ledger["threads"].values()] == ["open"]
    renamed = ctx(tmp_path, close_data=({"c-1234": a_close(project="renamed-app")}, {}))
    result = run_source(ledger, "close", project, "acme-app", renamed)
    assert result.state == "read"
    assert result.findings == [] and result.evidence == {}
    (rec,) = ledger["threads"].values()
    assert rec["state"] == "open"


def test_a_non_dict_close_record_is_shape_not_recognised(tmp_path):
    project = tmp_path / "acme-app"
    project.mkdir()
    result = src_close.collect(project, "acme-app", {}, ctx(tmp_path,
                                                             close_data=({"c-1": "junk"}, {})))
    assert result.state == "unreadable:shape-not-recognised"
    assert result.findings == [] and result.evidence == {}


def test_a_failed_engagement_with_no_usable_time_is_shape_not_recognised(tmp_path):
    """The wrong pattern held: a failed engagement whose closed_at was missing or not
    a number was closed as "the request was answered or withdrawn" — a shape error is
    not an answer."""
    project = tmp_path / "acme-app"
    project.mkdir()
    engagements = {"e-1": an_engagement("failed")}      # no closed_at at all
    result = src_request.collect(project, "acme-app", {}, ctx(tmp_path, engagements=engagements))
    assert result.state == "unreadable:shape-not-recognised"
    assert result.findings == [] and result.evidence == {}


def test_a_non_dict_engagement_record_is_shape_not_recognised(tmp_path):
    project = tmp_path / "acme-app"
    project.mkdir()
    result = src_request.collect(project, "acme-app", {}, ctx(tmp_path,
                                                               engagements={"e-1": "junk"}))
    assert result.state == "unreadable:shape-not-recognised"


def test_a_held_engagement_without_usable_time_is_shape_not_recognised(tmp_path):
    """The wrong pattern held (review O5): a held engagement with a missing or
    non-numeric opened_at produced neither a finding nor evidence, and the merge then
    closed the thread with the default "the condition no longer holds"."""
    project = tmp_path / "acme-app"
    project.mkdir()
    engagements = {"e-1": an_engagement("held", opened_at=None)}
    result = src_request.collect(project, "acme-app", {}, ctx(tmp_path, engagements=engagements))
    assert result.state == "unreadable:shape-not-recognised"
    assert result.findings == [] and result.evidence == {}
    engagements = {"e-1": an_engagement("held", opened_at="not-a-number")}
    result = src_request.collect(project, "acme-app", {}, ctx(tmp_path, engagements=engagements))
    assert result.state == "unreadable:shape-not-recognised"


def test_an_engagement_state_outside_the_known_ones_is_shape_not_recognised(tmp_path):
    """The wrong pattern held (review O5): an engagement state outside
    {failed, held, answered, withdrawn} was silently skipped, and its open thread then
    closed with the default line."""
    project = tmp_path / "acme-app"
    project.mkdir()
    engagements = {"e-1": an_engagement("mysterious")}
    result = src_request.collect(project, "acme-app", {}, ctx(tmp_path, engagements=engagements))
    assert result.state == "unreadable:shape-not-recognised"
    assert result.findings == [] and result.evidence == {}


# --------------------------------------------------------------------------- #
# source mandate — a work mandate that ended and was never continued
# --------------------------------------------------------------------------- #

MANDATE_ID = "m-ab12cd"
MANDATE_HANDOFF = "1206-1a2b"
MANDATE_TITLE = ("rollout-agent: ended (ended) 2 h ago, not continued · "
                 "1 open task(s) in fast-login")


def a_mandate(**extra) -> dict:
    """The store's normalised shape (MandateStore.all), the owner's real case:
    a work mandate ended two hours ago with a closing record that measured the
    open work of its change."""
    record = {
        "id": MANDATE_ID, "kind": "work", "goal": "finish the zebra rollout tonight",
        "project": "acme-app", "cwd": "/x/acme-app", "label": "rollout-agent",
        "unit": None, "session_ids": ["sess-m1"], "source": "start",
        "delivered": True, "carrier": False, "declared_at": NOW - 4 * 3600,
        "ended": {"at": NOW - 2 * 3600, "reason": "ended",
                  "closing": {"open_work": {"value": {"change": "fast-login",
                                                      "unticked": 1, "ticked": 15}}}},
    }
    record.update(extra)
    return record


def mandate_records(with_handoff: bool = False) -> list:
    """The mandate's session: quiet SDK work, unchanged since the end; optionally it
    wrote a handoff that nobody took up."""
    records = [r_user("carry on the work", 4, source="sdk"),
               r_assistant_text("working", 4)]
    if with_handoff:
        records += [
            r_tool_use("Write", {"file_path": "/x/acme-app/.set/handoff/"
                                             f"{MANDATE_HANDOFF}--rollout.md",
                                 "content": "the thread"}, 3),
            r_tool_result("wrote", 3),
        ]
    return records


def age_file(path: Path, hours: float) -> None:
    stamp = NOW - hours * 3600
    os.utime(path, (stamp, stamp))


def mandate_ctx(tmp_path: Path, sessions: Path, project: Path, mandates) -> Ctx:
    return ctx(tmp_path, facts=facts_of(tmp_path, sessions, project), mandates=mandates)


def mandate_world(tmp_path: Path, *, records=None, mandates=None):
    """(project, sessions, ctx) with the mandate's session transcript aged to three
    hours ago — unchanged since the end two hours ago."""
    project = tmp_path / "acme-app"
    project.mkdir()
    sessions = tmp_path / "sessions"
    write_transcript(sessions, project, "sess-m1",
                     records if records is not None else mandate_records())
    age_file(sessions / transcripts.session_slug(project) / "sess-m1.jsonl", 3)
    return project, sessions, mandate_ctx(tmp_path, sessions, project,
                                          mandates if mandates is not None
                                          else {MANDATE_ID: a_mandate()})


def test_a_work_mandate_ended_and_not_continued_is_a_thread(tmp_path):
    project, _sessions, context = mandate_world(tmp_path)
    result = src_mandate.collect(project, "acme-app", {}, context)
    assert result.state == "read" and len(result.findings) == 1
    finding = result.findings[0]
    assert finding.source_key == MANDATE_ID
    assert finding.title == MANDATE_TITLE
    assert finding.pointer == MANDATE_ID and finding.pointer_kind == "id"


def test_a_measured_open_count_is_named_even_when_the_record_has_no_change_name(tmp_path):
    """Wrong pattern (spec verify, 2026-12-06): the title named the open task count only
    when the closing record ALSO carried a change name, so a measured count without a
    name was silently left out of the title."""
    ended = {"at": NOW - 2 * 3600, "reason": "ended",
             "closing": {"open_work": {"value": {"unticked": 3, "ticked": 2}}}}
    project, _sessions, context = mandate_world(
        tmp_path, mandates={MANDATE_ID: a_mandate(ended=ended)})
    result = src_mandate.collect(project, "acme-app", {}, context)
    assert result.state == "read" and len(result.findings) == 1
    assert result.findings[0].title == ("rollout-agent: ended (ended) 2 h ago, "
                                        "not continued · 3 open task(s)")


def test_the_goal_text_never_reaches_the_title(tmp_path):
    project, _sessions, context = mandate_world(tmp_path)
    result = src_mandate.collect(project, "acme-app", {}, context)
    assert "zebra" not in result.findings[0].title
    assert len(result.findings[0].title) <= 120


def test_a_handoff_of_the_session_taken_up_by_another_session_is_no_thread(tmp_path):
    project, sessions, _context = mandate_world(tmp_path, records=mandate_records(True))
    write_transcript(sessions, project, "successor", [
        r_attachment(f"HANDOFF: rollout — 2026-12-06   ·   ID: {MANDATE_HANDOFF}\n"
                     "continue from here", 1),
        r_assistant_text("picking it up", 1),
    ])
    result = src_mandate.collect(project, "acme-app", {},
                                 mandate_ctx(tmp_path, sessions, project,
                                             {MANDATE_ID: a_mandate()}))
    assert result.findings == []
    assert result.evidence == {MANDATE_ID: "a handoff of the session was taken up"}


def test_a_handoff_nobody_took_up_does_not_continue_the_mandate(tmp_path):
    project, _sessions, context = mandate_world(tmp_path, records=mandate_records(True))
    result = src_mandate.collect(project, "acme-app", {}, context)
    assert len(result.findings) == 1


def test_agent_done_is_no_thread(tmp_path):
    project, _sessions, _context = mandate_world(tmp_path)
    mandates = {MANDATE_ID: a_mandate(ended={"at": NOW - 2 * 3600, "reason": "agent-done",
                                             "closing": None})}
    result = src_mandate.collect(project, "acme-app", {}, mandate_ctx(
        tmp_path, _sessions, project, mandates))
    assert result.state == "read" and result.findings == [] and result.evidence == {}


def test_a_mandate_ended_minutes_ago_is_no_thread(tmp_path):
    project, _sessions, _context = mandate_world(tmp_path)
    mandates = {MANDATE_ID: a_mandate(ended={"at": NOW - 20 * 60, "reason": "ended",
                                             "closing": None})}
    result = src_mandate.collect(project, "acme-app", {}, mandate_ctx(
        tmp_path, _sessions, project, mandates))
    assert result.state == "read" and result.findings == [] and result.evidence == {}


def test_a_session_that_grew_after_the_end_is_no_thread(tmp_path):
    project, sessions, _context = mandate_world(tmp_path)
    age_file(sessions / transcripts.session_slug(project) / "sess-m1.jsonl", 0.1)
    result = src_mandate.collect(project, "acme-app", {}, mandate_ctx(
        tmp_path, sessions, project, {MANDATE_ID: a_mandate()}))
    assert result.findings == []
    assert result.evidence == {MANDATE_ID: "the session was continued"}


def test_a_mandate_null_again_whose_session_grew_after_first_seen_closes(tmp_path):
    """The measured half: a mandate ended null again on a restored agent closes its
    open thread — but only because a transcript of its session changed after the
    thread's first_seen, which is what a restored agent always does."""
    project, sessions, context = mandate_world(tmp_path)
    ledger = th.load_ledger(tmp_path / "threads", "pk")
    run_source(ledger, "mandate", project, "acme-app", context)
    (rec,) = ledger["threads"].values()
    assert rec["state"] == "open"
    rec["first_seen"] = NOW - 3600                  # first seen an hour ago
    age_file(sessions / transcripts.session_slug(project) / "sess-m1.jsonl", 0.5)
    mandate = a_mandate()
    mandate["ended"] = None                  # the fleet continued it on a restored agent
    result = run_source(ledger, "mandate", project, "acme-app",
                        mandate_ctx(tmp_path, sessions, project, {MANDATE_ID: mandate}))
    assert result.findings == []
    assert result.evidence == {MANDATE_ID: "the mandate was continued"}
    assert rec["state"] == "closed"
    assert rec["closed"]["evidence"] == "the mandate was continued"


def test_a_mandate_null_again_without_a_measured_continuation_closes_nothing(tmp_path):
    """The wrong pattern held (review finding 5): MandateStore's normaliser turns an
    `ended` value it cannot read into null, so a shape the store hid read as "the
    mandate was continued" and closed the thread — a fail-open close. Without a
    transcript of the record's sessions changing after the thread's first_seen there
    is no line, and the merge keeps the thread."""
    project, _sessions, context = mandate_world(tmp_path)
    ledger = th.load_ledger(tmp_path / "threads", "pk")
    run_source(ledger, "mandate", project, "acme-app", context)
    assert [r["state"] for r in ledger["threads"].values()] == ["open"]
    mandate = a_mandate()
    mandate["ended"] = None          # null again — but nothing was measured since
    result = run_source(ledger, "mandate", project, "acme-app",
                        mandate_ctx(tmp_path, _sessions, project, {MANDATE_ID: mandate}))
    assert result.state == "read"
    assert result.findings == [] and result.evidence == {}
    (rec,) = ledger["threads"].values()
    assert rec["state"] == "open"


def test_a_mandate_ended_more_than_30_days_ago_is_stale_history(tmp_path):
    project, _sessions, _context = mandate_world(tmp_path)
    mandates = {MANDATE_ID: a_mandate(ended={"at": NOW - 40 * 86400, "reason": "ended",
                                             "closing": None})}
    result = src_mandate.collect(project, "acme-app", {}, mandate_ctx(
        tmp_path, _sessions, project, mandates))
    assert result.findings == []
    assert result.evidence == {MANDATE_ID: "ended more than 30 days ago"}


def test_a_pruned_mandate_record_is_no_longer_in_the_store(tmp_path):
    project, _sessions, context = mandate_world(tmp_path)
    ledger = th.load_ledger(tmp_path / "threads", "pk")
    run_source(ledger, "mandate", project, "acme-app", context)
    result = run_source(ledger, "mandate", project, "acme-app",
                        mandate_ctx(tmp_path, _sessions, project, {}))
    assert result.evidence == {MANDATE_ID: "the record is no longer in the store"}
    (rec,) = ledger["threads"].values()
    assert rec["state"] == "closed"


def test_desk_mandates_and_other_projects_are_ignored(tmp_path):
    project, _sessions, _context = mandate_world(tmp_path)
    mandates = {MANDATE_ID + "1": a_mandate(id=MANDATE_ID + "1", kind="desk"),
                MANDATE_ID + "2": a_mandate(id=MANDATE_ID + "2", project="other-app")}
    result = src_mandate.collect(project, "acme-app", {}, mandate_ctx(
        tmp_path, _sessions, project, mandates))
    assert result.state == "read" and result.findings == [] and result.evidence == {}


def test_an_unreadable_mandate_store_keeps_the_thread_open(tmp_path):
    project, _sessions, _context = mandate_world(tmp_path)
    ledger = th.load_ledger(tmp_path / "threads", "pk")
    run_source(ledger, "mandate", project, "acme-app", _context)
    broken = ctx(tmp_path, facts=facts_of(tmp_path, _sessions, project),
                 mandates=STORE_UNREADABLE)
    result = run_source(ledger, "mandate", project, "acme-app", broken)
    assert result.state == "unreadable:missing"
    (rec,) = ledger["threads"].values()
    assert rec["state"] == "open"


def test_unreadable_transcript_facts_keep_the_thread_open(tmp_path):
    project, _sessions, _context = mandate_world(tmp_path)
    ledger = th.load_ledger(tmp_path / "threads", "pk")
    run_source(ledger, "mandate", project, "acme-app", _context)

    def broken():
        raise transcripts.FactsUnreadable("the store is not readable")

    result = run_source(ledger, "mandate", project, "acme-app",
                        ctx(tmp_path, facts=broken, mandates={MANDATE_ID: a_mandate()}))
    assert result.state == "unreadable:missing"
    (rec,) = ledger["threads"].values()
    assert rec["state"] == "open"


def test_a_non_dict_mandate_record_is_shape_not_recognised(tmp_path):
    project, _sessions, _context = mandate_world(tmp_path)
    ledger = th.load_ledger(tmp_path / "threads", "pk")
    run_source(ledger, "mandate", project, "acme-app", _context)
    result = run_source(ledger, "mandate", project, "acme-app",
                        mandate_ctx(tmp_path, _sessions, project, {MANDATE_ID: "junk"}))
    assert result.state == "unreadable:shape-not-recognised"
    (rec,) = ledger["threads"].values()
    assert rec["state"] == "open"


def test_an_ended_record_with_no_usable_time_is_shape_not_recognised(tmp_path):
    project, _sessions, _context = mandate_world(tmp_path)
    ledger = th.load_ledger(tmp_path / "threads", "pk")
    run_source(ledger, "mandate", project, "acme-app", _context)
    mandates = {MANDATE_ID: a_mandate(ended={"reason": "ended", "closing": None})}
    result = run_source(ledger, "mandate", project, "acme-app",
                        mandate_ctx(tmp_path, _sessions, project, mandates))
    assert result.state == "unreadable:shape-not-recognised"
    (rec,) = ledger["threads"].values()
    assert rec["state"] == "open"


def test_a_nan_ended_time_is_shape_not_recognised(tmp_path):
    """The wrong pattern held (review finding 2): `json` accepts NaN, and `NaN <= 0`
    is False, so a NaN `ended.at` sailed past every guard into the age arithmetic and
    raised a bare ValueError that sank the whole project scan. A time that is not a
    finite number is not a usable time."""
    project, _sessions, _context = mandate_world(tmp_path)
    mandates = {MANDATE_ID: a_mandate(ended={"at": float("nan"), "reason": "ended",
                                             "closing": None})}
    result = src_mandate.collect(project, "acme-app", {}, mandate_ctx(
        tmp_path, _sessions, project, mandates))
    assert result.state == "unreadable:shape-not-recognised"
    assert result.findings == [] and result.evidence == {}


def test_a_session_that_grew_and_was_then_deleted_still_continues_the_mandate(tmp_path):
    """The wrong pattern held (review finding 6): a fact marked `gone` was dropped
    from the continuation test, although its cached mtime is a real measurement — a
    mandate whose session grew after the end and whose transcript the store then
    deleted read as "not continued": a false create."""
    project, sessions, context = mandate_world(tmp_path)
    path = sessions / transcripts.session_slug(project) / "sess-m1.jsonl"
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(r_tool_result("carrying on", 1.0)) + "\n")
    age_file(path, 1)              # grew an hour ago: after the end two hours ago
    context.facts()                # cached with the grown mtime
    path.unlink()                  # the store's retention removed the transcript
    result = src_mandate.collect(project, "acme-app", {}, mandate_ctx(
        tmp_path, sessions, project, {MANDATE_ID: a_mandate()}))
    assert result.findings == []
    assert result.evidence == {MANDATE_ID: "the session was continued"}


def test_a_label_with_a_newline_prints_one_line(tmp_path):
    """The label is the operator's own words; like cut80, the title collapses its
    whitespace so a newline in a label cannot make a multi-line title."""
    project, _sessions, _context = mandate_world(tmp_path)
    mandates = {MANDATE_ID: a_mandate(label="rollout-agent\nsecond line")}
    result = src_mandate.collect(project, "acme-app", {}, mandate_ctx(
        tmp_path, _sessions, project, mandates))
    assert "\n" not in result.findings[0].title
    assert result.findings[0].title.startswith("rollout-agent second line")


def test_mandate_hours_moves_the_threshold(tmp_path):
    project, _sessions, context = mandate_world(tmp_path)
    strict = ctx(tmp_path, facts=context.facts, mandates={MANDATE_ID: a_mandate()},
                 get=Store({"threads.mandate_hours": "4"}))
    assert src_mandate.collect(project, "acme-app", {}, strict).findings == []


def test_the_title_reports_days_from_48_hours_on(tmp_path):
    project, sessions, _context = mandate_world(tmp_path)
    # the transcript must be unchanged since a THREE-day-old end, not a two-hour one
    age_file(sessions / transcripts.session_slug(project) / "sess-m1.jsonl", 3 * 24 + 2)
    mandates = {MANDATE_ID: a_mandate(ended={"at": NOW - 3 * 86400, "reason": "stopped",
                                             "closing": None})}
    result = src_mandate.collect(project, "acme-app", {}, mandate_ctx(
        tmp_path, sessions, project, mandates))
    assert result.findings[0].title == "rollout-agent: ended (stopped) 3 d ago, not continued"


# --------------------------------------------------------------------------- #
# a successor that loads a handoff and then updates it is not its writer
# --------------------------------------------------------------------------- #

def successor_records() -> list:
    return [
        r_user("/handoff " + HANDOFF_ID, 4),
        r_tool_use("Read", {"file_path": "/x/acme-app/.set/handoff/" + HANDOFF_FILE}, 4, "t1"),
        r_tool_result("# " + HANDOFF_HEADER_LINE, 4, "t1"),
        r_tool_use("Edit", {"file_path": "/x/acme-app/.set/handoff/" + HANDOFF_FILE,
                            "old_string": "mid work", "new_string": "further"}, 3.9, "t2"),
        r_tool_result("edited", 3.9, "t2"),
        r_user("carry on", 3.9),
        r_assistant_text("carrying on", 3.9),
    ]


def test_a_successor_that_loaded_then_edited_the_handoff_took_it_up(tmp_path):
    """The wrong pattern held, measured on the first real scan with the mandate source
    (2026-12-06): an agent ended by itself, the owner restarted it, the new session
    loaded the handoff and then EDITED the same file — which made it a "writer", and
    writers were excluded from "another session saw the header". The ended mandate
    read as not continued while the work was going on in front of the owner."""
    project = tmp_path / "acme-app"
    project.mkdir()
    sessions = tmp_path / "sessions"
    write_handoff(project)
    write_transcript(sessions, project, "writer", writer_records())
    write_transcript(sessions, project, "successor", successor_records())
    facts = {f["session"]: f for f in facts_of(tmp_path, sessions, project)()}
    assert facts["writer"]["handoff_written"] == [HANDOFF_ID]
    assert facts["successor"]["handoff_written"] == []
    assert facts["successor"]["handoff_headers"] == [HANDOFF_ID]
    result = src_handoff.collect(project, "acme-app", {}, ctx(
        tmp_path, facts=facts_of(tmp_path, sessions, project)))
    assert result.findings == []


def test_cached_facts_of_an_older_meaning_are_read_again(tmp_path):
    project = tmp_path / "acme-app"
    project.mkdir()
    sessions = tmp_path / "sessions"
    write_transcript(sessions, project, "successor", successor_records())
    state = tmp_path / "threads"
    transcripts.read_facts(state, project, sessions, NOW)
    cache_path = state / transcripts.FACTS_NAME
    cache = json.loads(cache_path.read_text())
    for entry in cache.values():
        entry.pop("v")
        entry["facts"]["handoff_written"] = [HANDOFF_ID]      # what version 1 recorded
    cache_path.write_text(json.dumps(cache))
    (facts,) = transcripts.read_facts(state, project, sessions, NOW)
    assert facts["handoff_written"] == []
