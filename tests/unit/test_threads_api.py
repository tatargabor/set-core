"""`/api/fleet/threads` — the summary the fleet header reads, and Drop/Later
(change thread-ledger-collect, task 4.1).

The ledgers are seeded by hand, not through a scan: the scan is covered by
`test_threads_cli.py` and the sources by `test_threads_sources.py`; what this
file holds is the WIRE — the summary's shape, the stale and unreadable marks,
and the status codes of the two actions. State is isolated by pointing the
threads state directory and the registry at tmp_path through the reader world
the API builds per request.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from set_orch.server import create_app
from set_orch.threads import cli as tcli
from set_orch.threads import ledger as th

NOW = time.time()

TID = "aaaabbbbcccc"

CID = "dddd00001111"


def candidate(cid, *, first_seen=NOW - 3 * 86400, state_word="started-not-finished",
              trace_result=None, trace_observation=None):
    """A candidate record in the shape the finder's `_store` writes."""
    return {
        "id": cid, "project": "acme-app",
        "title": "a session left the fast-login change unfinished",
        "source": "found", "origin": "found", "state": "candidate",
        "source_key": f"sess-1:{cid}", "pointer": "sess-1", "pointer_kind": "session",
        "session": "sess-1", "quote": "the fast-login change still has task 5.1 unticked",
        "state_word": state_word, "trace": "change fast-login, task 5.1",
        "model": "glm-5.3", "first_seen": first_seen, "last_seen": NOW,
        "later_until": None, "closed": None, "session_end": NOW - 3600,
        **({"trace_result": trace_result} if trace_result is not None else {}),
        **({"trace_observation": trace_observation} if trace_observation is not None else {}),
    }


class Store(dict):
    def __call__(self, key, project=None, default=None):
        return dict.get(self, key, default)


@pytest.fixture
def env(tmp_path, monkeypatch):
    state = tmp_path / "threads-state"
    repo = tmp_path / "acme-app"
    repo.mkdir(parents=True)
    monkeypatch.setenv("SET_THREADS_DIR", str(state))
    orig_world = tcli.World
    monkeypatch.setattr(tcli, "World", lambda: orig_world(
        projects=lambda: [{"name": "acme-app", "path": str(repo)}],
        get=Store(),
        state_dir=state,
    ))
    return SimpleNamespace(state=state, repo=repo)


@pytest.fixture
def client(env):
    return TestClient(create_app())


def ledger_file(env) -> Path:
    return env.state / f"{th.project_key(env.repo.resolve())}.json"


def seed(env, *, last_scan=NOW, source_states=None, threads=None) -> None:
    """One readable ledger for the registered project. `threads` defaults to one
    open `change` thread with a file pointer, so a test that wants none says so."""
    if threads is None:
        threads = {TID: {
            "id": TID, "project": "acme-app", "source": "change",
            "title": "fast-login: 1 of 2 tasks, no commit for 20 days",
            "pointer": "openspec/changes/fast-login/tasks.md", "pointer_kind": "file",
            "state": "open", "first_seen": NOW - 5 * 86400, "last_seen": NOW,
            "later_until": None, "closed": None}}
    sources = {name: {"state": "read", "at": last_scan} for name in th.SOURCES_ALL}
    for name, state in (source_states or {}).items():
        sources[name] = {"state": state, "at": last_scan}
    env.state.mkdir(parents=True, exist_ok=True)
    ledger_file(env).write_text(json.dumps({
        "project": "acme-app", "last_scan": last_scan,
        "sources": sources, "threads": threads}))


def read_threads(env) -> dict:
    return json.loads(ledger_file(env).read_text())["threads"]


# --------------------------------------------------------------------------- #
# the summary
# --------------------------------------------------------------------------- #

