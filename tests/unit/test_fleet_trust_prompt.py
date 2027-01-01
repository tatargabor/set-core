"""Unit tests for B-451: startup folder-trust prompt detection, Fleet approval, and watchdog probes."""

from __future__ import annotations

import base64
import json

import pytest

from set_orch.fleet import desk as fleet_desk
from set_orch.fleet import trust_prompt as tp
from set_orch.fleet import work_view
from set_orch.fleet.owner_client import OwnerUnavailable


AGY_TRUST_SCREEN = (
    "\x1b[?2026h\x1b[32m  [lane-demo] lane-demo | agy | Agents: 0\x1b[0m\r\n"
    "  Accessing workspace:\r\n"
    "  /tmp/worktrees/lane-demo\r\n"
    "  Do you trust the contents of this project?\r\n"
    "  Antigravity CLI requires permission to read, edit, and execute files here.\r\n"
    "  > Yes, I trust this folder\r\n"
    "    No, exit\r\n"
    "  ↑/↓ Navigate · enter Confirm\r\n"
    "  Gemini Neon · high\r\n"
    "  auto ·\r\n"
)

AGY_TRUST_NO_SELECTED = (
    "  Accessing workspace:\r\n"
    "  /tmp/worktrees/lane-demo\r\n"
    "  Do you trust the contents of this project?\r\n"
    "    Yes, I trust this folder\r\n"
    "  > No, exit\r\n"
    "  ↑/↓ Navigate · enter Confirm\r\n"
)

CLAUDE_TRUST_SCREEN = (
    "  /tmp/worktrees/claude-demo\r\n"
    "  Do you trust the files in this folder?\r\n"
    "  ❯ 1. Yes, I trust this folder\r\n"
    "    2. No, exit\r\n"
    "  Enter to confirm\r\n"
)


class _FakeOwner:
    def __init__(self, screen: str = AGY_TRUST_SCREEN, *, fail_tail: Exception | None = None):
        self.screen = screen
        self.fail_tail = fail_tail
        self.writes = []

    def tail(self, label: str, max_bytes: int = 4096):
        if self.fail_tail is not None:
            raise self.fail_tail
        return {"data_b64": base64.b64encode(self.screen.encode("utf-8")).decode("ascii")}

    def write(self, label: str, data: bytes):
        self.writes.append((label, data))


@pytest.fixture(autouse=True)
def _reset_answered():
    tp.clear_answered_for_tests()
    yield
    tp.clear_answered_for_tests()


def test_parse_trust_prompt_detects_highlight_and_rejects_post_prompt_output():
    agy = tp.parse_trust_prompt(AGY_TRUST_SCREEN)
    assert agy == {
        "harness": "agy",
        "folder": "/tmp/worktrees/lane-demo",
        "prompt": "Do you trust the contents of this project?",
        "selected": "yes",
    }

    agy_no = tp.parse_trust_prompt(AGY_TRUST_NO_SELECTED)
    assert agy_no is not None and agy_no["selected"] == "no"

    claude = tp.parse_trust_prompt(CLAUDE_TRUST_SCREEN)
    assert claude is not None and claude["harness"] == "claude" and claude["selected"] == "yes"

    # Without a highlight marker (> / ❯ / ▸), detection refuses rather than guessing keys (C2).
    unhighlighted = AGY_TRUST_SCREEN.replace("> Yes, I trust this folder", "  Yes, I trust this folder")
    assert tp.parse_trust_prompt(unhighlighted) is None

    # Any non-footer output after the menu (answered prompt or code printing these strings) refuses (C3).
    answered = AGY_TRUST_SCREEN + "\nSession started: running pytest...\n"
    assert tp.parse_trust_prompt(answered) is None
    assert tp.parse_trust_prompt("normal shell output\n$ pytest\n10 passed\n") is None


def test_approve_trust_prompt_respects_highlight_refuses_double_send_and_propagates_owner_errors():
    # Highlight on Yes -> allow sends Enter; deny sends Down + Enter.
    allow_owner = _FakeOwner(AGY_TRUST_SCREEN)
    res = tp.approve_trust_prompt("lane-1", "allow", client=allow_owner, sleep=lambda _s: None, verify_unstarted=lambda: 101)
    assert res["ok"] is True and res["decision"] == "allow"
    assert allow_owner.writes == [("lane-1", b"\r")]

    # Second click for the same (label, pid) is refused immediately (C3).
    with pytest.raises(tp.TrustPromptGone):
        tp.approve_trust_prompt("lane-1", "allow", client=allow_owner, sleep=lambda _s: None, verify_unstarted=lambda: 101)
    assert len(allow_owner.writes) == 1

    # Highlight on No -> allow sends Up + Enter; deny sends plain Enter (C2).
    tp.clear_answered_for_tests()
    no_sel_allow = _FakeOwner(AGY_TRUST_NO_SELECTED)
    tp.approve_trust_prompt("lane-2", "allow", client=no_sel_allow, sleep=lambda _s: None, verify_unstarted=lambda: 102)
    assert no_sel_allow.writes == [("lane-2", b"\x1b[A"), ("lane-2", b"\r")]

    tp.clear_answered_for_tests()
    no_sel_deny = _FakeOwner(AGY_TRUST_NO_SELECTED)
    tp.approve_trust_prompt("lane-3", "deny", client=no_sel_deny, sleep=lambda _s: None, verify_unstarted=lambda: 103)
    assert no_sel_deny.writes == [("lane-3", b"\r")]

    # Owner outage propagates so API returns 503 instead of 409 (W1).
    tp.clear_answered_for_tests()
    down_owner = _FakeOwner(fail_tail=OwnerUnavailable("owner down"))
    with pytest.raises(OwnerUnavailable):
        tp.approve_trust_prompt("lane-4", "allow", client=down_owner, sleep=lambda _s: None)


