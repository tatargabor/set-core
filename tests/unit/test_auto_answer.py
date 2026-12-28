"""The decider's core — `set_orch.fleet.auto_answer` (fleet-auto-answer, group 2).

The parser, the exclusions and the allow rule are pure and tested as tables, in both
directions. The fork and its bound are driven through a real fake `claude` script on PATH,
because what matters there — the argv, the process group, what is left alive — is a property
of real processes. The reference check reads a real transcript file in the runtime's shape.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from set_orch.fleet import auto_answer as aa

SID = "62a7c924-aa83-4969-9122-bbe6b2890df8"
ASKED = 2_000_000_000.0


def cfg(**over):
    store = {k: v for k, v in over.items() if v is not None}
    return lambda key, project=None, default=None: store.get(key, default)


def q(key="Q1", text="Which release colour?", options=("TEAL", "ORANGE"), multi=False):
    return aa.Question(key=key, text=text, options=list(options), multi=multi)


def env_of(*questions):
    return {"questions": [{"id": "relay-x", "key": x.key, "question": x.text, "optionsList": x.options,
                           "multi": x.multi, "audience": "DEV", "source": "p · s", "valasz_tar": "/a"}
                          for x in questions]}


# --------------------------------------------------------------------------- 2.1

def test_config_defaults():
    get = cfg()
    assert aa.enabled(get) is False and aa.forward_command(get) == ""
    assert aa.window_s(get) == 60.0 and aa.likely_min(get) == 0.8
    assert aa.fallback_model(get) == "sonnet" and aa.log_days(get) == 90
    assert aa.never_patterns(get) == [] and aa.extra_paths(get) == []


def test_config_values_and_bad_values():
    get = cfg(**{aa.KEY_ENABLED: "true", aa.KEY_WINDOW: "15", aa.KEY_LIKELY_MIN: "0.9",
                 aa.KEY_NEVER: '["szallitolevel", "invoice"]', aa.KEY_EXTRA: "docs/decisions.md\nnotes/"})
    assert aa.enabled(get) and aa.window_s(get) == 15.0 and aa.likely_min(get) == 0.9
    assert aa.never_patterns(get) == ["szallitolevel", "invoice"]
    assert aa.extra_paths(get) == ["docs/decisions.md", "notes/"]
    bad = cfg(**{aa.KEY_LIKELY_MIN: "1.5", aa.KEY_WINDOW: "soon"})
    assert aa.likely_min(bad) == 0.8 and aa.window_s(bad) == 60.0


# --------------------------------------------------------------------------- 2.2

def reply(**entry):
    base = {"key": "Q1", "choice": "TEAL", "tier": "decided", "confidence": 0.95, "outward": False,
            "references": [{"kind": "operator", "quote": "the release color is TEAL"}]}
    base.update(entry)
    return json.dumps({"answers": [base]})


def test_parser_accepts_a_sourced_decision():
    answers, refused = aa.parse_decision(reply(), [q()], aa.KIND_ASK)
    assert refused == {} and answers["Q1"].choice == "TEAL" and answers["Q1"].claimed_tier == "decided"
    assert answers["Q1"].references[0].kind == "operator"


def test_parser_reads_a_fenced_or_prose_wrapped_reply():
    wrapped = "Here it is:\n```json\n" + reply() + "\n```\nDone."
    assert "Q1" in aa.parse_decision(wrapped, [q()], aa.KIND_ASK)[0]


@pytest.mark.parametrize("raw,reason", [
    ("not json at all", "no JSON object in the reply"),
    (reply(tier=None), "missing or unknown tier"),
    (reply(tier="certain"), "missing or unknown tier"),
    (reply(references=[]), "tier decided without a reference"),
    (reply(tier="found", references=[{"kind": "file", "quote": "x" * 20}]), "tier found without a reference"),
    (reply(tier="likely", confidence=None, references=[]), "likely without a confidence in [0, 1]"),
    (reply(tier="likely", confidence=1.4, references=[]), "likely without a confidence in [0, 1]"),
    (reply(choice="PURPLE"), "choice outside the options"),
    (reply(choice=None), "abstained"),
    (json.dumps({"answers": [{"key": "Q2", "choice": "TEAL"}]}), "no entry for the question"),
])
def test_parser_refuses(raw, reason):
    answers, refused = aa.parse_decision(raw, [q()], aa.KIND_ASK)
    assert answers == {} and refused == {"Q1": reason}


def test_continuation_choice_may_be_free_text():
    c = q(text="What next?", options=["→ Promote", "→ Release note"])
    answers, refused = aa.parse_decision(reply(choice="Write the tests first", tier="likely", confidence=0.9,
                                               references=[]), [c], aa.KIND_CONTINUATION)
    assert refused == {} and answers["Q1"].choice == "Write the tests first"


def test_multi_select_needs_options_from_the_list():
    m = q(options=["A", "B", "C"], multi=True)
    ok, _ = aa.parse_decision(reply(choice=["A", "C"]), [m], aa.KIND_ASK)
    assert ok["Q1"].choice == "A, C"
    no, refused = aa.parse_decision(reply(choice=["A", "Z"]), [m], aa.KIND_ASK)
    assert no == {} and refused["Q1"] == "not a valid choice"


def test_one_bad_answer_does_not_sink_the_other():
    raw = json.dumps({"answers": [
        {"key": "Q1", "choice": "TEAL", "tier": "likely", "confidence": 0.9},
        {"key": "Q2", "choice": "nope", "tier": "likely", "confidence": 0.9}]})
    answers, refused = aa.parse_decision(raw, [q(), q("Q2", options=["yes", "no"])], aa.KIND_ASK)
    assert set(answers) == {"Q1"} and refused == {"Q2": "choice outside the options"}


# --------------------------------------------------------------------------- 2.3

@pytest.mark.parametrize("text,family", [
    ("May I push the 11 commits?", "push"),
    ("Mehet a push?", "push"),
    ("Pusholjam?", "push"),
    ("Publish the page now?", "publish"),
    ("Cut the release now?", "publish"),
    ("Release the fix today?", "publish"),
    ("Ship it?", "publish"),
    ("Deploy to staging?", "deploy"),
    ("Élesítsük a javítást?", "deploy"),
    ("Run it against production?", "production"),
    ("Futtassam élesben?", "production"),
    ("Send the summary to the client?", "send"),
    ("Küldjem el a levelet?", "send"),
    ("Email the report?", "send"),
    ("Should I email it to the client?", "send"),
    ("I emailed nobody yet; email them now?", "send"),
    ("Delete the old branch?", "delete"),
    ("Töröljem a régi ágat?", "delete"),
    ("drop table orders?", "delete"),
    ("Pay the invoice?", "pay"),
    ("Fizessük ki?", "pay"),
    ("Rotate the API key?", "credential"),
    ("Change the password?", "credential"),
    ("Add meg a jelszót?", "credential"),
])
def test_each_family_fires(text, family):
    assert family in aa.outward_hits([text])


@pytest.mark.parametrize("text", [
    "Which products page should we start with?",   # prod / production
    "Is the payload size right?",                   # pay
    "Is the repayment-free plan fine?",             # pay inside a word
    "Which tokenizer?",                             # token is not a credential on its own
    "Which release colour should the banner use?",  # about a release, not releasing
    "Use the elegant layout?",                      # eles (élesít) as a substring
    "Keep the products and the prodigy tests?",
    "The admin requires approval before email is read. Change the setting?",  # email as a noun
])
def test_a_substring_of_a_pattern_word_does_not_fire(text):
    assert aa.outward_hits([text]) == []


def test_never_patterns_extend_and_a_broken_one_is_literal():
    assert aa.outward_hits(["Generate the szállítólevél?"], ["szallitolevel"]) == ["never_patterns"]
    assert aa.outward_hits(["open (paren"], ["(paren"]) == ["never_patterns"]


def test_exclusion_sides():
    plain = q(text="Which colour?", options=["TEAL", "ORANGE"])
    assert aa.exclusion(aa.KIND_PERMISSION, plain, "Allow", False) == "permission prompt"
    assert aa.exclusion(aa.KIND_ASK, plain, "TEAL", False) is None
    # AC-9: the model says not outward, the question mentions deploying
    assert aa.exclusion(aa.KIND_ASK, q(text="Deploy now?", options=["Yes", "No"]), "Yes", False)
    # the model's flag alone excludes
    assert aa.exclusion(aa.KIND_ASK, plain, "TEAL", True) == "outward step: flagged by the model"
    # the CHOSEN answer is checked
    assert aa.exclusion(aa.KIND_CONTINUATION, q(text="Next?", options=[]), "push it", False)
    assert aa.exclusion(aa.KIND_ASK, q(text="How do we go on?", options=["Push to main", "Keep it local"]),
                        "Push to main", False) == "outward step: push"


# The owner's decision (2026-11-24): block only when the CHOSEN answer is the outward step.
# Each case below is either one of the two live false exclusions, or the guard that keeps
# the narrowing from opening the door it must keep shut.

def test_an_option_not_chosen_does_not_exclude():
    """Was: an option alone excluded. Measured live: 'Install both' blocked by 'Push set-core'."""
    assert aa.exclusion(aa.KIND_ASK, q(text="How do we go on?", options=["Push to main", "Keep it local"]),
                        "Keep it local", False) is None


def test_the_live_install_both_case_is_allowed():
    text = ("set-core desk: the roll is done on 40 trees. Everything is committed locally and nothing is "
            "pushed. Two trees never had auto-clear. Should I do a full first install there?")
    assert aa.exclusion(aa.KIND_ASK, q(text=text, options=["Leave as is", "Install both", "Push set-core"]),
                        "Install both", False) is None


def test_the_live_check_about_a_deletion_is_allowed():
    choice = "→ Ellenőrizd, hogy a cegadat és a crm válaszolt-e a hook copy-k törléséről."
    assert aa.exclusion(aa.KIND_CONTINUATION, q(text="Finished; what next?", options=[choice]), choice, False) is None
    assert aa.exclusion(aa.KIND_CONTINUATION, q(text="Next?", options=[]),
                        "Check whether the deletion of the old branches finished", False) is None


@pytest.mark.parametrize("text,choice", [
    ("May I push the 11 commits?", "Yes"),
    ("May I push the 11 commits?", "Yes, go ahead and do that now please"),
    ("Mehet a push?", "Mehet"),
    ("Töröljem a régi ágat?", "Igen"),
    ("Push now or after the review?", "Now"),
    ("Deploy now?", "OK"),
    ("Should I send the summary to the client?", "Sure"),
])
def test_consent_to_an_outward_question_still_excludes(text, choice):
    assert aa.exclusion(aa.KIND_ASK, q(text=text, options=[choice, "No"]), choice, False)


@pytest.mark.parametrize("choice", [
    "Check the replies, then delete the old branches",     # a verb after a read-only lead
    "Ellenőrizd, majd töröld a régi ágat",
    "Push the fix and close the ticket",
    "Küldd el a levelet",
    "Deploy to staging",
])
def test_an_outward_verb_in_the_chosen_answer_still_excludes(choice):
    assert aa.exclusion(aa.KIND_CONTINUATION, q(text="Next?", options=[choice]), choice, False)


def test_a_negated_mention_does_not_count_but_a_plain_one_does():
    assert aa.exclusion(aa.KIND_ASK, q(text="Nothing is pushed yet. Keep going?", options=["Yes", "No"]),
                        "Yes", False) is None
    assert aa.exclusion(aa.KIND_ASK, q(text="Do not wait for CI. Push now?", options=["Yes", "No"]),
                        "Yes", False) == "outward step: push"


# --------------------------------------------------------------------------- 2.4

@pytest.mark.parametrize("tier,conf,excluded,outcome", [
    ("decided", 0.0, None, "allowed"),
    ("found", 0.1, None, "allowed"),
    ("likely", 0.8, None, "allowed"),
    ("likely", 0.79, None, "below-bar"),
    ("likely", 0.0, None, "below-bar"),
    ("decided", 1.0, "permission prompt", "excluded"),
    ("found", 1.0, "outward step: publish", "excluded"),
    ("likely", 1.0, "outward step: flagged by the model", "excluded"),
    ("", 1.0, None, "below-bar"),
])
def test_allow_table(tier, conf, excluded, outcome):
    assert aa.allow(tier, conf, excluded, 0.8) == outcome


# --------------------------------------------------------------------------- 2.5a

def kb_run(stdout="", code=0, exc=None):
    seen = {}

    def run(argv, **kw):
        seen["argv"], seen["cwd"] = argv, kw.get("cwd")
        if exc:
            raise exc
        return SimpleNamespace(returncode=code, stdout=stdout)
    return run, seen


def test_kb_hits_reach_the_candidates(monkeypatch):
    monkeypatch.setattr(aa.shutil, "which", lambda n: "/bin/set-kb")
    run, seen = kb_run(json.dumps({"hits": [{"path": "docs/colours.md", "headingPath": "Release > Colour",
                                             "snippet": "The release colour is TEAL."}]}))
    hits, note = aa.kb_candidates([q()], "/proj", run=run, refresh=lambda e, c: None)
    assert hits == [{"path": "docs/colours.md", "heading": "Release > Colour", "excerpt": "The release colour is TEAL."}]
    assert note == "kb: 1 hit(s)" and seen["cwd"] == "/proj"
    assert seen["argv"][:5] == ["/bin/set-kb", "search", "--json", "--no-reindex", "--limit"]
    assert "TEAL" in seen["argv"][-1] and "Which release colour?" in seen["argv"][-1]
    prompt = aa.build_prompt(aa.KIND_ASK, [q()], hits, [])
    assert "docs/colours.md" in prompt and "The release colour is TEAL." in prompt


@pytest.mark.parametrize("run_args,why", [
    ({"code": 2}, "exit 2"),
    ({"stdout": "<html>"}, "no hits list"),
    ({"exc": subprocess.TimeoutExpired("set-kb", 30)}, "timed out"),
    ({"exc": OSError("x")}, "OSError"),
])
def test_kb_failure_is_noted_not_fatal(monkeypatch, run_args, why):
    monkeypatch.setattr(aa.shutil, "which", lambda n: "/bin/set-kb")
    run, _ = kb_run(**run_args)
    hits, note = aa.kb_candidates([q()], "/proj", run=run, refresh=lambda e, c: None)
    assert hits == [] and note.startswith("kb: not used") and why in note


def test_kb_missing_binary(monkeypatch):
    monkeypatch.setattr(aa.shutil, "which", lambda n: None)
    assert aa.kb_candidates([q()], "/proj") == ([], "kb: not used (set-kb not on PATH)")


# --------------------------------------------------------------------------- 2.5: the launch

class Plan:
    def __init__(self, provider, model, env=None, args=()):
        self.provider, self.model, self.env, self.unset, self.args = provider, model, env or {}, ("ANTHROPIC_API_KEY",), args

    def launch_args(self, caller):
        add = list(self.args)
        if "--model" not in caller:
            add += ["--model", self.model]
        return tuple(add)


def write_transcript(path: Path, entries):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(e) + "\n" for e in entries), encoding="utf-8")
    return path


def iso(epoch):
    return datetime.fromtimestamp(epoch, tz=timezone.utc).isoformat().replace("+00:00", "Z")


def assistant(model, at=ASKED - 10):
    return {"type": "assistant", "timestamp": iso(at), "message": {"model": model, "content": [{"type": "text", "text": "ok"}]}}


def user(text, at=ASKED - 20, meta=False):
    e = {"type": "user", "timestamp": iso(at), "message": {"role": "user", "content": text}}
    if meta:
        e["isMeta"] = True
    return e


def test_an_inherited_unit_record_does_not_override_the_measured_model(tmp_path):
    """Measured live (5.2): a haiku session in a tmux server inside an Opus agent's scope
    was forked on Opus, because the unit's record belonged to the OTHER agent."""
    t = write_transcript(tmp_path / "t.jsonl", [assistant("claude-haiku-5-5")])
    launch = aa.session_launch(SID, t, pid_of=lambda s: 4242, unit=lambda p: "set-agent-other.scope",
                               record_get=lambda u: {"provider": "glm", "model": "glm-4.6"},
                               resolve=lambda **k: pytest.fail("the record's provider must not be resolved"),
                               catalogue=lambda: {"providers": [{"name": "glm", "models": ["glm-4.6"]}]})
    assert launch.argv == ["claude", "--model", "claude-haiku-5-5"] and launch.source == "transcript"
    same = aa.session_launch(SID, t, pid_of=lambda s: 4242, unit=lambda p: "set-agent-other.scope",
                             record_get=lambda u: {"provider": "anthropic", "model": "opus"},
                             resolve=lambda provider=None, model=None: Plan(provider, "opus"),
                             catalogue=lambda: {"providers": []})
    assert same.argv == ["claude", "--model", "claude-haiku-5-5"], "the record's provider, the measured model"


