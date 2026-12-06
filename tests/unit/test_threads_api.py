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
