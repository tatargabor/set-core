"""The polled fleet listing: one computation at a time, and a project's checkouts reused.

Measured 2026-12-07 on the owner's machine: one listing was 2.5 s of CPU (152 projects, 3935
worktree verdicts), nothing cached it and nothing limited how many ran at once. The dashboard
service sat at 116-163 % CPU, one answer took 24 s, and the fleet page showed "Looking for
agents…" with no question relay on it. These tests hold the two things that bound it.
"""

from __future__ import annotations

import threading

import pytest

from set_orch import local_config
from set_orch.api import fleet as fleet_api


@pytest.fixture
def counted(monkeypatch):
    """The uncached listing replaced by a counter; both caches start empty."""
    calls = {"n": 0, "gate": None}

    def listing(include_oneshot=False):
        calls["n"] += 1
        if calls["gate"] is not None:
            calls["gate"].wait(timeout=10)
        return {"projects": [], "run": calls["n"], "oneshot": include_oneshot}

    monkeypatch.setattr(fleet_api, "fleet_agents", listing)
    monkeypatch.setattr(fleet_api, "_listing_cache", {})
    monkeypatch.setattr(fleet_api, "_checkouts_cache", {})
    return calls


def _listing_window(monkeypatch, seconds):
    monkeypatch.setenv(local_config.env_key(fleet_api.CONFIG_LISTING_CACHE), str(seconds))


def _checkouts_window(monkeypatch, seconds):
    monkeypatch.setenv(local_config.env_key(fleet_api.CONFIG_CHECKOUTS_CACHE), str(seconds))


def test_the_route_is_the_cached_entry_and_the_function_is_not():
    paths = {r.path: r.endpoint.__name__ for r in fleet_api.router.routes
             if getattr(r, "path", "") == "/api/fleet/agents" and "GET" in getattr(r, "methods", ())}
    assert paths == {"/api/fleet/agents": "fleet_agents_route"}


def test_two_polls_inside_the_window_compute_once(counted, monkeypatch):
    _listing_window(monkeypatch, 60)
    first = fleet_api.fleet_agents_route(include_oneshot=False)
    second = fleet_api.fleet_agents_route(include_oneshot=False)
    assert counted["n"] == 1 and first is second


def test_a_window_of_zero_computes_every_time(counted, monkeypatch):
    _listing_window(monkeypatch, 0)
    fleet_api.fleet_agents_route(include_oneshot=False)
    fleet_api.fleet_agents_route(include_oneshot=False)
    assert counted["n"] == 2


def test_the_two_listings_do_not_share_an_answer(counted, monkeypatch):
    _listing_window(monkeypatch, 60)
    plain = fleet_api.fleet_agents_route(include_oneshot=False)
    with_oneshot = fleet_api.fleet_agents_route(include_oneshot=True)
    assert counted["n"] == 2 and plain["oneshot"] is False and with_oneshot["oneshot"] is True


@pytest.mark.parametrize("value", ["soon", "-5"])
def test_an_unreadable_window_is_the_default_not_off(counted, monkeypatch, value):
    _listing_window(monkeypatch, value)
    fleet_api.fleet_agents_route(include_oneshot=False)
    fleet_api.fleet_agents_route(include_oneshot=False)
    assert counted["n"] == 1


class _CountingLock:
    """The listing's lock, counting how many callers have asked for it."""

    def __init__(self):
        self._lock = threading.Lock()
        self.asked = 0

    def acquire(self, timeout=-1):
        self.asked += 1
        return self._lock.acquire(timeout=timeout)

    def release(self):
        self._lock.release()


def test_polls_that_arrive_while_one_computes_wait_for_it_and_start_no_second(counted, monkeypatch):
    """The pile-up: every poll that arrived during a slow computation started its own."""
    _listing_window(monkeypatch, 60)
    lock = _CountingLock()
    monkeypatch.setattr(fleet_api, "_listing_lock", lock)
    counted["gate"] = threading.Event()
    answers = []
    threads = [threading.Thread(target=lambda: answers.append(fleet_api.fleet_agents_route(include_oneshot=False)))
               for _ in range(6)]
    for t in threads:
        t.start()
    # Released only when all six have missed the cache and asked for the lock: one computes
    # (held at the gate), five are blocked behind it. A poll scheduled late cannot hit a filled
    # cache instead, which would pass with no lock at all.
    for _ in range(500):
        if lock.asked == 6 and counted["n"] == 1:
            break
        threading.Event().wait(0.01)
    assert lock.asked == 6 and counted["n"] == 1
    counted["gate"].set()
    for t in threads:
        t.join(timeout=20)
    assert counted["n"] == 1, "a poll that waited computed the listing again"
    assert len(answers) == 6 and all(a is answers[0] for a in answers)


def test_a_project_s_checkouts_are_asked_once_inside_the_window(monkeypatch, tmp_path):
    monkeypatch.setattr(fleet_api, "_checkouts_cache", {})
    _checkouts_window(monkeypatch, 60)
    asked = []
    monkeypatch.setattr(fleet_api, "_servable_checkouts_read",
                        lambda real, roots: (asked.append(real) or [real, real + "-wt"], True))
    want = [str(tmp_path.resolve()), str(tmp_path.resolve()) + "-wt"]
    first = fleet_api._servable_checkouts(str(tmp_path), set())      # the miss path
    first.append("changed by the first caller")
    second = fleet_api._servable_checkouts(str(tmp_path), set())     # the hit path
    assert second == want, "the first caller's edit reached the cache"
    second.append("changed by the second caller")
    third = fleet_api._servable_checkouts(str(tmp_path), set())
    assert third == want, "a caller's edit of a cached answer reached the cache"
    assert len(asked) == 1


