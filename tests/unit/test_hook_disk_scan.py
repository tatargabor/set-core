"""`set-hook-disk-scan`: refused and allowed forms, in both hook protocols."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

HOOK = Path(__file__).resolve().parents[2] / "bin" / "set-hook-disk-scan"

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="the hook needs node")


def run(payload) -> str:
    res = subprocess.run(["node", str(HOOK)], input=json.dumps(payload), capture_output=True, text=True, timeout=20)
    assert res.returncode == 0, res.stderr
    return res.stdout


@pytest.mark.parametrize("command", [
    "find / -name initdb",
    "find / -name initdb 2>/dev/null | head -1",
    "PG=$(find / -type f -name initdb)",
    "/usr/bin/find / -name initdb",
    "sudo find /usr -name initdb",
    "timeout 600 find /var -name pg_ctl",
    "find '/' -name x",
    "find ~ -name x",
    "find $HOME -name x",
    "find /home -name x",
    "find /data -name x",
    "find /media/disk -name x",
    "du -sh /var",
    "bash -c 'find / -name initdb'",
    "grep -rn initdb /",
    "grep -r -A 3 needle /usr",
    "rg needle ~/",
    "rg --files /",
    "cd /tmp && find / -name x",
    "find /home/u -name initdb",
    "grep -r x /home/u",
    "fd initdb /",
    "find /tmp /usr -name x",
    "/bin/bash -c 'find / -name x'",
    "# don't\nfind / -name 'x'",
    "cd / && find . -name initdb",
    "x=\"$(find / -name y)\"",
    "for f in a; do find / -name $f; done",
    "find // -name x",
    "bash <<'E'\nfind / -name x\nE",
    "cat <<E > f\ntext\nE\nfind / -name x",
])
def test_refused(command):
    out = json.loads(run({"tool_name": "Bash", "tool_input": {"command": command}}))
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny"


@pytest.mark.parametrize("command", [
    "command -v initdb",
    "dpkg -L postgresql-16",
    "git ls-files | grep initdb",
    "find /usr/lib/postgresql -name initdb",
    "find /var/log/app -name '*.log'",
    "find . -name x",
    "find /home/u/code/repo -name x",
    "grep -rn /usr src/",
    "grep -rn '/' lib/",
    "grep -n needle /var/log/syslog",
    "ls /",
    "rg -t py /usr src/",
    "grep -rn -m 1 /home lib/",
    "ls # never run find / here",
    "echo find /",
    "find . -name x > /dev/null",
    "cd /home/u/code/repo && grep -rn x .",
    "df -h /",
    "echo 'never run find / again'",
    "git commit -m \"fix: find / is refused\"",
    "cat > rule.md <<'E'\nnever run find / -name x\nE",
    "python3 - <<E\nprint(1)  # find / -name x\nE",
])
def test_allowed_prints_nothing(command):
    assert run({"tool_name": "Bash", "tool_input": {"command": command}}) == ""


def test_grep_and_glob_tools():
    assert "deny" in run({"tool_name": "Grep", "tool_input": {"pattern": "x", "path": "/"}})
    assert "deny" in run({"tool_name": "Glob", "tool_input": {"pattern": "/**/initdb"}})
    assert "deny" in run({"tool_name": "Glob", "tool_input": {"pattern": "/usr/**/initdb"}})
    assert "deny" in run({"tool_name": "Grep", "tool_input": {"pattern": "x", "path": "/home/u"}})
    assert run({"tool_name": "Grep", "tool_input": {"pattern": "/", "path": "lib"}}) == ""
    assert run({"tool_name": "Glob", "tool_input": {"pattern": "/usr/lib/postgresql/**/initdb"}}) == ""
    assert run({"tool_name": "Glob", "tool_input": {"pattern": "**/*.py"}}) == ""


def test_agy_protocol():
    def call(command):
        return {"toolCall": {"name": "run_command", "args": {"CommandLine": command}}}

    assert json.loads(run(call("find / -name initdb")))["decision"] == "deny"
    # Nothing, never "allow": an allow would skip agy's permission check.
    assert run(call("git status")) == ""


CASES = json.loads((Path(__file__).parent / "fixtures" / "disk-scan-cases.json").read_text())


@pytest.mark.parametrize("tool,args", CASES["deny"])
def test_shared_case_refused(tool, args):
    assert "deny" in run({"tool_name": tool, "tool_input": args})


@pytest.mark.parametrize("tool,args", CASES["allow"])
def test_shared_case_allowed(tool, args):
    assert run({"tool_name": tool, "tool_input": args}) == ""


@pytest.mark.parametrize("name", ["copy.mjs", "copy.cjs"])
def test_a_copy_runs_as_either_module_kind(tmp_path, name):
    copy = tmp_path / name
    copy.write_text(HOOK.read_text())
    res = subprocess.run(["node", str(copy), "--always"], capture_output=True, text=True, timeout=20,
                         input=json.dumps({"tool_name": "Bash", "tool_input": {"command": "find / -name x"}}))
    assert res.returncode == 0 and "deny" in res.stdout, res.stderr
