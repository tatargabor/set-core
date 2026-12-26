"""Heavy runs — `set_orch.heavy_runs` (change offload-heavy-runs).

The decision is driven with an injected machine measurement and host probe; slots are real
`flock`ed files in a tmp tree, because a slot that a dead process frees by itself is the property
under test. The live checks (Mac mini over ssh, Docker) are recorded in the change, not here.
"""

from __future__ import annotations

import fcntl
import json
import re
import shutil
import os
import subprocess
import tempfile
import sys
import time
from pathlib import Path

import pytest

from set_orch import heavy_runs as hr

HOST = {"name": "mini", "ssh": "mini-ssh", "executor": "native", "platform": "darwin", "slots": 1}

_REAL_DIRECT_RUNS = hr.direct_runs


@pytest.fixture(autouse=True)
def _no_live_direct_runs(monkeypatch, tmp_path):
    """The room check reads the live process table; a test run on a busy machine must not see it.
    Also isolate XDG_STATE_HOME so copy/slot locks never write into the real ~/.local/state."""
    monkeypatch.setattr(hr, "direct_runs", lambda *a, **k: 0)
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "_xdg_state"))


def cfg(**over):
    store = {}
    for k, v in over.items():
        store["heavy_runs." + k] = json.dumps(v) if isinstance(v, (list, dict)) else v
    return lambda key, project=None, default=None: store.get(key, default)


def roomy():
    return hr.Machine(load_per_core=0.3, mem_available_pct=40.0, cpus=32)


def busy():
    return hr.Machine(load_per_core=0.9, mem_available_pct=40.0, cpus=32)


def decide(tmp_path, get, machine=roomy, probe=lambda h: 0.12, **kw):
    return hr.decide(project="proj", local_only=kw.get("local_only", False), get=get, machine=machine,
                     probe=probe, base=tmp_path, can_offload=kw.get("can_offload", True))


# --------------------------------------------------------------------------- local room

def test_room_here_takes_a_local_slot(tmp_path):
    """AC-1."""
    d = decide(tmp_path, cfg())
    assert d.where == "local" and d.slot is not None
    d.slot.release()


def test_full_slots_do_not_start_locally(tmp_path):
    """AC-2: both local slots held by other runs."""
    held = [hr.take_slot(tmp_path / "local", 2) for _ in range(2)]
    d = decide(tmp_path, cfg())
    assert d.where == "wait" and "all 2 local slots are held" in d.why
    for s in held:
        s.release()


def test_memory_pressure_counts_as_no_room(tmp_path):
    d = decide(tmp_path, cfg(), machine=lambda: hr.Machine(0.1, 5.0, 32))
    assert d.where == "wait" and "available memory" in d.why


def test_a_killed_holder_frees_its_slot(tmp_path):
    """AC-4: no clean-up step — the kernel drops the flock with the process."""
    code = ("import sys,time; sys.path.insert(0, %r); from set_orch import heavy_runs as hr; "
            "from pathlib import Path; s=hr.take_slot(Path(%r), 1); print('held', flush=True); time.sleep(60)"
            % (str(Path(hr.__file__).parents[1]), str(tmp_path / "local")))
    proc = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True)
    assert proc.stdout.readline().strip() == "held"
    assert hr.take_slot(tmp_path / "local", 1) is None, "held by the other process"
    proc.kill()
    proc.wait()
    slot = hr.take_slot(tmp_path / "local", 1)
    assert slot is not None
    slot.release()


def test_slot_cpus_are_disjoint_blocks_and_wrap_on_a_small_machine():
    assert hr.slot_cpus(0, 8, 32) == list(range(0, 8))
    assert hr.slot_cpus(1, 8, 32) == list(range(8, 16))
    assert hr.slot_cpus(1, 8, 4) == [0, 1, 2, 3]


@pytest.mark.skipif(not hasattr(os, "sched_setaffinity"), reason="Linux affinity")
def test_a_local_slot_bounds_what_a_cpu_sized_pool_sees(capfd):
    """AC-3: the child — and its children — see only the slot's CPUs."""
    code = hr.run_local([sys.executable, "-c", "import os; print(len(os.sched_getaffinity(0)))"], [0, 1])
    assert code == 0 and capfd.readouterr().out.strip() == "2"


def test_the_local_exit_code_passes_through():
    assert hr.run_local(["exit 3"], None) == 3


# --------------------------------------------------------------------------- offload decision

def test_saturated_and_opted_in_goes_to_a_free_host(tmp_path):
    """AC-5."""
    d = decide(tmp_path, cfg(hosts=[HOST], offload="true", platforms="linux,darwin"), machine=busy)
    assert d.where == "host" and d.host.name == "mini"
    d.slot.release()


def test_not_opted_in_never_leaves(tmp_path):
    """AC-6, AC-8."""
    d = decide(tmp_path, cfg(hosts=[HOST], platforms="linux,darwin"), machine=busy)
    assert d.where == "wait" and "not opted in" in d.why


def test_platform_mismatch_does_not_offload(tmp_path):
    """AC-9."""
    d = decide(tmp_path, cfg(hosts=[HOST], offload="true", platforms="linux"), machine=busy)
    assert d.where == "wait" and "platform darwin" in d.why


def test_an_unreachable_host_does_not_qualify_and_frees_its_slot(tmp_path):
    """AC-7."""
    d = decide(tmp_path, cfg(hosts=[HOST], offload="true", platforms="darwin"), machine=busy, probe=lambda h: None)
    assert d.where == "wait" and "unreachable" in d.why
    assert hr.held_slots(tmp_path / "hosts" / "mini", 1) == 0


def test_a_loaded_host_does_not_qualify(tmp_path):
    d = decide(tmp_path, cfg(hosts=[HOST], offload="true", platforms="darwin"), machine=busy, probe=lambda h: 0.95)
    assert d.where == "wait" and "load per core 0.95" in d.why


def test_a_host_with_all_slots_held_does_not_qualify(tmp_path):
    held = hr.take_slot(tmp_path / "hosts" / "mini", 1)
    d = decide(tmp_path, cfg(hosts=[HOST], offload="true", platforms="darwin"), machine=busy)
    assert d.where == "wait" and "slots are held" in d.why
    held.release()


def test_a_docker_host_needs_the_project_image(tmp_path):
    """AC-12."""
    dock = {**HOST, "executor": "docker", "platform": "linux"}
    d = decide(tmp_path, cfg(hosts=[dock], offload="true"), machine=busy)
    assert d.where == "wait" and "heavy_runs.image" in d.why
    d = decide(tmp_path, cfg(hosts=[dock], offload="true", image="node:22-alpine"), machine=busy)
    assert d.where == "host"
    d.slot.release()


def test_local_only_never_offloads(tmp_path):
    d = decide(tmp_path, cfg(hosts=[HOST], offload="true", platforms="darwin"), machine=busy, local_only=True)
    assert d.where == "wait"


def test_parse_probe_reads_linux_and_macos_output():
    assert hr.parse_probe("0.50 0.40 0.30 1/600 123\n4\n") == (0.5, 4)
    assert hr.parse_probe("{ 1,16 1,26 1,24 }\n10\n") == (1.16, 10)
    assert hr.parse_probe("garbage") is None


# --------------------------------------------------------------------------- executors

def test_executor_commands():
    """AC-11: docker runs the image with the synced tree as the working directory, as the caller's uid."""
    rules = hr.ProjectRules(True, ["linux"], "node:22-alpine", "", [])
    dock = hr.Host(name="d", ssh="x", executor="docker")
    cmd = hr.executor_command(dock, rules, "set-offload/p", "sub", "npm test")
    assert cmd.startswith('docker run --rm --user "$(id -u):$(id -g)" -v "$HOME/set-offload/p:/w" -w /w/sub ')
    assert cmd.endswith("node:22-alpine sh -c 'npm test'")
    native = hr.executor_command(hr.Host(name="n", ssh="x"), rules, "set-offload/p", ".", "npm test")
    assert native == "bash -lc 'cd set-offload/p && npm test'"


def test_shell_text_keeps_a_single_command_line_and_quotes_an_argv():
    assert hr.shell_text(["npm test && npm run build"]) == "npm test && npm run build"
    assert hr.shell_text(["node", "--test", "a b.js"]) == "node --test 'a b.js'"


# --------------------------------------------------------------------------- the runner

def _run(tmp_path, decisions, remote=None, local=None, **kw):
    seq = iter(decisions)
    out = {"sleeps": 0}

    def sleep(_):
        out["sleeps"] += 1
    code = hr.run_heavy(["npm test"], cwd=str(tmp_path), get=cfg(), base=tmp_path, decide_fn=lambda **k: next(seq),
                        sleep=sleep, local=local or (lambda argv, cpus, **k: 0),
                        remote=remote or (lambda *a, **k: 0), **kw)
    return code, out


def test_a_remote_exit_code_is_the_result_and_is_ledgered_without_text(tmp_path, capsys):
    """AC-13, AC-17."""
    host = hr.Host(name="mini", ssh="x")
    slot = hr.take_slot(tmp_path / "hosts" / "mini", 1)
    code, _ = _run(tmp_path, [hr.Decision("host", why="busy", slot=slot, host=host)], remote=lambda *a, **k: 1)
    assert code == 1 and "running on mini" in capsys.readouterr().err
    [entry] = [json.loads(l) for l in (tmp_path / "ledger.jsonl").read_text().splitlines()]
    assert entry["where"] == "mini" and entry["exit"] == 1 and set(entry) == {"at", "project", "tree", "host_dir", "where", "wait_s", "run_s", "exit"}
    assert "npm" not in json.dumps(entry)
    assert hr.held_slots(tmp_path / "hosts" / "mini", 1) == 0


def test_a_failed_sync_falls_back_to_the_local_decision(tmp_path, capsys):
    """AC-14: never reported as a pass; the next decision is local-only."""
    host = hr.Host(name="mini", ssh="x")
    slot = hr.take_slot(tmp_path / "hosts" / "mini", 1)
    calls = []

    def boom(*a, **k):
        raise hr.TransportError("rsync to mini failed (exit 12)")
    seq = [hr.Decision("host", why="busy", slot=slot, host=host)]
    local_slot = hr.take_slot(tmp_path / "local", 1)
    seq.append(hr.Decision("local", slot=local_slot))
    code, _ = _run(tmp_path, seq, remote=boom, local=lambda argv, cpus, **k: calls.append("local") or 7)
    assert code == 7 and calls == ["local"]
    assert "offload to mini failed: rsync to mini failed" in capsys.readouterr().err


def _sync_world(tmp_path, rsync_codes):
    calls = []

    def run(cmd, **k):
        calls.append(cmd[0] if cmd[0] in ("rsync", "git") else "ssh")
        code = rsync_codes.pop(0) if cmd[0] == "rsync" else 0
        return subprocess.CompletedProcess(cmd, code, stdout="", stderr="")
    return run, calls


def test_a_sync_that_caught_a_file_mid_change_is_tried_once_more(tmp_path):
    # Measured 2026-12-05: the first sync of a live checkout exited 23; the same rsync then passed.
    run, calls = _sync_world(tmp_path, [23, 0])
    hr.sync(hr.Host(name="h", ssh="h"), "proj", str(tmp_path), run=run)
    assert calls.count("rsync") == 2


def test_a_sync_that_fails_twice_or_hard_is_a_transport_failure(tmp_path):
    run, calls = _sync_world(tmp_path, [23, 23])
    with pytest.raises(hr.TransportError, match="exit 23"):
        hr.sync(hr.Host(name="h", ssh="h"), "proj", str(tmp_path), run=run)
    run, calls = _sync_world(tmp_path, [12])
    with pytest.raises(hr.TransportError, match="exit 12"):
        hr.sync(hr.Host(name="h", ssh="h"), "proj", str(tmp_path), run=run)
    assert calls.count("rsync") == 1  # a hard failure is not retried


def test_no_wait_exits_75_and_waiting_says_why_once(tmp_path, capsys):
    code, _ = _run(tmp_path, [hr.Decision("wait", why="full")], no_wait=True)
    assert code == hr.EXIT_NO_WAIT
    capsys.readouterr()
    slot = hr.take_slot(tmp_path / "local", 1)
    code, out = _run(tmp_path, [hr.Decision("wait", why="full"), hr.Decision("wait", why="full"),
                                hr.Decision("local", slot=slot)])
    assert code == 0 and out["sleeps"] == 2
    assert capsys.readouterr().err.count("waiting for room") == 1


# --------------------------------------------------------------------------- the gate

def test_the_gate_steers_a_direct_heavy_command_only_while_saturated():
    """AC-15, AC-16."""
    refusal = hr.gate("npm test", get=cfg(), sat=lambda: "load per core 0.90 > 0.75")
    assert refusal and "set-run-heavy -- 'npm test'" in refusal
    assert hr.gate("npm test", get=cfg(), sat=lambda: None) is None


def test_the_gate_lets_the_runner_and_light_commands_through():
    sat = lambda: "busy"  # noqa: E731
    assert hr.gate("set-run-heavy -- npm test", get=cfg(), sat=sat) is None
    assert hr.gate("git status", get=cfg(), sat=sat) is None
    assert hr.gate("cd web && node --test --test-coverage src", get=cfg(), sat=sat)
    assert hr.gate("python -m pytest tests/unit -q", get=cfg(), sat=sat)


def test_the_gate_ignores_heredoc_bodies_but_not_the_command_around_them():
    """Measured 2026-12-05: two `cat <<'EOF'` writes were refused because the text named a test runner."""
    sat = lambda: "busy"  # noqa: E731
    note = "cat >> notes.md <<'EOF'\nran python -m pytest tests/unit; pytest-qt removed\nEOF\necho done"
    assert hr.gate(note, get=cfg(), sat=sat) is None
    two = "cat > a <<EOF\nnpm test\nEOF\ncat > b <<-\"END\"\n\tpytest\nEND"
    assert hr.gate(two, get=cfg(), sat=sat) is None
    after = "cat > a <<'EOF'\nnothing\nEOF\nnpm test"
    assert hr.gate(after, get=cfg(), sat=sat)  # the command after the body is still a command


def test_a_runner_named_as_an_argument_of_an_inert_command_is_not_a_run():
    """Measured 2026-12-05 under prefer remote: all five were refused, and the advice for the commit
    would have committed in a host's copy of the tree."""
    sat = lambda: "busy"  # noqa: E731
    for text in ['git commit -m "fix the pytest flake"', "grep -rn pytest tests/", "pip install pytest",
                 "command -v pytest", "echo run npm test later", 'ssh box "npm test"',
                 "git log --oneline | grep 'npm test'", "FOO=1 git commit -m 'a; npm test'"]:
        assert hr.gate(text, get=cfg(), sat=sat) is None, text


def test_a_run_behind_a_wrapper_a_shell_or_a_separator_is_still_a_run():
    """The other direction: narrowing the gate must not let a real run through."""
    sat = lambda: "busy"  # noqa: E731
    for text in ["timeout 600 node --test", "cd x && npm test", "FOO=1 npm test", 'bash -c "npm test"',
                 "echo $(npm test)", "ls | xargs pytest", "echo hi\npytest -q", "echo hi; npm run check",
                 "find . -name t -exec pytest {} +", "git bisect run pytest", "uv run pytest",
                 ".venv/bin/python -m pytest tests", "echo 'unbalanced; npm test"]:
        assert hr.gate(text, get=cfg(), sat=sat), text


def test_the_gate_knows_the_forms_that_passed_it_directly():
    """B-379: measured 2026-12-08 against the live gate."""
    sat = lambda: "busy"  # noqa: E731
    for text in ["npm run -s check", "npm run build", "npm --prefix web run build", "pnpm -C web build",
                 "pnpm -w test", "npm run lint", "npm run typecheck", "npx tsc --noEmit", "tsc -p tsconfig.json",
                 "cd web && node_modules/.bin/tsc --noEmit", "npx next build", "npm run test:e2e:studio",
                 "npm run check", "npm run check 2>&1 | tail -5"]:
        assert hr.gate(text, get=cfg(), sat=sat), text
    for text in ["npm run check:board", "tsc --version", "npm install typescript", "npm view lint",
                 "npm run dev", "ls node_modules/.bin/tsc", "git commit -m 'npm run build'"]:
        assert hr.gate(text, get=cfg(), sat=sat) is None, text


def test_one_to_three_named_test_files_are_light_and_anything_unclear_is_not():
    sat = lambda: "busy"  # noqa: E731
    for text in ["node --test src/lib/a.test.ts", "node --test a.test.mjs b.spec.js test/c.js",
                 "cd x && timeout 120 node --import tsx --test src/a.test.ts 2>&1 | tail -20",
                 "node --test --test-name-pattern 'one case' src/a.test.ts > out.log"]:
        assert hr.gate(text, get=cfg(), sat=sat) is None, text
    for text in ["node --test", "node --test src", "node --test 'src/**/*.test.ts'",
                 "node --test a.test.js b.test.js c.test.js d.test.js", "node --test $FILES",
                 "node --test $(ls *.test.ts)", "node --import ./setup.test.mjs --test",
                 "node --test --experimental-test-coverage a.test.js", "xargs node --test a.test.js",
                 "node --test a.test.js && node --test"]:
        assert hr.gate(text, get=cfg(), sat=sat), text


def test_only_a_build_refusal_says_the_files_are_not_copied_back():
    sat = lambda: "busy"  # noqa: E731
    assert "not copied back" in hr.gate("npm run build", get=cfg(), sat=sat)
    assert "not copied back" not in hr.gate("npm test", get=cfg(), sat=sat)


def test_a_tree_built_out_of_a_project_declares_it_in_its_own_git_config(tmp_path):
    """B-378: a release extract is a fresh repository with its own origin, and ran here."""
    registry = tmp_path / "projects.json"
    registry.write_text(json.dumps({"projects": {"source": {"path": str(tmp_path / "source")}}}))
    tree = tmp_path / "extract-1.2.3"
    subprocess.run(["git", "init", "-q", str(tree)], check=True)
    assert hr.project_name(str(tree), registry) == "extract-1.2.3"
    subprocess.run(["git", "-C", str(tree), "config", hr.DECLARE_KEY, "source"], check=True)
    assert hr.project_name(str(tree), registry) == "source"
    assert hr.tree_name("source", str(tree), registry).startswith("source--extract-1.2.3-")
    subprocess.run(["git", "-C", str(tree), "config", hr.DECLARE_KEY, "nobody"], check=True)
    assert hr.project_name(str(tree), registry) == "extract-1.2.3"
    clone = tmp_path / "clone"
    subprocess.run(["git", "-C", str(tree), "config", hr.DECLARE_KEY, "source"], check=True)
    subprocess.run(["git", "-C", str(tree), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                    "commit", "-q", "--allow-empty", "-m", "x"], check=True)
    subprocess.run(["git", "clone", "-q", str(tree), str(clone)], check=True)
    assert hr.project_name(str(clone), registry) == "clone"  # a clone does not carry the declaration


def test_a_continued_line_or_a_redirect_does_not_hide_the_rest_of_a_command():
    sat = lambda: "busy"  # noqa: E731
    for text in ["node --test a.test.js \\\n  b.test.js \\\n  c.test.js \\\n  d.test.js \\\n  src/",
                 "node --test a.test.js \\\n  --experimental-test-coverage",
                 "node --test a.test.js >out.log src/", "bash <<< 'npm test'", "> out.log npm test"]:
        assert hr.gate(text, get=cfg(), sat=sat), text


def test_many_flags_do_not_stall_the_gate():
    t0 = time.time()
    hr.gate("pnpm " + "--filter=a " * 40 + "-w " * 40 + "dev", get=cfg(), sat=lambda: "busy")
    assert time.time() - t0 < 2


def test_the_gate_script_fails_open_on_bad_input():
    root = Path(hr.__file__).parents[2]
    res = subprocess.run([str(root / "bin" / "set-hook-heavy-run")], input="not json", text=True, capture_output=True)
    assert res.returncode == 0


# --------------------------------------------------------------------------- limits and stops

def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    # a zombie still answers kill(0); it is dead for our purpose. The process may vanish between
    # the two reads — that is the stop working, not an error (measured: 1 run in 8 under load).
    try:
        return Path(f"/proc/{pid}/stat").read_text().split(")")[-1].split()[0] != "Z"
    except (FileNotFoundError, ProcessLookupError):
        return False


