"""The decider's outbound and worker — `set_orch.fleet.auto_answer_worker` (group 3).

The worker is driven with a fake clock, a recording forward command and an injected
decision; the relay's side — its waiting record and its answer files — is the real file
layout in a tmp tree, because those files ARE the contract the relay, the bridge and the
fleet share. One test runs the real `bin/set-auto-answer` as a process, because "the relay
is not held" is a property of a real exit, not of a function return.
"""

from __future__ import annotations

import json
import logging
import os
import stat
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

import pytest

from set_orch.fleet import auto_answer as aa
from set_orch.fleet import auto_answer_worker as aw
from set_orch.fleet import question_relay as qr

SID = "47f1763f-c5c5-4f3a-9aae-850d27d41dae"
CID = "relay-47f1763f-0123456789ab"
SECRET = "Which release colour should the banner use?"
REPO = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def live_hook(monkeypatch):
    """The waiting record names this test's pid; the relay would read it as an orphan."""
    monkeypatch.setattr(qr, "_hook_alive", lambda pid: True)
    # Who started an agent is asked of the running dashboard: `test_auto_answer_lead.py` covers it.
    monkeypatch.setattr(aw, "lead_of", lambda session_id: None)


def cfg(**over):
    store = {aa.KEY_ENABLED: "true", aa.KEY_FORWARD: "bridge be --json -", aa.KEY_WINDOW: "60",
             qr.KEY_TIMEOUT: "600",
             # The relay is on: with it off this is local mode (`test_local_auto_mode.py`).
             qr.KEY_ENABLED: "true", qr.KEY_TARGET: "command", qr.KEY_COMMAND: "set-auto-answer", qr.KEY_AUDIENCE: "DEV"}
    store.update(over)
    store = {k: v for k, v in store.items() if v is not None}
    return lambda key, project=None, default=None: store.get(key, default)


def envelope(base: Path, text=SECRET, options=("TEAL", "ORANGE"), keys=("Q1",), multi=False):
    return {"questions": [{"id": CID, "key": k, "question": text, "optionsList": list(options), "multi": multi,
                           "audience": "DEV", "source": "proj · 47f1763f", "valasz_tar": str(base / "answers")}
                          for k in keys]}


def answer(choice="TEAL", tier="decided", conf=0.95, refs=None, outward=False):
    refs = refs if refs is not None else [aa.Reference("operator", "the release colour is TEAL", checked=True)]
    a = aa.Answer(key="Q1", choice=choice, claimed_tier=tier, confidence=conf, outward=outward, references=refs)
    a.tier = tier
    return a


class Relay:
    """The world around one worker: the clock, the forward, the relay's files, a human."""

    def __init__(self, base: Path, decision: aa.Decision, *, get=None, code=0, human_at=None,
                 human_text="ORANGE", events=None, record=True):
        self.base, self.decision, self.code = base, decision, code
        self.get = get or cfg()
        self.t = 1_800_000_000.0
        self.start = self.t
        self.forwarded, self.forward_env = [], []
        self.human_at, self.human_text = human_at, human_text
        self.events = events or {}
        self.log = base / "log" / "decisions.jsonl"
        (base / "answers").mkdir(parents=True, exist_ok=True)
        if record:
            qr._write_json(qr.waiting_path(SID, base), {"session_id": SID, "id": CID, "pid": os.getpid(),
                                                         "questions": 1, "target": "command"})

    def wall(self):
        return self.t

    def sleep(self, s):
        self.t += s
        elapsed = self.t - self.start
        if self.human_at is not None and elapsed >= self.human_at and not getattr(self, "_answered", False):
            self._answered = True
            qr._write_json(qr.answer_file(self.base / "answers", CID, "Q1"), {"valasz": self.human_text})
        for at, fn in list(self.events.items()):
            if elapsed >= at:
                self.events.pop(at)
                fn(self)
        # the relay consumes the answers and clears its record once every key is answered
        if all(qr.answer_file(self.base / "answers", CID, f"Q{i}").exists() for i in (1,)) and \
                getattr(self, "consume", True):
            qr._write_json(self.base / "consumed.json", {"at": elapsed})
            qr.waiting_path(SID, self.base).unlink(missing_ok=True)

    def run(self, cmd, payload, env=None):
        self.forwarded.append(json.loads(payload))
        self.forward_env.append(env)
        return self.code

    def work(self, kind="ask", payload=None):
        world = aw.World(get=self.get, decide=lambda *a, **k: self.decision, run=self.run, wall=self.wall,
                         sleep=self.sleep, log=self.log)
        payload = payload or json.dumps(envelope(self.base), ensure_ascii=False)
        return aw.work(payload, {qr.ENV_KIND: kind, qr.ENV_SESSION: SID, qr.ENV_CWD: str(self.base)}, world)

    def records(self):
        return [json.loads(l) for l in self.log.read_text().splitlines()]

    def answer_text(self):
        f = qr.answer_file(self.base / "answers", CID, "Q1")
        return json.loads(f.read_text())["valasz"] if f.exists() else None


def decided():
    return aa.Decision({"Q1": answer()}, {}, "fork", ["kb: 0 hit(s)"], {"cache_read_input_tokens": 9}, "anthropic/x")


# --------------------------------------------------------------------------- 3.1 the outbound

def test_switch_off_forwards_byte_for_byte(tmp_path):
    """AC-1."""
    seen = []
    payload = json.dumps(envelope(tmp_path), ensure_ascii=False)
    code = aw.outbound(payload, get=cfg(**{aa.KEY_ENABLED: "false"}),
                       environ={qr.ENV_KIND: "ask", qr.ENV_SESSION: SID, qr.ENV_CWD: "/x"},
                       run=lambda c, p, env=None: seen.append((c, p, env)) or 7,
                       spawn=lambda *a: pytest.fail("no worker while off"))
    assert code == 7 and seen == [("bridge be --json -", payload,
                                   {qr.ENV_KIND: "ask", qr.ENV_SESSION: SID, qr.ENV_CWD: "/x"})]
    assert not list((tmp_path / "answers").glob("*")) if (tmp_path / "answers").exists() else True


