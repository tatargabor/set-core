"""change glm-reader-sonnet-control: the GLM reader and the night queue, with a fake runner.

Live checks done separately (2026-12-06): a real read in set-core cited three lines, each
checked; a write prompt that bypassed the reader prompt could not create a file, `git log` ran.
"""

from __future__ import annotations

import json
import subprocess

import pytest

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


def test_the_deployed_rule_names_the_reader_and_who_steers():
    """AC-6."""
    from pathlib import Path
    rule = (Path(__file__).resolve().parents[2] / "templates/core/rules/model-routing.md").read_text()
    reading = next(line for line in rule.splitlines() if "reading in bulk" in line).lower()
    assert "set-glm-read" in reading and "exit 3" in reading and "exit 4" in reading
    steering = next(line for line in rule.splitlines() if line.startswith("| `coordinate`"))
    assert "desk" in steering and "`set-route show`" in rule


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


def test_b351_glm_session_hides_denied_projects_in_registry_wide_tools(tmp_path, monkeypatch):
    """B-351: inside any non-Anthropic session (SET_PROVIDER != anthropic, or GLM base URL /
    aliases), registry-wide tools (`set-progress`, `set-threads`, `set-kb` linked search) omit
    projects matching `glm_read.deny` AND strip denied `about_project`/`links` from allowed
    records; outside non-Anthropic sessions they keep showing them."""
    from set_kb import config as kb_cfg, lifecycle as kb_lc
    from set_orch.fleet import progress_feed as pf
    from set_orch.threads import cli as tcli
    from set_orch.threads import finder as tfinder
    from set_orch.threads import ledger as th
    from set_orch.threads import view as tview

    assert gr.is_glm_session({"SET_PROVIDER": "glm"}) is True
    assert gr.is_glm_session({"SET_PROVIDER": "agy"}) is False
    assert gr.is_glm_session({"SET_PROVIDER": "gemini"}) is False
    # Exercise real providers.json lookup (without injecting gemini_base_url) for SET_PROVIDER=gemini
    cfg_dir = tmp_path / "xdg" / "set-core"
    cfg_dir.mkdir(parents=True)
    providers_file = cfg_dir / "providers.json"
    providers_file.write_text(json.dumps({
        "version": 1,
        "default": {"provider": "anthropic", "model": "sonnet"},
        "providers": {
            "anthropic": {"models": ["sonnet"], "requires_credential": False, "credential": None,
                          "default_model": "sonnet", "env": {}, "args": []},
            "gemini": {"models": ["gemini-3-pro"], "requires_credential": True,
                       "credential": {"base_url": "http://127.0.0.1:4141", "token": "test-tok"},
                       "default_model": "gemini-3-pro", "env": {}, "args": []},
        },
        "projects": {},
    }), encoding="utf-8")
    providers_file.chmod(0o600)
    monkeypatch.delenv("SET_CONFIG_DIR", raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    assert gr.is_glm_session({"SET_PROVIDER": "gemini", "ANTHROPIC_BASE_URL": "http://127.0.0.1:4141"}) is False
    assert gr.is_glm_session({"SET_PROVIDER": "gemini", "ANTHROPIC_BASE_URL": "http://127.0.0.1:9999"}) is True
    assert gr.is_glm_session({"SET_PROVIDER": "custom-glm"}) is True
    assert gr.is_glm_session({"SET_PROVIDER": "anthropic"}) is False
    assert gr.is_glm_session({
        "SET_PROVIDER": "anthropic",
        "ANTHROPIC_BASE_URL": "https://api.z.ai/api/anthropic",
    }) is True
    assert gr.is_glm_session({"ANTHROPIC_BASE_URL": "https://api.z.ai/api/anthropic"}) is True
    assert gr.is_glm_session({"ANTHROPIC_BASE_URL": "https://api.anthropic.com"}) is False
    assert gr.is_glm_session({"ANTHROPIC_DEFAULT_SONNET_MODEL": "glm-5.3"}) is True

    allowed_dir = tmp_path / "public-tool"
    denied_dir = tmp_path / "aiplus-secret"
    shared_dir = tmp_path / "shared-tree"
    allowed_dir.mkdir()
    denied_dir.mkdir()
    shared_dir.mkdir()
    registry = [
        {"name": "public-tool", "path": str(allowed_dir)},
        {"name": "aiplus-secret", "path": str(denied_dir)},
        # Path basename denied even under an innocuous alias name
        {"name": "alias-name", "path": str(denied_dir)},
        # Same path registered under both an allowed alias and a denied name
        {"name": "innocent-dup", "path": str(shared_dir)},
        {"name": "aiplus-dup", "path": str(shared_dir)},
    ]

    # Outside non-Anthropic session: all five visible
    monkeypatch.setenv("SET_PROVIDER", "anthropic")
    monkeypatch.delenv("ANTHROPIC_BASE_URL", raising=False)
    monkeypatch.delenv("ANTHROPIC_DEFAULT_SONNET_MODEL", raising=False)
    monkeypatch.delenv("ANTHROPIC_DEFAULT_HAIKU_MODEL", raising=False)
    monkeypatch.delenv("ANTHROPIC_DEFAULT_OPUS_MODEL", raising=False)
    w_pf = pf.World(get=_get_with('["aiplus-*"]'), projects=lambda: registry)
    watched_anth, _ = pf.watched_projects(w_pf)
    assert [p["name"] for p in watched_anth] == [
        "public-tool", "aiplus-secret", "alias-name", "innocent-dup", "aiplus-dup",
    ]

    # Inside trusted Google (`agy`) session: all five remain visible
    monkeypatch.setenv("SET_PROVIDER", "agy")
    watched_agy, filtered_agy = pf.watched_projects(w_pf)
    assert [p["name"] for p in watched_agy] == [
        "public-tool", "aiplus-secret", "alias-name", "innocent-dup", "aiplus-dup",
    ]
    assert filtered_agy == 0

    # Inside untrusted (`glm`) session: denied projects AND same-path aliases dropped
    monkeypatch.setenv("SET_PROVIDER", "glm")
    watched_glm, filtered_glm = pf.watched_projects(w_pf)
    assert [p["name"] for p in watched_glm] == ["public-tool"]
    assert filtered_glm == 4

    state = tmp_path / "threads-state"
    state.mkdir()
    for name, path in (("public-tool", allowed_dir), ("aiplus-secret", denied_dir),
                       ("innocent-dup", shared_dir)):
        pkey = th.project_key(path.resolve())
        extra = {}
        if name == "public-tool":
            # Allowed record referencing a denied project AND a basename-denied alias via about_project/links
            extra = {
                "about_project": "alias-name",
                "about_projects": ["aiplus-secret", "alias-name", "innocent-dup", "public-tool"],
                "links": [
                    {"project": "aiplus-secret", "kind": "doc", "path": "docs/secret.md", "heading": "Secret"},
                    {"project": "alias-name", "kind": "doc", "path": "docs/alias.md", "heading": "AliasSecret"},
                    {"project": "public-tool", "kind": "doc", "path": "docs/ok.md", "heading": "OK"},
                ],
                "said_by": "person",
                "said_at": "2026-12-26T10:00:00Z",
                "quote": "check this",
            }
        (state / f"{pkey}.json").write_text(json.dumps({
            "version": 1, "project": name, "last_scan": 1700000000.0,
            "sources": {},
            "threads": {
                f"t-{name}": {
                    "id": f"t-{name}", "project": name, "source": "handoff",
                    "title": f"work in {name}", "state": "open", "first_seen": 1700000000.0,
                    **extra,
                },
                f"c-{name}": {
                    "id": f"c-{name}", "project": name, "source": "found",
                    "title": f"ask in {name}", "state": "candidate", "state_word": "open",
                    "first_seen": 1700000000.0, **extra,
                },
            },
        }), encoding="utf-8")

    lines = []
    w_th = tcli.World(get=_get_with('["aiplus-*"]'), projects=lambda: registry,
                      state_dir=state, now=lambda: 1700000100.0, out=lines.append)
    idx = tview._registry_index(w_th)
    assert [n for n, _ in idx.values()] == ["public-tool"]

    # list --json strips denied project records, same-path aliases, AND basename-denied about_project/links
    args_json = type("Args", (), {"about": None, "candidates": False, "asks": False,
                                  "project": None, "source": None, "all": True, "json": True})()
    assert tcli.list_threads(args_json, w_th) == 0
    listed_raw = "\n".join(lines)
    listed = json.loads(listed_raw)
    assert all(r["project"] == "public-tool" for r in listed)
    assert all(r.get("about_project") is None for r in listed)
    assert all(lk["project"] == "public-tool" for r in listed for lk in (r.get("links") or []))
    for forbidden in ("aiplus-secret", "alias-name", "innocent-dup", "docs/alias.md"):
        assert forbidden not in listed_raw

    # --about on a basename-denied alias returns empty
    lines.clear()
    args_about = type("Args", (), {"about": "alias-name", "candidates": False, "asks": False,
                                   "project": None, "source": None, "all": False, "json": True})()
    assert tcli.list_threads(args_about, w_th) == 0
    assert "\n".join(lines).strip() == "[]"

    # --asks strips denied about_project and links
    lines.clear()
    args_asks = type("Args", (), {"about": None, "candidates": False, "asks": True,
                                  "project": None, "source": None, "all": False, "json": True})()
    assert tcli.list_threads(args_asks, w_th) == 0
    asks_out = "\n".join(lines)
    assert "public-tool" in asks_out
    for forbidden in ("aiplus-secret", "alias-name", "docs/secret.md", "docs/alias.md"):
        assert forbidden not in asks_out

    # find --dry-run hides denied projects and same-path aliases
    sessions_root = tmp_path / "sessions"
    sessions_root.mkdir()
    monkeypatch.setattr(tfinder.transcripts, "DEFAULT_ROOT", sessions_root)
    lines.clear()
    args_dry = type("Args", (), {"dry_run": True, "project": None, "max_calls": None,
                                 "only_sessions": None, "run_token": None})()
    assert tfinder._find_body(w_th, args_dry, tfinder.settings(w_th.get), state,
                              dry=True, cursor={"version": 1, "sessions": {}}, prompt_header="") == 0
    dry_out = "\n".join(lines)
    assert "public-tool" in dry_out
    for forbidden in ("aiplus-secret", "alias-name", "innocent-dup", "aiplus-dup"):
        assert forbidden not in dry_out

    # evalsample.run omits denied projects from eval output instead of printing "project-not-registered"
    from set_orch.threads import evalsample as teval
    sample_file = teval.sample_path(state)
    sample_file.parent.mkdir(parents=True, exist_ok=True)
    sample_file.write_text(json.dumps({
        "version": 1,
        "sessions": [
            {"project": "aiplus-secret", "session": "s-denied", "instructions": []},
            {"project": "alias-name", "session": "s-alias", "instructions": []},
            {"project": "public-tool", "session": "s-ok", "instructions": []},
        ],
    }), encoding="utf-8")
    lines.clear()
    args_eval = type("Args", (), {"read": False, "links": False, "json": True})()
    assert teval.run(args_eval, w_th) == 0
    eval_out = "\n".join(lines)
    assert "public-tool" in eval_out and "aiplus-secret" not in eval_out and "alias-name" not in eval_out

    # set-kb linked_project / search_linked hide denied linked projects
    reg_file = tmp_path / "projects.json"
    reg_file.write_text(json.dumps({
        "projects": {
            "public-tool": {"path": str(allowed_dir)},
            "aiplus-secret": {"path": str(denied_dir)},
            "alias-name": {"path": str(denied_dir)},
            "innocent-dup": {"path": str(shared_dir)},
            "aiplus-dup": {"path": str(shared_dir)},
        }
    }), encoding="utf-8")
    monkeypatch.setenv("SET_CORE_REGISTRY", str(reg_file))
    cfg_dir = tmp_path / "cfg"
    cfg_dir.mkdir()
    (cfg_dir / "config.json").write_text(json.dumps({"glm_read.deny": '["aiplus-*"]'}), encoding="utf-8")
    monkeypatch.setenv("SET_CONFIG_DIR", str(cfg_dir))
    proj = kb_lc.Project(
        root=str(allowed_dir),
        db_path=str(allowed_dir / ".kb.db"),
        lock_path=str(allowed_dir / ".kb.lock"),
        config=kb_cfg.KbConfig(
            sources=[], channels=[], scopes=[], exclude=[],
            linked=[
                kb_cfg.LinkedConfig(project="aiplus-secret"),
                kb_cfg.LinkedConfig(project="innocent-dup"),
            ],
        ),
    )
    with pytest.raises(kb_lc.ProjectError, match="glm_read.deny"):
        kb_lc.linked_project(proj, "aiplus-secret")
    with pytest.raises(kb_lc.ProjectError, match="glm_read.deny"):
        kb_lc.linked_project(proj, "innocent-dup")
    assert kb_lc.search_linked(proj, "anything") == []

    # MCP fleet brief tools (`fleet_overview`, `fleet_project`, `fleet_waiting`) hide denied projects & queue items
    from set_orch.fleet import brief as fbrief
    monkeypatch.setattr(fbrief, "load_projects", lambda: registry)
    monkeypatch.setattr(fbrief, "_live", lambda: ({
        str(allowed_dir.resolve()): [type("A", (), {"session_id": "s1"})()],
        str(denied_dir.resolve()): [type("A", (), {"session_id": "s2"})()],
        str(shared_dir.resolve()): [type("A", (), {"session_id": "s3"})()],
    }, []))
    monkeypatch.setattr(fbrief.instruct, "read_seats", lambda timeout=3.0: {})
    monkeypatch.setattr(fbrief, "_commits", lambda root, n: ["commit msg"])
    monkeypatch.setattr(fbrief, "_queue", lambda: ([
        {"source": "agent-questions", "project": "public-tool", "kind": "question", "title": "public Q", "since": 100.0},
        {"source": "agent-questions", "project": "aiplus-secret", "kind": "question", "title": "secret Q", "since": 100.0},
        {"source": "bus-owner", "agent": "alias-name#1234", "kind": "request", "title": "alias bus Q", "since": 100.0},
        {"source": "bus-owner", "agent": "public-tool#1234", "room": "dm-aiplus-secret--public-tool",
         "kind": "request", "title": "secret dm line", "since": 100.0},
        {"source": "agent-questions", "project": "innocent-dup", "kind": "question", "title": "dup Q", "since": 100.0},
    ], []))
    ov = fbrief.overview()
    assert "public-tool" in ov
    for forbidden in ("aiplus-secret", "alias-name", "innocent-dup", "aiplus-dup"):
        assert forbidden not in ov
    assert "No registered project matches" in fbrief.project("aiplus-secret")
    assert "No registered project matches" in fbrief.project("innocent-dup")
    pub_proj = fbrief.project("public-tool")
    assert "public Q" in pub_proj and "secret dm line" not in pub_proj
    wt = fbrief.waiting_for_owner()
    assert "public Q" in wt
    for forbidden in ("secret Q", "alias bus Q", "secret dm line", "dup Q",
                      "aiplus-secret", "alias-name", "innocent-dup"):
        assert forbidden not in wt

    # MCP server `_kb_project` hides denied and same-path-aliased projects
    import importlib.util
    import sys
    import types
    from pathlib import Path
    subprocess.run(["git", "init", "-q", str(allowed_dir)], check=True)
    stub = types.ModuleType("fastmcp")

    class _FakeMCP:
        def __init__(self, name=None):
            self.name = name

        def tool(self, fn=None, **kwargs):
            return (lambda f: f)(fn) if fn is not None else (lambda f: f)

        def resource(self, *args, **kwargs):
            return lambda f: f

    stub.FastMCP = _FakeMCP
    monkeypatch.setitem(sys.modules, "fastmcp", stub)
    mcp_path = Path(__file__).resolve().parents[2] / "mcp-server" / "set_mcp_server.py"
    spec = importlib.util.spec_from_file_location("_test_set_mcp_server", mcp_path)
    mcp_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mcp_mod)
    assert mcp_mod._kb_project("aiplus-secret")[0] is None
    assert mcp_mod._kb_project("innocent-dup")[0] is None
    assert mcp_mod._kb_project("alias-name")[0] is None
    kb_name, kb_root, kb_err = mcp_mod._kb_project("public-tool")
    assert kb_err is None and kb_name == "public-tool" and kb_root == str(allowed_dir)
