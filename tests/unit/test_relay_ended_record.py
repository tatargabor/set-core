"""relay-discord-forum-delete: the relay's record of ended calls.

Every end path of the question hook and of the permission hook must leave an ended record
— id and time only, no text — because the Discord bridge closes a post whose call is
recorded as ended without the two-minute grace. Driven like test_question_relay and
test_permission_relay: fakes for the outbound, the clock and the configuration; the state
directory is a real tmp_path tree, because the waiting and ended records ARE the mechanism
the bridge reads.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

from set_orch.fleet import question_relay as qr

SESSION = "1bf7b969-5208-4020-9aae-850d27d41dae"
SECRET = "Should we drop the customers table?"
PSESSION = "47f1763f-c5c5-4f3a"
CMD = {"command": "psql prod -c 'drop table x'", "description": "drop"}


def ask_input():
    return {"session_id": SESSION, "tool_use_id": "toolu_01ABC", "cwd": "/somewhere/project",
            "tool_name": "AskUserQuestion",
            "tool_input": {"questions": [{"question": SECRET, "header": "Drop table",
                                          "options": [{"label": "Yes"}, {"label": "No"}],
                                          "multiSelect": False}]}}


def config(**over):
    base = {qr.KEY_ENABLED: "true", qr.KEY_TARGET: "command",
            qr.KEY_COMMAND: "bridge be --json -", qr.KEY_AUDIENCE: "DEV"}
    base.update(over)
    store = {k: v for k, v in base.items() if v is not None}

    def get(key, project=None, default=None):
        return store.get(key, default)
    get.store = store
    return get


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


def run_ask(tmp_path, get=None, *, on_sleep=None, timeout=None, repull=None):
    """Drive the question hook; returns (its output, what the outbound saw)."""
    get = get or config(**({qr.KEY_TIMEOUT: timeout} if timeout else {}))
    clock = Clock()
    seen = {}

    def run(cmd, payload):
        seen["envelope"] = json.loads(payload)
        return 0

    def sleep(s):
        clock.sleep(s)
        if on_sleep:
            on_sleep(seen, clock)

    out = qr.relay(ask_input(), get=get, run=run, post=lambda url, content: None,
                   project_name=lambda cwd: "proj", clock=clock, wall=lambda: 1000.0 + clock.t,
                   sleep=sleep, base=tmp_path, repull=repull)
    return out, seen


def answer_the(seen, key, text):
    q = next(q for q in seen["envelope"]["questions"] if q["key"] == key)
    d = Path(q["valasz_tar"])
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{q['id']}__{key}.json").write_text(json.dumps({"valasz": text}), encoding="utf-8")


def ask_ended(tmp_path, seen):
    """The ended record of the call the question hook handed over, or None."""
    cid = seen["envelope"]["questions"][0]["id"]
    path = tmp_path / "ended" / f"{cid}.json"
    return json.loads(path.read_text()) if path.exists() else None


# --------------------------------------------------------------------------- the record itself

def test_record_ended_writes_id_and_time_only(tmp_path):
    qr.record_ended("relay-abcd1234-0000beef", tmp_path, wall=lambda: 1234.5)
    [name] = sorted(p.name for p in (tmp_path / "ended").glob("*.json"))
    assert name == "relay-abcd1234-0000beef.json"
    assert json.loads((tmp_path / "ended" / name).read_text()) == {"id": "relay-abcd1234-0000beef",
                                                                  "ended": 1234.5}


def _age_prune_marker(tmp_path, hours=2.0):
    """Make the hourly prune pass due again (N1: a marker file's mtime decides)."""
    marker = tmp_path / "ended" / qr._PRUNE_MARKER
    at = time.time() - hours * 3600
    os.utime(marker, (at, at))


def test_record_ended_prunes_records_older_than_a_day(tmp_path):
    qr.record_ended("relay-old0000-0000000a", tmp_path, wall=lambda: 1000.0)
    _age_prune_marker(tmp_path)
    qr.record_ended("relay-new0000-0000000b", tmp_path, wall=lambda: 1_000_000_000.0)
    assert sorted(p.name for p in (tmp_path / "ended").glob("*.json")) == ["relay-new0000-0000000b.json"]


def test_record_ended_prunes_at_most_once_an_hour(tmp_path):
    """N1: the hook's exit path must not glob and parse every ended file on every call —
    the prune pass runs only when the marker is an hour old."""
    qr.record_ended("relay-old0000-0000000a", tmp_path, wall=lambda: 1000.0)
    qr.record_ended("relay-new0000-0000000b", tmp_path, wall=lambda: 1_000_000_000.0)
    assert (tmp_path / "ended" / "relay-old0000-0000000a.json").exists(), "the prune is not due"
    _age_prune_marker(tmp_path)
    qr.record_ended("relay-new0000-0000000c", tmp_path, wall=lambda: 1_000_000_100.0)
    assert not (tmp_path / "ended" / "relay-old0000-0000000a.json").exists()


def test_an_unreadable_ended_record_is_pruned_by_its_mtime(tmp_path):
    """N1: a file that carries no readable time is pruned by the file's own mtime, so it
    cannot outlive the retention window forever."""
    (tmp_path / "ended").mkdir(parents=True)
    bad = tmp_path / "ended" / "relay-bad00000-0000000e.json"
    bad.write_text("{not json")
    at = time.time() - 25 * 3600
    os.utime(bad, (at, at))
    qr.record_ended("relay-fresh000-0000000f", tmp_path, wall=lambda: 1_000_000_000.0)
    assert not bad.exists()


def test_record_ended_never_raises_into_the_hook(tmp_path):
    (tmp_path / "ended").write_text("a file where the folder belongs")   # mkdir will fail
    assert qr.record_ended("relay-x0000000-0000000c", tmp_path, wall=lambda: 1.0) is None


# --------------------------------------------------------------------------- the question hook

def test_the_question_hook_records_the_call_it_answered_on_the_channel(tmp_path):
    def on_sleep(seen, clock):
        if clock.t >= qr.POLL_S:
            answer_the(seen, "Q1", "No")
    out, seen = run_ask(tmp_path, on_sleep=on_sleep)
    assert out is not None
    rec = ask_ended(tmp_path, seen)
    assert rec and rec["id"].startswith("relay-1bf7b969-") and rec["ended"] >= 1000.0
    assert SECRET not in json.dumps(rec) and "No" not in json.dumps(rec)


def test_the_question_hook_records_the_call_released_by_the_switch(tmp_path):
    get = config()

    def on_sleep(seen, clock):
        get.store[qr.KEY_ENABLED] = "false"
    out, seen = run_ask(tmp_path, get=get, on_sleep=on_sleep)
    assert out is None and ask_ended(tmp_path, seen) is not None


def test_the_question_hook_records_the_call_released_from_the_fleet(tmp_path):
    def on_sleep(seen, clock):
        qr.request_release(SESSION, tmp_path)
    out, seen = run_ask(tmp_path, on_sleep=on_sleep)
    assert out is None and ask_ended(tmp_path, seen) is not None


def test_the_question_hook_records_a_timed_out_call(tmp_path):
    out, seen = run_ask(tmp_path, timeout="30")
    assert out is None and ask_ended(tmp_path, seen) is not None


def test_the_question_hook_never_ends_a_successors_call(tmp_path):
    """W1: hook A waits, another carrier replaces the record with call B, A's wait ends —
    B's waiting record must still be there, and ended/ must hold A's id and not B's."""
    def on_sleep(seen, clock):
        if "replaced" not in seen:
            seen["replaced"] = True
            # the successor's hand-over: it clears A's record (which ends A) and writes B
            qr._clear_waiting(SESSION, tmp_path)
            qr._write_json(qr.waiting_path(SESSION, tmp_path),
                           {"session_id": SESSION, "id": "relay-1bf7b969-other0", "questions": 1,
                            "started": 0})
    out, seen = run_ask(tmp_path, timeout="30", on_sleep=on_sleep)
    assert out is None
    assert ask_ended(tmp_path, seen) is not None, "A's own end is recorded (by the replacement)"
    current = json.loads(qr.waiting_path(SESSION, tmp_path).read_text())
    assert current["id"] == "relay-1bf7b969-other0", "the successor's record is left in place"
    assert not (tmp_path / "ended" / "relay-1bf7b969-other0.json").exists(), "B is never ended"


def test_a_call_handed_over_again_drops_its_old_ended_record(tmp_path):
    """C1: the hook's earlier incarnation timed out and the call was recorded as ended;
    the same id handed over again must drop that record before its waiting record is
    written — a stale one would close the NEW post without the grace."""
    cid = qr.call_id(SESSION, "toolu_01ABC")
    qr.record_ended(cid, tmp_path, wall=lambda: 100.0)
    checked = {}

    def on_sleep(seen, clock):
        if "done" not in checked:
            checked["done"] = True
            assert not (tmp_path / "ended" / f"{cid}.json").exists(), \
                "the stale ended record is dropped before the wait begins"
            assert json.loads(qr.waiting_path(SESSION, tmp_path).read_text())["id"] == cid
        if clock.t >= 2 * qr.POLL_S:
            answer_the(seen, "Q1", "No")
    out, seen = run_ask(tmp_path, on_sleep=on_sleep)
    assert out is not None
    assert ask_ended(tmp_path, seen) is not None, "the wait then ended normally, and is recorded"


# --------------------------------------------------------------------------- the permission hook

class PermWorld:
    """The outbound, the clock and the terminal, all under the test's control."""

    def __init__(self, base: Path):
        self.base = base
        self.envelopes, self.t, self.polls = [], 0.0, 0
        self.entries = [{"type": "assistant", "message": {"content": [
            {"type": "tool_use", "id": "pending", "name": "Bash", "input": CMD}]}}]
        self.answer, self.answer_after, self.terminal_after = None, 0, None

    def run(self, cmd, payload):
        self.envelopes.append(json.loads(payload))
        return 0

    def clock(self):
        return self.t

    def sleep(self, s):
        self.t += s
        self.polls += 1
        if self.answer is not None and self.polls == self.answer_after:
            q = self.envelopes[-1]["questions"][0]
            (Path(q["valasz_tar"]) / f"{q['id']}__Q1.json").write_text(json.dumps({"valasz": self.answer}))
        if self.terminal_after is not None and self.polls == self.terminal_after:
            self.entries.append({"type": "user", "message": {"content": [
                {"type": "tool_result", "tool_use_id": "pending", "is_error": False}]}})

    def read(self, _path):
        return list(self.entries)

    def decide(self, get=None):
        return qr.permission({"session_id": PSESSION, "prompt_id": "36bda264", "cwd": "/x",
                              "transcript_path": "/t.jsonl", "tool_name": "Bash", "tool_input": CMD},
                             get=get or config(), run=self.run, project_name=lambda c: "proj",
                             clock=self.clock, wall=lambda: 1000.0, sleep=self.sleep,
                             read_entries=self.read, base=self.base)


def perm_ended(tmp_path, w):
    cid = w.envelopes[-1]["questions"][0]["id"]
    path = tmp_path / "ended" / f"{cid}.json"
    return json.loads(path.read_text()) if path.exists() else None


def test_the_permission_hook_records_the_call_it_answered(tmp_path):
    w = PermWorld(tmp_path)
    w.answer, w.answer_after = "Allow", 1
    assert w.decide() is not None
    rec = perm_ended(tmp_path, w)
    assert rec and rec["id"].startswith("relay-47f1763f-") and rec["ended"] >= 1000.0
    assert "psql" not in json.dumps(rec)


def test_the_permission_hook_records_a_call_answered_in_the_terminal(tmp_path):
    w = PermWorld(tmp_path)
    w.terminal_after = 2
    assert w.decide() is None
    assert perm_ended(tmp_path, w) is not None


def test_the_permission_hook_records_a_timed_out_call(tmp_path):
    w = PermWorld(tmp_path)
    assert w.decide(get=config(**{qr.KEY_TIMEOUT: "9"})) is None
    assert perm_ended(tmp_path, w) is not None


def test_the_permission_hook_records_a_call_released_from_the_fleet(tmp_path):
    w = PermWorld(tmp_path)
    orig = w.sleep

    def sleep(s):
        qr.request_release(PSESSION, tmp_path)
        orig(s)
    w.sleep = sleep
    assert w.decide() is None
    assert perm_ended(tmp_path, w) is not None


def test_the_permission_hook_records_a_call_released_by_the_switch(tmp_path):
    get = config()
    w = PermWorld(tmp_path)
    orig = w.sleep

    def sleep(s):
        get.store[qr.KEY_ENABLED] = "false"
        orig(s)
    w.sleep = sleep
    assert w.decide(get=get) is None
    assert perm_ended(tmp_path, w) is not None


def test_the_permission_hook_records_a_call_replaced_by_another_carrier(tmp_path):
    w = PermWorld(tmp_path)
    orig = w.sleep

    def sleep(s):
        # another carrier takes the session over: its hand-over clears the old record first
        qr._clear_waiting(PSESSION, tmp_path)
        qr._write_json(qr.waiting_path(PSESSION, tmp_path),
                       {"session_id": PSESSION, "id": "relay-47f1763f-replaced", "questions": 1, "started": 0})
        orig(s)
    w.sleep = sleep
    assert w.decide() is None
    cid = w.envelopes[-1]["questions"][0]["id"]
    assert (tmp_path / "ended" / f"{cid}.json").exists()
    # W1: the successor's call is never recorded as ended, and its waiting record is left
    assert json.loads(qr.waiting_path(PSESSION, tmp_path).read_text())["id"] == "relay-47f1763f-replaced"
    assert not (tmp_path / "ended" / "relay-47f1763f-replaced.json").exists()


def test_a_permission_rehanded_call_drops_its_stale_ended_record(tmp_path):
    """C1 (the permission carrier): a stale ended record under the reused id is dropped
    before the waiting record is written."""
    cid = qr.call_id(PSESSION, "permission:36bda264:1000.0")
    qr.record_ended(cid, tmp_path, wall=lambda: 100.0)
    w = PermWorld(tmp_path)
    seen = {}
    orig = w.sleep

    def sleep(s):
        if "checked" not in seen:
            seen["checked"] = True
            assert not (tmp_path / "ended" / f"{cid}.json").exists(), "dropped before the wait begins"
            assert json.loads(qr.waiting_path(PSESSION, tmp_path).read_text())["id"] == cid
        orig(s)
    w.sleep = sleep
    w.answer, w.answer_after = "Allow", 2
    assert w.decide() is not None
    assert perm_ended(tmp_path, w) is not None, "the wait then ended normally, and is recorded"


# ------------------------------------------------------- the orphan removal writes no ended record

def test_an_orphaned_waiting_record_writes_no_ended_record(tmp_path):
    """W2: `list_waiting` dropping a record whose hook looks dead is a JUDGEMENT, not
    knowledge that the wait ended — it must not leave an ended record behind, which
    would make the bridge close and delete a live post without the grace."""
    (tmp_path / "waiting").mkdir(parents=True)
    qr._write_json(qr.waiting_path(SESSION, tmp_path),
                   {"session_id": SESSION, "id": "relay-1bf7b969-orphan0", "pid": 99_999_999,
                    "questions": 1, "started": 0})
    assert qr.list_waiting(tmp_path) == []
    assert not qr.waiting_path(SESSION, tmp_path).exists()
    assert not any((tmp_path / "ended").glob("*.json")), "no ended record was written"


# ------------------------------------------------------- the backfill's hand-over drops the record too

def test_the_backfill_hand_over_drops_a_stale_ended_record(tmp_path):
    """C1 (the pull-in): the backfill reuses the hook's own call id; the ended record the
    hook's timeout left under it is dropped before the waiting record is written."""
    from set_orch.fleet import relay_backfill as rb
    cid = qr.call_id(SESSION, "toolu_01ABC")
    qr.record_ended(cid, tmp_path, wall=lambda: 100.0)
    q = rb.OpenQuestion(session_id=SESSION, cwd="/somewhere/project", project="proj",
                        transcript="/t.jsonl", tool_use_id="toolu_01ABC",
                        tool_input={"questions": [{"question": SECRET, "header": "Drop table",
                                                   "options": [{"label": "Yes"}]}]})
    w = rb.World(get=config(), run=lambda cmd, payload: 0, wall=lambda: 1000.0, base=tmp_path)
    record = rb.hand_over(q, w)
    assert record and record["id"] == cid
    assert not (tmp_path / "ended" / f"{cid}.json").exists(), "the stale ended record is gone"
    assert json.loads(qr.waiting_path(SESSION, tmp_path).read_text())["id"] == cid
    assert SECRET not in json.dumps(record), "no question text reaches the record"


# --------------------------------------------------- round-2 review fixes

def test_a_timed_out_call_handed_to_a_carrier_writes_no_ended_record(tmp_path):
    """CRITICAL-1 (1): the hook's time ran out and the call is parked to be pulled in
    again (`repull`) — the wait goes on through another carrier, so clearing the waiting
    record must leave NO ended record; the answered/released/terminal paths still write
    one (the tests above)."""
    out, seen = run_ask(tmp_path, timeout="30", repull=lambda sid: None)
    assert out is None
    assert ask_ended(tmp_path, seen) is None, "a wait that goes on is not an end"
    assert not qr.waiting_path(SESSION, tmp_path).exists(), "the waiting record is still cleared"


def _watch_the_window(monkeypatch, cid, tmp_path):
    """WARNING-1's window is BETWEEN the waiting record's removal and its rewrite: no
    ended record for the id may exist on disk while the call has neither record. The
    hand-over writers drop a stale ended record right after the clear, so the window is
    observed at that moment — `forget_ended`'s entry."""
    watched, real = {}, qr.forget_ended

    def watch(call_id, base=None):
        if str(call_id) == cid:
            watched["in_window"] = qr.ended_path(cid, tmp_path).exists()
        return real(call_id, base)

    monkeypatch.setattr(qr, "forget_ended", watch)
    return watched


def test_a_rehanded_call_is_not_recorded_as_ended_on_the_way(tmp_path, monkeypatch):
    """WARNING-1 (the question hook's writer): a waiting record for the SAME id sits on
    disk; the hand-over clears it before writing its own — no ended record may appear
    in the window between the clear and the rewrite."""
    cid = qr.call_id(SESSION, "toolu_01ABC")
    qr._write_json(qr.waiting_path(SESSION, tmp_path),
                   {"session_id": SESSION, "id": cid, "questions": 1, "started": 0})
    watched = _watch_the_window(monkeypatch, cid, tmp_path)

    def on_sleep(seen, clock):
        answer_the(seen, "Q1", "No")

    out, _ = run_ask(tmp_path, on_sleep=on_sleep)
    assert out is not None
    assert watched.get("in_window") is False, "no ended record while the call has neither record"


def test_a_rehanded_permission_call_is_not_recorded_as_ended_on_the_way(tmp_path, monkeypatch):
    """WARNING-1 (the permission hook's writer): the same id-handed-over-again window."""
    cid = qr.call_id(PSESSION, "permission:36bda264:1000.0")
    qr._write_json(qr.waiting_path(PSESSION, tmp_path),
                   {"session_id": PSESSION, "id": cid, "questions": 1, "started": 0})
    w = PermWorld(tmp_path)
    watched = _watch_the_window(monkeypatch, cid, tmp_path)
    w.answer, w.answer_after = "Allow", 2
    assert w.decide() is not None
    assert watched.get("in_window") is False


def test_the_backfill_hand_over_does_not_end_the_same_id_on_the_way(tmp_path, monkeypatch):
    """WARNING-1 (the pull-in's writer): a waiting record for the same id is on disk; the
    hand-over must not record that id as ended while it rewrites the record."""
    from set_orch.fleet import relay_backfill as rb
    cid = qr.call_id(SESSION, "toolu_01ABC")
    qr._write_json(qr.waiting_path(SESSION, tmp_path),
                   {"session_id": SESSION, "id": cid, "questions": 1, "started": 0})
    watched = _watch_the_window(monkeypatch, cid, tmp_path)
    q = rb.OpenQuestion(session_id=SESSION, cwd="/somewhere/project", project="proj",
                        transcript="/t.jsonl", tool_use_id="toolu_01ABC",
                        tool_input={"questions": [{"question": SECRET, "header": "Drop table",
                                                   "options": [{"label": "Yes"}]}]})
    w = rb.World(get=config(), run=lambda cmd, payload: 0, wall=lambda: 1000.0, base=tmp_path)
    assert rb.hand_over(q, w)["id"] == cid
    assert watched.get("in_window") is False


def test_a_successor_hook_with_the_same_id_and_another_pid_is_not_cleared(tmp_path):
    """WARNING-2: ownership is id AND pid once the record carries one — the old hook's
    exit neither clears the successor's record nor ends its call."""
    qr._write_json(qr.waiting_path(SESSION, tmp_path),
                   {"session_id": SESSION, "id": "relay-1bf7b969-same000", "pid": 99_999_999,
                    "questions": 1, "started": 0})
    claim = {"session_id": SESSION, "id": "relay-1bf7b969-same000", "pid": 1}
    assert qr.record_is_own(claim, tmp_path) is False
    qr.clear_own(claim, tmp_path)
    assert qr.waiting_path(SESSION, tmp_path).exists(), "the successor's record stays"
    assert not any((tmp_path / "ended").glob("*.json")), "no ended record was written"
    # a record without a pid keeps the id-only rule
    qr._write_json(qr.waiting_path("nopid-1", tmp_path),
                   {"session_id": "nopid-1", "id": "relay-nopid1-00000001", "questions": 1,
                    "started": 0})
    assert qr.record_is_own({"session_id": "nopid-1", "id": "relay-nopid1-00000001"}, tmp_path) is True