def test_switch_off_without_a_forward_fails_so_the_relay_releases(tmp_path):
    assert aw.outbound("{}", get=cfg(**{aa.KEY_ENABLED: "false", aa.KEY_FORWARD: None}),
                       run=lambda *a, **k: pytest.fail("nothing to run")) == 1


def test_switch_on_spawns_and_returns(tmp_path):
    spawned = []
    payload = json.dumps(envelope(tmp_path))
    assert aw.outbound(payload, get=cfg(), environ={qr.ENV_KIND: "ask"},
                       run=lambda *a, **k: pytest.fail("the worker forwards, not the outbound"),
                       spawn=lambda p, v: spawned.append((p, v))) == 0
    assert spawned and spawned[0][0] == payload and spawned[0][1][qr.ENV_KIND] == "ask"


def test_the_real_cli_returns_at_once_with_a_slow_model(tmp_path):
    """AC-2: the relay is not held — `bin/set-auto-answer` exits before the decision."""
    bindir = tmp_path / "bin"
    bindir.mkdir()
    for name, body in (("claude", "import time; time.sleep(60)"), ("set-kb", "import sys; sys.exit(2)")):
        (bindir / name).write_text(f"#!{sys.executable}\n{body}\n")
        (bindir / name).chmod(0o755)
    state = tmp_path / "state"
    env = {**os.environ, "PATH": f"{bindir}{os.pathsep}{os.environ['PATH']}",
           "SET_QUESTION_RELAY_DIR": str(state), "XDG_DATA_HOME": str(tmp_path / "data"),
           aa.local_config.env_key(aa.KEY_ENABLED): "true",
           aa.local_config.env_key(aa.KEY_FORWARD): "",
           aa.local_config.env_key(aa.KEY_DECIDE_TIMEOUT): "5",
           qr.ENV_KIND: "ask", qr.ENV_SESSION: SID, qr.ENV_CWD: str(tmp_path)}
    t0 = time.monotonic()
    res = subprocess.run([str(REPO / "bin" / "set-auto-answer")], input=json.dumps(envelope(state)),
                         text=True, env=env, timeout=30)
    took = time.monotonic() - t0
    assert res.returncode == 0 and took < 2.0, f"took {took:.1f} s"
    # Let the detached worker finish (decision bound 5 s, record wait 15 s) so nothing leaks.
    log = tmp_path / "data" / "set-core" / "auto-answer" / "decisions.jsonl"
    deadline = time.monotonic() + 40
    while not log.exists() and time.monotonic() < deadline:
        time.sleep(0.5)
    assert log.exists(), "the worker never closed its decision"
    rec = json.loads(log.read_text().splitlines()[-1])
    assert rec["outcome"] == "no-decision" and "timed out" in rec["reason"]


# --------------------------------------------------------------------------- 3.2 the window

def test_nobody_answers_so_it_is_written_after_the_window(tmp_path):
    """AC-10, AC-16."""
    r = Relay(tmp_path, decided())
    out = r.work()
    assert out == {"Q1": "written"} and r.answer_text() == "TEAL"
    shown = r.forwarded[0]["questions"][0]["question"]
    head, _, body = shown.partition("\n\n")
    assert head.startswith("🤖 AUTO — «TEAL» will be answered at ") and head.endswith("unless you answer first")
    assert body.startswith(SECRET) and "Auto-answer: «TEAL» — decided" in shown and "Written at" in shown
    entry = r.forwarded[0]["questions"][0]["auto_answer"]
    assert entry["status"] == "auto" and entry["write_at"] is not None and entry["reason"] == ""
    assert "your words: “the release colour is TEAL”" in shown
    assert r.forward_env[0] == {qr.ENV_KIND: "ask", qr.ENV_SESSION: SID, qr.ENV_CWD: str(tmp_path)}
    assert 60 <= r.t - r.start < 63, "written only once the 60 s window was over"
    rec = r.records()[0]
    assert rec["outcome"] == "written" and rec["question"] == SECRET and rec["options"] == ["TEAL", "ORANGE"]
    assert rec["choice"] == "TEAL" and rec["tier"] == "decided" and rec["references"][0]["checked"] is True
    assert rec["human_answer"] is None and rec["method"] == "fork"
    assert not aw.pending_path(tmp_path, CID).exists()


def test_the_operator_answers_first(tmp_path):
    """AC-11, AC-17: nothing written, the human file untouched, the log says overtaken."""
    r = Relay(tmp_path, decided(), human_at=20, human_text="ORANGE")
    r.consume = False
    r.events = {25: lambda rl: qr.waiting_path(SID, rl.base).unlink(missing_ok=True)}
    out = r.work()
    assert out == {"Q1": "overtaken"} and r.answer_text() == "ORANGE"
    rec = r.records()[0]
    assert rec["outcome"] == "overtaken" and rec["human_answer"] == "ORANGE" and rec["choice"] == "TEAL"


def test_a_human_file_that_appears_at_the_last_moment_is_never_overwritten(tmp_path):
    """D7: the exclusive create loses to an answer that is already there."""
    answers = tmp_path / "answers"
    answers.mkdir()
    qr._write_json(qr.answer_file(answers, CID, "Q1"), {"valasz": "human"})
    assert aw._write_answer(answers, CID, "Q1", "TEAL") is False
    assert json.loads(qr.answer_file(answers, CID, "Q1").read_text())["valasz"] == "human"
    assert [p.name for p in answers.iterdir()] == [f"{CID}__Q1.json"], "no temp file left behind"


def test_cancelled_from_the_fleet(tmp_path):
    """AC-18 (the worker's half): cancelled → nothing written, still waiting, logged cancelled."""
    r = Relay(tmp_path, decided(), events={10: lambda rl: aw.cancel(CID, rl.base),
                                           100: lambda rl: qr.waiting_path(SID, rl.base).unlink()})
    out = r.work()
    assert out == {"Q1": "cancelled"} and r.answer_text() is None
    assert r.records()[0]["outcome"] == "cancelled"


def test_cancel_refuses_what_is_not_a_live_proposal(tmp_path):
    assert aw.cancel("relay-nope", tmp_path) is False


