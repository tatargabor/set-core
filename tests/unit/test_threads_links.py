"""What a thread is about: the named project and the links into its own index.

OpenSpec change thread-ledger-asks, group 5 (requirements ``thread-links``). The
finder's reader is a stub (no model); the link search is either the real knowledge
search over a tiny indexed fixture project, or a stub that raises, so every
``not-searched`` reason is held by a test of its own.
"""
from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import time
import types
from pathlib import Path

import pytest

from set_orch.threads import cli as tcli
from set_orch.threads import finder as tfinder
from set_orch.threads import ledger as th
from set_orch.threads import links as tlinks
from set_orch.threads import transcripts

NOW = time.time()
REPO = Path(__file__).resolve().parents[2]
SPEC_HEADING = "Requirement: Invoice export as CSV"
ASK = "build the invoice export function in billing"


class Store(dict):
    def __call__(self, key, project=None, default=None):
        return dict.get(self, key, default)


@pytest.fixture(autouse=True)
def _asks_on(monkeypatch):
    monkeypatch.setattr(tfinder, "DEFAULT_ASKS", "on")


def _ts(days: float = 1.0) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(NOW - days * 86400))


def r_user(text, days=1.0):
    return {"type": "user", "timestamp": _ts(days), "promptSource": "typed",
            "message": {"role": "user", "content": text}}


def r_assistant(text, days=1.0):
    return {"type": "assistant", "timestamp": _ts(days),
            "message": {"role": "assistant", "content": [{"type": "text", "text": text}]}}


def r_dictation(text, days=1.0):
    call = {"type": "assistant", "timestamp": _ts(days), "message": {
        "role": "assistant", "content": [{"type": "tool_use", "id": "d1", "name": "Bash",
                                          "input": {"command": "set-copilot stop --print"}}]}}
    result = {"type": "user", "timestamp": _ts(days), "message": {
        "role": "user", "content": [{"type": "tool_result", "tool_use_id": "d1",
                                     "content": text}]}}
    return [call, result]


def write_session(sessions: Path, project: Path, sid: str, records) -> None:
    directory = sessions / transcripts.session_slug(project)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{sid}.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")
    stamp = NOW - 3 * 3600
    os.utime(path, (stamp, stamp))


def answer(*lines):
    return "\n".join(json.dumps(line) for line in lines)


def cand(session, quote, title="zork", state="never-started"):
    return {"session": session, "title": title, "quote": quote, "state": state,
            "trace": "openspec change export"}


def make_target(tmp_path: Path, name: str = "beta-app", index: bool = True) -> Path:
    """A project with one capability specification and one document, indexed by the
    real knowledge search."""
    root = tmp_path / name
    (root / "openspec" / "specs" / "billing-export").mkdir(parents=True)
    (root / "openspec" / "specs" / "billing-export" / "spec.md").write_text(
        "# billing-export\n\n### Requirement: Invoice export as CSV\n"
        "The system SHALL export every invoice of a month as a csv file.\n")
    (root / "docs").mkdir()
    (root / "docs" / "cellar.md").write_text(
        "# Cellar notes\nThe cellar damp readings are logged weekly.\n")
    (root / ".gitignore").write_text(".set/\n")
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    if index:
        index_target(root)
    return root


def index_target(root: Path) -> None:
    subprocess.run([sys.executable, str(REPO / "bin" / "set-kb"), "index"], cwd=root,
                   check=True, capture_output=True)


def make_world(tmp_path: Path, spec: dict, projects: list, *, get=None, search=None,
               prompts=None):
    """``spec``: project name -> list of (session id, prompt, quote). One call answers
    every session of the batch with its quote."""
    sessions = tmp_path / "sessions"
    sessions.mkdir(exist_ok=True)
    quotes = {}
    for name, items in spec.items():
        path = tmp_path / name
        path.mkdir(exist_ok=True)
        for sid, prompt, quote in items:
            records = [r_user(prompt, 2), r_assistant("on it", 2),
                       r_user("thanks, that is all for now", 2), r_assistant("noted", 2)]
            if isinstance(prompt, list):
                records = prompt + [r_user("thanks, that is all for now", 2),
                                    r_assistant("noted", 2)]
            write_session(sessions, path, sid, records)
            quotes[sid] = quote

    class Reader:
        calls = 0

        def __call__(self, kind, prompt):
            self.calls += 1
            import re
            ids = [s for s in re.findall(r"<<<SESSION (\S+?)>>>", prompt)
                   if not s.startswith("<")]
            return tfinder.ReadOutcome("ok", answer(*(
                cand(s, quotes[s]) if s in quotes else {"session": s, "none": True}
                for s in ids)))

    outs: list = []
    w = tcli.World(
        get=get if get is not None else Store(),
        projects=lambda: projects,
        now=lambda: NOW, sessions_root=sessions, state_dir=tmp_path / "state",
        out=outs.append, find_reader=Reader(), sleep=lambda _s: None,
        link_search=search)
    return w, outs