def _wait_gone(pid: int, s: float = 5.0) -> bool:
    end = time.time() + s
    while time.time() < end:
        if not _alive(pid):
            return True
        time.sleep(0.05)
    return False


def _read_pid(path: Path, s: float = 5.0) -> int:
    end = time.time() + s
    while time.time() < end:
        if path.exists() and path.read_text().strip():
            return int(path.read_text())
        time.sleep(0.05)
    raise AssertionError(f"{path} never written")


#: A worker that ignores TERM, as a test worker or a browser busy cleaning up may: only KILL ends it.
def STUBBORN(pidf):
    # Braces: a remote command runs as `cd DIR && <command>`, and a bare `&` would background that
    # whole list, making $! a subshell. exec: $! is the stubborn sleep itself.
    return f"{{ bash -c 'trap \"\" TERM; exec sleep 60' & }}; echo $! > {pidf}; wait"


def test_a_local_run_past_its_limit_is_stopped_with_its_whole_tree(tmp_path, capsys, monkeypatch):
    """The run's grandchild (a test worker that ignores TERM) dies too, not only the shell; exit 124.
    Review 2026-12-05: waiting on the leader alone never sent the KILL."""
    monkeypatch.setattr(hr, "STOP_GRACE_S", 1)
    pidf = tmp_path / "worker.pid"
    t0 = time.time()
    code = hr.run_local([STUBBORN(pidf)], None, limit=3)
    assert code == hr.EXIT_TIMEOUT and time.time() - t0 < 15
    assert "passed its limit of 3 s" in capsys.readouterr().err
    assert _wait_gone(_read_pid(pidf))


def test_a_terminated_runner_stops_its_local_tree(tmp_path, monkeypatch):
    """SIGTERM to the runner (an agent session ending) stops the command tree; exit 130."""
    import signal as sg
    import threading
    monkeypatch.setattr(hr, "STOP_GRACE_S", 1)
    pidf = tmp_path / "worker.pid"
    old = {s: sg.getsignal(s) for s in (sg.SIGTERM, sg.SIGHUP)}
    hr.install_stop_signals()
    try:
        threading.Timer(1.0, lambda: os.kill(os.getpid(), sg.SIGTERM)).start()
        code = hr.run_local([STUBBORN(pidf)], None, limit=30)
    finally:
        for s, h in old.items():
            sg.signal(s, h)
    assert code == hr.EXIT_INTERRUPTED
    assert _wait_gone(_read_pid(pidf))


def _registered_as(monkeypatch, name):
    """The tree under test is the project's registered checkout, so its synced copy is `<name>`."""
    monkeypatch.setattr(hr, "_registered", lambda root, registry=None: name)


def _fake_host(tmp_path):
    """`ssh host CMD` replaced by a new session running CMD — what sshd does — with an absolute root."""
    host = hr.Host(name="mini", ssh="x", root=str(tmp_path / "offload"))

    def popen(argv, **kw):
        return subprocess.Popen(["setsid", "sh", "-c", argv[-1]], **kw)

    def run(argv, **kw):
        if argv[0] == "ssh":
            return subprocess.run(["sh", "-c", argv[-1]], **kw)
        return subprocess.CompletedProcess(argv, 0, "", "")
    return host, popen, run


def test_a_remote_run_past_its_limit_stops_the_remote_tree(tmp_path, monkeypatch, capsys):
    """Measured 2026-12-05: hung browser tests held a host with no end, and killing the runner
    left every remote worker running. The stop goes over a second connection to the recorded group."""
    _registered_as(monkeypatch, "proj")  # the copy is the registered checkout's: offload/proj
    host, popen, run = _fake_host(tmp_path)
    monkeypatch.setattr(hr, "sync", lambda *a, **k: None)
    monkeypatch.setattr(hr, "STOP_GRACE_S", 1)
    pidf = tmp_path / "worker.pid"
    (tmp_path / "offload" / "proj").mkdir(parents=True)
    rules = hr.ProjectRules(True, ["linux"], "", "", [])
    code = hr.run_remote(host, "proj", str(tmp_path), ".", [STUBBORN(pidf)], rules,
                         run=run, popen=popen, limit=3)
    assert code == hr.EXIT_TIMEOUT
    assert "the run on mini passed its limit of 3 s" in capsys.readouterr().err
    assert _wait_gone(_read_pid(pidf))
    assert list((tmp_path / "offload" / hr.RUN_GROUPS).iterdir()) == []  # the record went with it


def test_a_finished_remote_run_leaves_no_record_and_keeps_its_code(tmp_path, monkeypatch):
    _registered_as(monkeypatch, "proj")  # the copy is the registered checkout's: offload/proj
    host, popen, run = _fake_host(tmp_path)
    monkeypatch.setattr(hr, "sync", lambda *a, **k: None)
    (tmp_path / "offload" / "proj").mkdir(parents=True)
    rules = hr.ProjectRules(True, ["linux"], "", "", [])
    assert hr.run_remote(host, "proj", str(tmp_path), ".", ["exit 3"], rules, run=run, popen=popen, limit=30) == 3
    assert list((tmp_path / "offload" / hr.RUN_GROUPS).iterdir()) == []


def test_a_lost_connection_stops_the_remote_run(tmp_path, monkeypatch, capsys):
    """ssh's own exit 255 can mean the command still runs there: the stop is sent anyway."""
    stops = []
    monkeypatch.setattr(hr, "sync", lambda *a, **k: None)
    monkeypatch.setattr(hr, "stop_remote", lambda host, tag, **k: stops.append(tag))

    class P:
        def wait(self, timeout=None):
            return 255
    rules = hr.ProjectRules(True, ["linux"], "", "", [])
    code = hr.run_remote(hr.Host(name="mini", ssh="x"), "proj", str(tmp_path), ".", ["npm test"], rules,
                         run=lambda *a, **k: None, popen=lambda *a, **k: P(), limit=30)
    assert code == 255 and len(stops) == 1 and stops[0].startswith("set-heavy-proj-")
    assert "the connection to mini dropped" in capsys.readouterr().err  # B-397: not read as a failed test


def test_ssh_sends_alive_probes_so_a_quiet_run_is_not_cut():
    """B-397: a test with no output for minutes lost its connection (`Broken pipe`, exit 255)."""
    argv = hr._ssh(hr.Host(name="mini", ssh="x"), "true")
    assert "ServerAliveInterval=15" in argv and "ServerAliveCountMax=8" in argv


def test_a_docker_run_is_named_and_has_an_init_so_a_stop_reaches_it():
    rules = hr.ProjectRules(True, ["linux"], "node:22-alpine", "", [])
    dock = hr.Host(name="d", ssh="x", executor="docker")
    cmd = hr.executor_command(dock, rules, "set-offload/p", ".", "npm test", name="set-heavy-p-1-2")
    assert cmd.startswith("docker run --rm --init --name set-heavy-p-1-2 --user ")


def test_the_run_limit_is_per_project_and_zero_means_none(tmp_path):
    seen = []
    get = lambda key, project=None, default=None: {("heavy_runs.max_run_s", "slow"): "7200"}.get((key, project), default)
    slot = hr.take_slot(tmp_path / "local", 1)
    hr.run_heavy(["npm test"], cwd=str(tmp_path), get=get, base=tmp_path,
                 decide_fn=lambda **k: hr.Decision("local", slot=slot),
                 local=lambda argv, cpus, limit=None: seen.append(limit) or 0)
    assert seen == [3600.0]  # the default, for a project that sets nothing
    assert hr.run_limit(get, "slow") == 7200.0
    assert hr.run_local(["exit 0"], None, limit=0) == 0  # 0 = no limit, not an instant stop


@pytest.mark.parametrize("raw", ["0", "-5", "nan", "inf"])
def test_a_limit_that_is_not_a_positive_number_means_none(raw):
    """A typo (-5) must not stop every run at once; nan must not crash the wait."""
    assert hr.run_limit(cfg(max_run_s=raw)) is None


def test_a_prepare_past_its_limit_is_stopped_and_falls_back(tmp_path, monkeypatch):
    """The prepare runs grouped too: stopped at its limit, reported as a transport failure."""
    _registered_as(monkeypatch, "proj")  # the copy is the registered checkout's: offload/proj
    host, popen, run = _fake_host(tmp_path)
    monkeypatch.setattr(hr, "STOP_GRACE_S", 1)
    monkeypatch.setattr(hr, "PREPARE_LIMIT_S", 3)  # room for the worker to write its pid under load
    pidf = tmp_path / "worker.pid"
    (tmp_path / "offload" / "proj").mkdir(parents=True)
    rules = hr.ProjectRules(True, ["linux"], "", STUBBORN(pidf), [])
    with pytest.raises(hr.TransportError, match="prepare on mini passed 3 s"):
        hr.prepare(host, "proj", str(tmp_path), rules, run=run, popen=popen)
    assert _wait_gone(_read_pid(pidf))


def test_a_stop_that_cannot_reach_the_host_says_so(capsys):
    """ssh's own failure (255) is not a stop: the run may still be going there."""
    host = hr.Host(name="mini", ssh="x")
    ok = hr.stop_remote(host, "set-heavy-p-1-2", run=lambda *a, **k: subprocess.CompletedProcess(a, 255, "", ""),
                        grace=0)
    assert ok is False and "could not stop the run on mini (exit 255)" in capsys.readouterr().err


def test_a_docker_host_with_an_absolute_root_mounts_that_root():
    rules = hr.ProjectRules(True, ["linux"], "node:22-alpine", "", [])
    dock = hr.Host(name="d", ssh="x", executor="docker", root="/srv/offload")
    cmd = hr.executor_command(dock, rules, "/srv/offload/p", ".", "npm test")
    assert '-v "/srv/offload/p:/w"' in cmd


# --------------------------------------------------------------------------- project-built run images

def _project_tree(tmp_path, body="ARG SET_BASE\nFROM ${SET_BASE}\n"):
    root = tmp_path / "tree"
    (root / ".set-run-image").mkdir(parents=True)
    (root / ".set-run-image" / "Dockerfile").write_text(body)
    base = tmp_path / "base.Dockerfile"
    base.write_text("FROM debian:bookworm-slim\n")
    return root, base


def test_a_project_dockerfile_is_found_in_the_tree_or_where_config_says(tmp_path):
    root, _ = _project_tree(tmp_path)
    assert hr.project_rules("p", cfg(), str(root)).dockerfile == ".set-run-image/Dockerfile"
    assert hr.project_rules("p", cfg(), None).dockerfile == ""  # no tree, nothing to build from
    (root / "ci").mkdir()
    (root / "ci" / "run.Dockerfile").write_text("FROM x\n")
    assert hr.project_rules("p", cfg(dockerfile="ci/run.Dockerfile"), str(root)).dockerfile == "ci/run.Dockerfile"
    assert hr.project_rules("p", cfg(dockerfile="ci/missing"), str(root)).dockerfile == ""


def test_a_docker_host_qualifies_with_a_dockerfile_or_an_image_not_neither():
    """AC-5."""
    dock = hr.Host(name="d", ssh="x", executor="docker", platform="linux")
    rules = lambda image="", dockerfile="": hr.ProjectRules(True, ["linux"], image, "", [], dockerfile)  # noqa: E731
    assert hr.host_qualifies(dock, rules(dockerfile=".set-run-image/Dockerfile")) is None
    assert hr.host_qualifies(dock, rules(image="node:22")) is None
    assert "needs the project's own" in hr.host_qualifies(dock, rules())


def test_image_tags_follow_the_content_of_their_definitions(tmp_path):
    """AC-2, AC-3: unchanged → same tags; a changed file in the project's image directory → a new
    project tag and the same base tag; a changed base → both new."""
    root, base = _project_tree(tmp_path)
    rules = hr.ProjectRules(True, ["linux"], "", "", [], ".set-run-image/Dockerfile")
    b1, p1 = hr.image_tags("My_Proj", str(root), rules, base)
    assert (b1, p1) == hr.image_tags("My_Proj", str(root), rules, base)
    assert p1.startswith("set-heavy-my_proj:") and b1.startswith("set-heavy-base:")
    (root / ".set-run-image" / "extra.txt").write_text("a file the build copies")
    b2, p2 = hr.image_tags("My_Proj", str(root), rules, base)
    assert b2 == b1 and p2 != p1
    base.write_text("FROM debian:trixie-slim\n")
    b3, p3 = hr.image_tags("My_Proj", str(root), rules, base)
    assert b3 != b1 and p3 != p2


def _image_host(tmp_path, have):
    """A fake host: `have` is the set of tags its docker holds; builds are recorded and then held."""
    host = hr.Host(name="lx", ssh="x", executor="docker", platform="linux")
    calls = []

    def run(argv, **kw):
        cmd = argv[-1]
        if "docker image inspect" in cmd:
            tag = cmd.split()[-3] if False else cmd.split("-f . ")[1].split()[0].strip("'")
            return subprocess.CompletedProcess(argv, 0 if tag in have else 1, "", "")
        calls.append(("ship" if "cat >" in cmd else "run", cmd))
        return subprocess.CompletedProcess(argv, 0, "", "")
    return host, run, calls


def test_ensure_image_builds_only_what_the_host_lacks(tmp_path, monkeypatch):
    """AC-1, AC-2: a host with neither image builds the base then the project image; once both
    are there, nothing is built."""
    _registered_as(monkeypatch, "proj")  # the copy is the registered checkout's: offload/proj
    root, base = _project_tree(tmp_path)
    rules = hr.ProjectRules(True, ["linux"], "", "", [], ".set-run-image/Dockerfile")
    base_tag, tag = hr.image_tags("proj", str(root), rules, base)
    have = set()
    host, run, calls = _image_host(tmp_path, have)
    built = []

    def fake_grouped(h, t, command, **kw):
        built.append(command)
        have.add(command.split(" -t ")[1].split()[0].strip("'"))
        return 0
    monkeypatch.setattr(hr, "run_grouped", fake_grouped)
    assert hr.ensure_image(host, "proj", str(root), rules, run=run, base_file=base) == tag
    assert len(built) == 2 and base_tag in built[0] and f"SET_BASE={base_tag}" in built[1] and tag in built[1]
    assert '-f "$HOME/set-offload/proj/.set-run-image/Dockerfile" "$HOME/set-offload/proj/.set-run-image"' in built[1]
    assert [c[0] for c in calls] == ["ship"]  # the base definition went over the connection
    built.clear()
    assert hr.ensure_image(host, "proj", str(root), rules, run=run, base_file=base) == tag
    assert built == []


def test_a_changed_project_image_does_not_rebuild_the_base(tmp_path, monkeypatch):
    """AC-3 (the build half)."""
    root, base = _project_tree(tmp_path)
    rules = hr.ProjectRules(True, ["linux"], "", "", [], ".set-run-image/Dockerfile")
    base_tag, old = hr.image_tags("proj", str(root), rules, base)
    (root / ".set-run-image" / "Dockerfile").write_text("ARG SET_BASE\nFROM ${SET_BASE}\nRUN true\n")
    have = {base_tag, old}
    host, run, _ = _image_host(tmp_path, have)
    built = []
    monkeypatch.setattr(hr, "run_grouped", lambda h, t, command, **kw: built.append(command) or 0)
    new = hr.ensure_image(host, "proj", str(root), rules, run=run, base_file=base)
    assert new != old and len(built) == 1 and f"SET_BASE={base_tag}" in built[0]


def test_a_failed_build_is_a_transport_failure(tmp_path, monkeypatch):
    """AC-4: never a pass — run_heavy turns a TransportError into the local decision."""
    root, base = _project_tree(tmp_path)
    rules = hr.ProjectRules(True, ["linux"], "", "", [], ".set-run-image/Dockerfile")
    host, run, _ = _image_host(tmp_path, set())
    monkeypatch.setattr(hr, "run_grouped", lambda *a, **k: 1)
    with pytest.raises(hr.TransportError, match="building the base image .* failed \\(exit 1\\)"):
        hr.ensure_image(host, "proj", str(root), rules, run=run, base_file=base)


def test_without_a_dockerfile_the_configured_image_is_used(tmp_path):
    rules = hr.ProjectRules(True, ["linux"], "node:22", "", [], "")
    host = hr.Host(name="lx", ssh="x", executor="docker", platform="linux")
    assert hr.ensure_image(host, "proj", str(tmp_path), rules, run=lambda *a, **k: 1 / 0) == "node:22"


def test_a_docker_run_uses_the_resolved_image_and_a_writable_home():
    rules = hr.ProjectRules(True, ["linux"], "node:22", "", [], ".set-run-image/Dockerfile")
    dock = hr.Host(name="d", ssh="x", executor="docker")
    cmd = hr.executor_command(dock, rules, "set-offload/p", ".", "npm test", image="set-heavy-p:abc")
    assert "-e HOME=/tmp " in cmd and cmd.endswith("set-heavy-p:abc sh -c 'npm test'")
    assert "-v /etc/passwd:/etc/passwd:ro -v /etc/group:/etc/group:ro " in cmd  # the uid resolves to a name


def test_a_new_image_runs_the_prepare_again(tmp_path, monkeypatch):
    """AC-3 (the prepare half): the image tag is part of the prepare key."""
    marks = {}

    def run(argv, **kw):
        cmd = argv[-1]
        if cmd.startswith("cat "):
            return subprocess.CompletedProcess(argv, 0 if "m" in marks else 1, marks.get("m", ""), "")
        if "printf %s" in cmd:
            marks["m"] = cmd.split("printf %s ")[1].split(" >")[0].strip("'")
        return subprocess.CompletedProcess(argv, 0, "", "")
    ran = []
    monkeypatch.setattr(hr, "run_grouped", lambda *a, **k: ran.append(1) or 0)
    rules = hr.ProjectRules(True, ["linux"], "", "uv sync", [], ".set-run-image/Dockerfile")
    host = hr.Host(name="lx", ssh="x", executor="docker")
    assert hr.prepare(host, "proj", str(tmp_path), rules, run=run, image="set-heavy-proj:aaa") is True
    assert hr.prepare(host, "proj", str(tmp_path), rules, run=run, image="set-heavy-proj:aaa") is False
    assert hr.prepare(host, "proj", str(tmp_path), rules, run=run, image="set-heavy-proj:bbb") is True
    assert len(ran) == 2


def _hook_host(before="", after=""):
    return hr.Host(name="lx", ssh="x", executor="native", platform="linux", slots=1, before=before, after=after)


def test_before_and_after_wrap_the_run_and_after_runs_whatever_happened(tmp_path, monkeypatch):
    seen = []
    run = lambda argv, **kw: seen.append(argv[-1]) or subprocess.CompletedProcess(argv, 0, "", "")  # noqa: E731
    monkeypatch.setattr(hr, "_run_remote_inner", lambda *a, **k: seen.append("RUN") or 3)
    rules = hr.ProjectRules(True, ["linux"], "", "", [])
    host = _hook_host("vm-yield", "vm-restore")
    assert hr.run_remote(host, "p", str(tmp_path), ".", ["npm test"], rules, run=run) == 3
    assert [x if x == "RUN" else ("before" if "vm-yield" in x else "after") for x in seen] == ["before", "RUN", "after"]
    assert "1>&2" in seen[0]  # hook output never mixes into the command's stdout

    seen.clear()

    def boom(*a, **k):
        raise hr.TransportError("rsync to lx failed (exit 12)")
    monkeypatch.setattr(hr, "_run_remote_inner", boom)
    with pytest.raises(hr.TransportError):
        hr.run_remote(host, "p", str(tmp_path), ".", ["npm test"], rules, run=run)
    assert any("vm-restore" in x for x in seen)