def test_the_question_ends_elsewhere_before_the_window(tmp_path):
    r = Relay(tmp_path, decided(), events={10: lambda rl: qr.request_release(SID, rl.base)})
    assert r.work() == {"Q1": "released"} and r.answer_text() is None


def test_a_proposal_whose_question_ended_stops_at_once_not_at_the_window(tmp_path):
    """Measured live 2026-11-24: a continuation superseded by a typed prompt at +10 s stayed
    'proposed' — on the panel and the tile, counting down to a write that could not happen —
    until the window ran out at +60 s. The pending record must go the moment the question ends."""
    seen = {}

    def ended(rl):
        qr.waiting_path(SID, rl.base).unlink()

    def look(rl):
        seen["pending_at_20s"] = aw.read_pending(rl.base, CID)

    r = Relay(tmp_path, decided(), events={10: ended, 20: look})
    assert r.work() == {"Q1": "released"} and r.answer_text() is None
    assert r.t - r.start < 30, f"the worker held on for {r.t - r.start:.0f} s after the question ended"
    assert seen.get("pending_at_20s") in (None, {}) or seen["pending_at_20s"].get("state") != "proposed"


# --------------------------------------------------------------------------- exclusions and the bar

def test_a_push_question_is_forwarded_with_a_recommendation_not_written(tmp_path):
    """AC-7."""
    d = aa.Decision({"Q1": answer(choice="Yes", refs=[aa.Reference("operator", "push it, as always", checked=True)])},
                    {}, "fork")
    r = Relay(tmp_path, d, events={30: lambda rl: qr.waiting_path(SID, rl.base).unlink()})
    payload = json.dumps(envelope(tmp_path, text="May I push the 11 commits?", options=("Yes", "No")))
    assert r.work(payload=payload) == {"Q1": "excluded"} and r.answer_text() is None
    shown = r.forwarded[0]["questions"][0]["question"]
    assert "Recommendation (not written automatically — outward step: push): «Yes»" in shown
    assert "push it, as always" in shown
    assert r.records()[0]["outcome"] == "excluded"


def test_a_permission_prompt_is_never_written(tmp_path):
    """AC-8."""
    d = aa.Decision({"Q1": answer(choice="Allow")}, {}, "fork")
    r = Relay(tmp_path, d, events={30: lambda rl: qr.waiting_path(SID, rl.base).unlink()})
    payload = json.dumps(envelope(tmp_path, text="proj · s wants to run Bash: ls", options=("Allow", "Deny")))
    assert r.work(kind="permission", payload=payload) == {"Q1": "excluded"} and r.answer_text() is None


def test_the_model_says_inward_but_the_question_deploys(tmp_path):
    """AC-9."""
    d = aa.Decision({"Q1": answer(choice="Yes", outward=False)}, {}, "fork")
    r = Relay(tmp_path, d, events={30: lambda rl: qr.waiting_path(SID, rl.base).unlink()})
    payload = json.dumps(envelope(tmp_path, text="Deploy the fix to staging?", options=("Yes", "No")))
    assert r.work(payload=payload) == {"Q1": "excluded"} and r.answer_text() is None


def test_likely_below_the_bar(tmp_path):
    """AC-12."""
    d = aa.Decision({"Q1": answer(tier="likely", conf=0.6, refs=[])}, {}, "fork")
    r = Relay(tmp_path, d, events={30: lambda rl: qr.waiting_path(SID, rl.base).unlink()})
    assert r.work() == {"Q1": "below-bar"} and r.answer_text() is None
    assert "likely 0.60 below 0.80" in r.forwarded[0]["questions"][0]["question"]


def test_likely_at_the_bar_is_written(tmp_path):
    d = aa.Decision({"Q1": answer(tier="likely", conf=0.8, refs=[])}, {}, "fork")
    r = Relay(tmp_path, d)
    assert r.work() == {"Q1": "written"} and r.answer_text() == "TEAL"


@pytest.mark.parametrize("decision,reason", [
    (aa.Decision({}, {"Q1": "choice outside the options"}, "fork"), "choice outside the options"),
    (aa.Decision({}, {"Q1": "timed out after 120 s"}, "fork"), "timed out after 120 s"),
])
def test_no_decision_forwards_with_the_owner_mark(tmp_path, decision, reason):
    """AC-5, AC-6, as changed by auto-answer-owner-marker: no proposal is attached and nothing is
    written, but the FIRST line says the operator decides it, with the reason, and the entry
    carries the same as a field a poster can route on. Every other field is as the relay built it."""
    r = Relay(tmp_path, decision, events={30: lambda rl: qr.waiting_path(SID, rl.base).unlink()})
    payload = json.dumps(envelope(tmp_path), ensure_ascii=False)
    assert r.work(payload=payload) == {"Q1": "no-decision"} and r.answer_text() is None
    built = json.loads(payload)["questions"][0]
    shown = r.forwarded[0]["questions"][0]
    assert shown["question"] == f"🔴 YOU DECIDE — the auto-answer will not answer this ({reason})\n\n" + built["question"]
    assert shown["auto_answer"] == {"status": "owner", "write_at": None, "reason": reason}
    assert {k: v for k, v in shown.items() if k not in ("question", "auto_answer")} == \
        {k: v for k, v in built.items() if k != "question"}
    assert r.records()[0]["reason"] == reason


# --------------------------------------------------------------------------- 3.3 release

def test_no_forward_and_no_answer_releases_to_the_terminal(tmp_path):
    """AC-13."""
    d = aa.Decision({"Q1": answer(choice="Allow")}, {}, "fork")
    r = Relay(tmp_path, d, get=cfg(**{aa.KEY_FORWARD: None}))
    payload = json.dumps(envelope(tmp_path, options=("Allow", "Deny")))
    assert r.work(kind="permission", payload=payload) == {"Q1": "excluded"}
    assert qr.release_path(SID, tmp_path).exists() and r.forwarded == []


def test_a_forward_that_fails_releases_and_writes_nothing(tmp_path):
    r = Relay(tmp_path, decided(), code=5)
    assert r.work() == {"Q1": "forward-failed"} and r.answer_text() is None
    assert qr.release_path(SID, tmp_path).exists()


