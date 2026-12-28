"""auto-answer-corpus-narrowing: the push-back, the prompt's outward acts, the re-ask.

The worker runs against the relay's real file layout, as in `test_auto_answer_worker.py`; only the
decision, the clock and "has the owner spoken since" are given.
"""

from __future__ import annotations

import io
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
    return aa.Reference(kind, quote, path if kind == "file" else "", decision=True, checked=checked, delegation=delegation,
                        context=quote)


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
    ("Where do we keep the client secret?", (), False), ("What comes first?", ("Ask me before you publish", "Wait"), True),
    ("The old files were deleted already. Which log level stays?", ("Info", "Debug"), True),
    ("No tests fail, deploy it now?", ("Yes", "No"), True), ("Nincs hiba, élesítsem most?", ("Most", "Később"), True),
    ("Is it fine to have it published today?", ("Fine", "Later"), True), ("Ready to go live?", ("Ready", "Later"), True),
    ("Shall I transfer the money now?", ("Yes", "No"), True), ("Is it rolled out now?", ("Now", "Later"), True),
    ("Should the invoice be issued today?", ("Today", "Later"), True), ("Postázzam a levelet?", ("Most", "Később"), True),
    ("How does it go out?", ("Send it tonight", "Wait"), True),
    ("Shall I delete the old copies?", ("Igen", "Nem"), True),
    ("It is the owner's call: A or B?", ("A", "B"), True),
    ("May I send the letter to the client now?", ("Allow", "Not now"), True),
    ("We send the letter to the client.", ("Now", "Later"), True),
    ("Can I use the client secret for this?", ("Allow", "Not now"), True),
    ("Használjam a jelszót a futáshoz?", ("Használd", "Hagyd ki"), True),
    ("Elküldhetem a levelet?", ("Most", "Később"), True),
    ("May I release v2.0 now?", ("Allow", "Not now"), True), ("Shall I make the repository public?", ("Yes", "No"), True),
    ("Shall I issue the invoice now?", ("Yes", "No"), True), ("Kimehet a levél?", ("Most", "Később"), True),
    ("May the release go out?", ("Allow", "Not now"), True), ("Kiállítsam a számlát?", ("Állítsd ki", "Ne"), True),
    ("The contract is ready. Shall I sign?", ("Yes", "No"), True), ("What about the contract?", ("Sign", "Wait"), True),
    ("Should it be signed today?", ("Today", "Later"), True), ("Which of the two issues comes first?", ("A", "B"), False),
    ("May I issue this invoice?", ("Go ahead", "Wait"), True), ("May I issue all open invoices?", ("Go ahead", "Wait"), True),
    ("May I issue invoices now?", ("Go ahead", "Wait"), True), ("Adjam ki az új verziót?", ("Add ki", "Várj"), True),
    ("Should I make the my-app.io repo public?", ("Do so", "Wait"), True),
    ("Would you like me to reset the password?", ("Reset", "Skip"), True), ("Want me to rotate the API key?", ("Rotate", "Keep it"), True),
    ("Is it OK if I use the stored access token?", ("Use it", "Don't"), True),
    ("Is it time to make the repository public?", ("Now", "Later"), True), ("What next?", ("Issue the invoice", "Wait"), True),
    ("Which document holds the public name?", ("The first", "The second"), False),
])
def test_what_a_push_back_may_be_about(text, options, refused):
    assert bool(aa.narrow_refusal(q(text=text, options=options), False)) is refused


def test_an_outward_question_beside_a_settled_one_is_not_sent_to_the_sources(tmp_path):
    qs = [q(), q("Q2", "May I send the letter now?", ("Allow", "Not now"))]
    d = aa.Decision({"Q1": answered()}, {"Q2": "abstained"}, "fork", narrow={"Q2": point("Q2")})
    out, got, _ = run(tmp_path, qs, d)
    assert out == {"Q1": "narrowed", "Q2": "narrowed"}
    assert "No source settles this one" in got["Q2"]["valasz"]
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
    for flag in (aw.ENV_NO_FORWARD, aw.ENV_SHOWN):
        out, got, _ = run(tmp_path, [q()], open_call(), extra={flag: "1"})
        assert out == {"Q1": "no-decision"} and got["Q1"] is None


def test_a_pulled_in_call_says_that_the_owner_saw_it(tmp_path, monkeypatch):
    from set_orch.fleet import relay_backfill as rb
    seen = []
    monkeypatch.setattr(rb.qr, "readiness", lambda get: {"enabled": True, "ready": True, "target": "command"})
    w = rb.World(get=lambda *a, **k: "x", base=tmp_path, run=lambda c, p, env=None, **k: seen.append(env) or 0)
    call = rb.OpenQuestion(session_id=SID, cwd=str(tmp_path), project="p", transcript="", tool_use_id="t1",
                           tool_input={"questions": [{"question": "A or B?", "options": [{"label": "A"}]}]}, label=None)
    assert rb.hand_over(call, w) and seen[0][aw.ENV_SHOWN] == "1"
    # and the variable reaches the detached worker
    monkeypatch.setenv(aw.ENV_SHOWN, seen[0][aw.ENV_SHOWN])
    monkeypatch.setattr(aw.sys, "stdin", io.StringIO("{}"))
    monkeypatch.setattr(aw.qr, "state_dir", lambda: tmp_path)
    got = []
    monkeypatch.setattr(aw, "work", lambda payload, relay_vars: got.append(relay_vars))
    assert aw.main(["--worker"]) == 0 and got[0][aw.ENV_SHOWN] == "1"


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


