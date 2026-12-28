"""change agy-neon-bulk-model: the shared bulk call and its four callers, with a fake runner.

Live checks, 2026-12-22 on agy with gemini-4-neon-high: with the deny list neither the file
tool nor the shell could create a file and the reading worked; with `read_file(*)` denied too
it could not read; a 200 078-byte message was cut to about 191 600 bytes without an error.
Inside the namespace: another project's file, a file reached by a symlink out of the folder and
the login token could not be read, no outside instruction reached the model, and no conversation
file was left behind. Without it the first two were read and the conversation stayed on disk.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from set_orch import bulk_call as bc
from set_orch import glm_read as gr
from set_orch import glm_review
from set_orch.fleet_watchdog import triage
from set_orch.threads import finder

from _routing_machine import routable_machine


def cfg(**values):
    def get(key, project=None, default=None):
        return values.get(key, default)
    return get


def events(response="an answer", status="SUCCESS"):
    return ('{"event": "assistant", "text": "working"}\n'
            + json.dumps({"event": "result", "result": {"status": status, "response": response}}) + "\n")


class FakeRun:
    def __init__(self, stdout=None, stderr="", code=0, raises=None):
        self.stdout = events() if stdout is None else stdout
        self.stderr, self.code, self.raises, self.agy = stderr, code, raises, []

    def __call__(self, args, **kw):
        if args[0] == "git":
            return subprocess.CompletedProcess(args, 0, "/repo\n", "")
        self.agy.append((args, kw))
        if self.raises:
            raise self.raises
        return subprocess.CompletedProcess(args, self.code, self.stdout, self.stderr)


@pytest.fixture(autouse=True)
def installed(monkeypatch):
    """A machine with bwrap and agy, and a provider catalogue that takes any model."""
    monkeypatch.setattr(bc, "_find", lambda name: f"/x/{name}")
    monkeypatch.setattr(bc, "_plan", lambda model: SimpleNamespace(
        binary="agy", env={}, model=model, model_ids={}))
    routable_machine(monkeypatch)


def denied(args):
    return set(json.loads(args[args.index("--settings") + 1])["permissions"]["deny"])


def prompt_of(kw):
    return json.loads(kw["input"])["message"]["content"]


def test_agy_with_neon_is_the_default_and_glm_a_setting():
    assert (bc.choice(cfg()).provider, bc.choice(cfg()).model) == ("agy", "gemini-4-neon-high")
    assert bc.choice(cfg(**{"bulk_model.provider": " GLM "})).provider == "glm"
    typo = bc.call_agy("q", reads=False, timeout=5, get=cfg(**{"bulk_model.provider": "typo"}), run=FakeRun())
    assert typo.status == "missing" and "typo" in typo.detail
    assert bc.choice(cfg(**{"bulk_model.model": "gemini-4-neon-low"})).model == "gemini-4-neon-low"


def test_a_reading_call_is_denied_every_action_that_changes_or_leaves():
    run = FakeRun()
    assert bc.call_agy("q", reads=True, cwd="/repo", timeout=5, get=cfg(), run=run).status == "ok"
    args, kw = run.agy[0]
    login = str(Path.home() / ".gemini" / "antigravity-cli")
    assert denied(args) == {f"read_file({login})", "write_file(*)", "command(*)", "mcp(*)",
                            "read_url(*)", "execute_url(*)", "download_url(*)"}
    assert args[args.index("--chdir") + 1] == "/repo" and kw["timeout"] == 5
    assert "q" not in args and prompt_of(kw) == "q" and kw["env"] == bc.BARE_ENV
    assert "--dangerously-skip-permissions" not in args


def test_a_call_that_needs_no_reading_gets_no_tool_and_an_empty_folder():
    run = FakeRun()
    bc.call_agy("q", reads=False, timeout=5, get=cfg(), run=run)
    args, _kw = run.agy[0]
    assert "read_file(*)" in denied(args) and "write_file(*)" in denied(args)
    assert args[args.index("--chdir") + 1] == "/work" and args[args.index("/work") - 1] == "--dir"


def test_a_reading_call_without_a_folder_is_a_programming_error():
    with pytest.raises(ValueError):
        bc.call_agy("q", reads=True, timeout=5, get=cfg(), run=FakeRun())


def test_a_prompt_agy_would_cut_is_refused_and_not_sent():
    """The limit is in BYTES: accented text reaches it with fewer characters."""
    run = FakeRun()
    got = bc.call_agy("é" * (bc.MAX_PROMPT_BYTES // 2 + 1), reads=False, timeout=5, get=cfg(), run=run)
    assert got.status == "too-large" and run.agy == []
    assert bc.call_agy("é" * (bc.MAX_PROMPT_BYTES // 2), reads=False, timeout=5, get=cfg(), run=run).status == "ok"


@pytest.mark.parametrize("run, status", [
    (FakeRun(stdout=""), "failed"),
    (FakeRun(stdout=events(response="  ")), "failed"),
    (FakeRun(stdout=events(status="ERROR")), "failed"),
    (FakeRun(code=1), "failed"),
    (FakeRun(stdout="", stderr="429 RESOURCE_EXHAUSTED", code=1), "no-credit"),
    (FakeRun(raises=subprocess.TimeoutExpired("set-agy", 5)), "timeout"),
    (FakeRun(raises=FileNotFoundError("set-agy")), "missing"),
])
def test_what_is_not_an_answer_never_reads_as_one(run, status):
    got = bc.call_agy("q", reads=False, timeout=5, get=cfg(), run=run)
    assert (got.status, got.text) == (status, "")


def test_an_answer_that_talks_about_quota_is_still_an_answer():
    run = FakeRun(stdout=events(response="the quota check is at a.py:3"))
    assert bc.call_agy("q", reads=False, timeout=5, get=cfg(), run=run).status == "ok"


def test_a_file_link_becomes_a_plain_reference_and_a_web_link_stays():
    run = FakeRun(stdout=events(response="see [a.py:2](file:///x/a.py#L2) and [doc](https://e.org/x)"))
    assert bc.call_agy("q", reads=False, timeout=5, get=cfg(), run=run).text == "see a.py:2 and [doc](https://e.org/x)"


def test_quota_words_in_the_model_s_own_text_are_not_a_quota_error():
    run = FakeRun(stdout=events(response="the quota check is at a.py:3", status="ERROR"))
    assert bc.call_agy("q", reads=False, timeout=5, get=cfg(), run=run).status == "failed"


@pytest.mark.parametrize("absent", ["bwrap", "agy"])
def test_without_the_confinement_or_agy_nothing_runs(monkeypatch, absent):
    monkeypatch.setattr(bc, "_find", lambda name: None if name == absent else f"/x/{name}")
    run = FakeRun()
    got = bc.call_agy("q", reads=False, timeout=5, get=cfg(), run=run)
    assert got.status == "missing" and absent in got.detail and run.agy == []


def test_a_refused_provider_and_a_failed_namespace_are_missing_not_a_miss(monkeypatch):
    run = FakeRun(stdout="", stderr="bwrap: setting up uid map: Permission denied", code=1)
    assert bc.call_agy("q", reads=False, timeout=5, get=cfg(), run=run).status == "missing"

    def refuse(model):
        raise LookupError(model)
    monkeypatch.setattr(bc, "_plan", refuse)
    assert bc.call_agy("q", reads=False, timeout=5, get=cfg(), run=FakeRun()).status == "missing"


def _bwrap_works():
    exe = shutil.which("bwrap")
    return bool(exe) and subprocess.run([exe, "--ro-bind", "/", "/", "true"], capture_output=True).returncode == 0


@pytest.mark.skipif(not _bwrap_works(), reason="no usable bwrap here")
def test_the_real_namespace_shows_one_folder_and_no_caller_environment(tmp_path, monkeypatch):
    """The real bwrap around a script in agy's place."""
    home, repo, other = tmp_path / "home", tmp_path / "repo", tmp_path / "other"
    login = home / ".gemini" / "antigravity-cli"
    for d in (login / "conversations", repo, other):
        d.mkdir(parents=True)
    (login / "antigravity-oauth-token").write_text("t")
    (login / "conversations" / "old.db").write_text("earlier")
    (home / ".gemini" / "hooks.json").write_text("{}")
    (repo / "in.txt").write_text("in")
    (other / "out.txt").write_text("out")
    fake = tmp_path / "agy"
    fake.write_text(f"""#!/bin/sh
for f in {repo}/in.txt {other}/out.txt {home}/.gemini/hooks.json {login}/conversations/old.db /etc/passwd; do
  [ -e "$f" ] && echo "SEES $f"
done
echo x 2>/dev/null > {repo}/new.txt && echo WROTE
mkdir -p {login}/conversations; echo x > {login}/conversations/new.db && echo KEPT-IN-MEMORY
echo "MANDATE=[$SET_FLEET_MANDATE] PWD=$(pwd)"
grep -qa SET_FLEET_MANDATE /proc/*/environ && echo LEAKED
""")
    fake.chmod(0o755)
    monkeypatch.setenv("SET_FLEET_MANDATE", "m-1")
    out = subprocess.run(bc.confined(shutil.which("bwrap"), str(fake), str(repo), home=home),
                         capture_output=True, text=True, timeout=20, env=bc.BARE_ENV)
    assert "LEAKED" not in out.stdout
    lines = out.stdout.splitlines()
    assert [l for l in lines if l.startswith("SEES")] == [f"SEES {repo}/in.txt"], out.stderr
    assert "WROTE" not in lines and not (repo / "new.txt").exists()
    assert "KEPT-IN-MEMORY" in lines and not (login / "conversations" / "new.db").exists()
    assert f"MANDATE=[] PWD={repo}" in lines


