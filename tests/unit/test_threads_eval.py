"""``set-threads eval`` and the labelled sample (thread-ledger-asks, group 7).

No test starts a model: the reader is a stub that records its prompts. The sample is
written into each test's own state directory.
"""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

import pytest

from set_orch.threads import cli as tcli
from set_orch.threads import evalsample
from set_orch.threads import finder as tfinder
from set_orch.threads import ledger as th
from set_orch.threads import transcripts

NOW = time.time()
ASKS = ("please paint the red fence today, then fix the squeaky garden door "
        "hinge, and also order new brass screws online")
COMMIT = "the red fence has two coats now"
FENCE = {"session": "sess-i", "ask": "please paint the red fence today", "done": COMMIT}


class Store(dict):
    def __call__(self, key, project=None, default=None):
        return dict.get(self, key, default)


@pytest.fixture(autouse=True)
def _asks_on(monkeypatch):
    monkeypatch.setattr(tfinder, "DEFAULT_ASKS", "on")


def _ts(days=1.0):
    return time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(NOW - days * 86400))


def r_user(text):
    return {"type": "user", "timestamp": _ts(2), "promptSource": "typed",
            "message": {"role": "user", "content": text}}


def r_text(text):
    return {"type": "assistant", "timestamp": _ts(2),
            "message": {"role": "assistant", "content": [{"type": "text", "text": text}]}}


def r_commit(subject):
    return {"type": "assistant", "timestamp": _ts(2), "message": {
        "role": "assistant", "content": [
            {"type": "tool_use", "id": "c1", "name": "Bash",
             "input": {"command": f'git commit -m "{subject}"'}}]}}


def write_session(sessions: Path, project: Path, sid: str, prompt: str = ASKS):
    directory = sessions / transcripts.session_slug(project)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{sid}.jsonl"
    records = [r_user(prompt), r_commit(COMMIT), r_text("The fence is painted."),
               r_user("good, thank you for today"), r_text("noted")]
    path.write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")
    stamp = NOW - 3 * 3600
    os.utime(path, (stamp, stamp))


def fences(prompt):
    return [s for s in re.findall(r"<<<SESSION (\S+?)>>>", prompt) if not s.startswith("<")]


def cand(session, quote):
    return {"session": session, "title": "a title", "quote": quote,
            "state": "never-started", "trace": "openspec change x"}


class Stub:
    def __init__(self, lines=None, fail=False):
        self.calls, self.lines, self.fail = [], lines, fail

    def __call__(self, kind, prompt):
        assert not self.fail, "a model was called"
        self.calls.append((kind, prompt))
        if self.lines is None:
            lines = [{"session": s, "none": True} for s in fences(prompt)]
        else:
            named = {l["session"] for l in self.lines}
            lines = self.lines + [{"session": x, "none": True}
                                  for x in fences(prompt) if x not in named]
        return tfinder.ReadOutcome("ok", "\n".join(json.dumps(l) for l in lines))


LINES = [FENCE, cand("sess-i", "fix the squeaky garden door hinge"),
         cand("sess-i", "order new brass screws online")]


def label(lid, words, said="typed", finished=False, about=None):
    out = {"id": lid, "words": words, "said": said, "finished": finished}
    if about:
        out["about"] = about
    return out


def world(tmp_path, stub, extra_sessions=()):
    project = tmp_path / "acme-app"
    project.mkdir()
    sessions = tmp_path / "sessions"
    write_session(sessions, project, "sess-i")
    for sid in extra_sessions:
        write_session(sessions, project, sid, "please sweep the long hallway floor now")
    outs = []
    w = tcli.World(get=Store(), projects=lambda: [{"name": "acme-app", "path": str(project)}],
                   now=lambda: NOW, sessions_root=sessions, state_dir=tmp_path / "state",
                   out=outs.append, find_reader=stub, sleep=lambda _s: None)
    return w, outs, project


