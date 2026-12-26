"""set-watchdog — tick, store, probes, triage, dispatch (change `fleet-watchdog`).

Probes are driven with the measured shapes: transcript records with `origin.kind`, the
fleet payload's agent records, the relay's waiting records, `set-doctor/1` records. No
real text is used anywhere — the probes must not need any.
"""

from __future__ import annotations

import json
import os
import subprocess
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

from set_orch.fleet_watchdog import dispatch as wd_dispatch
from set_orch.fleet_watchdog import probes as P
from set_orch.fleet_watchdog import tick as wd_tick
from set_orch.fleet_watchdog import triage as wd_triage
from set_orch.fleet_watchdog import view
from set_orch.fleet_watchdog.probe import PROBE_ERROR, Context, Finding, Probe, fingerprint
from set_orch.fleet_watchdog.store import OPEN, RESOLVED, Store

NOW = 1_800_000_000.0


def cfg(**over):
    store = {"watchdog.enabled": "true"}
    store.update({k.replace("__", "."): v for k, v in over.items()})
    return lambda key, project=None, default=None: store.get(key, default)


@pytest.fixture
def base(tmp_path, monkeypatch):
    monkeypatch.setenv("SET_WATCHDOG_DIR", str(tmp_path / "wd"))
    return tmp_path / "wd"


@pytest.fixture(autouse=True)
def _projects(monkeypatch):
    """Dispatch resolves owners against the registry: never this machine's."""
    monkeypatch.setattr(wd_dispatch, "_projects", lambda: {"set-core", "set-agent-comm", "proj"})


def probe_of(name, *findings, interval=60):
    return Probe(name, interval, lambda ctx: list(findings))


def f(probe="p", subject="s1", severity="warn", **ev):
    return Finding(probe, severity, subject, f"{probe} on {subject}", ev)


def no_triage(*a, **k):
    return 0


def no_dispatch(*a, **k):
    return 0


def run(base, probes, now=NOW, get=None, **kw):
    return wd_tick.tick(base=base, get=get or cfg(), now=now, probes=probes, force=True,
                        triage=kw.get("triage", no_triage), dispatch=kw.get("dispatch", no_dispatch))


# ---- the finding contract -----------------------------------------------------------

def test_fingerprint_is_probe_and_subject_only():
    a = Finding("p", "warn", "s", "one", {"n": 1})
    b = Finding("p", "fail", "s", "two", {"n": 2})
    assert a.fp == b.fp == fingerprint("p", "s")
    assert Finding("p", "warn", "t", "x").fp != a.fp


@pytest.mark.parametrize("evidence", [{"text": "a\nb"}, {"text": "x" * 500}, {"obj": {"a": 1}}])
def test_evidence_must_be_shape_only(evidence):
    with pytest.raises(ValueError):
        Finding("p", "warn", "s", "x", evidence)


# ---- tick, store, lock --------------------------------------------------------------

def test_same_anomaly_on_two_ticks_is_one_finding(base):
    """AC-3."""
    probes = {"p": probe_of("p", f())}
    run(base, probes, now=NOW)
    run(base, probes, now=NOW + 300)
    recs = list(Store(base).load().findings.values())
    assert len(recs) == 1
    assert recs[0]["first_seen"] == NOW and recs[0]["last_seen"] == NOW + 300


def test_anomaly_stops_resolves_and_open_count_drops(base):
    """AC-4."""
    run(base, {"p": probe_of("p", f())}, now=NOW)
    assert view.summary(base, get=cfg(), now=NOW)["counts"]["open"] == 1
    run(base, {"p": probe_of("p")}, now=NOW + 300)
    rec = next(iter(Store(base).load().findings.values()))
    assert rec["state"] == RESOLVED and rec["resolved_at"] == NOW + 300
    assert view.summary(base, get=cfg(), now=NOW + 300)["counts"]["open"] == 0


def test_a_probe_that_did_not_run_resolves_nothing(base):
    run(base, {"p": probe_of("p", f())}, now=NOW)
    run(base, {"q": probe_of("q")}, now=NOW + 300)
    assert next(iter(Store(base).load().findings.values()))["state"] == OPEN


def test_a_probe_raising_is_a_finding_and_the_others_run(base):
    """AC-2."""
    def boom(ctx):
        raise RuntimeError("x")
    line = run(base, {"bad": Probe("bad", 60, boom), "good": probe_of("good", f("good"))})
    recs = {r["probe"]: r for r in Store(base).load().findings.values()}
    assert PROBE_ERROR in recs and recs[PROBE_ERROR]["subject"] == "bad"
    assert "good" in recs and line["ran"] == ["bad", "good"]
    # its error resolves once the probe runs cleanly again
    run(base, {"bad": probe_of("bad")}, now=NOW + 300)
    recs = {r["probe"]: r for r in Store(base).load().findings.values()}
    assert recs[PROBE_ERROR]["state"] == RESOLVED


def test_overlapping_tick_exits_and_changes_nothing(base):
    """AC-1."""
    started, release = threading.Event(), threading.Event()

    def slow(ctx):
        started.set()
        release.wait(5)
        return []
    th = threading.Thread(target=run, args=(base, {"slow": Probe("slow", 60, slow)}))
    th.start()
    assert started.wait(5)
    out = run(base, {"p": probe_of("p", f())})
    release.set()
    th.join(5)
    assert out == {"skipped": "locked", "holder": str(os.getpid())}
    assert not any(r["probe"] == "p" for r in Store(base).load().findings.values())


def test_tick_log_carries_counts_never_evidence(base):
    run(base, {"p": probe_of("p", f(secretish="evidence-value"))})
    text = (base / "ticks.jsonl").read_text()
    assert "evidence-value" not in text and json.loads(text)["new"] == 1
    assert oct(os.stat(base / "findings.json").st_mode)[-3:] == "600"


def test_kill_switch(base):
    assert wd_tick.tick(base=base, get=cfg(watchdog__enabled="false"), probes={}) == {"skipped": "disabled"}
    assert not (base / "ticks.jsonl").exists()


def test_due_respects_interval(base):
    calls = []
    p = Probe("p", 600, lambda ctx: calls.append(ctx.now) or [])
    for t in (NOW, NOW + 300, NOW + 600):
        wd_tick.tick(base=base, get=cfg(), now=t, probes={"p": p}, triage=no_triage, dispatch=no_dispatch)
    assert calls == [NOW, NOW + 600]


def test_muted_recurrence_is_stored_but_not_counted(base):
    """AC-13."""
    run(base, {"p": probe_of("p", f())}, now=NOW)
    fp = fingerprint("p", "s1")
    assert view.mute(fp, 2, base, now=NOW)
    run(base, {"p": probe_of("p", f())}, now=NOW + 300)
    s = view.summary(base, get=cfg(), now=NOW + 300)
    assert s["counts"]["open"] == 0 and s["counts"]["muted"] == 1 and s["muted"][0]["fp"] == fp
    assert s["muted"][0]["muted"] is True


# ---- badge --------------------------------------------------------------------------

def test_badge_stale_is_not_zero(base):
    """AC-12: 40 min old at a 5-min interval."""
    run(base, {"p": probe_of("p")}, now=NOW)
    s = view.summary(base, get=cfg(), now=NOW + 40 * 60)
    assert s["badge"] == "stale" and s["last_tick_at"] == NOW
    assert view.summary(base, get=cfg(), now=NOW + 60)["badge"] == "ok"


def test_badge_never_ticked_is_stale(base):
    assert view.summary(base, get=cfg(), now=NOW)["badge"] == "stale"


def test_badge_red_on_any_fail(base):
    run(base, {"p": probe_of("p", f(), f(subject="s2", severity="fail"))})
    assert view.summary(base, get=cfg(), now=NOW + 1)["badge"] == "red"
    run(base, {"p": probe_of("p", f())}, now=NOW + 2)
    assert view.summary(base, get=cfg(), now=NOW + 3)["badge"] == "count"


