"""B-270: `set-leakscan --install-claude-gate` — the agent-side leak gate fails
closed for publication in every tree, and open for everything else.

The fail direction is the point: a missing scanner must never let a commit or a
push through unscanned (pass direction), and must never refuse an unrelated Bash
call (which would make a clone without set-core unusable and get the gate removed).
"""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SCANNER = Path(__file__).resolve().parents[2] / "bin" / "set-leakscan"
GATE_REL = Path(".claude") / "hooks" / "set-leakscan-gate"
GATE_CMD = 'sh "$CLAUDE_PROJECT_DIR/.claude/hooks/set-leakscan-gate"'


def git(*args, cwd):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / "repo"
    r.mkdir()
    git("init", "-q", cwd=r)
    return r


def install(repo, *extra):
    return subprocess.run([sys.executable, str(SCANNER), "--install-claude-gate", *extra],
                          cwd=repo, capture_output=True, text=True,
                          env={**os.environ, "HOME": str(repo.parent / "home")})


def write_settings(repo, doc):
    (repo / ".claude").mkdir(exist_ok=True)
    (repo / ".claude" / "settings.json").write_text(json.dumps(doc, indent=2))


def read_settings(repo):
    return json.loads((repo / ".claude" / "settings.json").read_text())


def run_shim(repo, command, path_dirs, home, args=()):
    """Run the installed shim the way Claude Code would, with a controlled PATH."""
    payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": command}})
    env = {"PATH": os.pathsep.join(str(d) for d in path_dirs), "HOME": str(home)}
    sh = shutil.which("sh")
    return subprocess.run([sh, str(repo / GATE_REL), *args], input=payload,
                          capture_output=True, text=True, env=env)


def minimal_path(tmp_path):
    """A PATH holding only what the shim needs besides the scanner: jq, cat."""
    d = tmp_path / "minbin"
    d.mkdir(exist_ok=True)
    for tool in ("jq", "cat"):
        src = shutil.which(tool)
        if src and not (d / tool).exists():
            (d / tool).symlink_to(src)
    return d


def test_rewires_bare_command_and_keeps_sibling(repo):
    write_settings(repo, {"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [
        {"type": "command", "command": "set-hook-leakscan", "timeout": 30},
        {"type": "command", "command": "set-hook-checkout-guard PreToolUse"},
    ]}]}})
    r = install(repo)
    assert r.returncode == 0, r.stderr
    hooks = read_settings(repo)["hooks"]["PreToolUse"][0]["hooks"]
    assert hooks[0]["command"] == GATE_CMD
    assert hooks[0]["onFailure"] == "block"
    assert hooks[1] == {"type": "command", "command": "set-hook-checkout-guard PreToolUse"}
    assert len(hooks) == 2
    assert os.access(repo / GATE_REL, os.X_OK)


def test_adds_gate_when_none_is_wired(repo):
    write_settings(repo, {"hooks": {"Stop": [{"matcher": "", "hooks": [
        {"type": "command", "command": "x"}]}]}})
    assert install(repo).returncode == 0
    doc = read_settings(repo)
    assert doc["hooks"]["Stop"][0]["hooks"][0]["command"] == "x"
    bash = [e for e in doc["hooks"]["PreToolUse"] if e["matcher"] == "Bash"]
    assert bash and bash[0]["hooks"][0]["command"] == GATE_CMD


def test_rerun_changes_nothing(repo):
    write_settings(repo, {"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [
        {"type": "command", "command": "set-hook-leakscan"}]}]}})
    install(repo)
    before = ((repo / ".claude" / "settings.json").read_bytes(),
              (repo / GATE_REL).read_bytes())
    r = install(repo)
    assert r.returncode == 0
    after = ((repo / ".claude" / "settings.json").read_bytes(),
             (repo / GATE_REL).read_bytes())
    assert before == after
    assert r.stdout.count("in place") == 2, r.stdout


def test_handwritten_shim_is_left_alone(repo):
    (repo / GATE_REL).parent.mkdir(parents=True)
    (repo / GATE_REL).write_text("#!/bin/sh\nexit 0\n")
    write_settings(repo, {"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [
        {"type": "command", "command": "set-hook-leakscan"}]}]}})
    r = install(repo)
    assert r.returncode == 1
    assert "LEFT UNTOUCHED" in r.stdout
    assert (repo / GATE_REL).read_text() == "#!/bin/sh\nexit 0\n"
    assert read_settings(repo)["hooks"]["PreToolUse"][0]["hooks"][0]["command"] == "set-hook-leakscan"


@pytest.mark.skipif(not shutil.which("jq"), reason="jq extracts the command")
@pytest.mark.parametrize("command,expected", [
    ("git push origin main", 2),
    ("cd sub && git -c core.hooksPath= commit -m x", 2),
    ("ls -la", 0),
    ("echo hello", 0),
])
def test_shim_without_scanner(repo, tmp_path, command, expected):
    assert install(repo).returncode == 0
    home = tmp_path / "emptyhome"
    home.mkdir()
    r = run_shim(repo, command, [minimal_path(tmp_path)], home)
    assert r.returncode == expected, (r.stdout, r.stderr)
    if expected == 2:
        assert "not installed" in r.stderr