def test_summary_shape_client_and_pointer(env, client):
    seed(env)
    data = client.get("/api/fleet/threads").json()
    assert data["schema"] == "set-threads/1"
    assert data["stale"] is False and data["total_open"] == 1
    assert data["unreadable_ledgers"] == 0 and data["unreadable_sources"] == []
    (project,) = data["projects"]
    assert project["project"] == "acme-app"
    assert project["root"] == str(env.repo.resolve())
    assert project["counts"] == {"change": 1}
    (row,) = project["threads"]
    assert row["id"] == TID and row["source"] == "change" and row["state"] == "open"
    assert row["age_days"] == 5 and row["first_seen"] == NOW - 5 * 86400
    assert row["pointer"] == "openspec/changes/fast-login/tasks.md"
    assert row["pointer_abs"] == str(env.repo / "openspec" / "changes" / "fast-login" / "tasks.md")
    assert row["title"].startswith("fast-login")


def test_the_scan_age_and_the_stale_mark(env, client):
    seed(env, last_scan=NOW - 4 * 3600)
    data = client.get("/api/fleet/threads").json()
    assert data["stale"] is True and data["scan_age_s"] >= 4 * 3600
    assert data["last_scan"] == NOW - 4 * 3600


def test_no_scan_ran_is_stale_not_calm(env, client):
    data = client.get("/api/fleet/threads").json()
    assert data["stale"] is True and data["last_scan"] is None and data["scan_age_s"] is None
    assert data["total_open"] == 0 and data["projects"] == []


def test_an_unreadable_source_is_reported_not_folded_into_zero(env, client):
    seed(env, source_states={"handoff": "unreadable:missing"})
    data = client.get("/api/fleet/threads").json()
    assert data["unreadable_sources"] == [
        {"project": "acme-app", "source": "handoff", "reason": "unreadable:missing"}]


def test_an_unreadable_ledger_is_counted_and_hides_nothing_as_present(env, client):
    seed(env)
    ledger_file(env).write_text("{not json")
    data = client.get("/api/fleet/threads").json()
    assert data["unreadable_ledgers"] == 1
    assert data["projects"] == [] and data["total_open"] == 0


def test_a_ledger_the_scan_moved_aside_is_counted_not_vanished(env, client):
    """The wrong pattern held (review round 4, finding 1): a ledger the scan
    quarantined (``*.unreadable-<ts>``) matched neither ``*.json`` nor the
    unreadable count, so its project vanished and ``unreadable_ledgers`` said 0 —
    a missing project reported as a complete list."""
    env.state.mkdir(parents=True, exist_ok=True)
    pkey = th.project_key(env.repo.resolve())
    (env.state / f"{pkey}.unreadable-123").write_text("{not json")
    data = client.get("/api/fleet/threads").json()
    assert data["unreadable_ledgers"] == 1
    assert data["projects"] == []


def test_a_moved_aside_ledger_stops_counting_once_the_project_has_a_ledger_again(env, client):
    """The wrong pattern held (review round 5, finding B): the file moved aside was
    counted for ever, so one corrupt ledger kept the mark lit and the panel said the
    project was missing from a list it was on."""
    seed(env)
    pkey = th.project_key(env.repo.resolve())
    (env.state / f"{pkey}.unreadable-123").write_text("{not json")
    data = client.get("/api/fleet/threads").json()
    assert data["unreadable_ledgers"] == 0
    assert [p["project"] for p in data["projects"]] == ["acme-app"]


@pytest.mark.parametrize("bad", [float("nan"), NOW + 86400])
def test_a_scan_time_that_is_not_a_measurement_reads_as_stale(env, client, bad):
    """The wrong pattern held (review round 5, finding C): NaN or a time in the
    future made `now - last_scan > limit` false, so the project read as fresh."""
    seed(env, last_scan=bad)
    data = client.get("/api/fleet/threads").json()
    assert data["stale"] is True
    assert data["projects"][0]["stale"] is True and data["projects"][0]["last_scan"] is None