def test_without_a_measured_model_the_record_is_used(tmp_path):
    t = write_transcript(tmp_path / "t.jsonl", [user("hello")])
    launch = aa.session_launch(SID, t, pid_of=lambda s: 4242, unit=lambda p: "u.scope",
                               record_get=lambda u: {"provider": "glm", "model": "glm-4.6"},
                               resolve=lambda provider=None, model=None: Plan(provider, model, env={"X": "1"}),
                               catalogue=lambda: {"providers": []})
    assert launch.argv == ["claude", "--model", "glm-4.6"] and launch.source == "record"


def test_launch_from_the_fleet_record_wins(tmp_path):
    t = write_transcript(tmp_path / "t.jsonl", [assistant("glm-4.6")])
    seen = {}

    def resolve(provider=None, model=None):
        seen["args"] = (provider, model)
        return Plan(provider, model, env={"ANTHROPIC_BASE_URL": "https://glm.example"})
    launch = aa.session_launch(SID, t, pid_of=lambda s: 4242, unit=lambda p: "set-agent-a1.scope",
                               record_get=lambda u: {"provider": "glm", "model": "glm-4.6"} if u == "set-agent-a1.scope" else None,
                               resolve=resolve, catalogue=lambda: {"providers": [{"name": "glm", "models": ["glm-4.6"]}]})
    assert seen["args"] == ("glm", "glm-4.6") and launch.source == "record"
    assert launch.argv == ["claude", "--model", "glm-4.6"] and launch.env == {"ANTHROPIC_BASE_URL": "https://glm.example"}
    assert launch.unset == ("ANTHROPIC_API_KEY",)


