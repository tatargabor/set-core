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