def reg(tmp_path, *names):
    return [{"name": n, "path": str(tmp_path / n)} for n in names]


def records_of(w, project: Path) -> list:
    ledger = th.load_ledger(w.state_dir, th.project_key(project.resolve()))
    return [r for r in ledger["threads"].values() if r.get("source") == "found"]


def one(w, project: Path) -> dict:
    (record,) = records_of(w, project)
    return record


# --------------------------------------------------------------------------- #
# requirement 1: the project is named by script
# --------------------------------------------------------------------------- #

def test_an_instruction_about_another_project(tmp_path):
    """A dictation made in project A names the other project by its alias."""
    target = make_target(tmp_path)
    w, _ = make_world(
        tmp_path, {"acme-app": [("s1", ASK, ASK)]}, reg(tmp_path, "acme-app", "beta-app"),
        get=Store({"threads.links.aliases": {"billing": "beta-app"}}))
    assert target.is_dir()
    assert tcli.main(["find"], w) == 0
    record = one(w, tmp_path / "acme-app")
    assert record["project"] == "acme-app"
    assert record["about_project"] == "beta-app"
    assert record["about_projects"] == ["beta-app"]


def test_a_dictated_instruction_is_linked_too(tmp_path):
    make_target(tmp_path)
    dictated = r_dictation("please build the invoice export function in billing", 2)
    w, _ = make_world(
        tmp_path, {"acme-app": [("s1", [r_user("hello there my friend", 2),
                                        r_assistant("hi", 2)] + dictated, ASK)]},
        reg(tmp_path, "acme-app", "beta-app"),
        get=Store({"threads.links.aliases": '{"billing": "beta-app"}'}))
    assert tcli.main(["find"], w) == 0
    record = one(w, tmp_path / "acme-app")
    assert record["said_by"] == "person-dictated"
    assert record["about_project"] == "beta-app"
    assert record["links_state"] == "searched"


def test_no_project_named(tmp_path):
    w, _ = make_world(tmp_path, {"acme-app": [("s1", ASK, ASK)]},
                      reg(tmp_path, "acme-app", "beta-app"))
    assert tcli.main(["find"], w) == 0
    assert one(w, tmp_path / "acme-app")["about_project"] == "acme-app"


def test_a_common_word_that_is_part_of_a_project_name(tmp_path):
    names = ["acme-app", "acme-office", "beta-app"]
    line = "[2026-12-01T10:00] PERSON: fix the office layout and the app header"
    assert tlinks.about_projects(line, "acme-app", names) == ["acme-app"]
    # inside a longer name, or as the first part of another: not the shorter project
    longer = names + ["beta-app-web"]
    assert tlinks.about_projects("use beta-app-web for it", "acme-app", longer) == \
        ["beta-app-web"]
    assert tlinks.about_projects("use acme-office now", "zzz", ["acme", "acme-office"]) == \
        ["acme-office"]
    assert tlinks.about_projects("use web-beta-app for it", "acme-app", names) == ["acme-app"]
    assert tlinks.about_projects("use beta-app, please", "acme-app", names) == ["beta-app"]
    assert tlinks.about_projects("USE Béta-App now", "acme-app", names) == ["beta-app"]


