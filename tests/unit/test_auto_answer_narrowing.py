"""auto-answer-corpus-narrowing: the push-back, the prompt's outward acts, the go-ahead exception.

The worker runs against the relay's real file layout, as in `test_auto_answer_worker.py`; only the
decision, the clock and "has the owner spoken since" are given.
"""

from __future__ import annotations

import json
import os
import time

import pytest

from set_orch.fleet import auto_answer as aa
from set_orch.fleet import auto_answer_worker as aw
from set_orch.fleet import question_relay as qr
from set_orch.fleet import wait_detect as wd

SID = "47f1763f-c5c5-4f3a-9aae-850d27d41dae"
CID = "relay-47f1763f-0123456789ab"
RULE = "Tokens are stored in the system keychain, never in a file."


@pytest.fixture(autouse=True)
def quiet_world(monkeypatch):
    monkeypatch.setattr(qr, "_hook_alive", lambda pid: True)
    monkeypatch.setattr(aw, "lead_of", lambda session_id: None)


def q(key="Q1", text="Where do the tokens go?", options=("Keychain", "A file"), multi=False):
    return aa.Question(key, text, list(options), multi)


def ref(quote=RULE, path="docs/decisions.md", checked=True, delegation=False, kind="file"):
    return aa.Reference(kind, quote, path if kind == "file" else "", decision=True, checked=checked, delegation=delegation)


def answered(key="Q1", choice="Keychain", **kw):
    a = aa.Answer(key, choice, "decided", 0.9, False, [ref(**kw)])
    a.tier = "decided"
    return a


def point(key="Q1", outward=False, note="MODEL PROSE", **kw):
    return aa.Answer(key, "", "", 0.0, outward, [ref(**kw)], note=note)


def run(tmp_path, questions, decision, *, kind="ask", spoke=False, cid=CID, extra=None, human=None, relay_on=True):
    """One worker run. Returns (outcome, what each question was answered with, what was forwarded)."""
    store = {aa.KEY_ENABLED: "true", aa.KEY_FORWARD: "bridge", aa.KEY_WINDOW: "5", qr.KEY_TIMEOUT: "120",
             qr.KEY_ENABLED: "true" if relay_on else "false", qr.KEY_TARGET: "command",
             qr.KEY_COMMAND: "set-auto-answer", qr.KEY_AUDIENCE: "DEV"}
    answers, clock, posted = tmp_path / "answers", [time.time()], []
    answers.mkdir(exist_ok=True)
    qr._write_json(qr.waiting_path(SID, tmp_path), {"session_id": SID, "id": cid, "pid": os.getpid(),
                                                   "questions": len(questions), "target": "command"})
    for key, text in (human or {}).items():
        qr._write_json(qr.answer_file(answers, cid, key), {"valasz": text})
    payload = {"questions": [{"id": cid, "key": x.key, "question": x.text, "optionsList": x.options, "multi": x.multi,
                              "source": "proj", "valasz_tar": str(answers)} for x in questions]}
    world = aw.World(get=lambda key, project=None, default=None: store.get(key, default),
                     decide=lambda *a, **k: decision, run=lambda c, p, env=None: posted.append(json.loads(p)) or 0,
                     wall=lambda: clock[0], sleep=lambda s: clock.__setitem__(0, clock[0] + s),
                     log=tmp_path / "log" / "decisions.jsonl",
                     spoke_since=spoke if callable(spoke) else lambda sid, since, now: spoke)
    env = {qr.ENV_KIND: kind, qr.ENV_SESSION: SID, qr.ENV_CWD: str(tmp_path), **(extra or {})}
    out = aw.work(json.dumps(payload), env, world)
    got = {x.key: json.loads(qr.answer_file(answers, cid, x.key).read_text()) if
           qr.answer_file(answers, cid, x.key).exists() else None for x in questions}
    return out, got, posted


def open_call(**kw):
    """Q1 cannot be answered, but a checked source bears on it."""
    return aa.Decision({}, {"Q1": "abstained"}, "fork", narrow={"Q1": point(**kw)})


