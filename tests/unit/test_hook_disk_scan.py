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
    "find /.. -name x",
    "find /tmp/../.. -name x",
    "find ~/.. -name x",
    "find $HOME/.. -name x",
    "find /./usr -name x",
    "grep -rn --color needle /usr",
    "fd x --search-path /",
    "fd x --search-path=/",
    "fd --search-path / initdb",
    "fd --search-path /",
    "fd --base-directory / initdb",
    "fd -td initdb /",
    "rg -trust needle /usr",
    "cd ~ && rg -tmake needle",
    "cd ~ && rg -tpdf needle",
    "rg --regexp=needle /",
    "grep -r --regexp=needle /usr",
    "ugrep -E needle /",
    "cd / && ugrep -r -t cpp needle",
    "cd / && ugrep -r -O py needle",
    "cd / && ugrep -r --file-type cpp needle",
    "cd / && echo | grep -r x",
    "du -sh /var>out",
    "find />/dev/null",
    "cat <<<foo\nfind / -name x",
    "bash <<E | tee log\nfind / -name x\nE",
    "cat <<E | bash | tee log\nfind / -name x\nE",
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


@pytest.mark.parametrize("tool,args", [
    ("find_by_name", {"SearchDirectory": "/"}),
    ("find_by_name", {"SearchDirectory": "/home/u"}),
    ("find_by_name", {"SearchDirectory": "~"}),
    ("find_by_name", {"SearchDirectory": "lib", "Pattern": "/**/initdb"}),
    ("find", {"searchDirectory": "/usr"}),
    ("find", {"path": "/"}),
    ("find", {"Pattern": "/var/**"}),
    ("grep_search", {"SearchPath": "/"}),
    ("grep_search", {"SearchPathUri": "file:///"}),
    ("grep_search", {"SearchPathUri": "file://localhost/usr"}),
    ("grep_search", {"paths": ["/tmp", "/"]}),
    ("grep_search", {"SearchPath": "src", "Includes": ["/**/secret"]}),
    ("grep", {"path": "/data", "pattern": "x"}),
    ("grep", {"paths": ["/home/u"]}),
    ("glob", {"path": "/"}),
    ("glob", {"pattern": "/**/initdb"}),
    ("search_directory", {"DirectoryPath": "/"}),
    ("search_directory", {"directoryPath": "/mnt/disk"}),
    ("find_by_name", {"SearchDirectory": "/home/u/x/.."}),
    ("grep_search", {"SearchPathUri": "file:/usr"}),
    ("grep_search", {"SearchPathUri": "file:///%75%73%72"}),
])
def test_agy_native_search_tools_refused(tool, args):
    out = json.loads(run({"toolCall": {"name": tool, "args": args}}))
    assert out["decision"] == "deny"


def test_cwd_at_root_refuses_implicit_dot_or_empty_path():
    assert "deny" in run({"tool_name": "Grep", "tool_input": {"pattern": "x"}, "cwd": "/home/u"})
    assert "deny" in run({"tool_name": "Glob", "tool_input": {"pattern": "**/*.py", "path": "."}, "cwd": "/"})
    assert "deny" in run({"tool_name": "Grep", "tool_input": {"pattern": "x", "path": ".."}, "cwd": "/home/u/code"})
    assert run({"tool_name": "Grep", "tool_input": {"pattern": "x"}, "cwd": "/home/u/code/repo"}) == ""
    assert json.loads(run({"toolCall": {"name": "find_by_name", "args": {"Pattern": "*.py"}}, "cwd": "/"}))["decision"] == "deny"
    assert json.loads(run({"toolCall": {"name": "grep_search", "args": {"SearchPath": "."}}, "cwd": "/home/u"}))["decision"] == "deny"
    assert json.loads(run({"toolCall": {"name": "find_by_name", "args": {"SearchDirectory": ".."}}, "cwd": "/home/u/code"}))["decision"] == "deny"
    assert run({"toolCall": {"name": "grep_search", "args": {"SearchPath": "."}}, "cwd": "/home/u/code/repo"}) == ""
    # Shell commands inherit cwd (and agy run_command's args.Cwd)
    assert "deny" in run({"tool_name": "Bash", "tool_input": {"command": "find . -name x"}, "cwd": "/home/u"})
    assert "deny" in run({"tool_name": "Bash", "tool_input": {"command": "grep -rn x"}, "cwd": "/home/u"})
    assert "deny" in run({"tool_name": "Bash", "tool_input": {"command": "find .. -name x"}, "cwd": "/home/u/code"})
    assert "deny" in run({"tool_name": "Bash", "tool_input": {"command": "find $PWD -name x"}, "cwd": "/home/u"})
    # Redirects, option values, and bare `*` must not defeat root-cwd checks
    for cmd in (
        "cd / && grep -r x 2>/dev/null",
        "grep -rn x 2>&1",
        "du -sh 2>/dev/null",
        "du -d 1",
        "tree -L 2",
        "fd -e py needle",
        "grep -r --include '*.py' x",
        "cd / && du -sh *",
        "du -sh *",
        "grep -r x *",
        "cat <(find / -name x)",
        'grep -r x 2>"/dev/null"',
        'du -sh >"$out"',
        "grep -r x \\\n2>/dev/null",
    ):
        assert "deny" in run({"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": "/home/u"}), cmd
    # Safe paths, quoted `<`, and piped stdin to rg stay allowed at a root cwd
    for cmd in (
        "cd code/repo && find . -name x",
        "grep -rn x src 2>/dev/null",
        "grep -rn '<div>' src",
        "ps aux | rg node",
        "ps aux |& rg node",
        "ps aux |\nrg node",
    ):
        assert run({"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": "/home/u"}) == "", cmd
    assert json.loads(run({"toolCall": {"name": "run_command", "args": {"CommandLine": "find . -name x", "Cwd": "/home/u"}}, "cwd": "/home/u/code/repo"}))["decision"] == "deny"
    assert run({"toolCall": {"name": "run_command", "args": {"CommandLine": "find . -name x", "Cwd": "/home/u/code/repo"}}, "cwd": "/home/u"}) == ""


@pytest.mark.parametrize("tool,args", [
    ("find_by_name", {"SearchDirectory": "/home/u/code/repo", "Pattern": "*.py"}),
    ("grep_search", {"SearchPath": "lib", "Query": "/"}),
    ("grep_search", {"SearchPathUri": "file:///home/u/code/repo/src"}),
    ("grep", {"path": "lib", "pattern": "/usr"}),
    ("glob", {"pattern": "**/*.py"}),
    ("search_directory", {"DirectoryPath": "/usr/lib/postgresql"}),
    ("read_file", {"Path": "/"}),
])
def test_agy_native_search_tools_allowed_prints_nothing(tool, args):
    assert run({"toolCall": {"name": tool, "args": args}}) == ""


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