def write_sample(w, sessions):
    folder = w.state_dir / "eval"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "sample.json").write_text(json.dumps({"sessions": sessions}), encoding="utf-8")


def sample_of(*labels, session="sess-i", project="acme-app"):
    return {"project": project, "session": session, "instructions": list(labels)}


FOUR = [label("a1", "paint the red fence", "dictated", finished=True),
        label("a2", "squeaky garden door", "typed"),
        label("a3", "order new brass screws", "dictated"),
        label("a4", "mow the lawn", "typed")]


def run(w, *argv):
    return tcli.main(["eval", *argv], w)


def as_json(w, outs, *argv):
    outs.clear()
    assert run(w, "--json", *argv) == 0
    return json.loads(outs[-1])


# --------------------------------------------------------------------------- #
# the sample
# --------------------------------------------------------------------------- #

def test_no_sample_is_reported_with_its_place_and_no_figure(tmp_path):
    w, outs, _ = world(tmp_path, Stub(fail=True))
    assert run(w) == 1
    assert len(outs) == 1 and "missing" in outs[0]
    assert str(w.state_dir / "eval" / "sample.json") in outs[0]
    assert "labelled" not in outs[0] and "0" not in outs[0].replace(str(w.state_dir), "")


@pytest.mark.parametrize("body,needle", [
    ("{not json", "unreadable"),
    (json.dumps({"sessions": "x"}), "malformed"),
    (json.dumps({"sessions": [{"project": "acme-app", "session": "s", "instructions": [
        {"id": "a1", "said": "typed", "finished": False}]}]}), "session 1, instruction a1"),
    (json.dumps({"sessions": [{"project": "acme-app", "session": "s", "instructions": [
        {"id": "a7", "words": "some words", "said": "spoken", "finished": False}]}]}),
     "instruction a7"),
])
def test_a_malformed_sample_is_reported_never_read_as_empty(tmp_path, body, needle):
    w, outs, _ = world(tmp_path, Stub(fail=True))
    (w.state_dir / "eval").mkdir(parents=True)
    (w.state_dir / "eval" / "sample.json").write_text(body)
    assert run(w) == 1
    assert needle in outs[0] and "labelled" not in "".join(outs)


def test_the_ledger_listing_ignores_the_eval_directory(tmp_path):
    w, _outs, _ = world(tmp_path, Stub())
    write_sample(w, [sample_of(*FOUR)])
    from set_orch.threads import view as tview
    assert tview._ledger_files(w.state_dir) == []


# --------------------------------------------------------------------------- #
# recall
# --------------------------------------------------------------------------- #

def read_all(w):
    assert tcli.main(["find"], w) == 0


def test_one_missed_instruction_is_named_by_its_label_id(tmp_path):
    w, outs, _ = world(tmp_path, Stub(LINES))
    write_sample(w, [sample_of(*FOUR)])
    read_all(w)
    result = as_json(w, outs)
    (row,) = result["sessions"]
    assert (row["labelled"], row["found"], row["missed"]) == (4, 3, ["a4"])
    outs.clear()
    assert run(w) == 0
    text = "\n".join(outs)
    assert "labelled 4 · found 3 · missed 1 (a4)" in text
    assert "mow the lawn" not in text and "squeaky" not in text


def test_a_label_found_through_a_kept_finished_quote(tmp_path):
    w, outs, project = world(tmp_path, Stub(LINES))
    write_sample(w, [sample_of(*FOUR)])
    read_all(w)
    kept = json.loads((w.state_dir / "eval" / "finished.json").read_text())
    key = f"{th.project_key(project.resolve())}/sess-i"
    assert kept == {key: {"kept_at": NOW, "asks": ["please paint the red fence today"]}}
    assert oct((w.state_dir / "eval" / "finished.json").stat().st_mode & 0o777) == "0o600"
    result = as_json(w, outs)
    assert "a1" not in result["sessions"][0]["missed"]
    assert result["total"]["found"] == 3


