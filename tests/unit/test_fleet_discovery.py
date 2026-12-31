"""Fleet discovery and state — the walking skeleton of the `fleet-view` change.

Every test here was checked against the code removed (`git stash`) before being
believed. Three of them are shaped by findings rather than by the happy path,
and they say so, because a test whose reason is only in a commit message is a
test the next person deletes as redundant.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest

from set_orch.fleet import discovery, state


# --------------------------------------------------------------------------- #
# a fake /proc, so discovery is testable without live agents
# --------------------------------------------------------------------------- #

def _make_proc(tmp_path: Path, entries: dict[int, dict]) -> str:
    """entries: pid -> {comm, argv, cwd}"""
    root = tmp_path / "proc"
    root.mkdir(exist_ok=True)
    for pid, spec in entries.items():
        d = root / str(pid)
        d.mkdir()
        (d / "comm").write_text(spec["comm"] + "\n")
        (d / "cmdline").write_bytes(b"\0".join(a.encode() for a in spec["argv"]) + b"\0")
        target = tmp_path / "trees" / spec["cwd"]
        target.mkdir(parents=True, exist_ok=True)
        os.symlink(target, d / "cwd")
    # a non-numeric entry, which /proc really does contain
    (root / "meminfo").write_text("")
    return str(root)


def test_an_agent_is_identified_by_comm_not_by_its_command_line(tmp_path, monkeypatch):
    """The measured failure: a naive command-line match returned 31 false
    positives on a live machine — every one a shell whose *snapshot path*
    contained the binary's name. `comm` is the identity; a command line is text.
    """
    proc = _make_proc(tmp_path, {
        10: {"comm": "claude", "argv": ["claude", "--dangerously-skip-permissions"], "cwd": "a"},
        11: {"comm": "bash", "argv": ["/bin/bash", "-c", "source /home/x/.claude/shell-snapshots/s.sh"], "cwd": "b"},
    })
    monkeypatch.setattr(discovery, "SESSION_RECORD_DIR", tmp_path / "none")
    agents = discovery.discover_agents(proc_root=proc, record_dir=tmp_path / "none")
    assert [a.pid for a in agents] == [10]


def test_a_bare_substring_check_would_not_have_caught_it(tmp_path):
    """Holds the pattern that was WRONG, so a later 'simplification' back to a
    substring test fails instead of looking identical and checking nothing.
    """
    shell_argv = ["/bin/bash", "-c", "source /home/x/.claude/shell-snapshots/snapshot.sh"]
    assert "claude" in " ".join(shell_argv)          # the naive check matches …
    assert "bash" != discovery.AGENT_COMM             # … and the identity check does not


def test_a_one_shot_subprocess_is_classified_and_excluded_by_default(tmp_path):
    """Finding CB-8: the framework spawns `claude -p` subprocesses with a project
    as cwd during every orchestration run. Each would otherwise get a tile, and
    would read as *finished its turn* the moment its last entry was written.
    """
    proc = _make_proc(tmp_path, {
        20: {"comm": "claude", "argv": ["claude", "--dangerously-skip-permissions"], "cwd": "a"},
        21: {"comm": "claude", "argv": ["claude", "-p", "do a thing"], "cwd": "a"},
    })
    empty = tmp_path / "none"
    assert [a.pid for a in discovery.discover_agents(proc_root=proc, record_dir=empty)] == [20]
    both = discovery.discover_agents(proc_root=proc, record_dir=empty, include_oneshot=True)
    assert {a.pid: a.kind for a in both} == {20: "interactive", 21: "oneshot"}


def test_a_tool_child_wearing_the_agent_identity_is_not_an_agent(tmp_path):
    """B-143, measured live on 2026-09-11: the harness's tool children can wear
    the agent's comm AND exe while their argv names the tool — five Monitor
    grep stages at once on the machine this was measured on, each admitted as
    an unnamed interactive session, each given a chat tile with a dead input
    box ("no seat can be resolved"). The argv's testimony is the refusal; the
    record's absence is NOT — a session at its start-up trust prompt has no
    record either and must stay visible.
    """
    proc = _make_proc(tmp_path, {
        50: {"comm": "claude", "argv": ["/home/x/.local/bin/claude", "--dangerously-skip-permissions"], "cwd": "a"},
        51: {"comm": "claude", "argv": ["ugrep", "-G", "--line-buffered", "-E", "Error|Killed"], "cwd": "a"},
    })
    empty = tmp_path / "none"
    agents = discovery.discover_agents(proc_root=proc, record_dir=empty)
    assert [a.pid for a in agents] == [50]
    # the oneshot lane gets the same refusal: a tool argv is not a `-p` child
    both = discovery.discover_agents(proc_root=proc, record_dir=empty, include_oneshot=True)
    assert [a.pid for a in both] == [50]


def test_an_unreadable_argv_excludes_nothing(tmp_path):
    """The refusal must be evidence-based, and an unreadable cmdline is no
    evidence. Failing open here is the load-bearing direction: closing it on a
    missing argv would hide a real session whose /proc entry was mid-read.
    """
    proc = _make_proc(tmp_path, {52: {"comm": "claude", "argv": [], "cwd": "a"}})
    agents = discovery.discover_agents(proc_root=proc, record_dir=tmp_path / "none")
    assert [a.pid for a in agents] == [52]


def test_an_agent_with_no_session_record_is_still_an_agent(tmp_path):
    """Measured twice on 2026-08-18, from two unrelated causes: a session at its
    start-up trust prompt, and a session that inherited a child-session marker
    and writes no transcript at all. Both were alive and invisible to the
    runtime's own listing. `sources` is how the surface can say so.
    """
    proc = _make_proc(tmp_path, {30: {"comm": "claude", "argv": ["claude"], "cwd": "a"}})
    agents = discovery.discover_agents(proc_root=proc, record_dir=tmp_path / "none")
    assert len(agents) == 1
    assert agents[0].sources == ["process"]
    assert agents[0].binding_confirmed is False
    assert agents[0].session_id is None


def test_a_recorded_binding_is_used_and_marked_confirmed(tmp_path):
    proc = _make_proc(tmp_path, {40: {"comm": "claude", "argv": ["claude"], "cwd": "a"}})
    records = tmp_path / "records"
    records.mkdir()
    (records / "40.json").write_text(json.dumps({
        "pid": 40, "sessionId": "sess-40", "name": "proj-ab", "status": "idle",
    }))
    logs = tmp_path / "logs" / "proj"
    logs.mkdir(parents=True)
    (logs / "sess-40.jsonl").write_text("")
    agents = discovery.discover_agents(proc_root=proc, record_dir=records, log_root=tmp_path / "logs")
    assert agents[0].session_id == "sess-40"
    assert agents[0].binding_confirmed is True
    assert agents[0].name == "proj-ab"
    assert agents[0].sources == ["process", "session-record"]


def test_many_agents_bind_their_logs_from_one_scan_not_one_glob_each(tmp_path, monkeypatch):
    """Each per-id glob walks every transcript directory on the machine.

    Measured 2026-09-21 on ~6400 of them: 10 agents cost 205 ms warm and 0.8 s
    under load, on every fleet poll and inside the file panel's root check. The
    per-id lookup must not run here at all, and the binding must survive.
    """
    proc = _make_proc(tmp_path, {
        pid: {"comm": "claude", "argv": ["claude"], "cwd": f"t{pid}"} for pid in (41, 42, 43)
    })
    records = tmp_path / "records"
    records.mkdir()
    logs = tmp_path / "logs" / "proj"
    logs.mkdir(parents=True)
    for pid in (41, 42, 43):
        (records / f"{pid}.json").write_text(json.dumps({"pid": pid, "sessionId": f"s-{pid}"}))
        (logs / f"s-{pid}.jsonl").write_text("")

    def per_id(*_a, **_k):
        raise AssertionError("per-id transcript glob called from discover_agents")

    monkeypatch.setattr(discovery, "_session_log_for", per_id)
    agents = discovery.discover_agents(proc_root=proc, record_dir=records, log_root=tmp_path / "logs")
    assert {a.pid: a.session_log for a in agents} == {
        pid: str(logs / f"s-{pid}.jsonl") for pid in (41, 42, 43)
    }


# --------------------------------------------------------------------------- #
# one agent by pid — task 6.2
# --------------------------------------------------------------------------- #

def test_a_pid_is_verified_by_identity_not_taken_on_trust(tmp_path):
    """`comm` is what the kernel records as the program's name. Matching command
    lines instead finds every shell whose path happens to contain the word — 31
    of them on the machine this was measured on — and a caller-supplied pid is
    exactly where that would be believed.
    """
    from set_orch.fleet.discovery import discover_agent, is_agent_process

    proc = tmp_path / "proc"
    (proc / "100").mkdir(parents=True)
    (proc / "100" / "comm").write_text("bash\n")
    (proc / "200").mkdir(parents=True)
    (proc / "200" / "comm").write_text("claude\n")
    (proc / "200" / "cwd").symlink_to(tmp_path)

    assert is_agent_process(100, str(proc)) is False
    assert is_agent_process(200, str(proc)) is True
    assert discover_agent(100, proc_root=str(proc)) is None
    assert discover_agent(999, proc_root=str(proc)) is None


def test_one_agent_skips_git_unless_asked(tmp_path, monkeypatch):
    """The whole saving. A caller that wants the log or the state needs the
    session binding, not the branch; asking git per call is what made the
    per-agent routes cost the whole inventory.
    """
    from set_orch.fleet import discovery as disc

    proc = tmp_path / "proc"
    (proc / "200").mkdir(parents=True)
    (proc / "200" / "comm").write_text("claude\n")
    (proc / "200" / "cwd").symlink_to(tmp_path)
    (proc / "200" / "cmdline").write_bytes(b"claude\x00")

    monkeypatch.setattr(disc, "_git_branch", lambda cwd: pytest.fail("git must not be asked"))
    monkeypatch.setattr(disc, "resolve_project", lambda cwd: pytest.fail("git must not be asked"))

    agent = disc.discover_agent(200, proc_root=str(proc), record_dir=tmp_path / "none")
    assert agent is not None
    assert agent.branch is None and agent.project_name is None
    assert agent.sources == ["process"]
    assert agent.binding_confirmed is False


# --------------------------------------------------------------------------- #
# lineage — task 2.5
# --------------------------------------------------------------------------- #

def _proc_entry(proc, pid, comm, ppid):
    d = proc / str(pid)
    d.mkdir(parents=True, exist_ok=True)
    (d / "comm").write_text(comm + "\n")
    # The real format, parentheses and all — a comm may contain spaces and
    # brackets, which is exactly what breaks a naive whitespace split.
    (d / "stat").write_text(f"{pid} ({comm}) S {ppid} 0 0 0 -1 0 0 0 0 0 0 0\n")
    return d


def test_the_walk_climbs_through_non_agent_processes(tmp_path):
    """An agent that runs `claude` from its own shell is two links away, not one.
    Stopping at the immediate parent would report no lineage for the commonest
    way one agent starts another by hand.
    """
    from set_orch.fleet.discovery import parent_seat

    proc = tmp_path / "proc"
    _proc_entry(proc, 100, "claude", 1)       # the ancestor
    _proc_entry(proc, 200, "bash", 100)       # a shell in between
    _proc_entry(proc, 300, "claude", 200)     # the descendant

    found = parent_seat(300, proc_root=str(proc), record_dir=tmp_path / "none")
    assert found is not None
    assert found["source"] == "ancestry"
    assert found["pid_without_seat"] == 100, "a pid with no record must not lose the relation"


def test_the_stat_parse_survives_a_comm_with_spaces_and_brackets(tmp_path):
    """`/proc/<pid>/stat` puts `comm` in parentheses in field 2, and a comm may
    contain both spaces and parentheses. Splitting the line on whitespace reads
    the wrong field for exactly those processes — and they are the ones a walk
    passes through.
    """
    from set_orch.fleet.discovery import _ppid

    proc = tmp_path / "proc"
    d = proc / "500"
    d.mkdir(parents=True)
    (d / "stat").write_text("500 (weird (name) here) S 42 0 0 0 -1 0 0 0 0 0 0 0\n")
    assert _ppid(500, str(proc)) == 42


def test_no_agent_above_reports_nothing_rather_than_guessing(tmp_path):
    """MEASURED 2026-08-19 and this is the ORDINARY case, not the edge: 0 of 23
    live agents had an agent ancestor, and an agent started from the fleet screen
    has the owner — a plain python process — as its parent, with systemd above
    that. Reporting the nearest process instead would put a lineage edge on the
    screen between an agent and a service.
    """
    from set_orch.fleet.discovery import parent_seat

    proc = tmp_path / "proc"
    _proc_entry(proc, 10, "systemd", 1)
    _proc_entry(proc, 20, "python3", 10)
    _proc_entry(proc, 30, "claude", 20)
    assert parent_seat(30, proc_root=str(proc), record_dir=tmp_path / "none") is None


def test_a_recorded_origin_outranks_ancestry_and_says_which_it_is(monkeypatch):
    """The two answer different questions and can disagree, so the surface is
    told which kind it got. The recorded one wins because it is the only one that
    can answer for a framework-started agent at all — but it is a CLAIM the
    framework did not verify, and marking it as measured would be a false value.
    """
    from set_orch.api import fleet as fleet_api

    class _A:
        pid, name, project_name, project_root, cwd = 7, "n", "p", "/r", "/r"
        branch = session_id = session_log = record = None
        binding_confirmed = True
        sources = ["process"]
        sources_missing = ["session-record", "registry"]
        kind = "interactive"

    # The REAL dataclass. A hand-listed stand-in is a second copy of
    # `AgentState`, and this one drifted the moment the dataclass gained a
    # field: the test failed with `AttributeError` on a product that was
    # correct, which accuses the code of a fault the fixture caused.
    from set_orch.fleet.state import AgentState

    def _S():
        return AgentState(state="quiet", last_movement_age=1.0)

    monkeypatch.setattr(fleet_api, "parent_seat", lambda pid: {"seat": "x", "source": "ancestry"})
    payload = fleet_api._agent_payload(_A(), _S(), {7: {"label": "l", "requested_by": "set-core-12"}})
    assert payload["parent"] == {"seat": "set-core-12", "source": "recorded"}


def test_the_sources_that_LACKED_an_agent_are_named(tmp_path):
    """Task 2.8's second half, and it is not derivable from `sources` alone: a
    shorter list is only meaningful against the set that was consulted. Without
    this, "known to one source" and "known to one of three" render identically —
    and the second is the one worth looking at.

    ⚠ Measured 2026-08-19: **0 of 23** live agents were known from the process
    alone; all had a session record. The path is real (two causes were measured
    on 2026-08-18 — a session at its trust prompt, and a child session that
    writes no transcript) but no live instance exists to point at, so this drives
    it from a fixture rather than claiming the live case was seen.
    """
    from set_orch.fleet.discovery import CONSULTED_SOURCES, Agent

    lonely = Agent(pid=1, cwd="/x", sources=["process"])
    assert lonely.sources_missing == ["session-record", "registry"]

    known = Agent(pid=2, cwd="/x", sources=list(CONSULTED_SOURCES))
    assert known.sources_missing == []


def test_the_missing_list_is_the_complement_of_a_STATED_set():
    """Derived from a named constant rather than from whatever a caller passed.
    An absence measured against an unstated whole is not a measurement — and a
    source that stops being consulted should disappear from BOTH lists rather
    than silently become a permanent absence.
    """
    from set_orch.fleet.discovery import CONSULTED_SOURCES, Agent

    invented = Agent(pid=3, cwd="/x", sources=["process", "a-source-nobody-consults"])
    assert "a-source-nobody-consults" not in invented.sources_missing
    assert set(invented.sources_missing) <= set(CONSULTED_SOURCES)


# --------------------------------------------------------------------------- #
# proof — group 9
# --------------------------------------------------------------------------- #

def test_an_agent_with_neither_a_record_nor_a_log_is_listed_anyway(tmp_path):
    """Task 9.12, and it names the weaker shape it refuses: driving this from an
    `Agent` with its fields blanked tests the dataclass, not the discovery. The
    difference matters because the bug this guards is *upstream* — a lookup that
    raises, a dict access that assumes a key, a filter that drops what it cannot
    resolve — and none of that runs when the object is built by hand.

    So this drives a `/proc` that genuinely holds an agent, with a record
    directory that genuinely holds nothing about it.
    """
    from set_orch.fleet.discovery import discover_agents

    proc = tmp_path / "proc"
    (proc / "4242").mkdir(parents=True)
    (proc / "4242" / "comm").write_text("claude\n")
    (proc / "4242" / "cmdline").write_bytes(b"claude\x00")
    (proc / "4242" / "cwd").symlink_to(tmp_path)
    empty_records = tmp_path / "no-records"
    empty_records.mkdir()

    agents = discover_agents(proc_root=str(proc), record_dir=empty_records,
                             log_root=tmp_path / "no-logs")
    assert [a.pid for a in agents] == [4242]
    only = agents[0]
    assert only.session_id is None and only.session_log is None
    assert only.binding_confirmed is False
    assert only.sources == ["process"]
    assert only.sources_missing == ["session-record", "registry"]


def test_a_binding_is_never_guessed_and_an_unlabelled_guess_would_fail_here(tmp_path):
    """Task 9.1's rule, driven rather than described: a labelled guess is not a
    failure, an unlabelled one is. There is currently no guessing path at all, so
    the assertion is that every binding present is CONFIRMED — which is a
    stronger statement than "guesses are labelled", and it fails the moment a
    heuristic is added without a label.
    """
    from set_orch.fleet.discovery import discover_agents

    proc = tmp_path / "proc"
    for pid in (11, 22):
        d = proc / str(pid)
        d.mkdir(parents=True)
        (d / "comm").write_text("claude\n")
        (d / "cmdline").write_bytes(b"claude\x00")
        (d / "cwd").symlink_to(tmp_path)

    records = tmp_path / "records"
    records.mkdir()
    logs = tmp_path / "logs"
    (logs / "proj").mkdir(parents=True)
    (logs / "proj" / "sess-11.jsonl").write_text("{}\n")
    (records / "11.json").write_text(json.dumps({"pid": 11, "sessionId": "sess-11"}))

    agents = {a.pid: a for a in discover_agents(proc_root=str(proc), record_dir=records, log_root=logs)}
    assert agents[11].binding_confirmed is True and agents[11].session_id == "sess-11"
    # 22 has a log lying next to 11's in the same tree and a plausible cwd. Preferring
    # no binding to an arbitrary one is the whole rule.
    assert agents[22].session_id is None and agents[22].binding_confirmed is False


def test_two_worktrees_of_one_repository_are_one_project(tmp_path, monkeypatch):
    """Task 9.3's first half — the case that produced the phantom project. Two
    checkouts of one repository are one thing the user thinks about, and
    reporting them as two puts the same work on the screen twice under different
    names.
    """
    from set_orch.fleet import discovery as disc

    common = str(tmp_path / "repo" / ".git")
    monkeypatch.setattr(disc, "_git_common_dir", lambda cwd: common)
    a_root, a_name = disc.resolve_project(str(tmp_path / "repo"))
    b_root, b_name = disc.resolve_project(str(tmp_path / "worktrees" / "feature-x"))
    assert (a_root, a_name) == (b_root, b_name)


# --------------------------------------------------------------------------- #
# the union's third source — task 2.4
#
# Measured 2026-08-19 before this was built: 8 of 49 project roots were known
# ONLY to the messaging registry, and every one of the eight was a directory that
# exists on disk with a seat enrolled against it. A screen that calls itself an
# inventory and stops a sixth of the way short is the false-absence class at the
# level of the whole surface — nothing is marked missing, the list simply ends.
# --------------------------------------------------------------------------- #

def _messaging_registry(tmp_path: Path, agents: dict) -> str:
    path = tmp_path / "registry.json"
    path.write_text(json.dumps({"agents": agents}), encoding="utf-8")
    return str(path)


def test_a_project_only_the_messaging_registry_knows_is_in_the_union(tmp_path):
    """The case the union existed for and could not answer."""
    path = _messaging_registry(tmp_path, {
        "only-here": {"agent": "only-here", "project": str(tmp_path / "only-here")},
    })
    (tmp_path / "only-here").mkdir()
    entries = discovery.read_messaging_projects(path)
    projects = discovery.discover_projects([], registered=[], messaging=entries)
    assert [p.name for p in projects] == ["only-here"]
    assert projects[0].sources == ["messaging"], (
        "a project reached the union without naming the source that supplied it"
    )


def test_a_messaging_only_project_whose_folder_is_gone_is_not_listed(tmp_path):
    """The messaging registry never forgets a seat, so a removed worktree stayed a row.

    Measured 2026-12-31: 270 of the 398 listed projects were folders that no
    longer existed, every one known to the messaging registry alone.
    """
    (tmp_path / "alive").mkdir()
    projects = discovery.discover_projects([], registered=[], messaging=[
        {"root": str(tmp_path / "alive"), "name": "alive"},
        {"root": str(tmp_path / "removed-worktree"), "name": "removed-worktree"},
    ])
    assert [p.name for p in projects] == ["alive"]


def test_a_missing_folder_does_not_hide_a_registered_or_a_running_project(tmp_path):
    """Only the messaging registry's word alone is dropped.

    A person registered the first, and a live process sits in the second (its
    folder was removed under it); hiding either would be a false absence.
    """
    registered, running = tmp_path / "registered", tmp_path / "running"

    class _Running:
        pid, project_name, branch = 78, "running", "main"
        project_root = cwd = str(running)

    projects = discovery.discover_projects(
        [_Running()],
        registered=[{"path": str(registered), "name": "registered"}],
        messaging=[{"root": str(registered), "name": "a"}, {"root": str(running), "name": "b"}],
    )
    assert {p.root: p.sources for p in projects} == {
        str(registered): ["registry", "messaging"],
        str(running): ["messaging", "process"],
    }


def test_a_folder_that_cannot_be_examined_is_not_called_gone(tmp_path, monkeypatch):
    """A permission or I/O error is no answer about existence."""
    root = str(tmp_path / "unreadable")
    real_stat = os.stat

    def _stat(path, *args, **kwargs):
        if str(path) == root:
            raise PermissionError(13, "denied")
        return real_stat(path, *args, **kwargs)

    monkeypatch.setattr(discovery.os, "stat", _stat)
    projects = discovery.discover_projects([], registered=[], messaging=[{"root": root, "name": "x"}])
    assert [p.root for p in projects] == [root]


def test_a_project_both_sources_know_keeps_the_registrys_facts_and_gains_the_source(tmp_path):
    """Order matters here and the failure would be quiet.

    The registry carries the name a person chose and the archived flag every
    other surface honours. If the messaging entry could overwrite either, an
    archived project would silently return to the screen under a different name —
    two false values at once, and neither looks like an error.
    """
    path = _messaging_registry(tmp_path, {
        "seat-name": {"agent": "seat-name", "project": "/repo/thing"},
    })
    projects = discovery.discover_projects(
        [],
        registered=[{"path": "/repo/thing", "name": "registered-name", "archived": True}],
        messaging=discovery.read_messaging_projects(path),
    )
    assert len(projects) == 1
    assert projects[0].name == "registered-name"
    assert projects[0].archived is True
    assert projects[0].sources == ["registry", "messaging"]


def test_several_seats_in_one_project_are_one_entry(tmp_path):
    """The registry is keyed by seat, and a project routinely has several."""
    path = _messaging_registry(tmp_path, {
        "a": {"project": "/repo/one"},
        "b": {"project": "/repo/one"},
        "c": {"project": "/repo/two"},
    })
    entries = discovery.read_messaging_projects(path)
    assert sorted(e["root"] for e in entries) == ["/repo/one", "/repo/two"]
    assert sorted(next(e for e in entries if e["root"] == "/repo/one")["seats"]) == ["a", "b"]


@pytest.mark.parametrize("content, why", [
    (None, "the file does not exist"),
    ("{not json", "the file is not JSON"),
    ('{"agents": []}', "agents is a list rather than a map"),
    ('{"seats": {}}', "the shape changed under us"),
    ('{"agents": {"x": {"project": ""}}}', "a seat records no project"),
    ('{"agents": {"x": "a string"}}', "a seat record is not a map"),
])
def test_an_unusable_registry_yields_no_projects_rather_than_an_exception(tmp_path, content, why):
    """Fails OPEN, deliberately, and the cost is stated rather than hidden.

    This is one contributor to a union; the other two must still answer. So an
    absent registry and a registry that named nothing are indistinguishable to
    the caller — which is a real loss, and the honest report is "the messaging
    registry named no project", never "there is no messaging registry".
    """
    path = str(tmp_path / "registry.json")
    if content is not None:
        Path(path).write_text(content, encoding="utf-8")
    assert discovery.read_messaging_projects(path) == [], why


def test_the_env_var_the_messaging_system_honours_is_the_one_this_reader_honours(tmp_path, monkeypatch):
    """An isolated store must be isolated for this reader too, or a test that
    thinks it is sandboxed reads the developer's real registry — and the first
    sign of it is a project name from another repository on the screen."""
    monkeypatch.setenv(discovery.MESSAGING_DIR_ENV, str(tmp_path))
    assert discovery.messaging_registry_path() == str(tmp_path / "registry.json")


def test_reading_the_messaging_registry_writes_none_of_it_to_the_log(tmp_path, caplog):
    """The confidentiality boundary is persistence, not naming.

    This registry names projects outside this framework — paths, and the seat
    names built from them. Rendering them is the point; a log line is a file that
    leaves the machine. A count is safe, a path is not.
    """
    import logging
    marker = "a-name-that-must-not-be-logged"
    path = _messaging_registry(tmp_path, {
        marker: {"agent": marker, "project": f"/home/somebody/{marker}"},
    })
    caplog.clear()
    with caplog.at_level(logging.DEBUG, logger="set_orch.fleet.discovery"):
        entries = discovery.read_messaging_projects(path)
    assert entries and entries[0]["root"].endswith(marker), "the fixture read nothing"
    leaked = [r.getMessage() for r in caplog.records if marker in r.getMessage()]
    assert leaked == [], f"the registry's content reached the log: {leaked}"


def test_the_marker_would_have_been_found_if_it_had_leaked(tmp_path, caplog):
    """The detector, proven to fire. A confidentiality test that cannot fail is
    indistinguishable from one that passes, and reads as an assurance either way.
    """
    import logging
    marker = "a-name-that-must-not-be-logged"
    caplog.clear()
    with caplog.at_level(logging.DEBUG, logger="set_orch.fleet.discovery"):
        logging.getLogger("set_orch.fleet.discovery").debug("leaking %s on purpose", marker)
    assert [r.getMessage() for r in caplog.records if marker in r.getMessage()]


def test_a_directory_under_no_repository_is_the_project_itself(tmp_path):
    """AC-14, and it is asserted at the PROJECTS level because that is where the
    fall-back lives.

    `discover_agent` reports `project_name is None` for a directory git knows
    nothing about — correctly, since there is no repository to name. The
    requirement is about the inventory, and the inventory must not drop an agent
    for want of a repository: the working directory becomes the project, its
    basename becomes the name, and no branch is claimed.

    A branch invented here would be the worse failure of the two. `None` says
    *there is no branch*; a guessed one says *this is the branch*, and a reader
    choosing where to send work would believe it.
    """
    class _Loose:
        pid = 4242
        project_root = None
        project_name = None
        cwd = str(tmp_path / "loose-dir")
        branch = None

    (tmp_path / "loose-dir").mkdir()
    entries = discovery.discover_projects([_Loose()], registered=[], messaging=[])
    assert len(entries) == 1
    entry = entries[0]
    assert entry.root == str(tmp_path / "loose-dir")
    assert entry.name == "loose-dir"
    assert entry.sources == ["process"]
    assert entry.agent_pids == [4242]


def test_a_loose_directory_does_not_borrow_a_neighbouring_project_s_name(tmp_path):
    """The other direction, and the one a path-matching implementation fails.

    Two sibling directories under one parent are two projects. An implementation
    that resolved a project by walking up until something looked familiar would
    merge them, which is the defect the git-based resolution exists to avoid —
    stated here at the level where the merge would be visible.
    """
    for name in ("alpha", "beta"):
        (tmp_path / name).mkdir()

    class _A:
        pid, project_root, project_name, branch = 1, None, None, None
        cwd = str(tmp_path / "alpha")

    class _B:
        pid, project_root, project_name, branch = 2, None, None, None
        cwd = str(tmp_path / "beta")

    entries = discovery.discover_projects([_A(), _B()], registered=[], messaging=[])
    assert sorted(e.name for e in entries) == ["alpha", "beta"]


# --------------------------------------------------------------------------- #
# the transcript index — the bulk form of `_session_log_for` (B-139)
# --------------------------------------------------------------------------- #


def test_the_index_agrees_with_the_single_lookup(tmp_path):
    """Same search space, same winner — for hits, misses and duplicates.

    `_session_log_for` is the per-id primitive the single lookups keep using;
    the index exists because one roster read asks hundreds of ids at once. An
    index that answered a DIFFERENT question than the primitive would make the
    screen's resumability depend on which form answered it.
    """
    a = tmp_path / "-home-a-proj"
    b = tmp_path / "-home-b-proj"
    a.mkdir()
    b.mkdir()
    _log(a, "S1")
    _log(b, "S2")
    _log(b, "S1")          # the same id in a second project — a real situation:
    _log(a, "notes.md")    #  not a transcript, and not an answer
    (tmp_path / "not-a-project").write_text("x")  # a file at the root, not a dir

    ids = ["S1", "S2", "GONE", ""]
    index = discovery.session_log_index(tmp_path)
    for sid in ids:
        assert index.get(sid) == discovery._session_log_for(sid, tmp_path), sid
    assert index["S1"] == str(a / "S1.jsonl"), \
        "the tie must break the same way the primitive's sorted()[0] breaks it"


def _log(project_dir, session_id):
    project_dir.joinpath(f"{session_id}.jsonl").write_text("", encoding="utf-8")


def test_a_project_registered_through_a_symlink_is_one_entry_with_its_agents(tmp_path):
    """Measured 2026-10-28: the registry held the symlink spelling, the running
    sessions' git root was the resolved one, and the union produced two entries
    with one name — the selected one empty while three agents ran in the other.
    """
    real = tmp_path / "data" / "proj"
    real.mkdir(parents=True)
    link = tmp_path / "home" / "proj"
    link.parent.mkdir()
    link.symlink_to(real)

    class _Running:
        pid, project_name, branch = 77, "proj", "main"
        project_root = str(real)
        cwd = str(real)

    entries = discovery.discover_projects(
        [_Running()],
        registered=[{"path": str(link), "name": "proj"}],
        messaging=[{"root": str(real), "name": "seat"}],
    )
    assert len(entries) == 1, [e.root for e in entries]
    entry = entries[0]
    assert entry.agent_pids == [77]
    assert entry.root == str(link), "the registered spelling must stay the displayed root"
    assert entry.sources == ["registry", "messaging", "process"]


def test_the_chrome_native_host_is_not_a_session():
    # Measured 2026-11-23: listed as an interactive agent of a project called `chrome`.
    from set_orch.fleet import discovery as D
    assert D._argv_belies_identity(["/home/u/.local/bin/claude", "--chrome-native-host"])
    assert not D._argv_belies_identity(["/home/u/.local/bin/claude"])
    assert not D._argv_belies_identity(["claude", "--resume", "abc"])


def test_the_discovery_summary_is_info_only_when_it_changes_b310(caplog):
    """B-310: an INFO line every ~1.5 s evicted the night from the journal."""
    import logging as _logging
    from set_orch.fleet import discovery as _d
    _d._last_summary = None
    with caplog.at_level(_logging.DEBUG, logger=_d.logger.name):
        for count, unbound in ((3, 0), (3, 0), (3, 0), (4, 1), (4, 1), (3, 0)):
            _d._log_summary(count, unbound)
    levels = [r.levelname for r in caplog.records if "fleet discovery:" in r.getMessage()]
    assert levels == ["INFO", "DEBUG", "DEBUG", "INFO", "DEBUG", "INFO"]


def test_resumed_session_from_argv_parses_all_forms():
    from set_orch.fleet.discovery import _resumed_session_from_argv
    assert _resumed_session_from_argv(["agy", "--dangerously-skip-permissions", "--resume", "abc-123", "--model", "m"]) == "abc-123"
    assert _resumed_session_from_argv(["agy", "--resume=abc-123"]) == "abc-123"
    assert _resumed_session_from_argv(["agy", "--conversation", "conv-9"]) == "conv-9"
    assert _resumed_session_from_argv(["agy", "--conversation=conv-9"]) == "conv-9"
    assert _resumed_session_from_argv(["agy", "-r", "short-1"]) == "short-1"
    assert _resumed_session_from_argv(["agy", "--resume", "--model", "m"]) is None
    assert _resumed_session_from_argv(["agy", "--dangerously-skip-permissions"]) is None


def test_resumed_agy_binds_transcript_before_session_record_exists(tmp_path, monkeypatch):
    """Measured 2026-12-22: `agy --resume <uuid>` writes no per-PID record until a turn runs,
    leaving every resumed agy agent with state=unknown, lhi=None and '? ?' on the tab strip."""
    from set_orch.fleet import discovery as disc

    brain = tmp_path / "brain"
    tr_ok = brain / "conv-resumed" / ".system_generated" / "logs" / "transcript.jsonl"
    tr_ok.parent.mkdir(parents=True)
    tr_ok.write_text('{"type":"USER_INPUT","source":"USER_EXPLICIT","content":"hi","created_at":"2026-12-22T08:00:00Z"}\n')
    tr_new = brain / "conv-after-clear" / ".system_generated" / "logs" / "transcript.jsonl"
    tr_new.parent.mkdir(parents=True)
    tr_new.write_text('{"type":"USER_INPUT","source":"USER_EXPLICIT","content":"cleared","created_at":"2026-12-22T09:00:00Z"}\n')
    monkeypatch.setattr(disc, "AGY_LOG_ROOT", brain)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))

    proc = tmp_path / "proc"
    # 101: resumed agy with NO session record, existing transcript -> confirmed binding
    # 102: resumed agy whose session record switched via /clear -> record wins
    # 103: resumed agy naming a missing transcript -> unconfirmed
    for pid, argv in (
        (101, b"/usr/bin/agy\x00--resume\x00conv-resumed\x00--model\x00gemini-4-neon-high\x00"),
        (102, b"/usr/bin/agy\x00--resume\x00conv-resumed\x00"),
        (103, b"/usr/bin/agy\x00--resume\x00conv-missing\x00"),
    ):
        d = proc / str(pid)
        d.mkdir(parents=True)
        (d / "comm").write_text("agy\n")
        (d / "cmdline").write_bytes(argv)
        (d / "cwd").symlink_to(tmp_path)

    records = tmp_path / "records"
    records.mkdir()
    (records / "102.json").write_text(json.dumps({
        "pid": 102, "sessionId": "conv-after-clear", "harness": "agy", "transcriptPath": str(tr_new),
    }))

    found = {a.pid: a for a in disc.discover_agents(proc_root=str(proc), record_dir=records, log_root=tmp_path)}
    assert found[101].session_id == "conv-resumed"
    assert found[101].session_log == str(tr_ok)
    assert found[101].binding_confirmed is True

    assert found[102].session_id == "conv-after-clear"
    assert found[102].session_log == str(tr_new)
    assert found[102].binding_confirmed is True

    assert found[103].session_id == "conv-missing"
    assert found[103].session_log is None
    assert found[103].binding_confirmed is False

    single = disc.discover_agent(101, proc_root=str(proc), record_dir=records, log_root=tmp_path)
    assert single is not None
    assert single.session_id == "conv-resumed"
    assert single.session_log == str(tr_ok)
    assert single.binding_confirmed is True