# --------------------------------------------------------------------------- 3.4 the log

def test_the_log_is_private_and_pruned(tmp_path):
    log = tmp_path / "d" / "decisions.jsonl"
    now = 2_000_000_000.0
    aw.append_log([{"ts": now - 100 * 86400, "id": "old"}], path=log, now=now - 100 * 86400, get=cfg())
    aw.append_log([{"ts": now, "id": "new"}], path=log, now=now, get=cfg())
    assert [r["id"] for r in aw.read_log(path=log)] == ["new"]
    assert stat.S_IMODE(log.stat().st_mode) == 0o600 and stat.S_IMODE(log.parent.stat().st_mode) == 0o700
    aw.append_log([{"ts": now, "id": "newer"}], path=log, now=now, get=cfg(**{aa.KEY_LOG_DAYS: "200"}))
    assert [r["id"] for r in aw.read_log(path=log)] == ["newer", "new"]


def test_no_question_or_answer_text_in_the_logs(tmp_path, caplog):
    """D9: the relay journal and the service log carry ids, tiers and outcomes, never text."""
    caplog.set_level(logging.DEBUG)
    d = aa.Decision({"Q1": answer(choice="TEAL-SECRET-CHOICE")}, {}, "fork")
    payload = json.dumps(envelope(tmp_path, options=("TEAL-SECRET-CHOICE", "ORANGE")))
    Relay(tmp_path, d).work(payload=payload)
    text = "\n".join(r.getMessage() for r in caplog.records)
    assert text and SECRET not in text and "TEAL-SECRET-CHOICE" not in text and "release colour" not in text


def test_pending_records_are_private_and_pruned(tmp_path):
    aw._private_write(aw.pending_path(tmp_path, CID), {"id": CID, "state": "proposed"})
    p = aw.pending_path(tmp_path, CID)
    assert stat.S_IMODE(p.stat().st_mode) == 0o600
    os.utime(p, (1, 1))
    assert aw.prune_pending(tmp_path, time.time()) == 1 and not p.exists()


def test_the_pending_record_shows_the_proposal_while_it_waits(tmp_path):
    seen = {}
    r = Relay(tmp_path, decided(), events={5: lambda rl: seen.update(p=aw.list_pending(rl.base))})
    r.work()
    p = seen["p"][0]
    assert p["state"] == "proposed" and p["write_at"] == pytest.approx(r.start + 60, abs=1)
    assert p["questions"][0]["choice"] == "TEAL" and p["questions"][0]["tier"] == "decided"
    assert p["questions"][0]["multi"] is False


def test_the_pending_record_carries_the_multi_flag(tmp_path):
    """B-273: the board learns a question is multi-select from the pending record — the same
    chain that carries the options."""
    seen = {}
    r = Relay(tmp_path, decided(), events={5: lambda rl: seen.update(p=aw.list_pending(rl.base))})
    r.work(payload=json.dumps(envelope(tmp_path, multi=True)))
    assert seen["p"][0]["questions"][0]["multi"] is True


def test_an_excluded_proposal_sent_by_the_operator_is_logged_as_their_answer(tmp_path):
    """The send button writes through the relay's own answer file, so the worker that is
    holding the excluded proposal records it as the operator's answer — matched."""
    d = aa.Decision({"Q1": answer(choice="Yes", refs=[aa.Reference("operator", "push it, as always", checked=True)])},
                    {}, "fork", [], {}, "anthropic/x")
    r = Relay(tmp_path, d, events={20: lambda rl: aw.send_proposal(CID, rl.base)})
    out = r.work(payload=json.dumps(envelope(tmp_path, text="May I push?", options=("Yes", "No"))))
    rec = r.records()[0]
    assert rec["outcome"] == "excluded" and rec["human_answer"] == "Yes" and r.answer_text() == "Yes"
    assert out["Q1"] == "excluded"


def test_a_call_is_answered_whole_or_not_at_all(tmp_path):
    """Measured live 2026-11-24: Q1 allowed and written, Q2 abstained — the relay waits for
    every key, so the agent stayed blocked 27 min, and the written Q1 would have pre-empted
    the operator's own Q1 answer. Now nothing is written unless every question is allowed.
    Q1 has no source here: with one, the call goes back to the agent (`test_auto_answer_narrowing.py`)."""
    d = aa.Decision({"Q1": answer(tier="likely", refs=[])}, {"Q2": "abstained"}, "fork", [], {}, "anthropic/x")
    r = Relay(tmp_path, d)
    out = r.work(payload=json.dumps(envelope(tmp_path, keys=("Q1", "Q2"))))
    assert out == {"Q1": "held", "Q2": "no-decision"}
    assert not list((tmp_path / "answers").glob("*")), "no answer file may be written for a partial call"
    recs = {x["key"]: x for x in r.records()}
    assert recs["Q1"]["reason"] == "another question in the same call needs you"
    assert r.forwarded, "the whole call still goes to the operator"


def test_a_call_whose_every_question_is_allowed_is_written_whole(tmp_path):
    d = aa.Decision({"Q1": answer(), "Q2": answer(choice="ORANGE")}, {}, "fork", [], {}, "anthropic/x")
    r = Relay(tmp_path, d)
    r.consume = False
    out = r.work(payload=json.dumps(envelope(tmp_path, keys=("Q1", "Q2"))))
    assert out == {"Q1": "written", "Q2": "written"}


def test_a_finished_turn_with_nothing_worth_doing_is_closed_quietly(tmp_path):
    """No post on the channel, no wake: the call is released and the session stays idle."""
    d = aa.Decision({}, {"Q1": "done: the thread is complete"}, "fork", [], {}, "anthropic/x")
    r = Relay(tmp_path, d)
    out = r.work(kind="continuation")
    assert out == {"Q1": "closed"}
    assert r.forwarded == [], "nothing goes to the channel"
    assert qr.release_path(SID, tmp_path).exists(), "the waiting call is released, so nobody waits on it"
    assert r.records()[0]["outcome"] == "closed" and r.answer_text() is None


