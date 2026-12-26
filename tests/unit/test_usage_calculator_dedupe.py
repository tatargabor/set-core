"""B-255: one API request is counted once, however many transcript lines carry its usage."""
import importlib.util
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

# Loaded by path, the way bin/set-usage does: `import gui` pulls in PySide6 (and libGL).
_SPEC = importlib.util.spec_from_file_location(
    "usage_calculator_under_test", Path(__file__).resolve().parents[2] / "gui" / "usage_calculator.py")
_MOD = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_MOD)
UsageCalculator = _MOD.UsageCalculator


def _line(request_id, msg_id, block, cache_read, out, ts):
    return json.dumps({
        "type": "assistant", "timestamp": ts, "requestId": request_id,
        "message": {"id": msg_id, "model": "claude-opus-5-5", "content": [block],
                    "usage": {"input_tokens": 2, "output_tokens": out,
                              "cache_read_input_tokens": cache_read,
                              "cache_creation_input_tokens": 100}},
    })


def _write(tmp_path, lines):
    d = tmp_path / "projects" / "-some-project"
    d.mkdir(parents=True)
    (d / "s.jsonl").write_text("\n".join(lines) + "\n")
    return UsageCalculator(claude_dir=tmp_path)


def test_three_block_lines_of_one_request_count_once(tmp_path):
    ts = datetime.now(timezone.utc).isoformat()
    calc = _write(tmp_path, [
        _line("req_A", "msg_A", {"type": "thinking"}, 50_000, 300, ts),
        _line("req_A", "msg_A", {"type": "text"}, 50_000, 300, ts),
        _line("req_A", "msg_A", {"type": "tool_use"}, 50_000, 300, ts),
        _line("req_B", "msg_B", {"type": "text"}, 60_000, 10, ts),
    ])
    u = calc.calculate_usage(since=datetime.now(timezone.utc) - timedelta(hours=1))
    assert u.cache_read_tokens == 110_000
    assert u.output_tokens == 310
    assert u.cache_creation_tokens == 200
    assert u.input_tokens == 4


def test_a_line_without_any_id_still_counts(tmp_path):
    ts = datetime.now(timezone.utc).isoformat()
    bare = json.dumps({"type": "assistant", "timestamp": ts,
                       "message": {"usage": {"cache_read_input_tokens": 7}}})
    calc = _write(tmp_path, [bare, bare])
    u = calc.calculate_usage(since=datetime.now(timezone.utc) - timedelta(hours=1))
    assert u.cache_read_tokens == 14


def test_b395_old_mtime_files_are_skipped_without_reading(tmp_path, monkeypatch):
    """B-395: JSONL files whose mtime is older than the requested window are skipped without opening."""
    import builtins
    import os

    now = datetime.now(timezone.utc)
    d = tmp_path / "projects" / "-some-project"
    d.mkdir(parents=True)

    fresh_file = d / "fresh.jsonl"
    fresh_file.write_text(
        json.dumps({"type": "user", "message": {"content": "no usage here"}}) + "\n"
        + _line("req_fresh", "msg_fresh", {"type": "text"}, 5_000, 50, now.isoformat()) + "\n"
    )

    stale_file = d / "stale.jsonl"
    stale_file.write_text(
        _line("req_stale", "msg_stale", {"type": "text"}, 99_000, 999, now.isoformat()) + "\n"
    )
    old_epoch = (now - timedelta(hours=10)).timestamp()
    os.utime(stale_file, (old_epoch, old_epoch))

    opened = []
    real_open = builtins.open

    def spy_open(path, *args, **kwargs):
        opened.append(Path(path))
        return real_open(path, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", spy_open)
    calc = UsageCalculator(claude_dir=tmp_path)
    u = calc.calculate_usage(since=now - timedelta(hours=5))
    assert fresh_file in opened
    assert stale_file not in opened, "stale JSONL file should not be opened when mtime precedes window"
    assert u.cache_read_tokens == 5_000
    assert u.output_tokens == 50
    assert u.per_model["claude-opus-5-5"]["cache_read_tokens"] == 5_000


def test_b395_naive_since_includes_recent_files_and_aggregates_multiple_models(tmp_path):
    """B-395: naive `since` datetimes still work and in-place per_model aggregation matches __add__."""
    now = datetime.now(timezone.utc)
    ts = now.isoformat()
    l1 = _line("req_1", "msg_1", {"type": "text"}, 1_000, 10, ts)
    l2 = json.dumps({
        "type": "assistant", "timestamp": ts, "requestId": "req_2",
        "message": {"id": "msg_2", "model": "claude-sonnet-4-6", "content": [{"type": "text"}],
                    "usage": {"input_tokens": 3, "output_tokens": 20,
                              "cache_read_input_tokens": 2_000, "cache_creation_input_tokens": 50}},
    })
    calc = _write(tmp_path, [l1, l2])
    u = calc.calculate_usage(since=datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=1))
    assert u.input_tokens == 5
    assert u.output_tokens == 30
    assert u.cache_read_tokens == 3_000
    assert u.cache_creation_tokens == 150
    assert set(u.per_model) == {"claude-opus-5-5", "claude-sonnet-4-6"}