def test_a_refusing_before_hook_sends_the_run_back_and_still_restores(tmp_path, monkeypatch, capsys):
    """A booked box: `before` exits 1 — the run never starts there, falls back, and `after` (idempotent) runs."""
    seen = []

    def run(argv, **kw):
        seen.append(argv[-1])
        return subprocess.CompletedProcess(argv, 1 if "vm-yield" in argv[-1] else 0, "", "")
    monkeypatch.setattr(hr, "_run_remote_inner", lambda *a, **k: seen.append("RUN") or 0)
    rules = hr.ProjectRules(True, ["linux"], "", "", [])
    with pytest.raises(hr.TransportError, match="before hook on lx did not succeed"):
        hr.run_remote(_hook_host("vm-yield", "vm-restore"), "p", str(tmp_path), ".", ["npm test"], rules, run=run)
    assert "RUN" not in seen and any("vm-restore" in x for x in seen)


def test_host_hooks_are_read_from_the_host_entry():
    [h] = hr.hosts(cfg(hosts=[{**HOST, "before": " ~/hooks/yield ", "after": "~/hooks/restore"}]))
    assert (h.before, h.after) == ("~/hooks/yield", "~/hooks/restore")


def test_a_refusing_host_hands_the_run_to_the_next_host(tmp_path, capsys):
    """AC-6, owner 2026-12-05: a booked box → the VPS. The real decision runs twice: the second
    time without the host that refused."""
    get = cfg(offload=True, hosts=[{**HOST, "name": "box", "platform": "linux"},
                                   {**HOST, "name": "vps", "platform": "linux"}])
    went = []

    def remote(host, *a, **k):
        went.append(host.name)
        if host.name == "box":
            raise hr.TransportError("the before hook on box did not succeed (1)")
        return 0

    def decide(**kw):
        return hr.decide(machine=busy, probe=lambda h: 0.1, **kw)
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)  # a real tree: only a git tree may leave

    def no_waiting(_):
        raise AssertionError("the run waited instead of going to the next host")
    code = hr.run_heavy(["npm test"], cwd=str(tmp_path), get=get, base=tmp_path, decide_fn=decide, remote=remote,
                        local=lambda *a, **k: 99, sleep=no_waiting)
    assert code == 0 and went == ["box", "vps"]
    assert "offload to box failed" in capsys.readouterr().err
    assert hr.held_slots(tmp_path / "hosts" / "box", 1) == 0 and hr.held_slots(tmp_path / "hosts" / "vps", 1) == 0


def test_hooks_run_here_with_the_host_named_in_their_environment(tmp_path):
    """The booking that decides lives on the controller, so the hook runs here and gets the host."""
    out = tmp_path / "env.txt"
    host = hr.Host(name="box", ssh="box-ssh", before=f'echo "$SET_HEAVY_HOST $SET_HEAVY_SSH" > {out}; echo noise')
    hr.host_hook(host, "before")
    assert out.read_text().strip() == "box box-ssh"


# --------------------------------------------------------------------------- worktrees outside the checkout

def _repo_with_outside_worktree(tmp_path):
    main = tmp_path / "code" / "proj"
    main.mkdir(parents=True)
    g = lambda *a: subprocess.run(["git", "-C", str(main), *a], check=True, capture_output=True)
    g("init", "-q")
    g("-c", "user.name=t", "-c", "user.email=t@t.invalid", "commit", "-q", "--allow-empty", "-m", "seed")
    wt = tmp_path / "cache" / "proj" / "wt-feature"
    wt.parent.mkdir(parents=True)
    g("worktree", "add", "-q", "-b", "feature", str(wt))
    registry = tmp_path / "projects.json"
    registry.write_text(json.dumps({"projects": {"the-project": {"path": str(main)}}}))
    return main, wt, registry


def test_a_worktree_outside_the_checkout_runs_as_its_project(tmp_path):
    # Measured 2026-12-05: such a worktree ran as "wt-…", so the project's opt-in never applied
    # and every run stayed on the saturated machine while a free host waited.
    main, wt, registry = _repo_with_outside_worktree(tmp_path)
    assert hr.project_name(str(main), registry) == "the-project"
    assert hr.project_name(str(wt), registry) == "the-project"


def test_each_tree_of_a_project_gets_its_own_synced_copy(tmp_path):
    main, wt, registry = _repo_with_outside_worktree(tmp_path)
    assert hr.tree_name("the-project", str(main), registry) == "the-project"
    assert re.fullmatch(r"the-project--wt-feature-[0-9a-f]{6}", hr.tree_name("the-project", str(wt), registry))


def test_an_unregistered_tree_keeps_its_directory_name(tmp_path):
    main, wt, _ = _repo_with_outside_worktree(tmp_path)
    empty = tmp_path / "empty.json"
    empty.write_text(json.dumps({"projects": {}}))
    assert hr.project_name(str(wt), empty) == "wt-feature"
    assert re.fullmatch(r"wt-feature-[0-9a-f]{6}", hr.tree_name("wt-feature", str(wt), empty))


def test_two_unregistered_trees_with_one_name_never_share_a_synced_copy(tmp_path):
    """Measured 2026-12-05: two review clones, both `repo`, synced into one copy on a host."""
    empty = tmp_path / "empty.json"
    empty.write_text(json.dumps({"projects": {}}))
    a, b = tmp_path / "r1" / "repo", tmp_path / "r2" / "repo"
    a.mkdir(parents=True); b.mkdir(parents=True)
    assert hr.tree_name("repo", str(a), empty) != hr.tree_name("repo", str(b), empty)
    assert hr.tree_name("repo", str(a), empty) == hr.tree_name("repo", str(a), empty)  # stable


def test_a_clone_of_a_registered_project_runs_as_that_project(tmp_path):
    """Measured 2026-12-05: a consumer's clone in a cache directory ran as `<dir>-clone`, locally."""
    main = tmp_path / "code" / "proj"
    clone = tmp_path / "cache" / "proj-clone"
    other = tmp_path / "cache" / "other"
    for d, url in ((main, "git@github.com:Org/Proj.git"), (clone, "https://github.com/org/proj"),
                   (other, "git@github.com:org/another.git")):
        d.mkdir(parents=True)
        subprocess.run(["git", "init", "-q", str(d)], check=True)
        subprocess.run(["git", "-C", str(d), "remote", "add", "origin", url], check=True)
    registry = tmp_path / "projects.json"
    registry.write_text(json.dumps({"projects": {"the-project": {"path": str(main)}}}))
    assert hr.project_name(str(clone), registry) == "the-project"
    assert hr.project_name(str(other), registry) == "other"
    assert hr.tree_name("the-project", str(clone), registry).startswith("the-project--proj-clone-")


def test_each_synced_copy_of_a_project_is_prepared_on_its_own(tmp_path, monkeypatch):
    """Measured 2026-12-05: worktree copies had no node_modules — the main copy's mark matched."""
    marks = {}

    def run(argv, **kw):
        cmd = argv[-1]
        if cmd.startswith("cat "):
            path = cmd.split()[1].strip("'")
            return subprocess.CompletedProcess(argv, 0 if path in marks else 1, marks.get(path, ""), "")
        if "printf %s" in cmd:
            key = cmd.split("printf %s ")[1].split(" >")[0].strip("'")
            marks[cmd.split("> ")[-1].strip("'")] = key
        return subprocess.CompletedProcess(argv, 0, "", "")
    ran = []
    monkeypatch.setattr(hr, "run_grouped", lambda *a, **k: ran.append(1) or 0)
    main, wt, registry = _repo_with_outside_worktree(tmp_path)
    rules = hr.ProjectRules(True, ["linux"], "", "npm ci", [], ".set-run-image/Dockerfile")
    host = hr.Host(name="lx", ssh="x")
    assert hr.prepare(host, "the-project", str(main), rules, run=run) is True
    assert hr.prepare(host, "the-project", str(main), rules, run=run) is False
    assert hr.prepare(host, "the-project", str(wt), rules, run=run) is True
    assert len(ran) == 2


def test_a_prepare_that_dies_halfway_leaves_no_mark_that_skips_the_next_one(tmp_path, monkeypatch):
    """`npm ci` empties node_modules first; the old mark let a run with the old lockfile use the rest."""
    _registered_as(monkeypatch, "proj")
    host, popen, run = _fake_host(tmp_path)
    codes = iter([0, 1, 0])
    monkeypatch.setattr(hr, "run_grouped", lambda *a, **k: next(codes))

    def prep(command):
        rules = hr.ProjectRules(True, ["linux"], "", command, [])
        return hr.prepare(host, "proj", str(tmp_path), rules, run=run, popen=popen)

    assert prep("old") is True
    with pytest.raises(hr.TransportError):
        prep("new")
    assert prep("old") is True


# --------------------------------------------------------------------------- prefer remote (change heavy-run-prefer-remote)

def test_a_machine_that_prefers_remote_sends_an_idle_run_to_a_free_host(tmp_path):
    """AC-1."""
    d = decide(tmp_path, cfg(prefer="remote", hosts=[HOST], offload="true", platforms="darwin"))
    assert d.where == "host" and d.host.name == "mini" and d.why == hr.PREFER_WHY
    d.slot.release()


def test_with_every_host_unreachable_the_run_stays_here(tmp_path):
    """AC-2, narrowed 2026-12-06: a host that cannot ever take the run sends it to a local slot."""
    d = decide(tmp_path, cfg(prefer="remote", hosts=[HOST], offload="true", platforms="darwin"),
               probe=lambda h: None)
    assert d.where == "local" and "unreachable" in d.why
    d.slot.release()


def test_a_full_host_makes_the_run_wait_instead_of_going_home(tmp_path):
    """Measured 2026-12-06: under prefer remote a full host sent runs to a local slot."""
    held = hr.take_slot(tmp_path / "hosts" / "mini", 1)
    d = decide(tmp_path, cfg(prefer="remote", hosts=[HOST], offload="true", platforms="darwin"))
    assert d.where == "wait" and "mini" in d.why and "slots are held" in d.why
    assert hr.held_slots(tmp_path / "local", 2) == 0
    held.release()
    d = decide(tmp_path, cfg(prefer="remote", hosts=[HOST], offload="true", platforms="darwin"))
    assert d.where == "host"
    d.slot.release()


def test_a_full_host_next_to_an_unreachable_one_still_waits(tmp_path):
    other = {**HOST, "name": "other"}
    held = hr.take_slot(tmp_path / "hosts" / "mini", 1)
    d = decide(tmp_path, cfg(prefer="remote", hosts=[HOST, other], offload="true", platforms="darwin"),
               probe=lambda h: None if h.name == "other" else 0.1)
    assert d.where == "wait" and "mini" in d.why
    held.release()


def test_the_wait_loop_takes_the_host_when_its_slot_frees(tmp_path):
    _git_tree(tmp_path)
    held = hr.take_slot(tmp_path / "hosts" / "mini", 1)
    get = cfg(prefer="remote", hosts=[HOST], offload="true", platforms="darwin")
    ran = []

    def sleep(_):
        held.release()
    code = hr.run_heavy(["x"], cwd=str(tmp_path), get=get, base=tmp_path, sleep=sleep,
                        decide_fn=lambda **k: hr.decide(machine=roomy, probe=lambda h: 0.1, **k),
                        local=lambda *a, **k: ran.append("local") or 0,
                        remote=lambda host, *a, **k: ran.append(host.name) or 0)
    assert code == 0 and ran == ["mini"]


def test_a_project_that_may_not_leave_is_decided_as_before(tmp_path):
    """AC-3: no opt-in → here when there is room, otherwise it waits (never stuck on a host)."""
    d = decide(tmp_path, cfg(prefer="remote", hosts=[HOST], platforms="darwin"))
    assert d.where == "local"
    d.slot.release()
    d = decide(tmp_path, cfg(prefer="remote", hosts=[HOST], platforms="darwin"), machine=busy)
    assert d.where == "wait" and "not opted in" in d.why


def test_the_default_still_runs_here_while_there_is_room(tmp_path):
    """AC-4."""
    d = decide(tmp_path, cfg(hosts=[HOST], offload="true", platforms="darwin"))
    assert d.where == "local"
    d.slot.release()


def test_a_local_only_run_ignores_the_preference(tmp_path):
    d = decide(tmp_path, cfg(prefer="remote", hosts=[HOST], offload="true", platforms="darwin"), local_only=True)
    assert d.where == "local"
    d.slot.release()


def test_the_gate_steers_every_direct_heavy_command_while_the_machine_prefers_a_host():
    """AC-5: on an idle machine too."""
    get = cfg(prefer="remote")
    assert hr.saturated(get, machine=roomy, base=None) == hr.PREFER_WHY
    refusal = hr.gate("npm test", get=get, sat=lambda: hr.saturated(get, machine=roomy))
    assert refusal and "set-run-heavy -- 'npm test'" in refusal and "do not add --local" in refusal
    # The reason is the preference, never a claim the idle machine is saturated.
    assert refusal.startswith("This machine sends heavy runs to a host first.") and "saturated" not in refusal
    assert "This machine is saturated (load high)" in hr.gate("npm test", get=cfg(), sat=lambda: "load high")
    assert hr.gate("npm test", get=cfg(), sat=lambda: None) is None


def test_the_runner_notice_names_the_rule_that_sent_the_run_out(tmp_path, capsys):
    """AC-1's notice half (task 1.2): the preference, or the busy machine — never mixed up."""
    host = hr.Host(name="mini", ssh="x")
    slot = hr.take_slot(tmp_path / "hosts" / "mini", 1)
    _run(tmp_path, [hr.Decision("host", why=hr.PREFER_WHY, slot=slot, host=host)])
    err = capsys.readouterr().err
    assert f"set-run-heavy: {hr.PREFER_WHY}; running on mini" in err and "busy" not in err
    slot = hr.take_slot(tmp_path / "hosts" / "mini", 1)
    _run(tmp_path, [hr.Decision("host", why="load 1.5/core", slot=slot, host=host)])
    assert "set-run-heavy: this machine is busy (load 1.5/core); running on mini" in capsys.readouterr().err


# --------------------------------------------------------------------------- direct heavy runs (B-318)

def _table(*rows):
    return lambda: "\n".join(f"{pid} {ppid} {args}" for pid, ppid, args in rows)


#: 1 init, 2057 the user manager, 100 the asking process's shell, 101 the asking process.
_BASE = [(1, 0, "/sbin/init"), (2057, 1, "/lib/systemd/systemd --user"),
         (100, 2057, "/bin/bash -c set-hook-heavy-run"), (101, 100, "python3 /x/bin/set-hook-heavy-run")]


def count(*rows, ps=None, argv=lambda pid: None, cpu_age=lambda pid: None):
    return _REAL_DIRECT_RUNS(get=cfg(), ps=ps or _table(*_BASE, *rows), self_pid=101, argv=argv,
                             cpu_age=cpu_age)


def test_a_direct_run_counts_once_per_tree():
    """A test runner and its workers are one run; two agents' runs are two."""
    assert count((200, 2057, "npm test"), (201, 200, "sh -c vitest run"), (202, 201, "node /x/vitest.mjs run"),
                 (300, 2057, "node --test src"), (301, 300, "node --test-reporter=tap src/a.test.mjs")) == 2


def test_a_run_through_the_runner_is_not_counted():
    """AC-7: it holds a slot already; neither the runner nor its children count."""
    assert count((200, 2057, "python3 /home/u/.local/bin/set-run-heavy -- npm test"),
                 (201, 200, "npm test"), (202, 201, "node --test")) == 0


def test_the_asking_process_and_a_shell_are_not_runs():
    """A shell is judged by the program it starts; the asker's own ancestry never blocks it.
    Measured 2026-12-05: every process shares init and the user manager with the asker, so an
    'any ancestor is mine' rule counted nothing at all."""
    assert count((210, 2057, "/bin/bash -c cat <<'EOF' ran pytest yesterday EOF")) == 0
    rows = [(1, 0, "/sbin/init"), (400, 1, "npm test"), (401, 400, "python3 /x/bin/set-run-heavy -- pytest")]
    assert _REAL_DIRECT_RUNS(get=cfg(), ps=_table(*rows), self_pid=401, argv=lambda p: None,
                             cpu_age=lambda p: None) == 0
    assert count((240, 2057, "npm test")) == 1  # a sibling under the shared user manager DOES count


def test_inert_commands_that_name_a_runner_are_not_runs():
    assert count((220, 2057, "grep -rn pytest tests"), (221, 2057, "git commit -m fix the npm test flake"),
                 (222, 2057, "less pytest.log")) == 0


def test_the_exact_argv_decides_over_the_ps_line():
    """`ps` prints a newline inside an argument as a space; /proc keeps it, so a heredoc body is data."""
    line = "python3 - <<EOF print('pytest') EOF"
    exact = {230: "python3 - <<EOF\nprint('pytest')\nEOF"}
    assert count((230, 2057, line), argv=lambda pid: exact.get(pid)) == 0
    assert count((231, 2057, "python3 -m pytest tests"), argv=lambda pid: None) == 1


def test_an_unreadable_process_table_is_unknown_not_zero():
    """AC-8, changed deliberately for B-339: a failed `ps` used to count 0 (a blind machine read as
    idle); it is now None, which every caller treats as "no local room". Garbage text that parses to
    no rows is a READABLE empty table and still counts 0."""
    assert count(ps=lambda: None) is None

    def boom():
        raise RuntimeError("ps broke")
    assert count(ps=boom) is None
    assert count(ps=lambda: "garbage line\nnot numbers here at all") == 0
    good = _table(*_BASE, (250, 2057, "npm test"))()
    assert count(ps=lambda: "x y garbage line\n" + good) == 1  # a bad line costs only itself


# ------------------------------------------------------- idle direct runs are not counted (B-333)
# `stat` hands the reader (cpu seconds over the tree root's lifetime, age in seconds); None or a
# raise means /proc could not be read, which must count the tree (fail toward busy).

def test_an_idle_old_tree_is_not_counted():
    """A recognised tree older than 5 minutes under 1 % lifetime CPU holds no slot."""
    assert count((260, 2057, "npm test"), cpu_age=lambda pid: (0.9, 600.0)) == 0  # 0.15 % CPU


def test_a_busy_old_tree_is_counted():
    assert count((261, 2057, "npm test"), cpu_age=lambda pid: (60.0, 600.0)) == 1  # 10 % CPU


def test_a_young_idle_tree_is_counted():
    """Under 5 minutes a tree is always counted — it may still be starting."""
    assert count((262, 2057, "npm test"), cpu_age=lambda pid: (0.0, 299.0)) == 1


def test_an_unreadable_cpu_or_age_counts_the_tree():
    def boom(pid):
        raise OSError("no such process")
    assert count((263, 2057, "npm test"), cpu_age=lambda pid: None) == 1
    assert count((264, 2057, "npm test"), cpu_age=boom) == 1


def test_a_mix_of_idle_and_busy_trees():
    """Tree 270 is busy only through its CHILD (root 0.5 s); 280 and 290-old are idle; 295 is young."""
    table = {270: (0.5, 600.0), 271: (30.0, 600.0), 280: (0.5, 900.0), 290: (0.0, 120.0)}
    asked = []

    def reader(pid):
        asked.append(pid)
        return table[pid]
    assert count((270, 2057, "npm test"), (271, 270, "node --test src"),      # busy via its child
                 (280, 2057, "node --test src"),                              # idle old tree
                 (290, 2057, "python3 -m pytest tests"),                      # young tree
                 cpu_age=reader) == 2
    assert 271 in asked  # the child's value was consulted


def test_an_idle_wrapper_root_with_a_busy_child_is_counted():
    """B-333 review: `npm test` -> sh -> runner. The root burns ~0 CPU; the tree burns 400 %."""
    table = {300: (0.5, 600.0), 301: (0.1, 600.0), 302: (2400.0, 590.0)}
    assert count((300, 2057, "npm test"), (301, 300, "sh -c vitest run"),
                 (302, 301, "node /x/vitest.mjs run"), cpu_age=lambda pid: table[pid]) == 1


def test_a_root_and_every_child_idle_and_old_is_not_counted():
    table = {310: (0.5, 600.0), 311: (0.1, 600.0), 312: (0.2, 590.0)}
    assert count((310, 2057, "npm test"), (311, 310, "sh -c vitest run"),
                 (312, 311, "node /x/vitest.mjs run"), cpu_age=lambda pid: table[pid]) == 0


