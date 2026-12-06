"""The per-project start-context check: the real start size, measured from transcripts."""

from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone

from set_doctor import start_context

NOW = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)
TREE = "/work/my.proj"


def _dir(home):
    d = home / ".claude" / "projects" / start_context.slug(TREE)
    d.mkdir(parents=True, exist_ok=True)
    return d


def _rec(tokens, days_ago, entrypoint="cli"):
    when = (NOW - timedelta(days=days_ago)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    return {"type": "assistant", "entrypoint": entrypoint, "timestamp": when,
            "message": {"usage": {"input_tokens": 10, "cache_read_input_tokens": tokens - 10,
                                  "cache_creation_input_tokens": 0}}}


def _write(folder, name, records, raw_prefix=()):
    path = folder / name
    path.write_text("\n".join(list(raw_prefix) + [json.dumps(r) for r in records]) + "\n")
    ts = NOW.timestamp() - 60
    os.utime(path, (ts, ts))
    return path


def _fill(home, recent, before=()):
    d = _dir(home)
    for i, t in enumerate(recent):
        _write(d, f"r{i}.jsonl", [_rec(t, 1)])
    for i, t in enumerate(before):
        _write(d, f"b{i}.jsonl", [_rec(t, 8)])
    return d


def test_slug_replaces_every_non_alphanumeric():
    assert start_context.slug("/home/u/code/my.proj") == "-home-u-code-my-proj"
    assert start_context.slug("/a/b/.set-x_y") == "-a-b--set-x-y"


def test_measure_medians_and_counts(tmp_path):
    _fill(tmp_path, [90_000, 100_000, 110_000], [70_000, 80_000, 90_000, 100_000])
    m = start_context.measure(TREE, now=NOW, home=str(tmp_path))
    assert m == {"recent_median": 100_000, "recent_n": 3, "before_median": 85_000, "before_n": 4}


def test_subagent_subdirectory_is_ignored(tmp_path):
    d = _fill(tmp_path, [50_000])
    sub = d / "sess" / "subagents"
    sub.mkdir(parents=True)
    _write(sub, "agent.jsonl", [_rec(999_000, 1)])
    assert start_context.measure(TREE, now=NOW, home=str(tmp_path))["recent_n"] == 1


def test_headless_transcript_is_ignored(tmp_path):
    d = _fill(tmp_path, [50_000])
    _write(d, "h.jsonl", [_rec(70_000, 1, entrypoint="sdk-cli")])
    assert start_context.measure(TREE, now=NOW, home=str(tmp_path))["recent_n"] == 1


def test_only_the_first_assistant_record_counts(tmp_path):
    d = _dir(tmp_path)
    _write(d, "a.jsonl", [{"type": "user"}, _rec(60_000, 1), _rec(190_000, 1)])
    assert start_context.measure(TREE, now=NOW, home=str(tmp_path))["recent_median"] == 60_000


def test_malformed_lines_are_tolerated(tmp_path):
    d = _dir(tmp_path)
    _write(d, "a.jsonl", [_rec(60_000, 1)], raw_prefix=["{not json", "[]", ""])
    assert start_context.measure(TREE, now=NOW, home=str(tmp_path))["recent_n"] == 1


def test_too_few_sessions_skip(tmp_path):
    _fill(tmp_path, [90_000, 90_000])
    rec = start_context.check("p", TREE, budget=100_000, home=str(tmp_path), now=NOW)
    assert rec.status == "skip" and "2" in rec.detail


def test_over_budget_warns(tmp_path):
    _fill(tmp_path, [120_000] * 3)
    rec = start_context.check("p", TREE, budget=100_000, home=str(tmp_path), now=NOW)
    assert rec.status == "warn" and "120.0k" in rec.detail and rec.fix


def test_growth_over_eight_percent_warns_with_both_medians(tmp_path):
    _fill(tmp_path, [93_200] * 3, [80_600] * 3)
    rec = start_context.check("p", TREE, budget=100_000, home=str(tmp_path), now=NOW)
    assert rec.status == "warn"
    assert "93.2k" in rec.detail and "80.6k" in rec.detail and "+15.6 %" in rec.detail
    assert "/work" not in rec.detail and ".jsonl" not in rec.detail


def test_within_budget_and_growth_is_ok(tmp_path):
    _fill(tmp_path, [82_000] * 3, [80_000] * 3)
    rec = start_context.check("p", TREE, budget=100_000, home=str(tmp_path), now=NOW)
    assert rec.status == "ok" and "82.0k" in rec.detail and rec.fix is None


def test_budget_config_fallback(monkeypatch):
    from set_orch import local_config
    for raw, want in (("123456", 123456), ("junk", 100_000), ("-5", 100_000), (None, 100_000)):
        monkeypatch.setattr(local_config, "get", lambda key, raw=raw: raw)
        assert start_context._budget() == want