def test_finished_and_open_agree_or_disagree_with_the_label(tmp_path):
    w, outs, _ = world(tmp_path, Stub(LINES))
    # a1 is labelled finished (and was); a2 is labelled finished but returned open
    write_sample(w, [sample_of(label("a1", "the red fence", finished=True),
                               label("a2", "squeaky garden door", finished=True))])
    read_all(w)
    total = as_json(w, outs)["total"]
    assert (total["found"], total["agree"], total["disagree"]) == (2, 1, 1)
    # and the other way round: labelled open, returned finished
    write_sample(w, [sample_of(label("a1", "the red fence", finished=False))])
    total = as_json(w, outs)["total"]
    assert (total["agree"], total["disagree"]) == (0, 1)


def test_typed_and_dictated_are_counted_apart_and_extras_are_counted(tmp_path):
    w, outs, _ = world(tmp_path, Stub(LINES))
    write_sample(w, [sample_of(*FOUR[:2])])           # a1 dictated, a2 typed
    read_all(w)
    total = as_json(w, outs)["total"]
    assert total["dictated"] == {"labelled": 1, "found": 1, "missed": 0}
    assert total["typed"] == {"labelled": 1, "found": 1, "missed": 0}
    assert total["extra"] == 1                         # the screws were returned, not labelled


def test_a_session_not_read_yet_is_listed_and_not_counted_as_missed(tmp_path):
    w, outs, _ = world(tmp_path, Stub(fail=True))
    write_sample(w, [sample_of(*FOUR)])
    result = as_json(w, outs)
    assert result["sessions"][0]["state"] == "not-read"
    assert result["total"]["labelled"] == 0 and result["total"]["missed"] == 0
    assert result["not_read"] == 1


def test_a_session_read_without_the_instruction_pass_is_not_read(tmp_path):
    w, outs, project = world(tmp_path, Stub(LINES))
    write_sample(w, [sample_of(*FOUR)])
    read_all(w)
    cursor = tfinder.load_cursor(w.state_dir)
    cursor["sessions"][f"{th.project_key(project.resolve())}/sess-i"]["asks"] = False
    tfinder.save_cursor(w.state_dir, cursor)
    assert as_json(w, outs)["sessions"][0]["state"] == "not-read"


def test_without_read_no_model_is_called(tmp_path):
    stub = Stub(LINES)                      # records every call; nothing was read yet
    w, outs, _ = world(tmp_path, stub)
    write_sample(w, [sample_of(*FOUR)])
    assert run(w) == 0 and run(w, "--links") == 0 and run(w, "--json") == 0
    assert stub.calls == []                 # the sessions WERE eligible: --read would call


# --------------------------------------------------------------------------- #
# what the finder keeps
# --------------------------------------------------------------------------- #

def test_nothing_is_kept_for_a_session_outside_the_sample(tmp_path):
    w, outs, _ = world(tmp_path, Stub(LINES))
    write_sample(w, [sample_of(label("b1", "sweep the floor"), session="sess-other")])
    read_all(w)
    assert not (w.state_dir / "eval" / "finished.json").exists()


def test_a_missing_sample_keeps_nothing_and_does_not_complain(tmp_path):
    w, outs, _ = world(tmp_path, Stub(LINES))
    read_all(w)
    assert not (w.state_dir / "eval").exists()
    assert not any("sample" in o for o in outs)


def test_an_unwritable_eval_directory_does_not_fail_the_run(tmp_path):
    w, outs, project = world(tmp_path, Stub(LINES))
    write_sample(w, [sample_of(*FOUR)])
    folder = w.state_dir / "eval"
    os.chmod(folder, 0o500)
    try:
        if os.access(folder, os.W_OK):
            pytest.skip("directory permissions are not enforced here")
        assert tcli.main(["find"], w) == 0
    finally:
        os.chmod(folder, 0o700)
    entry = tfinder.load_cursor(w.state_dir)["sessions"][f"{th.project_key(project.resolve())}/sess-i"]
    assert entry["asks"] is True