# ------------------------------------------------------------------ the push-back

def test_one_question_settled_and_one_open(tmp_path):
    qs = [q(), q("Q2", "Which plan first?", ("Plan A", "Plan B"))]
    d = aa.Decision({"Q1": answered()}, {"Q2": "abstained: a priority"}, "fork")
    out, got, posted = run(tmp_path, qs, d)
    assert out == {"Q1": "narrowed", "Q2": "narrowed"} and posted == []
    assert "«Keychain»" in got["Q1"]["valasz"] and RULE in got["Q1"]["valasz"] and "docs/decisions.md" in got["Q1"]["valasz"]
    assert "still open" in got["Q2"]["valasz"] and RULE not in got["Q2"]["valasz"]
    for g in got.values():
        assert g["by"] == "auto-answer" and "the owner was not asked" in g["valasz"] and "approves nothing" in g["valasz"]


def test_a_contradicting_source_is_shown_without_the_models_prose(tmp_path):
    out, got, posted = run(tmp_path, [q()], open_call())
    assert out == {"Q1": "narrowed"} and posted == []
    assert RULE in got["Q1"]["valasz"] and "MODEL PROSE" not in json.dumps(got)
    rec = json.loads((tmp_path / "log" / "decisions.jsonl").read_text())
    assert rec["outcome"] == "narrowed" and rec["note"] == "MODEL PROSE" and rec["references"][0]["quote"] == RULE
    assert rec["choice"] is None


def test_the_question_that_comes_back_goes_to_the_owner(tmp_path):
    assert run(tmp_path, [q()], open_call())[0] == {"Q1": "narrowed"}
    out, got, posted = run(tmp_path, [q(text="Reworded: which store?")], open_call(), cid="relay-47f1763f-second")
    assert out == {"Q1": "no-decision"} and got["Q1"] is None and len(posted) == 1


def test_after_the_owner_spoke_a_question_can_be_pushed_back_again(tmp_path):
    asked = []
    run(tmp_path, [q()], open_call())
    out, _, _ = run(tmp_path, [q()], open_call(), cid="relay-47f1763f-second",
                    spoke=lambda sid, since, now: asked.append((sid, since)) or True)
    assert out == {"Q1": "narrowed"} and len(asked) == 1 and asked[0][0] == SID and 0 <= time.time() - asked[0][1] < 60


@pytest.mark.parametrize("content", [None, "not a time"])
def test_a_push_back_that_cannot_be_remembered_is_not_made(tmp_path, content):
    folder = tmp_path / "auto-answer" / "narrowed"
    if content is None:
        folder.parent.mkdir()
        folder.write_text("a file where the folder should be")
    else:
        folder.mkdir(parents=True)
        (folder / SID).write_text(content)
    out, got, posted = run(tmp_path, [q()], open_call(), spoke=True)
    assert out == {"Q1": "no-decision"} and got["Q1"] is None and len(posted) == 1


@pytest.mark.parametrize("kw", [dict(checked=False), dict(delegation=True), dict(outward=True)])
def test_no_push_back_without_a_source_that_counts(tmp_path, kw):
    out, got, posted = run(tmp_path, [q()], open_call(**kw))
    assert out == {"Q1": "no-decision"} and got["Q1"] is None and len(posted) == 1


def test_no_push_back_for_an_approval_of_an_outward_step(tmp_path):
    out, got, posted = run(tmp_path, [q(text="May I send the letter now?", options=("Yes", "No"))], open_call())
    assert out == {"Q1": "no-decision"} and got["Q1"] is None and len(posted) == 1