def test_an_alias_may_carry_a_case_suffix_a_registry_name_may_not(tmp_path):
    names = ["acme-app", "beta-app"]
    aliases = {"billing": "beta-app"}
    assert tlinks.about_projects("tedd a billingbe", "acme-app", names, aliases) == ["beta-app"]
    assert tlinks.about_projects("a billingekrex", "acme-app", names, aliases) == ["acme-app"]
    assert tlinks.about_projects("billingabcde", "acme-app", names, aliases) == ["acme-app"]
    assert tlinks.about_projects("beta-appbe", "acme-app", names, aliases) == ["acme-app"]


def test_several_projects_are_kept_in_the_order_they_stand(tmp_path):
    names = ["acme-app", "beta-app", "gamma-app"]
    aliases = {"billing": "gamma-app"}
    got = tlinks.about_projects("copy it from billing to beta-app, then beta-app again",
                                "acme-app", names, aliases)
    assert got == ["gamma-app", "beta-app"]


def test_an_alias_that_names_no_registered_project_matches_nothing_and_status_says_so(tmp_path):
    names = ["acme-app", "beta-app"]
    assert tlinks.about_projects("do it in ghost", "acme-app", names,
                                 {"ghost": "no-such-app"}) == ["acme-app"]
    w, outs = make_world(tmp_path, {"acme-app": [("s1", ASK, ASK)]},
                         reg(tmp_path, "acme-app", "beta-app"),
                         get=Store({"threads.links.aliases": {"ghost": "no-such-app",
                                                              "billing": "beta-app"}}))
    assert tcli.main(["find"], w) == 0
    del outs[:]
    assert tcli.main(["status"], w) == 0
    joined = "\n".join(outs)
    assert "1 alias(es)" in joined and "ghost" in joined and "billing" not in joined


# --------------------------------------------------------------------------- #
# requirement 2: links into the project's own index
# --------------------------------------------------------------------------- #

def alias_get(**extra):
    return Store({"threads.links.aliases": {"billing": "beta-app"}, **extra})


def test_an_instruction_that_matches_a_capability(tmp_path):
    make_target(tmp_path)
    w, outs = make_world(tmp_path, {"acme-app": [("s1", ASK, ASK)]},
                         reg(tmp_path, "acme-app", "beta-app"), get=alias_get())
    assert tcli.main(["find"], w) == 0
    record = one(w, tmp_path / "acme-app")
    assert record["links_state"] == "searched" and record["links_reason"] is None
    first = record["links"][0]
    assert first == {"project": "beta-app", "kind": "capability",
                     "path": "openspec/specs/billing-export/spec.md",
                     "heading": SPEC_HEADING}
    assert len(record["links"]) <= 3
    assert "csv file" not in json.dumps(record["links"])      # no section text
    assert any(line.startswith("  links: searched 1 · linked 1") for line in outs)
    cursor = tfinder.load_cursor(w.state_dir)
    assert cursor["last_run"]["total"]["links"] == {"searched": 1, "linked": 1,
                                                    "not_searched": {}}


def test_nothing_matches(tmp_path):
    make_target(tmp_path)
    quote = "zorblax quuxify the wibbleflange completely"
    w, _ = make_world(tmp_path, {"acme-app": [("s1", f"{quote} in billing", quote)]},
                      reg(tmp_path, "acme-app", "beta-app"), get=alias_get())
    assert tcli.main(["find"], w) == 0
    record = one(w, tmp_path / "acme-app")
    assert record["links"] == [] and record["links_state"] == "searched"


def test_specifications_come_before_documents(tmp_path):
    hits = [{"path": "docs/a.md", "heading": "A"},
            {"path": "openspec/changes/x/design.md", "heading": "D"},
            {"path": "docs/b.md", "heading": "B"},
            {"path": "openspec/specs/s/spec.md", "heading": "S"},
            {"path": "docs/c.md", "heading": "C"}]
    got = tlinks.select_links("beta-app", hits)
    assert [(l["kind"], l["heading"]) for l in got] == [
        ("change", "D"), ("capability", "S"), ("document", "A")]


# --------------------------------------------------------------------------- #
# requirement 3: a project that could not be searched is reported
# --------------------------------------------------------------------------- #