# --------------------------------------------------------------------------- #
# --read
# --------------------------------------------------------------------------- #

def test_read_reads_exactly_the_samples_sessions_again(tmp_path):
    stub = Stub(LINES)
    w, outs, project = world(tmp_path, stub, extra_sessions=("sess-x",))
    read_all(w)
    assert len(stub.calls) == 1                        # both sessions, one batch
    first = len(stub.calls)
    write_sample(w, [sample_of(*FOUR)])
    assert run(w, "--read") == 0
    assert len(stub.calls) == first + 1
    prompt = stub.calls[-1][1]
    assert fences(prompt) == ["sess-i"]               # not sess-x
    assert "labelled 4 · found 3 · missed 1 (a4)" in "\n".join(outs)
    assert tcli.main(["find"], w) == 0                 # nothing else became eligible
    assert len(stub.calls) == first + 1


def test_read_leaves_the_others_cursor_entries_alone(tmp_path):
    stub = Stub(LINES)
    w, outs, project = world(tmp_path, stub, extra_sessions=("sess-x",))
    read_all(w)
    pk = th.project_key(project.resolve())
    before = tfinder.load_cursor(w.state_dir)["sessions"][f"{pk}/sess-x"]
    write_sample(w, [sample_of(*FOUR)])
    assert run(w, "--read") == 0
    assert tfinder.load_cursor(w.state_dir)["sessions"][f"{pk}/sess-x"] == before


# --------------------------------------------------------------------------- #
# links
# --------------------------------------------------------------------------- #

def place(path, heading=""):
    return {"project": "acme-app", "path": path, "heading": heading} if heading \
        else {"project": "acme-app", "path": path}


def add_record(w, project, quote, **fields):
    pk = th.project_key(project.resolve())
    ledger = th.load_ledger(w.state_dir, pk)
    tid = f"t{len(ledger['threads'])}"
    ledger["threads"][tid] = {"id": tid, "project": "acme-app", "source": "found",
                              "state": "candidate", "session": "sess-i", "quote": quote,
                              "said_by": "person", **fields}
    th.save_ledger(w.state_dir, pk, ledger)


def link(path, heading=""):
    return {"kind": "spec", "path": path, "heading": heading}


def read_with(tmp_path, labels, lines=None):
    w, outs, project = world(tmp_path, Stub(lines if lines is not None else []))
    write_sample(w, [sample_of(*labels)])
    read_all(w)
    return w, outs, project


def test_links_classes_are_exclusive_and_keep_the_denominator(tmp_path):
    w, outs, project = read_with(tmp_path, [
        label("a1", "paint the red fence", "dictated", True, place("specs/f.md")),
        label("a2", "alpha beta gamma", "typed", False, place("specs/a.md", "door hinge")),
        label("a3", "delta epsilon zeta", "dictated", False, place("specs/s.md")),
        label("a5", "eta theta iota", "typed", False, place("specs/b.md")),
        label("a6", "kappa lambda mu", "typed", False,
              {"project": "other-app", "path": "specs/a.md"}),
        label("a7", "nu xi omicron", "typed", False, place("specs/z.md")),
        label("a8", "pi rho sigma", "typed", False, place("specs/z.md")),
        label("a9", "never returned words", "typed", False, place("specs/q.md"))],
        lines=[FENCE])
    searched = {"about_project": "acme-app", "links_state": "searched"}
    add_record(w, project, "alpha beta gamma", **searched,
               links=[link("specs/a.md", "Door Hinge"), link("specs/b.md")])
    add_record(w, project, "delta epsilon zeta", about_project="acme-app",
               links_state="not-searched", links=[])
    add_record(w, project, "eta theta iota", **searched,
               links=[link("specs/x.md"), link("specs/b.md")])
    add_record(w, project, "kappa lambda mu", **searched, links=[link("specs/a.md")])
    add_record(w, project, "nu xi omicron", **searched, links=[link("specs/y.md")])
    add_record(w, project, "pi rho sigma", links_state="searched", links=[link("specs/z.md")])
    g = as_json(w, outs, "--links")["groups"]
    assert {k: v for k, v in g["dictated"].items()} == {
        "group": 2, "not_found": 0, "no_record": 1, "wrong_project": 0, "not_searched": 1,
        "first": 0, "among_three": 0, "no_hit": 0, "first_or_among_three": 0}
    t = g["typed"]
    assert (t["group"], t["not_found"], t["first"], t["among_three"], t["wrong_project"],
            t["no_hit"], t["first_or_among_three"]) == (6, 1, 2, 1, 1, 1, 3)
    # a2 first (heading matched, folded), a5 among three, a8 first through the record's
    # own project (no about_project), a9 never returned -> not-found, a6 wrong project