# -- the callers ----------------------------------------------------------------------


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    (root / ".git").mkdir(parents=True)
    (root / "a.py").write_text("x")
    return root


def _read(run, repo, project="set-core", paths=("a.py",), **values):
    def runner(args, **kw):
        return subprocess.CompletedProcess(args, 0, f"{repo}\n", "") if args[0] == "git" else run(args, **kw)
    return gr.read("where?", paths, cwd=str(repo), get=cfg(**values), run=runner, project_of=lambda r: project)


def test_the_reader_asks_neon_in_the_repository_root(repo):
    run = FakeRun()
    got = _read(run, repo)
    assert (got.code, got.text) == (0, "an answer")
    args, kw = run.agy[0]
    assert args[args.index("--chdir") + 1] == str(repo.resolve())
    assert "no shell and no git" in prompt_of(kw) and "Read these first: a.py" in prompt_of(kw)


def test_the_glm_deny_list_does_not_block_trusted_agy_neon(repo):
    run = FakeRun()
    got = _read(run, repo, project="aiplus-demo")
    assert got.code == 0 and len(run.agy) == 1


def test_a_folder_that_is_not_one_project_is_refused(repo, monkeypatch, tmp_path):
    run = FakeRun()
    for home in (repo, repo / "in" / "side"):
        monkeypatch.setattr(Path, "home", classmethod(lambda cls, h=home: h))
        assert _read(run, repo).code == gr.EXIT_REFUSED
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path / "home"))
    assert _read(run, repo).code == 0
    (repo / ".git").rmdir()
    assert _read(run, repo).code == gr.EXIT_REFUSED
    assert len(run.agy) == 1