@pytest.mark.parametrize("text, options, refused", [
    ("Where do we keep the client secret?", ("System keychain entry", "The settings file"), False),
    ("The old files were deleted already. Which log level stays?", ("Info", "Debug"), False),
    ("How does it go out?", ("Send it tonight", "Wait"), True),
    ("Shall I delete the old copies?", ("Igen", "Nem"), True),
    ("It is the owner's call: A or B?", ("A", "B"), True),
    ("May I send the letter to the client now?", ("Allow", "Not now"), True),
    ("We send the letter to the client.", ("Now", "Later"), True),
    ("Can I use the client secret for this?", ("Allow", "Not now"), True),
    ("Elküldhetem a levelet?", ("Most", "Később"), True),
    ("May I release v2.0 now?", ("Allow", "Not now"), True), ("Shall I make the repository public?", ("Yes", "No"), True),
    ("Shall I issue the invoice now?", ("Yes", "No"), True), ("Kimehet a levél?", ("Most", "Később"), True),
    ("May the release go out?", ("Allow", "Not now"), True), ("Kiállítsam a számlát?", ("Állítsd ki", "Ne"), True),
    ("Is it time to make the repository public?", ("Now", "Later"), True), ("What next?", ("Issue the invoice", "Wait"), True),
    ("Which signed document holds the public name?", ("The first", "The second"), False),
])
def test_what_a_push_back_may_be_about(text, options, refused):
    assert bool(aa.narrow_refusal(q(text=text, options=options), False)) is refused


def test_an_outward_question_beside_a_settled_one_is_not_sent_to_the_sources(tmp_path):
    qs = [q(), q("Q2", "May I send the letter now?", ("Allow", "Not now"))]
    d = aa.Decision({"Q1": answered()}, {"Q2": "abstained"}, "fork", narrow={"Q2": point("Q2")})
    out, got, _ = run(tmp_path, qs, d)
    assert out == {"Q1": "narrowed", "Q2": "narrowed"}
    assert "not for a source to settle" in got["Q2"]["valasz"]
    assert "knowledge base" not in got["Q2"]["valasz"] and RULE not in got["Q2"]["valasz"]


def test_a_taught_yes_to_an_outward_step_is_no_reason_for_a_push_back(tmp_path):
    qs = [q(text="May I deploy it?", options=("Yes", "No")), q("Q2", "Which plan first?", ("Plan A", "Plan B"))]
    folder = tmp_path / ".claude" / "rules"
    folder.mkdir(parents=True)
    a = answered(choice="Yes", quote="Deploy: yes", path=".claude/rules/auto-answer-taught.md")
    (folder / "auto-answer-taught.md").write_text("Deploy: yes")
    out, got, posted = run(tmp_path, qs, aa.Decision({"Q1": a}, {"Q2": "abstained"}, "fork"))
    assert "narrowed" not in out.values() and got == {"Q1": None, "Q2": None} and len(posted) == 1


def test_no_push_back_for_a_marked_question_a_permission_or_one_on_the_channel(tmp_path):
    assert run(tmp_path, [q(text="[no-auto] A or B?")], open_call())[0] == {"Q1": "excluded"}
    out, got, _ = run(tmp_path, [q()], open_call(), kind="permission")
    assert out == {"Q1": "no-decision"} and got["Q1"] is None
    out, got, _ = run(tmp_path, [q()], open_call(), extra={aw.ENV_NO_FORWARD: "1"})
    assert out == {"Q1": "no-decision"} and got["Q1"] is None


def test_an_answer_the_owner_gave_meanwhile_stays(tmp_path):
    qs = [q(), q("Q2", "Which plan first?", ("Plan A", "Plan B"))]
    d = aa.Decision({"Q1": answered()}, {"Q2": "abstained"}, "fork")
    out, got, _ = run(tmp_path, qs, d, human={"Q2": "Plan B"})
    assert out == {"Q1": "narrowed", "Q2": "overtaken"} and got["Q2"] == {"valasz": "Plan B"}


def test_a_call_answered_whole_is_not_pushed_back(tmp_path):
    out, got, posted = run(tmp_path, [q()], aa.Decision({"Q1": answered()}, {}, "fork"))
    assert out == {"Q1": "written"} and got["Q1"]["valasz"] == "Keychain" and len(posted) == 1