def test_no_index(tmp_path):
    target = make_target(tmp_path, index=False)
    w, outs = make_world(tmp_path, {"acme-app": [("s1", ASK, ASK)]},
                         reg(tmp_path, "acme-app", "beta-app"), get=alias_get())
    assert tcli.main(["find"], w) == 0
    record = one(w, tmp_path / "acme-app")
    assert record["links_state"] == "not-searched" and record["links_reason"] == "no-index"
    assert any("links:" in l and "no-index: 1" in l for l in outs)
    assert tfinder.load_cursor(w.state_dir)["last_run"]["total"]["links"][
        "not_searched"] == {"no-index": 1}
    # searched again on a later run, once the index exists
    index_target(target)
    assert tcli.main(["find"], w) == 0
    record = one(w, tmp_path / "acme-app")
    assert record["links_state"] == "searched" and record["links"]


def test_a_project_that_is_not_checked_out(tmp_path):
    w, _ = make_world(tmp_path, {"acme-app": [("s1", ASK, ASK)]},
                      [{"name": "acme-app", "path": str(tmp_path / "acme-app")},
                       {"name": "beta-app", "path": str(tmp_path / "gone" / "beta-app")}],
                      get=alias_get())
    assert tcli.main(["find"], w) == 0
    assert one(w, tmp_path / "acme-app")["links_reason"] == "no-checkout"


def test_the_search_is_slow(tmp_path, monkeypatch):
    """The real searcher kills a child past the limit: `timeout`, the candidate is kept
    and the session is read."""
    make_target(tmp_path)
    w, _ = make_world(tmp_path, {"acme-app": [("s1", ASK, ASK)]},
                      reg(tmp_path, "acme-app", "beta-app"), get=alias_get())
    seen = {}

    def slow(command, **kwargs):
        seen["timeout"] = kwargs.get("timeout")
        seen["cwd"] = kwargs.get("cwd")
        seen["command"] = command
        raise subprocess.TimeoutExpired(command, kwargs.get("timeout"))

    monkeypatch.setattr(tlinks, "subprocess",
                        types.SimpleNamespace(run=slow, TimeoutExpired=subprocess.TimeoutExpired,
                                              DEVNULL=subprocess.DEVNULL))
    assert tcli.main(["find"], w) == 0
    record = one(w, tmp_path / "acme-app")
    assert record["links"] == [] and record["links_reason"] == "timeout"
    assert seen["timeout"] == 10.0 and Path(seen["cwd"]) == tmp_path / "beta-app"
    for flag in ("--json", "--no-reindex", "--no-linked"):
        assert flag in seen["command"]
    cursor = tfinder.load_cursor(w.state_dir)
    assert any(isinstance(e, dict) and e.get("read_at") for e in cursor["sessions"].values())


def test_a_search_that_raises_keeps_the_candidate_and_the_session(tmp_path):
    def boom(root, query, timeout):
        raise RuntimeError("secret-quote-words")

    w, _ = make_world(tmp_path, {"acme-app": [("s1", ASK, ASK)]},
                      reg(tmp_path, "acme-app", "beta-app"), get=alias_get(), search=boom)
    make_target(tmp_path)
    assert tcli.main(["find"], w) == 0
    assert one(w, tmp_path / "acme-app")["links_reason"] == "failed"
    cursor = tfinder.load_cursor(w.state_dir)
    assert any(isinstance(e, dict) and e.get("read_at") for e in cursor["sessions"].values())


def test_the_bound_per_run_leaves_the_rest_not_searched_with_the_reason_budget(tmp_path):
    make_target(tmp_path)
    calls = []

    def stub(root, query, timeout):
        calls.append(query)
        return [{"path": "openspec/specs/billing-export/spec.md", "heading": "H"}]

    w, outs = make_world(
        tmp_path, {"acme-app": [("s1", ASK, ASK), ("s2", f"{ASK} again please",
                                                    f"{ASK} again please")]},
        reg(tmp_path, "acme-app", "beta-app"),
        get=alias_get(**{"threads.links.max_searches": "1"}), search=stub)
    assert tcli.main(["find"], w) == 0
    states = sorted(r["links_state"] + ":" + str(r["links_reason"])
                    for r in records_of(w, tmp_path / "acme-app"))
    assert states == ["not-searched:budget", "searched:None"] and len(calls) == 1
    assert any("budget: 1" in l for l in outs)
    assert tcli.main(["find"], w) == 0                  # the rest on the next run
    assert {r["links_state"] for r in records_of(w, tmp_path / "acme-app")} == {"searched"}
    assert len(calls) == 2


