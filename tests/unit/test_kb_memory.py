"""The native memory directory as the implicit `@memory` source
(change recall-delivery, requirement: the native memory directory is an
implicit source)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from conftest_kb import make_repo, write
from set_kb.config import CONFIG_REL, ConfigError, load_config
from set_kb.lifecycle import load_project, search_project
from set_kb.memory import PROJECTS_DIR_ENV, memory_dir, project_slug

SIGN_IN = (
    "# Test account sign-ins\n\nTest account sign in goes through the login tool, never by typing a password.\n\n"
    + "filler " * 30
    + "\n"
)


@pytest.fixture
def projects_dir(tmp_path, monkeypatch):
    d = tmp_path / "claude-projects"
    d.mkdir()
    monkeypatch.setenv(PROJECTS_DIR_ENV, str(d))
    return d


def make_project(tmp_path, config=None):
    root = make_repo(tmp_path, "repo")
    write(root / "README.md", "# Repo\n\nNothing about accounts here.\n\n" + "other " * 30 + "\n")
    if config is not None:
        write(root / CONFIG_REL, json.dumps(config))
    return load_project(root)


def put_memory(project, name="signin.md", text=SIGN_IN):
    return write(Path(memory_dir(project.root)) / name, text)


def run_cli(project, *args):
    env = {**os.environ}
    lib = str(Path(__file__).resolve().parents[2] / "lib")
    env["PYTHONPATH"] = lib + os.pathsep + env.get("PYTHONPATH", "")
    code = "import sys; from set_kb.cli import main; sys.exit(main(sys.argv[1:]))"
    return subprocess.run(
        [sys.executable, "-c", code, *args], cwd=project.root, env=env, capture_output=True, text=True
    )


def test_slug_matches_claude_code_naming():
    assert project_slug("/home/x/code2/set-core") == "-home-x-code2-set-core"
    assert project_slug("/home/x/.local/share/p") == "-home-x--local-share-p"


def test_projects_dir_follows_claude_config_dir(monkeypatch):
    monkeypatch.delenv(PROJECTS_DIR_ENV, raising=False)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", "/cfg/claude")
    assert memory_dir("/a/b") == "/cfg/claude/projects/-a-b/memory"


def test_memory_found_by_search(tmp_path, projects_dir):
    """AC-22: a memory file about sign-ins is listed under @memory."""
    project = make_project(tmp_path)
    put_memory(project)
    result = search_project(project, "test account sign in")
    hits = [h for h in result.hits if h.root == "@memory"]
    assert [h.path for h in hits] == ["signin.md"]
    assert hits[0].channel == "memory"


def test_memory_switched_off_by_config(tmp_path, projects_dir):
    """AC-23: "memory": false -> no @memory source, sources says off."""
    project = make_project(tmp_path, config={"memory": False})
    put_memory(project)
    result = search_project(project, "test account sign in")
    assert not [h for h in result.hits if h.root == "@memory"]
    out = run_cli(project, "sources")
    assert out.returncode == 0, out.stderr
    assert "off by config" in out.stdout


def test_no_memory_directory(tmp_path, projects_dir):
    """AC-24: no directory -> repository-only search, sources says absent."""
    project = make_project(tmp_path)
    result = search_project(project, "accounts")
    assert [h.path for h in result.hits] == ["README.md"]
    out = run_cli(project, "sources")
    assert out.returncode == 0, out.stderr
    assert "absent" in out.stdout


def test_sources_lists_path_when_on(tmp_path, projects_dir):
    project = make_project(tmp_path)
    put_memory(project)
    out = run_cli(project, "sources", "--json")
    mem = json.loads(out.stdout)["memory"]
    assert mem["state"] == "on" and mem["path"] == memory_dir(project.root)


def test_get_returns_memory_file(tmp_path, projects_dir):
    project = make_project(tmp_path)
    put_memory(project)
    search_project(project, "sign in")
    out = run_cli(project, "get", "@memory/signin.md")
    assert out.returncode == 0, out.stderr
    assert "login tool" in out.stdout
    assert run_cli(project, "get", "@memory/../x.md").returncode == 1


def test_doctor_reports_memory(tmp_path, projects_dir):
    project = make_project(tmp_path)
    out = run_cli(project, "doctor")
    assert "@memory" in out.stdout and "absent" in out.stdout


def test_memory_must_be_boolean(tmp_path):
    root = make_repo(tmp_path, "repo")
    write(root / CONFIG_REL, json.dumps({"memory": "no"}))
    with pytest.raises(ConfigError, match=r"config\.memory"):
        load_config(root)


def test_removing_memory_dir_drops_the_source(tmp_path, projects_dir):
    project = make_project(tmp_path)
    f = put_memory(project)
    assert [h for h in search_project(project, "sign in").hits if h.root == "@memory"]
    f.unlink()
    Path(memory_dir(project.root)).rmdir()
    assert not [h for h in search_project(project, "sign in").hits if h.root == "@memory"]