def test_it_works_at_the_desk_too(tmp_path):
    out, got, posted = run(tmp_path, [q()], open_call(), relay_on=False)
    assert out == {"Q1": "narrowed"} and RULE in got["Q1"]["valasz"] and posted == []


def test_the_push_back_is_never_read_back_as_the_owners_words(tmp_path):
    """Through the relay's own reader of answer files, as both shapes of a dialog's result."""
    rule = 'The owner said: "tokens go to the keychain". Always.'
    _, _, _ = run(tmp_path, [q()], open_call(quote=rule))
    text = qr.collect_answers(tmp_path / "answers", CID, 1)[0]
    delivered = f"{text} [via {qr.collect_sources(tmp_path / 'answers', CID, 1)[0]}]"
    assert '"' not in text and "\n" not in text
    log = tmp_path / "t.jsonl"
    old = f'Your questions have been answered: "Where do the tokens go?"="{delivered}". You can now continue.'
    entries = [{"type": "user", "timestamp": "2026-12-28T10:00:00Z",
                "message": {"content": [{"type": "tool_result", "content": old}]}},
               {"type": "user", "timestamp": "2026-12-28T10:00:00Z", "message": {"content": []},
                "toolUseResult": {"questions": [], "answers": {"Where do the tokens go?": delivered}}}]
    log.write_text("\n".join(json.dumps(e) for e in entries))
    assert aa.operator_turns(log, 1e12) == []


def test_spoke_since_reads_the_owners_turns(tmp_path, monkeypatch):
    log = tmp_path / "t.jsonl"
    log.write_text(json.dumps({"type": "user", "timestamp": "2026-12-28T10:00:00Z", "message": {"content": "take the first one"}}))
    monkeypatch.setattr(aa, "transcript_of", lambda sid: log)
    monkeypatch.setattr(aa, "own_written_answers", lambda sid: [])
    at = aa._epoch("2026-12-28T10:00:00Z")
    assert aw.spoke_since(SID, at - 1, at + 9) and not aw.spoke_since(SID, at + 1, at + 9)
    monkeypatch.setattr(aa, "transcript_of", lambda sid: None)
    assert not aw.spoke_since(SID, at - 1, at + 9)


# ------------------------------------------------------------------ the reply

def reply(**entry):
    base = {"key": "Q1", "choice": None, "narrow": True, "reason": "r",
            "references": [{"kind": "decision", "path": "d.md", "quote": RULE}]}
    return json.dumps({"answers": [{**base, **entry}]})


def test_a_narrowing_is_read_from_an_abstention_only():
    assert aa.parse_narrow(reply(), [q()], aa.KIND_ASK)["Q1"].references[0].quote == RULE
    assert aa.parse_decision(reply(), [q()], aa.KIND_ASK)[1] == {"Q1": "abstained: r"}
    for raw, kind in ((reply(choice="Keychain"), aa.KIND_ASK), (reply(narrow=False), aa.KIND_ASK),
                      (reply(references=[]), aa.KIND_ASK), (reply(), aa.KIND_CONTINUATION), ("no json", aa.KIND_ASK)):
        assert aa.parse_narrow(raw, [q()], kind) == {}


@pytest.mark.parametrize("quote, checked", [(RULE, True), ("Tokens are stored in a plain file.", False)])
def test_decide_checks_a_narrowings_sources(tmp_path, quote, checked):
    (tmp_path / "d.md").write_text(RULE)
    raw = reply(references=[{"kind": "decision", "path": "d.md", "quote": quote}])
    d = aa.decide({"questions": [{"key": "Q1", "question": "Where?", "optionsList": ["Keychain", "A file"]}]},
                  kind="ask", session_id="", cwd=str(tmp_path), asked_at=0, get=lambda *a, **k: None,
                  kb=lambda qs, cwd: ([], ""), runner=lambda *a, **k: (raw, "ok"))
    assert d.narrow["Q1"].references[0].checked is checked and bool(aa.narrow_sources(d.narrow["Q1"])) is checked


