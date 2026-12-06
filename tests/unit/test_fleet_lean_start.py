"""Lean start: plugins and MCP servers switched off for fleet-started sessions.

The names are machine-local config; nothing in the code lists one.
"""

from __future__ import annotations

import asyncio
import json
import logging

import pytest

from set_orch import local_config
from set_orch.fleet import lean_start
from set_orch.fleet import mandate_delivery
from set_orch.fleet import owner as owner_mod
from set_orch.fleet import ownerd as ownerd_mod
from set_orch.fleet import scopes as scopes_mod
from set_orch.fleet.scopes import _systemd as scopes_backend
from set_orch.providers.resolver import LEVEL_DEFAULT, LaunchPlan

PLUGINS = lean_start.KEY_PLUGINS
SERVERS = lean_start.KEY_SERVERS


@pytest.fixture(autouse=True)
def _isolated_config(monkeypatch, tmp_path):
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    monkeypatch.setenv("SET_CONFIG_DIR", str(cfg))
    for key in (PLUGINS, SERVERS):
        monkeypatch.delenv(local_config.env_key(key), raising=False)
    monkeypatch.setattr(scopes_mod, "_backend", scopes_backend)
    return cfg


def _settings(args):
    assert args[0] == "--settings" and len(args) == 2
    return json.loads(args[1])


# -- parsing ----------------------------------------------------------------------------


def test_nothing_configured_yields_no_args():
    assert lean_start.launch_args(None) == []
    assert lean_start.launch_args("some-project") == []


def test_a_json_list_value():
    local_config.set_value(PLUGINS, ["example-plugin@synced", "other@synced"])
    assert _settings(lean_start.launch_args(None)) == {
        "enabledPlugins": {"example-plugin@synced": False, "other@synced": False}}


def test_a_comma_string_keeps_spaces_and_colons_inside_names():
    local_config.set_value(SERVERS, " claude.ai Example , plugin:x:y ,, ")
    assert _settings(lean_start.launch_args(None)) == {
        "deniedMcpServers": [{"serverName": "claude.ai Example"},
                             {"serverName": "plugin:x:y"}]}


def test_the_env_form_is_a_comma_string(monkeypatch):
    monkeypatch.setenv(local_config.env_key(PLUGINS), "a@synced,b@synced")
    assert list(_settings(lean_start.launch_args(None))["enabledPlugins"]) == [
        "a@synced", "b@synced"]


def test_duplicates_are_dropped_and_order_kept():
    local_config.set_value(PLUGINS, ["b@synced", "a@synced", " b@synced", "a@synced"])
    assert list(_settings(lean_start.launch_args(None))["enabledPlugins"]) == [
        "b@synced", "a@synced"]


def test_both_halves_together():
    local_config.set_value(PLUGINS, "a@synced")
    local_config.set_value(SERVERS, "claude.ai Example")
    assert _settings(lean_start.launch_args(None)) == {
        "enabledPlugins": {"a@synced": False},
        "deniedMcpServers": [{"serverName": "claude.ai Example"}]}


@pytest.mark.parametrize("value", ["", [], "  ,, ", "none", "NONE"])
def test_an_empty_value_yields_no_args(value):
    local_config.set_value(PLUGINS, value)
    assert lean_start.launch_args(None) == []


# -- project override -------------------------------------------------------------------


def test_a_project_value_beats_the_machine_value():
    local_config.set_value(PLUGINS, ["machine@synced"])
    local_config.set_value(PLUGINS, ["project@synced"], project="proj-a")
    assert list(_settings(lean_start.launch_args("proj-a"))["enabledPlugins"]) == ["project@synced"]
    assert list(_settings(lean_start.launch_args("proj-b"))["enabledPlugins"]) == ["machine@synced"]
    assert list(_settings(lean_start.launch_args(None))["enabledPlugins"]) == ["machine@synced"]


@pytest.mark.parametrize("keep_all", ["none", "None", [], ""])
def test_a_project_none_keeps_everything_despite_a_machine_list(keep_all):
    local_config.set_value(PLUGINS, ["machine@synced"])
    local_config.set_value(SERVERS, ["claude.ai Example"])
    local_config.set_value(PLUGINS, keep_all, project="proj-a")
    local_config.set_value(SERVERS, keep_all, project="proj-a")
    assert lean_start.launch_args("proj-a") == []
    assert lean_start.launch_args("proj-b") != []