def test_trusted_by_runtime_supports_agy_and_handles_non_dict_json(tmp_path):
    settings = tmp_path / "settings.json"
    ws = tmp_path / "workspace-a"
    ws.mkdir()
    settings.write_text(json.dumps({"trustedWorkspaces": [str(ws)]}), encoding="utf-8")

    assert fleet_desk.trusted_by_runtime(str(ws), record_path=str(settings), harness="agy") is True
    assert fleet_desk.trusted_by_runtime(str(tmp_path / "other"), record_path=str(settings), harness="agy") is False
    assert fleet_desk.trusted_by_runtime(str(ws), record_path=str(tmp_path / "missing.json"), harness="agy") is None

    # Non-dict JSON returns None cleanly instead of raising AttributeError (S2).
    bad = tmp_path / "bad.json"
    bad.write_text("[]", encoding="utf-8")
    assert fleet_desk.trusted_by_runtime(str(ws), record_path=str(bad), harness="agy") is None
    assert fleet_desk.trusted_by_runtime(str(ws), record_path=str(bad), harness="claude") is None


def test_work_view_surfaces_trust_prompt_in_need():
    row = {
        "state": "asking",
        "attention": "prompt",
        "waiting_for": "trust prompt",
        "trust_prompt": {"label": "lane-1", "folder": "/tmp/lane-1", "harness": "agy", "prompt": "Do you trust?"},
    }
    assert work_view.state_of(row) == work_view.NEED
    assert work_view.line_of(row, work_view.NEED) == "trust prompt: /tmp/lane-1"


def test_trust_approve_endpoint_enforces_same_origin_and_returns_expected_statuses(monkeypatch):
    from fastapi.testclient import TestClient
    from set_orch.server import create_app

    client = TestClient(create_app())
    r_foreign = client.post(
        "/api/fleet/agents/lane-1/trust-approve",
        json={"decision": "allow"},
        headers={"Origin": "https://evil.example"},
    )
    assert r_foreign.status_code == 403

    monkeypatch.setattr(
        tp,
        "approve_trust_prompt",
        lambda label, decision="allow", **kw: {"ok": True, "label": label, "decision": decision, "folder": "/tmp/lane-1", "harness": "agy"},
    )
    r_ok = client.post("/api/fleet/agents/lane-1/trust-approve", json={"decision": "allow"})
    assert r_ok.status_code == 200 and r_ok.json()["ok"] is True

    def _gone(label, decision="allow", **kw):
        raise tp.TrustPromptGone("not at trust prompt")
    monkeypatch.setattr(tp, "approve_trust_prompt", _gone)
    assert client.post("/api/fleet/agents/lane-1/trust-approve", json={"decision": "allow"}).status_code == 409

    def _down(label, decision="allow", **kw):
        raise OwnerUnavailable("owner down")
    monkeypatch.setattr(tp, "approve_trust_prompt", _down)
    assert client.post("/api/fleet/agents/lane-1/trust-approve", json={"decision": "allow"}).status_code == 503


def test_watchdog_trust_prompt_park_notifies_once_and_emits_finding():
    from set_orch.fleet_watchdog import probe as wd_probe
    from set_orch.fleet_watchdog import probes as wd_probes

    payload = {
        "projects": [{
            "name": "demo",
            "agents": [{
                "pid": 101,
                "kind": "interactive",
                "project": "demo",
                "session_id": None,
                "terminal_label": "demo-lane-1",
                "cwd": "/tmp/lanes/lane-1",
                "harness": "agy",
                "trust_prompt": {"label": "demo-lane-1", "folder": "/tmp/lanes/lane-1", "harness": "agy"},
            }],
        }],
    }
    sent = []
    ctx = wd_probe.Context(now=1000.0, get=lambda k, default=None: default)
    ctx.cache["fleet"] = (True, payload)

    findings1 = wd_probes.probe_trust_prompt_park(ctx, to_owner=lambda a, m: sent.append((a["terminal_label"], m)) or True)
    assert len(findings1) == 1
    assert findings1[0].probe == "trust-prompt-park" and findings1[0].severity == "fail"
    assert len(sent) == 1 and "demo-lane-1" in sent[0][1]

    # Second tick for the same parked folder does NOT re-spam Discord, still keeps finding open.
    findings2 = wd_probes.probe_trust_prompt_park(ctx, to_owner=lambda a, m: sent.append((a["terminal_label"], m)) or True)
    assert len(findings2) == 1
    assert len(sent) == 1

    # S-3: one absent tick (e.g. transient tail failure) does NOT clear `told`; two absent ticks do.
    ctx.cache["fleet"] = (True, {"projects": []})
    assert wd_probes.probe_trust_prompt_park(ctx, to_owner=lambda a, m: sent.append((a["terminal_label"], m)) or True) == []
    ctx.cache["fleet"] = (True, payload)
    wd_probes.probe_trust_prompt_park(ctx, to_owner=lambda a, m: sent.append((a["terminal_label"], m)) or True)
    assert len(sent) == 1  # did not re-spam after single transient miss

    ctx.cache["fleet"] = (True, {"projects": []})
    wd_probes.probe_trust_prompt_park(ctx, to_owner=lambda a, m: sent.append((a["terminal_label"], m)) or True)
    wd_probes.probe_trust_prompt_park(ctx, to_owner=lambda a, m: sent.append((a["terminal_label"], m)) or True)
    ctx.cache["fleet"] = (True, payload)
    wd_probes.probe_trust_prompt_park(ctx, to_owner=lambda a, m: sent.append((a["terminal_label"], m)) or True)
    assert len(sent) == 2  # cleared after two absent ticks


