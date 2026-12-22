"""change glm-reader-sonnet-control: the GLM reader and the night queue, with a fake runner.

Live checks done separately (2026-12-06): a real read in set-core cited three lines, each
checked; a write prompt that bypassed the reader prompt could not create a file, `git log` ran.
"""

from __future__ import annotations

import subprocess

from set_orch import glm_read as gr


def cfg(**values):
    # This file holds the GLM path, still a supported setting; agy is in test_bulk_call.py.
    values.setdefault("bulk_model.provider", "glm")

    def get(key, project=None, default=None):
        return values.get(key, default)
    return get


class FakeRun:
    def __init__(self, stdout="answer at a.py:3", stderr="", code=0, root="/repo"):
        self.calls = []
        self.stdout, self.stderr, self.code, self.root = stdout, stderr, code, root

    def __call__(self, args, **kw):
        self.calls.append((args, kw))
        if args[:2] == ["git", "-C"]:
            return subprocess.CompletedProcess(args, 0, self.root + "\n", "")
        return subprocess.CompletedProcess(args, self.code, self.stdout, self.stderr)

    @property
    def glm(self):
        return [c for c in self.calls if c[0][0] == "set-glm"]


def _read(run, question="where?", paths=(), get=None, project="set-core"):
    return gr.read(question, paths, cwd="/repo/sub", get=get or cfg(), run=run,
                   project_of=lambda root: project)


# -- a bounded, cited digest ----------------------------------------------------------


def test_a_question_runs_in_the_repository_root_and_prints_the_answer():
    """AC-1."""
    run = FakeRun()
    result = _read(run)
    assert result.code == 0 and result.text == "answer at a.py:3"
    args, kw = run.glm[0]
    assert kw["cwd"] == "/repo"
    prompt = args[args.index("-p") + 1]
    assert "at most 600 words" in prompt and "path:line" in prompt and "NO verdict" in prompt


def test_named_paths_reach_the_prompt():
    """AC-2."""
    run = FakeRun()
    _read(run, "summarise the failures", ["logs/run.txt"])
    prompt = run.glm[0][0][run.glm[0][0].index("-p") + 1]
    assert "Read these first: logs/run.txt" in prompt


def test_the_word_limit_comes_from_config():
    run = FakeRun()
    _read(run, get=cfg(**{"glm_read.max_words": "250"}))
    assert "at most 250 words" in run.glm[0][0][run.glm[0][0].index("-p") + 1]


# -- read-only ------------------------------------------------------------------------


def test_the_tool_list_is_read_only():
    """AC-3."""
    args = gr.build_args("q")
    allowed = args[args.index("--allowedTools") + 1:args.index("--disallowedTools")]
    denied = args[args.index("--disallowedTools") + 1:]
    assert set(allowed) == set(gr.READ_TOOLS)
    assert all(t in ("Read", "Grep", "Glob") or t.startswith("Bash(git ") for t in allowed)
    assert not any(t.startswith(("Bash(git push", "Bash(git commit", "Bash(git checkout")) for t in allowed)
    assert {"Edit", "Write", "NotebookEdit", "WebFetch", "WebSearch"} <= set(denied)
    assert "--restricted" in args and args[args.index("--permission-mode") + 1] == "dontAsk"


# -- refusal --------------------------------------------------------------------------


def test_a_denied_project_starts_no_session():
    """AC-4: the default deny keeps the AI+ family out."""
    run = FakeRun()
    result = _read(run, project="aiplus-demo")
    assert result.code == gr.EXIT_REFUSED and "aiplus-*" in result.note
    assert run.glm == []


def test_a_configured_deny_list_replaces_the_default():
    run = FakeRun()
    assert _read(run, project="aiplus-x", get=cfg(**{"glm_read.deny": "client-*"})).code == 0
    assert _read(run, project="client-a", get=cfg(**{"glm_read.deny": "client-*"})).code == gr.EXIT_REFUSED


# -- out of credit --------------------------------------------------------------------


def test_out_of_credit_is_exit_4():
    """AC-5."""
    run = FakeRun(stdout="", stderr="API Error: 429 [1113] insufficient balance", code=1)
    result = _read(run)
    assert result.code == gr.EXIT_NO_CREDIT and "Sonnet" in result.note


def test_a_long_answer_that_mentions_1113_is_still_an_answer():
    text = "The rule names [1113] at model-routing.md:30. " + "x " * 400
    run = FakeRun(stdout=text, code=0)
    assert _read(run).code == 0


def test_another_failure_keeps_its_own_code():
    run = FakeRun(stdout="", stderr="boom", code=2)
    result = _read(run)
    assert result.code == 2 and "boom" in result.note


# -- the night queue ------------------------------------------------------------------


def _projects(tmp_path, *names):
    out = []
    for n in names:
        (tmp_path / n).mkdir()
        out.append({"name": n, "path": str(tmp_path / n)})
    return lambda: out