def test_one_lagging_project_marks_the_summary_stale_and_is_named(env, client, tmp_path,
                                                                 monkeypatch):
    """The wrong pattern held (review round 4, finding 1): ``stale`` followed the
    NEWEST scan of all projects, so one project whose scan kept being skipped kept
    its old counts behind a fresh-looking summary."""
    seed(env, last_scan=NOW - 300)                 # acme-app: scanned five minutes ago
    repo_beta = tmp_path / "beta-app"
    repo_beta.mkdir()
    (env.state / f"{th.project_key(repo_beta.resolve())}.json").write_text(json.dumps({
        "project": "beta-app", "last_scan": NOW - 4 * 3600,
        "sources": {name: {"state": "read", "at": NOW} for name in th.SOURCES_ALL},
        "threads": {}}))
    monkeypatch.setattr(tcli, "World", lambda: SimpleNamespace(
        projects=lambda: [{"name": "acme-app", "path": str(env.repo)},
                          {"name": "beta-app", "path": str(repo_beta)}],
        get=Store(), state_dir=env.state, now=lambda: NOW))
    data = client.get("/api/fleet/threads").json()
    assert data["stale"] is True                   # ANY shown project old, not the newest
    assert data["last_scan"] == NOW - 300          # the newest scan is still reported
    by_name = {p["project"]: p for p in data["projects"]}
    assert by_name["acme-app"]["last_scan"] == NOW - 300
    assert by_name["acme-app"]["stale"] is False
    assert by_name["beta-app"]["last_scan"] == NOW - 4 * 3600
    assert by_name["beta-app"]["stale"] is True


def test_a_project_with_no_scan_of_its_own_marks_the_summary_stale(env, client):
    seed(env, last_scan=None)
    data = client.get("/api/fleet/threads").json()
    assert data["stale"] is True and data["last_scan"] is None
    (project,) = data["projects"]
    assert project["last_scan"] is None and project["stale"] is True


def test_a_project_the_scan_would_not_read_is_hidden_records_kept(env, client, monkeypatch):
    seed(env)
    # a registry that no longer names the project: the old test kept it named, so
    # nothing was hidden and the test passed with the filter removed
    monkeypatch.setattr(tcli, "World", lambda: SimpleNamespace(
        projects=lambda: [], get=Store(), state_dir=env.state, now=lambda: NOW))
    data = client.get("/api/fleet/threads").json()
    assert data["projects"] == [] and data["total_open"] == 0
    # the records stay on disk even when the registry stops naming the project
    assert TID in read_threads(env)


# --------------------------------------------------------------------------- #
# candidates — the finder's unjudged findings, shown apart (thread-ledger-find)
# --------------------------------------------------------------------------- #

def test_candidates_are_listed_apart_with_their_own_fields(env, client):
    seed(env, threads={
        TID: {"id": TID, "project": "acme-app", "source": "change",
              "title": "fast-login: 1 of 2 tasks, no commit for 20 days",
              "pointer": "openspec/changes/fast-login/tasks.md", "pointer_kind": "file",
              "state": "open", "first_seen": NOW - 5 * 86400, "last_seen": NOW,
              "later_until": None, "closed": None},
        CID: candidate(CID, trace_result="still-open", trace_observation="task 5.1 open"),
    })
    data = client.get("/api/fleet/threads").json()
    (project,) = data["projects"]
    (cand,) = project["candidates"]
    assert cand["id"] == CID and cand["age_days"] == 3
    assert cand["title"] == "a session left the fast-login change unfinished"
    assert cand["state_word"] == "started-not-finished"
    assert cand["quote"] == "the fast-login change still has task 5.1 unticked"
    assert cand["trace_result"] == "still-open"
    assert cand["trace_observation"] == "task 5.1 open"
    assert cand["model"] == "glm-5.3"
    assert data["total_candidates"] == 1


def test_a_candidate_carries_who_said_it_and_what_it_is_about(env, client):
    many = [{"project": "proj-b", "kind": "capability", "path": f"openspec/specs/c{i}/spec.md",
             "heading": f"Requirement {i}"} for i in range(5)]
    seed(env, threads={CID: {
        **candidate(CID), "said_by": "person-dictated", "said_at": "2026-12-01T10:00:00Z",
        "about_project": "proj-b", "links": many, "links_state": "searched",
        "links_reason": None}})
    (cand,) = client.get("/api/fleet/threads").json()["projects"][0]["candidates"]
    assert cand["said_by"] == "person-dictated" and cand["said_at"] == "2026-12-01T10:00:00Z"
    assert cand["about_project"] == "proj-b"
    assert cand["links_state"] == "searched" and cand["links_reason"] is None
    assert len(cand["links"]) == 3
    assert cand["links"][0] == {"project": "proj-b", "kind": "capability",
                                "path": "openspec/specs/c0/spec.md", "heading": "Requirement 0"}