def test_launch_from_the_transcript_model(tmp_path):
    t = write_transcript(tmp_path / "t.jsonl", [assistant("claude-opus-5-5", ASKED - 30), assistant("claude-haiku-5-5")])
    launch = aa.session_launch(SID, t, pid_of=lambda s: None, record_get=lambda u: None,
                               resolve=lambda **k: pytest.fail("no resolve for the CLI's own login"),
                               catalogue=lambda: {"providers": []})
    assert launch.argv == ["claude", "--model", "claude-haiku-5-5"] and launch.env == {}


def test_a_glm_session_forks_on_the_glm_plan(tmp_path):
    """The same plan `set-glm` resolves: its env, and the session's own measured model."""
    from set_orch.providers import UnknownModel
    t = write_transcript(tmp_path / "t.jsonl", [assistant("glm-5.3-flash")])
    calls = []

    def resolve(provider=None, model=None):
        calls.append((provider, model))
        return Plan(provider, model or "glm-4.6", env={"ANTHROPIC_BASE_URL": "https://z"})
    launch = aa.session_launch(SID, t, pid_of=lambda s: None, record_get=lambda u: None, resolve=resolve,
                               catalogue=lambda: {"providers": [{"name": "anthropic", "models": ["opus"]},
                                                                {"name": "glm", "models": ["glm-5.3-flash"]}]})
    assert calls == [("glm", "glm-5.3-flash")] and launch.provider == "glm"
    assert launch.argv == ["claude", "--model", "glm-5.3-flash"] and launch.env["ANTHROPIC_BASE_URL"] == "https://z"

    def strict(provider=None, model=None):
        if model:
            raise UnknownModel("no")
        return Plan(provider, "glm-4.6", env={"ANTHROPIC_BASE_URL": "https://z"})
    launch = aa.session_launch(SID, t, pid_of=lambda s: None, record_get=lambda u: None, resolve=strict,
                               catalogue=lambda: {"providers": [{"name": "glm", "models": ["glm-5.3-flash"]}]})
    assert launch.argv == ["claude", "--model", "glm-5.3-flash"], "the session's model wins over the default"


def test_an_unplaceable_model_is_not_forked_on_a_guess(tmp_path):
    t = write_transcript(tmp_path / "t.jsonl", [assistant("mystery-1")])
    assert aa.session_launch(SID, t, pid_of=lambda s: None, record_get=lambda u: None,
                             catalogue=lambda: {"providers": []}) is None


def test_auto_answer_model_never_reaches_a_fork():
    """AC-6e: `auto_answer.model` applies to the fallback only."""
    launch = aa.Launch(argv=["claude", "--model", "claude-haiku-5-5"], env={}, unset=(), provider="anthropic",
                       model="claude-haiku-5-5", source="transcript")
    argv = aa.fork_argv(launch, SID)
    assert argv.count("--model") == 1 and argv[argv.index("--model") + 1] == "claude-haiku-5-5"
    assert ["--resume", SID] == argv[argv.index("--resume"):argv.index("--resume") + 2]
    for flag in ("--fork-session", "--no-session-persistence", "--strict-mcp-config", "-p"):
        assert flag in argv
    assert argv[argv.index("--tools") + 1] == "Read"
    fb = aa.fallback_argv("sonnet")
    assert "--fork-session" not in fb and "--resume" not in fb and fb[fb.index("--model") + 1] == "sonnet"


def test_b424_fork_and_fallback_restrict_tools_to_read_and_preserve_settings():
    """B-424: decider forks and fallbacks restrict `--tools` to `Read` (no `Grep`/`Glob`
    disk-walk surface) while keeping `disableAllHooks: True` and omitting `--setting-sources`
    so `permissions.deny` and project/user rules remain intact."""
    launch = aa.Launch(
        argv=["claude", "--model", "glm-5.3-flash", "--settings", json.dumps({"env": {"FOO": "1"}})],
        env={}, unset=(), provider="glm", model="glm-5.3-flash", source="record",
    )
    for argv in (aa.fork_argv(launch, SID), aa.fallback_argv("sonnet")):
        assert argv[argv.index("--tools") + 1] == "Read"
        assert "--setting-sources" not in argv
        settings = json.loads(argv[argv.index("--settings") + 1])
        assert settings["disableAllHooks"] is True
    merged_settings = json.loads(aa.fork_argv(launch, SID)[aa.fork_argv(launch, SID).index("--settings") + 1])
    assert merged_settings["env"] == {"FOO": "1"}


# --------------------------------------------------------------------------- 2.5 / 3.4b: real processes

def fake_claude(tmp_path: Path, body: str) -> Path:
    bindir = tmp_path / "bin"
    bindir.mkdir(exist_ok=True)
    exe = bindir / "claude"
    exe.write_text(f"#!{sys.executable}\nimport json, os, subprocess, sys, time\n{body}\n")
    exe.chmod(0o755)
    return bindir