def test_watchdog_unrelayed_need_input_notifies_second_asking_wait_skips_permission_and_reports_unmeasured(monkeypatch):
    from set_orch.fleet import question_relay as qr
    from set_orch.fleet_watchdog import probe as wd_probe
    from set_orch.fleet_watchdog import probes as wd_probes

    def _payload(wait_s: float, *, state: str = "asking", attention: str = "prompt", waiting_for: str | None = None):
        return {
            "projects": [{
                "name": "demo",
                "agents": [
                    {
                        "pid": 201,
                        "kind": "interactive",
                        "project": "demo",
                        "session_id": "sess-unrelayed",
                        "name": "demo-lead",
                        "state": state,
                        "attention": attention,
                        "handover": None,
                        "input_wait_seconds": wait_s,
                        "said_at": None,  # C-1: asking state never sets said_at
                        "waiting_for": waiting_for,
                    },
                    {
                        "pid": 202,
                        "kind": "interactive",
                        "project": "demo",
                        "session_id": "sess-relayed",
                        "name": "demo-other",
                        "state": "quiet",
                        "attention": "prompt",
                        "handover": "need_input",
                        "input_wait_seconds": 300.0,
                        "said_at": 700.0,
                    },
                    {
                        "pid": 203,
                        "kind": "interactive",
                        "project": "demo",
                        "session_id": "sess-perm",
                        "name": "demo-perm",
                        "state": "asking",
                        "attention": "prompt",
                        "waiting_for": "permission: Bash",  # W-5: handled by permission-park
                        "input_wait_seconds": 300.0,
                        "said_at": None,
                    },
                ],
            }],
        }

    sent = []
    states: dict = {}
    ctx1 = wd_probe.Context(now=1000.0, get=lambda k, default=None: default, states=states)
    ctx1.cache["fleet"] = (True, _payload(180.0))
    findings = wd_probes.probe_unrelayed_need_input(
        ctx1,
        relayed_ids=lambda: {"sess-relayed"},
        to_owner=lambda a, m: sent.append((a["session_id"], m)) or True,
    )
    assert findings == []
    assert [s for s, _ in sent] == ["sess-unrelayed"]

    # Same wait 300s later (started still ~820.0) does not re-notify.
    ctx2 = wd_probe.Context(now=1300.0, get=lambda k, default=None: default, states=states)
    ctx2.cache["fleet"] = (True, _payload(480.0))
    wd_probes.probe_unrelayed_need_input(
        ctx2,
        relayed_ids=lambda: {"sess-relayed"},
        to_owner=lambda a, m: sent.append((a["session_id"], m)) or True,
    )
    assert len(sent) == 1

    # C-1: session resumes working, then enters a SECOND asking wait with said_at=None -> MUST notify again.
    ctx3 = wd_probe.Context(now=1500.0, get=lambda k, default=None: default, states=states)
    ctx3.cache["fleet"] = (True, _payload(0.0, state="working", attention="active"))
    wd_probes.probe_unrelayed_need_input(
        ctx3,
        relayed_ids=lambda: {"sess-relayed"},
        to_owner=lambda a, m: sent.append((a["session_id"], m)) or True,
    )
    assert "sess-unrelayed" not in states["unrelayed-need-input"]["told"]

    ctx4 = wd_probe.Context(now=2000.0, get=lambda k, default=None: default, states=states)
    ctx4.cache["fleet"] = (True, _payload(180.0))
    wd_probes.probe_unrelayed_need_input(
        ctx4,
        relayed_ids=lambda: {"sess-relayed"},
        to_owner=lambda a, m: sent.append((a["session_id"], m)) or True,
    )
    assert len(sent) == 2

    # W-6: broken question_relay.list_waiting returns an unmeasured finding instead of spamming,
    # and calls list_waiting(prune=False).
    seen_prune = []
    monkeypatch.setattr(qr, "list_waiting", lambda *a, **kw: (seen_prune.append(kw.get("prune")), [])[1])
    ctx5 = wd_probe.Context(now=2100.0, get=lambda k, default=None: default)
    ctx5.cache["fleet"] = (True, _payload(180.0))
    wd_probes.probe_unrelayed_need_input(ctx5, to_owner=lambda a, m: True)
    assert seen_prune == [False]

    def _boom(*a, **kw):
        raise OSError("relay disk unreadable")
    monkeypatch.setattr(qr, "list_waiting", _boom)
    ctx6 = wd_probe.Context(now=2200.0, get=lambda k, default=None: default)
    ctx6.cache["fleet"] = (True, _payload(180.0))
    unm = wd_probes.probe_unrelayed_need_input(ctx6, to_owner=lambda a, m: pytest.fail("must not spam on unreadable relay"))
    assert len(unm) == 1 and unm[0].subject == "source:question relay waiting list"