def test_a_not_searched_candidate_keeps_its_reason_word(env, client):
    seed(env, threads={CID: {**candidate(CID), "said_by": "person", "links": [],
                             "links_state": "not-searched", "links_reason": "no-index"}})
    (cand,) = client.get("/api/fleet/threads").json()["projects"][0]["candidates"]
    assert (cand["links_state"], cand["links_reason"], cand["links"]) == \
        ("not-searched", "no-index", [])


def test_links_left_beside_a_not_searched_state_are_not_served(env, client):
    """A record update can leave an earlier run's links beside a later `not-searched`;
    served together they would read as found and not searched at once."""
    stale = [{"project": "proj-b", "kind": "capability", "path": "openspec/specs/c0/spec.md",
              "heading": "Requirement 0"}]
    seed(env, threads={CID: {**candidate(CID), "said_by": "person", "about_project": "proj-b",
                             "links": stale, "links_state": "not-searched",
                             "links_reason": "timeout"}})
    (cand,) = client.get("/api/fleet/threads").json()["projects"][0]["candidates"]
    assert (cand["links_state"], cand["links_reason"], cand["links"]) == \
        ("not-searched", "timeout", [])
    assert cand["about_project"] == "proj-b"            # named by script, not by the search


def test_a_candidate_from_before_these_fields_reads_unknown_and_never_searched(env, client):
    seed(env, threads={CID: candidate(CID)})            # no said_by, no links, no state
    (cand,) = client.get("/api/fleet/threads").json()["projects"][0]["candidates"]
    assert cand["said_by"] == "unknown" and cand["said_at"] is None
    assert cand["about_project"] is None and cand["links"] == []
    assert cand["links_state"] == "not-searched" and cand["links_reason"] == "never-searched"


def test_twelve_candidates_change_no_existing_count(env, client):
    """The spec's own scenario: 12 candidates stored, the fleet header count is
    unchanged — `total_open`, every project's counts and its `threads` list are
    exactly what they are without them."""
    threads = {TID: {
        "id": TID, "project": "acme-app", "source": "change",
        "title": "fast-login: 1 of 2 tasks, no commit for 20 days",
        "pointer": "openspec/changes/fast-login/tasks.md", "pointer_kind": "file",
        "state": "open", "first_seen": NOW - 5 * 86400, "last_seen": NOW,
        "later_until": None, "closed": None}}
    for i in range(12):
        cid = f"{i:012x}"
        threads[cid] = candidate(cid)
    seed(env, threads=threads)
    data = client.get("/api/fleet/threads").json()
    assert data["total_candidates"] == 12
    assert data["total_open"] == 1
    (project,) = data["projects"]
    assert project["counts"] == {"change": 1}
    assert [row["id"] for row in project["threads"]] == [TID]
    assert len(project["candidates"]) == 12


def test_a_project_with_candidates_and_no_open_thread_still_appears(env, client):
    seed(env, threads={CID: candidate(CID)})
    data = client.get("/api/fleet/threads").json()
    (project,) = data["projects"]
    assert project["project"] == "acme-app"
    assert project["threads"] == [] and project["counts"] == {}
    assert [cand["id"] for cand in project["candidates"]] == [CID]
    assert data["total_open"] == 0 and data["total_candidates"] == 1


