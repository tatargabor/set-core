"""set-verdict: a verdict runs on the Anthropic provider even when the calling
shell belongs to a GLM session (model-routing rule: verdicts never on GLM)."""

import json
import importlib.util
from importlib.machinery import SourceFileLoader
from pathlib import Path

import pytest

BIN = Path(__file__).resolve().parents[2] / "bin" / "set-verdict"


@pytest.fixture
def sv(tmp_path, monkeypatch):
    cfg = tmp_path / "cfg" / "set-core"
    cfg.mkdir(parents=True)
    p = cfg / "providers.json"
    p.write_text(json.dumps({
        "default": {"provider": "anthropic", "model": "opus"},
        "providers": {
            "anthropic": {"models": ["haiku", "sonnet", "opus"], "requires_credential": False,
                          "default_model": "opus", "credential": None, "env": {}, "args": []},
            "glm": {"models": ["glm-5.3"], "requires_credential": True, "default_model": "glm-5.3",
                    "credential": {"token": "t", "base_url": "https://glm.invalid/api"},
                    "env": {"CLAUDE_CODE_MAX_CONTEXT_TOKENS": "900000"}, "args": [],
                    "model_aliases": {"sonnet": "glm-5.3"}},
        },
        "projects": {},
    }))
    p.chmod(0o600)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    loader = SourceFileLoader("set_verdict_under_test", str(BIN))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


GLM_SHELL = {
    "PATH": "/usr/bin", "HOME": "/h",
    "ANTHROPIC_BASE_URL": "https://glm.invalid/api",
    "ANTHROPIC_AUTH_TOKEN": "glm-token",
    "ANTHROPIC_DEFAULT_SONNET_MODEL": "glm-5.3",
    "ANTHROPIC_DEFAULT_OPUS_MODEL": "glm-5.3",
    "CLAUDE_CODE_MAX_CONTEXT_TOKENS": "900000",
}


def test_a_glm_shell_loses_every_glm_key(sv):
    plan, env, argv = sv.build(["openspec-verifier", "verify x"], GLM_SHELL)
    assert plan.provider == "anthropic"
    for k in GLM_SHELL:
        if k not in ("PATH", "HOME"):
            assert k not in env, k
    assert env["PATH"] == "/usr/bin"
    assert argv[:5] == ["claude", "-p", "verify x", "--agent", "openspec-verifier"]
    assert "--model" in argv


def test_model_flag_is_taken_not_passed_twice(sv):
    _, _, argv = sv.build(["code-reviewer", "r", "--model", "opus"], GLM_SHELL)
    assert argv.count("--model") == 1


def test_usage_error_without_a_prompt(sv):
    with pytest.raises(ValueError):
        sv.build(["code-reviewer"], GLM_SHELL)


def test_model_equals_form_is_taken_not_passed_twice(sv):
    plan, _, argv = sv.build(["code-reviewer", "r", "--model=opus"], GLM_SHELL)
    assert plan.model == "opus"
    assert sum(1 for a in argv if a == "--model" or a.startswith("--model=")) == 1


def test_main_without_a_prompt_exits_1_with_usage_and_starts_nothing(sv, monkeypatch, capsys):
    started = []
    monkeypatch.setattr(sv.os, "execvpe", lambda *a: started.append(a))
    assert sv.main(["code-reviewer"]) == 1
    assert "usage: set-verdict" in capsys.readouterr().err
    assert started == []
