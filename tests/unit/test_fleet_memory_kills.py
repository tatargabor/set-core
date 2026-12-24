"""B-411: the journal names the agent the system killed for memory."""
import json
import subprocess

import pytest

from set_orch.fleet import memory_kills as K

RECENT = K.recent  # before conftest replaces it
OOMD_ID, KERNEL_ID = K.MESSAGE_IDS  # the order of the table: oomd first


def entry(unit, mid, at):
    return json.dumps({"USER_UNIT": unit, "MESSAGE_ID": mid, "__REALTIME_TIMESTAMP": str(int(at * 1e6))})


def test_only_agent_scopes_are_read_and_the_killer_is_named():
    """The entries of 2026-12-24: a kernel kill is logged for the slices above the scope as well."""
    text = "\n".join([entry("set-agent-a.scope", OOMD_ID, 20), entry("set-agent-a.scope", KERNEL_ID, 10),
                      entry("-.slice", KERNEL_ID, 11), entry("app-setagents.slice", KERNEL_ID, 11),
                      "not json", "[]", entry(None, OOMD_ID, 12)])
    assert K.parse(text) == {"set-agent-a.scope": [K.Kill(10.0, K.KERNEL), K.Kill(20.0, K.OOMD)]}


@pytest.mark.parametrize("by, ended, started, expected", [
    (K.OOMD, 160.0, 50.0, True),
    (K.OOMD, 160.0, None, True),
    (K.OOMD, 1100.0, 50.0, False),    # too long before the end
    (K.OOMD, 160.0, 120.0, False),    # it killed an earlier agent under the same name
    (K.OOMD, 90.0, 50.0, False),      # after the end
    (K.KERNEL, 160.0, 50.0, True),
    (K.KERNEL, 400.0, 50.0, False),   # the agent outlived it, so the end has another cause
])
def test_which_kill_explains_an_end(by, ended, started, expected):
    kill = K.Kill(100.0, by)
    assert K.cause_of_end([kill], started_at=started, ended_at=ended) == (kill if expected else None)


@pytest.mark.parametrize("by", [K.OOMD, K.KERNEL])
def test_an_end_noticed_late_still_has_its_kill_and_a_survived_one_is_not_the_cause(by):
    """The desk sweep looks every 300 s when no dashboard is open."""
    kill = K.Kill(100.0, by)
    assert K.cause_of_end([kill], started_at=None, ended_at=400.0, alive_at=95.0) == kill
    # A command it left behind kept the scope alive, and was killed an hour after the agent was gone.
    assert K.cause_of_end([kill], started_at=None, ended_at=1400.0, alive_at=95.0) is None
    assert K.cause_of_end([kill], started_at=None, ended_at=160.0, alive_at=130.0) is None


def test_an_unreadable_journal_is_none_and_said_once(monkeypatch, caplog):
    monkeypatch.setattr(K, "_failing", False)
    monkeypatch.setattr(K.shutil, "which", lambda _: "/usr/bin/journalctl")
    monkeypatch.setattr(K.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 1, "", ""))
    assert RECENT(fresh=True) is None and RECENT(fresh=True) is None
    assert len(caplog.records) == 1
    assert K.last_since(None, "set-agent-a.scope", 1.0) is None