# --------------------------------------------------------------------------- fleet-relay-teach
def _taught_repo(base: Path) -> Path:
    subprocess.run(["git", "init", "-q", str(base)], check=True)
    f = base / aa.TAUGHT_REL
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text("# Taught answers\n\n## Mehet élesbe a weboldal?\n\n"
                 "- **Question:** Mehet élesbe a weboldal?\n- **Answer:** Igen, mehet\n"
                 "- **When / why:** ha a tervezet módosítás le van ellenőrizve\n", encoding="utf-8")
    return f


def test_a_checked_taught_rule_lets_a_go_live_answer_through(tmp_path):
    """AC-10: owner 2026-11-24, „Mindig mehet" — a taught rule is the operator's answer in advance."""
    f = _taught_repo(tmp_path)
    ref = aa.Reference("file", "- **Answer:** Igen, mehet", path=str(f), decision=True, checked=True)
    d = aa.Decision({"Q1": answer(choice="Igen, mehet", refs=[ref], outward=True)}, {}, "fork")
    r = Relay(tmp_path, d)
    payload = json.dumps(envelope(tmp_path, text="Mehet élesbe a weboldal production-be?", options=("Igen, mehet", "Még ne")))
    assert r.work(payload=payload) == {"Q1": "written"} and r.answer_text() == "Igen, mehet"
    assert r.records()[0]["taught"] is True


@pytest.mark.parametrize("ref_kw", [
    {"checked": False},                       # a quote that did not check out
    {"path": "elsewhere.md"},                 # a decision quote from another file
    {"decision": False},                      # a plain file excerpt, not a decision
])
def test_only_a_checked_decision_quote_of_the_taught_file_lifts_the_exclusion(tmp_path, ref_kw):
    f = _taught_repo(tmp_path)
    (tmp_path / "elsewhere.md").write_text("- **Answer:** Igen, mehet\n")
    kw = {"path": str(f), "decision": True, "checked": True, **ref_kw}
    ref = aa.Reference("file", "- **Answer:** Igen, mehet", **kw)
    d = aa.Decision({"Q1": answer(choice="Igen, mehet", refs=[ref])}, {}, "fork")
    r = Relay(tmp_path, d, events={30: lambda rl: qr.waiting_path(SID, rl.base).unlink()})
    payload = json.dumps(envelope(tmp_path, text="Mehet élesbe a weboldal?", options=("Igen, mehet", "Még ne")))
    assert r.work(payload=payload) == {"Q1": "excluded"} and r.answer_text() is None
    assert r.records()[0]["taught"] is False


def test_a_taught_rule_never_opens_a_permission_prompt(tmp_path):
    """AC-11."""
    f = _taught_repo(tmp_path)
    ref = aa.Reference("file", "- **Answer:** Igen, mehet", path=str(f), decision=True, checked=True)
    d = aa.Decision({"Q1": answer(choice="Allow", refs=[ref])}, {}, "fork")
    r = Relay(tmp_path, d, events={30: lambda rl: qr.waiting_path(SID, rl.base).unlink()})
    payload = json.dumps(envelope(tmp_path, text="proj · s wants to run Bash: deploy", options=("Allow", "Deny")))
    assert r.work(kind="permission", payload=payload) == {"Q1": "excluded"} and r.answer_text() is None


# --------------------------------------------------------------------------- decide-only (fleet-relay-backfill D5)

def _decide_only(r: Relay, payload=None):
    world = aw.World(get=r.get, decide=lambda *a, **k: r.decision, run=r.run, wall=r.wall, sleep=r.sleep, log=r.log)
    payload = payload or json.dumps(envelope(r.base), ensure_ascii=False)
    return aw.work(payload, {qr.ENV_KIND: "ask", qr.ENV_SESSION: SID, qr.ENV_CWD: str(r.base),
                             aw.ENV_NO_FORWARD: "1"}, world)


def test_decide_only_writes_an_allowed_answer_without_posting_again(tmp_path):
    """backfill AC-11: already on the channel — decided, not re-posted, written after the window."""
    r = Relay(tmp_path, decided())
    assert _decide_only(r) == {"Q1": "written"} and r.answer_text() == "TEAL"
    assert r.forwarded == []
    assert r.records()[0]["outcome"] == "written"


def test_decide_only_never_releases_what_it_cannot_answer(tmp_path):
    """backfill AC-12: excluded → keeps waiting on the channel, no release, no post."""
    d = aa.Decision({"Q1": answer(choice="Yes")}, {}, "fork")
    r = Relay(tmp_path, d, events={30: lambda rl: qr.waiting_path(SID, rl.base).unlink()})
    payload = json.dumps(envelope(tmp_path, text="Deploy the fix to staging?", options=("Yes", "No")))
    assert _decide_only(r, payload) == {"Q1": "excluded"} and r.answer_text() is None
    assert r.forwarded == [] and not qr.release_path(SID, tmp_path).exists()


def test_decide_only_without_a_forward_command_still_does_not_release(tmp_path):
    """The no-forward branch that releases must not be reached in decide-only mode."""
    d = aa.Decision({}, {"Q1": "abstained"}, "fork")
    r = Relay(tmp_path, d, get=cfg(**{aa.KEY_FORWARD: None}),
              events={30: lambda rl: qr.waiting_path(SID, rl.base).unlink()})
    assert _decide_only(r) == {"Q1": "no-decision"}
    assert not qr.release_path(SID, tmp_path).exists()


def test_a_question_still_waiting_keeps_its_verdict_when_the_watch_ends_b251(tmp_path):
    """B-251: the watch ends at the hook's bound, the carrier keeps the question on the relay.
    The verdict and the question's text must stay readable for the board."""
    d = aa.Decision({}, {"Q1": "abstained: only the operator knows"}, "fork")
    r = Relay(tmp_path, d)          # the waiting record never goes away
    assert _decide_only(r) == {"Q1": "no-decision"}
    assert r.t - r.start >= 600, "the watch ran to its deadline"
    kept = aw.read_pending(tmp_path, CID)
    assert kept is not None and kept["questions"][0]["question"] == SECRET
    view = aw.verdict_view(r.t, tmp_path)
    assert view[CID]["outcome"] == "no-decision" and view[CID]["reason"].startswith("abstained")