def test_an_enumeration_git_could_not_complete_is_returned_but_not_kept(monkeypatch, tmp_path):
    """Kept for the window, a failed `git worktree list` hid a project's worktrees for 30 s."""
    monkeypatch.setattr(fleet_api, "_checkouts_cache", {})
    _checkouts_window(monkeypatch, 60)
    answers = [([str(tmp_path)], False), ([str(tmp_path), "wt"], True), (["never asked"], True)]
    monkeypatch.setattr(fleet_api, "_servable_checkouts_read", lambda real, roots: answers.pop(0))
    assert fleet_api._servable_checkouts(str(tmp_path), set()) == [str(tmp_path)]
    assert fleet_api._servable_checkouts(str(tmp_path), set()) == [str(tmp_path), "wt"]
    assert fleet_api._servable_checkouts(str(tmp_path), set()) == [str(tmp_path), "wt"]
    assert len(answers) == 1


def test_git_answering_nothing_for_a_repository_is_incomplete(monkeypatch, tmp_path):
    (tmp_path / ".git").mkdir()
    monkeypatch.setattr(fleet_api, "list_worktree_locations", lambda path: [])
    assert fleet_api._servable_checkouts_read(str(tmp_path), set())[1] is False
    plain = tmp_path / "plain"
    plain.mkdir()
    assert fleet_api._servable_checkouts_read(str(plain), set())[1] is True


def test_a_reader_that_raises_is_incomplete(monkeypatch, tmp_path):
    def boom(path):
        raise OSError("no git")
    monkeypatch.setattr(fleet_api, "list_worktree_locations", boom)
    assert fleet_api._servable_checkouts_read(str(tmp_path), set())[1] is False


def test_checkouts_with_a_window_of_zero_are_asked_every_time(monkeypatch, tmp_path):
    monkeypatch.setattr(fleet_api, "_checkouts_cache", {})
    _checkouts_window(monkeypatch, 0)
    asked = []
    monkeypatch.setattr(fleet_api, "_servable_checkouts_read", lambda real, roots: (asked.append(real) or [real], True))
    fleet_api._servable_checkouts(str(tmp_path), set())
    fleet_api._servable_checkouts(str(tmp_path), set())
    assert len(asked) == 2


# -- what changed the fleet, and who must not get a reused answer ---------------------------


def test_a_change_of_the_fleet_ends_the_reuse_at_once(counted, monkeypatch):
    """After a start the page reloads the listing; an answer from before the start hid the new agent."""
    _listing_window(monkeypatch, 60)
    fleet_api.fleet_agents_route(include_oneshot=False)
    fleet_api._fleet_changed()
    after = fleet_api.fleet_agents_route(include_oneshot=False)
    assert counted["n"] == 2 and after["run"] == 2


def test_a_listing_that_started_before_a_change_is_not_reused_after_it(counted, monkeypatch):
    _listing_window(monkeypatch, 60)
    real = fleet_api.fleet_agents

    def changed_while_computing(include_oneshot=False):
        payload = real(include_oneshot=include_oneshot)
        fleet_api._fleet_changed()            # a stop arrives while the listing is being computed
        return payload

    monkeypatch.setattr(fleet_api, "fleet_agents", changed_while_computing)
    fleet_api.fleet_agents_route(include_oneshot=False)
    fleet_api.fleet_agents_route(include_oneshot=False)
    assert counted["n"] == 2


def test_fresh_computes_now_and_reads_no_stored_answer(counted, monkeypatch):
    _listing_window(monkeypatch, 60)
    fleet_api.fleet_agents_route(include_oneshot=False)
    fresh = fleet_api.fleet_agents_route(include_oneshot=False, fresh=True)
    assert counted["n"] == 2 and fresh["run"] == 2


def test_the_idle_close_asks_for_a_fresh_listing():
    from set_orch.fleet import idle_close
    asked = []

    def http(method, url):
        asked.append((method, url))
        return {"projects": []}

    idle_close.run("http://x", threshold_s=3600, dry_run=True, http=http)
    assert asked[0] == ("GET", "http://x/api/fleet/agents?fresh=1")


def test_a_poll_does_not_wait_for_ever_behind_a_computation_that_hangs(counted, monkeypatch):
    _listing_window(monkeypatch, 60)
    monkeypatch.setattr(fleet_api, "LISTING_LOCK_WAIT_S", 0.05)
    fleet_api.fleet_agents_route(include_oneshot=False)      # a last answer exists
    fleet_api._fleet_changed()                                # ... and is no longer reusable
    held = threading.Lock()
    held.acquire()
    monkeypatch.setattr(fleet_api, "_listing_lock", held)
    answer = fleet_api.fleet_agents_route(include_oneshot=False)
    assert answer["run"] == 1 and counted["n"] == 1, "it should answer with the last listing"


def test_a_request_that_is_not_a_read_marks_the_fleet_changed_before_its_answer_leaves():
    from fastapi import APIRouter, FastAPI
    from fastapi.testclient import TestClient
    seen = {}
    r = APIRouter(route_class=fleet_api._ChangeNotingRoute)

    @r.post("/act")
    def act():
        seen["during"] = fleet_api._listing_generation
        return {"ok": True}

    @r.get("/look")
    def look():
        return {"ok": True}

    app = FastAPI()
    app.include_router(r)
    client = TestClient(app)
    before = fleet_api._listing_generation
    client.get("/look")
    assert fleet_api._listing_generation == before
    client.post("/act")
    assert seen["during"] == before + 1 and fleet_api._listing_generation == before + 2