# ---- wake-storm ---------------------------------------------------------------------

def iso(t):
    return datetime.fromtimestamp(t, tz=timezone.utc).isoformat().replace("+00:00", "Z")


def rec_human(t):
    return {"type": "user", "timestamp": iso(t), "origin": {"kind": "human"}, "message": {"content": "x"}}


def rec_bus_task(t):
    return {"type": "user", "timestamp": iso(t), "origin": {"kind": "task-notification", "producer": "session-task"},
            "message": {"content": '<task-notification> <summary>Background command "agent-comm inbox" completed'}}


def rec_own_task(t):
    return {"type": "user", "timestamp": iso(t), "origin": {"kind": "task-notification"},
            "message": {"content": '<task-notification> <summary>Background command "Run tests" completed'}}


def rec_bus_stop(t):
    return {"type": "user", "timestamp": iso(t), "isMeta": True,
            "message": {"content": [{"type": "text", "text": "Stop hook feedback: [set-agent-comm] mail"}]}}


def rec_tool(t):
    return {"type": "user", "timestamp": iso(t), "toolUseResult": {}, "message": {"content": [{"type": "tool_result"}]}}


def test_classify_turn_starts_by_measured_markers():
    assert P.classify_turn_start(rec_human(NOW)) == "human"
    assert P.classify_turn_start(rec_bus_task(NOW)) == "bus"
    assert P.classify_turn_start(rec_own_task(NOW)) == "own-task"
    assert P.classify_turn_start(rec_bus_stop(NOW)) == "bus"
    assert P.classify_turn_start(rec_tool(NOW)) is None
    skill = {"type": "user", "isMeta": True, "message": {"content": [{"type": "text", "text": "Base directory for this skill"}]}}
    assert P.classify_turn_start(skill) is None
    other_stop = {"type": "user", "isMeta": True, "message": {"content": "Stop hook feedback:\nThe user is away"}}
    assert P.classify_turn_start(other_stop) == "hook"
    clear = {"type": "user", "rowSource": "local", "message": {"content": "<command-name>/clear</command-name>"}}
    assert P.classify_turn_start(clear) == "command"


def test_wakes_after_a_human_prompt_only_count():
    recs = [rec_bus_task(NOW - 3000), rec_human(NOW - 2500), rec_bus_task(NOW - 2000),
            rec_bus_stop(NOW - 1000), rec_own_task(NOW - 900), rec_tool(NOW - 800)]
    c = P.count_wakes(recs, NOW, 7200)
    assert c["bus"] == 2 and c["own-task"] == 1 and c["human"] == 1


def _payload(tmp_path, records, **agent):
    cwd = str(tmp_path / "proj")
    tp = P.transcript_path(cwd, "sess-1", home=str(tmp_path))
    tp.parent.mkdir(parents=True, exist_ok=True)
    tp.write_text("".join(json.dumps(r) + "\n" for r in records))
    a = {"kind": "interactive", "session_id": "sess-1", "cwd": cwd, "project_root": cwd, "project": "proj",
         "seat": "proj#sess", "context": {"tokens": 1000}}
    a.update(agent)
    return {"projects": [{"name": "proj", "agents": [a]}], "owner_reachable": True, "bus_reachable": True}


def ctx_with(payload, engagements=None, now=NOW, get=None):
    c = Context(now=now, get=get or cfg())
    c.cache["fleet"] = (True, payload)
    c.cache["engagements"] = (True, engagements or {"engagements": []})
    return c