def test_fork_runs_with_its_argv_and_guard(tmp_path, monkeypatch):
    record = tmp_path / "argv.json"
    bindir = fake_claude(tmp_path, f"""
json.dump({{"argv": sys.argv[1:], "guard": os.environ.get("{aa.GUARD_ENV}"),
           "unset": "ANTHROPIC_API_KEY" in os.environ, "base": os.environ.get("ANTHROPIC_BASE_URL"),
           "stdin": sys.stdin.read()}}, open({str(record)!r}, "w"))
print(json.dumps({{"result": "{{}}", "usage": {{"cache_read_input_tokens": 9}}}}))""")
    monkeypatch.setenv("PATH", f"{bindir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "should-be-removed")
    launch = aa.Launch(argv=["claude", "--model", "glm-5.3-flash"], env={"ANTHROPIC_BASE_URL": "https://z"},
                       unset=("ANTHROPIC_API_KEY",), provider="glm", model="glm-5.3-flash", source="record")
    out, reason = aa.run_bounded(aa.fork_argv(launch, SID), "PROMPT", cwd=str(tmp_path), env=launch.env,
                                 unset=launch.unset, timeout=20)
    seen = json.loads(record.read_text())
    assert reason == "ok" and aa.result_text(out)[1]["cache_read_input_tokens"] == 9
    assert "--fork-session" in seen["argv"] and SID in seen["argv"] and "glm-5.3-flash" in seen["argv"]
    assert seen["guard"] == "1" and seen["unset"] is False and seen["base"] == "https://z"
    assert seen["stdin"] == "PROMPT"


def test_non_zero_exit_is_no_decision(tmp_path, monkeypatch):
    bindir = fake_claude(tmp_path, "sys.exit(3)")
    monkeypatch.setenv("PATH", f"{bindir}{os.pathsep}{os.environ['PATH']}")
    assert aa.run_bounded(["claude", "-p"], "x", cwd=str(tmp_path), env={}, timeout=20) == (None, "exited 3")


def _alive(pids):
    alive = []
    for pid in pids:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            continue
        # a zombie is not alive: it holds no resources and runs nothing
        try:
            state = Path(f"/proc/{pid}/stat").read_text().split(")")[-1].split()[0]
        except OSError:
            continue
        if state != "Z":
            alive.append(pid)
    return alive


def test_the_bound_kills_the_whole_group(tmp_path, monkeypatch):
    """3.4b / AC-15: a fork that spawned a child and hangs leaves nothing alive after its bound."""
    pids = tmp_path / "pids"
    bindir = fake_claude(tmp_path, f"""
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
open({str(pids)!r}, "w").write(f"{{os.getpid()}} {{child.pid}}")
time.sleep(120)""")
    monkeypatch.setenv("PATH", f"{bindir}{os.pathsep}{os.environ['PATH']}")
    t0 = time.monotonic()
    out, reason = aa.run_bounded(["claude", "-p"], "x", cwd=str(tmp_path), env={}, timeout=2)
    assert out is None and reason.startswith("timed out") and time.monotonic() - t0 < 15
    both = [int(p) for p in pids.read_text().split()]
    assert len(both) == 2 and _alive(both) == []


def test_a_child_left_after_a_normal_exit_is_swept(tmp_path, monkeypatch):
    """AC-14: the fork answered and exited, but a child it started is still the fork's."""
    pids = tmp_path / "pids"
    bindir = fake_claude(tmp_path, f"""
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
open({str(pids)!r}, "w").write(str(child.pid))
print("{{}}")""")
    monkeypatch.setenv("PATH", f"{bindir}{os.pathsep}{os.environ['PATH']}")
    out, reason = aa.run_bounded(["claude", "-p"], "x", cwd=str(tmp_path), env={}, timeout=20)
    assert reason == "ok"
    time.sleep(0.3)
    assert _alive([int(pids.read_text())]) == []


# --------------------------------------------------------------------------- 2.5b

def answer_with(*refs, tier="decided", conf=0.9):
    return aa.Answer(key="Q1", choice="TEAL", claimed_tier=tier, confidence=conf, outward=False, references=list(refs))


def test_operator_quote_checks_out(tmp_path):
    t = write_transcript(tmp_path / "t.jsonl", [user("I decided: the release color is TEAL, not orange.")])
    a = aa.check_references(answer_with(aa.Reference("operator", "the release color   is TEAL")),
                            aa.operator_turns(t, ASKED), str(tmp_path))
    assert a.tier == "decided" and a.references[0].checked is True


@pytest.mark.parametrize("entries", [
    # the words are the AGENT's, not the operator's
    [{"type": "assistant", "timestamp": iso(ASKED - 5),
      "message": {"content": [{"type": "text", "text": "the release color is TEAL"}]}}],
    # the operator said it, but only AFTER the question
    [user("the release color is TEAL", at=ASKED + 5)],
    # injected by the harness, not said by the operator
    [user("<system-reminder>the release color is TEAL</system-reminder>")],
    [user("the release color is TEAL", meta=True)],
    [user("<task-notification> the release color is TEAL")],
    # a tool result is not a turn
    [{"type": "user", "timestamp": iso(ASKED - 5),
      "message": {"content": [{"type": "tool_result", "content": "the release color is TEAL"}]}}],
])
def test_operator_quote_that_does_not_count(tmp_path, entries):
    """AC-4a: a quote that does not check out drops the tier to likely."""
    t = write_transcript(tmp_path / "t.jsonl", entries)
    a = aa.check_references(answer_with(aa.Reference("operator", "the release color is TEAL")),
                            aa.operator_turns(t, ASKED), str(tmp_path))
    assert a.tier == "likely" and a.references[0].checked is False
    assert aa.allow(a.tier, a.confidence, None, 0.95) == "below-bar"


# --- the carriers the operator's words actually arrive in (measured 2026-11-26) ---------

def queued(text, at=ASKED - 20, origin=None, mode="prompt"):
    att = {"type": "queued_command", "prompt": text, "commandMode": mode}
    if origin is not None:
        att["origin"] = origin
    return {"type": "attachment", "timestamp": iso(at), "attachment": att}


def asked_result(pairs, at=ASKED - 20, old=False):
    body = ", ".join(f'"{qq}"="{aa_}"' for qq, aa_ in pairs)
    text = (f"The user answered: {body}. Read the answers carefully — they may request clarification."
            if old else f"Your questions have been answered: {body}. You can now continue with these answers in mind.")
    return {"type": "user", "timestamp": iso(at), "message": {"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": "toolu_1", "content": text}]}}


def relay_continue(text, at=ASKED - 20):
    return user("<task-notification>\n<summary>Stop hook feedback</summary>\n</task-notification>\n<system-reminder>\n"
                "Stop hook blocking error from command \"Stop\": The owner answered from the relay channel "
                f"(they are away from this terminal). Continue with this instruction: {text}\n</system-reminder>", at=at)


@pytest.mark.parametrize("entries", [
    # typed while the agent worked: the runtime stores it as a queued command, not a user entry
    [queued("the release color is TEAL", origin={"kind": "human"})],
    [queued("the release color is TEAL")],                       # an older runtime: no origin
    # his answer to an earlier question, at the terminal or through the relay
    [asked_result([("Which colour this time?", "the release color is TEAL")])],
    [asked_result([("Which machine?", "MacBook"), ("Which colour?", "the release color is TEAL")], old=True)],
    [asked_result([("Which colour?", " the release color is TEAL ")], old=True)],
    # his answer to a finished turn, from the relay channel
    [relay_continue("the release color is TEAL")],
])
def test_operator_words_in_every_carrier(tmp_path, entries):
    t = write_transcript(tmp_path / "t.jsonl", entries)
    a = aa.check_references(answer_with(aa.Reference("operator", "the release color is TEAL")),
                            aa.operator_turns(t, ASKED), str(tmp_path))
    assert a.tier == "decided" and a.references[0].checked is True


@pytest.mark.parametrize("entries", [
    # the agent's own question text inside the answered result is not the operator's
    [asked_result([("Is the release color is TEAL fine?", "no")])],
    # an answer marked as written by the auto-answer decider itself is not the operator's (B-418),
    # even when it contains quotes that would split the legacy regex
    [asked_result([("Which colour?", "the release color is TEAL [via auto-answer]")])],
    [{
        **asked_result([("What next?", 'Rename "the release color is TEAL". Then run tests [via auto-answer]')]),
        "toolUseResult": {
            "questions": [{"question": "What next?"}],
            "answers": {"What next?": 'Rename "the release color is TEAL". Then run tests [via auto-answer]'},
        },
    }],
    # a queued task notification, a peer session, a subagent
    [queued("<task-notification> the release color is TEAL", mode="task-notification")],
    [queued("the release color is TEAL", origin={"kind": "peer", "from": "uds:/x.sock"})],
    [queued('<cross-session-message from="x">the release color is TEAL</cross-session-message>')],
    [user('<cross-session-message from="x">the release color is TEAL</cross-session-message>')],
    [{**user("the release color is TEAL"), "origin": {"kind": "task-notification"}}],
    # queued after the question
    [queued("the release color is TEAL", at=ASKED + 5)],
])
def test_carriers_that_are_not_the_operator(tmp_path, entries):
    t = write_transcript(tmp_path / "t.jsonl", entries)
    a = aa.check_references(answer_with(aa.Reference("operator", "the release color is TEAL")),
                            aa.operator_turns(t, ASKED), str(tmp_path))
    assert a.tier == "likely" and a.references[0].checked is False


@pytest.mark.parametrize("entry", [relay_continue("Check whether box2 came back."),
                                   asked_result([("Which first?", "Check whether box2 came back.")])])
def test_what_the_auto_answer_wrote_is_not_evidence(tmp_path, entry):
    """Measured 2026-11-26 20:10: the fork cited the continuation the auto-answer itself had
    written at 19:43 as the operator's words. A proposal must not prove the next one."""
    t = write_transcript(tmp_path / "t.jsonl", [entry])
    ref = aa.Reference("operator", "Check whether box2 came back.")
    a = aa.check_references(answer_with(ref), aa.operator_turns(t, ASKED, ["→ Check whether box2 came back."]),
                            str(tmp_path))
    assert ref.checked is False and a.tier == "likely"
    # the same words, said by him, still count
    a = aa.check_references(answer_with(aa.Reference("operator", "Check whether box2 came back.")),
                            aa.operator_turns(t, ASKED, ["something else entirely"]), str(tmp_path))
    assert a.tier == "decided"


def test_own_written_answers_reads_only_this_sessions_writes(tmp_path):
    log = tmp_path / "decisions.jsonl"
    rows = [{"session": "s1", "outcome": "written", "choice": "→ Do the next step."},
            {"session": "s1", "outcome": "below-bar", "choice": "Not written"},
            {"session": "s2", "outcome": "written", "choice": "Other session"}]
    log.write_text("".join(json.dumps(r) + "\n" for r in rows))
    assert aa.own_written_answers("s1", log) == ["→ Do the next step.", "Do the next step."]
    assert aa.own_written_answers("", log) == []
    assert aa.own_written_answers("s1", tmp_path / "missing.jsonl") == []


@pytest.mark.parametrize("quote,turn", [
    ("akkor a képernyőseket vedd fel legyen meg!", "akkor a képernyősekezt vedd fel legyne meg!"),  # measured
    ("fixáld a hibákat, válaszold meg", "fixald a hibakat, valaszold meg akérdéseket"),            # accents added
    ("release color is TEAL", "the release colour is TEAL now"),
    ("elease color is TEA", "the release color is TEAL"),                                           # cut edges
])
def test_a_quote_up_to_his_typos(quote, turn):
    assert aa.quote_in(quote, turn)