def test_one_unreadable_descendant_counts_the_tree():
    table = {320: (0.5, 600.0), 321: None, 322: (0.1, 590.0)}
    assert count((320, 2057, "npm test"), (321, 320, "sh -c vitest run"),
                 (322, 321, "node /x/vitest.mjs run"), cpu_age=lambda pid: table[pid]) == 1

    def boom(pid):
        if pid == 331:
            raise OSError("gone")
        return (0.0, 600.0)
    assert count((330, 2057, "npm test"), (331, 330, "sh -c x"), cpu_age=boom) == 1


def test_age_exactly_at_the_threshold_is_old_enough_to_judge():
    age = hr.DIRECT_RUN_MIN_AGE_S
    assert count((340, 2057, "npm test"), cpu_age=lambda pid: (0.0, age)) == 0
    assert count((341, 2057, "npm test"), cpu_age=lambda pid: (0.0, age - 0.01)) == 1


def test_cpu_fraction_exactly_at_the_threshold_is_busy_and_counted():
    age = 1000.0
    at = hr.DIRECT_RUN_IDLE_CPU_FRACTION * age
    assert count((350, 2057, "npm test"), cpu_age=lambda pid: (at, age)) == 1
    assert count((351, 2057, "npm test"), cpu_age=lambda pid: (at - 0.01, age)) == 0


def _lines(*rows, cpu_age=lambda pid: None):
    return hr.direct_run_lines(get=cfg(), ps=_table(*_BASE, *rows), self_pid=101, argv=lambda pid: None,
                               cpu_age=cpu_age)


def test_status_names_each_counted_run_and_each_skipped_idle_tree_without_the_command_line():
    table = {400: (60.0, 600.0), 410: (0.1, 900.0)}
    secret = "--grep=customer-private-name"
    lines = _lines((400, 2057, f"npm test {secret} /srv/private/path"), (410, 2057, "node --test src"),
                   cpu_age=lambda pid: table[pid])
    assert len(lines) == 2
    assert lines[0].startswith("pid 400 npm, 10 min old: counted")
    assert lines[1].startswith("pid 410 node, 15 min old: skipped, idle since it started")
    joined = " ".join(lines)
    assert "customer-private-name" not in joined and "/srv/private" not in joined and "test" not in lines[0].split(":")[0]


def test_status_lines_agree_with_the_count_and_fail_toward_counted():
    rows = [(420, 2057, "npm test"), (430, 2057, "node --test src")]
    table = {420: (0.0, 600.0), 430: (0.0, 100.0)}
    lines = _lines(*rows, cpu_age=lambda pid: table[pid])
    assert sum(l.endswith("counted") and "skipped" not in l for l in lines) == count(*rows, cpu_age=lambda pid: table[pid]) == 1
    unreadable = _lines((440, 2057, "npm test"))
    assert unreadable == ["pid 440 npm, age unreadable: counted"]


def test_status_lines_of_an_unreadable_process_table_are_empty():
    assert hr.direct_run_lines(get=cfg(), ps=lambda: None) == []

    def boom():
        raise RuntimeError("ps broke")
    assert hr.direct_run_lines(get=cfg(), ps=boom) == []


def test_the_status_report_takes_one_snapshot_for_the_count_and_the_lines():
    calls = []

    def ps():
        calls.append(1)
        return _table(*_BASE, (450, 2057, "npm test"))()
    n, lines = hr.direct_run_report(get=cfg(), ps=ps, self_pid=101, argv=lambda p: None, cpu_age=lambda p: None)
    assert (n, len(lines), len(calls)) == (1, 1, 1)


def test_the_status_report_says_unreadable_instead_of_a_bare_zero():
    assert hr.direct_run_report(get=cfg(), ps=lambda: None) == (None, [])

    def boom():
        raise RuntimeError("ps broke")
    assert hr.direct_run_report(get=cfg(), ps=boom) == (None, [])
    # the decision's count says unknown too (B-339), never 0
    assert _REAL_DIRECT_RUNS(get=cfg(), ps=lambda: None) is None


def test_the_printed_command_word_is_a_plain_short_word_or_a_question_mark():
    assert hr._safe_word("/usr/bin/python3.12") == "python3.12"
    assert hr._safe_word("npm") == "npm"
    assert hr._safe_word("/opt/my") == "my"          # the fragment a spaced path leaves is only its basename
    assert hr._safe_word("tools/bin") == "bin"
    assert hr._safe_word("node:") == "?"            # a rewritten title
    assert hr._safe_word("x" * 40) == "?"
    assert hr._safe_word("") == "?"
    lines = _lines((460, 2057, "node: something private --test"), cpu_age=lambda pid: (60.0, 600.0))
    assert len(lines) == 1 and lines[0].startswith("pid 460 ?,") and "private" not in lines[0]
    lines = _lines((461, 2057, "/opt/my tools/bin/pytest -x"), cpu_age=lambda pid: (60.0, 600.0))
    assert all("tools" not in l and "private" not in l for l in lines)


# ---- the /proc/<pid>/stat parser (pure) ----

def _stat(comm="npm", utime=10, stime=5, starttime=777):
    # pid (comm) state ppid pgrp session tty tpgid flags minflt cminflt majflt cmajflt utime stime
    # cutime cstime priority nice threads itrealvalue starttime vsize rss ...
    return (f"123 ({comm}) S 1 123 123 0 -1 4194304 100 0 0 0 {utime} {stime} 0 0 20 0 1 0 "
            f"{starttime} 1000 50 18446744073709551615")


def test_parse_stat_normal_line():
    assert hr._parse_stat(_stat()) == (10, 5, 777)


def test_parse_stat_comm_with_spaces_and_parens():
    assert hr._parse_stat(_stat(comm="a b) (c")) == (10, 5, 777)


def test_parse_stat_malformed_is_none():
    assert hr._parse_stat("123 (npm) S 1 123 123 0") is None          # truncated
    assert hr._parse_stat(_stat(utime="x")) is None                    # non-numeric
    assert hr._parse_stat(_stat(starttime="y")) is None
    assert hr._parse_stat("no parens at all") is None
    assert hr._parse_stat("") is None


def test_proc_cpu_age_unreadable_pid_is_none():
    assert hr._proc_cpu_age(2 ** 22 + 12345) is None


def test_a_held_slot_plus_a_direct_run_stop_the_runner_taking_a_slot(tmp_path):
    held = hr.take_slot(tmp_path / "local", 2)
    try:
        d = hr.decide(project="proj", local_only=True, get=cfg(), machine=roomy, base=tmp_path,
                      direct_count=lambda: 1)
        assert d.where == "wait" and "1 held by the runner, 1 by direct heavy runs" in d.why
    finally:
        held.release()


def test_direct_runs_take_the_local_slots(tmp_path):
    """AC-5: load 0.2, nothing held, two direct runs, two slots → no local start, and the gate refuses."""
    low = lambda: hr.Machine(load_per_core=0.2, mem_available_pct=40.0, cpus=32)  # noqa: E731
    d = hr.decide(project="proj", local_only=True, get=cfg(), machine=low, base=tmp_path, direct_count=lambda: 2)
    assert d.where == "wait" and "2 by direct heavy runs" in d.why
    why = hr.saturated(cfg(), machine=low, base=tmp_path, direct_count=lambda: 2)
    assert why and "2 by direct heavy runs" in why
    assert hr.gate("npm test", get=cfg(), sat=lambda: why)


def test_one_direct_run_leaves_room_for_a_targeted_test(tmp_path):
    """AC-6."""
    low = lambda: hr.Machine(load_per_core=0.2, mem_available_pct=40.0, cpus=32)  # noqa: E731
    assert hr.saturated(cfg(), machine=low, base=tmp_path, direct_count=lambda: 1) is None
    d = hr.decide(project="proj", local_only=True, get=cfg(), machine=low, base=tmp_path, direct_count=lambda: 1)
    assert d.where == "local"
    d.slot.release()


def test_a_held_slot_and_a_direct_run_fill_two_slots(tmp_path):
    held = hr.take_slot(tmp_path / "local", 2)
    try:
        why = hr.saturated(cfg(), machine=roomy, base=tmp_path, direct_count=lambda: 1)
        assert why and "1 held by the runner, 1 by direct heavy runs" in why
    finally:
        held.release()


# --------------------------------------------------------------------------- B-324

def _git(*a, cwd):
    subprocess.run(["git", *a], cwd=cwd, check=True, capture_output=True,
                   env={**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                        "GIT_COMMITTER_EMAIL": "t@t"})


def _sync_calls(root):
    calls = []

    def run(cmd, **k):
        if cmd[0] == "git":
            return subprocess.run(cmd, **k)
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
    hr.sync(hr.Host(name="h", ssh="h"), "proj", str(root), run=run)
    return calls


def test_a_worktree_is_synced_as_a_plain_checkout_b324(tmp_path):
    """Measured 2026-12-05: a worktree's copy held `.git` → `<checkout>/.git/worktrees/<name>`, a
    path only the controller has, and every git call on the host failed."""
    main = tmp_path / "main"
    main.mkdir()
    _git("init", "-q", "-b", "main", cwd=main)
    (main / "a.txt").write_text("a")
    _git("add", "a.txt", cwd=main)
    _git("commit", "-q", "-m", "a", cwd=main)
    wt = tmp_path / "wt"
    _git("worktree", "add", "-q", "-b", "feature", str(wt), cwd=main)
    calls = _sync_calls(wt)
    rsyncs = [c for c in calls if c[0] == "rsync"]
    assert any("rm -f" in " ".join(c) and "/.git" in " ".join(c) for c in calls if c[0] != "rsync")
    assert "--exclude=/.git" in rsyncs[0]
    assert rsyncs[1][-2] == str(main / ".git") + "/" and "--exclude=/worktrees/" in rsyncs[1]
    assert rsyncs[1][-1].endswith("/.git/")
    own = main / ".git" / "worktrees" / "wt"
    assert str(own / "HEAD") in rsyncs[2] and str(own / "index") in rsyncs[2]


def test_a_main_checkout_still_syncs_its_git_directory_whole_b324(tmp_path):
    _git("init", "-q", "-b", "main", cwd=tmp_path)
    calls = _sync_calls(tmp_path)
    rsyncs = [c for c in calls if c[0] == "rsync"]
    assert len(rsyncs) == 1 and "--exclude=/.git" not in rsyncs[0]
    assert not any("rm -f" in " ".join(c) for c in calls)


def test_a_local_slot_says_why_the_run_did_not_leave(tmp_path):
    """Measured 2026-12-05: an opted-in project ran most runs here under prefer remote, and the
    ledger could not tell why. Each local decision now carries its reason."""
    d = decide(tmp_path, cfg(prefer="remote", hosts=[HOST], offload="true", platforms="darwin"),
               probe=lambda h: None)
    assert d.where == "local" and "mini: unreachable" in d.why
    d.slot.release()
    d = decide(tmp_path, cfg(prefer="remote", hosts=[HOST], platforms="darwin"))
    assert d.where == "local" and "not opted in" in d.why
    d.slot.release()
    d = decide(tmp_path, cfg(prefer="remote", hosts=[HOST], offload="true", platforms="darwin"), local_only=True)
    assert d.where == "local" and d.why == "local only (--local)"
    d.slot.release()


# --------------------------------------------------------------------------- the ledger keeps the reason (2026-12-06)

def test_record_writes_why_into_the_ledger_file(tmp_path):
    """The earlier why-test only looked at decide(); record() dropped `why` before the file."""
    hr.record({"at": 1.0, "project": "p", "where": "local", "why": "not opted in", "exit": 0, "junk": 1}, tmp_path)
    [entry] = [json.loads(l) for l in (tmp_path / "ledger.jsonl").read_text().splitlines()]
    assert entry["why"] == "not opted in" and "junk" not in entry


def test_a_local_run_reaches_the_ledger_with_its_why(tmp_path):
    seq = iter([hr.Decision("local", why="no host qualifies", slot=hr.take_slot(tmp_path / "local", 2))])
    hr.run_heavy(["x"], cwd=str(tmp_path), get=cfg(), base=tmp_path, decide_fn=lambda **k: next(seq),
                 local=lambda *a, **k: 0)
    [entry] = [json.loads(l) for l in (tmp_path / "ledger.jsonl").read_text().splitlines()]
    assert entry["why"] == "no host qualifies"


# --------------------------------------------------------------------------- --local needs a reason under prefer remote

def _local_run(tmp_path, get, argv=("x",), **kw):
    ran = []
    code = hr.run_heavy(list(argv), cwd=str(tmp_path), get=get, base=tmp_path, local_only=True,
                        decide_fn=lambda **k: hr.Decision("local", why="local only (--local)",
                                                          slot=hr.take_slot(tmp_path / "local", 2)),
                        local=lambda *a, **k: ran.append(1) or 0, **kw)
    return code, ran


def _git_tree(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)


REMOTE_FIRST = dict(prefer="remote", hosts=[HOST], offload="true", platforms="darwin")


def _entries(tmp_path):
    return [json.loads(l) for l in (tmp_path / "ledger.jsonl").read_text().splitlines()]


@pytest.mark.parametrize("because", ["", "the worktree exists only on this machine"])
def test_local_is_ignored_where_a_host_can_take_the_run(tmp_path, capsys, because):
    _git_tree(tmp_path)
    seen, ran = [], []

    def decide_fn(**k):
        seen.append(k["local_only"])
        return hr.Decision("host", why=hr.PREFER_WHY, host=hr.Host(name="mini", ssh="x"))
    code = hr.run_heavy(["npm test"], cwd=str(tmp_path), get=cfg(**REMOTE_FIRST), base=tmp_path, local_only=True,
                        because=because, decide_fn=decide_fn, remote=lambda *a, **k: ran.append("host") or 0,
                        local=lambda *a, **k: ran.append("local") or 0)
    assert code == 0 and seen == [False] and ran == ["host"]
    assert "--local ignored" in capsys.readouterr().err
    [entry] = _entries(tmp_path)
    assert entry["why"] == "--local ignored" + (f": {because}" if because else "")


def test_an_ignored_local_that_ends_up_here_says_so_in_the_ledger(tmp_path):
    _git_tree(tmp_path)
    assert _local_run(tmp_path, cfg(**REMOTE_FIRST)) == (0, [1])
    [entry] = _entries(tmp_path)
    assert entry["why"].startswith("--local ignored; ")


def test_local_without_a_reason_is_refused_for_a_command_naming_a_local_path(tmp_path, capsys):
    _git_tree(tmp_path)
    code, ran = _local_run(tmp_path, cfg(**REMOTE_FIRST), argv=["cd ~/wt && npm test"])
    assert code == 2 and ran == []
    assert "--because" in capsys.readouterr().err


def test_local_with_a_reason_runs_and_ledgers_it(tmp_path):
    _git_tree(tmp_path)
    code, ran = _local_run(tmp_path, cfg(**REMOTE_FIRST), argv=["cd ~/wt && npm test"],
                           because="needs a\nlocal file " + "x" * 200)
    assert code == 0 and ran == [1]
    [entry] = _entries(tmp_path)
    assert entry["why"].startswith("local only (--local): needs a local file")
    assert "\n" not in entry["why"] and len(entry["why"]) <= len("local only (--local): ") + 120


@pytest.mark.parametrize("command,named", [
    ("cd /home/u/wt && npm test", True), ("cd ~/wt && npm test", True), ("ls $HOME/x", True),
    ("ls ${HOME}", True), ("CHROME=/home/u/c npm test", True), ("npm test", False),
    ("npm test -- /home/user2/x", False), ("git diff HEAD~/x", False), ("echo $HOMEBREW_PREFIX", False),
    ("cd ~ && npm test", True), ("ls ~", True), ("awk '$1 ~ /x/' f", False), ("git show HEAD~1", False),
    ("cd /srv/tree && npm test", True), ("bash /tmp/no-such-file-here", False),
])
def test_names_local_path(command, named):
    assert hr.names_local_path([command], home="/home/u", root="/srv/tree") is named


def test_an_existing_tmp_script_is_a_local_path():
    with tempfile.NamedTemporaryFile(dir="/tmp", suffix=".sh") as fh:
        assert hr.names_local_path([f"bash {fh.name}"], home="/home/u") is True


def test_a_root_home_does_not_make_every_command_local():
    assert hr.names_local_path(["npm test"], home="/") is False


def test_local_needs_no_reason_when_the_machine_does_not_prefer_remote_or_the_tree_cannot_leave(
        tmp_path, tmp_path_factory):
    _git_tree(tmp_path)
    assert _local_run(tmp_path, cfg(hosts=[HOST], offload="true"))[0] == 0
    assert _local_run(tmp_path, cfg(prefer="remote", hosts=[HOST]))[0] == 0
    plain = tmp_path_factory.mktemp("plain")
    assert _local_run(plain, cfg(prefer="remote", hosts=[HOST], offload="true"))[0] == 0


def test_the_cli_rejects_because_without_local(capsys):
    import importlib.machinery, importlib.util
    path = str(Path(hr.__file__).resolve().parents[2] / "bin" / "set-run-heavy")
    loader = importlib.machinery.SourceFileLoader("set_run_heavy_cli", path)
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("set_run_heavy_cli", loader))
    loader.exec_module(mod)
    assert mod.main(["--because", "x", "--", "true"]) == 2
    assert "--local" in capsys.readouterr().err


# --------------------------------------------------------------------------- review round (2026-12-06)

PREFER = dict(prefer="remote", offload="true", platforms="darwin")


def test_a_full_host_that_is_unreachable_does_not_cause_a_wait(tmp_path):
    held = hr.take_slot(tmp_path / "hosts" / "mini", 1)
    d = decide(tmp_path, cfg(hosts=[HOST], **PREFER), probe=lambda h: None)
    assert d.where == "local"
    d.slot.release(); held.release()


def test_a_full_host_over_its_load_limit_is_waited_for(tmp_path):
    held = hr.take_slot(tmp_path / "hosts" / "mini", 1)
    d = decide(tmp_path, cfg(hosts=[HOST], **PREFER), probe=lambda h: 0.95)
    assert d.where == "wait"
    held.release()


def test_the_wait_for_a_full_host_is_bounded_by_max_wait_s(tmp_path):
    held = hr.take_slot(tmp_path / "hosts" / "mini", 1)
    get = cfg(hosts=[HOST], max_wait_s=600, **PREFER)
    d = hr.decide(project="proj", local_only=False, get=get, machine=roomy, probe=lambda h: 0.1, base=tmp_path,
                  waited_s=100)
    assert d.where == "wait"
    d = hr.decide(project="proj", local_only=False, get=get, machine=roomy, probe=lambda h: 0.1, base=tmp_path,
                  waited_s=700)
    assert d.where == "local" and "waited 700 s for a busy host" in d.why
    d.slot.release(); held.release()


def test_the_wait_note_is_not_written_for_a_full_host_that_was_never_waited_for(tmp_path):
    held = hr.take_slot(tmp_path / "hosts" / "mini", 1)
    get = cfg(hosts=[HOST], max_wait_s=0, **PREFER)
    d = hr.decide(project="proj", local_only=False, get=get, machine=roomy, probe=lambda h: 0.1, base=tmp_path,
                  waited_s=0)
    assert d.where == "local" and "waited" not in d.why
    d.slot.release(); held.release()


def test_the_wait_note_survives_a_host_that_stopped_being_full(tmp_path):
    held = hr.take_slot(tmp_path / "hosts" / "mini", 1)
    get = cfg(hosts=[HOST], max_wait_s=600, **PREFER)
    # 400 s were spent waiting; the host then went unreachable, so it is no longer "full".
    d = hr.decide(project="proj", local_only=False, get=get, machine=roomy, probe=lambda h: None, base=tmp_path,
                  waited_s=400)
    assert d.where == "local" and "waited 400 s for a busy host" in d.why
    d.slot.release(); held.release()


def test_a_run_waiting_for_a_full_host_goes_local_after_max_wait_s(tmp_path):
    _git_tree(tmp_path)
    held = hr.take_slot(tmp_path / "hosts" / "mini", 1)
    now = [1000.0]
    ran = []

    def sleep(_):
        now[0] += 400
    hr.run_heavy(["x"], cwd=str(tmp_path), get=cfg(hosts=[HOST], max_wait_s=600, **PREFER), base=tmp_path,
                 sleep=sleep, clock=lambda: now[0],
                 decide_fn=lambda **k: hr.decide(machine=roomy, probe=lambda h: 0.1, **k),
                 local=lambda *a, **k: ran.append("local") or 0, remote=lambda *a, **k: ran.append("host") or 0)
    assert ran == ["local"]
    [entry] = [json.loads(l) for l in (tmp_path / "ledger.jsonl").read_text().splitlines()]
    assert "for a busy host" in entry["why"]
    held.release()