def test_wake_storm_reports_an_idle_session(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    recs = [rec_human(NOW - 7000)] + [rec_bus_task(NOW - 600 * i) for i in range(1, 4)]
    out = P.probe_wake_storm(ctx_with(_payload(tmp_path, recs, last_human_input_seconds=7000)))
    assert len(out) == 1 and out[0].subject == "session:sess-1" and out[0].evidence["bus_wakes"] == 3


def test_wake_storm_quiet_while_a_person_is_working_with_the_session(tmp_path, monkeypatch):
    """Measured live 2026-11-24: 3 bus wakes 25 min after a typed prompt is a conversation."""
    monkeypatch.setenv("HOME", str(tmp_path))
    recs = [rec_human(NOW - 1600)] + [rec_bus_task(NOW - 400 * i) for i in range(1, 4)]
    assert P.probe_wake_storm(ctx_with(_payload(tmp_path, recs, last_human_input_seconds=1550))) == []


def test_wake_storm_quiet_when_the_session_has_an_open_request(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    recs = [rec_bus_task(NOW - 600 * i) for i in range(1, 5)]
    eng = {"engagements": [{"asker": "proj#sess", "state": "open"}]}
    assert P.probe_wake_storm(ctx_with(_payload(tmp_path, recs), eng)) == []


def test_wake_storm_warns_when_no_marker_is_recognised(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    recs = [{"type": "user", "timestamp": iso(NOW - 60 * i), "message": {"content": "x"}} for i in range(1, 4)]
    out = P.probe_wake_storm(ctx_with(_payload(tmp_path, recs)))
    assert [x.subject for x in out] == ["classifier"]
    # one unknown start in a fresh session is not a claim about the classifier
    assert P.probe_wake_storm(ctx_with(_payload(tmp_path, recs[:1]))) == []


def test_payload_probes_never_go_silent_when_the_payload_is_gone():
    """AC-6 (half): every payload-reading probe says it could not measure."""
    c = Context(now=NOW, get=cfg())
    c.cache["fleet"] = (False, "URLError")
    for probe in (P.probe_wake_storm, P.probe_auto_clear_miss):
        out = probe(c)
        assert len(out) == 1 and out[0].severity == "warn" and out[0].subject == "source:fleet payload"


def test_service_health_fails_set_web_when_payload_is_gone(monkeypatch):
    """AC-6 (other half)."""
    c = Context(now=NOW, get=cfg())
    c.cache["fleet"] = (False, "URLError")
    monkeypatch.setattr(P, "_systemctl", lambda *a: subprocess.CompletedProcess(a, 0, "", ""))
    monkeypatch.setattr(P, "_registry", lambda get: {})
    out = P.probe_service_health(c)
    assert [(x.subject, x.severity) for x in out] == [("unit:set-web", "fail")]


def test_unit_owner_from_the_execstart_path(tmp_path):
    units = tmp_path / ".config" / "systemd" / "user"
    units.mkdir(parents=True)
    (tmp_path / "code" / "proj" / "scripts").mkdir(parents=True)
    (units / "x.service").write_text("[Service]\nExecStart=/usr/bin/python3 %h/code/proj/scripts/run.py\n")
    reg = {"proj": {"path": str(tmp_path / "code" / "proj")}, "other": {"path": str(tmp_path / "code" / "o")}}
    assert P.unit_owner("x.service", reg, home=str(tmp_path)) == "proj"
    assert P.unit_owner("missing.service", reg, home=str(tmp_path)) is None


def test_service_health_reports_failed_units(monkeypatch):
    c = ctx_with({"projects": [], "owner_reachable": False, "bus_reachable": True})
    monkeypatch.setattr(P, "_systemctl", lambda *a: subprocess.CompletedProcess(
        a, 0, "mail-sync.service loaded failed failed Mail\n", ""))
    monkeypatch.setattr(P, "_registry", lambda get: {})
    subjects = {x.subject for x in P.probe_service_health(c)}
    assert subjects == {"unit:set-agent-owner", "unit:mail-sync.service"}


def test_a_failed_unit_carries_its_result_and_exit_status(monkeypatch):
    """AC-18 (B-221): the triage can name the cause only if the evidence carries it."""
    c = ctx_with({"projects": [], "owner_reachable": True, "bus_reachable": True})

    def systemctl(*a):
        out = "Result=timeout\nExecMainStatus=15\n" if a[0] == "show" else "mail-sync.service loaded failed failed Mail\n"
        return subprocess.CompletedProcess(a, 0, out, "")
    monkeypatch.setattr(P, "_systemctl", systemctl)
    monkeypatch.setattr(P, "_registry", lambda get: {})
    [unit] = [x for x in P.probe_service_health(c) if x.subject == "unit:mail-sync.service"]
    assert unit.evidence["result"] == "timeout" and unit.evidence["exit_status"] == 15


# ---- auto-clear-miss ----------------------------------------------------------------

def test_auto_clear_miss_after_the_grace(tmp_path, monkeypatch):
    """AC-5: above the threshold for 20 min, no clear (same session id)."""
    payload = _payload(tmp_path, [], context={"tokens": 460_000})
    monkeypatch.setattr(P, "threshold_for", lambda tree, home, reg: (400_000, "package"))
    monkeypatch.setattr(P, "_registry", lambda get: {})
    states = {}
    first = P.probe_auto_clear_miss(Context(now=NOW, get=cfg(), cache={"fleet": (True, payload)}, states=states))
    assert first == []
    later = P.probe_auto_clear_miss(Context(now=NOW + 20 * 60, get=cfg(), cache={"fleet": (True, payload)},
                                            states=states))
    assert len(later) == 1 and later[0].severity == "fail"
    assert later[0].evidence["tokens"] == 460_000 and later[0].evidence["threshold"] == 400_000
    assert later[0].evidence["minutes_above"] == 20


def test_auto_clear_miss_forgets_a_cleared_session(tmp_path, monkeypatch):
    monkeypatch.setattr(P, "threshold_for", lambda tree, home, reg: (400_000, "package"))
    monkeypatch.setattr(P, "_registry", lambda get: {})
    states = {}
    hot = _payload(tmp_path, [], context={"tokens": 460_000})
    P.probe_auto_clear_miss(Context(now=NOW, get=cfg(), cache={"fleet": (True, hot)}, states=states))
    cleared = _payload(tmp_path, [], session_id="sess-2", context={"tokens": 20_000})
    P.probe_auto_clear_miss(Context(now=NOW + 60, get=cfg(), cache={"fleet": (True, cleared)}, states=states))
    assert states["auto-clear-miss"]["crossed"] == {}


def test_auto_clear_threshold_from_the_unit_flag(tmp_path, monkeypatch):
    from set_doctor import auto_clear as ac
    monkeypatch.setattr(ac, "watcher_units", lambda home, tree: [("x.service", "/bin/bash w.sh --threshold 300000")])
    assert P.threshold_for("/t", "/h", {}) == (300000, "unit")
    monkeypatch.setattr(ac, "watcher_units", lambda home, tree: [])
    assert P.threshold_for("/t", "/h", {}) == (None, "no-unit")


# ---- relay-hold ---------------------------------------------------------------------

def test_relay_hold_ignores_continuations(monkeypatch):
    from set_orch.fleet import question_relay as qr
    monkeypatch.setattr(qr, "list_waiting", lambda: [
        {"session_id": "a", "started": NOW - 3600, "kind": None, "questions": 1},
        {"session_id": "b", "started": NOW - 3600, "kind": "continuation"},
        {"session_id": "c", "started": NOW - 60, "kind": None}])
    out = P.probe_relay_hold(Context(now=NOW, get=cfg()))
    # No cwd: the terminal input cannot be measured, so the hold is still shown (B-222).
    assert [x.subject for x in out] == ["session:a"] and out[0].evidence["minutes"] == 60
    assert out[0].evidence["typed_in_terminal"] is None


def _iso(t):
    return datetime.fromtimestamp(t, tz=timezone.utc).isoformat().replace("+00:00", "Z")


def _held(tmp_path, monkeypatch, queued):
    """One ask held 40 min in /w/proj, whose transcript carries `queued` (offset s, content)."""
    from set_orch.fleet import question_relay as qr
    started = NOW - 40 * 60
    monkeypatch.setattr(qr, "list_waiting", lambda: [
        {"session_id": "s1", "started": started, "questions": 2, "cwd": "/w/proj"}])
    path = P.transcript_path("/w/proj", "s1", home=str(tmp_path))
    path.parent.mkdir(parents=True)
    rows = [{"type": "user", "timestamp": _iso(started - 5), "message": {"content": "earlier"}}]
    rows += [{"type": "queue-operation", "operation": "enqueue", "timestamp": _iso(started + off), "content": c}
             for off, c in queued]
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    return P.probe_relay_hold(Context(now=NOW, get=cfg()), home=str(tmp_path))


def test_relay_hold_with_nothing_typed_is_the_owner_not_a_defect(tmp_path, monkeypatch):
    """AC-16 (B-222): a harness notification queued, or a prompt typed BEFORE the hold, is not B-214."""
    assert _held(tmp_path, monkeypatch, [(60, "<task-notification>x</task-notification>"),
                                          (-30, "typed before the hold")]) == []


def test_relay_hold_with_a_prompt_typed_into_the_terminal_is_reported(tmp_path, monkeypatch):
    """AC-17 (B-214's symptom, measured on a real session)."""
    out = _held(tmp_path, monkeypatch, [(120, "/dd"), (300, "<task-notification>x</task-notification>")])
    assert [x.subject for x in out] == ["session:s1"]
    assert out[0].evidence["typed_in_terminal"] == 1 and out[0].evidence["minutes"] == 40
    assert "typed in its terminal" in out[0].summary


# ---- doctor-delta -------------------------------------------------------------------

def test_doctor_delta_baseline_then_new_fail():
    """AC-7: a module doctor starts returning a fail → one finding with module + project."""
    states = {}
    old = {"status": "fail", "module": "m", "project": "a", "section": "project", "name": "x"}
    new = {"status": "fail", "module": "m", "project": "b", "section": "project", "name": "x"}
    c = lambda: Context(now=NOW, get=cfg(), states=states)
    assert P.probe_doctor_delta(c(), fetch=lambda: [old]) == []
    out = P.probe_doctor_delta(c(), fetch=lambda: [old, new])
    assert len(out) == 1 and out[0].evidence["module"] == "m" and out[0].evidence["project"] == "b"
    # B-299: a per-project record is owned by the project whose tree its fix changes, not the module
    assert out[0].owner_hint == "b"


def test_doctor_delta_machine_record_keeps_the_module_hint():
    """B-299 control: a module record with no project still hints the module."""
    states = {}
    machine = {"status": "fail", "module": "m", "project": None, "section": "machine", "name": "y"}
    c = lambda: Context(now=NOW, get=cfg(), states=states)
    assert P.probe_doctor_delta(c(), fetch=lambda: []) == []
    out = P.probe_doctor_delta(c(), fetch=lambda: [machine])
    assert len(out) == 1 and out[0].owner_hint == "m"


def test_doctor_delta_unreadable_is_a_warn():
    def broken():
        raise ValueError("bad json")
    out = P.probe_doctor_delta(Context(now=NOW, get=cfg()), fetch=broken)
    assert out[0].severity == "warn"


# ---- triage -------------------------------------------------------------------------

def _store_with(base, *findings, now=NOW):
    s = Store(base).load()
    for x in findings:
        s.upsert(x, now)
    return s


def test_triage_prompt_holds_only_shape_fields(base):
    s = _store_with(base, f(n=3))
    seen = {}

    def runner(prompt):
        seen["p"] = prompt
        return json.dumps({"findings": [{"fp": fingerprint("p", "s1"), "verdict": "real", "owner": "set-core",
                                          "brief": "b"}]})
    assert wd_triage.triage_new(s, [fingerprint("p", "s1")], now=NOW, get=cfg(), runner=runner, registry={}) == 1
    block = seen["p"].split("FINDINGS:")[1]
    sent = json.loads(block)
    assert set(sent[0]) == set(wd_triage.PROMPT_FIELDS)
    assert s.findings[fingerprint("p", "s1")]["triage"]["verdict"] == "real"


def test_triage_budget_exhausted_stays_untriaged(base):
    """AC-8."""
    s = _store_with(base, f())
    for _ in range(2):
        s.bump(wd_triage.COUNTER, NOW)
    called = []
    n = wd_triage.triage_new(s, [fingerprint("p", "s1")], now=NOW, get=cfg(watchdog__triage_daily_calls=2),
                             runner=lambda p: called.append(p), registry={})
    assert n == 0 and called == [] and s.findings[fingerprint("p", "s1")]["triage"] is None


@pytest.mark.parametrize("answer", [None, "", "not json", '{"findings": [{"fp": "x", "verdict": "maybe"}]}'])
def test_triage_bad_answer_is_untriaged_never_noise(base, answer):
    s = _store_with(base, f())
    wd_triage.triage_new(s, [fingerprint("p", "s1")], now=NOW, get=cfg(), runner=lambda p: answer, registry={})
    assert s.findings[fingerprint("p", "s1")]["triage"] is None


def test_triage_known_is_recorded_and_not_dispatched(base):
    """AC-9."""
    fp = fingerprint("relay-hold", "session:a")
    s = _store_with(base, Finding("relay-hold", "warn", "session:a", "held", {"minutes": 40}))
    wd_triage.triage_new(s, [fp], now=NOW, get=cfg(), registry={},
                         runner=lambda p: json.dumps({"findings": [{"fp": fp, "verdict": "known:B-214",
                                                                     "owner": "set-core", "brief": ""}]}))
    assert s.findings[fp]["triage"]["verdict"] == "known:B-214"
    asked = []
    assert wd_dispatch.dispatch_ready(s, now=NOW, get=cfg(), asker=lambda *a: asked.append(a)) == 0 and asked == []


def test_a_brief_written_for_another_finding_leaves_it_untriaged(base):
    """AC-19 (B-221): the measured swap: each unit's brief opens with the other unit."""
    a = Finding("service-health", "fail", "unit:alpha-stats.service", "failed", {"unit": "alpha-stats.service"})
    b = Finding("service-health", "fail", "unit:beta-videos.service", "failed", {"unit": "beta-videos.service"})
    c = Finding("service-health", "fail", "unit:gamma.service", "failed", {"unit": "gamma.service"})
    s = _store_with(base, a, b, c)
    answer = {"findings": [
        {"fp": a.fp, "verdict": "real", "owner": "proj",
         "brief": "unit beta-videos.service is failed. Companion unit alpha-stats.service failed too."},
        {"fp": b.fp, "verdict": "real", "owner": "proj", "brief": "unit alpha-stats is failed; check it."},
        {"fp": c.fp, "verdict": "real", "owner": "proj",
         "brief": "gamma.service is failed; beta-videos.service failed at the same time."}]}
    n = wd_triage.triage_new(s, [a.fp, b.fp, c.fp], now=NOW, get=cfg(), registry={},
                             runner=lambda p: json.dumps(answer))
    assert n == 1
    assert s.findings[a.fp]["triage"] is None and s.findings[b.fp]["triage"] is None
    assert s.findings[c.fp]["triage"]["verdict"] == "real"


def test_a_brief_naming_no_subject_is_accepted():
    rec = {"fp": "1", "subject": "session:0d56fb05-5e5c-49fe-9501-8e8781585b97"}
    other = {"fp": "2", "subject": "unit:x.service"}
    assert wd_triage.brief_names_another("a held question; check the relay log", rec, [rec, other]) is None
    assert wd_triage.brief_names_another("session 0d56fb05 holds; x.service too", rec, [rec, other]) is None
    assert wd_triage.brief_names_another("x.service failed", rec, [rec, other]) is other


def test_register_titles_reads_only_the_open_section(tmp_path):
    reg = tmp_path / "openspec" / "bugs"
    reg.mkdir(parents=True)
    (reg / "README.md").write_text("# x\n## Open\n\n### B-2 — two\n- body\n### B-1 — one\n## Closed\n### B-0 — zero\n")
    assert wd_triage.register_titles(str(tmp_path)) == ["B-2 — two", "B-1 — one"]


def test_run_glm_contract(tmp_path, monkeypatch):
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "set-glm").write_text("#!/bin/sh\necho \"$@\" > " + str(tmp_path / "args") +
                                  "\ncat > /dev/null\necho '{\"result\": \"{\\\"findings\\\": []}\"}'\n")
    (fake / "set-glm").chmod(0o755)
    monkeypatch.setenv("PATH", str(fake) + os.pathsep + os.environ["PATH"])
    assert wd_triage.run_glm("prompt") == '{"findings": []}'
    args = (tmp_path / "args").read_text()
    assert "-p" in args and "disableAllHooks" in args and "--no-session-persistence" in args


# ---- dispatch -----------------------------------------------------------------------

def _real(s, fp, owner="set-agent-comm"):
    s.findings[fp]["triage"] = {"verdict": "real", "owner": owner, "brief": "fix it", "at": NOW}


def test_auto_dispatch_sends_one_request(base):
    """AC-10."""
    s = _store_with(base, f())
    fp = fingerprint("p", "s1")
    _real(s, fp)
    asked = []
    n = wd_dispatch.dispatch_ready(s, now=NOW, get=cfg(),
                                   asker=lambda o, t, subj: asked.append((o, t, subj)) or {"ok": True, "engagement": "e1"})
    assert n == 1 and asked[0][0] == "set-agent-comm"
    assert "may NOT deploy" in asked[0][1] and fp in asked[0][1]
    assert s.findings[fp]["dispatch"]["state"] == "dispatched" and s.findings[fp]["dispatch"]["engagement"] == "e1"
    # one open dispatch per fingerprint
    assert wd_dispatch.dispatch_ready(s, now=NOW + 300, get=cfg(), asker=lambda *a: asked.append(a)) == 0
    assert len(asked) == 1


def test_daily_cap_holds_and_dispatch_now_is_offered(base):
    """AC-11."""
    s = _store_with(base, f())
    fp = fingerprint("p", "s1")
    _real(s, fp)
    for _ in range(3):
        s.bump(wd_dispatch.COUNTER, NOW)
    asked = []
    assert wd_dispatch.dispatch_ready(s, now=NOW, get=cfg(), asker=lambda *a: asked.append(a)) == 0
    assert s.findings[fp]["dispatch"] == {"state": "held", "reason": "daily cap"} and asked == []
    res = wd_dispatch.dispatch_now(s, fp, now=NOW, asker=lambda *a: {"ok": True, "engagement": "e2"})
    assert res["ok"] and s.findings[fp]["dispatch"]["state"] == "dispatched"


@pytest.mark.parametrize("mode_, state", [("propose", "proposed"), ("notify", None), ("off", None)])
def test_modes_other_than_auto_send_nothing(base, mode_, state):
    s = _store_with(base, f())
    fp = fingerprint("p", "s1")
    _real(s, fp)
    asked = []
    wd_dispatch.dispatch_ready(s, now=NOW, get=cfg(watchdog__remediation=mode_), asker=lambda *a: asked.append(a))
    assert asked == [] and (s.findings[fp].get("dispatch") or {}).get("state") == state


def test_cooldown_after_a_reopen(base):
    s = _store_with(base, f())
    fp = fingerprint("p", "s1")
    _real(s, fp)
    wd_dispatch.dispatch_ready(s, now=NOW, get=cfg(), asker=lambda *a: {"ok": True})
    s.resolve_absent("p", set(), NOW + 600)
    s.upsert(f(), NOW + 1200)                  # it came back
    _real(s, fp)
    asked = []
    wd_dispatch.dispatch_ready(s, now=NOW + 1200, get=cfg(), asker=lambda *a: asked.append(a))
    assert asked == [] and s.findings[fp]["dispatch"]["reason"] == "cooldown"
    wd_dispatch.dispatch_ready(s, now=NOW + 25 * 3600, get=cfg(), asker=lambda *a: asked.append(a) or {"ok": True})
    assert len(asked) == 1


def test_set_fleet_ask_carrier_passes_no_provider_and_its_own_seat(tmp_path, monkeypatch):
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "set-fleet-ask").write_text("#!/bin/sh\necho \"$SET_AGENT_NAME|$CLAUDE_CODE_SESSION_ID|$@\" > "
                                        + str(tmp_path / "args") + "\necho 'e-7a7a7a7a: sent to proj desk proj#1 (started).'\n")
    (fake / "set-fleet-ask").chmod(0o755)
    monkeypatch.setenv("PATH", str(fake) + os.pathsep + os.environ["PATH"])
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "abc")
    res = wd_dispatch.set_fleet_ask("set-agent-comm", "brief", "watchdog: p")
    args = (tmp_path / "args").read_text()
    assert res == {"ok": True, "engagement": "e-7a7a7a7a"}  # the shape set-fleet-ask really prints
    assert args.startswith("set-watchdog||set-agent-comm brief --subject watchdog: p --from set-watchdog")
    assert "provider" not in args and "glm" not in args.lower()