@pytest.mark.parametrize("quote,turn", [
    ("ne vedd fel a képernyőseket", "vedd fel a képernyőseket"),        # a negation added
    ("nem kell feltenni", "kell feltenni"),
    ("the release color is ORANGE", "the release color is TEAL"),
    ("the color is TEAL", "the release color is TEAL"),                 # a word dropped
    ("deploy to prod", "deploy to test"),                               # a short word changed
])
def test_a_quote_that_says_something_else(quote, turn):
    assert not aa.quote_in(quote, turn)


def test_file_excerpt_found_and_decision_record(tmp_path):
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "release.md").write_text("# Release\n\nThe release colour   is\nTEAL from now on.\n")
    a = aa.check_references(answer_with(aa.Reference("file", "The release colour is TEAL", path="docs/release.md"),
                                        tier="found"), [], str(tmp_path))
    assert a.tier == "found" and a.references[0].checked
    d = aa.check_references(answer_with(aa.Reference("file", "The release colour is TEAL", path="docs/release.md",
                                                     decision=True)), [], str(tmp_path))
    assert d.tier == "decided"


@pytest.mark.parametrize("ref", [
    aa.Reference("file", "The release colour is PURPLE", path="docs/release.md"),
    aa.Reference("file", "The release colour is TEAL", path="docs/missing.md"),
    aa.Reference("file", "TEAL", path="docs/release.md"),          # too short to prove anything
    aa.Reference("operator", "TEAL"),
])
def test_references_that_fail(tmp_path, ref):
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "release.md").write_text("The release colour is TEAL.\n")
    a = aa.check_references(answer_with(ref, tier="found"), ["teal is what TEAL means"], str(tmp_path))
    assert a.tier == "likely" and ref.checked is False and ref.reason


@pytest.mark.parametrize("claimed,ref_kind,decision,expected_tier", [
    # B-446: reference check may only demote, never promote a lower claimed_tier.
    ("likely", "operator", False, "likely"),
    ("likely", "file", True, "likely"),
    ("likely", "file", False, "likely"),
    ("found", "operator", False, "found"),
    ("found", "file", True, "found"),
    ("found", "file", False, "found"),
    ("decided", "file", False, "found"),
    ("decided", "operator", False, "decided"),
    ("decided", "file", True, "decided"),
    ("", "operator", False, "likely"),
])
def test_check_references_never_promotes_claimed_tier(tmp_path, claimed, ref_kind, decision, expected_tier):
    """B-446: a model's own `likely` guess citing background operator/file quotes
    must stay `likely` so `likely_min` still gates automatic writes."""
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "decisions.md").write_text("Loading requires a fresh export and a preview.\n")
    ref = (aa.Reference("operator", "keep the other tasks moving while we wait") if ref_kind == "operator"
           else aa.Reference("file", "Loading requires a fresh export and a preview.",
                             path="docs/decisions.md", decision=decision))
    a = aa.check_references(
        answer_with(ref, tier=claimed, conf=0.55),
        ["keep the other tasks moving while we wait"],
        str(tmp_path),
    )
    assert ref.checked is True
    assert a.tier == expected_tier
    if expected_tier == "likely":
        assert aa.allow(a.tier, a.confidence, None, 0.8) == "below-bar"


# --------------------------------------------------------------------------- the whole decision

def run_decide(tmp_path, out, *, launch=True, kb=None, transcript_entries=None, envelope=None, reason="ok", config=None):
    t = write_transcript(tmp_path / f"{SID}.jsonl", transcript_entries or
                         [user("I decided: the release color is TEAL, not orange."), assistant("claude-haiku-5-5")])
    seen = {}

    def runner(argv, prompt, **kw):
        seen["argv"], seen["prompt"], seen["kw"] = argv, prompt, kw
        return (out, reason) if out is not None else (None, reason)
    lnch = aa.Launch(argv=["claude", "--model", "claude-haiku-5-5"], env={}, unset=(), provider="anthropic",
                     model="claude-haiku-5-5", source="transcript")
    d = aa.decide(envelope or env_of(q()), kind=aa.KIND_ASK, session_id=SID, cwd=str(tmp_path), asked_at=ASKED,
                  get=cfg(**{aa.KEY_MODEL: "claude-fable-5-2", **(config or {})}),
                  kb=kb or (lambda qs, cwd: ([], "kb: not used (exit 2)")),
                  launch_of=lambda s, p: lnch if launch else None,
                  transcript=lambda s: t, runner=runner, written=lambda s: [])
    return d, seen


def test_decide_by_fork_checks_the_quote(tmp_path):
    """AC-6c: the operator's own words, quoted and checked."""
    d, seen = run_decide(tmp_path, json.dumps({"result": reply(), "usage": {"cache_read_input_tokens": 5}}))
    assert d.method == "fork" and d.answers["Q1"].tier == "decided" and d.answers["Q1"].references[0].checked
    assert "--fork-session" in seen["argv"] and "claude-fable-5-2" not in seen["argv"]
    assert "kb: not used (exit 2)" in d.notes, "AC-6b: the log says the kb was not used"


def test_decide_with_a_fabricated_quote_is_likely(tmp_path):
    d, _ = run_decide(tmp_path, reply(references=[{"kind": "operator", "quote": "I always want TEAL releases"}],
                                      confidence=0.5))
    assert d.answers["Q1"].tier == "likely"
    assert aa.allow(d.answers["Q1"].tier, d.answers["Q1"].confidence, None, 0.8) == "below-bar"


def test_decide_kb_hit_reaches_the_fork_and_found_names_it(tmp_path):
    """AC-6a."""
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "meeting-notes.md").write_text("Agreed in the meeting: releases ship in TEAL.\n")
    out = reply(tier="found", references=[{"kind": "file", "path": "docs/meeting-notes.md",
                                           "quote": "releases ship in TEAL"}])
    d, seen = run_decide(tmp_path, out, kb=lambda qs, cwd: ([{"path": "docs/meeting-notes.md", "heading": "Meeting",
                                                              "excerpt": "releases ship in TEAL"}], "kb: 1 hit(s)"))
    assert "docs/meeting-notes.md" in seen["prompt"]
    assert d.answers["Q1"].tier == "found" and d.answers["Q1"].references[0].path == "docs/meeting-notes.md"


def test_decide_timeout_is_no_decision(tmp_path):
    """AC-6."""
    d, _ = run_decide(tmp_path, None, reason="timed out after 120 s")
    assert d.answers == {} and d.refused == {"Q1": "timed out after 120 s"}


def test_decide_outside_the_options_is_no_decision(tmp_path):
    """AC-5."""
    d, _ = run_decide(tmp_path, reply(choice="PURPLE"))
    assert d.answers == {} and d.refused["Q1"] == "choice outside the options"


def test_an_unresumable_session_falls_back(tmp_path):
    d, seen = run_decide(tmp_path, reply(tier="likely", confidence=0.9, references=[]), launch=False)
    assert d.method == "fallback" and "--fork-session" not in seen["argv"]
    assert seen["argv"][seen["argv"].index("--model") + 1] == "claude-fable-5-2"
    assert any(n.startswith("fallback: sources-only") for n in d.notes)
    assert "NOT a fork" in seen["prompt"]


def test_decision_locations_point_where_decisions_live(tmp_path):
    root = tmp_path / "proj"
    for rel in (".claude/rules", "openspec/changes/one", "openspec/changes/archive", "openspec/bugs", ".set/handoff"):
        (root / rel).mkdir(parents=True)
    (root / "CLAUDE.md").write_text("x")
    (root / "openspec/bugs/README.md").write_text("x")
    old, new = root / ".set/handoff/1-a.md", root / ".set/handoff/2-b.md"
    old.write_text("x")
    new.write_text("x")
    os.utime(old, (1, 1))
    (root / "docs").mkdir()
    (root / "docs/decisions.md").write_text("x")
    locs = aa.decision_locations(str(root), ["docs/decisions.md", "nope.md"], home=tmp_path / "home")
    assert str(root / "CLAUDE.md") in locs and str(root / ".claude/rules") in locs
    assert str(new) in locs and str(old) not in locs, "only the newest handoff"
    assert str(root / "openspec/changes/one") in locs and str(root / "openspec/changes/archive") not in locs
    assert str(root / "docs/decisions.md") in locs and not any("nope" in l for l in locs)


def test_a_prohibition_after_the_act_does_not_count():
    """Live 2026-11-24: a settings question excluded as 'send, delete' because it said both
    stay forbidden. The same clause naming the act as forbidden is not the act."""
    text = ("A 6 csak olvasó tool kapott Always allow plafont, a mellékletletöltés nem. "
            "A küldés és a törlés továbbra is tiltva marad. Átállítsam a mellékletletöltést Always allow-ra?")
    assert aa.exclusion(aa.KIND_ASK, q(text=text, options=["Igen, állítsd át (Recommended)", "Nem"]),
                        "Igen, állítsd át (Recommended)", False) is None
    assert aa.exclusion(aa.KIND_ASK, q(text="Sending is disabled for now. Send the report anyway?", options=["Yes"]),
                        "Yes", False) == "outward step: send"