def test_links_off_searches_nothing(tmp_path):
    def boom(root, query, timeout):
        raise AssertionError("must not search")

    w, _ = make_world(tmp_path, {"acme-app": [("s1", ASK, ASK)]},
                      reg(tmp_path, "acme-app", "beta-app"),
                      get=alias_get(**{"threads.links": "off"}), search=boom)
    assert tcli.main(["find"], w) == 0
    record = one(w, tmp_path / "acme-app")
    assert "links_state" not in record and "about_project" not in record


def test_the_log_and_the_summary_carry_no_quote_title_alias_or_name(tmp_path, caplog):
    make_target(tmp_path)
    w, outs = make_world(tmp_path, {"acme-app": [("s1", ASK, ASK)]},
                         reg(tmp_path, "acme-app", "beta-app"), get=alias_get())
    with caplog.at_level(logging.DEBUG):
        assert tcli.main(["find"], w) == 0
    text = caplog.text + "\n".join(outs)
    assert "links written for 1 record(s)" in caplog.text      # the pass ran
    for secret in ("invoice export", "billing", "zork", "beta-app", "spec.md"):
        assert secret not in text


# --------------------------------------------------------------------------- #
# requirement 4: the views
# --------------------------------------------------------------------------- #

def two_asks_world(tmp_path):
    make_target(tmp_path)
    w, outs = make_world(
        tmp_path, {"acme-app": [("s1", ASK, ASK)],
                   "gamma-app": [("s2", "please build the invoice export function in "
                                  "billing too", "build the invoice export function in "
                                  "billing too")]},
        reg(tmp_path, "acme-app", "beta-app", "gamma-app"), get=alias_get())
    assert tcli.main(["find"], w) == 0
    del outs[:]
    return w, outs


def test_asked_elsewhere(tmp_path):
    w, outs = two_asks_world(tmp_path)
    assert tcli.main(["list", "--about", "beta-app"], w) == 0
    joined = "\n".join(outs)
    assert "said in acme-app" in joined and "said in gamma-app" in joined
    assert "2 item(s) about beta-app" in joined
    assert joined.count("capability openspec/specs/billing-export/spec.md") == 1   # grouped
    del outs[:]
    assert tcli.main(["list", "--about", "beta-app:billing-export"], w) == 0
    assert "2 item(s)" in "\n".join(outs)
    del outs[:]
    assert tcli.main(["list", "--about", "beta-app:other-cap"], w) == 0
    assert "nothing is about beta-app:other-cap" in "\n".join(outs)


def test_a_project_nobody_asked_about(tmp_path):
    w, outs = two_asks_world(tmp_path)
    assert tcli.main(["list", "--about", "acme-app-nobody"], w) == 0
    assert any(l.startswith("nothing is about acme-app-nobody") for l in outs)


def test_list_asks_says_what_each_is_likely_about(tmp_path):
    w, outs = two_asks_world(tmp_path)
    assert tcli.main(["list", "--asks"], w) == 0
    joined = "\n".join(outs)
    assert ("likely about: beta-app · capability openspec/specs/billing-export/spec.md "
            f"› {SPEC_HEADING}") in joined
    del outs[:]
    assert tcli.main(["list", "--asks", "--json"], w) == 0
    rows = json.loads("\n".join(outs))
    assert {r["about_project"] for r in rows} == {"beta-app"}
    assert all(r["links_state"] == "searched" and r["links"] for r in rows)
    for argv in (["list", "--candidates"], ["list"]):
        del outs[:]
        assert tcli.main(argv, w) == 0
        assert "likely about" not in "\n".join(outs)


def test_a_row_about_its_own_project_without_a_link_prints_no_lead(tmp_path):
    w, outs = make_world(tmp_path, {"acme-app": [("s1", ASK, ASK)]},
                         reg(tmp_path, "acme-app"))
    assert tcli.main(["find"], w) == 0
    del outs[:]
    assert tcli.main(["list", "--asks"], w) == 0
    assert "likely about" not in "\n".join(outs)


# --------------------------------------------------------------------------- #
# the review's fixes
# --------------------------------------------------------------------------- #