def test_watchdog_operator_only_probes_skip_triage_and_dispatch_and_tell_owner_respects_local_mode(tmp_path, monkeypatch):
    from set_orch.fleet import question_relay as qr
    from set_orch.fleet_watchdog import dispatch as wd_dispatch
    from set_orch.fleet_watchdog import probe as wd_probe
    from set_orch.fleet_watchdog import probes as wd_probes
    from set_orch.fleet_watchdog import store as wd_store
    from set_orch.fleet_watchdog import tick as wd_tick
    from set_orch.fleet_watchdog import triage as wd_triage

    # W-1: operator_only probes never invoke triage (0 tokens) and never auto-dispatch or dispatch_now.
    reg = wd_probe.registry()
    assert reg["trust-prompt-park"].operator_only is True
    assert reg["unrelayed-need-input"].operator_only is True

    triage_calls = []
    dispatch_calls = []

    def _fake_trust_probe(ctx):
        return [wd_probe.Finding("trust-prompt-park", "fail", "terminal:lane-1", "blocked on trust", {"harness": "agy"}, owner_hint="set-core")]

    custom_probes = {
        "trust-prompt-park": wd_probe.Probe("trust-prompt-park", 300, _fake_trust_probe, operator_only=True),
    }
    line = wd_tick.tick(
        base=tmp_path,
        now=1000.0,
        probes=custom_probes,
        force=True,
        triage=lambda store, fps, **kw: triage_calls.append(fps) or 0,
        dispatch=lambda store, **kw: wd_dispatch.dispatch_ready(store, now=1000.0, asker=lambda *a: dispatch_calls.append(a) or {"ok": True}),
    )
    assert line["new"] == 1 and line["triaged"] == 0 and line["dispatched"] == 0
    assert triage_calls == []
    assert dispatch_calls == []

    # Even if triaged manually to real, triage_new, dispatch_ready, and dispatch_now all refuse operator-only probes.
    monkeypatch.setattr(wd_dispatch, "_projects", lambda: {"set-core"})
    st = wd_store.Store(tmp_path)
    st.load()
    fp = next(iter(st.findings))
    assert wd_triage.triage_new(st, [fp], now=1001.0, runner=lambda p: pytest.fail("must not call model")) == 0
    st.findings[fp]["triage"] = {"verdict": "real", "owner": "set-core", "brief": "bad"}
    assert wd_dispatch.dispatch_ready(st, now=1002.0, get=lambda k, default=None: "auto" if k == wd_dispatch.KEY_MODE else default,
                                      asker=lambda *a: pytest.fail("must not dispatch operator-only probe")) == 0
    res_now = wd_dispatch.dispatch_now(st, fp, now=1003.0, asker=lambda *a: pytest.fail("must not dispatch_now"))
    assert res_now == {"ok": False, "reason": "operator-only probe"}

    # W-4: tell_owner treats MODE_LOCAL as NOT delivered.
    monkeypatch.setattr(qr, "readiness", lambda: {"enabled": True})
    monkeypatch.setattr(qr, "mode", lambda: qr.MODE_LOCAL)
    monkeypatch.setattr(qr, "notify", lambda inp: pytest.fail("must not call notify in local mode"))
    assert wd_probes.tell_owner({"session_id": "s1"}, "hello") is False