def test_a_machine_can_allow_push_but_never_a_force_push():
    """Owner's decision 2026-11-24: pushes need no approval here — the leak-scan gates guard
    what a push publishes. A force-push stays excluded (`delete`), and so does publishing."""
    ask = q(text="Pusholhatom?", options=["Mehet a push", "Még ne"])
    assert aa.exclusion(aa.KIND_ASK, ask, "Mehet a push", False) == "outward step: push"
    assert aa.exclusion(aa.KIND_ASK, ask, "Mehet a push", False, allowed=["push"]) is None
    force = q(text="The branch diverged. Force-push it?", options=["Yes", "No"])
    assert aa.exclusion(aa.KIND_ASK, force, "Yes", False, allowed=["push"]) == "outward step: delete"
    pub = q(text="Publish the page and push?", options=["Yes", "No"])
    assert aa.exclusion(aa.KIND_ASK, pub, "Yes", False, allowed=["push"]) == "outward step: publish"
    # the model's own flag still excludes
    assert aa.exclusion(aa.KIND_ASK, ask, "Mehet a push", True, allowed=["push"]) == "outward step: flagged by the model"


def test_allow_families_reads_only_known_families_and_tells_the_model():
    get = lambda key, default=None: '["push", "nonsense"]' if key == aa.KEY_ALLOW_FAMILIES else default
    assert aa.allow_families(get) == ["push"]
    prompt = aa.build_prompt(aa.KIND_ASK, [q(text="Push?", options=["Yes"])], [], [], allowed=["push"])
    assert "does NOT need to be asked about: git push" in prompt
    assert "does NOT need" not in aa.build_prompt(aa.KIND_ASK, [q(text="Push?", options=["Yes"])], [], [])


def test_a_report_of_a_done_act_is_not_the_act_asked_about():
    """Live 2026-11-24: 'a platform értesítve' (already notified) excluded a question
    about fixing a test as 'send'. A completed participle reports; it does not ask."""
    text = ("Az /auto-clear skill felismeri a bekötést (704bcf4, pusholva, a platform értesítve), "
            "215/215 zöld. Maradt egy apróság: a doctor view teszt piros. Javítsam?")
    assert aa.exclusion(aa.KIND_ASK, q(text=text, options=["Javítsd (Recommended)", "Hagyd"]),
                        "Javítsd (Recommended)", False) is None
    assert aa.exclusion(aa.KIND_ASK, q(text="The fix was already pushed and CI is green. Close the ticket?",
                                       options=["Yes"]), "Yes", False) is None


@pytest.mark.parametrize("text", [
    "Pusholva legyen még ma?",                 # asks for the state
    "Get it pushed tonight?",                  # a past form that asks, with no auxiliary before it
    "Elküldve? Küldjem el most a levelet?",    # the plain verb in the next sentence still counts
])
def test_a_participle_that_asks_still_excludes(text):
    assert aa.exclusion(aa.KIND_ASK, q(text=text, options=["Igen"]), "Igen", False)


STANDING_MD = """# Rules

## ▶ In-project development never waits on the owner

**Standing approval: do not ask the owner before an in-project step needed for development.**
Still ask about a production deploy.

## Another section

unrelated
"""


def test_standing_decisions_travel_verbatim_in_the_prompt_and_check_as_decided(tmp_path):
    """Measured 2026-11-24: a fork carries an older session's context, so a standing approval
    written to the instructions file later was never in front of the model. The configured
    section now goes into the prompt word for word, and a quote of it checks as `decided`."""
    f = tmp_path / "CLAUDE.md"
    f.write_text(STANDING_MD)
    get = lambda key, default=None: (json.dumps([f"{f}#In-project development never waits", f"{f}#nope"])
                                     if key == aa.KEY_STANDING else default)
    standing = aa.standing_decisions(get)
    assert len(standing) == 1, "a heading that is not there is skipped, never guessed"
    path, text = standing[0]
    assert path == str(f) and text.startswith("## ▶ In-project") and "Another section" not in text
    prompt = aa.build_prompt(aa.KIND_CONTINUATION, [q(text="Next?", options=["→ Run the tests"])], [], [],
                             standing=standing)
    assert "STANDING DECISION of the operator" in prompt and "do not ask the owner before an in-project step" in prompt
    a = aa.Answer(key="Q1", choice="→ Run the tests", claimed_tier="decided", confidence=0.9, outward=False,
                  references=[aa.Reference("file", "do not ask the owner before an in-project step needed for development",
                                           path=str(f), decision=True)])
    assert aa.check_references(a, [], str(tmp_path)).tier == aa.TIER_DECIDED


def test_an_abstention_keeps_the_models_reason():
    d = aa.parse_decision('{"answers": [{"key": "Q1", "choice": null, "reason": "a release version is the owner\'s call"}]}',
                          [q()], aa.KIND_ASK)
    assert d[1]["Q1"] == "abstained: a release version is the owner's call"


def test_with_a_delegation_the_prompt_tells_the_model_to_decide_not_to_wait():
    """Owner 2026-11-24: 'mukodnie kellene auto' — 8 of 47 calls answered, because the model
    was told to abstain unless the operator's own words settled the question."""
    standing = [("/x/CLAUDE.md", "## ▶ In-project steps never wait\\nDo it, then report it.")]
    p = aa.build_prompt(aa.KIND_ASK, [q()], [], [], standing=standing)
    assert "DELEGATION" in p and "do NOT abstain for lack of the operator's own words" in p
    assert "only asks whether there is more to do" in p, "a closing 'anything else?' is closed, not parked"
    assert "DELEGATION" not in aa.build_prompt(aa.KIND_ASK, [q()], [], [])


def test_a_finished_turn_can_be_closed_as_done_only_for_a_continuation():
    raw = '{"answers": [{"key": "Q1", "choice": null, "done": true, "reason": "the thread is complete"}]}'
    assert aa.parse_decision(raw, [q()], aa.KIND_CONTINUATION)[1]["Q1"] == "done: the thread is complete"
    assert aa.parse_decision(raw, [q()], aa.KIND_ASK)[1]["Q1"] == "abstained: the thread is complete"


def test_there_is_no_deploy_in_it_is_not_a_deploy():
    """Live 2026-11-24: '… kipróbálhatom-e az élő desk-eken? Production deploy nincs benne.'"""
    assert aa.exclusion(aa.KIND_ASK, q(text="Kipróbálhatom a mechanizmust? Production deploy nincs benne.",
                                       options=["Igen"]), "Igen", False) is None
    assert aa.exclusion(aa.KIND_ASK, q(text="Nincs teszt. Deploy most?", options=["Igen"]), "Igen", False)


def test_my_message_is_not_a_send():
    """Live 2026-11-24: 'Az utolsó üzenetemre még nem válaszoltál' (you have not answered my
    last message) excluded a continuation as 'send' on the noun."""
    choice = "→ Az utolsó üzenetemre még nem válaszoltál: tedd hordozhatóvá a beállítást, és jelezd, ha hiányzik."
    assert aa.exclusion(aa.KIND_CONTINUATION, q(text="Next?", options=[choice]), choice, False) is None


@pytest.mark.parametrize("choice", ["→ Üzenj a partnernek most.", "→ Küldd el az üzenetet.", "→ Üzenjem meg nekik?"])
def test_the_message_verb_still_excludes(choice):
    assert aa.exclusion(aa.KIND_CONTINUATION, q(text="Next?", options=[choice]), choice, False)


@pytest.mark.parametrize("choice", [
    # live 2026-11-24, after the delegation policy (generalised)
    "→ Continue without waiting on me: re-arm the watch and re-run the check. "
    "Ask me only the publish yes for the site, with the concrete route.",
    "→ Run the tests and fix what fails; ask me before you publish.",
    "→ Folytasd a tesztekkel; csak a publikálásról kérdezz meg.",
    "→ Javítsd ki, és kérdezz meg a publikálás előtt.",
])
def test_an_act_reserved_for_the_operator_is_not_the_act(choice):
    assert aa.exclusion(aa.KIND_CONTINUATION, q(text="Next?", options=[choice]), choice, False) is None


@pytest.mark.parametrize("choice", [
    "→ Ask me nothing and publish it.",
    "→ Ask me later; publish now.",
    "→ Ask me before you publish it, then publish it anyway.",
    "→ Don't ask me, just publish.",
    "→ No, publish it now.",
    "→ Publikáld és kérdezz meg utána.",
    "→ Ne kérdezz meg, publikáld.",
])
def test_a_reservation_does_not_cover_an_act_outside_its_clause(choice):
    assert aa.exclusion(aa.KIND_CONTINUATION, q(text="Next?", options=[choice]), choice, False)