def test_a_failed_offload_then_a_full_second_host_waits_at_most_max_wait_s(tmp_path):
    _git_tree(tmp_path)
    other = {**HOST, "name": "other"}
    held = hr.take_slot(tmp_path / "hosts" / "other", 1)
    now = [0.0]
    ran = []

    def remote(host, *a, **k):
        ran.append(host.name)
        raise hr.TransportError("boom")

    def sleep(_):
        now[0] += 400
    code = hr.run_heavy(["x"], cwd=str(tmp_path), get=cfg(hosts=[HOST, other], max_wait_s=600, **PREFER),
                        base=tmp_path, sleep=sleep, clock=lambda: now[0],
                        decide_fn=lambda **k: hr.decide(machine=roomy, probe=lambda h: 0.1, **k),
                        local=lambda *a, **k: ran.append("local") or 0, remote=remote)
    assert code == 0 and ran == ["mini", "local"]
    held.release()


def test_the_wait_bound_holds_across_a_slot_that_frees_and_an_offload_that_fails(tmp_path):
    """Both hosts full -> a slot frees -> that offload fails -> the hosts are full again. The clock of
    the first wait must keep running: the old code reset it at the host decision."""
    _git_tree(tmp_path)
    other = {**HOST, "name": "other"}
    held_mini = hr.take_slot(tmp_path / "hosts" / "mini", 1)
    held_other = hr.take_slot(tmp_path / "hosts" / "other", 1)
    now = [0.0]
    ran = []
    sleeps = [0]

    def sleep(_):
        sleeps[0] += 1
        now[0] += 400
        if sleeps[0] == 1:
            held_mini.release()  # the slot frees; the offload to it then fails

    def remote(host, *a, **k):
        ran.append(host.name)
        raise hr.TransportError("boom")

    def local(*a, **k):
        ran.append(f"local@{now[0]:.0f}")
        return 0
    code = hr.run_heavy(["x"], cwd=str(tmp_path), get=cfg(hosts=[HOST, other], max_wait_s=600, **PREFER),
                        base=tmp_path, sleep=sleep, clock=lambda: now[0],
                        decide_fn=lambda **k: hr.decide(machine=roomy, probe=lambda h: 0.1, **k),
                        local=local, remote=remote)
    held_other.release()
    # first wait began at t=0; at t=800 it has lasted 800 s > 600 s, so the run goes local then
    assert code == 0 and ran == ["mini", "local@800"]


def test_an_offloads_own_runtime_does_not_count_against_the_wait_bound(tmp_path):
    """Both hosts full for 5 s, a slot frees, the offload runs 3000 s and fails, the other host is
    still full: it is waited for up to the REMAINING budget, and the ledger says the real wait."""
    _git_tree(tmp_path)
    other = {**HOST, "name": "other"}
    held_mini = hr.take_slot(tmp_path / "hosts" / "mini", 1)
    held_other = hr.take_slot(tmp_path / "hosts" / "other", 1)
    now = [0.0]
    ran = []
    sleeps = [0]

    def sleep(_):
        sleeps[0] += 1
        now[0] += 5 if sleeps[0] == 1 else 400
        if sleeps[0] == 1:
            held_mini.release()

    def remote(host, *a, **k):
        ran.append(host.name)
        now[0] += 3000
        raise hr.TransportError("boom")

    def local(*a, **k):
        ran.append(f"local@{now[0]:.0f}")
        return 0
    hr.run_heavy(["x"], cwd=str(tmp_path), get=cfg(hosts=[HOST, other], max_wait_s=600, **PREFER),
                 base=tmp_path, sleep=sleep, clock=lambda: now[0],
                 decide_fn=lambda **k: hr.decide(machine=roomy, probe=lambda h: 0.1, **k),
                 local=local, remote=remote)
    held_other.release()
    # waited 5 s, then 400 s, then 400 s more: 805 s >= 600 s at the third decision; the 3000 s offload is not wait
    assert ran == ["mini", "local@3805"]
    [entry] = [json.loads(l) for l in (tmp_path / "ledger.jsonl").read_text().splitlines()]
    assert "waited 805 s for a busy host" in entry["why"]


def test_no_wait_against_a_full_host_exits_75(tmp_path):
    _git_tree(tmp_path)
    held = hr.take_slot(tmp_path / "hosts" / "mini", 1)
    code = hr.run_heavy(["x"], cwd=str(tmp_path), get=cfg(hosts=[HOST], **PREFER), base=tmp_path, no_wait=True,
                        decide_fn=lambda **k: hr.decide(machine=roomy, probe=lambda h: 0.1, **k))
    assert code == hr.EXIT_NO_WAIT == 75
    held.release()


def test_local_needs_no_reason_when_no_host_qualifies(tmp_path):
    _git_tree(tmp_path)
    assert _local_run(tmp_path, cfg(prefer="remote", offload="true"))[0] == 0
    assert _local_run(tmp_path, cfg(prefer="remote", offload="true", hosts=[HOST], platforms="linux"))[0] == 0


def _cli():
    import importlib.machinery, importlib.util
    path = str(Path(hr.__file__).resolve().parents[2] / "bin" / "set-run-heavy")
    loader = importlib.machinery.SourceFileLoader("set_run_heavy_cli2", path)
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("set_run_heavy_cli2", loader))
    loader.exec_module(mod)
    return mod


def test_the_cli_takes_because_in_the_equals_form(monkeypatch):
    seen = {}
    monkeypatch.setattr(hr, "run_heavy", lambda command, **k: seen.update(k) or 0)
    monkeypatch.setattr(hr, "install_stop_signals", lambda: None)
    assert _cli().main(["--local", "--because=needs a service", "--", "true"]) == 0
    assert seen["because"] == "needs a service"


def test_the_cli_rejects_a_reason_that_is_another_flag(capsys):
    assert _cli().main(["--because", "--local", "--", "true"]) == 2
    assert "reason" in capsys.readouterr().err


# --------------------------------------------------------------------------- B-339: a blind table is saturated

BLIND = lambda: None  # noqa: E731 — direct_count of an unreadable process table


def test_an_unreadable_table_sends_the_run_to_a_host(tmp_path):
    d = hr.decide(project="proj", local_only=False, get=cfg(hosts=[HOST], offload="true", platforms="darwin"),
                  machine=roomy, probe=lambda h: 0.12, base=tmp_path, direct_count=BLIND)
    assert d.where == "host" and d.host.name == "mini"
    d.slot.release()


def test_an_unreadable_table_waits_when_no_host_can_take_the_run(tmp_path):
    d = hr.decide(project="proj", local_only=False, get=cfg(), machine=roomy, base=tmp_path, direct_count=BLIND)
    assert d.where == "wait" and d.blind and "process table unreadable" in d.why
    assert hr.held_slots(tmp_path / "local", 2) == 0


def test_a_readable_empty_table_still_gives_local_room(tmp_path):
    """The control: zero trees on a readable table is an idle machine."""
    d = hr.decide(project="proj", local_only=False, get=cfg(), machine=roomy, base=tmp_path,
                  direct_count=lambda: 0)
    assert d.where == "local" and not d.blind
    d.slot.release()


def test_an_unreadable_table_runs_locally_after_the_bound(tmp_path):
    g = cfg(max_wait_s=600)
    early = hr.decide(project="proj", local_only=True, get=g, machine=roomy, base=tmp_path,
                      direct_count=BLIND, waited_s=599)
    assert early.where == "wait"
    d = hr.decide(project="proj", local_only=True, get=g, machine=roomy, base=tmp_path,
                  direct_count=BLIND, waited_s=601)
    assert d.where == "local" and d.blind
    assert d.why == "process table unreadable; ran locally after waiting 601 s in total"
    d.slot.release()


def test_the_bound_still_prefers_a_host(tmp_path):
    d = hr.decide(project="proj", local_only=False, get=cfg(hosts=[HOST], offload="true", platforms="darwin"),
                  machine=roomy, probe=lambda h: 0.12, base=tmp_path, direct_count=BLIND, waited_s=9999)
    assert d.where == "host"
    d.slot.release()


def test_the_bound_does_not_overrun_held_slots(tmp_path):
    held = [hr.take_slot(tmp_path / "local", 2) for _ in range(2)]
    d = hr.decide(project="proj", local_only=True, get=cfg(), machine=roomy, base=tmp_path,
                  direct_count=BLIND, waited_s=9999)
    assert d.where == "wait"
    for s in held:
        s.release()


def test_run_heavy_waits_a_bounded_time_on_a_blind_table_and_warns_once(tmp_path, caplog):
    now = {"t": 1000.0}

    def sleep(s):
        now["t"] += s
    real_decide = hr.decide

    def decide_fn(**k):
        return real_decide(direct_count=BLIND, machine=roomy, **k)
    caplog.set_level("WARNING", logger=hr.logger.name)
    code = hr.run_heavy(["npm test"], cwd=str(tmp_path), local_only=True, because="needs this machine",
                        get=cfg(max_wait_s=100, wait_poll_s=30), base=tmp_path, decide_fn=decide_fn,
                        sleep=sleep, clock=lambda: now["t"], local=lambda argv, cpus, **k: 0)
    assert code == 0
    entries = [json.loads(l) for l in (tmp_path / "ledger.jsonl").read_text().splitlines()]
    warns = [r for r in caplog.records if "process table unreadable" in r.getMessage()]
    assert len(warns) == 1
    assert "process table unreadable; ran locally after waiting" in entries[-1]["why"]
    assert entries[-1]["wait_s"] >= 100


def test_the_gate_reports_saturated_on_an_unreadable_table(tmp_path):
    why = hr.saturated(cfg(), machine=roomy, base=tmp_path, direct_count=BLIND)
    assert why and "process table unreadable" in why
    assert hr.gate("npm test", get=cfg(), sat=lambda: why)
    assert hr.saturated(cfg(), machine=roomy, base=tmp_path, direct_count=lambda: 0) is None


def test_status_text_says_a_blind_table_counts_as_saturated(monkeypatch, capsys, tmp_path):
    import importlib.machinery
    import importlib.util
    path = Path(hr.__file__).resolve().parents[2] / "bin" / "set-run-heavy"
    loader = importlib.machinery.SourceFileLoader("set_run_heavy_cli_b339", str(path))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(mod)
    # nothing of the real home or config: state dir, config, held slots, pressure and hosts are stubbed
    monkeypatch.setattr(mod.hr.local_config, "get", cfg())
    monkeypatch.setattr(mod.hr, "state_dir", lambda: tmp_path)
    monkeypatch.setattr(mod.hr, "held_slots", lambda *a, **k: 0)
    monkeypatch.setattr(mod.hr, "pressure", lambda *a, **k: None)
    monkeypatch.setattr(mod.hr, "direct_run_report", lambda: (None, []))
    monkeypatch.setattr(mod.hr, "measure_machine", roomy)
    monkeypatch.setattr(mod.hr, "hosts", lambda: [])
    assert mod.status() == 0
    out = capsys.readouterr().out
    assert "UNKNOWN" in out and "counted as saturated" in out and "no room" in out


# ------------------------------------------------- review of B-339: one warning, bounds, accuracy

def _blind_run(tmp_path, monkeypatch, caplog, fail, **kw):
    """run_heavy through the REAL direct_runs and _ps_table; only the `ps` subprocess is made to fail."""
    monkeypatch.setattr(hr, "direct_runs", _REAL_DIRECT_RUNS)
    real_run = subprocess.run

    def run(argv, *a, **k):
        if argv and argv[0] == "ps":
            return fail()
        return real_run(argv, *a, **k)
    monkeypatch.setattr(hr.subprocess, "run", run)
    now = {"t": 1000.0}
    polls = []

    def sleep(s):
        polls.append(s)
        now["t"] += s
    real_decide = hr.decide
    caplog.set_level("DEBUG", logger=hr.logger.name)
    code = hr.run_heavy(["npm test"], cwd=str(tmp_path), local_only=True, because="needs this machine",
                        get=cfg(max_wait_s=100, wait_poll_s=30), base=tmp_path,
                        decide_fn=lambda **k: real_decide(machine=roomy, **k),
                        sleep=sleep, clock=lambda: now["t"], local=lambda argv, cpus, **k: 0, **kw)
    return code, polls


def _raise_oserror():
    raise OSError("no ps")


def test_a_failing_ps_logs_one_warning_per_run_across_polls(tmp_path, monkeypatch, caplog):
    code, polls = _blind_run(tmp_path, monkeypatch, caplog, _raise_oserror)
    assert code == 0 and len(polls) >= 3  # several polls went through the real ps path
    warnings = [r for r in caplog.records if r.levelname == "WARNING"]
    assert len(warnings) == 1 and "ps failed: OSError" in warnings[0].getMessage()


def test_a_ps_that_exits_nonzero_logs_one_warning_too(tmp_path, monkeypatch, caplog):
    code, polls = _blind_run(tmp_path, monkeypatch, caplog,
                             lambda: subprocess.CompletedProcess(["ps"], 1, "", ""))
    assert code == 0 and len(polls) >= 3
    warnings = [r for r in caplog.records if r.levelname == "WARNING"]
    assert len(warnings) == 1 and "ps exited 1" in warnings[0].getMessage()


def test_a_table_that_fails_to_judge_names_its_cause_in_the_one_warning(tmp_path, monkeypatch, caplog):
    def boom(*a, **k):
        raise KeyError("x")
    monkeypatch.setattr(hr, "_direct_run_rows", boom)
    code, polls = _blind_run(tmp_path, monkeypatch, caplog, lambda: subprocess.CompletedProcess(["ps"], 0, "", ""))
    warnings = [r for r in caplog.records if r.levelname == "WARNING"]
    assert len(warnings) == 1 and "judging the table failed: KeyError" in warnings[0].getMessage()


def test_the_bound_with_every_runner_slot_held_names_the_held_slots(tmp_path):
    held = [hr.take_slot(tmp_path / "local", 2) for _ in range(2)]
    d = hr.decide(project="proj", local_only=True, get=cfg(), machine=roomy, base=tmp_path,
                  direct_count=BLIND, waited_s=9999)
    assert d.where == "wait" and d.blind
    assert "all 2 local slots are held" in d.why and "waited 9999 s" in d.why
    for s in held:
        s.release()


def test_max_wait_zero_runs_locally_at_once(tmp_path):
    d = hr.decide(project="proj", local_only=True, get=cfg(max_wait_s=0), machine=roomy, base=tmp_path,
                  direct_count=BLIND)
    assert d.where == "local" and d.why == "process table unreadable; ran locally after waiting 0 s in total"
    d.slot.release()


def test_no_wait_on_a_blind_table_exits_75_without_a_slot(tmp_path):
    real_decide = hr.decide
    code = hr.run_heavy(["npm test"], cwd=str(tmp_path), local_only=True, no_wait=True, because="x",
                        get=cfg(), base=tmp_path,
                        decide_fn=lambda **k: real_decide(machine=roomy, direct_count=BLIND, **k),
                        sleep=lambda s: None, local=lambda *a, **k: pytest.fail("ran"))
    assert code == hr.EXIT_NO_WAIT
    assert hr.held_slots(tmp_path / "local", 2) == 0


def test_blind_then_busy_then_blind_adds_up_the_wait(tmp_path):
    seq = iter([None, 2, None, None, None, None, None, None])
    now = {"t": 0.0}

    def sleep(s):
        now["t"] += s
    real_decide = hr.decide
    code = hr.run_heavy(["npm test"], cwd=str(tmp_path), local_only=True, because="x",
                        get=cfg(max_wait_s=100, wait_poll_s=30), base=tmp_path,
                        decide_fn=lambda **k: real_decide(machine=roomy, direct_count=lambda: next(seq), **k),
                        sleep=sleep, clock=lambda: now["t"], local=lambda *a, **k: 0)
    assert code == 0
    entry = json.loads((tmp_path / "ledger.jsonl").read_text().splitlines()[-1])
    assert "ran locally after waiting 120 s in total" in entry["why"]  # the one busy poll is not counted


def test_the_gate_refusal_states_the_wait_a_blind_table_costs(tmp_path):
    why = hr.saturated(cfg(max_wait_s=600), machine=roomy, base=tmp_path, direct_count=BLIND)
    text = hr.gate("npm test", get=cfg(max_wait_s=600), sat=lambda: why)
    assert "up to 600 s when no host can take it" in text
    other = hr.gate("npm test", get=cfg(), sat=lambda: "all 2 local slots are held")
    assert "up to" not in other


@pytest.mark.skipif(not shutil.which("rsync"), reason="rsync not installed")
def test_an_ignored_name_with_pattern_characters_is_not_copied(tmp_path):
    src, dst = tmp_path / "src", tmp_path / "dst"
    src.mkdir()
    subprocess.run(["git", "init", "-q", str(src)], check=True)
    (src / ".gitignore").write_text("secret*\n")
    names = ["secret[prod]", "secret*", "secret?", "secret[a]\\b", "secret\\plain", "secret\nline",
             "secret\rcr", "secret\r\ncrlf", "secret trailing ", "secret[open"]
    for name in names:
        (src / name).write_text("x")
    (src / "secretdir[1]").mkdir()
    (src / "secretdir[1]" / "k").write_text("x")
    (src / "kept[1]").write_text("x")
    excludes = tmp_path / "ex.txt"
    excludes.write_text("\n".join(hr.ignored_list(str(src))) + "\n", newline="")
    subprocess.run(["rsync", "-a", "--exclude=/.git", f"--exclude-from={excludes}", f"{src}/", f"{dst}/"],
                   check=True)
    assert sorted(p.name for p in dst.iterdir()) == [".gitignore", "kept[1]"]


def test_a_sync_keeps_what_only_the_host_installed_and_still_deletes_what_the_tree_dropped(tmp_path):
    """B-369: a tree without `.venv` here deleted the host's, and the prepare mark kept it that way."""
    src, dst = tmp_path / "src", tmp_path / "host" / "copy"
    (src / "sub").mkdir(parents=True)
    (src / ".gitignore").write_text(".venv/\nnode_modules/\n")
    (src / "sub" / "kept.txt").write_text("k")
    (src / "dropped.txt").write_text("d")
    _git("init", "-q", cwd=src)
    _git("add", "-A", cwd=src)
    _git("commit", "-qm", "x", cwd=src)

    def run(cmd, **kw):
        if cmd[0] == "ssh":
            return subprocess.run(["bash", "-c", cmd[-1]], cwd=tmp_path, **kw)
        if cmd[0] == "rsync":
            local = [a for i, a in enumerate(cmd) if a != "-e" and cmd[i - 1] != "-e"]
            local[-1] = str(tmp_path / local[-1].split(":", 1)[1]) + "/"
            return subprocess.run(local, **kw)
        return subprocess.run(cmd, **kw)

    host = hr.Host(name="h", ssh="h", root="host")
    rdir = tmp_path / hr.remote_dir(host, "p", str(src))
    hr.sync(host, "p", str(src), run=run)
    (rdir / "dist").mkdir()  # ignored on the host, not an install directory: stale output goes
    (rdir / "dist" / "x").write_text("old")
    (src / ".gitignore").write_text(".venv/\nnode_modules/\ndist/\n")
    hr.sync(host, "p", str(src), run=run)
    (rdir / "dist").mkdir(exist_ok=True)
    (rdir / "dist" / "x").write_text("old")
    for made in (".venv", "sub/node_modules"):
        (rdir / made).mkdir()
        (rdir / made / "x").write_text("installed there")
    (src / "dropped.txt").unlink()
    hr.sync(host, "p", str(src), run=run)
    assert (rdir / ".venv" / "x").is_file() and (rdir / "sub" / "node_modules" / "x").is_file()
    assert not (rdir / "dropped.txt").exists() and not (rdir / "dist").exists()