def test_a_question_that_ended_still_drops_its_verdict_b251(tmp_path):
    """The other direction: once the question is gone from the relay, the record goes too."""
    d = aa.Decision({}, {"Q1": "abstained"}, "fork")
    r = Relay(tmp_path, d, events={30: lambda rl: qr.waiting_path(SID, rl.base).unlink()})
    assert _decide_only(r) == {"Q1": "no-decision"}
    assert not aw.pending_path(tmp_path, CID).exists()


def test_status_names_the_relay_command_so_the_hint_can_b236(tmp_path):
    """B-236: the panel's wiring hint needs to know whether a relay command exists."""
    from set_orch.fleet import question_relay as qr
    none = aw.status(get=lambda k, default=None: default, base=tmp_path, now=0.0)
    assert none["relay_command"] == ""
    some = aw.status(get=lambda k, default=None: {qr.KEY_COMMAND: " my-bridge "}.get(k, default),
                     base=tmp_path, now=0.0)
    assert some["relay_command"] == "my-bridge"


def test_an_auto_written_answer_names_its_writer(tmp_path):
    """B-246: an auto-written next step reached sessions as "The owner answered"; the file now
    says who wrote it, and an operator's file says nothing."""
    answers = tmp_path / "answers"
    assert aw._write_answer(answers, CID, "Q1", "TEAL") is True
    assert json.loads(qr.answer_file(answers, CID, "Q1").read_text()) == {"valasz": "TEAL", "by": "auto-answer"}
    assert qr.answer_by(answers, CID, "Q1") == "auto-answer"
    qr._write_json(qr.answer_file(answers, CID, "Q2"), {"valasz": "ORANGE"})
    assert qr.answer_by(answers, CID, "Q2") is None


# --------------------------------------------------------------------------- relay-project-never-marker

def _never_repo(base: Path, lines: str) -> None:
    _taught_repo(base)
    f = base / aa.NEVER_REL
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(lines, encoding="utf-8")


class _NoDecide(Relay):
    """A Relay whose decider must never be reached."""

    def work(self, kind="ask", payload=None):
        def boom(*a, **k):
            raise AssertionError("the decider ran on a never-auto call")
        world = aw.World(get=self.get, decide=boom, run=self.run, wall=self.wall, sleep=self.sleep, log=self.log)
        payload = payload or json.dumps(envelope(self.base), ensure_ascii=False)
        return aw.work(payload, {qr.ENV_KIND: kind, qr.ENV_SESSION: SID, qr.ENV_CWD: str(self.base)}, world)


def test_the_project_never_rule_outranks_a_taught_rule(tmp_path):
    """The taught rule would let it through (see the AC-10 test); the never file wins, before the decider."""
    _never_repo(tmp_path, "# live carrier steps\n\nelesben feltolt\n")
    r = _NoDecide(tmp_path, decided(), events={30: lambda rl: qr.waiting_path(SID, rl.base).unlink()})
    payload = json.dumps(envelope(tmp_path, text="Élesben feltöltöm a köteget? (Mehet élesbe a weboldal)",
                                  options=("Igen, mehet", "Még ne")))
    assert r.work(payload=payload) == {"Q1": "excluded"} and r.answer_text() is None
    shown = r.forwarded[0]["questions"][0]
    head, _, body = shown["question"].partition("\n\n")
    assert head == "🔴 YOU DECIDE — the auto-answer will not answer this (never auto-answered: .claude/auto-answer-never.txt:3)"
    assert body.startswith("Élesben feltöltöm") and shown["auto_answer"]["status"] == "owner"
    rec = r.records()[0]
    assert rec["outcome"] == "excluded" and rec["reason"] == "never auto-answered: .claude/auto-answer-never.txt:3"


def test_the_marker_needs_no_file(tmp_path):
    r = _NoDecide(tmp_path, decided(), events={30: lambda rl: qr.waiting_path(SID, rl.base).unlink()})
    payload = json.dumps(envelope(tmp_path, text="[no-auto] Print the labels now?", options=("Yes", "No")))
    assert r.work(payload=payload) == {"Q1": "excluded"} and r.answer_text() is None
    assert r.records()[0]["reason"] == "never auto-answered: marker [no-auto]"


def test_a_call_with_no_never_hit_is_decided_as_before(tmp_path):
    _never_repo(tmp_path, "elesben feltolt\n")
    r = Relay(tmp_path, decided())
    assert r.work() == {"Q1": "written"} and r.answer_text() == "TEAL"


def test_an_excluded_outward_step_is_marked_for_the_owner_with_the_recommendation(tmp_path):
    """auto-answer-owner-marker: an outward step the decider chose is excluded; the first line says
    the operator decides, names the exclusion, and the recommendation still follows the question."""
    d = aa.Decision({"Q1": answer(choice="Allow")}, {}, "fork")
    r = Relay(tmp_path, d, events={30: lambda rl: qr.waiting_path(SID, rl.base).unlink()})
    payload = json.dumps(envelope(tmp_path, options=("Allow", "Deny")))
    assert r.work(kind="permission", payload=payload) == {"Q1": "excluded"} and r.answer_text() is None
    shown = r.forwarded[0]["questions"][0]
    assert shown["question"].startswith("🔴 YOU DECIDE — the auto-answer will not answer this (")
    assert "Recommendation (not written automatically" in shown["question"]
    assert shown["auto_answer"]["status"] == "owner" and shown["auto_answer"]["reason"]


def test_a_long_reason_is_cut_in_the_headline():
    line = aw.headline(False, None, "x" * 500, None)
    assert line.startswith("🔴 YOU DECIDE") and len(line.split("(", 1)[1]) <= aw.HEADLINE_REASON_CHARS + 4


def test_the_pending_record_and_the_log_keep_the_deciders_reason_and_a_failed_reference(tmp_path):
    """relay-decider-citations: the board shows WHY and every citation, the failed ones too."""
    refs = [aa.Reference("operator", "the release colour is TEAL", checked=True),
            aa.Reference("file", "never quoted", path="docs/x.md", checked=False, reason="excerpt not in the file")]
    a = answer(refs=refs)
    a.note = "the operator chose TEAL for the release"
    d = aa.Decision({"Q1": a}, {}, "fork", [], {}, "anthropic/x")
    seen = {}
    r = Relay(tmp_path, d, events={5: lambda rl: seen.update(p=aw.list_pending(rl.base))})
    r.work()
    q = seen["p"][0]["questions"][0]
    assert q["note"] == "the operator chose TEAL for the release"
    assert [x["checked"] for x in q["references"]] == [True, False]
    assert q["references"][1]["reason"] == "excerpt not in the file"
    assert r.records()[0]["note"] == "the operator chose TEAL for the release"


