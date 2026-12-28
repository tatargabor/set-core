"""set-advisor: one read-only question to an Anthropic model, whatever the asking session runs on."""

import importlib.util
import json
import subprocess
from importlib.machinery import SourceFileLoader
from pathlib import Path
from types import SimpleNamespace

import pytest

BIN = Path(__file__).resolve().parents[2] / "bin" / "set-advisor"


@pytest.fixture
def adv(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    for args in (["init", "-q"], ["config", "user.email", "a@b.c"], ["config", "user.name", "n"]):
        subprocess.run(["git", "-C", str(repo), *args], check=True)
    (repo / "a.py").write_text("one = 1\n")
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-qm", "x"], check=True)
    (repo / "a.py").write_text("one = 2\n")
    monkeypatch.chdir(repo)
    loader = SourceFileLoader("set_advisor_under_test", str(BIN))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(mod)
    monkeypatch.setattr(mod, "load_or_legacy", lambda: ({}, None))
    monkeypatch.setattr(mod, "resolve", lambda provider, model, config: SimpleNamespace(
        env={"K": "v"}, unset=("ANTHROPIC_BASE_URL",), launch_args=lambda argv: ["--model", model],
        describe=lambda: f"{provider}: {model}"))
    monkeypatch.setattr(mod.routing, "place", lambda p: (None, None))
    mod.routed = lambda provider, model, effort: monkeypatch.setattr(mod.routing, "resolve", lambda *a: SimpleNamespace(
        chosen=SimpleNamespace(provider=provider, model=model, effort=effort)))
    mod.routed("anthropic", "opus", "xhigh")
    mod.calls = []

    def run(argv, prompt, **kw):
        mod.calls.append((argv, prompt, kw))
        return json.dumps({"type": "result", "result": "do X"}), "ok"

    mod.ask = lambda *args, run=run: mod.main(list(args), run=run)
    return mod


def test_it_asks_once_read_only_and_prints_the_advice(adv, capsys):
    assert adv.ask("Which way?", "a.py", "--diff") == 0
    argv, prompt, kw = adv.calls[0]
    assert argv[argv.index("--tools") + 1] == "Read,Grep,Glob" and "--strict-mcp-config" in argv
    assert "--restricted" in argv and json.loads(argv[argv.index("--settings") + 1])["disableAllHooks"] is True
    assert "bypassPermissions" not in " ".join(argv) and "--dangerously-skip-permissions" not in argv
    assert (argv[argv.index("--model") + 1], argv[argv.index("--effort") + 1]) == ("opus", "xhigh")
    assert "Which way?" in prompt and "- a.py" in prompt and "+one = 2" in prompt
    assert kw["unset"] == ("ANTHROPIC_BASE_URL",) and kw["timeout"] == 300 and kw["cwd"].endswith("repo")
    assert capsys.readouterr().out == "do X\n"


def test_a_hard_route_elsewhere_still_asks_an_anthropic_model(adv):
    adv.routed("agy", "gemini-4-neon", "high")
    adv.ask("Which way?")
    argv = adv.calls[0][0]
    assert (argv[argv.index("--model") + 1], argv[argv.index("--effort") + 1]) == ("opus", "high")


@pytest.mark.parametrize("args", [("",), ("q" * 9000,), ("q", "missing.py"), ("q", "/etc/hosts"), ("q", "--diff=--output=x"),
                                  ("q", "--diff", "no-such-ref")])
def test_wrong_usage_asks_nobody(adv, args, capsys):
    assert adv.ask(*args) == 2 and adv.calls == [] and "set-advisor:" in capsys.readouterr().err
    assert not Path("x").exists()


def test_no_advice_is_a_failure_with_its_reason(adv, capsys):
    assert adv.ask("q", run=lambda *a, **k: (None, "timed out after 300 s")) == 1
    said = capsys.readouterr()
    assert said.out == "" and "timed out after 300 s" in said.err


def test_a_long_diff_is_cut_and_says_so(adv):
    assert "[cut: 5 more characters" in adv.build_prompt("q", [], "x" * (adv.DIFF_MAX + 5))