def test_a_sync_keeps_an_install_directory_made_after_its_listing(tmp_path):
    """Another run's prepare can make node_modules between the ignored listing and the rsync."""
    src, rdir = tmp_path / "src", tmp_path / "host" / "copy"
    src.mkdir()
    (src / "kept.txt").write_text("k")
    _git("init", "-q", cwd=src)
    _git("add", "-A", cwd=src)
    _git("commit", "-qm", "x", cwd=src)
    host = hr.Host(name="h", ssh="h", root="host")
    rdir = tmp_path / hr.remote_dir(host, "p", str(src))

    def run(cmd, **kw):
        if cmd[0] == "ssh":
            return subprocess.run(["bash", "-c", cmd[-1]], cwd=tmp_path, **kw)
        if cmd[0] == "rsync":
            (rdir / "node_modules").mkdir(parents=True, exist_ok=True)  # the other run, right now
            (rdir / "node_modules" / "x").write_text("installed there")
            local = [a for i, a in enumerate(cmd) if a != "-e" and cmd[i - 1] != "-e"]
            local[-1] = str(tmp_path / local[-1].split(":", 1)[1]) + "/"
            return subprocess.run(local, **kw)
        return subprocess.run(cmd, **kw)

    hr.sync(host, "p", str(src), run=run)
    assert (rdir / "node_modules" / "x").is_file()


def test_a_built_trees_copy_leaves_the_host_with_the_last_run_that_used_it(tmp_path, monkeypatch):
    removed = []

    def run(cmd, **kw):
        removed.append(cmd[-1])
        return subprocess.CompletedProcess(cmd, 0, "", "")

    host = hr.Host(name="h", ssh="h", root="off")
    root = str(tmp_path / "tree")
    monkeypatch.setattr(hr, "derived_from", lambda r, registry=None, run=None: "source")
    with hr.passing_copy(host, "source", root, run=run, base=tmp_path):
        with hr.passing_copy(host, "source", root, run=run, base=tmp_path):
            pass
        assert removed == []  # the outer run still uses the copy
    assert len(removed) == 1 and "&& rm -rf -- off/source--tree-" in removed[0]
    assert f"off/{hr.PREPARE_MARKS}/source--tree-" in removed[0]
    removed.clear()
    with pytest.raises(RuntimeError):
        with hr.passing_copy(host, "source", root, run=run, base=tmp_path):
            raise RuntimeError("the run failed")
    assert len(removed) == 1
    removed.clear()
    monkeypatch.setattr(hr, "derived_from", lambda r, registry=None, run=None: None)
    with hr.passing_copy(host, "source", root, run=run, base=tmp_path):
        pass
    assert removed == []
    hr._remove_copy(host, "source", "off/source", run=run)  # a project's own copy is never removed
    assert removed == []
    hr._remove_copy(host, "source", "off/source-1a2b3c", run=run)  # a built tree named like its project
    assert len(removed) == 1


def test_a_copy_that_could_not_be_removed_is_removed_by_the_next_run_there(tmp_path, monkeypatch):
    calls, code = [], {"value": 255}

    def run(cmd, **kw):
        calls.append(cmd[-1])
        return subprocess.CompletedProcess(cmd, code["value"], "", "")

    host = hr.Host(name="h", ssh="h", root="off")
    monkeypatch.setattr(hr, "derived_from", lambda r, registry=None, run=None: "source")
    with hr.passing_copy(host, "source", str(tmp_path / "tree"), run=run, base=tmp_path):
        pass
    code["value"] = 0
    hr.sweep_copies(host, run=run, base=tmp_path)
    assert len(calls) == 2 and calls[0] == calls[1]
    hr.sweep_copies(host, run=run, base=tmp_path)
    assert len(calls) == 2  # gone, so no longer remembered


def test_a_worktree_of_a_registered_project_is_not_a_built_tree(tmp_path):
    main, wt = tmp_path / "main", tmp_path / "wt"
    main.mkdir()
    _git("init", "-q", cwd=main)
    _git("commit", "-qm", "x", "--allow-empty", cwd=main)
    _git("worktree", "add", "-q", str(wt), cwd=main)
    _git("config", hr.DECLARE_KEY, "p", cwd=main)
    registry = tmp_path / "projects.json"
    registry.write_text(json.dumps({"projects": {"p": {"path": str(main)}}}))
    assert hr.derived_from(str(wt), registry) is None and hr.derived_from(str(main), registry) is None
    assert hr.project_name(str(wt), registry) == "p"


def test_a_new_copy_takes_its_git_directory_from_a_sibling_copy(tmp_path):
    """A new slot must not receive the whole git directory over the network."""
    sib = tmp_path / "proj" / ".git"
    sib.mkdir(parents=True)
    (sib / "pack").write_text("data")
    (sib / "index.lock").write_text("")
    (sib / "worktrees" / "w").mkdir(parents=True)
    (tmp_path / "projx" / ".git").mkdir(parents=True)  # another project, same prefix
    (tmp_path / "projx" / ".git" / "other").write_text("no")
    new = tmp_path / "proj--abc123"
    new.mkdir()
    subprocess.run(["sh", "-c", hr.seed_command(str(tmp_path), "proj", str(new))], check=True)
    assert sorted(p.name for p in (new / ".git").iterdir()) == ["pack"]

    (new / ".git" / "pack").write_text("own")  # a copy that already has one is left alone
    subprocess.run(["sh", "-c", hr.seed_command(str(tmp_path), "proj", str(new))], check=True)
    assert (new / ".git" / "pack").read_text() == "own"


def test_seeding_survives_a_login_shell_that_rejects_an_unmatched_glob(tmp_path):
    (tmp_path / "proj" / ".git").mkdir(parents=True)  # no `proj--*` sibling exists
    new = tmp_path / "other-root"
    new.mkdir()
    shell = shutil.which("zsh") or "sh"
    subprocess.run([shell, "-c", hr.seed_command(str(tmp_path), "proj", str(new)) + " && true"], check=True)
    assert (new / ".git").is_dir()


@pytest.mark.parametrize("held_slot", [False, True])
def test_a_loaded_host_is_waited_for_under_prefer_remote(tmp_path, held_slot):
    """B-387: a host just over its load limit sent the next run to this machine at once."""
    held = hr.take_slot(tmp_path / "hosts" / "mini", 1) if held_slot else None
    get = cfg(hosts=[HOST], max_wait_s=600, **PREFER)

    def at(waited):
        return hr.decide(project="proj", local_only=False, get=get, machine=roomy, probe=lambda h: 2.4,
                         base=tmp_path, waited_s=waited)
    d = at(0)
    assert d.where == "wait" and d.full and "2.40" in d.why
    assert hr.held_slots(tmp_path / "local", 2) == 0
    d = at(601)
    assert d.where == "local" and "waited 601 s for a busy host" in d.why
    d.slot.release()
    if held:
        held.release()


def test_a_project_can_skip_a_host(tmp_path):
    get = cfg(hosts=[HOST], offload="true", platforms="darwin", skip_hosts=["mini"])
    d = decide(tmp_path, get, machine=busy)
    assert d.where == "wait" and "skips this host" in d.why


def _df(avail_home_kb, avail_tmp_kb):
    out = ("Filesystem 1024-blocks Used Available Capacity Mounted on\n"
           f"/dev/sda2 100 1 {avail_home_kb} 1% /\ntmpfs 100 1 {avail_tmp_kb} 1% /tmp\n")
    return lambda argv, **kw: subprocess.CompletedProcess(argv, 0, out, "")


@pytest.mark.parametrize("home_kb,tmp_kb", [(319_000, 50_000_000), (50_000_000, 319_000)])
def test_a_host_short_of_space_takes_no_run(tmp_path, monkeypatch, home_kb, tmp_kb):
    ran = []
    monkeypatch.setattr(hr, "_run_on_copy", lambda *a, **k: ran.append(1) or 0)
    rules = hr.ProjectRules(True, ["linux"], "", "", [])
    with pytest.raises(hr.TransportError, match="lx has only 0.3 GB free"):
        hr.run_remote(_hook_host(), "p", str(tmp_path), ".", ["npm test"], rules, run=_df(home_kb, tmp_kb))
    assert not ran


def test_space_check_lets_a_roomy_or_unreadable_host_through_and_zero_turns_it_off():
    hr.check_free_space(_hook_host(), run=_df(50_000_000, 50_000_000))
    hr.check_free_space(_hook_host(), run=lambda argv, **kw: subprocess.CompletedProcess(argv, 255, "", "no route"))
    off = hr.Host(name="lx", ssh="x", min_free_gb=0)
    hr.check_free_space(off, run=_df(1, 1))
    raw = [{"name": "a", "ssh": "x", "min_free_gb": 0}, {"name": "b", "ssh": "y"}]
    assert [h.min_free_gb for h in hr.hosts(lambda key, **kw: raw)] == [0.0, 3.0]


def _gone_worktree(tmp_path):
    """A main checkout, a worktree of it, and a "host copy" of that worktree as a local directory."""
    main, wt, copy = tmp_path / "main", tmp_path / "wt", tmp_path / "off" / "p--wt-1"
    main.mkdir()
    _git("init", "-q", cwd=main)
    (main / "a.txt").write_text("one\n")
    _git("add", "a.txt", cwd=main)
    _git("commit", "-qm", "x", cwd=main)
    _git("worktree", "add", "-q", str(wt), cwd=main)
    copy.parent.mkdir()
    subprocess.run(["git", "clone", "-q", str(main), str(copy)], check=True)

    def run(cmd, **kw):
        if cmd[0] == "ssh":  # the host's shell, here
            return subprocess.run(["bash", "-c", cmd[-1]], capture_output=True, text=True)
        return subprocess.run(cmd, **kw)

    record = tmp_path / "synced" / "h--p--wt-1"
    record.parent.mkdir()
    record.write_text(json.dumps({"project": "p", "rdir": str(copy), "root": str(wt), "main": str(main)}))
    return hr.Host(name="h", ssh="h", root=str(copy.parent)), run, wt, copy, record


def test_a_gone_worktrees_copy_is_removed_from_the_host(tmp_path):
    host, run, wt, copy, record = _gone_worktree(tmp_path)
    hr.sweep_gone_copies(host, run=run, base=tmp_path)
    assert copy.exists()  # the worktree is still here
    shutil.rmtree(wt)
    (copy / "same.txt").write_text("one\n")  # untracked, content the repository has
    hr.sweep_gone_copies(host, run=run, base=tmp_path)
    assert not copy.exists() and not record.exists()


@pytest.mark.parametrize("own,held,removed", [(False, False, True), (True, False, False), (False, True, False)])
def test_a_full_host_gives_up_an_idle_copy_before_it_refuses(tmp_path, own, held, removed):
    host, real, wt, copy, record = _gone_worktree(tmp_path)

    def run(cmd, **kw):
        if cmd[0] == "ssh" and cmd[-1].startswith("df "):
            kb = 1_000_000 if copy.exists() else 50_000_000
            return _df(kb, kb)(cmd)
        return real(cmd, **kw)

    keep = str(copy) if own else "another"
    with open(record) as fh:
        if held:
            fcntl.flock(fh, fcntl.LOCK_SH)
        if removed:
            hr.make_room(host, keep, run=run, base=tmp_path)
        else:
            with pytest.raises(hr.TransportError, match="GB free"):
                hr.make_room(host, keep, run=run, base=tmp_path)
    assert copy.exists() is not removed and record.exists() is not removed


def test_a_directory_left_by_a_removed_worktree_is_not_evicted(tmp_path):
    host, real, wt, copy, record = _gone_worktree(tmp_path)
    (wt / ".git").unlink()
    with pytest.raises(hr.TransportError):
        hr.make_room(host, "another", run=lambda cmd, **kw: _df(1_000, 1_000)(cmd), base=tmp_path)
    assert copy.exists() and record.exists()


def test_a_record_unlinked_while_a_run_waited_is_opened_again(tmp_path, monkeypatch):
    record = tmp_path / "r"
    record.write_text("old")
    flock, calls = fcntl.flock, []

    def unlink_then_lock(fh, how):
        if not calls:
            record.unlink()
        calls.append(how)
        flock(fh, how)

    monkeypatch.setattr(hr.fcntl, "flock", unlink_then_lock)
    with hr._hold_record(record) as fh:
        assert os.fstat(fh.fileno()).st_ino == os.stat(record).st_ino
    assert len(calls) == 2


@pytest.mark.parametrize("name", ["a.txt", "new file.txt"])
def test_a_copy_with_content_the_repository_lacks_is_kept(tmp_path, name):
    host, run, wt, copy, record = _gone_worktree(tmp_path)
    shutil.rmtree(wt)
    (copy / name).write_text("only here\n")
    hr.sweep_gone_copies(host, run=run, base=tmp_path)
    assert (copy / name).exists() and json.loads(record.read_text())["kept"] is True


def test_a_copy_that_cannot_be_checked_is_left(tmp_path):
    host, run, wt, copy, record = _gone_worktree(tmp_path)
    shutil.rmtree(wt)
    (copy / ".git" / "index").write_text("broken")
    hr.sweep_gone_copies(host, run=run, base=tmp_path)
    assert copy.exists() and "kept" not in json.loads(record.read_text())


def test_a_hidden_edit_or_a_staged_only_blob_keeps_the_copy(tmp_path):
    for case in ("skip-worktree", "dangling"):
        base = tmp_path / case
        base.mkdir()
        host, run, wt, copy, record = _gone_worktree(base)
        shutil.rmtree(wt)
        if case == "skip-worktree":
            _git("update-index", "--skip-worktree", "a.txt", cwd=copy)
            (copy / "a.txt").write_text("hidden edit\n")
        else:
            (base / "main" / "s.txt").write_text("staged only\n")
            _git("add", "s.txt", cwd=base / "main")
            _git("rm", "-qf", "s.txt", cwd=base / "main")
            (copy / "s.txt").write_text("staged only\n")
        hr.sweep_gone_copies(host, run=run, base=base)
        assert copy.exists(), case


def test_a_copy_without_its_own_repository_is_not_judged_by_one_above_it(tmp_path):
    host, run, wt, copy, record = _gone_worktree(tmp_path)
    shutil.rmtree(wt)
    shutil.rmtree(copy / ".git")
    (copy / ".git").mkdir()  # a first sync that died halfway
    _git("init", "-q", cwd=copy.parent)
    hr.sweep_gone_copies(host, run=run, base=tmp_path)
    assert copy.exists()


def test_a_copy_a_run_is_using_is_not_swept(tmp_path, monkeypatch):
    host, run, wt, copy, record = _gone_worktree(tmp_path)
    monkeypatch.setattr(hr, "derived_from", lambda r, registry=None, run=None: None)
    monkeypatch.setattr(hr, "tree_name", lambda *a, **k: "p--wt-1")
    with hr.tracked_copy(host, "p", str(wt), base=tmp_path):
        shutil.rmtree(wt)
        hr.sweep_gone_copies(host, run=run, base=tmp_path)
        assert copy.exists()
    hr.sweep_gone_copies(host, run=run, base=tmp_path)
    assert not copy.exists()


def test_b422_failed_prepare_with_no_other_host_does_not_fall_back_to_local(tmp_path, capsys):
    """B-422: when prepare fails on the only host (or all hosts), the run must exit with the
    prepare's own exit code and message rather than running locally in an unprepared tree."""
    _git_tree(tmp_path)
    ran = []

    def remote(host, *a, **k):
        ran.append(host.name)
        raise hr.PrepareError(f"prepare on {host.name} failed (exit 17)", exit_code=17)

    code = hr.run_heavy(
        ["npm", "test"], cwd=str(tmp_path), get=cfg(hosts=[HOST], **PREFER),
        base=tmp_path, sleep=lambda _: None, clock=lambda: 100.0,
        decide_fn=lambda **k: hr.decide(machine=roomy, probe=lambda h: 0.1, **k),
        local=lambda *a, **k: ran.append("local") or 0, remote=remote,
    )
    err = capsys.readouterr().err
    assert code == 17
    assert ran == ["mini"]
    assert "prepare on mini failed (exit 17)" in err
    assert "not falling back" in err


def test_b422_failed_prepare_tries_next_host_before_stopping(tmp_path):
    """B-422: a failed prepare on one host still gives another registered host a chance."""
    _git_tree(tmp_path)
    other = {**HOST, "name": "other"}
    ran = []

    def remote(host, *a, **k):
        ran.append(host.name)
        if host.name == "mini":
            raise hr.PrepareError("prepare on mini failed (exit 1)", exit_code=1)
        return 0

    code = hr.run_heavy(
        ["npm", "test"], cwd=str(tmp_path), get=cfg(hosts=[HOST, other], **PREFER),
        base=tmp_path, sleep=lambda _: None, clock=lambda: 100.0,
        decide_fn=lambda **k: hr.decide(machine=roomy, probe=lambda h: 0.1, **k),
        local=lambda *a, **k: ran.append("local") or 0, remote=remote,
    )
    assert code == 0
    assert ran == ["mini", "other"]


def test_b422_failed_prepare_on_busy_machine_exits_immediately_without_waiting(tmp_path, capsys):
    """B-422: when prepare fails and no other qualifying host exists, a busy local machine
    (both with and without `--no-wait`) exits immediately with the prepare's exit code rather
    than waiting for a local slot it will refuse or returning EXIT_NO_WAIT."""
    _git_tree(tmp_path)
    for no_wait in (False, True):
        sleeps = []

        def remote(host, *a, **k):
            raise hr.PrepareError(f"prepare on {host.name} failed (exit 23)", exit_code=23)

        code = hr.run_heavy(
            ["npm", "test"], cwd=str(tmp_path), no_wait=no_wait,
            get=cfg(hosts=[HOST], offload=True, platforms=["darwin"]),
            base=tmp_path, sleep=lambda s: sleeps.append(s), clock=lambda: 100.0,
            decide_fn=lambda **k: hr.decide(machine=busy, probe=lambda h: 0.1, **k),
            local=lambda *a, **k: 0, remote=remote,
        )
        assert code == 23
        assert sleeps == []


def test_b422_prepare_raises_prepare_error_on_command_failure_and_transport_on_255(tmp_path, monkeypatch):
    """`prepare()` itself raises `PrepareError(exit_code=code)` for a failing prepare command,
    and plain `TransportError` (not `PrepareError`) for SSH exit 255 (dropped connection)."""
    _registered_as(monkeypatch, "proj")
    host = hr.Host(name="mini", ssh="mini-ssh", root=str(tmp_path / "offload"), platform="linux")
    rules = hr.ProjectRules(True, ["linux"], "", "npm ci", [])
    ok_run = lambda *a, **k: subprocess.CompletedProcess(a, 0, "", "")

    monkeypatch.setattr(hr, "run_grouped", lambda *a, **k: 13)
    with pytest.raises(hr.PrepareError) as exc_info:
        hr.prepare(host, "proj", str(tmp_path), rules, run=ok_run)
    assert exc_info.value.exit_code == 13

    monkeypatch.setattr(hr, "run_grouped", lambda *a, **k: 255)
    with pytest.raises(hr.TransportError) as exc_255:
        hr.prepare(host, "proj", str(tmp_path), rules, run=ok_run)
    assert not isinstance(exc_255.value, hr.PrepareError)


# --------------------------------------------------------------------------- B-421 (per-copy lock + ledger tree)