def test_an_answer_resting_only_on_the_standing_delegation_is_proposed_not_written(tmp_path):
    """decider-source-precedence: authority first — the delegation alone never writes."""
    refs = [aa.Reference("file", "Do the in-project step, then report it.", path="~/.claude/CLAUDE.md",
                         decision=True, checked=True, delegation=True)]
    d = aa.Decision({"Q1": answer(refs=refs)}, {}, "fork", [], {}, "anthropic/x")
    r = Relay(tmp_path, d, events={30: lambda rl: qr.waiting_path(SID, rl.base).unlink()})
    out = r.work()
    assert out["Q1"] != "written" and r.answer_text() is None
    rec = r.records()[0]
    assert rec["reason"] == aa.DELEGATION_ONLY and rec["references"][0]["delegation"] is True


# --------------------------------------------------------------------------- auto-answer-owner-away
def _away(until_offset=8 * 3600, after="300"):
    start = 1_800_000_000.0
    iso = datetime.fromtimestamp(start + until_offset).isoformat()
    return cfg(**{aa.KEY_AWAY_UNTIL: iso, aa.KEY_AWAY_AFTER: after})


def _owner_only():
    return aa.Decision({}, {"Q1": "a matter of taste the operator must weigh"}, "fork", [], {}, "anthropic/x")


def test_away_defers_an_owner_only_question_after_the_wait(tmp_path):
    """Owner away: the agent is not left blocked — after the wait it is told to park the
    question for the owner and work on something else. No option is chosen for them."""
    r = Relay(tmp_path, _owner_only(), get=_away())
    out = r.work()
    assert out == {"Q1": "deferred"}
    text = r.answer_text()
    assert text.startswith("Not answered — deferred.") and "do not pick one yourself" in text
    assert "TEAL" not in text and "ORANGE" not in text, "no option is chosen"
    assert 300 <= r.t - r.start < 303, "deferred only once the 300 s wait was over"
    shown = r.forwarded[0]["questions"][0]
    assert shown["question"].startswith("🔴 YOU DECIDE") and "🌙 Owner away — unless you answer by" in shown["question"]
    assert shown["auto_answer"]["defer_at"] == r.start + 300
    rec = r.records()[0]
    assert rec["outcome"] == "deferred" and rec["choice"] is None
    by = json.loads(qr.answer_file(tmp_path / "answers", CID, "Q1").read_text())["by"]
    assert by == aw.AUTO_WRITER, "the session is not told the owner said it"


def test_away_the_owner_answering_first_wins(tmp_path):
    r = Relay(tmp_path, _owner_only(), get=_away(), human_at=120)
    assert r.work() == {"Q1": "no-decision"} and r.answer_text() == "ORANGE"
    assert r.records()[0]["human_answer"] == "ORANGE"


def test_not_away_an_owner_only_question_still_waits(tmp_path):
    """Without the switch nothing changes: no defer line, nothing written."""
    r = Relay(tmp_path, _owner_only(), events={900: lambda rl: qr.waiting_path(SID, rl.base).unlink()})
    assert r.work() == {"Q1": "no-decision"} and r.answer_text() is None
    assert "🌙" not in r.forwarded[0]["questions"][0]["question"]
    assert "defer_at" not in r.forwarded[0]["questions"][0]["auto_answer"]


def test_an_away_period_that_ended_defers_nothing(tmp_path):
    r = Relay(tmp_path, _owner_only(), get=_away(until_offset=-60),
              events={900: lambda rl: qr.waiting_path(SID, rl.base).unlink()})
    assert r.work() == {"Q1": "no-decision"} and r.answer_text() is None


def test_an_unparseable_away_value_means_not_away(tmp_path):
    get = cfg(**{aa.KEY_AWAY_UNTIL: "tomorrow morning"})
    assert aa.away_until(get, now=0) is None


def test_away_never_answers_a_permission_prompt(tmp_path):
    d = aa.Decision({"Q1": answer(choice="Allow")}, {}, "fork")
    r = Relay(tmp_path, d, get=_away(), events={900: lambda rl: qr.waiting_path(SID, rl.base).unlink()})
    payload = json.dumps(envelope(tmp_path, text="proj · s wants to run Bash: ls", options=("Allow", "Deny")))
    assert r.work(kind="permission", payload=payload) == {"Q1": "excluded"} and r.answer_text() is None


def test_away_keeps_the_project_never_rule(tmp_path):
    _never_repo(tmp_path, "release colour\n")
    r = Relay(tmp_path, decided(), get=_away(), events={900: lambda rl: qr.waiting_path(SID, rl.base).unlink()})
    assert r.work() == {"Q1": "excluded"} and r.answer_text() is None


def test_away_an_answerable_question_is_answered_as_before(tmp_path):
    r = Relay(tmp_path, decided(), get=_away())
    assert r.work() == {"Q1": "written"} and r.answer_text() == "TEAL"
    assert 60 <= r.t - r.start < 63