def test_a_named_file_the_reader_cannot_see_is_an_error_not_an_answer(repo, tmp_path):
    (tmp_path / "out.log").write_text("x")
    (repo / "way-out").symlink_to(tmp_path / "out.log")
    run = FakeRun()
    for path in ("../out.log", str(tmp_path / "out.log"), "way-out", "absent.py"):
        got = _read(run, repo, paths=(path,))
        assert got.code == 1 and path in got.note
    assert run.agy == []


def test_the_reader_keeps_its_exit_codes(repo):
    assert _read(FakeRun(stdout="", stderr="RESOURCE_EXHAUSTED", code=1), repo).code == gr.EXIT_NO_CREDIT
    failed = _read(FakeRun(stdout="", code=0), repo)
    assert failed.code == 1 and failed.note


def _repo_with_commit(tmp_path, text):
    def git(*a):
        return subprocess.run(["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@e", *a],
                              check=True, capture_output=True, text=True).stdout.strip()
    git("init", "-q", "-b", "main")
    (tmp_path / "a.py").write_text("one\n")
    git("add", "a.py")
    git("commit", "-qm", "1")
    first = git("rev-parse", "HEAD")
    (tmp_path / "a.py").write_text(text)
    git("commit", "-qam", "2")
    return first


def _review(tmp_path, since, **values):
    asked = []

    def reader(question, paths, **kw):
        asked.append(question)
        return gr.ReadResult(0, "END")
    rep = glm_review.review_project("p", str(tmp_path), since=since, reader=reader,
                                    get=cfg(**{"glm_review.projects": "p", **values}))
    marks = (tmp_path / ".set" / "glm-review" / "reads.jsonl").read_text().splitlines()
    return rep, asked, json.loads(marks[-1])