def test_candidates_are_oldest_first_and_an_absent_trace_reads_not_checked(env, client):
    fresh = f"{1:012x}"
    old = f"{2:012x}"
    middle = f"{3:012x}"
    seed(env, threads={
        fresh: candidate(fresh, first_seen=NOW - 86400,
                         trace_result="still-open", trace_observation="task 5.1 open"),
        old: candidate(old, first_seen=NOW - 9 * 86400),
        middle: candidate(middle, first_seen=NOW - 4 * 86400, trace_result="hint"),
    })
    data = client.get("/api/fleet/threads").json()
    (project,) = data["projects"]
    assert [cand["id"] for cand in project["candidates"]] == [old, middle, fresh]
    by_id = {cand["id"]: cand for cand in project["candidates"]}
    assert [by_id[cid]["age_days"] for cid in (old, middle, fresh)] == [9, 4, 1]
    assert by_id[old]["trace_result"] == "not-checked"
    assert by_id[old]["trace_observation"] == ""
    assert by_id[middle]["trace_result"] == "hint"
    assert by_id[middle]["trace_observation"] == ""


@pytest.mark.parametrize("hidden", ["unregistered", "archived", "skipped"])
def test_candidates_of_a_hidden_project_are_not_shown(env, client, monkeypatch, hidden):
    """Archived, `threads.skip`-matched and unregistered projects are hidden the
    way the summary already hides their threads — records kept on disk. Each of
    the three is its own case: with only the unregistered one tested, dropping the
    archived or the skip condition from the registry filter stayed green."""
    seed(env, threads={CID: candidate(CID)})
    entry = {"name": "acme-app", "path": str(env.repo)}
    projects = {"unregistered": [], "archived": [{**entry, "archived": True}],
                "skipped": [entry]}[hidden]
    get = Store({"threads.skip": ["acme-*"]}) if hidden == "skipped" else Store()
    monkeypatch.setattr(tcli, "World", lambda: SimpleNamespace(
        projects=lambda: projects, get=get, state_dir=env.state, now=lambda: NOW))
    data = client.get("/api/fleet/threads").json()
    assert data["projects"] == [] and data["total_candidates"] == 0
    assert CID in read_threads(env) and read_threads(env)[CID]["state"] == "candidate"


@pytest.mark.parametrize("damaged", ["yesterday", float("nan"), float("inf"), True, None])
def test_a_candidate_with_a_damaged_time_does_not_break_the_summary(env, client, damaged):
    """WRONG before: `float(first_seen)` on a candidate — a non-numeric or NaN value
    raised ValueError, the API answered 500 and ONE bad candidate hid every open
    thread. It reads as seen now; the open thread is still listed."""
    bad = candidate(CID)
    bad["first_seen"] = damaged
    seed(env, threads={
        TID: {"id": TID, "project": "acme-app", "source": "change", "title": "fast-login",
              "pointer": "openspec/changes/fast-login/tasks.md", "pointer_kind": "file",
              "state": "open", "first_seen": NOW - 5 * 86400, "last_seen": NOW,
              "later_until": None, "closed": None},
        CID: bad})
    res = client.get("/api/fleet/threads")
    assert res.status_code == 200
    (project,) = res.json()["projects"]
    assert [row["id"] for row in project["threads"]] == [TID]
    assert [(c["id"], c["age_days"]) for c in project["candidates"]] == [(CID, 0)]


def _finder_only_ledger(env, repo) -> None:
    """The ledger the finder writes for a project no scan has reached: no scan
    time, no source state, candidates only."""
    env.state.mkdir(parents=True, exist_ok=True)
    (env.state / f"{th.project_key(repo.resolve())}.json").write_text(json.dumps({
        "project": "beta-app", "last_scan": None, "sources": {},
        "threads": {CID: {**candidate(CID), "project": "beta-app"}}}))