def _jobs(*specs):
    return cfg(**{"glm_night.jobs": [{"name": n, "project": p, "prompt": f"job {n}"} for n, p in specs]})


def test_two_jobs_run_in_order_and_write_dated_digests(tmp_path):
    """AC-7."""
    seen = []

    def reader(prompt, paths, *, cwd, get, project_of):
        seen.append((prompt, cwd))
        return gr.ReadResult(0, f"digest for {prompt}")

    code, out = gr.night(get=_jobs(("a", "p1"), ("b", "p2")), reader=reader,
                         projects=_projects(tmp_path, "p1", "p2"), today="2026-12-06")
    assert code == 0 and [o.outcome for o in out] == ["ok", "ok"]
    assert [s[0] for s in seen] == ["job a", "job b"]
    assert (tmp_path / "p1/.set/glm-night/2026-12-06/a.md").read_text().endswith("digest for job a")
    assert (tmp_path / "p2/.set/glm-night/2026-12-06/b.md").exists()


def test_nothing_configured_runs_nothing(tmp_path):
    """AC-8."""
    called = []
    code, out = gr.night(get=cfg(), reader=lambda *a, **k: called.append(1), projects=lambda: [])
    assert (code, out, called) == (0, [], [])


def test_no_credit_ends_the_night(tmp_path):
    """AC-9."""
    results = iter([gr.ReadResult(0, "ok"), gr.ReadResult(gr.EXIT_NO_CREDIT, "")])
    calls = []

    def reader(prompt, paths, **kw):
        calls.append(prompt)
        return next(results)

    code, out = gr.night(get=_jobs(("a", "p"), ("b", "p"), ("c", "p")), reader=reader,
                         projects=_projects(tmp_path, "p"), today="d")
    assert code == gr.EXIT_NO_CREDIT and len(calls) == 2
    assert [o.outcome for o in out] == ["ok", "no credit", "skipped (no credit)"]


def test_an_unknown_project_is_skipped_and_the_next_runs(tmp_path):
    """AC-10."""
    code, out = gr.night(get=_jobs(("a", "ghost"), ("b", "p")),
                         reader=lambda *a, **k: gr.ReadResult(0, "x"),
                         projects=_projects(tmp_path, "p"), today="d")
    assert code == 1 and [o.outcome for o in out] == ["skipped (unknown project)", "ok"]


def test_a_denied_job_is_skipped_not_fatal(tmp_path):
    results = iter([gr.ReadResult(gr.EXIT_REFUSED, ""), gr.ReadResult(0, "x")])
    code, out = gr.night(get=_jobs(("a", "p"), ("b", "p")), reader=lambda *a, **k: next(results),
                         projects=_projects(tmp_path, "p"), today="d")
    assert code == 1 and [o.outcome for o in out] == ["skipped (denied)", "ok"]


# -- the deployed rule ----------------------------------------------------------------


def test_the_deployed_rule_names_the_reader_and_the_steering_split():
    """AC-6."""
    from pathlib import Path
    rule = (Path(__file__).resolve().parents[2] / "templates/core/rules/model-routing.md").read_text()
    reading = next(line for line in rule.splitlines() if "reading in bulk" in line).lower()
    assert "set-glm-read" in reading and "exit 3" in reading and "exit 4" in reading
    steering = next(line for line in rule.splitlines() if line.startswith("| steering"))
    assert "`sonnet`" in steering and "`fable` subagent" in steering and "review" in steering


# --------------------------------------------------------------------------- the deny list as stored

def _get_with(value):
    return lambda key, default=None, **_kw: value if key == "glm_read.deny" else default


def test_a_deny_list_stored_as_json_text_still_denies():
    """Wrong pattern (measured 2026-12-07 on a machine where `set-config set glm_read.deny
    '["aiplus-*"]'` had been run): the stored value is the TEXT of a JSON list, it was
    split on commas into the single entry `["aiplus-*"]`, no name matched it, and GLM
    was allowed in every project the list was written to keep it out of."""
    get = _get_with('["aiplus-*"]')
    assert gr.denied_by("aiplus-demo", get) == "aiplus-*"
    assert gr.denied_by("acme-app", get) is None
    assert gr.denied_by("aiplus-demo", _get_with('["x-*", "aiplus-*"]')) == "aiplus-*"


def test_the_other_stored_forms_of_the_deny_list_keep_working():
    assert gr.denied_by("aiplus-demo", _get_with(["aiplus-*"])) == "aiplus-*"
    assert gr.denied_by("aiplus-demo", _get_with("x-*, aiplus-*")) == "aiplus-*"
    assert gr.denied_by("aiplus-demo", _get_with(None)) == "aiplus-*"      # the default
    assert gr.denied_by("aiplus-demo", _get_with("[]")) is None            # an explicit empty list


def test_a_deny_list_that_cannot_be_read_denies_everywhere():
    for broken in ('["aiplus-*"', '[1, ', '["a" "b"]'):
        assert gr.denied_by("acme-app", _get_with(broken)) is not None
