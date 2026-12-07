"""B-366: a session past the clear threshold with a fresh handoff is the auto-clear's, not a question.

Measured 2026-12-07 in a consumer worktree: a session at 414 k tokens wrote its handoff and ended
its turn. The wait detector re-asked it as a wait on the user, the continuation carrier posted it
as a decision, the auto-answer answered "continue from the handoff", and the session was woken in
the 414 k context the stop was meant to drop.
"""

from __future__ import annotations

import json
import os
import time

import pytest

from set_orch.fleet import continuation
from set_orch.fleet import question_relay as qr
from set_orch.fleet import wait_detect as wd

SID = "d036f0bf-0000-4000-8000-000000000000"
NOW = 1_800_000_000.0


def _tree(tmp_path, *, tokens=414_000, written_ago=10.0, sid8="d036f0bf", now=NOW):
    folder = tmp_path / ".set" / "handoff"
    folder.mkdir(parents=True)
    if tokens is not None:
        (folder / f".context-tokens-{sid8}").write_text(json.dumps({"totalInputTokens": tokens}))
    if written_ago is not None:
        marker = folder / f".written-{sid8}"
        marker.write_text("2026-12-07T15:33:00Z 1207-xxxx--a-thread.md\n")
        os.utime(marker, (now - written_ago, now - written_ago))
    return tmp_path


def _hook(cwd, message="The handoff is up to date. I stop here; the work continues from that file."):
    return {"session_id": SID, "cwd": str(cwd), "hook_event_name": "Stop", "last_assistant_message": message,
            "transcript_path": str(cwd / "t.jsonl"), "prompt_id": "p1"}


def _get(values=None):
    values = values or {}
    return lambda key, *a, **k: values.get(key)


def test_over_the_floor_with_a_fresh_handoff_is_the_clear_s(tmp_path):
    why = wd.awaiting_clear(_hook(_tree(tmp_path)), _get(), lambda: NOW)
    assert why and "414000" in why and "400000" in why


def test_a_subfolder_of_the_tree_finds_the_same_handoff_folder(tmp_path):
    tree = _tree(tmp_path)
    (tree / "src" / "deep").mkdir(parents=True)
    assert wd.awaiting_clear(_hook(tree / "src" / "deep"), _get(), lambda: NOW)


@pytest.mark.parametrize("kw", [
    {"tokens": 399_999},              # under the floor: the continuation is right
    {"written_ago": 1801.0},          # the handoff is from an earlier stretch of work
    {"written_ago": None},            # no handoff of this session
    {"tokens": None},                 # the context size is unknown
    {"sid8": "aaaaaaaa"},             # another session's files in the same tree
])
def test_anything_less_is_judged_as_before(tmp_path, kw):
    assert wd.awaiting_clear(_hook(_tree(tmp_path, **kw)), _get(), lambda: NOW) is None


def test_no_handoff_folder_and_a_damaged_token_file_are_none(tmp_path):
    assert wd.awaiting_clear(_hook(tmp_path), _get(), lambda: NOW) is None
    tree = _tree(tmp_path)
    (tree / ".set" / "handoff" / ".context-tokens-d036f0bf").write_text("not json")
    assert wd.awaiting_clear(_hook(tree), _get(), lambda: NOW) is None


def test_the_floor_is_configurable_and_zero_switches_the_rule_off(tmp_path):
    tree = _tree(tmp_path, tokens=250_000)
    assert wd.awaiting_clear(_hook(tree), _get({wd.KEY_CLEAR_FLOOR: "200000"}), lambda: NOW)
    assert wd.awaiting_clear(_hook(tree), _get({wd.KEY_CLEAR_FLOOR: "0"}), lambda: NOW) is None
    assert wd.awaiting_clear(_hook(tree), _get({wd.KEY_CLEAR_FLOOR: "soon"}), lambda: NOW) is None   # default 400000


def test_the_wait_detector_does_not_re_ask_such_a_turn(tmp_path, monkeypatch):
    monkeypatch.delenv(wd.GUARD_ENV, raising=False)
    monkeypatch.setattr(qr, "readiness", lambda get: {"enabled": True, "ready": True, "target": "command"})
    asked = []
    hook = _hook(_tree(tmp_path, now=time.time()))      # the hook reads the real clock
    out = wd.decide(hook, get=_get(), classifier=lambda m: asked.append(m) or "WAITING", env={}, base=tmp_path / "state")
    assert out is None and asked == [], "the classifier was asked, or the turn was sent back"
    assert wd.read_verdict(SID, tmp_path / "state")["verdict"] == "SELF"


def test_the_wait_detector_still_re_asks_a_real_wait_under_the_floor(tmp_path, monkeypatch):
    monkeypatch.delenv(wd.GUARD_ENV, raising=False)
    monkeypatch.setattr(qr, "readiness", lambda get: {"enabled": True, "ready": True, "target": "command"})
    hook = _hook(_tree(tmp_path, tokens=120_000, now=time.time()), message="Which of the two should I do?")
    out = wd.decide(hook, get=_get(), classifier=lambda m: "WAITING", env={}, base=tmp_path / "state")
    assert out and out["decision"] == "block"


def test_the_continuation_posts_nothing_for_such_a_turn(tmp_path, monkeypatch):
    monkeypatch.setattr(qr, "readiness", lambda get: {"enabled": True, "ready": True, "target": "command"})

    def posted(*a, **k):
        raise AssertionError("the continuation posted a question for a session the clear is about to take")

    out = continuation.continue_turn(_hook(_tree(tmp_path)), get=_get(), run=posted,
                                     suggester=posted, wall=lambda: NOW, sleep=posted,
                                     read_entries=lambda p: [], env={}, base=tmp_path / "state")
    assert out is None