def test_a_finder_only_ledger_does_not_turn_the_header_stale(env, client, monkeypatch, tmp_path):
    """WRONG before: a ledger the finder created (no `last_scan`) made the top-level
    `stale` true, so the chip read STALE only because candidates exist. The
    project's OWN mark stays — it was never scanned — and its candidates are shown."""
    beta = tmp_path / "beta-app"
    beta.mkdir()
    seed(env)                                             # acme-app, scanned at NOW
    _finder_only_ledger(env, beta)
    monkeypatch.setattr(tcli, "World", lambda: SimpleNamespace(
        projects=lambda: [{"name": "acme-app", "path": str(env.repo)},
                          {"name": "beta-app", "path": str(beta)}],
        get=Store(), state_dir=env.state, now=lambda: NOW))
    data = client.get("/api/fleet/threads").json()
    assert data["stale"] is False
    by_name = {p["project"]: p for p in data["projects"]}
    assert by_name["beta-app"]["stale"] is True
    assert [c["id"] for c in by_name["beta-app"]["candidates"]] == [CID]
    assert data["total_open"] == 1 and data["total_candidates"] == 1


def test_only_finder_ledgers_and_no_scan_at_all_is_still_stale(env, client, monkeypatch, tmp_path):
    """The other direction: when NO project was ever scanned, leaving the
    finder-only ledgers out must not make the header read calm."""
    beta = tmp_path / "beta-app"
    beta.mkdir()
    _finder_only_ledger(env, beta)
    monkeypatch.setattr(tcli, "World", lambda: SimpleNamespace(
        projects=lambda: [{"name": "beta-app", "path": str(beta)}],
        get=Store(), state_dir=env.state, now=lambda: NOW))
    data = client.get("/api/fleet/threads").json()
    assert data["last_scan"] is None and data["stale"] is True


def test_a_scanned_project_with_an_old_scan_still_turns_the_header_stale(env, client):
    """The guard on the finder-only rule: a ledger WITH a scan time, however many
    candidates it holds, keeps counting toward the header's stale mark."""
    seed(env, last_scan=NOW - 6 * 3600, threads={CID: candidate(CID)})
    data = client.get("/api/fleet/threads").json()
    assert data["stale"] is True


def test_drop_works_on_a_candidate_and_it_leaves_the_candidates(env, client):
    seed(env, threads={CID: candidate(CID)})
    res = client.post(f"/api/fleet/threads/{CID}/drop", json={"reason": "not real"})
    assert res.status_code == 200 and res.json()["ok"] is True
    rec = read_threads(env)[CID]
    assert rec["state"] == "closed"
    assert rec["closed"]["kind"] == "dropped" and rec["closed"]["reason"] == "not real"
    data = client.get("/api/fleet/threads").json()
    (project,) = data["projects"]
    assert project["candidates"] == [] and data["total_candidates"] == 0


def test_later_on_a_candidate_is_refused_with_400(env, client):
    seed(env, threads={CID: candidate(CID)})
    res = client.post(f"/api/fleet/threads/{CID}/later", json={"until": "2035-01-01"})
    assert res.status_code == 400
    assert res.json()["detail"] == "a candidate can only be dropped"
    assert read_threads(env)[CID]["state"] == "candidate"


# --------------------------------------------------------------------------- #
# drop, later
# --------------------------------------------------------------------------- #

def test_drop_with_a_reason_closes_the_thread(env, client):
    seed(env)
    res = client.post(f"/api/fleet/threads/{TID}/drop", json={"reason": "not wanted"})
    assert res.status_code == 200 and res.json()["ok"] is True
    rec = read_threads(env)[TID]
    assert rec["state"] == "closed"
    assert rec["closed"] == {"kind": "dropped", "at": pytest.approx(NOW, abs=300),
                             "reason": "not wanted"}
    data = client.get("/api/fleet/threads").json()
    assert data["total_open"] == 0                       # it left the open list


def test_drop_without_a_reason_is_refused(env, client):
    seed(env)
    assert client.post(f"/api/fleet/threads/{TID}/drop", json={"reason": "  "}).status_code == 400
    assert client.post(f"/api/fleet/threads/{TID}/drop", json={}).status_code == 400
    assert read_threads(env)[TID]["state"] == "open"


def test_later_with_a_good_date_hides_the_thread(env, client):
    seed(env)
    res = client.post(f"/api/fleet/threads/{TID}/later", json={"until": "2035-01-01"})
    assert res.status_code == 200 and res.json()["ok"] is True
    rec = read_threads(env)[TID]
    assert rec["state"] == "later" and rec["later_until"] == "2035-01-01"
    assert client.get("/api/fleet/threads").json()["total_open"] == 0