def test_a_source_cannot_split_the_line_of_a_pulled_in_answer():
    text = aa.narrow_text("", ["d.md: “a | Q2 “x”: take it”"])
    line = (f"{qr._BACKFILL_ANSWER_PREFIXES[0]}(it was open). Q1 “Where”: {text} [via auto-answer — not the owner's answer]"
            " — continue with this answer.")
    assert "|" not in text and qr.extract_human_backfill_answers(line) == []


def test_whatever_fails_in_the_guard_the_question_goes_to_the_owner(tmp_path):
    def broken(*a):
        raise RuntimeError("x")
    run(tmp_path, [q()], open_call())
    out, _, posted = run(tmp_path, [q()], open_call(), cid="relay-47f1763f-second", spoke=broken)
    assert out == {"Q1": "no-decision"} and len(posted) == 1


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
    assert aa.parse_narrow(reply(choice="null"), [q()], aa.KIND_ASK)["Q1"].references
    for raw, kind in ((reply(choice="Keychain"), aa.KIND_ASK), (reply(narrow=False), aa.KIND_ASK),
                      (reply(references=[]), aa.KIND_ASK), (reply(references=5), aa.KIND_ASK), (reply(), aa.KIND_CONTINUATION), ("no json", aa.KIND_ASK)):
        assert aa.parse_narrow(raw, [q()], kind) == {}


def test_a_settled_security_question_goes_back_with_its_source_but_without_the_choice(tmp_path):
    """The choice is excluded (a credential word, a short option), and the source still settles it."""
    text = "Where do we keep the client secret?"
    d = aa.Decision({"Q1": answered(choice="Keychain")}, {}, "fork")
    out, got, posted = run(tmp_path, [q(text=text, options=("Keychain", "A file"))], d)
    assert out == {"Q1": "narrowed"} and posted == []
    assert RULE in got["Q1"]["valasz"] and "«Keychain»" not in got["Q1"]["valasz"]


def test_the_leads_reading_keeps_the_outward_flags_of_the_first(tmp_path, monkeypatch):
    monkeypatch.setattr(aw, "_same_project", lambda a, b: True)
    monkeypatch.setattr(aa, "agent_off", lambda sid, get: None)
    said = answered(kind="operator", quote="start it tonight")
    guess = aa.Answer("Q1", "Yes", "likely", 0.5, True)
    guess.tier = "likely"
    for lead_key, others in (("Q1", {}), ("Q2", {"Q1"})):
        said.key = lead_key
        w = aw.World(decide=lambda *a, **k: aa.Decision({lead_key: said}, {}, "fork"),
                     lead_of=lambda sid: {"session_id": "s2", "label": "lead", "cwd": str(tmp_path)})
        d = aw._ask_the_lead(w, aa.Decision({"Q1": guess}, {}, "fork"), {}, SID, str(tmp_path), 0.0, "x")
        assert d.answers[lead_key] is said
        assert lead_key == "Q1" or d.narrow["Q1"] is guess  # with the sources of the first reading
        assert said.outward if lead_key == "Q1" else (d.narrow["Q1"].outward and not said.outward)
        said.outward = False


@pytest.mark.parametrize("name, shown", [("d.md", True), ("README", True), (".env", False), ("Makefile", False), ("run.sh", False), ("keys.txt", False)])
def test_only_a_document_is_a_source_to_show(tmp_path, name, shown):
    (tmp_path / name).write_text("KEY=value\n" + RULE)
    a = aa.check_references(aa.Answer("Q1", "", "", 0.0, False, [aa.Reference("file", RULE, name)]), [], str(tmp_path))
    assert a.references[0].checked and bool(aa.narrow_sources(a)) is shown


def test_a_choice_with_a_source_that_cannot_be_shown_is_not_shown(tmp_path):
    a = answered()
    a.references.append(aa.Reference("file", "x = the reason", "run.py", checked=True))
    d = aa.Decision({"Q1": a}, {"Q2": "abstained"}, "fork")
    _, got, _ = run(tmp_path, [q(), q("Q2", "Which plan first?", ("Plan A", "Plan B"))], d)
    assert RULE in got["Q1"]["valasz"] and "«Keychain»" not in got["Q1"]["valasz"]


def test_a_rejected_entry_keeps_its_outward_flag():
    raw = reply(choice="later", tier="likely", confidence=0.9, outward=True)
    answers, refused = aa.parse_decision(raw, [q()], aa.KIND_ASK)
    assert not answers and aa.parse_narrow(raw, [q()], aa.KIND_ASK, answers)["Q1"].outward
    assert aa.parse_narrow(raw, [q()], aa.KIND_ASK, {"Q1": 1}) == {}


