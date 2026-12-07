"""B-366: a session past the clear threshold with a fresh handoff is the auto-clear's, not a question.

Measured 2026-12-07 in a consumer worktree: a session at 414 k tokens wrote its handoff and ended
its turn. The wait detector re-asked it as a wait on the user, the continuation carrier posted it
as a decision, the auto-answer answered "continue from the handoff", and the session was woken in
the 414 k context the stop was meant to drop.

The rule claims the clear only when a watcher is alive in the tree and nothing about the turn
asks the owner (review of 756bd981: the first version dropped a `NEED INPUT:` turn and accepted
a handoff the clear gate itself would have called stale).
"""

from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone

import pytest

from set_orch.fleet import continuation
from set_orch.fleet import question_relay as qr
from set_orch.fleet import wait_detect as wd

SID = "d036f0bf-0000-4000-8000-000000000000"
NOW = 1_800_000_000.0
STOPPED = "The handoff is up to date. I stop here; the work continues from that file."


def _iso(epoch):
    return datetime.fromtimestamp(epoch, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _tree(tmp_path, *, tokens=414_000, counted_ago=5.0, written_ago=10.0, alive_ago=20.0,
          sid8="d036f0bf", now=NOW, extra=()):
    folder = tmp_path / ".set" / "handoff"
    folder.mkdir(parents=True)
    if tokens is not None:
        (folder / f".context-tokens-{sid8}").write_text(
            json.dumps({"totalInputTokens": tokens, "updatedAt": _iso(now - counted_ago)}))
    for name, ago in ((f".written-{sid8}", written_ago), (".watcher-alive", alive_ago)):
        if ago is not None:
            (folder / name).write_text("x\n")
            os.utime(folder / name, (now - ago, now - ago))
    for name in extra:
        (folder / name).write_text("")
    return tmp_path


def _hook(cwd, message=STOPPED):
    return {"session_id": SID, "cwd": str(cwd), "hook_event_name": "Stop", "last_assistant_message": message,
            "transcript_path": str(cwd / "t.jsonl"), "prompt_id": "p1"}


def _get(values=None):
    values = values or {}
    return lambda key, *a, **k: values.get(key)


def test_over_the_floor_with_a_fresh_handoff_and_a_live_watcher_is_the_clear_s(tmp_path):
    why = wd.awaiting_clear(_hook(_tree(tmp_path)), _get(), lambda: NOW)
    assert why and "414000" in why and "400000" in why


@pytest.mark.parametrize("kw", [
    {"tokens": 399_999},                    # under the floor: the continuation is right
    {"written_ago": 601.0},                 # work trails the handoff: the gate would call it stale
    {"written_ago": None},                  # no handoff of this session
    {"tokens": None},                       # the context size is unknown
    {"counted_ago": 301.0},                 # a count the gate would not trust
    {"alive_ago": 181.0},                   # the watcher stopped passing here
    {"alive_ago": None},                    # no watcher ever passed here (a worktree it does not know: B-367)
    {"sid8": "aaaaaaaa"},                   # another session's files in the same tree
    {"extra": (".no-autoclear",)},          # the tree opted out
    {"extra": (".no-autoclear-d036f0bf",)},  # the session opted out
    {"extra": (".excluded-d036f0bf",)},     # the watcher excluded the session
])
def test_anything_less_is_judged_as_before(tmp_path, kw):
    assert wd.awaiting_clear(_hook(_tree(tmp_path, **kw)), _get(), lambda: NOW) is None


def test_a_turn_that_declares_need_input_is_never_the_clear_s(tmp_path):
    """B-293 again through a new door: the owner is asked, whatever the context size."""
    hook = _hook(_tree(tmp_path), message="The handoff is written.\n\nNEED INPUT: may I push the release branch?")
    assert wd.awaiting_clear(hook, _get(), lambda: NOW) is None


def test_only_the_session_s_own_tree_is_read_never_a_parent(tmp_path):
    tree = _tree(tmp_path)
    (tree / "src").mkdir()
    assert wd.awaiting_clear(_hook(tree / "src"), _get(), lambda: NOW) is None


@pytest.mark.parametrize("content", ["not json", "[]", '{"totalInputTokens": 414000}',
                                     '{"totalInputTokens": Infinity, "updatedAt": "2027-01-15T08:00:00Z"}',
                                     '{"totalInputTokens": 414000, "updatedAt": "yesterday"}'])
def test_an_odd_token_file_is_none_and_never_raises(tmp_path, content):
    tree = _tree(tmp_path)
    (tree / ".set" / "handoff" / ".context-tokens-d036f0bf").write_text(content)
    assert wd.awaiting_clear(_hook(tree), _get(), lambda: NOW) is None


def test_a_missing_folder_and_odd_input_are_none(tmp_path):
    assert wd.awaiting_clear(_hook(tmp_path), _get(), lambda: NOW) is None
    assert wd.awaiting_clear({"session_id": SID, "cwd": "a\x00b"}, _get(), lambda: NOW) is None
    assert wd.awaiting_clear({"session_id": None, "cwd": None}, _get(), lambda: NOW) is None


def test_the_floor_is_configurable_zero_switches_it_off_and_a_typo_is_the_default(tmp_path):
    low = _tree(tmp_path / "low", tokens=250_000)
    assert wd.awaiting_clear(_hook(low), _get({wd.KEY_CLEAR_FLOOR: "200000"}), lambda: NOW)
    assert wd.awaiting_clear(_hook(low), _get({wd.KEY_CLEAR_FLOOR: "soon"}), lambda: NOW) is None
    high = _tree(tmp_path / "high")
    assert wd.awaiting_clear(_hook(high), _get({wd.KEY_CLEAR_FLOOR: "0"}), lambda: NOW) is None
    assert wd.awaiting_clear(_hook(high), _get({wd.KEY_CLEAR_FLOOR: "soon"}), lambda: NOW), "a typo switched the rule off"


def _relay_on(monkeypatch):
    monkeypatch.delenv(wd.GUARD_ENV, raising=False)
    monkeypatch.setattr(qr, "readiness", lambda get: {"enabled": True, "ready": True, "target": "command"})


def test_the_wait_detector_does_not_re_ask_such_a_turn(tmp_path, monkeypatch):
    _relay_on(monkeypatch)
    asked = []
    hook = _hook(_tree(tmp_path, now=time.time()))      # the hook reads the real clock
    out = wd.decide(hook, get=_get(), classifier=lambda m: asked.append(m) or "WAITING", env={}, base=tmp_path / "state")
    assert out is None and asked == [], "the classifier was asked, or the turn was sent back"
    assert wd.read_verdict(SID, tmp_path / "state")["verdict"] == "SELF"


def test_the_wait_detector_still_relays_need_input_over_the_floor(tmp_path, monkeypatch):
    _relay_on(monkeypatch)
    hook = _hook(_tree(tmp_path, now=time.time()), message="Handoff written.\nNEED INPUT: which of the two?")
    out = wd.decide(hook, get=_get(), classifier=lambda m: "WAITING", env={}, base=tmp_path / "state")
    assert out and out["decision"] == "block"


def test_the_wait_detector_still_re_asks_a_real_wait_under_the_floor(tmp_path, monkeypatch):
    _relay_on(monkeypatch)
    hook = _hook(_tree(tmp_path, tokens=120_000, now=time.time()), message="Which of the two should I do?")
    out = wd.decide(hook, get=_get(), classifier=lambda m: "WAITING", env={}, base=tmp_path / "state")
    assert out and out["decision"] == "block"


def test_the_continuation_posts_nothing_for_such_a_turn(tmp_path, monkeypatch):
    _relay_on(monkeypatch)

    def posted(*a, **k):
        raise AssertionError("the continuation posted a question for a session the clear is about to take")

    out = continuation.continue_turn(_hook(_tree(tmp_path)), get=_get(), run=posted,
                                     suggester=posted, wall=lambda: NOW, sleep=posted,
                                     read_entries=lambda p: [], env={}, base=tmp_path / "state")
    assert out is None