def test_a_quote_that_is_not_in_the_rebuilt_digest_is_skipped_and_counted(tmp_path):
    w, outs = make_world(tmp_path, {"acme-app": [("s1", ASK, ASK)]},
                         reg(tmp_path, "acme-app", "beta-app"), get=alias_get(),
                         search=lambda r, q, t: [])
    assert tcli.main(["find"], w) == 0
    pkey = th.project_key((tmp_path / "acme-app").resolve())
    ledger = th.load_ledger(w.state_dir, pkey)
    for record in ledger["threads"].values():           # a record from before: no about
        for key in ("about_project", "about_projects", "links", "links_state",
                    "links_reason"):
            record.pop(key, None)
        record["quote"] = "words that nobody ever said in this session"
    th.save_ledger(w.state_dir, pkey, ledger)
    del outs[:]
    assert tcli.main(["find"], w) == 0
    record = one(w, tmp_path / "acme-app")
    assert "links_state" not in record and "about_project" not in record
    assert any("quote-not-located: 1" in line for line in outs)


def test_a_secondary_name_is_stored_as_the_primary(tmp_path):
    target = tmp_path / "beta-app"
    make_target(tmp_path)
    projects = [{"name": "acme-app", "path": str(tmp_path / "acme-app")},
                {"name": "beta-app", "path": str(target)},
                {"name": "beta-old", "path": str(target)}]
    w, outs = make_world(tmp_path, {"acme-app": [("s1", "build the export in beta-old",
                                                  "build the export in beta-old")]},
                         projects)
    assert tcli.main(["find"], w) == 0
    record = one(w, tmp_path / "acme-app")
    assert record["about_projects"] == ["beta-app"]
    del outs[:]
    assert tcli.main(["list", "--about", "beta-app"], w) == 0
    assert "1 item(s) about beta-app" in "\n".join(outs)
    assert tlinks.about_projects("beta-app and beta-old", "x", ["beta-app", "beta-old"],
                                 None, {"beta-old": "beta-app"}) == ["beta-app"]


def test_a_short_alias_matches_nothing_and_status_says_so(tmp_path):
    names = ["acme-app", "beta-app"]
    assert tlinks.about_projects("use the bi report", "acme-app", names,
                                 {"bi": "beta-app"}) == ["acme-app"]
    assert tlinks.about_projects("use the bill report", "acme-app", names,
                                 {"bill": "beta-app"}) == ["beta-app"]
    w, outs = make_world(tmp_path, {"acme-app": [("s1", ASK, ASK)]},
                         reg(tmp_path, "acme-app", "beta-app"),
                         get=Store({"threads.links.aliases": {"bi": "beta-app"}}))
    assert tcli.main(["find"], w) == 0
    del outs[:]
    assert tcli.main(["status"], w) == 0
    assert any("shorter than 4 characters" in line for line in outs)


def test_a_hyphenated_suffix_and_the_longer_name_wins(tmp_path):
    names = ["acme", "acme-app", "beta-app"]
    aliases = {"billing": "beta-app"}
    assert tlinks.about_projects("tedd a billing-be", "x", names, aliases) == ["beta-app"]
    assert tlinks.about_projects("fix acme-app-ban", "x", names, aliases) == ["acme-app"]
    assert tlinks.about_projects("fix acme-app", "x", names, aliases) == ["acme-app"]
    assert tlinks.about_projects("fix acme-be", "x", names, aliases) == ["acme"]
    assert tlinks.about_projects("billing-abcde", "x", names, aliases) == ["x"]


@pytest.mark.parametrize("value", ["inf", "nan", "-3", "garbage", float("inf"), -1, None])
def test_a_bad_numeric_setting_falls_back_to_the_default(value):
    conf = tlinks.link_settings(Store({"threads.links.timeout_s": value,
                                       "threads.links.max_searches": value}))
    assert conf.timeout_s == tlinks.DEFAULT_TIMEOUT_S
    assert conf.max_searches == tlinks.DEFAULT_MAX_SEARCHES


