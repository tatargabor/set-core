"""Spoken-length fleet answers (change `fleet-mcp-brief`)."""

import json
from pathlib import Path

import pytest

from set_orch.fleet import brief, question_relay, waiting


def _board(root: Path, items):
    folder = root / "docs" / "waveboard"
    folder.mkdir(parents=True)
    (folder / "job.json").write_text(json.dumps({
        "schema": brief.waveboards.SCHEMA, "job": "job", "title": "Job",
        "waves": [{"id": "w1", "title": "First wave", "items": items}],
    }), encoding="utf-8")


@pytest.fixture
def fleet(tmp_path, monkeypatch):
    """Two registered projects, no live agent, no bus, an empty queue."""
    busy, idle = tmp_path / "busy", tmp_path / "idle"
    idle.mkdir()
    _board(busy, [
        {"id": "a", "title": "Build it", "status": "doing", "note": "half way"},
        {"id": "b", "title": "Ship it", "status": "blocked", "note": "no key",
         "updated": "2026-01-01T00:00:00+00:00",
         "waits": [{"kind": "decision", "who": "owner", "text": "Which price?"}]},
        {"id": "c", "title": "Old", "status": "done",
         "waits": [{"kind": "decision", "text": "stale question"}]},
    ])
    monkeypatch.setattr(brief, "load_projects", lambda: [
        {"name": "shop-konyvelo", "path": str(busy)},
        {"name": "quiet", "path": str(idle)},
    ])
    monkeypatch.setattr(brief.discovery, "discover_agents", lambda: [])
    monkeypatch.setattr(brief.instruct, "read_seats", lambda **_: {})
    monkeypatch.setattr(brief, "_queue", lambda: ([], []))
    return busy


def test_overview_lists_only_projects_with_something_open(fleet):
    text = brief.overview()
    assert "shop-konyvelo: First wave" in text
    assert "1 done, 1 open, 1 blocked; 1 waiting" in text
    assert "quiet" not in text


def test_one_project_by_an_accented_part_of_its_name(fleet):
    text = brief.project("Könyvelő")
    assert text.startswith("shop-konyvelo:")
    assert "In progress: Build it — half way" in text
    assert "Blocked: Ship it — no key" in text
    assert "Waiting (on owner): Which price?" in text
    assert "stale question" not in text


def test_a_trailing_part_beats_a_part_and_a_tie_is_listed():
    names = ["shop-konyvelo", "shop-konyvelo-demo", "shop-raktar"]
    assert brief.match_projects("könyvelő", names) == ["shop-konyvelo"]
    assert brief.match_projects("shop", names) == names
    assert brief.match_projects("nothing", names) == []


def test_waiting_is_oldest_first_and_repeats_are_one_line(fleet, monkeypatch):
    bus = [{"source": "bus-owner", "kind": "fact", "agent": "x#1", "title": "moved", "since": s}
           for s in (10.0, 20.0)]
    monkeypatch.setattr(brief, "_queue", lambda: (list(bus), []))
    lines = brief.waiting_for_owner().splitlines()
    assert lines[0].startswith("3 waiting")
    assert lines[1].startswith("- x (fact") and lines[1].endswith("(×2)")
    assert "Which price?" in lines[2]


def test_an_unread_source_is_named_instead_of_nothing_waits(fleet, monkeypatch):
    monkeypatch.setattr(brief, "load_projects", lambda: [{"name": "quiet", "path": str(fleet.parent / "idle")}])
    monkeypatch.setattr(brief, "_queue", lambda: ([], ["bus-owner"]))
    text = brief.waiting_for_owner()
    assert "bus-owner" in text and "Nothing waits" not in text


def test_no_answer_is_longer_than_the_limit(fleet, monkeypatch):
    many = [{"source": "bus-owner", "kind": "fact", "agent": "x#1",
             "title": f"entry {i} " + "long " * 40, "since": float(i)} for i in range(200)]
    monkeypatch.setattr(brief, "_queue", lambda: (list(many), []))
    text = brief.waiting_for_owner()
    assert len(text) <= brief.LIMIT
    assert "more item(s) not read out" in text


def test_reading_the_queue_leaves_a_dead_relay_record_in_place(tmp_path, monkeypatch):
    record = tmp_path / "waiting" / "s1.json"
    record.parent.mkdir()
    record.write_text(json.dumps({"session_id": "s1", "pid": 0}), encoding="utf-8")
    monkeypatch.setattr(question_relay, "_hook_alive", lambda pid: False)
    assert question_relay.list_waiting(tmp_path, prune=False) == []
    assert record.exists()
    question_relay.list_waiting(tmp_path)
    assert not record.exists()


def test_the_brief_asks_the_queue_not_to_prune(monkeypatch):
    seen = {}

    def collect(now, *, prune=True):
        seen["prune"] = prune
        return waiting.SourceResult(waiting.SOURCE_AGENT_QUESTIONS, True)

    monkeypatch.setattr(waiting, "collect_agent_questions", collect)
    monkeypatch.setattr(waiting, "collect_run_state",
                        lambda now: waiting.SourceResult(waiting.SOURCE_RUN_STATE, True))
    monkeypatch.setattr(waiting, "collect_bus_owner",
                        lambda now: waiting.SourceResult(waiting.SOURCE_BUS_OWNER, True))
    assert brief._queue() == ([], [])
    assert seen == {"prune": False}


def test_a_board_that_cannot_be_read_is_named(fleet):
    (fleet / "docs" / "waveboard" / "job.json").write_text("<<<<<<< conflict", encoding="utf-8")
    for text in (brief.overview(), brief.project("konyvelo"), brief.waiting_for_owner()):
        assert "Not read: board shop-konyvelo/job" in text
        assert "Nothing waits" not in text


def test_one_project_names_the_queue_source_it_could_not_read(fleet, monkeypatch):
    monkeypatch.setattr(brief, "_queue", lambda: ([], ["bus-owner"]))
    assert "Not read: bus-owner" in brief.project("konyvelo")


def test_a_session_named_after_the_folder_belongs_to_the_registered_project(fleet, monkeypatch):
    item = {"source": "bus-owner", "kind": "fact", "agent": "busy#1", "title": "from the folder",
            "since": 1.0}
    monkeypatch.setattr(brief, "_queue", lambda: ([dict(item)], []))
    assert "from the folder" in brief.project("konyvelo")
    assert "- shop-konyvelo (fact" in brief.waiting_for_owner()


def test_a_long_project_keeps_its_commits(fleet, monkeypatch):
    long = "word " * 60
    _board(fleet.parent / "idle", [
        {"id": f"{s}{i}", "title": long, "status": s, "waits": [{"kind": "decision", "text": long}]}
        for s in ("doing", "blocked") for i in range(6)])
    monkeypatch.setattr(brief.discovery, "discover_agents", lambda: [])
    monkeypatch.setattr(brief, "_commits", lambda root, count: [long] * count)
    text = brief.project("quiet")
    assert len(text) <= brief.LIMIT
    assert text.count("Commit: ") == 3 and not text.endswith("…more")
    assert text.splitlines()[-1].startswith("Commit: ")
