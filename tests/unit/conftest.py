"""Unit-test guards that must hold for the whole suite, not per file.

**No unit test may start a real agent session.** The work-cycle engine's `run` path spawns a
full agent session by design — that is the capability. A unit test that reaches it therefore
launches a real model run against a temporary tree, and it was measured doing exactly that:
two of them spawned live sessions and the suite hung for minutes until they were killed by
hand.

Per-file discipline is the wrong fix, because a file added later will not have it. The
fixture below is autouse and suite-wide: the default runner becomes one that FAILS the test,
naming what to do instead. A test that genuinely wants to drive the lifecycle installs its
own fake through `agent_runner`.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))


@pytest.fixture(autouse=True)
def _no_real_agent_sessions(monkeypatch):
    """Replace the engine's agent runner with one that refuses, for every unit test."""
    try:
        from set_workcycle import cli
    except Exception:  # pragma: no cover - the package may be absent in a partial checkout
        yield
        return

    def _refuse(prompt, cwd, **kwargs):
        raise AssertionError(
            "a unit test reached the agent-session runner. Unit tests must not spawn a real "
            "session: pass a fake through the `agent_runner` fixture, or use `--dry-run`."
        )

    monkeypatch.setattr(cli, "_AGENT_RUNNER", _refuse, raising=False)
    yield


@pytest.fixture(autouse=True)
def _no_real_agent_slice(monkeypatch):
    """No unit test may write the machine's agent slice unit or reload systemd (B-258).

    Measured 2026-11-28: the owner tests reached `scopes.prepare_start()`, which wrote
    `~/.config/systemd/user/app-setagents.slice` and ran `systemctl --user daemon-reload`.
    Tests of the slice itself re-enable it against their own XDG_CONFIG_HOME.
    """
    from set_orch import local_config
    monkeypatch.setenv(local_config.env_key("fleet.agent_slice.enabled"), "false")
    yield


@pytest.fixture(autouse=True)
def _no_real_memory_kills(monkeypatch):
    """No unit test reads this machine's journal for agents killed for memory (B-411)."""
    from set_orch.fleet import memory_kills
    monkeypatch.setattr(memory_kills, "recent", lambda **_: {})
    yield


@pytest.fixture(autouse=True)
def _desk_autostart_not_read_from_the_machine(monkeypatch):
    """No unit test reads the machine's `fleet_desk_autostart` switch.

    The switch is the owner's brake and is `off` on a machine where he set it; without this
    every test that expects a desk start would fail there and pass on a host with no config.
    Tests of the switch set the variable themselves.
    """
    from set_orch import local_config
    monkeypatch.setenv(local_config.env_key("fleet_desk_autostart"), "on")
    # The cap too: a machine set to 1 or 10 would change the below-cap and at-cap tests.
    monkeypatch.setenv(local_config.env_key("fleet_desk_autostart_max_per_hour"), "3")
    monkeypatch.setenv(local_config.env_key("fleet_desk_autostart_exempt"), "")
    yield


@pytest.fixture(autouse=True)
def _fleet_listing_caches_off(monkeypatch):
    """Unit tests read the fleet as it is: the listing's two caches are off unless a test turns one on."""
    from set_orch import local_config
    monkeypatch.setenv(local_config.env_key("fleet_listing_cache_s"), "0")
    monkeypatch.setenv(local_config.env_key("fleet_checkouts_cache_s"), "0")
    yield


@pytest.fixture(autouse=True)
def _no_real_relay_backfill(monkeypatch):
    """No unit test may pull in, or type into, the machine's real open questions.

    Measured 2026-11-24: a route test turned the relay on in a temporary config, the
    switch-on ran the real pull-in, and three carriers were started against the live
    machine's fleet terminals and relay state (`systemd-run` does not inherit the test's
    environment). Nothing was typed, by luck of timing. So for every unit test the reach
    into the machine is empty and the real launch refuses; a test drives the pull-in
    through its own `relay_backfill.World`.
    """
    try:
        from set_orch.fleet import relay_backfill as rb
    except Exception:  # pragma: no cover
        yield
        return

    def _refuse(job):
        raise AssertionError("a unit test reached the real relay-backfill carrier launch; "
                             "pass `launch` in a relay_backfill.World instead")

    monkeypatch.setattr(rb, "_fleet_agents", lambda: [])
    monkeypatch.setattr(rb, "_other_agents", lambda: [])
    monkeypatch.setattr(rb, "launch_carrier", _refuse)
    # Nor may a test read the machine's fleet labels for an agent opt-out.
    from set_orch.fleet import auto_answer as aa
    monkeypatch.setattr(aa, "label_of_session", lambda session_id, records=None: None)
    yield


@pytest.fixture
def agent_runner(monkeypatch):
    """Install a fake agent runner and return a recorder of what it was asked.

    Usage:  ``agent_runner(final_text='```json\\n{...}\\n```')``
    """
    from set_workcycle import cli
    from set_workcycle.runner import AgentRun

    calls: list[dict] = []

    def install(final_text: str = "", *, session_id: str = "sess-test", exit_code: int = 0,
                side_effect=None):
        """`side_effect(cwd)` stands in for the work a real unit would do — marking its
        checkboxes, editing files. Without it a fake unit *claims* completion while the tree
        shows nothing, which is a divergence rather than a run."""
        def fake(prompt, cwd, **kwargs):
            calls.append({"prompt": prompt, "cwd": str(cwd), **kwargs})
            if side_effect is not None:
                side_effect(Path(cwd))
            return AgentRun(session_id=session_id, final_text=final_text,
                            exit_code=exit_code, events=3)

        monkeypatch.setattr(cli, "_AGENT_RUNNER", fake, raising=False)
        return calls

    install.calls = calls  # type: ignore[attr-defined]
    return install


@pytest.fixture
def sock_dir(tmp_path):
    """A directory short enough to hold a unix domain socket.

    `tmp_path` cannot be used for one. A unix socket's path lives in `sun_path`,
    a fixed-size array in the kernel's `sockaddr_un` — 104 bytes on macOS, 108 on
    Linux — and pytest's per-test temporary directory is around 150 bytes on
    macOS before a filename is added:

        /private/var/folders/9t/7ywjplwd…/T/pytest-of-<user>/pytest-7/<test-name>0/

    Measured 2026-08-27: 14 of `test_fleet_ownerd.py`'s 36 tests failed with
    `OSError: AF_UNIX path too long` on macOS, and had failed identically for as
    long as the file has existed. The owner's own suite had never run on the
    platform, so nothing reported it.

    `tmp_path` is still requested, unused, so the fixture keeps pytest's
    per-test cleanup semantics visible to a reader who expects them here.
    """
    import shutil
    import tempfile

    # `/tmp` rather than the default: on macOS `TMPDIR` is the ~49-byte
    # per-session folder that makes `tmp_path` long in the first place.
    directory = Path(tempfile.mkdtemp(prefix="sock-", dir="/tmp"))
    try:
        yield directory
    finally:
        shutil.rmtree(directory, ignore_errors=True)


@pytest.fixture(autouse=True)
def _routes_not_read_from_the_machine(request, monkeypatch):
    """Every start, reader and verdict resolves a route. Read from the machine, a test's answer would depend on which
    CLIs and routing files the host has: measured 2026-12-25, 23 tests failed on a host without them and passed on
    another. `test_routing.py` builds its own machine and is left alone."""
    if request.module.__name__.rsplit(".", 1)[-1] != "test_routing":
        from _routing_machine import routable_machine
        routable_machine(monkeypatch)
