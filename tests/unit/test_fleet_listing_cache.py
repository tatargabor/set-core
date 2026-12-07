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


def test_polls_that_arrive_while_one_computes_wait_for_it_and_start_no_second(counted, monkeypatch):
    """The pile-up: every poll that arrived during a slow computation started its own."""
    _listing_window(monkeypatch, 60)
    counted["gate"] = threading.Event()
    answers = []
    threads = [threading.Thread(target=lambda: answers.append(fleet_api.fleet_agents_route(include_oneshot=False)))
               for _ in range(6)]
    for t in threads:
        t.start()
    # All six are in: one computes (held at the gate), five wait for the lock.
    for _ in range(200):
        if counted["n"] >= 1:
            break
        threading.Event().wait(0.01)
    counted["gate"].set()
    for t in threads:
        t.join(timeout=20)
    assert counted["n"] == 1, "a poll that waited computed the listing again"
    assert len(answers) == 6 and all(a is answers[0] for a in answers)


def test_a_project_s_checkouts_are_asked_once_inside_the_window(monkeypatch, tmp_path):
    monkeypatch.setattr(fleet_api, "_checkouts_cache", {})
    _checkouts_window(monkeypatch, 60)
    asked = []
    monkeypatch.setattr(fleet_api, "_servable_checkouts_now",
                        lambda real, roots: asked.append(real) or [real, real + "-wt"])
    first = fleet_api._servable_checkouts(str(tmp_path), set())
    first.append("changed by the caller")
    second = fleet_api._servable_checkouts(str(tmp_path), set())
    assert len(asked) == 1
    assert second == [str(tmp_path.resolve()), str(tmp_path.resolve()) + "-wt"], "the caller's edit reached the cache"


def test_checkouts_with_a_window_of_zero_are_asked_every_time(monkeypatch, tmp_path):
    monkeypatch.setattr(fleet_api, "_checkouts_cache", {})
    _checkouts_window(monkeypatch, 0)
    asked = []
    monkeypatch.setattr(fleet_api, "_servable_checkouts_now", lambda real, roots: asked.append(real) or [real])
    fleet_api._servable_checkouts(str(tmp_path), set())
    fleet_api._servable_checkouts(str(tmp_path), set())
    assert len(asked) == 2
