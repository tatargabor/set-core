"""The thread ledger: identity, persistence, the merge rule, the read states.

Plain functions on tmp_path. The ledger file is the only thing under test here; the
sources and the CLI have their own files. No real state directory, no network, no git.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest

from set_orch.threads import ledger as th
from set_orch.threads.sources import Finding

NOW = 2000000000.0


def finding(key: str, title: str = "a thread", pointer: str = "some/where",
            kind: str = "file") -> Finding:
    return Finding(source_key=key, title=title, pointer=pointer, pointer_kind=kind)


def fresh(directory: Path, pkey: str = "abc123def4567890") -> dict:
    return th.load_ledger(directory, pkey)


def test_thread_id_is_stable_and_12_hex():
    a = th.thread_id("change", "pkey1", "fast-login")
    b = th.thread_id("change", "pkey1", "fast-login")
    c = th.thread_id("change", "pkey2", "fast-login")
    d = th.thread_id("handoff", "pkey1", "fast-login")
    assert a == b and a != c and a != d
    assert len(a) == 12 and all(ch in "0123456789abcdef" for ch in a)


def test_project_key_is_a_path_hash():
    one = th.project_key(Path("/x/acme-app"))
    other = th.project_key(Path("/x/acme-app-2"))
    assert one != other and len(one) == 16


def test_merge_creates_one_thread_per_finding():
    led = fresh(Path("/unused"))
    counts = th.merge_source(led, "change", [finding("fast-login")], {}, "pk", "acme-app", NOW)
    assert counts == {"found": 1, "new": 1, "closed": 0, "reopened": 0, "kept": 0}
    (rec,) = led["threads"].values()
    assert rec["state"] == "open" and rec["project"] == "acme-app"
    assert rec["source"] == "change" and rec["source_key"] == "fast-login"
    assert rec["first_seen"] == NOW == rec["last_seen"]
    assert rec["closed"] is None and rec["later_until"] is None


def test_found_again_updates_last_seen_and_keeps_first_seen():
    led = fresh(Path("/unused"))
    th.merge_source(led, "change", [finding("fast-login")], {}, "pk", "acme-app", NOW)
    th.merge_source(led, "change", [finding("fast-login")], {}, "pk", "acme-app", NOW + 86400)
    (rec,) = led["threads"].values()
    assert rec["first_seen"] == NOW and rec["last_seen"] == NOW + 86400


def test_not_found_closes_by_trace_with_the_sources_evidence():
    led = fresh(Path("/unused"))
    th.merge_source(led, "change", [finding("fast-login")], {}, "pk", "acme-app", NOW)
    counts = th.merge_source(led, "change", [], {"fast-login": "change archived"}, "pk",
                             "acme-app", NOW + 86400)
    assert counts["closed"] == 1
    (rec,) = led["threads"].values()
    assert rec["state"] == "closed"
    assert rec["closed"]["kind"] == "by-trace"
    assert rec["closed"]["evidence"] == "change archived"
    assert rec["closed"]["at"] == NOW + 86400
    assert "later_until" not in rec or rec["later_until"] is None


def test_a_by_trace_close_reopens_when_found_again():
    led = fresh(Path("/unused"))
    th.merge_source(led, "handoff", [finding("0726-3f9a")], {}, "pk", "acme-app", NOW)
    th.merge_source(led, "handoff", [], {"0726-3f9a": "the handoff's header entered another session"},
                    "pk", "acme-app", NOW + 1)
    counts = th.merge_source(led, "handoff", [finding("0726-3f9a")], {}, "pk", "acme-app", NOW + 2)
    assert counts["reopened"] == 1
    (rec,) = led["threads"].values()
    assert rec["state"] == "open" and rec["closed"] is None


def test_a_dropped_thread_stays_closed_when_found_again():
    led = fresh(Path("/unused"))
    th.merge_source(led, "change", [finding("fast-login")], {}, "pk", "acme-app", NOW)
    (tid, rec) = next(iter(led["threads"].items()))
    rec["state"] = "closed"
    rec["closed"] = {"kind": "dropped", "at": NOW, "reason": "not wanted"}
    counts = th.merge_source(led, "change", [finding("fast-login")], {}, "pk", "acme-app", NOW + 5)
    assert counts == {"found": 1, "new": 0, "closed": 0, "reopened": 0, "kept": 0}
    assert led["threads"][tid]["state"] == "closed"
    assert led["threads"][tid]["closed"]["kind"] == "dropped"
    assert led["threads"][tid]["last_seen"] == NOW + 5


def test_merge_only_closes_threads_of_its_own_source():
    led = fresh(Path("/unused"))
    th.merge_source(led, "change", [finding("fast-login")], {}, "pk", "acme-app", NOW)
    th.merge_source(led, "handoff", [], {}, "pk", "acme-app", NOW + 1)
    (rec,) = led["threads"].values()
    assert rec["state"] == "open"        # the handoff source said nothing about it


def test_a_thread_with_no_evidence_line_is_kept_not_closed():
    """The wrong pattern held (review O5): a thread of a READ source that was neither
    found nor given an evidence line closed with the default "the condition no longer
    holds" — a close on a condition nobody observed. It is kept exactly as it is and
    counted under `kept`, which the scan summary prints."""
    led = fresh(Path("/unused"))
    th.merge_source(led, "request", [finding("e-1")], {}, "pk", "acme-app", NOW)
    counts = th.merge_source(led, "request", [], {}, "pk", "acme-app", NOW + 86400)
    assert counts["closed"] == 0 and counts["kept"] == 1
    (rec,) = led["threads"].values()
    assert rec["state"] == "open"
    assert rec["last_seen"] == NOW            # kept exactly as it is, not even touched


def test_a_later_thread_past_its_date_is_open_for_display():
    rec = {"state": "later", "later_until": "2020-01-01"}
    assert th.open_for_display(rec, NOW)
    rec = {"state": "later", "later_until": "2035-01-01"}
    assert not th.open_for_display(rec, NOW)
    assert th.open_for_display({"state": "open"}, NOW)
    assert not th.open_for_display({"state": "closed"}, NOW)


def test_a_later_thread_found_again_after_its_date_reopens():
    led = fresh(Path("/unused"))
    th.merge_source(led, "change", [finding("fast-login")], {}, "pk", "acme-app", NOW)
    (tid, rec) = next(iter(led["threads"].items()))
    rec["state"] = "later"
    rec["later_until"] = "1970-01-01"            # long past
    counts = th.merge_source(led, "change", [finding("fast-login")], {}, "pk", "acme-app", NOW + 1)
    assert counts["reopened"] == 1
    assert led["threads"][tid]["state"] == "open"


def test_save_and_load_round_trip_preserves_unknown_fields(tmp_path):
    pkey = "abc123def4567890"
    led = th.load_ledger(tmp_path, pkey)
    th.merge_source(led, "change", [finding("fast-login")], {}, pkey, "acme-app", NOW)
    led["threads"][th.thread_id("change", pkey, "fast-login")]["verdict"] = {"score": 3}
    led["owner_note"] = "kept"
    led["project"] = "acme-app"
    led["sources"]["change"] = {"state": "read", "at": NOW}
    led["last_scan"] = NOW + 1
    th.save_ledger(tmp_path, pkey, led)
    back = th.load_ledger(tmp_path, pkey)
    assert back["owner_note"] == "kept"
    assert back["project"] == "acme-app" and back["last_scan"] == NOW + 1
    (rec,) = back["threads"].values()
    assert rec["verdict"] == {"score": 3}
    assert rec["title"] == "a thread"
    assert back["sources"]["change"]["state"] == "read"


def test_a_corrupt_ledger_file_raises_instead_of_reading_empty(tmp_path):
    """The wrong pattern held: a file that exists but cannot be parsed read as an empty
    ledger, and the next scan then SAVED over it — every dropped thread of the project
    came back as new open work. An unreadable ledger must refuse, not read as zero."""
    (tmp_path / "abc123def4567890.json").write_text("this is not json{")
    with pytest.raises(th.LedgerUnreadable):
        th.load_ledger(tmp_path, "abc123def4567890")
    # a missing file is still an empty ledger: nothing has been scanned yet
    assert th.load_ledger(tmp_path, "ffffffffffffffff")["threads"] == {}


def test_non_dict_entries_make_the_ledger_unreadable_not_dropped(tmp_path):
    """The wrong pattern held: entries of the wrong type inside threads/sources were
    filtered out at load and vanished at the next save, silently breaking the
    "unknown fields survive" promise."""
    pkey = "abc123def4567890"
    led = th.load_ledger(tmp_path, pkey)
    th.merge_source(led, "change", [finding("fast-login")], {}, pkey, "acme-app", NOW)
    led["threads"]["junk"] = "not a dict"
    th.save_ledger(tmp_path, pkey, led)
    with pytest.raises(th.LedgerUnreadable):
        th.load_ledger(tmp_path, pkey)


def test_merge_refreshes_the_project_name_of_found_records():
    """The wrong pattern held: a project renamed in the registry kept threads whose
    `project` still said the old name, so `list --project NEW` found nothing."""
    led = fresh(Path("/unused"))
    th.merge_source(led, "change", [finding("fast-login")], {}, "pk", "acme-app", NOW)
    th.merge_source(led, "change", [finding("fast-login")], {}, "pk", "beta-app", NOW + 1)
    (rec,) = led["threads"].values()
    assert rec["project"] == "beta-app"


def test_the_ledger_file_is_owner_only_and_atomic(tmp_path):
    pkey = "abc123def4567890"
    led = th.load_ledger(tmp_path, pkey)
    th.merge_source(led, "change", [finding("x")], {}, pkey, "acme-app", NOW)
    old = os.umask(0)
    try:
        th.save_ledger(tmp_path, pkey, led)
        assert (tmp_path / f"{pkey}.json").stat().st_mode & 0o777 == 0o600
        assert tmp_path.stat().st_mode & 0o777 == 0o700
        assert not (tmp_path / f"{pkey}.json.tmp").exists()
    finally:
        os.umask(old)


def test_open_threads_of_filters_by_source_and_state():
    led = fresh(Path("/unused"))
    th.merge_source(led, "change", [finding("a"), finding("b")], {}, "pk", "acme-app", NOW)
    th.merge_source(led, "handoff", [finding("0726-3f9a")], {}, "pk", "acme-app", NOW)
    rec = led["threads"][th.thread_id("change", "pk", "b")]
    rec["state"] = "closed"
    rec["closed"] = {"kind": "by-trace", "at": NOW, "evidence": "change archived"}
    open_change = th.open_threads_of(led, "change")
    assert set(open_change) == {th.thread_id("change", "pk", "a")}
    assert set(th.open_threads_of(led, "request")) == set()


def test_json_payload_shape_of_a_record(tmp_path):
    pkey = "abc123def4567890"
    led = th.load_ledger(tmp_path, pkey)
    th.merge_source(led, "session", [Finding("sess-1", "a title", "sess-1", "id")],
                    {}, pkey, "acme-app", NOW)
    led["last_scan"] = NOW
    th.save_ledger(tmp_path, pkey, led)
    data = json.loads((tmp_path / f"{pkey}.json").read_text())
    assert set(data) >= {"project", "last_scan", "sources", "threads"}
    (rec,) = data["threads"].values()
    for field in ("id", "project", "title", "source", "pointer", "state",
                  "first_seen", "last_seen", "later_until", "closed"):
        assert field in rec