def test_dispatch_failure_is_recorded(base):
    s = _store_with(base, f())
    fp = fingerprint("p", "s1")
    _real(s, fp)
    wd_dispatch.dispatch_ready(s, now=NOW, get=cfg(), asker=lambda *a: {"ok": False, "reason": "no seat"})
    assert s.findings[fp]["dispatch"]["state"] == "failed" and s.counter(wd_dispatch.COUNTER, NOW) == 0


# ---- the tick wires triage and dispatch ---------------------------------------------

def test_tick_triages_only_when_something_opened(base):
    calls = []
    probes = {"p": probe_of("p", f())}
    run(base, probes, now=NOW, triage=lambda store, fps, **k: calls.append(list(fps)) or 0)
    run(base, probes, now=NOW + 300, triage=lambda store, fps, **k: calls.append(list(fps)) or 0)
    assert calls == [[fingerprint("p", "s1")]]


def test_a_measured_owner_hint_outranks_the_model():
    rec = {"owner_hint": "proj", "triage": {"owner": "set-core"}}
    assert wd_dispatch.owner_of(rec) == "proj"
    # a hint that is not a project (a module name) leaves the choice to the model
    assert wd_dispatch.owner_of({"owner_hint": "some-module", "triage": {"owner": "set-core"}}) == "set-core"
    # the model naming no registered project is no owner at all
    assert wd_dispatch.owner_of({"triage": {"owner": "made-up"}}) is None