def test_links_text_prints_the_counts_of_each_group_apart(tmp_path):
    """AC-26: ten dictated and ten typed instructions that each name a place; the text
    output carries the first and among-three counts of each group, and the two groups
    differ, so a swapped group fails."""
    kinds = ("dictated", "typed")
    labels = [label(f"{kind[0]}{i}", f"{kind}{i} alpha beta", kind, False, place("x.md"))
              for kind in kinds for i in range(10)]
    w, outs, project = read_with(tmp_path, labels, lines=[])
    # per group: (first, among three), the rest no hit: dictated 6/3/1, typed 2/5/3
    plan = {"dictated": (6, 3), "typed": (2, 5)}
    for kind in kinds:
        first, among = plan[kind]
        for i in range(10):
            if i < first:
                links = [link("x.md")]
            elif i < first + among:
                links = [link("y.md"), link("x.md")]
            else:
                links = [link("no.md")]
            add_record(w, project, f"{kind}{i} alpha beta", about_project="acme-app",
                       links_state="searched", links=links)
    outs.clear()
    assert run(w, "--links") == 0
    lines = {l.split(":")[0]: l for l in outs if l.startswith(("dictated:", "typed:"))}
    assert ("group 10 · not found 0 · no record 0 · wrong project 0 · not searched 0 · "
            "first 6 · among three (not first) 3 · no hit 1 · first or among three 9 of 10"
            ) in lines["dictated"]
    assert ("group 10 · not found 0 · no record 0 · wrong project 0 · not searched 0 · "
            "first 2 · among three (not first) 5 · no hit 3 · first or among three 7 of 10"
            ) in lines["typed"]


def rule_of(tmp_path, count, hits):
    labels = [label(f"d{i}", f"word{i} one two", "dictated", False, place("x.md"))
              for i in range(count)]
    (tmp_path / "x").mkdir(exist_ok=True)
    w, outs, project = read_with(tmp_path / "x", labels, lines=[])
    for i in range(count):
        add_record(w, project, f"word{i} one two", about_project="acme-app",
                   links_state="searched", links=[link("x.md" if i < hits else "no.md")])
    outs.clear()
    assert run(w, "--links", "--json") == 0
    rule = json.loads(outs[-1])["rule"]
    outs.clear()
    run(w, "--links")
    return rule, "\n".join(outs)


def test_the_decision_rule_boundaries(tmp_path):
    for name, count, hits in (("a", 19, 19), ("b", 20, 11), ("c", 20, 12)):
        (tmp_path / name).mkdir()
    rule, text = rule_of(tmp_path / "a", 19, 19)
    assert rule["applies"] is False and "too few to decide (19 of 20)" in text
    assert "none-needed" not in text and "none needed" not in text
    rule, text = rule_of(tmp_path / "b", 20, 11)
    assert rule["applies"] and rule["decision"] == "propose-a-semantic-lane"
    rule, text = rule_of(tmp_path / "c", 20, 12)
    assert rule["applies"] and rule["decision"] == "none-needed"


# --------------------------------------------------------------------------- #
# matching
# --------------------------------------------------------------------------- #