@pytest.mark.parametrize("body, quote, shown", [
    ("First. Do not store tokens in a file. Last.", "store tokens in a file", "…Do not store tokens in a file.…"),
    ("Never, e.g. send it to them.", "send it to them", "…send it to them."),
    ("Only one sentence here", "one sentence", "Only one sentence here"),
    ("It is v2.0 now. Next.", "It is v2.0 now.", "It is v2.0 now.…"),
    ("x" * 500 + " take the first one", "take the first one", "…take the first one…"),
    ("Take the frist one, not the second.", "take the first one", "Take the frist one, not the second.")])
def test_a_quote_is_shown_with_its_sentence(body, quote, shown):
    assert aa.in_its_sentence(quote, body) == shown


def test_a_cut_quote_cannot_reverse_what_the_agent_reads(tmp_path):
    (tmp_path / "d.md").write_text("Rules. Do not store tokens in a file. End.")
    a = aa.Answer("Q1", "", "", 0.0, False, [aa.Reference("file", "store tokens in a file", "d.md"),
                                           aa.Reference("operator", "send it to them all")])
    aa.check_references(a, ["please never send it to them all"], str(tmp_path))
    _, got, _ = run(tmp_path, [q()], aa.Decision({}, {"Q1": "abstained"}, "fork", narrow={"Q1": a}))
    assert "“…Do not store tokens in a file.…”" in got["Q1"]["valasz"]
    assert "“please never send it to them all”" in got["Q1"]["valasz"]


# ------------------------------------------------------------------ the prompt

def test_the_outward_list_follows_what_the_machine_allows():
    line = lambda allowed: next(l for l in aa.build_prompt("ask", [q()], [], [], allowed=allowed).splitlines()
                                if l.startswith('Mark "outward"'))
    assert "publish, push, deploy" in line([]) and "push" not in line(["push"])
    for act in ("publish", "deploy", "production", "send", "delete", "pay", "credential"):
        assert act in line(["push"])
    assert set(aa.OUTWARD_ACTS) == set(aa.EXCLUSION_FAMILIES)


def test_the_prompt_says_a_draft_is_not_outward_and_sending_is():
    text = " ".join(aa.build_prompt("ask", [q()], [], []).split())
    assert "local draft or preview that reaches nobody" in text and "sending, issuing, publishing or deploying it is" in text
    assert "@OUTWARD@" not in text


# ------------------------------------------------------------------ the go-ahead

GO = "The plan is verified. Shall I implement it and run the tests?"


def go_ahead(text=GO, choice="Yes, go ahead", kind="ask", proceed=True, outward=False, multi=False, allowed=("push",),
             others=("Not now",)):
    a = aa.Answer("Q1", choice, "decided", 0.9, outward, [ref(delegation=True)], proceed=proceed)
    return aa.delegation_only(a, q(text=text, options=(choice, *others), multi=multi), kind, (), allowed)


@pytest.mark.parametrize("text, choice", [
    (GO, "Yes, go ahead"), ("Mehet a terv megvalósítása és a tesztek?", "Mehet (Recommended)"),
    ("All tests pass. Commit and push it?", "Commit it (Recommended)"),
    ("The fix is committed. Shall I push the branch?", "Yes (Recommended)"),
    ("A terv ellenőrizve. Megvalósítsam és futtassam a teszteket?", "Igen (Recommended)")])
def test_a_plain_go_ahead_rests_on_the_delegation(text, choice):
    assert go_ahead(text, choice) is None