# --- provider-refusal (B-257) ------------------------------------------------------------

def _iso(ts):
    from datetime import datetime, timezone
    return datetime.fromtimestamp(ts, timezone.utc).isoformat().replace("+00:00", "Z")


def _answer(model, ts):
    return {"type": "assistant", "timestamp": _iso(ts), "message": {"model": model, "content": [{"type": "text", "text": "ok"}]}}


def _refusal(ts, code="1113"):
    text = f"API Error: Request rejected (429) · [{code}][Insufficient balance or no resource package. Please recharge.]"
    return {"type": "assistant", "timestamp": _iso(ts), "message": {"model": "<synthetic>", "content": [{"type": "text", "text": text}]}}


def _transcript(home, recs, name="s1.jsonl"):
    d = home / ".claude" / "projects" / "-some-tree"
    d.mkdir(parents=True, exist_ok=True)
    p = d / name
    p.write_text("\n".join(json.dumps(r) for r in recs) + "\n")
    os.utime(p, (NOW - 60, NOW - 60))
    return p


def test_provider_refusal_reports_a_glm_balance_refusal_at_once(tmp_path, monkeypatch):
    """Measured 2026-11-24..27: one [1113] already means the account cannot serve."""
    monkeypatch.setenv("HOME", str(tmp_path))
    _transcript(tmp_path, [_answer("glm-5.3-flash", NOW - 900), _refusal(NOW - 300)])
    out = P.probe_provider_refusal(Context(now=NOW, get=cfg()))
    assert [(f.severity, f.subject) for f in out] == [("fail", "provider:glm:1113")]
    assert out[0].evidence["count"] == 1 and out[0].evidence["sessions"] == 1