def test_one_returned_quote_satisfies_at_most_one_label(tmp_path):
    w, outs, _ = read_with(tmp_path, [label("a1", "squeaky garden door"),
                                      label("a2", "garden door hinge")],
                           lines=[cand("sess-i", "fix the squeaky garden door hinge")])
    row = as_json(w, outs)["sessions"][0]
    assert row["found"] == 1 and len(row["missed"]) == 1


def test_the_longest_overlap_gets_the_quote(tmp_path):
    w, outs, _ = read_with(tmp_path, [label("a1", "squeaky garden door"),
                                      label("a2", "squeaky garden door hinge")],
                           lines=[cand("sess-i", "fix the squeaky garden door hinge")])
    assert as_json(w, outs)["sessions"][0]["missed"] == ["a1"]


def test_matching_works_on_words_not_substrings():
    ov = evalsample.overlap
    w = evalsample.words_of
    assert ov(w("fix the door"), w("prefix the door now")) == 0
    assert ov(w("fix the door now"), w("Fix, the door now!")) == 4
    assert ov(w("Réparer la porte"), w("reparer LA porte vite")) == 3
    # a quote under three words can match only by containing the label
    assert ov(w("fix the door"), w("fix the")) == 0


def test_a_label_under_three_words_makes_the_sample_malformed(tmp_path):
    w, outs, _ = world(tmp_path, Stub())
    write_sample(w, [sample_of(label("a1", "red fence"))])
    assert run(w) == 1
    assert "session 1, instruction a1" in outs[0] and "malformed" in outs[0]


# --------------------------------------------------------------------------- #
# --read: what is new and what is old
# --------------------------------------------------------------------------- #

def two_session_world(tmp_path):
    stub = Stub(LINES)
    w, outs, project = world(tmp_path, stub, extra_sessions=("sess-x",))
    write_sample(w, [sample_of(*FOUR),
                     sample_of(label("b1", "sweep the long hallway"), session="sess-x")])
    read_all(w)
    return w, outs, project, stub


def make_unsettled(w, project, sid):
    path = (tmp_path_sessions(w) / transcripts.session_slug(project) / f"{sid}.jsonl")
    os.utime(path, (NOW - 60, NOW - 60))


def tmp_path_sessions(w):
    return Path(w.sessions_root)


def test_read_lists_a_session_it_did_not_re_read_as_earlier(tmp_path):
    w, outs, project, stub = two_session_world(tmp_path)
    make_unsettled(w, project, "sess-x")
    calls = len(stub.calls)
    outs.clear()
    assert run(w, "--read") == 0
    assert len(stub.calls) == calls + 1
    text = "\n".join(outs)
    assert "from an EARLIER read" in text and "not re-read (not-selected)" in text
    assert "session 2 (acme-app)" in text.split("from an EARLIER read")[1]
    assert "session 1 (acme-app)" in text.split("from an EARLIER read")[0]


def test_read_that_re_read_nothing_says_so_first_and_fails(tmp_path):
    w, outs, project, stub = two_session_world(tmp_path)
    make_unsettled(w, project, "sess-x")
    make_unsettled(w, project, "sess-i")
    calls = len(stub.calls)
    outs.clear()
    assert run(w, "--read") == 1
    assert len(stub.calls) == calls
    assert outs[0].startswith("✗ no session of the sample was re-read")


def test_read_with_the_instruction_pass_off_reads_nothing(tmp_path):
    w, outs, project, stub = two_session_world(tmp_path)
    w.get = Store({"threads.find.asks": "off"})
    calls = len(stub.calls)
    outs.clear()
    assert run(w, "--read") == 1
    assert len(stub.calls) == calls and "threads.find.asks is off" in outs[0]