def test_the_reviewer_carries_the_diff_because_neon_has_no_git(tmp_path):
    first = _repo_with_commit(tmp_path, "one\ntwo-added\n")
    _rep, asked, mark = _review(tmp_path, first)
    assert "+two-added" in asked[0] and "git show" not in asked[0] and mark["state"] == "read"


def test_on_glm_the_reviewer_still_names_the_commit(tmp_path):
    first = _repo_with_commit(tmp_path, "one\ntwo-added\n")
    _rep, asked, _mark = _review(tmp_path, first, **{"bulk_model.provider": "glm"})
    assert "git show" in asked[0] and "two-added" not in asked[0]


def test_a_diff_that_would_be_cut_is_marked_and_not_read(tmp_path):
    first = _repo_with_commit(tmp_path, "x" * 90 + "\n" + ("y" * 90 + "\n") * 2200)
    rep, asked, mark = _review(tmp_path, first)
    assert asked == [] and mark["state"] == "diff-too-large" and rep.commits == 1


def test_triage_runs_without_tools_on_agy(monkeypatch):
    seen = {}

    def fake(prompt, **kw):
        seen.update(kw, prompt=prompt)
        return bc.BulkResult("ok", '{"findings": []}')
    monkeypatch.setattr(bc, "call_agy", fake)
    assert triage.run_bulk("p", get=cfg()) == '{"findings": []}'
    assert seen["reads"] is False
    monkeypatch.setattr(triage, "run_glm", lambda prompt, timeout, model, effort: f"from {model}")
    assert triage.run_bulk("p", get=cfg(**{"bulk_model.provider": "glm"})) == "from glm-5.3-flash"


@pytest.mark.parametrize("status, outcome", [
    ("ok", "ok"), ("missing", "reader-missing"), ("too-large", "failed"),
    ("timeout", "timeout"), ("no-credit", "no-credit"), ("failed", "failed")])
def test_the_thread_finder_reads_on_agy_and_keeps_its_outcomes(monkeypatch, tmp_path, status, outcome):
    seen = {}

    def fake(prompt, **kw):
        seen.update(kw)
        return bc.BulkResult(status, "text" if status == "ok" else "")
    monkeypatch.setattr(bc, "call_agy", fake)
    reader = finder.default_reader(cfg(), tmp_path, run=lambda *a, **k: SimpleNamespace())
    assert reader("glm", "digest").status == outcome
    # No model of its own: the call follows the route, and stops where the route says so.
    assert seen["reads"] is False and "model" not in seen


def test_a_finder_batch_stays_under_the_size_the_call_refuses():
    big = {"threads.find.batch_tokens": 90000}
    assert finder.settings(cfg(**big)).batch_tokens * 3 < bc.MAX_PROMPT_BYTES
    assert finder.settings(cfg(**big, **{"bulk_model.provider": "glm"})).batch_tokens == 90000


def test_a_batch_for_agy_is_measured_in_bytes():
    plan = [SimpleNamespace(digest=SimpleNamespace(text="é" * 300)) for _ in range(2)]
    assert len(finder._batch(plan, 200)) == 1
    assert len(finder._batch(plan, 200, in_bytes=True)) == 2