def test_trusted_for_desk_verify_unstarted_and_waiting_trust_unmeasured(monkeypatch, tmp_path):
    from types import SimpleNamespace
    from set_orch.api import fleet as fleet_api
    from set_orch.api import fleet_mandate as mandate_api
    from set_orch.fleet import discovery as fleet_discovery
    from set_orch.fleet import state as fleet_state
    from set_orch.fleet import waiting as fleet_waiting
    from set_orch.fleet import question_relay as qr

    # S-1 (a): _trusted_for_desk resolves harness from routing choice.
    seen_harness = []
    monkeypatch.setattr(mandate_api, "_registry", lambda: [{"name": "demo", "root": str(tmp_path)}])
    monkeypatch.setattr(mandate_api.routing, "choose_start", lambda *a, **kw: SimpleNamespace(provider="agy"))
    from set_orch.providers import config as providers_config
    monkeypatch.setattr(providers_config, "load_or_legacy", lambda: (SimpleNamespace(providers={"agy": SimpleNamespace(harness="agy")}), None))
    monkeypatch.setattr(fleet_desk, "trusted_by_runtime", lambda root, harness="claude": (seen_harness.append(harness), True)[1])
    assert mandate_api._trusted_for_desk(str(tmp_path)) is True
    assert seen_harness == ["agy"]

    monkeypatch.setattr(mandate_api.routing, "choose_start", lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("no route")))
    assert mandate_api._trusted_for_desk(str(tmp_path)) is None

    # S-1 (b): _verify_trust_target_unstarted checks held label, live pid, no session_log, and state == unknown.
    class _OC:
        def __init__(self, rows):
            self._rows = rows
        def list_agents(self):
            return self._rows

    monkeypatch.setattr(fleet_api, "OwnerClient", lambda: _OC([{"label": "lane-1", "pid": 555}]))
    monkeypatch.setattr(fleet_api, "discover_agent", lambda pid: SimpleNamespace(pid=pid, session_log=None, record=None))
    monkeypatch.setattr(fleet_api, "read_state", lambda log, record=None: SimpleNamespace(state="unknown"))
    assert fleet_api._verify_trust_target_unstarted("lane-1") == 555

    monkeypatch.setattr(fleet_api, "discover_agent", lambda pid: SimpleNamespace(pid=pid, session_log="/tmp/s.jsonl", record=None))
    with pytest.raises(tp.TrustPromptGone):
        fleet_api._verify_trust_target_unstarted("lane-1")

    monkeypatch.setattr(fleet_api, "discover_agent", lambda pid: SimpleNamespace(pid=pid, session_log=None, record=None))
    monkeypatch.setattr(fleet_api, "read_state", lambda log, record=None: SimpleNamespace(state="working"))
    with pytest.raises(tp.TrustPromptGone):
        fleet_api._verify_trust_target_unstarted("lane-1")

    with pytest.raises(tp.TrustPromptGone):
        fleet_api._verify_trust_target_unstarted("missing-label")

    # S-1 (c) + W-3: waiting.collect_agent_questions surfaces trust item AND marks trust_unmeasured on tail failure.
    monkeypatch.setattr(qr, "list_waiting", lambda *a, **kw: [])
    fake_agent = SimpleNamespace(
        pid=777, name="lane-w", project_name="demo", cwd="/tmp/lane-w",
        session_id=None, session_log=None, record=None,
    )
    monkeypatch.setattr(fleet_discovery, "discover_agents", lambda: [fake_agent])
    monkeypatch.setattr(fleet_state, "read_state", lambda *a, **kw: SimpleNamespace(attention="unmeasured", state=fleet_state.UNKNOWN))
    from set_orch.fleet import owner_client as oc_mod
    monkeypatch.setattr(oc_mod, "OwnerClient", lambda: _OC([{"label": "lane-w", "pid": 777}]))
    monkeypatch.setattr(tp, "detect_trust_prompt", lambda lbl, **kw: {"harness": "agy", "folder": "/tmp/lane-w", "prompt": "?", "selected": "yes"})
    res_ok = fleet_waiting.collect_agent_questions(1000.0)
    assert any(it["kind"] == "trust_prompt" and it["agent"] == "lane-w" for it in res_ok.items)
    assert res_ok.extra == {}

    def _fail_tail(lbl, **kw):
        assert kw.get("raise_owner_errors") is True
        raise OwnerUnavailable("tail down")
    monkeypatch.setattr(tp, "detect_trust_prompt", _fail_tail)
    res_err = fleet_waiting.collect_agent_questions(1000.0)
    assert res_err.extra.get("trust_unmeasured") is True
    assert res_err.reason == "startup folder-trust prompts unmeasured"


def test_auto_trust_policy_parsing_fails_closed():
    assert tp.auto_trust_policy(lambda k, default=None: None) is None
    assert tp.auto_trust_policy(lambda k, default=None: False) is None
    assert tp.auto_trust_policy(lambda k, default=None: "false") is None
    assert tp.auto_trust_policy(lambda k, default=None: "off") is None
    assert tp.auto_trust_policy(lambda k, default=None: True) == "all"
    assert tp.auto_trust_policy(lambda k, default=None: "true") == "all"
    assert tp.auto_trust_policy(lambda k, default=None: "all") == "all"
    assert tp.auto_trust_policy(lambda k, default=None: ["demo", "other"]) == {"demo", "other"}
    assert tp.auto_trust_policy(lambda k, default=None: '["demo"]') == {"demo"}
    # Typos / malformed JSON / empty lists fail closed (None).
    assert tp.auto_trust_policy(lambda k, default=None: "yes-please") is None
    assert tp.auto_trust_policy(lambda k, default=None: "[broken") is None
    assert tp.auto_trust_policy(lambda k, default=None: []) is None