def test_read_does_not_overwrite_the_nights_record(tmp_path):
    w, outs, project, stub = two_session_world(tmp_path)
    night = tfinder.load_cursor(w.state_dir)["last_run"]
    assert night is not None
    write_sample(w, [sample_of(*FOUR)])
    assert run(w, "--read") == 0
    cursor = tfinder.load_cursor(w.state_dir)
    assert cursor["last_run"] == night and cursor["last_eval_run"]["calls"] == 1


# --------------------------------------------------------------------------- #
# the finished file
# --------------------------------------------------------------------------- #

def test_a_session_read_before_it_joined_the_sample_is_not_kept(tmp_path):
    w, outs, _ = world(tmp_path, Stub(LINES))
    read_all(w)                                  # the sample does not exist yet
    write_sample(w, [sample_of(*FOUR)])
    result = as_json(w, outs)
    assert result["sessions"][0]["state"] == "not-kept"
    assert result["total"]["labelled"] == 0 and result["not_kept"] == 1
    outs.clear()
    run(w)
    assert any("eval --read" in o and "not-kept" in o for o in outs)


def test_an_answered_session_with_no_finished_line_still_gets_the_marker(tmp_path):
    w, outs, project = read_with(tmp_path, FOUR[1:], lines=[cand("sess-i", "order new brass screws online")])
    kept = json.loads((w.state_dir / "eval" / "finished.json").read_text())
    ((_key, entry),) = kept.items()
    assert entry["asks"] == [] and entry["kept_at"] == NOW


def test_an_unreadable_finished_file_is_moved_aside_not_overwritten(tmp_path):
    w, outs, project = world(tmp_path, Stub(LINES))
    write_sample(w, [sample_of(*FOUR)])
    path = w.state_dir / "eval" / "finished.json"
    path.write_text("{broken")
    read_all(w)
    aside = list((w.state_dir / "eval").glob("finished.json.unreadable-*"))
    assert len(aside) == 1 and aside[0].read_text() == "{broken"
    assert json.loads(path.read_text())


def test_an_unanswered_session_leaves_its_kept_entry_alone(tmp_path):
    outcomes = iter([tfinder.ReadOutcome("failed", "")])
    stub = Stub(LINES)

    class Failing(Stub):
        def __call__(self, kind, prompt):
            self.calls.append((kind, prompt))
            return next(outcomes, None) or tfinder.ReadOutcome(
                "ok", "\n".join(json.dumps(l) for l in LINES))
    w, outs, project = world(tmp_path, Failing(LINES))
    write_sample(w, [sample_of(*FOUR)])
    key = f"{th.project_key(project.resolve())}/sess-i"
    path = w.state_dir / "eval" / "finished.json"
    old = {key: {"kept_at": 1, "asks": ["an older ask quote"]}}
    path.write_text(json.dumps(old))
    read_all(w)                                  # the read FAILS: a miss
    assert json.loads(path.read_text()) == old
    read_all(w)                                  # answered: the entry is replaced
    assert json.loads(path.read_text())[key]["asks"] == ["please paint the red fence today"]


# --------------------------------------------------------------------------- #
# privacy
# --------------------------------------------------------------------------- #

SECRETS = ("squeaky", "garden", "brass", "hinge", "fence", "specs/", "mow the lawn",
           "please paint")


def test_nothing_of_the_sample_or_the_sessions_is_printed_or_logged(tmp_path, caplog):
    import logging
    caplog.set_level(logging.DEBUG)
    w, outs, project = read_with(tmp_path, [
        label("a1", "paint the red fence", "dictated", True, place("specs/f.md")),
        label("a2", "squeaky garden door", "typed", False, place("specs/a.md", "hinge")),
        label("a4", "mow the lawn", "typed", False, place("specs/m.md"))], lines=LINES)
    outs.clear()
    assert run(w) == 0 and run(w, "--links") == 0 and run(w, "--read") == 0
    assert run(w, "--links", "--read") == 0
    blob = "\n".join(outs) + "\n" + "\n".join(r.getMessage() for r in caplog.records)
    for word in SECRETS:
        assert word not in blob, word