def test_b362_worker_writes_reason_into_answer_file_and_delivered_text(tmp_path):
    """B-362: when auto-answer writes an answer, the file carries `by: auto-answer` and `reason`,
    and the relay delivers both to the asking session."""
    ans = answer(choice="TEAL", tier="decided")
    ans.note = "operator chose teal earlier"
    d = aa.Decision({"Q1": ans}, {}, "fork")
    r = Relay(tmp_path, d)
    assert r.work() == {"Q1": "written"}
    data = json.loads(qr.answer_file(tmp_path / "answers", CID, "Q1").read_text())
    assert data["by"] == aw.AUTO_WRITER
    assert "decided" in data["reason"] and "rationale: operator chose teal earlier" in data["reason"]
    # WARNING 6: home path and username slug are scrubbed from reason
    home = str(Path.home())
    ans2 = answer(choice="TEAL", tier="decided")
    ans2.note = f"see {home}/docs/notes.md and {home.replace('/', '-')}-proj"
    scrubbed = aw._answer_reason(ans2, str(tmp_path))
    assert home not in scrubbed and home.replace("/", "-") not in scrubbed
    sources = qr.collect_sources(tmp_path / "answers", CID, 1)
    delivered = qr.answer_output({"questions": [{"question": "Colour?", "options": []}]},
                                 [data["valasz"]], sources)["hookSpecificOutput"]["updatedInput"]["answers"]["Colour?"]
    assert "[via auto-answer — " in delivered and "operator chose teal earlier" in delivered


@pytest.mark.parametrize("qtext", [
    "This is a change of contract (the owner's call): keep cap slot or release on desk end?",
    "This is the owner\u2019s call: which default?",
    "Should we change the contract for bounded desk autostart?",
    "Should we change the rules for this?",
    "Approve these rule changes?",
    "Approve these contract changes?",
    "Are we changing the contract here?",
    "Proceed with updating the policy?",
    "Should we change the API contract?",
    "Should we loosen the leak gate rule for private dictations?",
    "Your call: keep or drop?",
    "The owner should decide whether to allow this.",
    "Ez tulajdonosi döntés: módosítsuk a szabályt?",
    "Változtassunk a szabályon?",
])
def test_b362_owner_decision_or_contract_rule_change_is_forwarded_not_written(tmp_path, qtext):
    """B-362: a question stating the decision is the owner's own (or a contract/rule change)
    must be excluded and forwarded even when the model picks a non-consent multiple-choice option."""
    d = aa.Decision({"Q1": answer(choice="Option A — release slot", tier="decided")}, {}, "fork")
    payload = json.dumps(envelope(tmp_path, text=qtext, options=("Option A — release slot", "Option B — keep")))
    r = Relay(tmp_path, d, events={900: lambda rl: qr.waiting_path(SID, rl.base).unlink()})
    assert r.work(payload=payload) == {"Q1": "excluded"}
    assert r.answer_text() is None
    assert r.records()[0]["reason"] == "owner decision required"


@pytest.mark.parametrize("qtext", [
    "Write a summary for the owner?",
    "Should we follow the existing rule?",
])
def test_b362_harmless_owner_or_rule_mentions_are_not_excluded(qtext):
    """WARNING 8: harmless phrases mentioning 'for the owner' or 'existing rule' stay allowed."""
    q = aa.Question(key="Q1", text=qtext, options=["Yes", "No"])
    assert aa.exclusion(aa.KIND_ASK, q, "Yes", False) is None




def test_away_a_finished_turn_is_woken_toward_its_goal(tmp_path):
    refs = [aa.Reference("file", "Do the in-project step, then report it.", path="~/.claude/CLAUDE.md",
                         decision=True, checked=True, delegation=True)]
    d = aa.Decision({"Q1": answer(choice=aa.KEEP_GOING if hasattr(aa, "KEEP_GOING") else "Keep going",
                                  refs=refs)}, {}, "fork", [], {}, "anthropic/x")
    r = Relay(tmp_path, d, get=_away())
    assert r.work(kind="continuation") == {"Q1": "deferred"}
    assert r.answer_text().startswith("The owner is away until") and "Re-check the goal" in r.answer_text()


def test_away_a_finished_turn_with_nothing_worth_doing_still_closes_quietly(tmp_path):
    d = aa.Decision({}, {"Q1": "done: the thread is complete"}, "fork", [], {}, "anthropic/x")
    r = Relay(tmp_path, d, get=_away())
    assert r.work(kind="continuation") == {"Q1": "closed"} and r.forwarded == []


# --------------------------------------------------------------------------- B-323

def test_switch_off_keeps_the_question_for_the_board_b323(tmp_path):
    """Measured 2026-12-05: on the off path no record was written, so the board showed "the
    decider has no record of this call" with no text and no buttons. The record now holds the
    text and the options, and no verdict."""
    payload = json.dumps(envelope(tmp_path, text="Ship it?", options=("Yes", "No"), keys=("Q1", "Q2")),
                         ensure_ascii=False)
    code = aw.outbound(payload, get=cfg(**{aa.KEY_ENABLED: "false"}),
                       environ={qr.ENV_KIND: "ask", qr.ENV_SESSION: SID, qr.ENV_CWD: "/x"},
                       run=lambda c, p, env=None: 0, spawn=lambda *a: pytest.fail("no worker while off"))
    rec = aw.read_pending(tmp_path, CID)
    assert code == 0 and rec is not None
    assert [(q["key"], q["question"], q["options"], q["outcome"]) for q in rec["questions"]] == [
        ("Q1", "Ship it?", ["Yes", "No"], aw.OUT_OFF), ("Q2", "Ship it?", ["Yes", "No"], aw.OUT_OFF)]
    assert rec["questions"][0]["reason"] == "the auto-answer is off" and "choice" not in rec["questions"][0]


def test_an_agent_that_is_off_keeps_its_question_too_but_a_permission_does_not_b323(tmp_path):
    payload = json.dumps(envelope(tmp_path), ensure_ascii=False)
    aw.outbound(payload, get=cfg(), environ={qr.ENV_KIND: "ask", qr.ENV_SESSION: SID, qr.ENV_CWD: "/x"},
                run=lambda c, p, env=None: 0, spawn=lambda *a: pytest.fail("off for this agent"),
                opted_out=lambda sid: "label:planner")
    assert aw.read_pending(tmp_path, CID)["questions"][0]["reason"] == "the auto-answer is off for this agent"
    other = tmp_path / "perm"
    aw.outbound(json.dumps(envelope(other), ensure_ascii=False), get=cfg(**{aa.KEY_ENABLED: "false"}),
                environ={qr.ENV_KIND: "permission", qr.ENV_SESSION: SID, qr.ENV_CWD: "/x"},
                run=lambda c, p, env=None: 0, spawn=lambda *a: pytest.fail("off"))
    assert aw.read_pending(other, CID) is None