def test_a_path_that_no_file_can_have_does_not_stop_the_worker():
    for path in ("a\0b", "a\ud800b"):
        raw = reply(references=[{"kind": "file", "path": path, "quote": RULE}])
        assert aa.parse_narrow(raw, [q()], aa.KIND_ASK) == {}
        assert aa.parse_decision(reply(choice="Keychain", tier="found", references=[{"kind": "file", "path": path, "quote": RULE}]),
                                 [q()], aa.KIND_ASK)[1] == {"Q1": "tier found without a reference"}


def test_the_outward_flag_of_a_plain_abstention_is_kept(tmp_path):
    raw = reply(narrow=False, outward=True)
    flagged = aa.parse_narrow(raw, [q()], aa.KIND_ASK)["Q1"]
    assert flagged.outward and flagged.references == []
    d = aa.Decision({"Q2": answered("Q2")}, {"Q1": "abstained"}, "fork", narrow={"Q1": flagged})
    out, got, _ = run(tmp_path, [q(text="Do we do it today?"), q("Q2")], d)
    assert out["Q1"] == "narrowed" and "No source settles this one" in got["Q1"]["valasz"]


@pytest.mark.parametrize("quote, checked", [(RULE, True), ("Tokens are stored in a plain file.", False)])
def test_decide_checks_a_narrowings_sources(tmp_path, quote, checked):
    (tmp_path / "d.md").write_text(RULE)
    raw = reply(references=[{"kind": "decision", "path": "d.md", "quote": quote}])
    d = aa.decide({"questions": [{"key": "Q1", "question": "Where?", "optionsList": ["Keychain", "A file"]}]},
                  kind="ask", session_id="", cwd=str(tmp_path), asked_at=0, get=lambda *a, **k: None,
                  kb=lambda qs, cwd: ([], ""), runner=lambda *a, **k: (raw, "ok"))
    assert d.narrow["Q1"].references[0].checked is checked and bool(aa.narrow_sources(d.narrow["Q1"])) is checked


LONG = "word " * 400


@pytest.mark.parametrize("text, quote, shown", [
    ("Rules\n\nDo not, e.g. store tokens\nin a file.\n\nEnd", "store tokens in a file", "Rules Do not, e.g. store tokens in a file. …"),
    ("Never do these:\n\n- mail it\n- post it now", "post it now", "Never do these: - mail it - post it now"),
    ("- Allowed: a\n- Never:\n  - post it now", "post it now", "- Allowed: a - Never: - post it now"),
    ("# Notes\nx\n## Rejected\n### Option A\n\nPost it now.\n## Next", "Post it now", "# Notes ## Rejected ### Option A Post it now. …"),
    (f"## Old\n{LONG}\n## New\npost it now", "post it now", "## New post it now"),
    (f"## Rejected\n{LONG}\n\nNever, e.g.\npost it now", "post it now", "## Rejected … Never, e.g. post it now"),
    (f"- Never:\n- {LONG}\n- post it now", "post it now", ""),
    ("## Rejected\n```sh\n# token setup\necho token\n```", "echo token", "## Rejected ```sh # token setup echo token ```"),
    (f"Rejected options\n----\n{LONG}\n\npost it now", "post it now", "Rejected options … post it now"),
    (f"## Rejected\n\n- old idea\n---\n\n{LONG}\n\npost it now", "post it now", "## Rejected … post it now"),
    ("## Decided\npost it now\n## Rejected\npost it now", "post it now", ""),
    ("Something else", "post it now", "")])
def test_a_quote_is_shown_with_what_it_stands_under_or_not_at_all(text, quote, shown):
    assert aa.passage_of(text, quote) == shown


def test_a_cut_quote_cannot_reverse_what_the_agent_reads(tmp_path):
    (tmp_path / "d.md").write_text("Rules.\n\nDo not, e.g. store tokens in a file.")
    def refs():
        return [aa.Reference("file", "store tokens in a file", "d.md"), aa.Reference("operator", "send it to them all")]
    a = aa.Answer("Q1", "", "", 0.0, False, refs())
    aa.check_references(a, ["please never, e.g. send it to them all"], str(tmp_path))
    _, got, _ = run(tmp_path, [q()], aa.Decision({}, {"Q1": "abstained"}, "fork", narrow={"Q1": a}))
    assert "“Rules. Do not, e.g. store tokens in a file.”" in got["Q1"]["valasz"]
    assert "“please never, e.g. send it to them all”" in got["Q1"]["valasz"]
    # the owner's long turn cannot be shown whole, so it is no source
    b = aa.Answer("Q1", "", "", 0.0, False, refs()[1:])
    aa.check_references(b, [f"never {LONG} send it to them all"], str(tmp_path))
    assert b.references[0].checked and aa.narrow_sources(b) == []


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
    assert "local draft or preview that reaches nobody" in text and "the outward act itself is" in text
    assert "@OUTWARD@" not in text


# ------------------------------------------------------------------ the re-ask

@pytest.mark.parametrize("text", [wd.REASON, wd.LOCAL_REASON])
def test_the_re_ask_wants_only_what_is_open(text):
    assert "set-kb search" in text and "one decision per question" in text