def test_b421_prepare_waits_for_running_test_and_test_waits_for_prepare(tmp_path, monkeypatch):
    """AC (B-421): a prepare waits until no run uses the copy (LOCK_EX behind LOCK_SH),
    and a run waits out an active prepare (LOCK_SH behind LOCK_EX)."""
    import threading

    _registered_as(monkeypatch, "proj")
    host = hr.Host(name="mini", ssh="mini-ssh", root=str(tmp_path / "offload"), platform="linux")
    monkeypatch.setattr(hr, "sync", lambda *a, **k: None)

    marks: dict[str, str] = {}
    marks_lock = threading.Lock()
    events: list[str] = []
    run1_inside = threading.Event()
    release_run1 = threading.Event()
    prep2_inside = threading.Event()
    release_prep2 = threading.Event()

    def fake_run(argv, **kw):
        cmd = argv[-1]
        with marks_lock:
            if cmd.startswith("cat "):
                path = cmd.split()[1].strip("'")
                val = marks.get(path)
                return subprocess.CompletedProcess(argv, 0 if val is not None else 1, val or "", "")
            if cmd.startswith("rm -f "):
                path = cmd.split()[2].strip("'")
                marks.pop(path, None)
                return subprocess.CompletedProcess(argv, 0, "", "")
            if "printf %s" in cmd:
                key = cmd.split("printf %s ")[1].split(" >")[0].strip("'")
                path = cmd.split("> ")[-1].strip("'")
                marks[path] = key
                return subprocess.CompletedProcess(argv, 0, "", "")
        return subprocess.CompletedProcess(argv, 0, "", "")

    def fake_run_grouped(host_, tag, cmd, **kw):
        if tag.endswith("-prepare"):
            events.append("prep2_start")
            prep2_inside.set()
            assert release_prep2.wait(timeout=10)
            events.append("prep2_end")
            return 0
        if "run1" in cmd:
            events.append("run1_start")
            run1_inside.set()
            assert release_run1.wait(timeout=10)
            events.append("run1_end")
            return 0
        if "run3" in cmd:
            events.append("run3_start")
            return 0
        events.append("run2_start")
        return 0

    monkeypatch.setattr(hr, "run_grouped", fake_run_grouped)

    # Seed mark for v1 so run1 takes LOCK_SH directly without preparing
    rules_v1 = hr.ProjectRules(True, ["linux"], "", "npm ci v1", [])
    key1, mark_path = hr._prepare_key_and_mark(host, "proj", str(tmp_path), rules_v1)
    marks[mark_path] = key1
    rules_v2 = hr.ProjectRules(True, ["linux"], "", "npm ci v2", [])

    t1 = threading.Thread(
        target=hr._run_on_synced,
        args=(host, "proj", str(tmp_path), ".", ["run1"], rules_v1),
        kwargs={"run": fake_run, "base": tmp_path},
    )
    t1.start()
    assert run1_inside.wait(timeout=5)

    # Run 2 wants v2 prepare -> must block on LOCK_EX until run1 exits LOCK_SH
    t2 = threading.Thread(
        target=hr._run_on_synced,
        args=(host, "proj", str(tmp_path), ".", ["run2"], rules_v2),
        kwargs={"run": fake_run, "base": tmp_path},
    )
    t2.start()
    assert not prep2_inside.wait(timeout=0.3), "prepare started while run1 still held the copy!"

    # Let run1 finish -> prep2 acquires LOCK_EX and enters prepare
    release_run1.set()
    t1.join(timeout=5)
    assert prep2_inside.wait(timeout=5)

    # Run 3 arrives while prep2 holds LOCK_EX -> must block on LOCK_SH until prep2 finishes
    t3 = threading.Thread(
        target=hr._run_on_synced,
        args=(host, "proj", str(tmp_path), ".", ["run3"], rules_v2),
        kwargs={"run": fake_run, "base": tmp_path},
    )
    t3.start()
    time.sleep(0.3)
    assert "run3_start" not in events, "run3 started while prep2 still held LOCK_EX!"

    release_prep2.set()
    t2.join(timeout=5)
    t3.join(timeout=5)
    assert events.index("run1_end") < events.index("prep2_start")
    assert events.index("prep2_end") < events.index("run3_start")
    assert events.index("prep2_end") < events.index("run2_start")


def test_b421_two_simultaneous_fresh_runs_prepare_only_once(tmp_path, monkeypatch):
    """AC (B-421 second case): two runs of one fresh copy starting simultaneously
    serialize on LOCK_EX and run prepare only once."""
    import threading

    _registered_as(monkeypatch, "proj")
    host = hr.Host(name="mini", ssh="mini-ssh", root=str(tmp_path / "offload"), platform="linux")
    monkeypatch.setattr(hr, "sync", lambda *a, **k: None)

    marks: dict[str, str] = {}
    marks_lock = threading.Lock()
    barrier = threading.Barrier(2)
    prep_count = 0
    run_count = 0
    count_lock = threading.Lock()

    def fake_run(argv, **kw):
        cmd = argv[-1]
        with marks_lock:
            if cmd.startswith("cat "):
                path = cmd.split()[1].strip("'")
                val = marks.get(path)
                return subprocess.CompletedProcess(argv, 0 if val is not None else 1, val or "", "")
            if cmd.startswith("rm -f "):
                marks.pop(cmd.split()[2].strip("'"), None)
                return subprocess.CompletedProcess(argv, 0, "", "")
            if "printf %s" in cmd:
                key = cmd.split("printf %s ")[1].split(" >")[0].strip("'")
                marks[cmd.split("> ")[-1].strip("'")] = key
                return subprocess.CompletedProcess(argv, 0, "", "")
        return subprocess.CompletedProcess(argv, 0, "", "")

    def fake_run_grouped(host_, tag, cmd, **kw):
        nonlocal prep_count, run_count
        if tag.endswith("-prepare"):
            time.sleep(0.15)
            with count_lock:
                prep_count += 1
            return 0
        with count_lock:
            run_count += 1
        return 0

    monkeypatch.setattr(hr, "run_grouped", fake_run_grouped)
    rules = hr.ProjectRules(True, ["linux"], "", "npm ci", [])
    results = []

    def worker(label):
        barrier.wait(timeout=5)
        rc = hr._run_on_synced(host, "proj", str(tmp_path), ".", [label], rules,
                               run=fake_run, base=tmp_path)
        results.append(rc)

    threads = [threading.Thread(target=worker, args=(f"test-{i}",)) for i in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10)

    assert results == [0, 0]
    assert prep_count == 1, f"expected 1 prepare for two simultaneous fresh runs, got {prep_count}"
    assert run_count == 2


def test_b421_ledger_records_tree_name_for_worktree(tmp_path, monkeypatch):
    """AC (B-421): ledger entries record the specific tree name (not only the project)."""
    main, wt, registry = _repo_with_outside_worktree(tmp_path)
    orig_tree_name = hr.tree_name
    monkeypatch.setattr(hr, "project_name", lambda root, reg=None: "the-project")
    monkeypatch.setattr(hr, "tree_name", lambda proj, root, reg=None: orig_tree_name(proj, root, registry))

    host = hr.Host(name="mini", ssh="x")
    slot = hr.take_slot(tmp_path / "hosts" / "mini", 1)
    code = hr.run_heavy(
        ["pytest"], cwd=str(wt), get=cfg(), base=tmp_path,
        decide_fn=lambda **k: hr.Decision("host", why="prefer remote", slot=slot, host=host),
        remote=lambda *a, **k: 0,
    )
    assert code == 0
    [entry] = [json.loads(l) for l in (tmp_path / "ledger.jsonl").read_text().splitlines()]
    assert entry["project"] == "the-project"
    assert entry["tree"].startswith("the-project--") and entry["tree"] != "the-project"


def test_b421_lockfile_edit_while_waiting_for_prepare_lock_resyncs_before_prepare(tmp_path, monkeypatch):
    """CRITICAL fix from review: if the local lockfile changes while a run waits for LOCK_EX,
    sync() must run again under LOCK_EX before prepare() so the host copy matches the new key."""
    import threading

    _registered_as(monkeypatch, "proj")
    host = hr.Host(name="mini", ssh="mini-ssh", root=str(tmp_path / "offload"), platform="linux")
    lockfile = tmp_path / "package-lock.json"
    lockfile.write_text("v1")
    host_lockfile_content = {"value": ""}
    marks: dict[str, str] = {}
    run1_inside = threading.Event()
    release_run1 = threading.Event()
    run2_waiting_ex = threading.Event()
    prepared_with: list[str] = []

    orig_acquire = hr._acquire_copy_lock

    def hooked_acquire(fh, mode, host_, rdir, what):
        if mode == fcntl.LOCK_EX and "active runs" in what:
            run2_waiting_ex.set()
        return orig_acquire(fh, mode, host_, rdir, what)

    def fake_sync(host_, project_, root_, run=None):
        host_lockfile_content["value"] = (Path(root_) / "package-lock.json").read_text()

    def fake_run(argv, **kw):
        cmd = argv[-1]
        if cmd.startswith("cat "):
            path = cmd.split()[1].strip("'")
            val = marks.get(path)
            return subprocess.CompletedProcess(argv, 0 if val is not None else 1, val or "", "")
        if cmd.startswith("rm -f "):
            marks.pop(cmd.split()[2].strip("'"), None)
            return subprocess.CompletedProcess(argv, 0, "", "")
        if "printf %s" in cmd:
            key = cmd.split("printf %s ")[1].split(" >")[0].strip("'")
            marks[cmd.split("> ")[-1].strip("'")] = key
            return subprocess.CompletedProcess(argv, 0, "", "")
        return subprocess.CompletedProcess(argv, 0, "", "")

    def fake_run_grouped(host_, tag, cmd, **kw):
        if tag.endswith("-prepare"):
            prepared_with.append(host_lockfile_content["value"])
            return 0
        if "run1" in cmd:
            run1_inside.set()
            assert release_run1.wait(timeout=10)
        return 0

    monkeypatch.setattr(hr, "_acquire_copy_lock", hooked_acquire)
    monkeypatch.setattr(hr, "sync", fake_sync)
    monkeypatch.setattr(hr, "run_grouped", fake_run_grouped)

    rules = hr.ProjectRules(True, ["linux"], "", "npm ci", ["package-lock.json"])
    key_v1, mark_path = hr._prepare_key_and_mark(host, "proj", str(tmp_path), rules)
    marks[mark_path] = key_v1

    t1 = threading.Thread(
        target=hr._run_on_synced,
        args=(host, "proj", str(tmp_path), ".", ["run1"], rules),
        kwargs={"run": fake_run, "base": tmp_path},
    )
    t1.start()
    assert run1_inside.wait(timeout=5)

    # Local lockfile changes to v2 -> run2 needs prepare, blocks on LOCK_EX behind run1
    lockfile.write_text("v2")
    t2 = threading.Thread(
        target=hr._run_on_synced,
        args=(host, "proj", str(tmp_path), ".", ["run2"], rules),
        kwargs={"run": fake_run, "base": tmp_path},
    )
    t2.start()
    assert run2_waiting_ex.wait(timeout=5)
    # Lockfile edits AGAIN to v3 while run2 is waiting on LOCK_EX!
    lockfile.write_text("v3")
    release_run1.set()
    t1.join(timeout=5)
    t2.join(timeout=5)

    assert prepared_with == ["v3"], f"prepare installed stale host copy: {prepared_with}"
    key_v3, _ = hr._prepare_key_and_mark(host, "proj", str(tmp_path), rules)
    assert marks[mark_path] == key_v3


def test_b421_lockfile_edit_during_sync_resyncs_so_mark_matches_host_copy(tmp_path, monkeypatch):
    """CRITICAL fix: if a lockfile is edited mid-sync, _sync_with_lock_hash re-syncs
    so prepare never writes a v2 mark for v1 files on the host."""
    _registered_as(monkeypatch, "proj")
    host = hr.Host(name="mini", ssh="mini-ssh", root=str(tmp_path / "offload"), platform="linux")
    lockfile = tmp_path / "package-lock.json"
    lockfile.write_text("v1")
    host_copy = {"value": ""}
    marks: dict[str, str] = {}
    sync_calls = 0

    def fake_sync(host_, project_, root_, run=None):
        nonlocal sync_calls
        sync_calls += 1
        host_copy["value"] = lockfile.read_text()
        if sync_calls == 2:
            # First sync under LOCK_EX copied v1, then local lockfile mutated to v2 mid-sync!
            lockfile.write_text("v2")

    def fake_run(argv, **kw):
        cmd = argv[-1]
        if cmd.startswith("cat "):
            val = marks.get(cmd.split()[1].strip("'"))
            return subprocess.CompletedProcess(argv, 0 if val is not None else 1, val or "", "")
        if cmd.startswith("rm -f "):
            marks.pop(cmd.split()[2].strip("'"), None)
            return subprocess.CompletedProcess(argv, 0, "", "")
        if "printf %s" in cmd:
            key = cmd.split("printf %s ")[1].split(" >")[0].strip("'")
            marks[cmd.split("> ")[-1].strip("'")] = key
            return subprocess.CompletedProcess(argv, 0, "", "")
        return subprocess.CompletedProcess(argv, 0, "", "")

    prepared_with: list[str] = []
    monkeypatch.setattr(hr, "sync", fake_sync)
    monkeypatch.setattr(
        hr, "run_grouped",
        lambda host_, tag, cmd, **kw: (prepared_with.append(host_copy["value"]) if tag.endswith("-prepare") else None) or 0,
    )
    rules = hr.ProjectRules(True, ["linux"], "", "npm ci", ["package-lock.json"])
    assert hr._run_on_synced(host, "proj", str(tmp_path), ".", ["pytest"], rules, run=fake_run, base=tmp_path) == 0
    assert prepared_with == ["v2"]
    key_v2, mark_path = hr._prepare_key_and_mark(host, "proj", str(tmp_path), rules)
    assert marks[mark_path] == key_v2


def test_b421_second_fresh_run_runs_concurrently_without_waiting_on_first_runs_tests(tmp_path, monkeypatch):
    """WARNING fix: when two fresh runs start together, the second run re-checks the mark under
    LOCK_SH after the first finishes preparing and runs concurrently with the first run's tests."""
    import threading

    _registered_as(monkeypatch, "proj")
    host = hr.Host(name="mini", ssh="mini-ssh", root=str(tmp_path / "offload"), platform="linux")
    monkeypatch.setattr(hr, "sync", lambda *a, **k: None)

    marks: dict[str, str] = {}
    marks_lock = threading.Lock()
    both_missed = threading.Barrier(2, timeout=5)
    both_testing = threading.Barrier(2, timeout=5)
    seen = threading.local()
    prep_count = 0

    def fake_run(argv, **kw):
        cmd = argv[-1]
        first = cmd.startswith("cat ") and not getattr(seen, "done", False)
        with marks_lock:
            if cmd.startswith("cat "):
                val = marks.get(cmd.split()[1].strip("'"))
                res = subprocess.CompletedProcess(argv, 0 if val is not None else 1, val or "", "")
            elif cmd.startswith("rm -f "):
                marks.pop(cmd.split()[2].strip("'"), None)
                res = subprocess.CompletedProcess(argv, 0, "", "")
            elif "printf %s" in cmd:
                key = cmd.split("printf %s ")[1].split(" >")[0].strip("'")
                marks[cmd.split("> ")[-1].strip("'")] = key
                res = subprocess.CompletedProcess(argv, 0, "", "")
            else:
                res = subprocess.CompletedProcess(argv, 0, "", "")
        if first:
            seen.done = True
            # Force BOTH threads to observe the missing mark under LOCK_SH and enter the slow path
            both_missed.wait()
        return res

    def fake_run_grouped(host_, tag, cmd, **kw):
        nonlocal prep_count
        if tag.endswith("-prepare"):
            prep_count += 1
            time.sleep(0.05)
            return 0
        # If run 2 blocked on LOCK_EX behind run 1's test suite, this barrier would deadlock/timeout!
        both_testing.wait()
        return 0

    monkeypatch.setattr(hr, "run_grouped", fake_run_grouped)
    rules = hr.ProjectRules(True, ["linux"], "", "npm ci", [])
    results = []
    threads = [
        threading.Thread(
            target=lambda i=i: results.append(
                hr._run_on_synced(host, "proj", str(tmp_path), ".", [f"t{i}"], rules, run=fake_run, base=tmp_path)
            )
        )
        for i in range(2)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10)
    assert results == [0, 0] and prep_count == 1


def test_b421_failed_prepare_releases_lock_mark_write_fails_and_retries_fail_closed(tmp_path, monkeypatch):
    """A failed prepare releases LOCK_EX, a failing mark write raises TransportError, and
    if the mark never stabilizes after 3 attempts, _run_on_synced fails closed with PrepareError."""
    _registered_as(monkeypatch, "proj")
    host = hr.Host(name="mini", ssh="mini-ssh", root=str(tmp_path / "offload"), platform="linux")
    monkeypatch.setattr(hr, "sync", lambda *a, **k: None)
    ok_run = lambda *a, **k: subprocess.CompletedProcess(a, 0, "", "")
    rules = hr.ProjectRules(True, ["linux"], "", "npm ci", [])

    # 1. Failing prepare raises PrepareError and releases LOCK_EX
    monkeypatch.setattr(hr, "run_grouped", lambda *a, **k: 17)
    with pytest.raises(hr.PrepareError) as exc_info:
        hr._run_on_synced(host, "proj", str(tmp_path), ".", ["pytest"], rules, run=ok_run, base=tmp_path)
    assert exc_info.value.exit_code == 17
    lock_file = hr.copy_lock_path(host, hr.remote_dir(host, "proj", str(tmp_path)), base=tmp_path)
    with open(lock_file, "r+") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        fcntl.flock(fh, fcntl.LOCK_UN)

    # 2. Mark-write failure raises TransportError
    def fail_mark_write(argv, **kw):
        cmd = argv[-1]
        if "printf %s" in cmd:
            return subprocess.CompletedProcess(argv, 1, "", "disk full")
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(hr, "run_grouped", lambda *a, **k: 0)
    with pytest.raises(hr.TransportError, match="could not record the prepare mark"):
        hr.prepare(host, "proj", str(tmp_path), rules, run=fail_mark_write)

    # 3. Mark keeps disappearing after every prepare -> fails closed with PrepareError after 3 attempts
    prep_calls = 0

    def succeed_without_mark(host_, tag, cmd, **kw):
        nonlocal prep_calls
        if tag.endswith("-prepare"):
            prep_calls += 1
            return 0
        raise AssertionError("must not execute test command when prepare mark does not match")

    monkeypatch.setattr(hr, "run_grouped", succeed_without_mark)
    with pytest.raises(hr.PrepareError, match="still did not match"):
        hr._run_on_synced(host, "proj", str(tmp_path), ".", ["pytest"], rules, run=ok_run, base=tmp_path)
    assert prep_calls == 3


# --------------------------------------------------------------------------- B-420 & B-412 (detached children + pending stops)

@pytest.mark.skipif(not os.path.isdir("/proc"), reason="Linux /proc environ tagging")
def test_b420_detached_child_left_behind_by_finished_run_is_killed(tmp_path, monkeypatch):
    """AC (B-420): a finished run that spawned a setsid-detached child (even one ignoring
    SIGTERM) ends with that child killed, preserves its exit code, and clears RUN_GROUPS."""
    _registered_as(monkeypatch, "proj")
    host, popen, run = _fake_host(tmp_path)
    monkeypatch.setattr(hr, "sync", lambda *a, **k: None)
    (tmp_path / "offload" / "proj").mkdir(parents=True)
    pidf = tmp_path / "detached.pid"
    # Spawn a detached (new session + pgid) stubborn child ignoring SIGTERM, record its pid, then exit 7.
    cmd = (
        f"setsid bash -c 'trap \"\" TERM; echo $$ > {pidf}; exec sleep 60' </dev/null >/dev/null 2>&1 & "
        f"for i in $(seq 1 50); do [ -s {pidf} ] && break; sleep 0.02; done; exit 7"
    )
    rules = hr.ProjectRules(True, ["linux"], "", "", [])
    code = hr.run_remote(host, "proj", str(tmp_path), ".", [cmd], rules, run=run, popen=popen, limit=30)
    assert code == 7
    child_pid = _read_pid(pidf)
    assert _wait_gone(child_pid), f"detached child {child_pid} survived after run finished"
    assert list((tmp_path / "offload" / hr.RUN_GROUPS).iterdir()) == []