def test_later_with_a_bad_date_is_refused(env, client):
    seed(env)
    for bad in ("not-a-date", "2035-13-40", "2035-1-1", "20350101"):
        res = client.post(f"/api/fleet/threads/{TID}/later", json={"until": bad})
        assert res.status_code == 400, bad
    assert read_threads(env)[TID]["state"] == "open"


def test_a_bad_id_a_unknown_id_and_an_unreadable_ledger(env, client):
    seed(env)
    assert client.post("/api/fleet/threads/zzz/drop", json={"reason": "x"}).status_code == 400
    assert client.post("/api/fleet/threads/000000000000/drop",
                       json={"reason": "x"}).status_code == 404
    ledger_file(env).write_text("{not json")
    assert client.post(f"/api/fleet/threads/{TID}/drop",
                       json={"reason": "x"}).status_code == 409
    assert ledger_file(env).read_text() == "{not json"      # nothing overwrote it


def test_an_unreadable_ledger_does_not_block_a_drop_in_a_healthy_one(env, client, tmp_path,
                                                                     monkeypatch):
    """The wrong pattern held (review round 4, finding 2): the first unreadable
    ledger file returned 409 at once, so one broken file blocked Drop and Later
    for threads in healthy ledgers. The unreadable project's key is picked to sort
    BEFORE the target's file, which is the order the old code failed in."""
    seed(env)
    key_acme = th.project_key(env.repo.resolve())
    repo_beta = None
    for i in range(2000):
        candidate = tmp_path / f"beta-{i}"
        if th.project_key(candidate.resolve()) < key_acme:
            repo_beta = candidate
            break
    assert repo_beta is not None                     # a 16-hex key sorts before half of them
    repo_beta.mkdir()
    (env.state / f"{th.project_key(repo_beta.resolve())}.json").write_text("{not json")
    monkeypatch.setattr(tcli, "World", lambda: SimpleNamespace(
        projects=lambda: [{"name": "acme-app", "path": str(env.repo)},
                          {"name": "beta-app", "path": str(repo_beta)}],
        get=Store(), state_dir=env.state, now=lambda: NOW))
    res = client.post(f"/api/fleet/threads/{TID}/drop", json={"reason": "x"})
    assert res.status_code == 200 and res.json()["ok"] is True
    assert read_threads(env)[TID]["state"] == "closed"
    res = client.post("/api/fleet/threads/000000000000/drop", json={"reason": "x"})
    assert res.status_code == 409                    # found nowhere, an unreadable file saw to it


def test_a_ledger_that_cannot_be_written_is_refused_not_a_500(env, client, monkeypatch):
    """The wrong pattern held (review round 4, finding 3): an OSError from
    save_ledger inside the lock escaped to the web layer as a bare 500 with no log
    line from this module."""
    seed(env)

    def boom(directory, pkey, ledger):
        raise OSError("disk full")

    monkeypatch.setattr(th, "save_ledger", boom)
    res = client.post(f"/api/fleet/threads/{TID}/drop", json={"reason": "x"})
    assert res.status_code == 500 and res.json()["detail"] == "state-dir"
    assert read_threads(env)[TID]["state"] == "open"    # the record was not half-written


def test_drop_and_later_refuse_while_a_scan_is_running(env, client):
    """The one race guard (review round 4, finding 4): with the scan lock held,
    both actions answer 503 and the record is left exactly as it was."""
    seed(env)
    lock = th.ScanLock(env.state)
    with lock as mine:
        assert mine
        assert client.post(f"/api/fleet/threads/{TID}/drop",
                           json={"reason": "x"}).status_code == 503
        assert client.post(f"/api/fleet/threads/{TID}/later",
                           json={"until": "2035-01-01"}).status_code == 503
        assert read_threads(env)[TID]["state"] == "open"
    # the lock released: the same drop goes through
    assert client.post(f"/api/fleet/threads/{TID}/drop", json={"reason": "x"}).status_code == 200