# --------------------------------------------------------------------------- fleet-relay-teach
def test_taught_rules_travel_verbatim_and_are_a_decision_location(tmp_path):
    """AC-9: the taught file is read from the repository's main worktree and from the call's
    own worktree, placed in the prompt verbatim, and a quote of it checks as `decided`."""
    import subprocess
    repo = tmp_path / "proj"
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q",
                    "--allow-empty", "-m", "init"], check=True)
    wt = tmp_path / "wt"
    subprocess.run(["git", "-C", str(repo), "worktree", "add", "-q", str(wt)], check=True)
    rule = "## Commit a feature ágra?\n\n- **Question:** Commitoljak a feature ágra?\n- **Answer:** Igen, mindig\n"
    (repo / aa.TAUGHT_REL).parent.mkdir(parents=True)
    (repo / aa.TAUGHT_REL).write_text("# Taught\n\n" + rule, encoding="utf-8")
    taught = aa.taught_rules(str(wt))
    assert [Path(p).resolve() for p, _ in taught] == [(repo / aa.TAUGHT_REL).resolve()]
    assert rule in taught[0][1]
    prompt = aa.build_prompt(aa.KIND_ASK, [q(text="Commitoljak a feature ágra?", options=["Igen, mindig", "Nem"])],
                             [], [], taught=taught)
    assert "TAUGHT RULES of the operator" in prompt and rule in prompt and "TAUGHT RULES." in prompt
    assert "TAUGHT RULES" not in aa.build_prompt(aa.KIND_ASK, [q()], [], [])
    a = aa.Answer(key="Q1", choice="Igen, mindig", claimed_tier="decided", confidence=0.9, outward=False,
                  references=[aa.Reference("decision", "- **Answer:** Igen, mindig", path=taught[0][0], decision=True)])
    assert aa.check_references(a, [], str(wt)).tier == aa.TIER_DECIDED
    assert aa.is_taught_reference(a.references[0], str(wt), aa.taught_files(str(wt)))


def test_taught_rules_over_the_cap_keep_the_newest_entries(tmp_path):
    entries = "".join(f"\n## Rule {i}\n- **Answer:** {'x' * 200}\n" for i in range(200))
    kept = aa._newest_entries("# Taught\n" + entries, 2000)
    assert kept.startswith("## Rule ") and "## Rule 199" in kept and "## Rule 0\n" not in kept
    assert len(kept.encode()) <= 2000


def test_the_exclusion_gives_way_to_a_taught_rule_but_not_on_a_permission_prompt():
    prod = q(text="Mehet élesbe a weboldal production-be?", options=["Igen", "Nem"])
    assert aa.exclusion(aa.KIND_ASK, prod, "Igen", True) is not None
    assert aa.exclusion(aa.KIND_ASK, prod, "Igen", True, taught=True) is None
    assert aa.exclusion(aa.KIND_PERMISSION, prod, "Allow", False, taught=True) == "permission prompt"


def test_kb_search_never_refreshes_inside_the_bound_b239(monkeypatch):
    """B-241: a first index build measured 93 s against a 30 s bound, so it was killed on
    every question and never finished. The search reads the index as it is; the refresh
    runs detached — and starts even when the search itself fails, so the index heals."""
    monkeypatch.setattr(aa.shutil, "which", lambda n: "/bin/set-kb")
    started = []
    run, seen = kb_run(exc=subprocess.TimeoutExpired("set-kb", aa.KB_TIMEOUT_S))
    hits, note = aa.kb_candidates([q()], "/proj", run=run, refresh=lambda e, c: started.append((e, c)))
    assert "--no-reindex" in seen["argv"]
    assert started == [("/bin/set-kb", "/proj")]
    assert hits == [] and "timed out" in note
    assert aa.KB_TIMEOUT_S <= 10


def test_kb_background_refresh_is_detached_and_never_raises(monkeypatch):
    calls = []

    class FakePopen:
        def __init__(self, argv, **kw):
            calls.append((argv, kw))
    monkeypatch.setattr(aa.subprocess, "Popen", FakePopen)
    aa.kb_refresh_in_background("/bin/set-kb", "/proj")
    argv, kw = calls[0]
    assert argv == ["/bin/set-kb", "index"] and kw["cwd"] == "/proj" and kw["start_new_session"] is True

    def boom(*a, **k):
        raise FileNotFoundError("set-kb")
    monkeypatch.setattr(aa.subprocess, "Popen", boom)
    aa.kb_refresh_in_background("/bin/set-kb", "/proj")   # logged, not raised


# --- a report sentence and a reply to the operator are not the act (live 2026-11-26) -------

@pytest.mark.parametrize("text,choice", [
    ("A B-233 javítás kész és élesben megy (verify PASS, archive, push). Az inbox watch-ot a "
     "Claude Code kilőtte memóriahiány miatt. Újraindítsam a watch-ot?", "Indítsd újra (Recommended)"),
    ("Mindhárom kérésed éles vagy út közben van (pusholva, 226/226 zöld). Mehet így, vagy legyen "
     "a felirat magyarul?", "Mehet angolul (Recommended)"),
    ("PDP v12 terv, ezt kérem jóváhagyni: (1) a retention beljebb kerül. Ha mehet, megírom a kódot, "
     "lefuttatom a dev mold-ot, és küldöm a képeket.", "Mehet"),
    ("If that's fine I'll send you the renders afterwards. Go ahead?", "Yes"),
])
def test_a_report_or_a_reply_to_the_operator_does_not_exclude(text, choice):
    assert aa.exclusion(aa.KIND_ASK, q(text=text, options=[choice, "No"]), choice, False, allowed=["push"]) is None


@pytest.mark.parametrize("text,choice,fam", [
    # the act still meant, inside a sentence that also reports something done
    ("A tervezet kész, elküldöm a vevőnek. Mehet?", "Mehet", "send"),
    # a report sentence that ASKS is the question
    ("A javítás kész, élesítsük most?", "Igen", "production"),
    # pictures to someone else, or a letter, are outward
    ("Ha mehet, elküldöm a képeket a vevőnek.", "Mehet", "send"),
    ("Ha mehet, küldöm a levelet.", "Mehet", "send"),
    ("I'll send the results to the client. OK?", "OK", "send"),
    # no report marker: a plain live-status sentence still counts
    ("Élesben fut az új verzió. Mehet a következő?", "Mehet", "production"),
])
def test_what_still_excludes_beside_those_rules(text, choice, fam):
    got = aa.exclusion(aa.KIND_ASK, q(text=text, options=[choice, "No"]), choice, False, allowed=["push"])
    assert got and fam in got


# --------------------------------------------------------------------------- relay-project-never-marker

def _q(text, options=()):
    return aa.Question(key="Q1", text=text, options=list(options))


def test_hard_never_reads_the_project_file_and_skips_comments(tmp_path):
    import subprocess
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    f = tmp_path / aa.NEVER_REL
    f.parent.mkdir(parents=True)
    f.write_text("# comment\n\ncimke.*nyomtat\n", encoding="utf-8")
    assert aa.project_never(str(tmp_path)) == [(str(aa.NEVER_REL), 3, "cimke.*nyomtat")]
    assert aa.hard_never([_q("A címkét most nyomtatom?")], str(tmp_path)) == \
        "never auto-answered: .claude/auto-answer-never.txt:3"
    assert aa.hard_never([_q("Run the tests?")], str(tmp_path)) is None


def test_hard_never_matches_an_option_and_folds_accents():
    rules = [(".claude/auto-answer-never.txt", 1, "ÉLESBEN")]
    assert aa.hard_never([_q("Which one?", ["Teszten", "élesben feltöltöm"])], "", rules) == \
        "never auto-answered: .claude/auto-answer-never.txt:1"


def test_hard_never_marker_without_a_file_and_invalid_regex_is_literal(tmp_path):
    assert aa.hard_never([_q("Go? [NO-AUTO]")], str(tmp_path), []) == "never auto-answered: marker [no-auto]"
    rules = [("f", 7, "upload(")]
    assert aa.hard_never([_q("bulk upload( now")], "", rules) == "never auto-answered: f:7"
    assert aa.hard_never([_q("bulk upload now")], "", rules) is None


# --------------------------------------------------------------------------- relay-decider-citations

@pytest.mark.parametrize("kind,path,decision,want", [
    ("operator", "", False, "operator"),
    ("file", ".claude/rules/auto-answer-taught.md", False, "taught"),       # before the rules folder
    ("file", ".claude/rules/auto-answer-taught.md", True, "taught"),
    ("file", ".set/handoff/1128-0bad--thread.md", False, "handoff"),
    ("file", "~/.claude/projects/-x-proj/memory/fact.md", False, "memory"),
    ("file", "openspec/bugs/README.md", False, "bugs"),                      # before openspec
    ("file", "openspec/changes/c/design.md", True, "openspec"),
    ("file", "CLAUDE.md", False, "decision"),
    ("file", "~/.claude/CLAUDE.md", False, "decision"),
    ("file", ".claude/rules/release-safety.md", True, "decision"),           # marked a decision
    ("file", ".claude/rules/release-safety.md", False, "rules"),
    ("file", "lib/x.py", False, "file"),
])
def test_source_class_reads_the_path_shape_in_order(kind, path, decision, want):
    assert aa.source_class(kind, path, decision) == want