def test_a_bad_setting_does_not_abort_the_find_run(tmp_path):
    w, _ = make_world(tmp_path, {"acme-app": [("s1", ASK, ASK)]},
                      reg(tmp_path, "acme-app"),
                      get=Store({"threads.links.timeout_s": "inf",
                                 "threads.links.max_searches": "inf"}))
    assert tcli.main(["find"], w) == 0
    assert len(records_of(w, tmp_path / "acme-app")) == 1


def test_a_candidate_that_quotes_the_agent_gets_no_about_and_no_links(tmp_path):
    agent_line = "I will order the dark green paint tomorrow morning"
    quote = "order the dark green paint tomorrow"
    w, _ = make_world(tmp_path, {"acme-app": [("s1", ASK, quote)]},
                      reg(tmp_path, "acme-app", "beta-app"), get=alias_get(),
                      search=lambda r, q, t: [])
    write_session(tmp_path / "sessions", tmp_path / "acme-app", "s1", [
        r_user(ASK, 2), r_assistant(agent_line, 2),
        r_user("thanks, that is all for now", 2), r_assistant("noted", 2)])
    assert tcli.main(["find"], w) == 0
    record = one(w, tmp_path / "acme-app")
    assert record["said_by"] == "agent"
    assert "about_project" not in record and "links_state" not in record
    # and the seen-again branch does not add them either
    assert tcli.main(["find"], w) == 0
    record = one(w, tmp_path / "acme-app")
    assert "about_project" not in record and "links_state" not in record


def test_an_alias_with_regex_metacharacters_is_matched_literally(tmp_path):
    names = ["acme-app", "beta-app"]
    aliases = {"b.l+g(": "beta-app", "a.*e.*": "beta-app"}
    assert tlinks.about_projects("use b.l+g( now", "x", names, aliases) == ["beta-app"]
    assert tlinks.about_projects("use a.*e.* now", "x", names, aliases) == ["beta-app"]
    # as a regex, these words would match
    assert tlinks.about_projects("use bllllg now", "x", names, aliases) == ["x"]
    assert tlinks.about_projects("use abcde now", "x", names, aliases) == ["x"]


@pytest.mark.parametrize("raw, expected", [
    (["billing"], {}), (42, {}), ("not json at all", {}), ("[1, 2]", {}),
    ({"billing": 3, 4: "beta-app", "okay": "beta-app"}, {"okay": "beta-app"}),
    ('{"billing": "beta-app", "x": null}', {"billing": "beta-app"}),
    (None, {})])
def test_an_aliases_setting_of_any_shape_is_read_without_raising(raw, expected):
    conf = tlinks.link_settings(Store({"threads.links.aliases": raw}))
    assert conf.aliases == expected


def test_list_about_json(tmp_path):
    w, outs = two_asks_world(tmp_path)
    assert tcli.main(["list", "--about", "beta-app", "--json"], w) == 0
    rows = json.loads("\n".join(outs))
    assert {r["project"] for r in rows} == {"acme-app", "gamma-app"}
    assert all(r["about_project"] == "beta-app" and r["links"] for r in rows)


def test_max_searches_of_zero_makes_everything_budget(tmp_path):
    def boom(root, query, timeout):
        raise AssertionError("must not search")

    w, outs = make_world(tmp_path, {"acme-app": [("s1", ASK, ASK)]},
                         reg(tmp_path, "acme-app", "beta-app"),
                         get=alias_get(**{"threads.links.max_searches": "0"}), search=boom)
    make_target(tmp_path)
    assert tcli.main(["find"], w) == 0
    record = one(w, tmp_path / "acme-app")
    assert record["links_state"] == "not-searched" and record["links_reason"] == "budget"


def fake_kb(monkeypatch, stdout, code=0):
    seen = {}

    def run(command, **kwargs):
        seen.update(kwargs)
        return types.SimpleNamespace(returncode=code, stdout=stdout, stderr="")

    monkeypatch.setattr(tlinks, "subprocess",
                        types.SimpleNamespace(run=run, TimeoutExpired=subprocess.TimeoutExpired,
                                              DEVNULL=subprocess.DEVNULL))
    return seen


def test_non_json_output_from_the_search_tool_is_failed_and_the_candidate_kept(
        tmp_path, monkeypatch):
    make_target(tmp_path)
    fake_kb(monkeypatch, "set-kb: something odd happened\n")
    w, _ = make_world(tmp_path, {"acme-app": [("s1", ASK, ASK)]},
                      reg(tmp_path, "acme-app", "beta-app"), get=alias_get())
    assert tcli.main(["find"], w) == 0
    assert one(w, tmp_path / "acme-app")["links_reason"] == "failed"