@pytest.mark.skipif(not os.path.isdir("/proc"), reason="Linux /proc environ tagging")
def test_b420_detached_child_is_killed_when_run_is_stopped_at_limit(tmp_path, monkeypatch):
    """AC (B-420): a run stopped on timeout kills BOTH its process group AND any setsid-detached
    child carrying SET_HEAVY_RUN_TAG."""
    _registered_as(monkeypatch, "proj")
    host, popen, run = _fake_host(tmp_path)
    monkeypatch.setattr(hr, "sync", lambda *a, **k: None)
    monkeypatch.setattr(hr, "STOP_GRACE_S", 1)
    (tmp_path / "offload" / "proj").mkdir(parents=True)
    pidf = tmp_path / "detached_timeout.pid"
    cmd = (
        f"setsid bash -c 'trap \"\" TERM; echo $$ > {pidf}; exec sleep 60' </dev/null >/dev/null 2>&1 & "
        f"for i in $(seq 1 50); do [ -s {pidf} ] && break; sleep 0.02; done; sleep 60"
    )
    rules = hr.ProjectRules(True, ["linux"], "", "", [])
    code = hr.run_remote(host, "proj", str(tmp_path), ".", [cmd], rules, run=run, popen=popen, limit=2)
    assert code == hr.EXIT_TIMEOUT
    child_pid = _read_pid(pidf)
    assert _wait_gone(child_pid), f"detached child {child_pid} survived timeout stop"
    assert list((tmp_path / "offload" / hr.RUN_GROUPS).iterdir()) == []


def test_b420_clean_exit_does_not_wait_out_cleanup_grace(tmp_path):
    """WARNING fix: `_scan_alive` runs in the current shell and filters out exited `ps`/`grep`
    subprocesses via `kill -0`, so a clean exit returns immediately rather than waiting out grace."""
    host, popen, _ = _fake_host(tmp_path)
    tag = hr.run_tag("proj")
    t0 = time.monotonic()
    proc = popen(hr._ssh(host, hr.grouped_command(host, tag, "exit 0", cleanup_grace=10.0)))
    assert proc.wait(timeout=10) == 0
    elapsed = time.monotonic() - t0
    assert elapsed < 3.0, f"clean exit waited {elapsed:.2f}s (subshell self-detection?)"


def test_b412_unreachable_stop_is_recorded_and_swept_by_next_run(tmp_path, monkeypatch):
    """AC (B-412 / B-420): when stop_remote cannot reach the host, it records a pending stop;
    the next run reaching that host sweeps it and kills BOTH the non-detached group worker AND
    (on Linux with /proc) any setsid-detached child before teardown."""
    _registered_as(monkeypatch, "proj")
    host, popen, run = _fake_host(tmp_path)
    monkeypatch.setattr(hr, "sync", lambda *a, **k: None)
    monkeypatch.setattr(hr, "STOP_GRACE_S", 1)
    (tmp_path / "offload" / "proj").mkdir(parents=True)
    group_pidf = tmp_path / "group_worker.pid"
    detached_pidf = tmp_path / "detached_worker.pid"
    tag = hr.run_tag("proj")
    detached_part = (
        f"setsid bash -c 'trap \"\" TERM; echo $$ > {detached_pidf}; exec sleep 60' </dev/null >/dev/null 2>&1 & "
        f"for i in $(seq 1 50); do [ -s {detached_pidf} ] && break; sleep 0.02; done; "
        if os.path.isdir("/proc") else ""
    )
    # Start the in-group worker with SET_HEAVY_RUN_TAG unset so ONLY the verified group signal
    # `-$g` can reach it (proving verify_group + group kill, independent of /proc tag scanning).
    cmd = (
        f"{detached_part}"
        f"{{ env -u SET_HEAVY_RUN_TAG bash -c 'trap \"\" TERM; echo $$ > {group_pidf}; exec sleep 60' & }}; wait"
    )
    proc = popen(hr._ssh(host, hr.grouped_command(host, tag, cmd)))
    try:
        group_pid = _read_pid(group_pidf)
        detached_pid = _read_pid(detached_pidf) if os.path.isdir("/proc") else None
        # First stop attempt fails because host is unreachable (SSH 255)
        fail_run = lambda *a, **k: subprocess.CompletedProcess(a, 255, "", "")
        assert hr.stop_remote(host, tag, run=fail_run, grace=0) is False
        pending = list(hr._pending_stops_dir().glob(f"{host.name}--*"))
        assert len(pending) == 1
        os.kill(group_pid, 0)
        if detached_pid is not None:
            os.kill(detached_pid, 0)

        # Next run reaches the host -> sweep_pending_stops kills the recorded group AND detached child
        rules = hr.ProjectRules(True, ["linux"], "", "", [])
        assert hr.run_remote(host, "proj", str(tmp_path), ".", ["exit 0"], rules,
                             run=run, popen=popen, limit=30) == 0
        assert _wait_gone(group_pid), f"in-group worker {group_pid} survived pending-stop sweep"
        if detached_pid is not None:
            assert _wait_gone(detached_pid), f"detached worker {detached_pid} survived pending-stop sweep"
        assert proc.wait(timeout=5) is not None
        assert list(hr._pending_stops_dir().glob(f"{host.name}--*")) == []
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()


def test_b412_stale_pgid_mark_does_not_kill_unrelated_process_group(tmp_path):
    """CRITICAL fix: a delayed pending stop whose old mark points at a reused PGID belonging
    to an unrelated process group must NOT signal that unrelated group."""
    host, _, run = _fake_host(tmp_path)
    unrelated = subprocess.Popen(["sleep", "60"], start_new_session=True)
    try:
        unrelated_pgid = unrelated.pid
        tag = hr.run_tag("proj")
        groups_dir = tmp_path / "offload" / hr.RUN_GROUPS
        groups_dir.mkdir(parents=True)
        (groups_dir / tag).write_text(str(unrelated_pgid))

        hr._record_pending_stop(host, tag, base=tmp_path)
        hr.sweep_pending_stops(host, run=run, base=tmp_path)
        # Unrelated process MUST still be alive!
        os.kill(unrelated.pid, 0)
        assert unrelated.poll() is None
        assert not (groups_dir / tag).exists()
        assert list(hr._pending_stops_dir(tmp_path).glob(f"{host.name}--*")) == []
    finally:
        unrelated.kill()
        unrelated.wait()


def test_b412_high_load_host_still_sweeps_pending_stops_during_decision(tmp_path, monkeypatch):
    """WARNING fix: if a leftover runaway run pushes a host above max_load_per_core,
    `_host_decision` still sweeps pending stops as soon as the host answers the probe."""
    swept = []
    monkeypatch.setattr(hr, "sweep_pending_stops", lambda host, base=None, **k: swept.append((host.name, base)))
    d = decide(
        tmp_path,
        cfg(prefer="remote", hosts=[HOST], offload="true", platforms="darwin"),
        probe=lambda h: 9.5,  # way above max_load_per_core -> host rejected for load
    )
    assert d.where == "wait"
    assert swept == [("mini", tmp_path)]


def test_b420_corrupt_pending_stop_tag_is_rejected_and_removed(tmp_path):
    """A corrupted pending-stop record with shell metacharacters or missing prefix must never run."""
    host = hr.Host(name="mini", ssh="x")
    d = hr._pending_stops_dir(tmp_path)
    d.mkdir(parents=True)
    bad1 = d / "mini--bad1"
    bad2 = d / "mini--bad2"
    bad1.write_text(json.dumps({"host": "mini", "tag": "bad; touch /tmp/pwn"}))
    bad2.write_text(json.dumps({"host": "mini", "tag": ".."}))
    called = []
    hr.sweep_pending_stops(host, run=lambda *a, **k: called.append(a), base=tmp_path)
    assert called == []
    assert not bad1.exists() and not bad2.exists()


def test_b412_sweep_stops_at_first_unreachable_failure(tmp_path):
    """SUGGESTION fix: if the host is still unreachable, sweep_pending_stops stops after the
    first failure instead of burning SSH timeouts on every queued record."""
    host = hr.Host(name="mini", ssh="x")
    hr._record_pending_stop(host, "set-heavy-proj-1-1", base=tmp_path)
    hr._record_pending_stop(host, "set-heavy-proj-2-2", base=tmp_path)
    attempts = []

    def fail_run(argv, **kw):
        attempts.append(argv)
        return subprocess.CompletedProcess(argv, 255, "", "")

    hr.sweep_pending_stops(host, run=fail_run, base=tmp_path)
    assert len(attempts) == 1
    assert len(list(hr._pending_stops_dir(tmp_path).glob(f"{host.name}--*"))) == 2


# --------------------------------------------------------------------------- B-371, B-369, B-372

@pytest.mark.skipif(not shutil.which("rsync"), reason="rsync not installed")
def test_b371_ignored_files_in_submodule_and_nested_repo_are_not_synced(tmp_path):
    """B-371: sync must exclude ignored files inside both submodules (.git file) and nested
    git repositories (.git directory), while keeping tracked/non-ignored files there."""
    src, dst = tmp_path / "src", tmp_path / "dst"
    sub_origin = tmp_path / "sub_origin"
    sub_origin.mkdir()
    _git("init", "-q", cwd=sub_origin)
    (sub_origin / ".gitignore").write_text(".env\nsecrets/\n")
    (sub_origin / "lib.py").write_text("ok = 1\n")
    _git("add", "-A", cwd=sub_origin)
    _git("commit", "-qm", "sub init", cwd=sub_origin)

    src.mkdir()
    _git("init", "-q", cwd=src)
    (src / ".gitignore").write_text("outer_ignored/\n")
    (src / "root.txt").write_text("root\n")
    _git("add", "-A", cwd=src)
    _git("commit", "-qm", "root init", cwd=src)
    _git("-c", "protocol.file.allow=always", "submodule", "-q", "add", str(sub_origin), "sub", cwd=src)
    _git("commit", "-qm", "add submodule", cwd=src)
    assert (src / "sub" / ".git").is_file()
    (src / "sub" / ".env").write_text("SUB_SECRET=1\n")
    (src / "sub" / "secrets").mkdir()
    (src / "sub" / "secrets" / "tok").write_text("x\n")

    # Nested untracked git repository (.git directory)
    nested = src / "nested"
    nested.mkdir()
    _git("init", "-q", cwd=nested)
    (nested / ".gitignore").write_text(".env\n")
    (nested / "app.py").write_text("nested = 1\n")
    _git("add", "-A", cwd=nested)
    _git("commit", "-qm", "nested init", cwd=nested)
    (nested / ".env").write_text("NESTED_SECRET=1\n")

    # Outer-ignored directory containing a broken .git dir (must be pruned, never fail)
    outer_ig = src / "outer_ignored"
    (outer_ig / ".git").mkdir(parents=True)
    (outer_ig / ".env").write_text("OUTER_IGNORED=1\n")

    excludes = tmp_path / "ex.txt"
    excludes.write_text("\n".join(hr.ignored_list(str(src))) + "\n", newline="")
    subprocess.run(
        ["rsync", "-a", "--exclude=/.git", f"--exclude-from={excludes}", f"{src}/", f"{dst}/"],
        check=True,
    )
    assert (dst / "root.txt").is_file()
    assert (dst / "sub" / "lib.py").is_file()
    assert (dst / "nested" / "app.py").is_file()
    assert not (dst / "sub" / ".env").exists()
    assert not (dst / "sub" / "secrets").exists()
    assert not (dst / "nested" / ".env").exists()
    assert not (dst / "outer_ignored").exists()


def test_b369_missing_or_emptied_prepared_outputs_retrigger_prepare(tmp_path, monkeypatch):
    """B-369: with a matching prepare mark, removing or emptying a recorded install directory
    must cause the next prepare / _run_on_synced to re-run prepare."""
    _registered_as(monkeypatch, "proj")
    host, popen, run = _fake_host(tmp_path)
    rdir = Path(hr.remote_dir(host, "proj", str(tmp_path)))
    rdir.mkdir(parents=True)
    rules = hr.ProjectRules(True, ["linux"], "", "mkdir -p node_modules web/node_modules && touch node_modules/ok web/node_modules/ok", [])
    prep_calls = []

    def fake_run_grouped(host_, tag, cmd, **kw):
        if tag.endswith("-prepare"):
            prep_calls.append(tag)
            (rdir / "node_modules").mkdir(parents=True, exist_ok=True)
            (rdir / "node_modules" / "pkg").write_text("installed")
            (rdir / "web" / "node_modules").mkdir(parents=True, exist_ok=True)
            (rdir / "web" / "node_modules" / "pkg").write_text("installed")
            return 0
        return 0

    monkeypatch.setattr(hr, "run_grouped", fake_run_grouped)
    monkeypatch.setattr(hr, "sync", lambda *a, **k: None)

    # First run prepares and records .dirs manifest
    assert hr.prepare(host, "proj", str(tmp_path), rules, run=run, popen=popen) is True
    assert len(prep_calls) == 1
    # Second run with files intact skips prepare
    assert hr.prepare(host, "proj", str(tmp_path), rules, run=run, popen=popen) is False
    assert len(prep_calls) == 1
    # Removing node_modules while keeping the matching mark forces re-prepare
    shutil.rmtree(rdir / "node_modules")
    assert hr.prepare(host, "proj", str(tmp_path), rules, run=run, popen=popen) is True
    assert len(prep_calls) == 2
    assert (rdir / "node_modules" / "pkg").is_file()
    # Emptying nested web/node_modules also triggers re-prepare via _run_on_synced
    (rdir / "web" / "node_modules" / "pkg").unlink()
    rc = hr._run_on_synced(host, "proj", str(tmp_path), ".", ["echo ok"], rules,
                           run=run, popen=popen, base=tmp_path)
    assert rc == 0
    assert len(prep_calls) == 3
    assert (rdir / "web" / "node_modules" / "pkg").is_file()


def test_b369_legacy_mark_without_dirs_manifest_prepares_once_then_skips(tmp_path, monkeypatch):
    """B-369: a legacy prepare mark written before .dirs existed re-prepares once to build the
    manifest, and a prepare producing no INSTALL_DIRS does not loop on subsequent runs."""
    _registered_as(monkeypatch, "proj")
    host, popen, run = _fake_host(tmp_path)
    rdir = Path(hr.remote_dir(host, "proj", str(tmp_path)))
    rdir.mkdir(parents=True)
    rules = hr.ProjectRules(True, ["linux"], "", "true", [])
    key, mark = hr._prepare_key_and_mark(host, "proj", str(tmp_path), rules)
    Path(mark).parent.mkdir(parents=True, exist_ok=True)
    Path(mark).write_text(key)  # legacy v1 mark, no .dirs file

    prep_calls = []
    monkeypatch.setattr(hr, "run_grouped", lambda *a, **k: prep_calls.append(1) or 0)

    assert hr.prepare(host, "proj", str(tmp_path), rules, run=run, popen=popen) is True
    assert len(prep_calls) == 1
    assert Path(hr._prepare_dirs_mark(mark)).is_file()
    assert hr.prepare(host, "proj", str(tmp_path), rules, run=run, popen=popen) is False
    assert len(prep_calls) == 1


def test_b372_ledger_records_tree_and_host_dir_on_remote_and_prepare_failure(tmp_path, monkeypatch):
    """B-372: remote run ledger entries record both tree and host_dir."""
    main, wt, registry = _repo_with_outside_worktree(tmp_path)
    orig_tree_name = hr.tree_name
    monkeypatch.setattr(hr, "project_name", lambda root, reg=None: "the-project")
    monkeypatch.setattr(hr, "tree_name", lambda proj, root, reg=None: orig_tree_name(proj, root, registry))

    host = hr.Host(name="mini", ssh="x", root="set-offload")
    expected_rdir = hr.remote_dir(host, "the-project", str(wt))

    slot1 = hr.take_slot(tmp_path / "hosts" / "mini", 1)
    code1 = hr.run_heavy(
        ["pytest"], cwd=str(wt), get=cfg(), base=tmp_path,
        decide_fn=lambda **k: hr.Decision("host", why="prefer remote", slot=slot1, host=host),
        remote=lambda *a, **k: 0,
    )
    assert code1 == 0

    def fail_prepare(*a, **k):
        raise hr.PrepareError("prepare failed", exit_code=2)

    slot2 = hr.take_slot(tmp_path / "hosts" / "mini", 1)
    calls = iter([
        hr.Decision("host", why="prefer remote", slot=slot2, host=host),
        hr.Decision("local", why="fallback", slot=hr.take_slot(tmp_path / "local", 1)),
    ])
    code2 = hr.run_heavy(
        ["pytest"], cwd=str(wt), get=cfg(hosts=[{"name": "mini", "ssh": "x"}]), base=tmp_path,
        decide_fn=lambda **k: next(calls),
        remote=fail_prepare,
    )
    assert code2 == 2

    entries = [json.loads(l) for l in (tmp_path / "ledger.jsonl").read_text().splitlines()]
    assert len(entries) == 2
    for entry in entries:
        assert entry["tree"].startswith("the-project--")
        assert entry["host_dir"] == expected_rdir


def test_b369_empty_install_dir_sorting_last_does_not_fail_recording(tmp_path, monkeypatch):
    """CRITICAL review fix: an empty install dir that sorts last must not make the recording
    while-loop exit 1; only non-empty dirs are recorded and the mark is written."""
    _registered_as(monkeypatch, "proj")
    host, popen, run = _fake_host(tmp_path)
    rdir = Path(hr.remote_dir(host, "proj", str(tmp_path)))
    rdir.mkdir(parents=True)
    rules = hr.ProjectRules(True, ["linux"], "", "npm ci", [])

    def fake_run_grouped(host_, tag, cmd, **kw):
        (rdir / "node_modules").mkdir(parents=True, exist_ok=True)
        (rdir / "node_modules" / "pkg").write_text("installed")
        (rdir / "web" / "node_modules").mkdir(parents=True, exist_ok=True)  # empty, sorts last
        return 0

    monkeypatch.setattr(hr, "run_grouped", fake_run_grouped)
    assert hr.prepare(host, "proj", str(tmp_path), rules, run=run, popen=popen) is True
    _, mark = hr._prepare_key_and_mark(host, "proj", str(tmp_path), rules)
    assert Path(mark).is_file()
    assert Path(hr._prepare_dirs_mark(mark)).read_text().splitlines() == ["node_modules"]
    assert hr.prepare(host, "proj", str(tmp_path), rules, run=run, popen=popen) is False


def test_b371_broken_nested_git_fails_closed_naming_directory(tmp_path):
    """WARNING review fix: a stale/broken nested .git file inside a non-ignored directory fails
    closed with TransportError naming its relative path."""
    src = tmp_path / "src"
    src.mkdir()
    _git("init", "-q", cwd=src)
    (src / "root.txt").write_text("ok\n")
    _git("add", "-A", cwd=src)
    _git("commit", "-qm", "init", cwd=src)
    broken = src / "packages" / "stale"
    broken.mkdir(parents=True)
    (broken / ".git").write_text("gitdir: /nonexistent/worktree/gitdir\n")

    with pytest.raises(hr.TransportError, match="packages/stale"):
        hr.ignored_list(str(src))


def test_b369_ssh_drop_checking_outputs_raises_and_failed_record_writes_no_mark(tmp_path, monkeypatch):
    """Exit 255 checking prepared outputs raises TransportError, and a failed recording step
    raises TransportError without writing the prepare mark."""
    _registered_as(monkeypatch, "proj")
    host = hr.Host(name="mini", ssh="x", root=str(tmp_path / "offload"))
    rules = hr.ProjectRules(True, ["linux"], "", "npm ci", [])
    key, mark = hr._prepare_key_and_mark(host, "proj", str(tmp_path), rules)

    def drop_run(argv, **kw):
        return subprocess.CompletedProcess(argv, 255, "", "")

    with pytest.raises(hr.TransportError, match="lost connection"):
        hr._prepared_outputs_present(host, hr.remote_dir(host, "proj", str(tmp_path)), mark, run=drop_run)

    wrote_mark = []

    def fail_record_run(argv, **kw):
        cmd = argv[-1]
        if cmd.startswith("cat "):
            return subprocess.CompletedProcess(argv, 1, "", "")
        if cmd.startswith("rm -f "):
            return subprocess.CompletedProcess(argv, 0, "", "")
        if "printf %s" in cmd:
            wrote_mark.append(cmd)
            return subprocess.CompletedProcess(argv, 0, "", "")
        # The _record_prepare_outputs ssh call fails
        return subprocess.CompletedProcess(argv, 1, "", "")

    monkeypatch.setattr(hr, "run_grouped", lambda *a, **k: 0)
    with pytest.raises(hr.TransportError, match="could not record prepared output list"):
        hr.prepare(host, "proj", str(tmp_path), rules, run=fail_record_run)
    assert wrote_mark == []
    assert not Path(mark).exists()