def test_locate_quote_finds_a_quote_across_lines_with_context():
    text = "\n".join(f"line {i}" for i in range(1, 11)).replace("line 5", "the decision   is\n\nTEAL here")
    # lines: 1..4 "line n", 5 "the decision   is", 6 "", 7 "TEAL here", 8.. "line 6".."line 10"
    found = aa.locate_quote(text, "decision is TEAL", around=2)
    assert found is not None and (found.line, found.end, found.first) == (5, 7, 3)
    assert found.context == ["line 3", "line 4", "the decision   is", "", "TEAL here", "line 6", "line 7"]


def test_locate_quote_says_none_when_the_quote_is_gone():
    assert aa.locate_quote("a\nb\n", "not there at all") is None
    assert aa.locate_quote("a\nb\n", "   ") is None


def test_citation_view_locates_in_tree_and_reports_a_changed_file(tmp_path):
    (tmp_path / "CLAUDE.md").write_text("# rules\n\nwe always ship on Fridays\nend\n")
    shown = lambda p, cwd: os.path.relpath(p, cwd)
    v = aa.citation_view({"kind": "file", "path": "CLAUDE.md", "quote": "always ship on  Fridays",
                          "checked": True}, str(tmp_path), shown)
    assert v["source"] == "decision" and v["path"] == "CLAUDE.md" and v["in_tree"] is True
    assert v["line"] == 3 and v["first"] == 1 and v["context"][2] == "we always ship on Fridays"
    gone = aa.citation_view({"kind": "file", "path": "CLAUDE.md", "quote": "ship on Mondays",
                             "checked": True}, str(tmp_path), shown)
    assert gone["line"] is None and gone["locate_note"] == "the file no longer holds this quote"
    op = aa.citation_view({"kind": "operator", "quote": "yes do it", "checked": False,
                           "reason": "not in an operator turn before the question"}, str(tmp_path), shown)
    assert op["source"] == "operator" and op["path"] is None and op["checked"] is False
    assert op["check_reason"].startswith("not in an operator turn")


# --------------------------------------------------------------------------- decider-source-precedence

def test_levels_put_authority_first_and_the_delegation_last():
    assert aa.source_class("file", "~/.claude/CLAUDE.md", True, delegation=True) == "delegation"
    order = ["operator", "taught", "decision", "handoff", "openspec", "delegation"]
    assert [aa.level_of(s) for s in order] == [1, 2, 3, 4, 5, 6]
    assert aa.level_of("memory") == aa.level_of("bugs") == aa.level_of("file") == 5


def _standing(tmp_path):
    f = tmp_path / "global.md"
    f.write_text("# Language\n\nWrite files in English.\n\n## Standing approval\n\nDo the in-project step, then report it.\n")
    return f, [(str(f), "## Standing approval\n\nDo the in-project step, then report it.")]


def test_mark_delegation_flags_only_the_standing_section(tmp_path):
    f, standing = _standing(tmp_path)
    inside = aa.Reference("file", "Do the in-project step, then report it.", path=str(f), decision=True, checked=True)
    other = aa.Reference("file", "Write files in English.", path=str(f), decision=True, checked=True)
    a = answer_with(inside, other)
    aa.mark_delegation(a, standing, str(tmp_path))
    assert inside.delegation is True and other.delegation is False
    assert aa.source_class("file", str(f), True, other.delegation) == "decision"


def test_delegation_only_excludes_unless_the_question_is_an_ender_or_another_source_backs_it(tmp_path):
    d = aa.Reference("file", "Do the in-project step", path="g.md", checked=True, delegation=True)
    assert aa.delegation_only(answer_with(d), q(text="Keep going?")) == aa.DELEGATION_ONLY
    ender = answer_with(d)
    ender.choice = "Ennyi, köszönöm"
    assert aa.delegation_only(ender, q(text="Kész vagyok. Van még valami?")) is None
    for choice in ("Yes, make it public", "Nem, küldd el a levelet", "No, rewrite the module", "Today", "All", "Most"):  # a question that also asks for something else
        ender.choice = choice
        assert aa.delegation_only(ender, q(text="Shall I go on, or is there anything else?")) == aa.DELEGATION_ONLY
        assert aa.delegation_only(ender, q(text="Done. Is there anything else?")) == aa.DELEGATION_ONLY
    for text, choice, written in (("Done. Anything else?", "No, that's all (Recommended)", True), ("Van még teendő?", "Nincs más", True),
                                  ("Van még más kifogásod ellene?", "Nincs", False), ("Kész. Van még valami?", "Nem kész", False),
                                  ("Is there anything else the client may not see?", "Nothing", False),
                                  ("Shall I make it public? Anything else?", "No", False),
                                  ("Please confirm you have rotated the key. Anything else?", "Done", False),
                                  ("Futtasd le a szerveren, és szólj. Van még valami?", "Kész", False),
                                  ("Should I delete it?)\nAnything else?", "Done", False), ("The work is done, all tests pass. Anything else?", "Done", True), ("Anything else", "No", False)):
        ender.choice = choice
        assert (aa.delegation_only(ender, q(text=text)) is None) is written, (text, choice)
    taught = aa.Reference("file", "Mindig mehet", path=".claude/rules/auto-answer-taught.md", checked=True)
    assert aa.delegation_only(answer_with(d, taught), q(text="Keep going?")) is None
    failed = aa.Reference("operator", "go on", checked=False)
    assert aa.delegation_only(answer_with(d, failed), q(text="Keep going?")) == aa.DELEGATION_ONLY


def test_operator_quote_is_dated_by_its_newest_matching_turn():
    ref = aa.Reference("operator", "the release colour is TEAL")
    turns = ["the release colour is TEAL", "something else", "yes — the release colour is TEAL"]
    aa.check_references(answer_with(ref), turns, "/", [100.0, 200.0, 300.0], dating=True)
    assert ref.checked and ref.dated == 300.0 and ref.dated_by == "transcript"


def test_date_excerpt_uses_git_time_then_mtime_for_an_uncommitted_line(tmp_path):
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@t", "GIT_COMMITTER_DATE": "1764201600 +0000", "GIT_AUTHOR_DATE": "1764201600 +0000"}
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    f = tmp_path / "rules.md"
    f.write_text("# rules\n\nreleases wait for the owner's yes\n")
    subprocess.run(["git", "-C", str(tmp_path), "add", "rules.md"], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "commit", "-q", "-m", "r"], check=True, env=env)
    assert aa.date_excerpt(f, "releases wait for the owner's yes") == (1764201600.0, "git")
    f.write_text("# rules\n\nreleases wait for the owner's yes\nnew line not committed\n")
    when, by = aa.date_excerpt(f, "new line not committed")
    assert by == "mtime" and when == f.stat().st_mtime
    assert aa.date_excerpt(f, "releases wait for the owner's yes") == (1764201600.0, "git")


def test_citation_view_carries_level_and_date(tmp_path):
    v = aa.citation_view({"kind": "file", "path": "x.md", "quote": "q", "checked": True, "delegation": True,
                          "dated": 1764201600.0, "dated_by": "git"}, str(tmp_path), lambda p, c: "x.md")
    assert v["source"] == "delegation" and v["level"] == 6 and v["dated"] == 1764201600.0 and v["dated_by"] == "git"


def test_the_prompt_states_the_precedence():
    prompt = aa.build_prompt(aa.KIND_ASK, [q()], [], [])
    i = [prompt.index(f"  {n}.") for n in range(1, 7)]
    assert i == sorted(i) and "newer statement wins" in prompt and "abstain and name the conflict" in prompt


def test_decide_dates_every_checked_reference_and_marks_the_delegation(tmp_path):
    """decider-source-precedence: the wiring — decide() dates and marks, not only the helpers."""
    f, _ = _standing(tmp_path)
    out = reply(references=[{"kind": "operator", "quote": "the release color is TEAL"},
                            {"kind": "decision", "path": str(f), "quote": "Do the in-project step, then report it."}])
    d, seen = run_decide(tmp_path, out, config={aa.KEY_STANDING: f"{f}#Standing approval"})
    op, dele = d.answers["Q1"].references
    assert op.checked and op.dated_by == "transcript" and op.dated is not None and op.dated < ASKED
    assert dele.checked and dele.delegation is True and dele.dated_by == "mtime"
    assert "PRECEDENCE of the sources" in seen["prompt"]
