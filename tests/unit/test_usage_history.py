"""The usage-history collector: one request counted once, one pass reading
only what was appended, and an answer that carries counts and nothing else.

Every test works on transcripts under `tmp_path` with an injected clock —
the real `~/.claude` is never read, and the directory is deliberately named
after a project so the no-leak assertions have something to catch.
"""

from __future__ import annotations

import json
import os
import threading
import time
from datetime import timezone, datetime

import pytest

from set_orch.usage.history import (
    ERROR_NO_DIRECTORY, UsageHistory, not_running_snapshot,
)

#: One clock reading for the whole run, placed 150 s into a 5-minute bucket.
#: Unaligned, a record at -60 s and one at -120 s land in neighbouring buckets
#: whenever the clock is 60..120 s past a boundary — one run in five.
FIXED = (int(time.time()) // 300) * 300 + 150

SECRET = "-secret-project-name"


def _ts(offset_seconds: float) -> str:
    moment = datetime.fromtimestamp(FIXED + offset_seconds, timezone.utc)
    return moment.isoformat().replace("+00:00", "Z")


def _usage(*, input=10, cache_read=0, cw5=0, cw1h=0, cache_creation=0, output=5) -> dict:
    return {
        "input_tokens": input,
        "cache_read_input_tokens": cache_read,
        "cache_creation_input_tokens": cache_creation,
        "cache_creation": {
            "ephemeral_5m_input_tokens": cw5,
            "ephemeral_1h_input_tokens": cw1h,
        },
        "output_tokens": output,
    }


def _line(*, model="claude-sonnet-5-5", timestamp=None, usage=None,
          request_id="req_1", message_id="msg_1", pad=0, **usage_kw) -> str:
    message = {"model": model, "usage": usage if usage is not None else _usage(**usage_kw)}
    if message_id is not None:
        message["id"] = message_id
    record = {"type": "assistant",
              "timestamp": timestamp if timestamp is not None else _ts(0),
              "message": message}
    if request_id is not None:
        record["requestId"] = request_id
    if pad:
        record["padding"] = "x" * pad
    return json.dumps(record)


def _make(tmp_path, **kwargs):
    projects = tmp_path / "projects" / SECRET
    projects.mkdir(parents=True)
    history = UsageHistory(projects_dir=projects, now=lambda: FIXED, **kwargs)
    return history, projects


def _total_requests(snapshot) -> int:
    return sum(figures["requests"] for figures in snapshot["totals"].values())


# ---- collection: two models, unknown, synthetic ----------------------------

def test_two_models_in_one_bucket(tmp_path):
    history, projects = _make(tmp_path)
    (projects / "s.jsonl").write_text(
        _line(model="claude-sonnet-5-5", request_id="r1", timestamp=_ts(-60)) + "\n"
        + _line(model="glm-5.3", request_id="r2", timestamp=_ts(-120)) + "\n")

    history.scan_once()

    snapshot = history.snapshot("1h")
    bucket = next(b for b in snapshot["buckets"] if b["by"])
    assert bucket["by"]["sonnet"]["requests"] == 1
    assert bucket["by"]["glm"]["requests"] == 1
    assert snapshot["models"]["glm"] == ["glm-5.3"]
    assert snapshot["families"] == ["sonnet", "glm"]


def test_an_unknown_model_name_lands_under_other(tmp_path):
    history, projects = _make(tmp_path)
    (projects / "s.jsonl").write_text(
        _line(model="some-new-model", request_id="r1") + "\n")

    history.scan_once()

    snapshot = history.snapshot("1h")
    assert snapshot["families"] == ["other"]
    assert snapshot["models"]["other"] == ["some-new-model"]


def test_a_synthetic_record_changes_no_bucket(tmp_path):
    history, projects = _make(tmp_path)
    (projects / "s.jsonl").write_text(_line(model="<synthetic>") + "\n")

    history.scan_once()

    snapshot = history.snapshot("1h")
    assert snapshot["families"] == []
    assert snapshot["totals"] == {}
    assert all(b["by"] == {} for b in snapshot["buckets"])


# ---- one request counted once ----------------------------------------------

def test_three_lines_of_one_request(tmp_path):
    history, projects = _make(tmp_path)
    body = _line(request_id="r1", timestamp=_ts(-60), cache_read=700)
    (projects / "s.jsonl").write_text(body + "\n" + body + "\n" + body + "\n")

    history.scan_once()

    snapshot = history.snapshot("1h")
    assert snapshot["totals"]["sonnet"]["requests"] == 1
    assert snapshot["totals"]["sonnet"]["cache_read"] == 700


def test_the_same_request_in_two_files_is_counted_once(tmp_path):
    history, projects = _make(tmp_path)
    body = _line(request_id="r1", input=44, timestamp=_ts(-60))
    (projects / "a.jsonl").write_text(body + "\n")
    (projects / "b.jsonl").write_text(body + "\n")

    history.scan_once()

    snapshot = history.snapshot("1h")
    assert snapshot["totals"]["sonnet"]["requests"] == 1
    assert snapshot["totals"]["sonnet"]["input"] == 44


def test_a_record_without_request_id_keys_on_message_id(tmp_path):
    history, projects = _make(tmp_path)
    body = _line(model="glm-5.3", request_id=None, message_id="msg_X",
                 timestamp=_ts(-60), input=7)
    (projects / "s.jsonl").write_text(body + "\n" + body + "\n")

    history.scan_once()

    snapshot = history.snapshot("1h")
    assert snapshot["totals"]["glm"]["requests"] == 1
    assert snapshot["totals"]["glm"]["input"] == 7


def test_a_record_with_no_key_is_counted_as_unkeyed(tmp_path):
    history, projects = _make(tmp_path)
    (projects / "s.jsonl").write_text(
        _line(request_id=None, message_id=None) + "\n")

    history.scan_once()

    snapshot = history.snapshot("1h")
    assert snapshot["unkeyed"] == 1
    assert snapshot["families"] == []
    assert all(b["by"] == {} for b in snapshot["buckets"])


# ---- a pass reads only what was appended ------------------------------------

def test_a_line_appended_between_two_passes(tmp_path):
    history, projects = _make(tmp_path)
    transcript = projects / "s.jsonl"
    transcript.write_text(_line(request_id="r1", input=10, timestamp=_ts(-60)) + "\n")
    history.scan_once()

    with transcript.open("a") as handle:
        handle.write(_line(request_id="r2", input=20, timestamp=_ts(-60)) + "\n")
    history.scan_once()

    snapshot = history.snapshot("1h")
    assert _total_requests(snapshot) == 2
    assert snapshot["totals"]["sonnet"]["input"] == 30

    # And a third pass with nothing new counts nothing again.
    history.scan_once()
    assert _total_requests(history.snapshot("1h")) == 2


def test_a_line_still_being_written_is_not_counted_yet(tmp_path):
    history, projects = _make(tmp_path)
    transcript = projects / "s.jsonl"
    complete = _line(request_id="r1", timestamp=_ts(-60))
    partial = _line(request_id="r2", timestamp=_ts(-60))
    transcript.write_text(complete + "\n" + partial)  # no trailing newline

    history.scan_once()
    assert _total_requests(history.snapshot("1h")) == 1

    with transcript.open("a") as handle:
        handle.write("\n")
    history.scan_once()

    snapshot = history.snapshot("1h")
    assert _total_requests(snapshot) == 2
    assert snapshot["totals"]["sonnet"]["requests"] == 2


def test_a_truncated_file_is_read_from_the_start_without_recounting(tmp_path):
    history, projects = _make(tmp_path)
    transcript = projects / "s.jsonl"
    transcript.write_text(
        _line(request_id="rA", timestamp=_ts(-60), pad=400) + "\n"
        + _line(request_id="rB", timestamp=_ts(-60), pad=400) + "\n")
    history.scan_once()
    assert _total_requests(history.snapshot("1h")) == 2

    # Shorter than the remembered offset, carrying rA again AND a new rC. Without
    # the new request the test cannot tell "read again and deduplicated" from
    # "read nothing": a seek past the end of the shorter file also leaves 2.
    replacement = (_line(request_id="rA", timestamp=_ts(-30)) + "\n"
                   + _line(request_id="rC", timestamp=_ts(-30)) + "\n")
    assert len(replacement) < 800, "the test's premise: the file shrank"
    transcript.write_text(replacement)
    history.scan_once()

    snapshot = history.snapshot("1h")
    assert _total_requests(snapshot) == 3, "rC is read, rA is not counted twice"


def test_an_unreadable_file_is_skipped_and_the_pass_completes(tmp_path):
    history, projects = _make(tmp_path)
    (projects / "good.jsonl").write_text(_line(request_id="r1") + "\n")
    bad = projects / "bad.jsonl"
    bad.write_text(_line(request_id="r2") + "\n")

    real_open = history._open

    def refusing(path):
        if path == str(bad):
            raise PermissionError("cannot open")
        return real_open(path)

    history._open = refusing
    history.scan_once()

    snapshot = history.snapshot("1h")
    assert _total_requests(snapshot) == 1
    assert snapshot["state"] == "ready"


# ---- the answer's shape ------------------------------------------------------

def test_the_answer_carries_no_directory_name(tmp_path):
    history, projects = _make(tmp_path)
    (projects / "s.jsonl").write_text(_line(request_id="r1") + "\n")
    history.scan_once()

    text = json.dumps(history.snapshot("24h"))
    assert "secret-project-name" not in text
    assert str(projects) not in text


def test_the_default_ranges_bucket_counts(tmp_path):
    history, _ = _make(tmp_path)

    for range_name, seconds, count in (("1h", 300, 12), ("6h", 900, 24),
                                       ("24h", 1800, 48), ("7d", 10800, 56)):
        snapshot = history.snapshot(range_name)
        assert snapshot["bucket_seconds"] == seconds
        assert len(snapshot["buckets"]) == count

    try:
        history.snapshot("30d")
    except ValueError:
        pass
    else:
        raise AssertionError("an unknown range must raise ValueError")


def test_an_empty_bucket_inside_the_range_is_present(tmp_path):
    history, projects = _make(tmp_path)
    (projects / "s.jsonl").write_text(
        _line(request_id="r1", timestamp=_ts(-60)) + "\n"
        + _line(request_id="r2", timestamp=_ts(-1200)) + "\n")
    history.scan_once()

    snapshot = history.snapshot("1h")
    filled = [i for i, b in enumerate(snapshot["buckets"]) if b["by"]]
    assert len(filled) == 2
    between = snapshot["buckets"][filled[0] + 1:filled[1]]
    assert between, "the test's premise: a gap exists between the two requests"
    assert all(b["by"] == {} for b in between)


def test_the_weighted_figure_and_the_raw_sum(tmp_path):
    history, projects = _make(tmp_path)
    (projects / "s.jsonl").write_text(
        _line(request_id="r1", timestamp=_ts(-60),
              input=100, cache_read=1000, cw5=200, cw1h=300, output=10) + "\n")
    history.scan_once()

    snapshot = history.snapshot("1h")
    figures = snapshot["totals"]["sonnet"]
    assert figures["cache_write"] == 500
    assert figures["raw"] == 1610
    assert figures["weighted"] == 1100


# ---- state -------------------------------------------------------------------

def test_scanning_until_the_first_pass_has_finished(tmp_path):
    history, projects = _make(tmp_path)
    (projects / "s.jsonl").write_text(_line(request_id="r1") + "\n")

    before = history.snapshot("24h")
    assert before["state"] == "scanning"
    assert before["scanned_at"] is None
    assert len(before["buckets"]) == 48

    history.scan_once()

    after = history.snapshot("24h")
    assert after["state"] == "ready"
    assert after["scanned_at"] is not None
    assert after["last_error"] is None


def test_a_failed_pass_after_a_good_one_keeps_the_counts(tmp_path):
    history, projects = _make(tmp_path)
    (projects / "s.jsonl").write_text(_line(request_id="r1", input=11) + "\n")
    history._pass()
    good = history.snapshot("1h")
    assert good["state"] == "ready"

    def explode():
        # The text quotes the directory, spaces and all: what a real
        # PermissionError does, and what a path-masking pattern let through.
        raise PermissionError(f"cannot list '{projects}/Acme Corp Ltd/s.jsonl'")

    history._iter_files = explode
    history._pass()

    after = history.snapshot("1h")
    assert after["state"] == "ready"
    assert after["totals"] == good["totals"]
    assert after["last_error"] == "PermissionError"
    assert "secret-project-name" not in json.dumps(after)
    assert "Corp" not in json.dumps(after)


def test_the_not_running_snapshot_has_the_ranges_shape():
    snapshot = not_running_snapshot("24h")
    assert snapshot["state"] == "not-running"
    assert snapshot["families"] == []
    assert snapshot["totals"] == {}
    assert snapshot["last_error"] == "collector-not-running"
    assert snapshot["scanned_at"] is None
    assert len(snapshot["buckets"]) == 48
    assert all(b["by"] == {} for b in snapshot["buckets"])


def test_a_cache_write_of_unstated_kind_counts_as_five_minute(tmp_path):
    history, projects = _make(tmp_path)
    (projects / "s.jsonl").write_text(
        _line(request_id="r1", timestamp=_ts(-60),
              cache_creation=150, cw5=0, cw1h=0) + "\n")
    history.scan_once()

    bucket = next(b for b in history.snapshot("1h")["buckets"] if b["by"])
    figures = bucket["by"]["sonnet"]
    assert figures["cache_write"] == 150
    assert figures["weighted"] == 10 + 150 * 1.25 + 5 * 5


# ---- what the first review found ---------------------------------------------

def test_a_later_line_with_a_larger_output_adds_only_the_difference(tmp_path):
    history, projects = _make(tmp_path)
    transcript = projects / "s.jsonl"
    transcript.write_text(_line(request_id="r1", timestamp=_ts(-60), input=10, output=5) + "\n")
    history.scan_once()

    # The same request again in a LATER pass, with the final output figure.
    with transcript.open("a") as handle:
        handle.write(_line(request_id="r1", timestamp=_ts(-50), input=10, output=40) + "\n")
        handle.write(_line(request_id="r1", timestamp=_ts(-50), input=10, output=12) + "\n")
    history.scan_once()

    figures = history.snapshot("1h")["totals"]["sonnet"]
    assert figures["requests"] == 1
    assert figures["input"] == 10, "the input is counted once"
    assert figures["output"] == 40, "the largest output, not the sum and not the last"


def test_a_line_that_cannot_be_ingested_costs_one_line_not_the_rest_of_the_file(tmp_path):
    history, projects = _make(tmp_path)
    bad_key = json.loads(_line(request_id="r_bad"))
    bad_key["requestId"] = ["not", "a", "string"]       # unhashable as a dict key
    bad_figure = _line(request_id="r_inf").replace('"input_tokens": 10', '"input_tokens": 1e400')
    (projects / "s.jsonl").write_text(
        _line(request_id="r1") + "\n" + json.dumps(bad_key) + "\n" + bad_figure + "\n"
        + _line(request_id="r2") + "\n")

    history.scan_once()

    snapshot = history.snapshot("1h")
    # r1 and r2 on both sides of the bad lines. The record with the infinite
    # figure is a line that could not be ingested — counted as that, not as a
    # request with a silent zero in it.
    assert snapshot["totals"]["sonnet"]["requests"] == 2
    assert snapshot["totals"]["sonnet"]["input"] == 20
    assert snapshot["unkeyed"] == 1
    assert snapshot["failed_lines"] == 1
    assert snapshot["state"] == "ready"


def test_an_ingest_that_raises_is_counted_and_the_chunk_goes_on(tmp_path):
    history, projects = _make(tmp_path)
    (projects / "s.jsonl").write_text(
        _line(request_id="r1") + "\n" + _line(request_id="r2") + "\n"
        + _line(request_id="r3") + "\n")
    real = history.ingest_line

    def flaky(raw):
        if b"r2" in raw:
            raise ValueError("boom")
        return real(raw)

    history.ingest_line = flaky
    history.scan_once()

    snapshot = history.snapshot("1h")
    assert snapshot["totals"]["sonnet"]["requests"] == 2, "r3 is not lost with r2"
    assert snapshot["failed_lines"] == 1


def test_a_missing_directory_is_a_failed_pass_not_a_quiet_machine(tmp_path):
    history = UsageHistory(projects_dir=tmp_path / "nowhere", now=lambda: FIXED)

    history._pass()

    snapshot = history.snapshot("24h")
    assert snapshot["state"] == "scanning", "never `ready`: nothing was measured"
    assert snapshot["last_error"] == ERROR_NO_DIRECTORY
    assert snapshot["scanned_at"] is None
    with pytest.raises(Exception):
        history.scan_once()


def test_unreadable_files_are_counted_in_the_answer(tmp_path):
    history, projects = _make(tmp_path)
    (projects / "good.jsonl").write_text(_line(request_id="r1") + "\n")
    (projects / "bad.jsonl").write_text(_line(request_id="r2") + "\n")
    real_open = history._open

    def picky(path):
        if path.endswith("bad.jsonl"):
            raise PermissionError(path)
        return real_open(path)

    history._open = picky
    history.scan_once()

    snapshot = history.snapshot("1h")
    assert snapshot["unreadable_files"] == 1
    assert _total_requests(snapshot) == 1
    assert "bad.jsonl" not in json.dumps(snapshot)

    history._open = real_open
    history.scan_once()
    assert history.snapshot("1h")["unreadable_files"] == 0, "the count is the last pass's"
    assert _total_requests(history.snapshot("1h")) == 2


def test_a_record_older_than_the_window_is_not_kept(tmp_path):
    history, projects = _make(tmp_path)
    (projects / "s.jsonl").write_text(
        _line(request_id="old", timestamp=_ts(-9 * 86400)) + "\n"
        + _line(request_id="new", timestamp=_ts(-60)) + "\n")

    history.scan_once()

    assert _total_requests(history.snapshot("7d")) == 1
    assert len(history._seen) == 1, "the old request's key is not held"

    # The end-of-pass prune alone would also give the two lines above. What the
    # early exit buys is DURING the pass: on a cold scan every old request would
    # otherwise sit in memory until the pass ends. So: ingest alone, no prune.
    fresh = UsageHistory(projects_dir=projects, now=lambda: FIXED)
    fresh.ingest_line(_line(request_id="old", timestamp=_ts(-9 * 86400)))
    assert fresh._seen == {} and fresh._buckets == {}


def test_offsets_of_files_that_left_are_forgotten(tmp_path):
    history, projects = _make(tmp_path)
    gone = projects / "gone.jsonl"
    gone.write_text(_line(request_id="r1") + "\n")
    (projects / "stays.jsonl").write_text(_line(request_id="r2") + "\n")
    history.scan_once()
    assert len(history._files) == 2

    gone.unlink()
    history.scan_once()

    assert len(history._files) == 1
    assert _total_requests(history.snapshot("1h")) == 2, "counts stay; only the offset goes"


# ---- what the second review found --------------------------------------------

def test_a_figure_too_large_to_be_one_fails_its_line_and_the_answer_still_comes(tmp_path):
    history, projects = _make(tmp_path)
    huge_float = _line(request_id="r_float").replace('"output_tokens": 5', '"output_tokens": 1e308')
    huge_int = _line(request_id="r_int").replace('"output_tokens": 5', '"output_tokens": 1' + "0" * 400)
    assert "1e308" in huge_float and "0" * 400 in huge_int, "the test's premise"
    (projects / "s.jsonl").write_text(
        huge_float + "\n" + huge_int + "\n" + _line(request_id="ok") + "\n")

    history.scan_once()

    # 1e308 is finite, and five times it overflowed a float inside snapshot():
    # one line took the endpoint down for the whole window.
    snapshot = history.snapshot("1h")
    figures = snapshot["totals"]["sonnet"]
    assert figures["requests"] == 1
    assert figures["output"] == 5, "only the real request is counted"
    assert snapshot["failed_lines"] == 2, "and the two others are shown as not ingested"
    json.dumps(snapshot)


def test_lines_that_could_not_be_ingested_stay_counted_after_the_next_pass(tmp_path):
    history, projects = _make(tmp_path)
    (projects / "s.jsonl").write_text(_line(request_id="r1") + "\n" + _line(request_id="r2") + "\n")
    real = history.ingest_line

    def flaky(raw):
        if b"r2" in raw:
            raise ValueError("boom")
        return real(raw)

    history.ingest_line = flaky
    history.scan_once()
    assert history.snapshot("1h")["failed_lines"] == 1

    history.ingest_line = real
    history.scan_once()

    # The position moved past r2: it is never read again. A count that went back
    # to zero here would show a complete chart a minute after losing a request.
    assert _total_requests(history.snapshot("1h")) == 1
    assert history.snapshot("1h")["failed_lines"] == 1


def test_a_file_that_left_between_the_listing_and_the_read_is_not_a_failure(tmp_path):
    history, projects = _make(tmp_path)
    (projects / "stays.jsonl").write_text(_line(request_id="r1") + "\n")
    real_list = history._iter_files

    def with_a_ghost():
        return real_list() + [str(projects / "left-already.jsonl")]

    history._iter_files = with_a_ghost
    history.scan_once()

    snapshot = history.snapshot("1h")
    assert snapshot["unreadable_files"] == 0
    assert _total_requests(snapshot) == 1


def test_a_folder_that_cannot_be_listed_is_counted(tmp_path):
    if os.geteuid() == 0:
        pytest.skip("root lists every folder")
    history, projects = _make(tmp_path)
    (projects / "good.jsonl").write_text(_line(request_id="r1") + "\n")
    locked = projects / "subagents"
    locked.mkdir()
    (locked / "hidden.jsonl").write_text(_line(request_id="r2") + "\n")
    locked.chmod(0o000)
    try:
        history.scan_once()
        snapshot = history.snapshot("1h")
    finally:
        locked.chmod(0o755)

    # A recursive glob swallows this folder: one request, no count, a calm chart.
    assert _total_requests(snapshot) == 1
    assert snapshot["unreadable_files"] == 1
    assert "subagents" not in json.dumps(snapshot)


def test_a_file_older_than_the_window_that_is_written_again_is_read_on_from_its_position(tmp_path):
    clock = {"now": FIXED}
    projects = tmp_path / "projects" / SECRET
    projects.mkdir(parents=True)
    history = UsageHistory(projects_dir=projects, now=lambda: clock["now"])
    transcript = projects / "s.jsonl"
    transcript.write_text(_line(request_id="r1", timestamp=_ts(-60)) + "\n")
    history.scan_once()
    assert len(history._files) == 1

    # Nine days pass with no write: the file leaves the window. Its position is
    # KEPT — the file is still on disk, and forgetting the position would read
    # all of it again on the next write and recount its unkeyed lines.
    clock["now"] = FIXED + 9 * 86400
    old = FIXED
    os.utime(transcript, (old, old))
    position = dict(history._files)
    history.scan_once()
    assert history._files == position
    assert history._seen == {}, "the nine-day-old request itself is gone"

    # It is written again: only the new line is read.
    reads = []
    real_ingest = history.ingest_line
    history.ingest_line = lambda raw: (reads.append(raw), real_ingest(raw))[1]
    with transcript.open("a") as handle:
        handle.write(json.dumps({
            "type": "assistant", "requestId": "r2",
            "timestamp": datetime.fromtimestamp(clock["now"] - 60, timezone.utc).isoformat(),
            "message": {"model": "claude-sonnet-5-5", "id": "m2", "usage": _usage()},
        }) + "\n")
    # The write stamps the file with the REAL clock; the collector lives nine
    # days later, so give the file the time the collector believes it is.
    os.utime(transcript, (clock["now"], clock["now"]))
    history.scan_once()

    assert _total_requests(history.snapshot("7d")) == 1
    assert set(history._seen) == {"r2"}
    assert len(reads) == 1, "the old line was not read a second time"


def test_a_stop_asked_for_mid_pass_ends_the_pass_between_files(tmp_path):
    history, projects = _make(tmp_path)
    for name in ("a", "b", "c"):
        (projects / f"{name}.jsonl").write_text(_line(request_id=f"r_{name}") + "\n")
    real_open = history._open
    opened = []

    def stop_after_the_first(path):
        opened.append(path)
        history._stop.set()
        return real_open(path)

    history._open = stop_after_the_first
    history.scan_once()

    assert len(opened) == 1, "no file is opened after the stop"
    # And a pass that was cut short is not a finished pass.
    assert history.snapshot("1h")["state"] == "scanning"


def test_stop_returns_and_the_thread_ends(tmp_path):
    history, projects = _make(tmp_path, interval=3600)
    (projects / "s.jsonl").write_text(_line(request_id="r1") + "\n")
    history.start()
    thread = history._thread
    deadline = time.time() + 5
    while history.snapshot("1h")["state"] != "ready" and time.time() < deadline:
        time.sleep(0.01)
    assert history.snapshot("1h")["state"] == "ready"

    history.stop()

    assert isinstance(thread, threading.Thread) and not thread.is_alive()


# ---- what the third review found ---------------------------------------------

def test_a_stat_that_fails_once_does_not_cost_the_file_its_position(tmp_path, monkeypatch):
    history, projects = _make(tmp_path)
    transcript = projects / "s.jsonl"
    no_key = json.loads(_line(request_id=None, message_id=None))
    transcript.write_text(json.dumps(no_key) + "\n" + _line(request_id="r1") + "\n")
    history.scan_once()
    assert history.snapshot("1h")["unkeyed"] == 1
    position = dict(history._files)

    real_stat = os.stat

    def failing_stat(path, *args, **kwargs):
        if str(path).endswith("s.jsonl"):
            raise PermissionError(13, "denied")
        return real_stat(path, *args, **kwargs)

    monkeypatch.setattr(os, "stat", failing_stat)
    history.scan_once()
    assert history.snapshot("1h")["unreadable_files"] == 1
    assert history._files == position, "the position survives one failed stat"
    monkeypatch.setattr(os, "stat", real_stat)

    history.scan_once()

    snapshot = history.snapshot("1h")
    assert snapshot["unreadable_files"] == 0
    assert snapshot["unkeyed"] == 1, "the unkeyed line is not counted a second time"


def test_a_failed_line_is_counted_even_when_the_pass_does_not_finish(tmp_path):
    history, projects = _make(tmp_path)
    (projects / "a.jsonl").write_text(_line(request_id="r1") + "\n")
    (projects / "b.jsonl").write_text(_line(request_id="r2") + "\n")
    real = history.ingest_line

    def bad_then_stop(raw):
        if b"r1" in raw:
            history._stop.set()          # the pass ends before b.jsonl
            raise ValueError("boom")
        return real(raw)

    history.ingest_line = bad_then_stop
    history.scan_once()

    snapshot = history.snapshot("1h")
    assert snapshot["state"] == "scanning", "the pass was cut short"
    assert snapshot["failed_lines"] == 1, "and the line it lost is still counted"


# ---- the report a remote host is read in --------------------------------------

def test_export_has_exactly_the_report_keys_and_no_directory(tmp_path):
    history, projects = _make(tmp_path)
    (projects / "s.jsonl").write_text(
        _line(request_id="r1") + "\n"
        + _line(model="glm-5.3", request_id=None, message_id="msg_g") + "\n")
    history.scan_once()

    report = history.export()
    assert set(report) == {"v", "bucket_seconds", "buckets", "models", "unkeyed",
                           "unreadable_files", "failed_lines", "last_error"}
    assert report["v"] == 1 and isinstance(report["v"], int)
    assert report["bucket_seconds"] == 300
    assert report["last_error"] is None
    # Bucket starts as decimal strings of multiples of 300, six ints per family.
    starts = list(report["buckets"])
    assert starts and all(key.isdigit() and int(key) % 300 == 0 for key in starts)
    for families in report["buckets"].values():
        for vector in families.values():
            assert isinstance(vector, list) and len(vector) == 6
            assert all(isinstance(n, int) and not isinstance(n, bool) for n in vector)
    assert report["models"]["glm"] == ["glm-5.3"]

    text = json.dumps(report)
    assert "secret-project-name" not in text
    assert str(tmp_path) not in text


def test_parts_is_a_copy_mutating_it_changes_nothing(tmp_path):
    history, projects = _make(tmp_path)
    (projects / "s.jsonl").write_text(_line(request_id="r1") + "\n")
    history.scan_once()
    before = history.snapshot("1h")["totals"]

    parts = history.parts()
    for start in list(parts["buckets"]):
        parts["buckets"][start]["sonnet"][0] += 99
    parts["models"].setdefault("sonnet", []).append("tampered")
    parts["state"] = "not-running"
    parts["unkeyed"] += 5

    after = history.snapshot("1h")
    assert after["totals"] == before
    assert after["state"] == "ready"
    assert after["unkeyed"] == 0
    assert history.parts()["models"]["sonnet"] == ["claude-sonnet-5-5"]


def _stamp(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat().replace("+00:00", "Z")


def _run_script(config_dir, timeout=60):
    """The collector's own file, run the way a remote scan runs it.

    `-S` as well as `-I`: the editable install keeps site-packages importable
    under `-I` alone, so an absolute `set_orch.*` import inside the file would
    pass here and fail on a host with only the standard library.
    """
    import subprocess
    import sys

    import set_orch.usage.history as history_module
    with open(history_module.__file__, "rb") as source:
        return subprocess.run([sys.executable, "-I", "-S", "-"], stdin=source,
                              env={**os.environ, "CLAUDE_CONFIG_DIR": str(config_dir)},
                              capture_output=True, timeout=timeout)


def test_the_script_imports_the_standard_library_only():
    """The file is shipped to a host's bare `python3 -`: every top-level
    import must be a standard-library module, and nothing may be relative."""
    import ast
    import sys
    from pathlib import Path

    import set_orch.usage.history as history_module

    tree = ast.parse(Path(history_module.__file__).read_text())
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            assert not node.level, "a relative import breaks on the host"
            if node.module:
                imported.add(node.module.split(".")[0])
    assert imported, "the premise: the file imports something"
    non_standard = imported - set(sys.stdlib_module_names)
    assert not non_standard, f"history.py imports non-stdlib modules: {sorted(non_standard)}"


def test_export_clamps_what_the_parser_rejects(tmp_path):
    """A collector that saw a 300-character model name and 70 distinct
    `other` names must still export a report the server side accepts."""
    from set_orch.usage.remote import parse_report

    history, projects = _make(tmp_path)
    lines = [_line(model="m" * 300, request_id="r_long")]
    for i in range(70):
        lines.append(_line(model=f"unk-{i:02d}", request_id=f"r_{i}"))
    (projects / "s.jsonl").write_text("\n".join(lines) + "\n")
    history.scan_once()

    report = history.export()
    names = report["models"]["other"]
    assert len(names) <= 64 and all(len(name) <= 128 for name in names)
    parsed = parse_report(json.dumps(report).encode())
    assert parsed["models"]["other"] == names


def test_export_deduplicates_names_that_share_a_128_character_prefix(tmp_path):
    """Truncate, then de-duplicate, then sort, then cut to 64: two names
    whose first 128 characters match must not appear twice in the report."""
    history, projects = _make(tmp_path)
    (projects / "s.jsonl").write_text(
        _line(model="m" * 128 + "a", request_id="r1", timestamp=_ts(-60)) + "\n"
        + _line(model="m" * 128 + "b", request_id="r2", timestamp=_ts(-60)) + "\n")
    history.scan_once()

    report = history.export()

    assert report["models"]["other"] == ["m" * 128], "one name, not two"
    from set_orch.usage.remote import parse_report
    parsed = parse_report(json.dumps(report).encode())
    assert parsed["models"]["other"] == ["m" * 128]


def test_the_local_answer_clamps_model_names_like_the_export(tmp_path):
    """R-e: `parts()` bounds model names with the ONE rule the export uses
    (`_clamp_names`) — a 300-character name and a 70-name family come out of
    the LOCAL answer clamped too, not only out of the report."""
    from set_orch.usage.remote import parse_report

    history, projects = _make(tmp_path)
    lines = [_line(model="m" * 300, request_id="r_long")]
    for i in range(70):
        lines.append(_line(model=f"unk-{i:02d}", request_id=f"r_{i}"))
    (projects / "s.jsonl").write_text("\n".join(lines) + "\n")
    history.scan_once()

    snapshot = history.snapshot("1h")
    names = snapshot["models"]["other"]
    assert len(names) <= 64, "the local answer keeps at most 64 names"
    assert all(len(name) <= 128 for name in names), "and no name over 128"
    report = history.export()
    assert names == report["models"]["other"], "one rule, one result"
    parse_report(json.dumps(report).encode())


def test_the_collector_stops_adding_names_at_a_memory_bound(tmp_path):
    """R-e: a family's set of distinct names is bounded in MEMORY — 300
    distinct names are not all held (the answer shows at most 64 anyway), and
    the bound costs no counts."""
    history, projects = _make(tmp_path)
    lines = [_line(model=f"unk-{i:04d}", request_id=f"r_{i}")
             for i in range(300)]
    (projects / "s.jsonl").write_text("\n".join(lines) + "\n")
    history.scan_once()

    assert len(history._models["other"]) <= 256, "the set is bounded"
    snapshot = history.snapshot("1h")
    assert len(snapshot["models"]["other"]) <= 64
    assert snapshot["totals"]["other"]["requests"] == 300, \
        "the counts are unaffected by the name bound"


def test_a_very_long_model_name_is_stored_cut_to_128(tmp_path):
    """N-4: the cut happens BEFORE the name enters the collector's set, so
    the 256-name bound also bounds memory; the printable check runs on the
    cut name. A 10 000-character name is stored as at most 128 characters."""
    history, projects = _make(tmp_path)
    (projects / "s.jsonl").write_text(
        _line(model="m" * 10000, request_id="r1") + "\n")
    history.scan_once()

    stored = history._models["other"]
    assert len(stored) == 1
    assert all(len(name) <= 128 for name in stored)
    assert next(iter(stored)) == "m" * 128


def test_the_name_rule_cuts_before_it_checks():
    """N-A: the rule is cut-to-128 FIRST, then the printable check on the
    cut. A 200-character name whose only unprintable character lies past
    position 128 survives as its first 128 (printable) characters — a
    check-first order (the pre-N-4 shape) drops the name whole. Names that
    share their first 128 characters merge, here as in the collector's set."""
    from set_orch.usage.history import _clamp_names

    bad_late = "m" * 150 + "\t" + "x" * 49
    assert len(bad_late) == 200 and bad_late.isprintable() is False
    assert _clamp_names([bad_late]) == ["m" * 128], \
        "the cut survives; only its own 128 characters are judged"
    assert _clamp_names([bad_late, "m" * 128 + "tail"]) == ["m" * 128], \
        "two names sharing their first 128 characters merge into one"


def test_many_and_long_model_names_on_the_local_answer(tmp_path):
    """The spec's scenario "Many and long model names", on the LOCAL answer:
    300 distinct names for one family, one of them 500 characters — at most
    64 names, none longer than 128, and the family's request count is that
    of all 300."""
    history, projects = _make(tmp_path)
    lines = [_line(model="m" * 500, request_id="r_long")]
    for i in range(299):
        lines.append(_line(model=f"unk-{i:04d}", request_id=f"r_{i}"))
    (projects / "s.jsonl").write_text("\n".join(lines) + "\n")
    history.scan_once()

    snapshot = history.snapshot("1h")
    names = snapshot["models"]["other"]
    assert len(names) <= 64, "at most 64 names for the family"
    assert all(len(name) <= 128 for name in names), "none longer than 128"
    assert snapshot["totals"]["other"]["requests"] == 300, \
        "the family's request count is that of all 300"


def test_a_model_name_that_cannot_be_encoded_is_dropped_from_the_answer(tmp_path):
    """A lone surrogate next to a family word loads out of the transcript's
    `\\udXXX` escape, so the record counts — but the name cannot survive the
    answer's UTF-8 encoding and is dropped where names are collected."""
    from set_orch.usage.remote import parse_report

    history, projects = _make(tmp_path)
    # Built with chr(): a lone surrogate in a string literal breaks the
    # test file's own compilation under pytest's assertion rewrite.
    line = _line(model=chr(0xD800) + "sonnet", request_id="r1", timestamp=_ts(-60))
    assert "\\ud800" in line, "the premise: the escape is what the file holds"
    (projects / "s.jsonl").write_text(line + "\n")
    history.scan_once()

    snapshot = history.snapshot("1h")
    assert snapshot["totals"]["sonnet"]["requests"] == 1, "the record counts"
    assert snapshot["models"]["sonnet"] == [], "the name does not travel"
    # The exact serialisation an HTTP answer goes through.
    json.dumps(snapshot, ensure_ascii=False).encode("utf-8")

    report = history.export()
    assert report["models"].get("sonnet", []) == []
    assert parse_report(json.dumps(report).encode())["models"].get("sonnet") == []


def test_the_script_prints_one_report_equal_to_the_in_process_export(tmp_path):
    projects = tmp_path / "projects" / SECRET
    projects.mkdir(parents=True)
    now = time.time()
    # One keyed record and one GLM-style record (message.id, no requestId):
    # both must be counted, once each, on either side of the comparison.
    (projects / "s.jsonl").write_text(
        _line(request_id="r1", timestamp=_stamp(now - 60)) + "\n"
        + _line(model="glm-5.3", request_id=None, message_id="msg_g",
                timestamp=_stamp(now - 60)) + "\n")
    history = UsageHistory(projects_dir=projects, now=lambda: now)
    history.scan_once()

    done = _run_script(tmp_path)

    assert done.returncode == 0, done.stderr
    # One JSON object and nothing else on stdout.
    assert done.stdout.endswith(b"\n")
    assert done.stdout.count(b"\n") == 1
    assert json.loads(done.stdout) == history.export()
    assert b"secret-project-name" not in done.stdout
    assert str(tmp_path).encode() not in done.stdout
    assert json.loads(done.stdout)["models"]["glm"] == ["glm-5.3"]


def test_the_script_without_a_transcripts_directory_reports_the_error(tmp_path):
    empty = tmp_path / "empty-config"
    empty.mkdir()

    done = _run_script(empty)

    assert done.returncode == 0, done.stderr
    report = json.loads(done.stdout)
    assert report["last_error"] == "transcript-directory-not-found"
    assert report["buckets"] == {}


# ─── Gemini & Antigravity (`agy`) transcripts ───────────────────────────────


def test_gemini_family_classification():
    assert UsageHistory.family_of("gemini-4-neon-high") == "gemini"
    assert UsageHistory.family_of("gemini-3.8-flash") == "gemini"
    assert UsageHistory.family_of("gemini-pro-orchestrator-neon") == "gemini"
    # Claude models run through `agy` still map to their own families.
    assert UsageHistory.family_of("claude-opus-5-5-high") == "opus"
    assert UsageHistory.family_of("claude-sonnet-5-5-high") == "sonnet"


def test_agy_transcript_scan_counts_planner_responses_and_skips_full_duplicate(tmp_path):
    projects = tmp_path / "projects"
    projects.mkdir()
    agy_brain = tmp_path / "brain"
    logs_dir = agy_brain / "conv-1234" / ".system_generated" / "logs"
    logs_dir.mkdir(parents=True)

    ts = _ts(-60)
    rec1 = json.dumps({
        "step_index": 1,
        "source": "MODEL",
        "type": "PLANNER_RESPONSE",
        "status": "DONE",
        "created_at": ts,
        "model": "gemini-4-neon-high",
        "input_tokens": 9_000,
        "cache_read_tokens": 0,
        "output_tokens": 200,
    })
    rec2 = json.dumps({
        "step_index": 3,
        "source": "MODEL",
        "type": "PLANNER_RESPONSE",
        "status": "DONE",
        "created_at": ts,
        "model": "gemini-4-neon-high",
        "input_tokens": 2_000,
        "cache_read_tokens": 7_000,
        "output_tokens": 300,
    })
    user_rec = json.dumps({
        "step_index": 0,
        "source": "USER",
        "type": "USER_INPUT",
        "status": "DONE",
        "created_at": ts,
        "content": "hello",
    })
    body = "\n".join([user_rec, rec1, rec2]) + "\n"
    (logs_dir / "transcript.jsonl").write_text(body, encoding="utf-8")
    # Exact duplicate written by agy alongside transcript.jsonl — must NOT double-count.
    (logs_dir / "transcript_full.jsonl").write_text(body, encoding="utf-8")

    collector = UsageHistory(projects_dir=projects, agy_dir=agy_brain, now=lambda: FIXED)
    collector.scan_once()
    snap = collector.snapshot("1h")

    assert snap["families"] == ["gemini"]
    assert snap["models"] == {"gemini": ["gemini-4-neon-high"]}
    totals = snap["totals"]["gemini"]
    assert totals["requests"] == 2
    assert totals["input"] == 11_000
    assert totals["cache_read"] == 7_000
    assert totals["cache_write"] == 0
    assert totals["output"] == 500
    assert totals["raw"] == 18_500

    # A second scan does not double-count, even if step_index appears in another conversation.
    conv2_logs = agy_brain / "conv-5678" / ".system_generated" / "logs"
    conv2_logs.mkdir(parents=True)
    (conv2_logs / "transcript.jsonl").write_text(rec1 + "\n", encoding="utf-8")
    collector.scan_once()
    snap2 = collector.snapshot("1h")
    assert snap2["totals"]["gemini"]["requests"] == 3
    assert snap2["totals"]["gemini"]["input"] == 20_000