def test_a_notice_line_before_and_text_after_the_document_are_tolerated(
        tmp_path, monkeypatch):
    make_target(tmp_path)
    doc = json.dumps({"hits": [{"path": "openspec/specs/x/spec.md", "heading": "H"}]},
                     indent=1)
    fake_kb(monkeypatch, "sac: a notice\n" + doc + "\ntrailing { words\n")
    w, _ = make_world(tmp_path, {"acme-app": [("s1", ASK, ASK)]},
                      reg(tmp_path, "acme-app", "beta-app"), get=alias_get())
    assert tcli.main(["find"], w) == 0
    assert one(w, tmp_path / "acme-app")["links"][0]["kind"] == "capability"


def test_the_child_gets_a_reduced_environment(tmp_path, monkeypatch):
    make_target(tmp_path)
    monkeypatch.setenv("SOME_API_TOKEN", "x")
    monkeypatch.setenv("SET_CONFIG_DIR", str(tmp_path))
    seen = fake_kb(monkeypatch, json.dumps({"hits": []}))
    assert tlinks.kb_search(tmp_path / "beta-app", "words", 5.0) == []
    assert "SOME_API_TOKEN" not in seen["env"] and "SET_CONFIG_DIR" in seen["env"]
    assert "PATH" in seen["env"]


def test_a_busy_ledger_leaves_the_links_for_the_next_run_and_is_counted(
        tmp_path, caplog, monkeypatch):
    w, outs = make_world(tmp_path, {"acme-app": [("s1", ASK, ASK)]},
                         reg(tmp_path, "acme-app", "beta-app"), get=alias_get(),
                         search=lambda r, q, t: [])
    assert tcli.main(["find"], w) == 0
    pkey = th.project_key((tmp_path / "acme-app").resolve())
    ledger = th.load_ledger(w.state_dir, pkey)
    for record in ledger["threads"].values():
        record.pop("links_state", None)
    th.save_ledger(w.state_dir, pkey, ledger)

    class Busy:
        def __init__(self, directory): pass
        def __enter__(self): return False
        def __exit__(self, *exc): return None

    entries = [("acme-app", (tmp_path / "acme-app").resolve(), ("acme-app",))]
    tally = tfinder._new_link_tally()
    monkeypatch.setattr(th, "ScanLock", Busy)
    with caplog.at_level(logging.INFO):
        tfinder._link_pass(w, tlinks.link_settings(w.get), tfinder.settings(w.get),
                           w.state_dir, entries, {}, ["acme-app"], tally)
    assert tally["reasons"] == {"ledger-busy": 1}
    assert "busy" in caplog.text and "1 record(s)" in caplog.text


def test_the_seen_again_branch_never_puts_about_onto_a_record_stored_as_the_agents(tmp_path):
    w, _ = make_world(tmp_path, {"acme-app": [("s1", ASK, ASK)]},
                      reg(tmp_path, "acme-app", "beta-app"), get=alias_get(),
                      search=lambda r, q, t: [])
    assert tcli.main(["find"], w) == 0
    pkey = th.project_key((tmp_path / "acme-app").resolve())
    ledger = th.load_ledger(w.state_dir, pkey)
    for record in ledger["threads"].values():
        record["said_by"] = "agent"
        for key in ("about_project", "about_projects", "links", "links_state",
                    "links_reason"):
            record.pop(key, None)
    th.save_ledger(w.state_dir, pkey, ledger)
    # the session grows, so it is read again and the same quote is seen again
    write_session(tmp_path / "sessions", tmp_path / "acme-app", "s1", [
        r_user(ASK, 2), r_assistant("on it", 2), r_user("thanks, that is all for now", 2),
        r_assistant("noted", 2), r_user("one more thing please", 2), r_assistant("ok", 2)])
    assert tcli.main(["find"], w) == 0
    record = one(w, tmp_path / "acme-app")
    assert record["said_by"] == "agent"
    assert "about_project" not in record and "links_state" not in record
