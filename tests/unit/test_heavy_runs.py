"""Heavy runs — `set_orch.heavy_runs` (change offload-heavy-runs).

The decision is driven with an injected machine measurement and host probe; slots are real
`flock`ed files in a tmp tree, because a slot that a dead process frees by itself is the property
under test. The live checks (Mac mini over ssh, Docker) are recorded in the change, not here.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from set_orch import heavy_runs as hr

HOST = {"name": "mini", "ssh": "mini-ssh", "executor": "native", "platform": "darwin", "slots": 1}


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
                        sleep=sleep, local=local or (lambda argv, cpus: 0),
                        remote=remote or (lambda *a: 0), **kw)
    return code, out


def test_a_remote_exit_code_is_the_result_and_is_ledgered_without_text(tmp_path, capsys):
    """AC-13, AC-17."""
    host = hr.Host(name="mini", ssh="x")
    slot = hr.take_slot(tmp_path / "hosts" / "mini", 1)
    code, _ = _run(tmp_path, [hr.Decision("host", why="busy", slot=slot, host=host)], remote=lambda *a: 1)
    assert code == 1 and "running on mini" in capsys.readouterr().err
    [entry] = [json.loads(l) for l in (tmp_path / "ledger.jsonl").read_text().splitlines()]
    assert entry["where"] == "mini" and entry["exit"] == 1 and set(entry) == {"at", "project", "where", "wait_s", "run_s", "exit"}
    assert "npm" not in json.dumps(entry)
    assert hr.held_slots(tmp_path / "hosts" / "mini", 1) == 0


def test_a_failed_sync_falls_back_to_the_local_decision(tmp_path, capsys):
    """AC-14: never reported as a pass; the next decision is local-only."""
    host = hr.Host(name="mini", ssh="x")
    slot = hr.take_slot(tmp_path / "hosts" / "mini", 1)
    calls = []

    def boom(*a):
        raise hr.TransportError("rsync to mini failed (exit 12)")
    seq = [hr.Decision("host", why="busy", slot=slot, host=host)]
    local_slot = hr.take_slot(tmp_path / "local", 1)
    seq.append(hr.Decision("local", slot=local_slot))
    code, _ = _run(tmp_path, seq, remote=boom, local=lambda argv, cpus: calls.append("local") or 7)
    assert code == 7 and calls == ["local"]
    assert "offload to mini failed: rsync to mini failed" in capsys.readouterr().err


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


def test_the_gate_script_fails_open_on_bad_input():
    root = Path(hr.__file__).parents[2]
    res = subprocess.run([str(root / "bin" / "set-hook-heavy-run")], input="not json", text=True, capture_output=True)
    assert res.returncode == 0