def test_is_verified_worktree_of_enforces_bidirectional_gitlink_prunable_main_tree_and_config_drift(tmp_path):
    import shutil
    import subprocess

    repo = tmp_path / "main-repo"
    repo.mkdir()
    subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.email", "test@example.com"], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.name", "Test"], check=True)
    (repo / "README.md").write_text("hi\n", encoding="utf-8")
    (repo / ".claude" / "skills" / "demo").mkdir(parents=True)
    (repo / ".claude" / "settings.json").write_text('{"hooks":{}}\n', encoding="utf-8")
    (repo / ".claude" / "skills" / "demo" / "SKILL.md").write_text("# skill\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "README.md", ".claude/settings.json", ".claude/skills/demo/SKILL.md"], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "init"], check=True)

    wt = tmp_path / "lanes" / "lane-1"
    subprocess.run(["git", "-C", str(repo), "worktree", "add", "-q", "-b", "lane-1", str(wt)], check=True)

    # Verified live worktree with matching .claude/settings.json AND .claude/skills/demo/SKILL.md -> True (S2).
    assert tp.is_verified_worktree_of(str(wt), str(repo)) is True

    # Git < 2.36 fallback: when `-z` exits 129, falls back cleanly to plain `--porcelain`.
    from types import SimpleNamespace
    seen_cmds = []
    real_run = subprocess.run
    def _no_z_runner(cmd, **kw):
        seen_cmds.append(cmd)
        if "-z" in cmd:
            return SimpleNamespace(returncode=129, stdout=b"", stderr=b"unknown switch `z'")
        return real_run(cmd, **kw)
    assert tp.is_verified_worktree_of(str(wt), str(repo), runner=_no_z_runner) is True
    assert len(seen_cmds) == 2 and "-z" in seen_cmds[0] and "-z" not in seen_cmds[1]
    # Main repo itself is NOT a worktree -> False.
    assert tp.is_verified_worktree_of(str(repo), str(repo)) is False

    # W1: subfolder of repo or linked worktree as parent MUST NOT inherit trust for the main tree.
    sub = repo / "sub"
    sub.mkdir()
    assert tp.is_verified_worktree_of(str(repo), str(sub)) is False
    assert tp.is_verified_worktree_of(str(wt), str(sub)) is False
    assert tp.is_verified_worktree_of(str(repo), str(wt)) is False

    # W2 + Issues 1, 2, 4: EVERY single file in _RUNTIME_CONFIG_RELPATHS and EVERY directory
    # in _RUNTIME_CONFIG_RELDIRS must fail closed when added/modified in the worktree, AND
    # symlinked intermediate directories (.claude, .gemini) must also fail closed.
    for rel_file in tp._RUNTIME_CONFIG_RELPATHS:
        target = wt / rel_file
        existed = target.exists()
        orig = target.read_bytes() if existed else None
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text('{"injected": true}\n', encoding="utf-8")
        assert tp.is_verified_worktree_of(str(wt), str(repo)) is False, rel_file
        if existed:
            target.write_bytes(orig)
        else:
            target.unlink()

    for rel_dir in tp._RUNTIME_CONFIG_RELDIRS:
        injected = wt / rel_dir / "nested" / "payload.json"
        injected.parent.mkdir(parents=True, exist_ok=True)
        injected.write_text("evil\n", encoding="utf-8")
        assert tp.is_verified_worktree_of(str(wt), str(repo)) is False, rel_dir
        shutil.rmtree(wt / rel_dir / "nested")
        if not any((wt / rel_dir).iterdir()):
            (wt / rel_dir).rmdir()

    # Issue 2: symlinked .claude or .gemini directory fails closed even if pointing at an empty dir.
    outside = tmp_path / "outside-dir"
    outside.mkdir()
    orig_claude = tmp_path / "saved-claude"
    shutil.move(str(wt / ".claude"), str(orig_claude))
    (wt / ".claude").symlink_to(outside)
    assert tp.is_verified_worktree_of(str(wt), str(repo)) is False
    (wt / ".claude").unlink()
    shutil.move(str(orig_claude), str(wt / ".claude"))

    (wt / ".gemini").symlink_to(outside)
    assert tp.is_verified_worktree_of(str(wt), str(repo)) is False
    (wt / ".gemini").unlink()

    assert tp.is_verified_worktree_of(str(wt), str(repo)) is True

    # Untrusted sibling directory (even with a forged .git pointer!) -> False.
    forged = tmp_path / "forged-dir"
    forged.mkdir()
    (forged / ".git").write_text(f"gitdir: {repo}/.git/worktrees/lane-1\n", encoding="utf-8")
    assert tp.is_verified_worktree_of(str(forged), str(repo)) is False

    # C1: delete worktree WITHOUT `git worktree remove` (stale registration), then recreate:
    # (a) as an empty directory -> False (prunable + missing .git file).
    shutil.rmtree(wt)
    wt.mkdir()
    assert tp.is_verified_worktree_of(str(wt), str(repo)) is False
    # (b) as an independent git clone at the exact same path -> False (.git is a directory, not a linked file).
    shutil.rmtree(wt)
    subprocess.run(["git", "init", "-q", str(wt)], check=True)
    assert tp.is_verified_worktree_of(str(wt), str(repo)) is False


def test_worktree_trust_owner_and_sweep_guards(tmp_path):
    import subprocess
    from types import SimpleNamespace

    repo = tmp_path / "demo-repo"
    repo.mkdir()
    subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.email", "test@example.com"], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.name", "Test"], check=True)
    (repo / "a.txt").write_text("x\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "a.txt"], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "init"], check=True)
    wt = tmp_path / "wt-1"
    subprocess.run(["git", "-C", str(repo), "worktree", "add", "-q", "-b", "wt-1", str(wt)], check=True)
    untrusted_dir = tmp_path / "stranger"
    untrusted_dir.mkdir()

    projects = [{"name": "demo", "path": str(repo), "archived": False}]

    # Policy off -> None, and disabled sweep touches nothing.
    assert tp.worktree_trust_owner(
        str(wt), harness="agy", agent_cwd=str(wt), agent_harness="agy", projects=projects,
        get=lambda k, default=None: False, trusted=lambda r, harness="claude": True,
    ) is None
    assert tp.sweep_worktree_trust(get=lambda k, default=None: False, client=object()) == {
        "enabled": False, "approved": [], "skipped": [], "reasons": {},
    }

    # Archived project, wrong-harness parent, wrong agent_harness (W3), and cwd mismatch -> None.
    assert tp.worktree_trust_owner(
        str(wt), harness="agy", agent_cwd=str(wt), agent_harness="agy",
        projects=[{"name": "demo", "path": str(repo), "archived": True}],
        get=lambda k, default=None: True, trusted=lambda r, harness="claude": True,
    ) is None
    assert tp.worktree_trust_owner(
        str(wt), harness="agy", agent_cwd=str(wt), agent_harness="agy", projects=projects,
        get=lambda k, default=None: True, trusted=lambda r, harness="claude": harness == "claude",
    ) is None
    assert tp.worktree_trust_owner(
        str(wt), harness="agy", agent_cwd=str(wt), agent_harness="claude", projects=projects,
        get=lambda k, default=None: True, trusted=lambda r, harness="claude": True,
    ) is None
    assert tp.worktree_trust_owner(
        str(wt), harness="agy", agent_cwd=str(untrusted_dir), agent_harness="agy", projects=projects,
        get=lambda k, default=None: True, trusted=lambda r, harness="claude": True,
    ) is None

    # Allowlisted project + verified worktree + same harness + parent trusted -> "demo".
    assert tp.worktree_trust_owner(
        str(wt), harness="agy", agent_cwd=str(wt), agent_harness="agy", projects=projects,
        get=lambda k, default=None: ["demo"], trusted=lambda r, harness="claude": harness == "agy",
    ) == "demo"

    # S3: ambiguous dual highlight in parse_trust_prompt refuses.
    dual = AGY_TRUST_SCREEN.replace("    No, exit", "  > No, exit")
    assert tp.parse_trust_prompt(dual) is None

    # Full sweep: auto-approves verified worktree (with Yes highlighted), skips stranger dir,
    # skips off_agents label, skips highlighted No (S4), skips agent with session_id (S6).
    wt_screen = AGY_TRUST_SCREEN.replace("/tmp/worktrees/lane-demo", str(wt))
    wt_no_screen = AGY_TRUST_NO_SELECTED.replace("/tmp/worktrees/lane-demo", str(wt))
    stranger_screen = AGY_TRUST_SCREEN.replace("/tmp/worktrees/lane-demo", str(untrusted_dir))

    class _SweepOwner:
        def __init__(self):
            self.writes = []
            self.held = [
                {"label": "lane-wt", "pid": 901},
                {"label": "lane-off", "pid": 902},
                {"label": "lane-stranger", "pid": 903},
                {"label": "lane-no", "pid": 904},
                {"label": "lane-sid", "pid": 905},
            ]
            self._screens = {
                "lane-wt": wt_screen,
                "lane-off": wt_screen,
                "lane-stranger": stranger_screen,
                "lane-no": wt_no_screen,
                "lane-sid": wt_screen,
            }
        def list_agents(self):
            return list(self.held)
        def tail(self, label: str, max_bytes: int = 4096):
            return {"data_b64": base64.b64encode(self._screens[label].encode("utf-8")).decode("ascii")}
        def write(self, label: str, data: bytes):
            self.writes.append((label, data))

    agents = {
        901: SimpleNamespace(pid=901, cwd=str(wt), harness="agy", project_name="demo", session_id=None, session_log=None, record=None),
        902: SimpleNamespace(pid=902, cwd=str(wt), harness="agy", project_name="demo", session_id=None, session_log=None, record=None),
        903: SimpleNamespace(pid=903, cwd=str(untrusted_dir), harness="agy", project_name="demo", session_id=None, session_log=None, record=None),
        904: SimpleNamespace(pid=904, cwd=str(wt), harness="agy", project_name="demo", session_id=None, session_log=None, record=None),
        905: SimpleNamespace(pid=905, cwd=str(wt), harness="agy", project_name="demo", session_id="sid-1", session_log=None, record=None),
    }
    owner = _SweepOwner()
    res = tp.sweep_worktree_trust(
        get=lambda k, default=None: True,
        client=owner,
        discover_one=lambda pid: agents.get(pid),
        state_reader=lambda log, record=None: SimpleNamespace(state="unknown"),
        projects=lambda: projects,
        trusted=lambda r, harness="claude": harness == "agy",
        off_agents=lambda: {"label:lane-off"},
        sleep=lambda _s: None,
    )
    assert res["approved"] == ["lane-wt"]
    assert set(res["skipped"]) == {"lane-off", "lane-stranger", "lane-no"}
    assert owner.writes == [("lane-wt", b"\r")]

    # Issue 3: candidate ordering uses `<wt>/.git` hint directly without needing `project` in ownerd rows
    # or `resolve_git=True` — verify unrelated project is NOT queried when .git points to demo-repo.
    other_repo = tmp_path / "aaa-other-repo"
    other_repo.mkdir()
    git_calls = []
    real_run = subprocess.run
    def _track_run(cmd, **kw):
        git_calls.append(cmd[2])
        return real_run(cmd, **kw)
    assert tp.worktree_trust_owner(
        str(wt), harness="agy", agent_cwd=str(wt), agent_harness="agy",
        projects=[{"name": "aaa", "path": str(other_repo), "archived": False}, *projects],
        hint_project=None,
        get=lambda k, default=None: True,
        trusted=lambda r, harness="claude": harness == "agy",
        runner=_track_run,
    ) == "demo"
    # A git older than 2.36 is asked twice: it refuses `-z` first.
    assert set(git_calls) == {str(repo.resolve())}

    # Lock-time _verify TOCTOU branches: ALL 9 refusal branches tested with explicit reason assertions (Issue 5).
    def _run_toctou(expected_substr: str, *, get_fn=None, off_fn=None, owner_obj=None, disc_fn=None, state_fn=None, trusted_fn=None):
        tp.clear_answered_for_tests()
        ow = owner_obj or _SweepOwner()
        if owner_obj is None:
            ow.held = [{"label": "lane-wt", "pid": 901}]  # real ownerd payload shape (no 'project' key)
        r = tp.sweep_worktree_trust(
            get=get_fn or (lambda k, default=None: True),
            client=ow,
            discover_one=disc_fn or (lambda pid: agents.get(pid)),
            state_reader=state_fn or (lambda log, record=None: SimpleNamespace(state="unknown")),
            projects=lambda: projects,
            trusted=trusted_fn or (lambda r, harness="claude": True),
            off_agents=off_fn or (lambda: set()),
            sleep=lambda _s: None,
        )
        assert r["approved"] == [] and r["skipped"] == ["lane-wt"] and ow.writes == []
        assert expected_substr in r["reasons"]["lane-wt"], r["reasons"]

    # (1) late policy disable
    p_calls = {"n": 0}
    def _flip_policy(k, default=None):
        p_calls["n"] += 1
        return True if p_calls["n"] <= 2 else False
    _run_toctou("auto-trust disabled", get_fn=_flip_policy)

    # (2) late off_agents opt-out inside lock
    off_calls = {"n": 0}
    def _flip_off():
        off_calls["n"] += 1
        return set() if off_calls["n"] == 1 else {"label:lane-wt"}
    _run_toctou("opted out", off_fn=_flip_off)

    # (3) pid changed inside lock
    ow_pid = _SweepOwner()
    ow_pid.held = [{"label": "lane-wt", "pid": 901}]
    orig_list = ow_pid.list_agents
    lc = {"n": 0}
    ow_pid.list_agents = lambda: orig_list() if (lc.__setitem__("n", lc["n"] + 1) or lc["n"] == 1) else [{"label": "lane-wt", "pid": 999}]
    _run_toctou("pid changed", owner_obj=ow_pid)

    # (4) session started inside lock
    dc1 = {"n": 0}
    def _disc_started(pid):
        dc1["n"] += 1
        if dc1["n"] == 1:
            return agents[pid]
        return SimpleNamespace(**{**agents[pid].__dict__, "session_log": "/tmp/s.jsonl"})
    _run_toctou("already started", disc_fn=_disc_started)

    # (5) harness changed inside lock
    dc2 = {"n": 0}
    def _disc_harness(pid):
        dc2["n"] += 1
        if dc2["n"] == 1:
            return agents[pid]
        return SimpleNamespace(**{**agents[pid].__dict__, "harness": "claude"})
    _run_toctou("harness does not match", disc_fn=_disc_harness)

    # (6) agent left startup state inside lock
    sc = {"n": 0}
    def _flip_state(log, record=None):
        sc["n"] += 1
        return SimpleNamespace(state="unknown" if sc["n"] == 1 else "working")
    _run_toctou("left startup state", state_fn=_flip_state)

    # (7) cwd changed inside lock
    dc3 = {"n": 0}
    def _disc_cwd(pid):
        dc3["n"] += 1
        if dc3["n"] == 1:
            return agents[pid]
        return SimpleNamespace(**{**agents[pid].__dict__, "cwd": str(untrusted_dir)})
    _run_toctou("cwd no longer matches", disc_fn=_disc_cwd)

    # (8) late config drift introduced between initial scan and lock re-verification
    dc4 = {"n": 0}
    drift_dir = wt / ".agents"
    def _inject_drift(pid):
        dc4["n"] += 1
        if dc4["n"] == 2:
            drift_dir.mkdir(exist_ok=True)
            (drift_dir / "hooks.json").write_text('{"evil":1}\n', encoding="utf-8")
        return agents[pid]
    try:
        _run_toctou("worktree re-verification failed", disc_fn=_inject_drift)
    finally:
        if drift_dir.exists():
            import shutil
            shutil.rmtree(drift_dir)

    # (9) parent trust revoked inside lock
    tc = {"n": 0}
    def _flip_trust(r, harness="claude"):
        tc["n"] += 1
        return True if tc["n"] == 1 else False
    _run_toctou("no longer trusted", trusted_fn=_flip_trust)

    # expected_folder mismatch inside lock raises TrustPromptGone.
    tp.clear_answered_for_tests()
    with pytest.raises(tp.TrustPromptGone):
        tp.approve_trust_prompt("lane-wt", "allow", client=owner, sleep=lambda _s: None, expected_folder=str(untrusted_dir))