@pytest.mark.parametrize("status", [0, 2, 7])
def test_shim_passes_scanner_status_through(repo, tmp_path, status):
    assert install(repo).returncode == 0
    stub = tmp_path / "stubbin"
    stub.mkdir()
    seen = tmp_path / "seen.json"
    (stub / "set-hook-leakscan").write_text(
        f"#!/bin/sh\ncat > '{seen}'\nexit {status}\n")
    (stub / "set-hook-leakscan").chmod(0o755)
    r = run_shim(repo, "git push", [stub, minimal_path(tmp_path)], tmp_path)
    assert r.returncode == status
    assert json.loads(seen.read_text())["tool_input"]["command"] == "git push"


def test_scanner_in_local_bin_is_found_without_path(repo, tmp_path):
    assert install(repo).returncode == 0
    home = tmp_path / "h"
    (home / ".local" / "bin").mkdir(parents=True)
    s = home / ".local" / "bin" / "set-hook-leakscan"
    s.write_text("#!/bin/sh\ncat >/dev/null\nexit 7\n")
    s.chmod(0o755)
    r = run_shim(repo, "ls", [minimal_path(tmp_path)], home)
    assert r.returncode == 7          # the stub's verdict, not the shim's own "ls → 0"


# ─── a tree that wires its OWN leak gate (a family wrapper with its own policy) ──
OWN = "acme-hook-leakscan"          # fictional: stands in for a tree's own gate


def stub_hook(d, name, status, seen=None):
    d.mkdir(exist_ok=True)
    body = f"cat > '{seen}'" if seen else "cat >/dev/null"
    (d / name).write_text(f"#!/bin/sh\n{body}\nexit {status}\n")
    (d / name).chmod(0o755)


def test_own_gate_is_kept_as_the_shim_argument(repo):
    write_settings(repo, {"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [
        {"type": "command", "command": OWN, "timeout": 45}]}]}})
    assert install(repo).returncode == 0
    hooks = read_settings(repo)["hooks"]["PreToolUse"][0]["hooks"]
    assert len(hooks) == 1                       # replaced, never a second gate in front
    assert hooks[0]["command"] == f"{GATE_CMD} {OWN}"
    assert hooks[0]["onFailure"] == "block" and hooks[0]["timeout"] == 45
    r = install(repo)
    assert r.stdout.count("in place") == 2, r.stdout


def test_gate_hook_option_when_nothing_is_wired(repo):
    assert install(repo, "--gate-hook", OWN).returncode == 0
    bash = read_settings(repo)["hooks"]["PreToolUse"][0]
    assert bash["hooks"][0]["command"] == f"{GATE_CMD} {OWN}"


def test_gate_hook_option_rejects_a_non_name(repo):
    r = install(repo, "--gate-hook", "x; rm -rf ~")
    assert r.returncode == 2
    assert "is not a command name" in r.stderr  # the installer's refusal, not argparse's
    assert not (repo / ".claude" / "settings.json").exists()


def test_a_path_command_is_not_rewired(repo):
    own = '"$CLAUDE_PROJECT_DIR/bin/set-hook-leakscan"'
    write_settings(repo, {"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [
        {"type": "command", "command": own, "onFailure": "block"}]}]}})
    assert install(repo).returncode == 0
    hooks = read_settings(repo)["hooks"]["PreToolUse"][0]["hooks"]
    assert hooks[1]["command"] == own            # left alone; the shim entry was added before it


def test_shim_runs_the_named_gate(repo, tmp_path):
    assert install(repo, "--gate-hook", OWN).returncode == 0
    d = tmp_path / "bin2"
    seen = tmp_path / "seen2.json"
    stub_hook(d, OWN, 7, seen)
    stub_hook(d, "set-hook-leakscan", 0)
    r = run_shim(repo, "git push", [d, minimal_path(tmp_path)], tmp_path, args=(OWN,))
    assert r.returncode == 7
    assert json.loads(seen.read_text())["tool_input"]["command"] == "git push"


@pytest.mark.skipif(not shutil.which("jq"), reason="jq extracts the command")
def test_missing_named_gate_is_never_substituted(repo, tmp_path):
    assert install(repo, "--gate-hook", OWN).returncode == 0
    d = tmp_path / "bin3"
    seen = tmp_path / "seen3.json"
    stub_hook(d, "set-hook-leakscan", 0, seen)   # a different gate, with a different policy
    r = run_shim(repo, "git commit -m x", [d, minimal_path(tmp_path)], tmp_path, args=(OWN,))
    assert r.returncode == 2
    assert OWN in r.stderr
    assert not seen.exists()                     # the other gate was not run in its place
    r = run_shim(repo, "ls", [d, minimal_path(tmp_path)], tmp_path, args=(OWN,))
    assert r.returncode == 0
