"""B-258: fleet agents start in one shared slice whose unit file bounds them together."""
import subprocess

import pytest

from set_orch import local_config
from set_orch.fleet.scopes import _systemd as sd


@pytest.fixture
def calls(tmp_path, monkeypatch):
    monkeypatch.delenv(local_config.env_key("fleet.agent_slice.enabled"), raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    seen = []
    monkeypatch.setattr(sd, "_systemctl", lambda *a, **k: seen.append(a) or subprocess.CompletedProcess(a, 0, "", ""))
    return seen


def test_the_unit_carries_the_owners_figures_by_default(calls):
    text = sd.slice_unit_text()
    for line in ("CPUQuota=2400%", "CPUWeight=50", "IOWeight=50", "MemoryHigh=22G"):
        assert line in text.splitlines()


def test_a_configured_value_replaces_the_default(calls, monkeypatch):
    monkeypatch.setenv(local_config.env_key("fleet.agent_slice.cpu_quota"), "1600%")
    assert "CPUQuota=1600%" in sd.slice_unit_text().splitlines()


def test_ensure_writes_once_and_reloads_only_on_change(calls):
    assert sd.ensure_agent_slice() == "app-setagents.slice"
    assert calls == [("daemon-reload",)]
    assert sd.ensure_agent_slice() == "app-setagents.slice"
    assert calls == [("daemon-reload",)]          # unchanged text: no second reload
    with open(sd.slice_unit_path()) as fh:
        assert "[Slice]" in fh.read()


def test_each_agent_gets_a_bound_of_its_own_in_the_same_reload(calls, tmp_path):
    """B-411. A drop-in for the name prefix: it reaches the scopes that already run."""
    sd.ensure_agent_slice()
    path = tmp_path / "systemd" / "user" / "set-agent-.scope.d" / "50-memory.conf"
    assert sd.limits_path() == str(path)
    assert path.read_text().splitlines()[-3:] == ["[Scope]", "MemoryMax=12G", "MemorySwapMax=4G"]
    assert calls == [("daemon-reload",)]


def test_a_changed_agent_bound_is_written_and_reloaded(calls, monkeypatch):
    sd.ensure_agent_slice()
    monkeypatch.setenv(local_config.env_key("fleet.agent_slice.agent_memory_max"), "infinity")
    sd.ensure_agent_slice()
    assert calls == [("daemon-reload",)] * 2
    with open(sd.limits_path()) as fh:
        assert "MemoryMax=infinity" in fh.read().splitlines()


def test_an_unwritable_agent_bound_keeps_the_shared_one(calls, tmp_path):
    (tmp_path / "systemd" / "user").mkdir(parents=True)
    (tmp_path / "systemd" / "user" / "set-agent-.scope.d").write_text("a file where the directory goes")
    assert sd.ensure_agent_slice() == "app-setagents.slice"


def test_a_failed_reload_is_tried_again(calls, monkeypatch):
    codes = [1, 0]
    monkeypatch.setattr(sd, "_systemctl", lambda *a, **k: subprocess.CompletedProcess(a, codes.pop(0), "", ""))
    assert sd.ensure_agent_slice() is None
    assert sd.ensure_agent_slice() == "app-setagents.slice" and codes == []
    assert sd.ensure_agent_slice() == "app-setagents.slice"          # and not a third time


def test_start_argv_names_the_slice(calls):
    assert sd._slice_args() == ["--slice=app-setagents.slice"]


def test_the_forked_childs_form_only_reads(calls):
    assert sd._slice_args(write=False) == []      # no unit file yet: start as before
    assert calls == []
    sd.prepare_start()
    assert sd._slice_args(write=False) == ["--slice=app-setagents.slice"]


def test_disabled_starts_without_a_slice(calls, monkeypatch):
    monkeypatch.setenv(local_config.env_key("fleet.agent_slice.enabled"), "false")
    assert sd.ensure_agent_slice() is None and sd._slice_args() == [] and sd._slice_args(write=False) == []
    assert calls == []


def test_a_failed_reload_starts_without_a_slice(tmp_path, monkeypatch):
    monkeypatch.delenv(local_config.env_key("fleet.agent_slice.enabled"), raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setattr(sd, "_systemctl", lambda *a, **k: subprocess.CompletedProcess(a, 1, "", "boom"))
    assert sd.ensure_agent_slice() is None