def test_provider_refusal_counts_rate_limits_and_ignores_old_ones(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    recs = [_answer("glm-5.3-flash", NOW - 9000), _refusal(NOW - 8000, "1302")]  # outside the hour
    recs += [_refusal(NOW - 60 * i, "1302") for i in (5, 4, 3)]
    _transcript(tmp_path, recs)
    out = P.probe_provider_refusal(Context(now=NOW, get=cfg()))
    assert [(f.severity, f.subject, f.evidence["count"]) for f in out] == [("warn", "provider:glm:1302", 3)]


def test_provider_refusal_quiet_below_the_count_and_on_other_synthetic_records(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    other = {"type": "assistant", "timestamp": _iso(NOW - 100),
             "message": {"model": "<synthetic>", "content": [{"type": "text", "text": "No response requested."}]}}
    _transcript(tmp_path, [_answer("claude-opus-5-5", NOW - 900), _refusal(NOW - 200, "1302"), other])
    assert P.probe_provider_refusal(Context(now=NOW, get=cfg())) == []


def test_provider_refusal_names_the_provider_of_a_run_refused_on_its_first_request(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    rec = _refusal(NOW - 120)
    rec.update({"requestId": "20261126041746504e01f69f644d84", "isApiErrorMessage": True, "apiErrorStatus": 429})
    _transcript(tmp_path, [rec])
    out = P.probe_provider_refusal(Context(now=NOW, get=cfg()))
    assert [f.subject for f in out] == ["provider:non-anthropic:1113"]


def test_a_stuck_watcher_step_is_its_own_finding_and_marks_the_misses(tmp_path, monkeypatch):
    """B-263: a gate call hung for 24 h; the watchdog saw only "over the threshold", and the
    triage read that as a busy session. The stuck step must be a finding of its own."""
    from set_doctor import auto_clear as ac
    monkeypatch.setattr(P, "threshold_for", lambda tree, home, reg: (400_000, "package"))
    monkeypatch.setattr(P, "_registry", lambda get: {})
    monkeypatch.setattr(ac, "watcher_units", lambda home, tree: [("t-auto-clear.service", "/bin/bash w.sh")])
    monkeypatch.setattr(P, "unit_processes", lambda unit: [
        (10, "bash", 400_000.0, "/bin/bash w.sh --dir /t"),
        (11, "bash", 86_000.0, "/bin/bash w.sh --dir /t"),
        (12, "node", 86_000.0, "node /t/.claude/hooks/clear-gate.mjs --session abc"),
        (13, "sleep", 30.0, "sleep 60")])
    payload = _payload(tmp_path, [], context={"tokens": 460_000})
    states = {}
    first = P.probe_auto_clear_miss(Context(now=NOW, get=cfg(), cache={"fleet": (True, payload)}, states=states))
    [stuck] = [f for f in first if f.subject.startswith("watcher:")]
    assert stuck.severity == "fail" and stuck.evidence["step"] == "clear-gate.mjs"
    assert stuck.evidence["pid"] == 12 and stuck.evidence["age_s"] == 86_000
    later = P.probe_auto_clear_miss(Context(now=NOW + 20 * 60, get=cfg(), cache={"fleet": (True, payload)},
                                            states=states))
    [miss] = [f for f in later if f.subject.startswith("session:")]
    assert miss.evidence["watcher_stalled"] is True


def test_a_healthy_watcher_is_not_a_stall():
    procs = lambda unit: [(10, "bash", 400_000.0, "bash w.sh"), (13, "sleep", 30.0, "sleep 60"),
                          (14, "node", 2.0, "node clear-gate.mjs")]
    assert P.watcher_stall(["u.service"], 600, procs=procs) is None


# The engagement id set-fleet-ask prints first (2026-11-29: every dispatch recorded None).
@pytest.mark.parametrize("out,want", [
    ("e-2a346700dee1: sent to proj's desk proj#ab12cd34 (started). The answer…\n", "e-2a346700dee1"),
    ("e-ac45c87c44cb: on the bus for x, held until 2026-11-29 09:00 — or until its desk is live.\n", "e-ac45c87c44cb"),
    ("could not reach the dashboard\n", None),
])
def test_engagement_id_is_read_from_set_fleet_ask_output(out, want):
    from set_orch.fleet_watchdog import dispatch as d
    assert d.engagement_id(out) == want


def test_a_static_dispatch_failure_is_held_not_re_sent_every_tick(base):
    """B-266, measured live: one finding whose owner was not on the bus left a NEW failed
    engagement on every ~5 min tick (21 of them). A `not-on-bus` failure now holds with that
    reason; only the static-failure hold (6 h) re-tries, so an enrolment is still noticed."""
    s = _store_with(base, f())
    fp = fingerprint("p", "s1")
    _real(s, fp)
    asked = []
    refuse = lambda *a: asked.append(a) or {"ok": False, "reason": "not-on-bus"}
    assert wd_dispatch.dispatch_ready(s, now=NOW, get=cfg(), asker=refuse) == 0
    assert s.findings[fp]["dispatch"]["state"] == "failed"
    # two more ticks inside the hold: no further ask, no further engagement
    assert wd_dispatch.dispatch_ready(s, now=NOW + 300, get=cfg(), asker=refuse) == 0
    assert wd_dispatch.dispatch_ready(s, now=NOW + 3600, get=cfg(), asker=refuse) == 0
    assert len(asked) == 1, "each tick must not re-send a not-on-bus failure"
    assert s.findings[fp]["dispatch"]["state"] == "held"
    # past the hold, ONE re-try: the owner may have enrolled by then
    assert wd_dispatch.dispatch_ready(s, now=NOW + 6 * 3600 + 60, get=cfg(), asker=refuse) == 0
    assert len(asked) == 2


def test_the_real_asker_s_refusal_text_is_held_too(base, monkeypatch):
    """B-284: the test above fakes the reason as the bare code; the real set-fleet-ask prints
    `not sent — not-on-bus: <detail>` (measured live 2026-11-29), which the first hold never
    matched, so production re-sent on every tick. Drive the REAL `set_fleet_ask` parser."""
    import subprocess as sp
    refusal = ("not sent — not-on-bus: set-claude-handoff is not enrolled on the bus; "
               "enrol it (`sac install` in the project)\n")
    calls = []

    def fake_run(argv, **kw):
        calls.append(argv)
        return sp.CompletedProcess(argv, 1, stdout="", stderr=refusal)

    monkeypatch.setattr(wd_dispatch.subprocess, "run", fake_run)
    s = _store_with(base, f())
    fp = fingerprint("p", "s1")
    _real(s, fp)
    for t in (0, 300, 3600):
        wd_dispatch.dispatch_ready(s, now=NOW + t, get=cfg(), asker=wd_dispatch.set_fleet_ask)
    assert len(calls) == 1, f"re-sent on every tick: {len(calls)} asks"
    assert s.findings[fp]["dispatch"]["state"] == "held"


@pytest.mark.parametrize("reason,want", [
    ("not sent — not-on-bus: x is not enrolled on the bus", "not-on-bus"),
    ("held: not-on-bus", "not-on-bus"),
    ("not-on-bus", "not-on-bus"),
    ("not sent — autostart-cap: 3 desks started in the last hour", "autostart-cap"),
    ("held: autostart-cap", "autostart-cap"),
    ("not sent — autostart-off: desk autostart is switched off", "autostart-off"),
    ("held: autostart-off", "autostart-off"),
    ("not sent — the bus refused the send to x#ab12", None),
    ("send-failed", None),
    ("TimeoutExpired", None),
    ("", None),
])
def test_static_failure_reads_the_code_inside_the_text(reason, want):
    assert wd_dispatch.static_failure(reason) == want


def test_b360_autostart_cap_is_held_for_an_hour_not_retried_every_tick(base):
    """B-360: an autostart-cap refusal holds for AUTOSTART_CAP_HOLD_S (1 h) instead of re-sending every tick."""
    s = _store_with(base, f())
    fp = fingerprint("p", "s1")
    _real(s, fp)
    asked = []
    refuse = lambda *a: asked.append(a) or {"ok": False, "reason": "not sent — autostart-cap: hourly cap reached"}
    assert wd_dispatch.dispatch_ready(s, now=NOW, get=cfg(), asker=refuse) == 0
    assert s.findings[fp]["dispatch"]["state"] == "failed"
    assert wd_dispatch.dispatch_ready(s, now=NOW + 300, get=cfg(), asker=refuse) == 0
    assert wd_dispatch.dispatch_ready(s, now=NOW + 3500, get=cfg(), asker=refuse) == 0
    assert len(asked) == 1
    assert s.findings[fp]["dispatch"]["state"] == "held"
    assert s.findings[fp]["dispatch"]["reason"] == "held: autostart-cap"
    # Past 1 hour, retry fires
    assert wd_dispatch.dispatch_ready(s, now=NOW + 3660, get=cfg(), asker=refuse) == 0
    assert len(asked) == 2


def test_b360_autostart_off_is_held_until_autostart_mode_changes(base):
    """B-360: an autostart-off refusal stays held across ticks while fleet_desk_autostart is off,
    and retries immediately once the mode changes."""
    s = _store_with(base, f())
    fp = fingerprint("p", "s1")
    _real(s, fp)
    asked = []
    refuse = lambda *a: asked.append(a) or {"ok": False, "reason": "not sent — autostart-off: desk autostart is off"}
    off_cfg = cfg(**{"fleet_desk_autostart": "off"})
    assert wd_dispatch.dispatch_ready(s, now=NOW, get=off_cfg, asker=refuse) == 0
    assert wd_dispatch.dispatch_ready(s, now=NOW + 300, get=off_cfg, asker=refuse) == 0
    assert wd_dispatch.dispatch_ready(s, now=NOW + 12 * 3600, get=off_cfg, asker=refuse) == 0
    assert len(asked) == 1
    assert s.findings[fp]["dispatch"]["state"] == "held"
    assert s.findings[fp]["dispatch"]["reason"] == "held: autostart-off"

    # Owner switches fleet_desk_autostart back to bounded -> retry happens on the next tick
    bounded_cfg = cfg(**{"fleet_desk_autostart": "bounded"})
    succeed = lambda *a: asked.append(a) or {"ok": True, "engagement": "e-123456"}
    assert wd_dispatch.dispatch_ready(s, now=NOW + 12 * 3600 + 60, get=bounded_cfg, asker=succeed) == 1
    assert len(asked) == 2
    assert s.findings[fp]["dispatch"]["state"] == "dispatched"


def test_a_transient_dispatch_failure_still_uses_the_cooldown(base):
    """A send that failed for a transient reason (the bus hiccuped) is not a static hold —
    the ordinary cooldown governs the retry."""
    s = _store_with(base, f())
    fp = fingerprint("p", "s1")
    _real(s, fp)
    asked = []
    assert wd_dispatch.dispatch_ready(s, now=NOW, get=cfg(),
                                      asker=lambda *a: asked.append(a) or {"ok": False, "reason": "send-failed"}) == 0
    assert s.findings[fp]["dispatch"]["state"] == "failed"
    assert wd_dispatch.dispatch_ready(s, now=NOW + 300, get=cfg(),
                                      asker=lambda *a: asked.append(a) or {"ok": True, "engagement": "e9"}) == 1
    assert len(asked) == 2


# ---- B-291: a set-web that is still starting is not "does not answer" ------------------

def _refused_error():
    import urllib.error
    return urllib.error.URLError(ConnectionRefusedError(111, "Connection refused"))


def test_a_refused_fleet_fetch_is_retried_through_the_startup_window(monkeypatch):
    """B-291: the timer and set-web start in the same second; the first read is refused."""
    calls = []

    def http(url, timeout=P.HTTP_TIMEOUT_S):
        calls.append(url)
        if len(calls) == 1:
            raise _refused_error()
        return {"projects": [], "owner_reachable": True, "bus_reachable": True}
    monkeypatch.setattr(P, "_http_json", http)
    monkeypatch.setattr(P.time, "sleep", lambda s: None)
    monkeypatch.setattr(P, "_systemctl", lambda *a: subprocess.CompletedProcess(a, 0, "", ""))
    monkeypatch.setattr(P, "_registry", lambda get: {})
    c = Context(now=NOW, get=cfg())
    assert [x.subject for x in P.probe_service_health(c)] == []
    assert len(calls) == 2


def test_the_refused_window_outlasts_a_measured_set_web_restart(monkeypatch):
    """B-312: set-web listened 15.6 s after its restart; the retry window must cover that."""
    clock = {"t": 0.0}
    listens_at = 15.6  # measured 2026-12-05: `Started server process` → `Uvicorn running`

    def http(url, timeout=P.HTTP_TIMEOUT_S):
        if clock["t"] < listens_at:
            raise _refused_error()
        return {"projects": [], "owner_reachable": True, "bus_reachable": True}

    def sleep(s):
        clock["t"] += s
    monkeypatch.setattr(P, "_http_json", http)
    monkeypatch.setattr(P.time, "sleep", sleep)
    monkeypatch.setattr(P, "_systemctl", lambda *a: subprocess.CompletedProcess(a, 0, "", ""))
    monkeypatch.setattr(P, "_registry", lambda get: {})
    assert [x.subject for x in P.probe_service_health(Context(now=NOW, get=cfg()))] == []


def test_a_server_that_stays_refused_is_still_reported(monkeypatch):
    def http(url, timeout=P.HTTP_TIMEOUT_S):
        raise _refused_error()
    monkeypatch.setattr(P, "_http_json", http)
    monkeypatch.setattr(P.time, "sleep", lambda s: None)
    monkeypatch.setattr(P, "_systemctl", lambda *a: subprocess.CompletedProcess(a, 0, "", ""))
    monkeypatch.setattr(P, "_registry", lambda get: {})
    out = P.probe_service_health(Context(now=NOW, get=cfg()))
    assert [(x.subject, x.severity) for x in out] == [("unit:set-web", "fail")]


def test_a_timeout_is_not_retried(monkeypatch):
    """A hung server would cost 20 s per retry; only a refusal is the startup window."""
    import socket
    calls = []

    def http(url, timeout=P.HTTP_TIMEOUT_S):
        calls.append(url)
        raise socket.timeout("timed out")
    monkeypatch.setattr(P, "_http_json", http)
    monkeypatch.setattr(P.time, "sleep", lambda s: None)
    ok, _ = P.fleet_payload(Context(now=NOW, get=cfg()))
    assert not ok and len(calls) == 1


def test_doctor_delta_tells_the_doctor_a_tick_is_running(monkeypatch):
    """B-294: set-doctor runs inside the tick, so it must be told the tick exists."""
    import json as _json
    import subprocess as _sp
    seen = {}

    class R:
        stdout = _json.dumps({"checks": []})

    def fake_run(cmd, **kw):
        seen.update(kw.get("env") or {})
        return R()

    monkeypatch.setattr(_sp, "run", fake_run)
    from set_orch.fleet_watchdog import probes as _P
    assert _P._doctor_records() == []
    assert float(seen["SET_WATCHDOG_TICK_AT"]) > 0


# --- permission-park -----------------------------------------------------------------

def _parked(**over):
    a = {"kind": "interactive", "session_id": "sess-park-1", "cwd": "/nowhere", "project": "proj",
         "name": "q171", "state": "working", "runtime_status": "waiting", "tool": "Bash",
         "tool_elapsed_seconds": 93897, "parent": {"seat": "proj#coord", "source": "recorded"}}
    a.update(over)
    return {"projects": [{"name": "proj", "agents": [a]}]}


def _park(payload, states=None, now=NOW, seats=None, seat_ok=True, owner_ok=True, get=None):
    sent = {"seat": [], "owner": []}

    def to_seat(seat, text):
        sent["seat"].append((seat, text))
        return seat_ok

    def to_owner(agent, text, home=None):
        sent["owner"].append(text)
        return owner_ok

    c = Context(now=now, get=get or cfg(), cache={"fleet": (True, payload)}, states=states if states is not None else {})
    out = P.probe_permission_park(c, liveness=lambda: dict(seats or {"proj#coord": "live"}),
                                  to_seat=to_seat, to_owner=to_owner, what=lambda a, h=None: "Bash: git branch -D x")
    return out, sent


def test_permission_park_tells_the_live_requester_once_per_call():
    states = {}
    out, sent = _park(_parked(), states)
    assert out == [] and sent["owner"] == []
    assert [s for s, _ in sent["seat"]] == ["proj#coord"]
    text = sent["seat"][0][1]
    assert "q171" in text and "1564 min" in text and "git branch -D x" in text
    # Five minutes later the same call is still parked: no second notice.
    out, sent = _park(_parked(tool_elapsed_seconds=93897 + 300), states, now=NOW + 300)
    assert out == [] and sent == {"seat": [], "owner": []}


def test_permission_park_reads_the_state_a_dated_prompt_has_now():
    """B-406: such an agent is `asking` since the state reader learned to recognise a prompt."""
    out, sent = _park(_parked(state="asking", waiting_for="permission prompt"))
    assert out == [] and len(sent["seat"]) == 1
    # A question tool is the question relay's to carry, not this probe's.
    out, sent = _park(_parked(state="asking", tool="AskUserQuestion", waiting_for=None))
    assert sent == {"seat": [], "owner": []}


def test_permission_park_falls_back_to_the_owner_relay_when_the_requester_is_gone():
    out, sent = _park(_parked(), seats={"proj#coord": "gone"})
    assert out == [] and sent["seat"] == [] and len(sent["owner"]) == 1


def test_permission_park_without_a_requester_goes_to_the_owner_relay():
    out, sent = _park(_parked(parent={"seat": None, "source": "unknown"}))
    assert sent["seat"] == [] and len(sent["owner"]) == 1 and out == []


def test_permission_park_that_reaches_nobody_is_a_finding():
    out, sent = _park(_parked(), seats={"proj#coord": "gone"}, owner_ok=False)
    assert [f.probe for f in out] == ["permission-park"] and out[0].severity == "warn"
    assert "git branch" not in json.dumps(out[0].evidence), "the finding carries shape, not the command"


@pytest.mark.parametrize("over", [
    {"tool_elapsed_seconds": 300},                          # under the bound
    {"runtime_status": "busy"},                             # running, not prompted
    {"state": "asking", "tool": "AskUserQuestion"},         # a question: the relay owns it
    {"tool_elapsed_seconds": None},
])
def test_permission_park_ignores_what_is_not_a_parked_call(over):
    out, sent = _park(_parked(**over))
    assert out == [] and sent == {"seat": [], "owner": []}


def test_permission_park_a_new_parked_call_is_told_again():
    states = {}
    _park(_parked(), states)
    # The first call was answered; a new call parks 2 h later and passes the bound.
    out, sent = _park(_parked(tool_elapsed_seconds=900), states, now=NOW + 7200)
    assert len(sent["seat"]) == 1


def test_permission_park_bound_is_configurable():
    out, sent = _park(_parked(tool_elapsed_seconds=900), get=cfg(watchdog__permission_park__bound_s="3600"))
    assert sent == {"seat": [], "owner": []}


def test_doctor_budget_outlasts_the_longest_module_declaration_b304(tmp_path):
    """The probe gave up at 240 s while set-doctor waits up to a module's declared 300 s."""
    from set_orch.fleet_watchdog import probes as P

    ddir = tmp_path / "doctors.d"
    ddir.mkdir()
    env = {"HOME": str(tmp_path), "SET_CONFIG_DIR": str(tmp_path)}
    from set_doctor.checks import SAC_DOCTOR_TIMEOUT_S

    assert P.doctor_budget(env) == max(P.DOCTOR_TIMEOUT_S, SAC_DOCTOR_TIMEOUT_S + P.DOCTOR_MARGIN_S)

    def declare(timeout_s):
        (ddir / "slow.json").write_text(json.dumps({"module": "slow", "command": ["x"], "contract": "doctor/1",
                                                    "install": "x", "timeout_s": timeout_s}))
    declare(300)
    assert P.doctor_budget(env) == 300 + P.DOCTOR_MARGIN_S
    declare(5000)
    assert P.doctor_budget(env) == P.DOCTOR_TIMEOUT_MAX_S


# --------------------------------------------------------------------------- dashboard-errors (B-310)
RESOLVE_TB = [
    "Traceback (most recent call last):",
    '  File "/x/lib/set_orch/api/fleet_mandate.py", line 222, in fleet_resolve_desk',
    '  File "/x/lib/set_orch/fleet/engagement.py", line 306, in open',
    "ImportError: from-import-* object has no __dict__ and no __all__",
]


def _dash(monkeypatch, lines, *, get=None, restart_code=0):
    calls = []
    monkeypatch.setattr(P, "_systemctl", lambda *a: calls.append(a) or subprocess.CompletedProcess(a, restart_code, "", ""))
    monkeypatch.setattr(P, "web_started_at", lambda: None)
    c = Context(now=NOW, get=get or cfg())
    return c, calls, (lambda since: lines)


def test_dashboard_errors_restarts_set_web_on_repeated_resolve_failures(monkeypatch):
    """B-310: every set-fleet-ask failed with a bare 500; the watchdog's own dispatch path was the broken one."""
    c, calls, journal = _dash(monkeypatch, RESOLVE_TB * 3)
    [f] = P.probe_dashboard_errors(c, journal=journal)
    assert calls == [("restart", "--no-block", "set-web.service")]
    assert f.severity == "fail" and f.subject == "unit:set-web.service" and f.owner_hint == "set-core"
    assert f.evidence["resolve_errors"] == 3 and f.evidence["exception"] == "ImportError" and f.evidence["restarted"] is True
    assert "from-import" not in json.dumps(f.evidence), "the exception's message is content, never evidence"


def test_dashboard_errors_one_failure_is_not_enough(monkeypatch):
    c, calls, journal = _dash(monkeypatch, RESOLVE_TB)
    assert P.probe_dashboard_errors(c, journal=journal) == [] and calls == []


def test_dashboard_errors_handled_refusals_do_not_count(monkeypatch):
    """A 409/429 or the handled 'unmeasured' 500 logs a line, not a traceback through the route frame."""
    lines = ["fleet mandate api: engagement e-1 — resolution raised KeyError"] * 5
    c, calls, journal = _dash(monkeypatch, lines)
    assert P.probe_dashboard_errors(c, journal=journal) == [] and calls == []


def test_dashboard_errors_cooldown_and_daily_cap_hold_the_restart(monkeypatch):
    c, calls, journal = _dash(monkeypatch, RESOLVE_TB * 2)
    P.probe_dashboard_errors(c, journal=journal)
    c.now += 600
    c.state("dashboard-errors")["checked_until"] = 0
    [f] = P.probe_dashboard_errors(c, journal=journal)
    assert len(calls) == 1 and f.evidence["restarted"] is False and "30 min" in f.evidence["held"]
    st = c.state("dashboard-errors")
    st["last_restart"], st["restarts"] = 0, 3
    [f] = P.probe_dashboard_errors(c, journal=journal)
    assert len(calls) == 1 and "3 restarts already today" in f.evidence["held"]


def test_dashboard_errors_switch_off_reports_without_restarting(monkeypatch):
    c, calls, journal = _dash(monkeypatch, RESOLVE_TB * 2, get=cfg(**{P.KEY_DASHBOARD_RESTART: "false"}))
    [f] = P.probe_dashboard_errors(c, journal=journal)
    assert calls == [] and f.evidence["restarted"] is False


def test_dashboard_errors_unreadable_journal_says_so(monkeypatch):
    c, calls, _ = _dash(monkeypatch, [])

    def broken(since):
        raise OSError("journalctl exit 1")
    [f] = P.probe_dashboard_errors(c, journal=broken)
    assert f.severity == "warn" and calls == []


def test_dashboard_errors_does_not_recount_a_window_it_already_read(monkeypatch):
    seen = []
    c, calls, _ = _dash(monkeypatch, [])
    P.probe_dashboard_errors(c, journal=lambda since: seen.append(since) or [])
    c.now += 300
    P.probe_dashboard_errors(c, journal=lambda since: seen.append(since) or [])
    assert seen[1] == NOW, "the second read starts where the first ended"


def test_dashboard_errors_never_counts_errors_of_a_process_already_replaced(monkeypatch):
    """Measured on the first live tick (11:02): tracebacks from before the 10:57 restart restarted a healthy set-web."""
    seen = []
    c, calls, _ = _dash(monkeypatch, [])
    P.probe_dashboard_errors(c, journal=lambda since: seen.append(since) or [], started=lambda: NOW - 60)
    assert seen == [NOW - 60] and calls == []


def test_web_started_at_reads_the_unit_s_active_enter_time(monkeypatch):
    mono_now = P.time.monotonic()
    monkeypatch.setattr(P, "_systemctl", lambda *a: subprocess.CompletedProcess(
        a, 0, f"ActiveEnterTimestampMonotonic={int((mono_now - 120) * 1e6)}\n", ""))
    assert abs(P.web_started_at() - (P.time.time() - 120)) < 2
    monkeypatch.setattr(P, "_systemctl", lambda *a: subprocess.CompletedProcess(a, 0, "ActiveEnterTimestampMonotonic=0\n", ""))
    assert P.web_started_at() is None


def test_permission_park_sees_a_prompt_with_no_open_call_in_the_main_log():
    """B-413: a background subagent's prompt leaves the lead's own log quiet."""
    payload = _parked(state="waiting", waiting_for="permission prompt", tool=None,
                      tool_elapsed_seconds=None, input_wait_seconds=900)
    _, sent = _park(payload)
    assert len(sent["seat"]) == 1 and "15 min" in sent["seat"][0][1]


def test_permission_park_leaves_a_quiet_agent_that_waits_for_something_else():
    payload = _parked(state="waiting", waiting_for="input needed", tool=None,
                      tool_elapsed_seconds=None, input_wait_seconds=900)
    out, sent = _park(payload)
    assert out == [] and sent == {"seat": [], "owner": []}