# -- never raises -----------------------------------------------------------------------


@pytest.mark.parametrize("bad", [42, {"a": 1}, [1, 2], True, "[not json"])
def test_an_unparsable_value_yields_no_args_and_logs_no_value(bad, caplog):
    local_config.set_value(PLUGINS, bad)
    with caplog.at_level(logging.WARNING):
        assert lean_start.launch_args(None) == []
    assert PLUGINS in caplog.text
    assert "not json" not in caplog.text


def test_a_failing_config_layer_yields_no_args(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("disk on fire")
    monkeypatch.setattr(local_config, "get", boom)
    assert lean_start.launch_args("proj-a") == []


# -- the owner's start and resume paths -------------------------------------------------


class _FakeOwner:
    def __init__(self):
        self.calls = []

    def owned(self):
        return []

    def start(self, argv, **kw):
        self.calls.append({"argv": list(argv), **kw})
        return owner_mod.OwnedAgent(
            label=kw["label"], unit=scopes_mod.unit_name(kw["label"]),
            pid=4243, cwd=kw["cwd"], master_fd=-1)


def _run(coro):
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


def _daemon(monkeypatch, tmp_path):
    owner = _FakeOwner()
    daemon = ownerd_mod.OwnerDaemon(str(tmp_path / "owner.sock"), owner=owner)
    monkeypatch.setattr(daemon, "_attach_drain", lambda agent: None)
    return daemon, owner


def _configure():
    local_config.set_value(PLUGINS, ["example-plugin@synced"])
    local_config.set_value(SERVERS, ["claude.ai Example"])


def _only_settings(argv):
    idx = [i for i, a in enumerate(argv) if a == "--settings"]
    assert len(idx) == 1, argv
    return json.loads(argv[idx[0] + 1])


def test_a_start_carries_one_merged_settings_with_the_lean_names(monkeypatch, tmp_path):
    _configure()
    daemon, owner = _daemon(monkeypatch, tmp_path)
    _run(daemon._do_start({"label": "l1", "cwd": "/tmp"}))
    settings = _only_settings(owner.calls[0]["argv"])
    assert settings["enabledPlugins"] == {"example-plugin@synced": False}
    assert settings["deniedMcpServers"] == [{"serverName": "claude.ai Example"}]


def test_a_start_with_nothing_configured_is_unchanged(monkeypatch, tmp_path):
    daemon, owner = _daemon(monkeypatch, tmp_path)
    _run(daemon._do_start({"label": "l2", "cwd": "/tmp"}))
    assert owner.calls[0]["argv"] == ["claude", "--dangerously-skip-permissions"]


def _stub_resolve(monkeypatch, **over):
    base = dict(provider="glm", model="glm-4.6", env={}, unset=(), args=(),
                provenance={"provider": LEVEL_DEFAULT})
    base.update(over)
    plan = LaunchPlan(**base)
    monkeypatch.setattr(ownerd_mod.providers, "resolve", lambda **kw: plan)
    return plan


def test_the_project_of_the_start_selects_the_project_value(monkeypatch, tmp_path):
    local_config.set_value(PLUGINS, ["machine@synced"])
    local_config.set_value(PLUGINS, ["project@synced"], project="proj-a")
    monkeypatch.setattr(ownerd_mod.provider_record, "default_record_path",
                        lambda: str(tmp_path / "rec.json"))
    daemon, owner = _daemon(monkeypatch, tmp_path)
    _stub_resolve(monkeypatch)
    _run(daemon._do_start({"label": "l3", "cwd": "/tmp", "project": "proj-a"}))
    settings = _only_settings(owner.calls[0]["argv"])
    assert settings["enabledPlugins"] == {"project@synced": False}


def test_a_start_for_a_project_that_keeps_everything_carries_no_lean_args(monkeypatch, tmp_path):
    local_config.set_value(PLUGINS, ["machine@synced"])
    local_config.set_value(PLUGINS, "none", project="proj-a")
    monkeypatch.setattr(ownerd_mod.provider_record, "default_record_path",
                        lambda: str(tmp_path / "rec.json"))
    daemon, owner = _daemon(monkeypatch, tmp_path)
    _stub_resolve(monkeypatch)
    _run(daemon._do_start({"label": "l3b", "cwd": "/tmp", "project": "proj-a"}))
    assert "--settings" not in owner.calls[0]["argv"]


def test_with_a_mandate_the_opening_line_stays_last_and_the_hook_survives(monkeypatch, tmp_path):
    _configure()
    daemon, owner = _daemon(monkeypatch, tmp_path)
    _run(daemon._do_start({"label": "l4", "cwd": "/tmp", "mandate_id": "m-abc",
                           "mandate_kind": "desk"}))
    argv = owner.calls[0]["argv"]
    assert argv[-1] == mandate_delivery.OPENING_DESK
    settings = _only_settings(argv)
    assert settings["hooks"]["SessionStart"]
    assert settings["enabledPlugins"] == {"example-plugin@synced": False}
    assert settings["deniedMcpServers"] == [{"serverName": "claude.ai Example"}]


def test_a_provider_with_its_own_settings_survives_the_merge(monkeypatch, tmp_path):
    _configure()
    daemon, owner = _daemon(monkeypatch, tmp_path)
    plan = LaunchPlan(
        provider="glm", model="glm-4.6", env={}, unset=(),
        args=("--settings", json.dumps({"env": {"EXAMPLE": "1"}})),
        provenance={"provider": LEVEL_DEFAULT})
    monkeypatch.setattr(ownerd_mod.providers, "resolve", lambda **kw: plan)
    _run(daemon._do_start({"label": "l5", "cwd": "/tmp", "provider": "glm"}))
    settings = _only_settings(owner.calls[0]["argv"])
    assert settings["env"] == {"EXAMPLE": "1"}
    assert settings["enabledPlugins"] == {"example-plugin@synced": False}
    assert settings["deniedMcpServers"] == [{"serverName": "claude.ai Example"}]


def _recover_daemon(monkeypatch, tmp_path):
    passed = {}
    monkeypatch.setattr(ownerd_mod.provider_record, "get", lambda unit: None)
    monkeypatch.setattr(ownerd_mod, "recover",
                        lambda owner, **kw: passed.update(kw) or owner_mod.OwnedAgent(
                            label="a6", unit="set-agent-a6.scope", pid=1, cwd="/tmp",
                            master_fd=-1))
    daemon, _ = _daemon(monkeypatch, tmp_path)
    return daemon, passed


def test_a_resume_carries_the_lean_args(monkeypatch, tmp_path):
    _configure()
    daemon, passed = _recover_daemon(monkeypatch, tmp_path)
    _run(daemon._do_recover({"unit": "set-agent-a6.scope", "session_id": "sess-1",
                             "cwd": "/tmp"}))
    argv = passed["resume_argv"]
    assert argv[:4] == ["claude", "--dangerously-skip-permissions", "--resume", "sess-1"]
    settings = _only_settings(argv)
    assert settings["enabledPlugins"] == {"example-plugin@synced": False}
    assert settings["deniedMcpServers"] == [{"serverName": "claude.ai Example"}]


def test_a_resume_with_a_mandate_keeps_the_hook_and_the_lean_args(monkeypatch, tmp_path):
    _configure()
    daemon, passed = _recover_daemon(monkeypatch, tmp_path)
    _run(daemon._do_recover({"unit": "set-agent-a6.scope", "session_id": "sess-1",
                             "cwd": "/tmp", "mandate_id": "m-abc"}))
    settings = _only_settings(passed["resume_argv"])
    assert settings["hooks"]["SessionStart"]
    assert settings["enabledPlugins"] == {"example-plugin@synced": False}


def test_a_resume_with_no_lean_config_is_unchanged(monkeypatch, tmp_path):
    daemon, passed = _recover_daemon(monkeypatch, tmp_path)
    _run(daemon._do_recover({"unit": "set-agent-a6.scope", "session_id": "sess-1",
                             "cwd": "/tmp"}))
    assert passed["resume_argv"] is None and passed["env"] is None


# -- the resume path knows the project the start was made for ---------------------------


def _record_start(monkeypatch, tmp_path, project, unit="set-agent-a6.scope"):
    store = str(tmp_path / "rec.json")
    monkeypatch.setattr(ownerd_mod.provider_record, "default_record_path", lambda: store)
    ownerd_mod.provider_record.record(unit, provider="glm", model="glm-4.6",
                                      provenance={"provider": LEVEL_DEFAULT}, project=project)


def _recover_with_record(monkeypatch, tmp_path):
    passed = {}
    monkeypatch.setattr(ownerd_mod, "recover",
                        lambda owner, **kw: passed.update(kw) or owner_mod.OwnedAgent(
                            label="a6", unit="set-agent-a6.scope", pid=1, cwd="/tmp",
                            master_fd=-1))
    daemon, _ = _daemon(monkeypatch, tmp_path)
    return daemon, passed


def test_a_start_records_its_project_next_to_the_provider(monkeypatch, tmp_path):
    monkeypatch.setattr(ownerd_mod.provider_record, "default_record_path",
                        lambda: str(tmp_path / "rec.json"))
    daemon, owner = _daemon(monkeypatch, tmp_path)
    _stub_resolve(monkeypatch)
    _run(daemon._do_start({"label": "l7", "cwd": "/tmp", "project": "proj-a"}))
    unit = scopes_mod.unit_name("l7")
    assert ownerd_mod.provider_record.get(unit)["project"] == "proj-a"


def test_a_resume_for_a_project_that_keeps_everything_carries_no_lean_args(monkeypatch, tmp_path):
    local_config.set_value(PLUGINS, ["machine@synced"])
    local_config.set_value(SERVERS, ["claude.ai Example"])
    local_config.set_value(PLUGINS, "none", project="proj-a")
    local_config.set_value(SERVERS, "none", project="proj-a")
    _record_start(monkeypatch, tmp_path, "proj-a")
    _stub_resolve(monkeypatch)
    daemon, passed = _recover_with_record(monkeypatch, tmp_path)
    _run(daemon._do_recover({"unit": "set-agent-a6.scope", "session_id": "sess-1",
                             "cwd": "/tmp"}))
    assert "--settings" not in passed["resume_argv"]


def test_a_resume_uses_the_project_value_not_the_machine_value(monkeypatch, tmp_path):
    local_config.set_value(PLUGINS, ["machine@synced"])
    local_config.set_value(PLUGINS, ["project@synced"], project="proj-a")
    _record_start(monkeypatch, tmp_path, "proj-a")
    _stub_resolve(monkeypatch)
    daemon, passed = _recover_with_record(monkeypatch, tmp_path)
    _run(daemon._do_recover({"unit": "set-agent-a6.scope", "session_id": "sess-1",
                             "cwd": "/tmp"}))
    assert _only_settings(passed["resume_argv"])["enabledPlugins"] == {"project@synced": False}


def test_a_resume_with_a_record_that_names_no_project_uses_the_machine_value(monkeypatch, tmp_path):
    _configure()
    _record_start(monkeypatch, tmp_path, None)
    _stub_resolve(monkeypatch)
    daemon, passed = _recover_with_record(monkeypatch, tmp_path)
    _run(daemon._do_recover({"unit": "set-agent-a6.scope", "session_id": "sess-1",
                             "cwd": "/tmp"}))
    assert _only_settings(passed["resume_argv"])["enabledPlugins"] == {
        "example-plugin@synced": False}


def test_a_resume_combines_provider_extras_then_lean_args(monkeypatch, tmp_path):
    _configure()
    _record_start(monkeypatch, tmp_path, None)
    _stub_resolve(monkeypatch, args=("--setting", "x"))
    daemon, passed = _recover_with_record(monkeypatch, tmp_path)
    _run(daemon._do_recover({"unit": "set-agent-a6.scope", "session_id": "sess-1",
                             "cwd": "/tmp"}))
    argv = passed["resume_argv"]
    assert argv[:4] == ["claude", "--dangerously-skip-permissions", "--resume", "sess-1"]
    assert argv[4:8] == ["--setting", "x", "--model", "glm-4.6"]
    assert argv[8] == "--settings" and len(argv) == 10
    assert json.loads(argv[9])["enabledPlugins"] == {"example-plugin@synced": False}


def test_a_config_read_failure_warns_once(monkeypatch, caplog):
    local_config.set_value(PLUGINS, 42)
    with caplog.at_level(logging.WARNING):
        lean_start.plan(None)
    assert caplog.text.count(PLUGINS) == 1