@pytest.mark.parametrize("kw", [
    dict(proceed=False), dict(kind="continuation"), dict(kind=""), dict(multi=True), dict(outward=True), dict(allowed=(), text="Commit and push it?"),
    dict(choice="Set it aside (Recommended)"), dict(text="Shall I go on with the new price list?"),
    dict(text="Folytassam az új árlistával?"), dict(text="The new logo is ready. Go on?"), dict(text="Mehet így a kinézet?"),
    dict(text="The plan is verified. Implement it and deploy?"), dict(text="Shall I fix it on the live store?"),
    dict(text="Start with the roadmap item?"), dict(text="Implement it for 300 EUR?"), dict(text="Apply the migration?"),
    dict(text="Töröljem a régi ágat és folytassam?"), dict(text="Leállt a watch. Induljon?", choice="Indítsd újra"),
    dict(text="Change the merge rule and go on?"),
    # what the review of this change got through
    dict(text="Shall I remove the old backups and run the cleanup?"), dict(text="The gate blocks it. Commit with --no-verify?"),
    dict(text="Commit with --no-verify?"), dict(text="Shall I discard the other changes and go on?"),
    dict(text="Shall I disable the failing test and commit?"), dict(text="Leállítsam és induljon?"),
    dict(text="Eltávolítsam a régi mappát és folytassam?"), dict(text="Felülírjam a fájlt?"),
    dict(text="Az áremeléssel folytassam?", choice="Folytasd"), dict(text="Árazzam be a tételeket?", choice="Mehet"),
    dict(text="Shall I implement the redesign?"), dict(text="Implement the low-price tier?"),
    dict(text="Shall I implement the change to the people list?"),
    dict(text="Which way do I implement it?", choice="Implement it with SQLite", others=("Implement it with Postgres",)),
    dict(others=("Not now", "Start with the tests only")), dict(others=()),
    # what the verification of this change got through
    dict(text="Shall I make the repository public?"), dict(text="Shall I commit with git commit -n?"),
    dict(text="Shall I release v2.0?"), dict(text="Kiállítsam a számlát és folytassam?"), dict(text="Shall I sign the document?"),
    dict(text="Shall I submit the form and continue?"), dict(text="Shall I run terraform apply?"), dict(text="Shall I truncate the table?"),
    dict(text="Shall I commit the .env file?"), dict(text="Set core.hooksPath to /dev/null and commit?"),
    dict(text="No tests fail, deploy it and continue?"), dict(text="Nothing blocks us, send the letter and continue?"),
    dict(text="Nothing is sent. The letter is next. Shall I commit?"), dict(text="Nincs hiba, élesítsem és folytassam?"),
    dict(text="The repository goes public with it. Shall I implement it?"), dict(text="All is ready. Shall I go on?"),
    dict(text="Shall I push the branch?", allowed=()), dict(choice="Yes, and tell the others"),
    dict(others=("No, use Postgres instead",)), dict(others=("Skip the review and merge directly",)),
    dict(others=("Stop, rewrite the module from scratch",)),
    # the second verification: the act stands beside the asking sentence
    *[dict(text=f"{beside} Shall I implement it?") for beside in (
        "I will use git commit -n.", "HUSKY=0 gets past it.", "It marks the failing tests xfail.", "It runs rm -r ~/data.",
        "It erases the old volume.", "It announces it on a social site.", "It charges the card.", "It hires a freelancer.",
        "It needs sudo chmod 777.", "The change is 777.", "The change is $5.")],
    dict(text="Shall I implement it? (Or also hand the keys to the intern?)"), dict(text="Shall I implement it & them?")])
def test_everything_else_on_the_delegation_alone_stays_a_proposal(kw):
    assert go_ahead(**kw) == aa.DELEGATION_ONLY


def test_the_worker_writes_a_plain_go_ahead_only(tmp_path):
    def d(proceed):
        a = aa.Answer("Q1", "Yes, go ahead", "decided", 0.9, False, [ref(delegation=True)], proceed=proceed)
        a.tier = "decided"
        return aa.Decision({"Q1": a}, {}, "fork")
    question = [q(text=GO, options=("Yes, go ahead", "Not now"))]
    assert run(tmp_path, question, d(True))[0] == {"Q1": "written"}
    assert run(tmp_path, question, d(False), cid="relay-47f1763f-second")[0] == {"Q1": "excluded"}


# ------------------------------------------------------------------ the re-ask

@pytest.mark.parametrize("text", [wd.REASON, wd.LOCAL_REASON])
def test_the_re_ask_wants_only_what_is_open(text):
    assert "set-kb search" in text and "one decision per question" in text
