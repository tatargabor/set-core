"""The permission carrier — `question_relay.permission` (B-188).

Driven with the `PermissionRequest` payload shape measured on Claude Code 2.1.330
(`session_id`, `prompt_id`, `tool_name`, `tool_input`, `transcript_path`, `cwd`), a fake
outbound that records the envelope, and an injected transcript reader standing in for the
terminal: a `tool_result` for the pending call appearing there means the terminal answered.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from set_orch.fleet import question_relay as qr

CMD = {"command": "psql prod -c 'drop table x'", "description": "drop"}


def perm_input(tool="Bash", tool_input=None):
    return {"session_id": "47f1763f-c5c5-4f3a", "prompt_id": "36bda264", "hook_event_name": "PermissionRequest",
            "cwd": "/x", "transcript_path": "/t.jsonl", "tool_name": tool,
            "tool_input": CMD if tool_input is None else tool_input}


def config(**over):
    store = {qr.KEY_ENABLED: "true", qr.KEY_TARGET: "command", qr.KEY_COMMAND: "bridge be", qr.KEY_AUDIENCE: "DEV"}
    store.update(over)
    store = {k: v for k, v in store.items() if v is not None}
    return lambda key, project=None, default=None: store.get(key, default)


def tool_use(i, inp=CMD, name="Bash"):
    return {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": i, "name": name, "input": inp}]}}


def tool_result(i, error=False):
    return {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": i, "is_error": error}]}}


class World:
    """The outbound, the clock and the terminal, all under the test's control."""

    def __init__(self, base: Path, answer=None, answer_after=0, terminal_after=None, code=0,
                 history=(), extra=None):
        self.base, self.answer, self.answer_after = base, answer, answer_after
        self.terminal_after, self.code = terminal_after, code
        self.extra = extra or {}
        self.entries = list(history) + [tool_use("pending")]
        self.envelopes, self.t, self.polls = [], 0.0, 0

    def run(self, cmd, payload):
        self.envelopes.append(json.loads(payload))
        return self.code

    def clock(self):
        return self.t

    def sleep(self, s):
        self.t += s
        self.polls += 1
        if self.answer is not None and self.polls == self.answer_after:
            q = self.envelopes[-1]["questions"][0]
            path = Path(q["valasz_tar"]) / f"{q['id']}__Q1.json"
            path.write_text(json.dumps({"valasz": self.answer, **self.extra}))
        if self.terminal_after is not None and self.polls == self.terminal_after:
            self.entries.append(tool_result("pending"))

    def read(self, _path):
        return list(self.entries)

    def decide(self, get=None, inp=None):
        return qr.permission(inp or perm_input(), get=get or config(), run=self.run,
                             project_name=lambda c: "proj", clock=self.clock, wall=lambda: 1000.0,
                             sleep=self.sleep, read_entries=self.read, base=self.base)


def decision(out):
    return out["hookSpecificOutput"]["decision"]


def test_allowed_on_the_channel(tmp_path):
    """AC-1: the literal Allow option allows; the envelope is the bridge's shape."""
    w = World(tmp_path, answer="Allow", answer_after=1)
    out = w.decide()
    assert out["hookSpecificOutput"]["hookEventName"] == "PermissionRequest"
    assert decision(out) == {"behavior": "allow"}
    q = w.envelopes[0]["questions"][0]
    assert q["optionsList"] == ["Allow", "Deny"] and q["key"] == "Q1" and q["audience"] == "DEV"
    assert "psql prod" in q["question"] and "proj" in q["question"] and q["id"].startswith("relay-47f1763f-")
    assert not qr.waiting_path("47f1763f-c5c5-4f3a", tmp_path).exists()


def test_deny_option(tmp_path):
    out = World(tmp_path, answer="Deny", answer_after=1).decide()
    assert decision(out)["behavior"] == "deny" and "relay channel" in decision(out)["message"]


@pytest.mark.parametrize("text", ["use the staging database instead", "yes", "allow", "Allow · megjegyzés: ok"])
def test_free_text_is_a_refusal_with_the_owners_words(tmp_path, text):
    """AC-2: fail closed — anything but the literal option denies, and carries the words."""
    out = World(tmp_path, answer=text, answer_after=1).decide()
    assert decision(out)["behavior"] == "deny" and text in decision(out)["message"]


def test_webhook_target_leaves_it_to_the_terminal(tmp_path):
    """AC-4."""
    w = World(tmp_path, answer="Allow", answer_after=1)
    assert w.decide(get=config(**{qr.KEY_TARGET: "webhook", qr.KEY_WEBHOOK: "https://h"})) is None
    assert w.envelopes == []


def test_relay_off_does_nothing(tmp_path):
    w = World(tmp_path)
    assert w.decide(get=config(**{qr.KEY_ENABLED: None})) is None and w.envelopes == []


def test_the_question_tool_is_not_ours(tmp_path):
    w = World(tmp_path)
    assert w.decide(inp=perm_input(tool="AskUserQuestion", tool_input={"questions": []})) is None
    assert w.envelopes == []


def test_outbound_failure_releases_at_once(tmp_path):
    """AC-6."""
    w = World(tmp_path, code=3)
    assert w.decide() is None and w.polls == 0
    assert not qr.waiting_path("47f1763f-c5c5-4f3a", tmp_path).exists()


def test_answered_in_the_terminal_first(tmp_path):
    """AC-5: the result appearing in the transcript releases; a later channel answer acts on nothing."""
    w = World(tmp_path, answer="Allow", answer_after=5, terminal_after=2)
    assert w.decide() is None
    assert w.polls == 2
    assert not qr.waiting_path("47f1763f-c5c5-4f3a", tmp_path).exists()


def test_answer_racing_the_terminal_is_dropped(tmp_path):
    """The answer file and the terminal result land in the same poll: the terminal wins."""
    w = World(tmp_path, answer="Allow", answer_after=2, terminal_after=2)
    assert w.decide() is None


def test_an_earlier_identical_call_is_not_this_one(tmp_path):
    """The same command allowed an hour ago already has a result; that is the baseline, not a signal."""
    w = World(tmp_path, answer="Allow", answer_after=2, history=[tool_use("old"), tool_result("old")])
    assert decision(w.decide()) == {"behavior": "allow"}


def test_timeout_releases(tmp_path):
    w = World(tmp_path)
    assert w.decide(get=config(**{qr.KEY_TIMEOUT: "9"})) is None
    assert w.t >= 9


def test_waiting_record_shape_while_waiting(tmp_path):
    """The bridge reads this record; its removal is the release that closes the post."""
    seen = {}
    w = World(tmp_path, answer="Deny", answer_after=1)
    orig = w.sleep

    def sleep(s):
        seen.update(json.loads(qr.waiting_path("47f1763f-c5c5-4f3a", tmp_path).read_text()))
        orig(s)
    w.sleep = sleep
    w.decide()
    assert seen["kind"] == "permission" and seen["questions"] == 1 and seen["target"] == "command"
    assert seen["id"].startswith("relay-47f1763f-") and "pid" in seen
    assert "psql" not in json.dumps(seen)


def test_logs_carry_no_command_text(tmp_path, caplog):
    caplog.set_level("DEBUG", logger="set_orch.fleet.question_relay")
    World(tmp_path, answer="use staging", answer_after=1).decide()
    assert caplog.records and "psql" not in caplog.text and "staging" not in caplog.text


def test_carrier_is_silent_when_relay_off(tmp_path):
    import subprocess
    root = Path(__file__).resolve().parents[2]
    env = {"PATH": "/usr/bin:/bin", "HOME": str(tmp_path), "SET_CONFIG_DIR": str(tmp_path / "cfg")}
    res = subprocess.run([str(root / "bin" / "set-hook-permission-relay")], input=json.dumps(perm_input()),
                         capture_output=True, text=True, env=env)
    assert res.returncode == 0 and res.stdout == "" and res.stderr == ""


def test_terminal_answer_between_reading_the_answer_and_acting_on_it(tmp_path):
    """The re-check after the answer arrived: the terminal result lands right after the
    answer file was consumed — the decision must still be dropped."""
    w = World(tmp_path, answer="Allow", answer_after=1)
    orig = w.read

    def read(path):
        q = w.envelopes[-1]["questions"][0] if w.envelopes else None
        if q and w.polls >= 1 and not (Path(q["valasz_tar"]) / f"{q['id']}__Q1.json").exists():
            if tool_result("pending") not in w.entries:
                w.entries.append(tool_result("pending"))
        return orig(path)
    w.read = read
    assert w.decide() is None


@pytest.mark.parametrize("carrier", ["set-hook-permission-relay", "set-hook-continue-relay"])
def test_the_fleet_keeps_a_live_carriers_record(tmp_path, carrier):
    """`list_waiting` drops a record whose pid is not a relay carrier (B-159). A new carrier
    missing from that list would have its record removed mid-wait — and the bridge reads a
    removed record as a release and closes the post."""
    import subprocess
    import sys
    live = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(10)", carrier])
    try:
        qr._write_json(qr.waiting_path("s-1", tmp_path), {"session_id": "s-1", "pid": live.pid, "kind": "permission",
                                                          "questions": 1, "started": 0})
        assert [r["session_id"] for r in qr.list_waiting(tmp_path)] == ["s-1"]
    finally:
        live.kill()
        live.wait()


@pytest.mark.parametrize("sig", ["SIGTERM", "SIGHUP"])
def test_a_carrier_killed_mid_wait_removes_its_record(tmp_path, sig):
    """Measured 2026-11-22: closing the session kills a waiting carrier, and a default
    signal death skips `finally:` — the record stayed, so the bridge would keep its post open."""
    import os
    import signal
    import subprocess
    import time
    root = Path(__file__).resolve().parents[2]
    bridge = tmp_path / "bridge.sh"
    bridge.write_text("#!/bin/sh\ncat >/dev/null\n")
    bridge.chmod(0o755)
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    (cfg / "config.json").write_text(json.dumps({
        "question_relay.enabled": True, "question_relay.target": "command",
        "question_relay.command": str(bridge), "question_relay.audience": "DEV"}))
    state = tmp_path / "state"
    env = {**os.environ, "SET_CONFIG_DIR": str(cfg), "SET_QUESTION_RELAY_DIR": str(state)}
    proc = subprocess.Popen([str(root / "bin" / "set-hook-permission-relay")], stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env)
    proc.stdin.write(json.dumps({**perm_input(), "transcript_path": str(tmp_path / "none.jsonl")}))
    proc.stdin.close()
    record = qr.waiting_path("47f1763f-c5c5-4f3a", state)
    for _ in range(100):
        if record.exists():
            break
        time.sleep(0.05)
    assert record.exists(), "the carrier never started waiting"
    proc.send_signal(getattr(signal, sig))
    assert proc.wait(timeout=10) == 0
    assert proc.stdout.read() == ""
    assert not record.exists()


def test_a_signal_during_the_verdict_pass_still_removes_the_record(tmp_path):
    """Measured 2026-12-05 on a slower Linux docker host: the carrier wrote its waiting record,
    then ran the verdict pass, and only then opened the `try:` whose `finally:` clears the record.
    A SIGTERM in between (the handler raises SystemExit) left the record, so the bridge kept the
    post open — the subprocess test above failed there 2 of 2 and passed on this machine."""
    w = World(tmp_path)

    def killed_mid_verdict(*_a, **_k):
        assert qr.waiting_path("47f1763f-c5c5-4f3a", tmp_path).exists(), "record not written yet"
        raise SystemExit(0)  # what the carrier's signal handler raises

    with pytest.raises(SystemExit):
        qr.permission(perm_input(), get=config(), run=w.run, project_name=lambda c: "proj",
                      clock=w.clock, wall=lambda: 1000.0, sleep=w.sleep, read_entries=w.read,
                      base=tmp_path, verdict=killed_mid_verdict)
    assert not qr.waiting_path("47f1763f-c5c5-4f3a", tmp_path).exists()


# ── relay-permission-remember ──────────────────────────────────────────────────────────

SID = "47f1763f-c5c5-4f3a"
NPM = {"toolName": "Bash", "ruleContent": "npm test"}


def suggest(*rules, kind="addRules", behavior="allow"):
    return {"permission_suggestions": [{"type": kind, "behavior": behavior, "rules": list(rules)}]}


def _sidecar_while_waiting(w: World, inp) -> Dict:
    """The remember sidecar's content, read while the prompt waits (in the first poll's sleep)."""
    seen: Dict = {}
    outer = w.sleep

    def wrapped(s):
        rec = json.loads(qr.waiting_path(SID, w.base).read_text())
        seen.update(qr.read_remember(rec["id"], w.base) or {})
        outer(s)
    w.sleep = wrapped
    w.decide(inp=inp)
    return seen


def test_a_prompt_with_a_suggestion(tmp_path):
    """The rule Bash / npm test is readable for that call while it waits."""
    w = World(tmp_path, answer="Allow", answer_after=2)
    seen = _sidecar_while_waiting(w, {**perm_input(), **suggest(NPM)})
    assert seen["tool"] == "Bash"
    assert seen["rules"] == [NPM]


def test_a_prompt_without_a_suggestion(tmp_path):
    """It waits as before, and no rule is kept for it (the sidecar still names the tool)."""
    w = World(tmp_path, answer="Allow", answer_after=2)
    seen = _sidecar_while_waiting(w, perm_input(tool_input={"command": "python3 x.py"}))
    assert seen["rules"] == [] and seen["tool"] == "Bash"


def test_a_suggestion_of_another_kind(tmp_path):
    """Entries of any other type keep nothing."""
    w = World(tmp_path, answer="Allow", answer_after=2)
    inp = {**perm_input(tool_input={"command": "python3 x.py"}),
           "permission_suggestions": [{"type": "defaultMode", "mode": "acceptEdits"}]}
    seen = _sidecar_while_waiting(w, inp)
    assert seen["rules"] == []


def test_kept_rules_drops_what_it_must():
    """REQ 1: strings only, absent ruleContent is "", specifier at most 2000 characters."""
    inp = {"permission_suggestions": [
        {"type": "addRules", "behavior": "allow", "rules": [
            NPM,
            {"toolName": "WebFetch"},                                  # absent ruleContent → ""
            {"toolName": "Bash", "ruleContent": None},                  # present non-string → dropped
            {"toolName": 5, "ruleContent": "x"},                        # non-string tool name → dropped
            {"toolName": "Bash", "ruleContent": "x" * 2001},            # too long → dropped
            "junk",
        ]},
        {"type": "addRules", "behavior": "deny", "rules": [{"toolName": "Bash", "ruleContent": "rm -rf"}]},
        {"type": "defaultMode", "mode": "acceptEdits"},
        {"type": "addRules", "behavior": "allow", "rules": "not-a-list"},
        "not-an-entry",
    ]}
    assert qr.kept_rules(inp) == [NPM, {"toolName": "WebFetch", "ruleContent": ""}]


def test_kept_rules_stops_at_eight():
    inp = suggest(*({"toolName": "Bash", "ruleContent": f"c{i}"} for i in range(10)))
    assert len(qr.kept_rules(inp)) == 8


@pytest.mark.parametrize("payload", [None, {}, {"permission_suggestions": "junk"},
                                     {"permission_suggestions": [{"type": "addRules",
                                                                  "behavior": "allow"}]}])
def test_kept_rules_of_a_malformed_payload_keeps_nothing_and_never_raises(payload):
    assert qr.kept_rules(payload) == []


@pytest.mark.parametrize("path", ["answered", "handed back", "timed out", "answered in the terminal"])
def test_the_prompt_is_answered(tmp_path, path):
    """The kept rules are gone with the waiting record, on every end path."""
    inp = {**perm_input(), **suggest(NPM)}
    if path == "answered":
        w = World(tmp_path, answer="Deny", answer_after=1)
        assert decision(w.decide(inp=inp))["behavior"] == "deny"
    elif path == "handed back":
        w = World(tmp_path)
        outer = w.sleep

        def wrapped(s):
            qr.request_release(SID, tmp_path)
            outer(s)
        w.sleep = wrapped
        assert w.decide(inp=inp) is None
    elif path == "timed out":
        w = World(tmp_path)
        assert w.decide(get=config(**{qr.KEY_TIMEOUT: "3"}), inp=inp) is None
    else:
        w = World(tmp_path, terminal_after=1)
        assert w.decide(inp=inp) is None
    assert not list((tmp_path / "remember").glob("*.json"))


def test_a_replaced_call_takes_its_kept_rules_with_it(tmp_path):
    """The hand-over of the session's next call removes the previous call's sidecar too."""
    qr._write_json(qr.waiting_path("s-1", tmp_path), {"session_id": "s-1", "id": "relay-old", "pid": 1})
    qr.write_remember("relay-old", "Bash", [NPM], tmp_path)
    qr.clear_waiting_for("s-1", "relay-new", tmp_path)
    assert not qr.remember_path("relay-old", tmp_path).exists()


def test_an_orphaned_record_takes_its_kept_rules_with_it(tmp_path):
    qr._write_json(qr.waiting_path("s-1", tmp_path), {"session_id": "s-1", "id": "relay-old"})
    qr.write_remember("relay-old", "Bash", [NPM], tmp_path)
    qr._clear_waiting("s-1", tmp_path)
    assert not qr.remember_path("relay-old", tmp_path).exists()


def test_allow_with_a_rule(tmp_path):
    """One addRules entry, behavior allow, destination localSettings, that rule."""
    w = World(tmp_path, answer="Allow", answer_after=1, extra={"via": qr.REMEMBER_VIA, "remember": {"rules": [NPM]}})
    out = decision(w.decide(inp={**perm_input(), **suggest(NPM)}))
    assert out["behavior"] == "allow"
    assert out["updatedPermissions"] == [{"type": "addRules", "rules": [NPM],
                                          "behavior": "allow", "destination": "localSettings"}]


def test_plain_allow(tmp_path):
    """Without remember, the exact decision it printed before."""
    w = World(tmp_path, answer="Allow", answer_after=1, extra={"remember": None})
    assert decision(w.decide(inp={**perm_input(), **suggest(NPM)})) == {"behavior": "allow"}


def test_a_rule_in_an_automatic_answer(tmp_path):
    """An answer file that names its writer never yields a permission update."""
    for by in ("auto-answer", "permission-verdict"):
        w = World(tmp_path, answer="Allow", answer_after=1,
                  extra={"by": by, "via": qr.REMEMBER_VIA, "remember": {"rules": [NPM]}})
        assert decision(w.decide(inp={**perm_input(), **suggest(NPM)})) == {"behavior": "allow"}


def test_a_rule_that_fails_the_hook_s_check(tmp_path, caplog):
    """A rule whose tool name holds a space → plain Allow, a warning without the rule."""
    caplog.set_level("WARNING", logger="set_orch.fleet.question_relay")
    w = World(tmp_path, answer="Allow", answer_after=1,
              extra={"via": qr.REMEMBER_VIA, "remember": {"rules": [{"toolName": "Bad Tool", "ruleContent": "secret-ish"}]}})
    out = decision(w.decide(inp={**perm_input(), **suggest(NPM)}))
    assert out == {"behavior": "allow"}
    assert any("rule-shape" in r.message for r in caplog.records)
    assert "Bad Tool" not in caplog.text and "secret-ish" not in caplog.text


def test_deny_with_a_rule_in_the_file(tmp_path):
    """Deny with rules in the file is Deny, and carries no permission update."""
    w = World(tmp_path, answer="Deny", answer_after=1, extra={"remember": {"rules": [NPM]}})
    out = decision(w.decide(inp={**perm_input(), **suggest(NPM)}))
    assert out["behavior"] == "deny" and "updatedPermissions" not in out


def test_an_edited_rule_for_the_same_tool_passes_the_hook_s_check(tmp_path):
    """The hook re-checks with the kept rules of the sidecar: same tool, narrower specifier."""
    w = World(tmp_path, answer="Allow", answer_after=1,
              extra={"via": qr.REMEMBER_VIA, "remember": {"rules": [{"toolName": "Bash", "ruleContent": "cat > /tmp/*"}]}})
    out = decision(w.decide(inp={**perm_input(), **suggest(NPM)}))
    assert out["updatedPermissions"][0]["rules"] == [{"toolName": "Bash", "ruleContent": "cat > /tmp/*"}]


def test_the_real_hook_allows_with_a_rule_as_a_subprocess(tmp_path):
    """The whole chain through `bin/set-hook-permission-relay`: suggestion kept in the sidecar
    while it waits, the operator's Allow + remember answered, the decision carrying the rule,
    and the sidecar gone with the record."""
    import os
    import subprocess
    import time
    root = Path(__file__).resolve().parents[2]
    bridge = tmp_path / "bridge.sh"
    bridge.write_text("#!/bin/sh\ncat >/dev/null\n")
    bridge.chmod(0o755)
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    (cfg / "config.json").write_text(json.dumps({
        "question_relay.enabled": True, "question_relay.target": "command",
        "question_relay.command": str(bridge), "question_relay.audience": "DEV"}))
    state = tmp_path / "state"
    env = {**os.environ, "SET_CONFIG_DIR": str(cfg), "SET_QUESTION_RELAY_DIR": str(state)}
    proc = subprocess.Popen([str(root / "bin" / "set-hook-permission-relay")], stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env)
    proc.stdin.write(json.dumps({**perm_input(), "transcript_path": str(tmp_path / "none.jsonl"),
                                 **suggest(NPM)}))
    proc.stdin.close()
    # Python <= 3.12's Popen.communicate() flushes proc.stdin if still set, raising ValueError.
    proc.stdin = None
    record = qr.waiting_path(SID, state)
    for _ in range(200):
        if record.exists():
            break
        time.sleep(0.05)
    assert record.exists(), "the carrier never started waiting"
    cid = json.loads(record.read_text())["id"]
    assert qr.read_remember(cid, state)["rules"] == [NPM]
    qr._write_json(state / "answers" / f"{cid}__Q1.json",
                   {"valasz": "Allow", "via": qr.REMEMBER_VIA, "remember": {"rules": [NPM]}})
    out = json.loads(proc.communicate(timeout=60)[0])
    assert out["hookSpecificOutput"]["decision"]["updatedPermissions"] == [
        {"type": "addRules", "rules": [NPM], "behavior": "allow", "destination": "localSettings"}]
    assert not qr.remember_path(cid, state).exists()


# ── relay-permission-remember: the review round (positive mark, one read, never raises) ──

def _allow_with(tmp_path, **extra):
    w = World(tmp_path, answer="Allow", answer_after=1,
              extra={"remember": {"rules": [NPM]}, **extra})
    return decision(w.decide(inp={**perm_input(), **suggest(NPM)}))


def test_a_remember_without_the_routes_mark_is_a_plain_allow(tmp_path):
    """A: no `via` at all (what the chat bridge or any other writer could write)."""
    assert _allow_with(tmp_path) == {"behavior": "allow"}


def test_a_remember_with_another_mark_is_a_plain_allow(tmp_path):
    assert _allow_with(tmp_path, via="chat-bridge") == {"behavior": "allow"}


def test_a_remember_with_the_mark_and_a_writer_is_a_plain_allow(tmp_path):
    assert _allow_with(tmp_path, via=qr.REMEMBER_VIA, by="auto-answer") == {"behavior": "allow"}


def test_one_answer_is_one_read_of_the_answer_file(tmp_path, monkeypatch):
    """B: text, by, via and remember of one decision come from ONE parse of the file."""
    reads = []
    real = Path.read_text

    def counting(self, *a, **k):
        if self.name.endswith("__Q1.json"):
            reads.append(self.name)
        return real(self, *a, **k)
    monkeypatch.setattr(Path, "read_text", counting)
    w = World(tmp_path, answer="Allow", answer_after=1,
              extra={"via": qr.REMEMBER_VIA, "remember": {"rules": [NPM]}})
    out = decision(w.decide(inp={**perm_input(), **suggest(NPM)}))
    assert out["updatedPermissions"][0]["rules"] == [NPM]
    assert len(reads) == 1


def test_read_answer_shapes(tmp_path):
    folder = tmp_path / "answers"
    folder.mkdir()
    qr._write_json(qr.answer_file(folder, "c1", "Q1"), {"valasz": " Allow ", "via": qr.REMEMBER_VIA,
                                                         "remember": {"rules": [NPM]}})
    assert qr.read_answer(folder, "c1", "Q1") == {"text": "Allow", "by": None, "via": qr.REMEMBER_VIA,
                                                  "rules": [NPM]}
    qr._write_json(qr.answer_file(folder, "c2", "Q1"), {"valasz": "Allow", "remember": {"rules": [NPM]}})
    assert qr.read_answer(folder, "c2", "Q1")["rules"] is None
    qr._write_json(qr.answer_file(folder, "c3", "Q1"), {"valasz": "  "})
    assert qr.read_answer(folder, "c3", "Q1") is None
    assert qr.read_answer(folder, "absent", "Q1") is None


@pytest.mark.parametrize("tool,spec", [("Write", None), ("Write", ""), ("Write", "*"), ("Edit", "**"),
                                       ("Read", " : "), ("Bash", "*")])
def test_a_rule_for_any_tool_must_not_cover_everything(tool, spec):
    """C: an edited, non-kept rule with an empty or all-wildcard specifier is too broad for every tool."""
    rule = {"toolName": tool} if spec is None else {"toolName": tool, "ruleContent": spec}
    assert qr.check_rules([rule], tool, []) == "rule-too-broad"


def test_a_control_character_in_an_edited_rule_is_a_shape_error():
    rule = {"toolName": "Bash", "ruleContent": "echo a\nrm b"}
    assert qr.check_rules([rule], "Bash", [NPM]) == "rule-shape"
    assert qr.check_rules([{"toolName": "Bash", "ruleContent": "a\x7fb"}], "Bash", []) == "rule-shape"


def test_a_kept_rule_with_a_line_break_passes_as_it_came():
    kept = {"toolName": "Bash", "ruleContent": "echo a\nrm b"}
    assert qr.check_rules([kept], "Bash", [kept]) is None


def test_check_rules_survives_a_tampered_kept_list():
    odd = [{"toolName": {"a": 1}, "ruleContent": ["x"]}, 5, None, NPM]
    assert qr.check_rules([NPM], "Bash", odd) is None
    assert qr.check_rules([{"toolName": "Bash", "ruleContent": "ls"}], "Bash", odd) is None
    assert qr.check_rules([NPM], "Bash", "not-a-list") is None


def test_read_remember_sanitises_and_never_raises(tmp_path):
    path = qr.remember_path("c1", tmp_path)
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"tool": ["x"], "rules": [
        {"toolName": {"a": 1}}, 5, {"toolName": "Bash", "ruleContent": 3}, NPM]}))
    assert qr.read_remember("c1", tmp_path) == {"tool": "", "rules": [NPM], "derived": False}
    path.write_text(json.dumps({"tool": "Bash", "rules": [NPM] * 20}))
    assert len(qr.read_remember("c1", tmp_path)["rules"]) == qr.RULES_MAX
    path.write_text("[1, 2]")
    assert qr.read_remember("c1", tmp_path) is None
    path.write_text("not json")
    assert qr.read_remember("c1", tmp_path) is None
    path.write_text("x" * (qr.REMEMBER_FILE_MAX + 1))
    assert qr.read_remember("c1", tmp_path) is None
    path.unlink()
    path.mkdir()
    assert qr.read_remember("c1", tmp_path) is None


def test_permission_output_never_raises_on_odd_remember():
    for odd in ("x", [5], [{"toolName": 5}], {"rules": [NPM]}, [{"toolName": "Bash", "ruleContent": {}}]):
        for kept in (None, "x", [5], {"a": 1}):
            out = qr.permission_output("Allow", cid="c", tool="Bash", remember=odd, kept=kept)
            assert out["hookSpecificOutput"]["decision"] == {"behavior": "allow"}


def test_a_failing_kept_rules_is_logged_and_the_prompt_is_relayed_as_before(tmp_path, monkeypatch, caplog):
    """F: bookkeeping failure never breaks the prompt; the waiting record is still cleared."""
    def boom(_payload):
        raise TypeError("odd")
    monkeypatch.setattr(qr, "kept_rules", boom)
    caplog.set_level("WARNING", logger="set_orch.fleet.question_relay")
    w = World(tmp_path, answer="Allow", answer_after=2)
    out = decision(w.decide(inp={**perm_input(), **suggest(NPM)}))
    assert out == {"behavior": "allow"}
    assert w.polls >= 2 and any("TypeError" in r.message for r in caplog.records)
    assert not qr.waiting_path(SID, tmp_path).exists()
    assert not list((tmp_path / "remember").glob("*.json"))


def test_the_sidecar_is_written_only_after_the_waiting_record_exists(tmp_path, monkeypatch):
    order = []
    real = qr.write_remember

    def spy(cid, tool, rules, base=None, **kw):
        order.append(qr.waiting_path(SID, base).exists())
        return real(cid, tool, rules, base, **kw)
    monkeypatch.setattr(qr, "write_remember", spy)
    World(tmp_path, answer="Allow", answer_after=1).decide(inp={**perm_input(), **suggest(NPM)})
    assert order == [True]


def test_a_replaced_waiting_record_still_loses_the_sidecar_when_the_hook_ends(tmp_path):
    """G-2: the record is no longer this hook's own, the sidecar goes anyway."""
    w = World(tmp_path)
    outer = w.sleep

    def replace_record(s):
        qr._write_json(qr.waiting_path(SID, tmp_path), {"session_id": SID, "id": "relay-other", "pid": 1})
        outer(s)
    w.sleep = replace_record
    assert w.decide(inp={**perm_input(), **suggest(NPM)}) is None
    assert json.loads(qr.waiting_path(SID, tmp_path).read_text())["id"] == "relay-other"
    assert not list((tmp_path / "remember").glob("*.json"))


def test_the_pruner_removes_an_old_sidecar_and_keeps_a_fresh_one(tmp_path):
    """G-3: the leftover of a killed hook goes after a day; a younger file is never touched."""
    import os
    import time
    qr.write_remember("relay-old", "Bash", [NPM], tmp_path)
    qr.write_remember("relay-fresh", "Bash", [NPM], tmp_path)
    old = time.time() - 2 * 24 * 3600
    os.utime(qr.remember_path("relay-old", tmp_path), (old, old))
    qr.record_ended("relay-x", tmp_path)
    assert not qr.remember_path("relay-old", tmp_path).exists()
    assert qr.remember_path("relay-fresh", tmp_path).exists()


def test_the_sidecar_and_the_remember_answer_are_private(tmp_path):
    """H: both files that hold command text are created 0600."""
    qr.write_remember("relay-1", "Bash", [NPM], tmp_path)
    assert qr.remember_path("relay-1", tmp_path).stat().st_mode & 0o777 == 0o600
    qr._write_json(qr.waiting_path("s-9", tmp_path),
                   {"session_id": "s-9", "id": "relay-9", "kind": "permission", "questions": 1})
    assert qr.deliver_answers("s-9", ["Allow"], tmp_path, remember={"rules": [NPM]}) is None
    answer = qr.answer_file(tmp_path / "answers", "relay-9", "Q1")
    assert answer.stat().st_mode & 0o777 == 0o600
    assert json.loads(answer.read_text())["via"] == qr.REMEMBER_VIA


def test_a_failed_private_write_leaves_no_temp_file(tmp_path, monkeypatch):
    """Review round 2: the temp file holds command text, so a failed write removes it."""
    import os
    target = tmp_path / "remember" / "relay-1.json"

    def refuse(src, dst):
        raise OSError("no rename today")

    monkeypatch.setattr(os, "replace", refuse)
    with pytest.raises(OSError):
        qr._write_json_private(target, {"tool": "Bash", "rules": [NPM]})
    assert not list(target.parent.iterdir())


def test_the_pruner_removes_an_old_temp_file_of_a_killed_write(tmp_path):
    """Review round 2: `<id>.json.tmp` is what a hook killed mid-write leaves; it goes after a day."""
    import os
    import time
    folder = tmp_path / "remember"
    folder.mkdir()
    stale, young = folder / "relay-old.json.tmp", folder / "relay-new.json.tmp"
    stale.write_text("{}")
    young.write_text("{}")
    old = time.time() - 2 * 24 * 3600
    os.utime(stale, (old, old))
    qr.record_ended("relay-x", tmp_path)
    assert not stale.exists() and young.exists()


def test_the_output_itself_refuses_a_rule_from_a_named_writer():
    """The second layer of the automatic-writer guard: `read_answer` already drops the rules of
    a file that names a writer; `permission_output` must not depend on that."""
    out = qr.permission_output("Allow", cid="relay-1", tool="Bash", by="permission-verdict",
                               remember=[NPM], kept=[NPM])
    decision = out["hookSpecificOutput"]["decision"]
    assert decision == {"behavior": "allow"}
    with_rule = qr.permission_output("Allow", cid="relay-1", tool="Bash", by=None,
                                     remember=[NPM], kept=[NPM])
    assert "updatedPermissions" in with_rule["hookSpecificOutput"]["decision"]


def test_read_answer_gives_no_rules_from_a_file_that_names_a_writer(tmp_path):
    """The first layer: even with the route's mark, a file with `by` yields no rules."""
    path = qr.answer_file(tmp_path / "answers", "relay-1", "Q1")
    qr._write_json(path, {"valasz": "Allow", "by": "permission-verdict", "via": qr.REMEMBER_VIA,
                          "remember": {"rules": [NPM]}})
    got = qr.read_answer(tmp_path / "answers", "relay-1", "Q1")
    assert got["text"] == "Allow" and got["by"] == "permission-verdict" and got["rules"] is None


# --------------------------------------------------------------------------- derived rules

DT = ("cd ~/.cache/q298; ./dt.sh act 'click: {\u2026}' 'pause: 5' 2>&1 | tail -3; ./shot.sh 14-publish")


def _derived(command, tool="Bash", key="command"):
    return [r["ruleContent"] for r in qr.derive_rules(tool, {key: command})]


def test_derive_the_measured_compound_command():
    assert _derived(DT) == ["./dt.sh act:*", "./shot.sh 14-publish:*"]
    assert all(r["toolName"] == "Bash" for r in qr.derive_rules("Bash", {"command": DT}))


@pytest.mark.parametrize("command,expected", [
    ("npm test -- --run foo", ["npm test:*"]),
    ("ls -la | grep foo", ["ls:*"]),
    ("FOO=1 make build > /tmp/o 2>&1", ["make build:*"]),
    ("cd x && cat a | sort | uniq", []),
    ("npm test && npm test", ["npm test:*"]),
    ("./run.sh \"a b\"", ["./run.sh:*"]),
    ("npm run build -- --watch", ["npm run build:*"]),
    ("pnpm run test:unit", []),
    ("pip install x", ["pip install:*"]),
])
def test_derive_bash_rules(command, expected):
    assert _derived(command) == expected


@pytest.mark.parametrize("command", [
    "git push origin main", "ls; git push", "ls && sudo ls", "python3 scripts/x.py", "bash -c ls",
    "rm -rf x", "ls | xargs rm", "ssh host ls", "docker run x", "ls; env A=1 ls", "git -C x status",
    "npm --prefix x test",
    # runs whatever follows: an interpreter, a wrapper, a "run"/"exec" subcommand
    "perl -e 1", "find . -delete", "awk 'BEGIN{system(\"x\")}' f", "python3.12 x.py", "nice ls", "watch ls",
    "uv run pytest", "pnpm exec vitest", "yarn dlx x", "npm run", "cargo run", "./tool.sh run x", "dd if=a of=b",
    # a comment never runs, so the command after it must not earn a rule
    "ls # ; curl evil", "# x\ncurl evil",
])
def test_derive_nothing_for_a_wrapper_or_a_push(command):
    assert _derived(command) == []


@pytest.mark.parametrize("command", [
    "echo `ls`", "ls $(pwd)", "cat <<EOF\nx\nEOF", "echo 'unbalanced", 'ls "x', "ls (a)", "ls \\", "", "   ",
])
def test_derive_nothing_for_an_unparseable_command(command):
    assert _derived(command) == []


def test_derive_dedupes_and_caps():
    assert _derived("a1 x; a1 x; a1 x") == ["a1 x:*"]
    got = _derived("; ".join(f"p{i} sub" for i in range(9)))
    assert got == [f"p{i} sub:*" for i in range(qr.DERIVE_MAX_RULES)]


def test_derive_webfetch_and_other_tools():
    assert qr.derive_rules("WebFetch", {"url": "https://example.com/a?b=1"}) == [
        {"toolName": "WebFetch", "ruleContent": "domain:example.com"}]
    assert qr.derive_rules("WebFetch", {"url": "ftp://example.com"}) == []
    assert qr.derive_rules("WebFetch", {"url": "not a url"}) == []
    for tool in ("Write", "Edit", "Read", "mcp__x"):
        assert qr.derive_rules(tool, {"command": "ls", "file_path": "/etc/passwd"}) == []


def test_derive_never_raises_on_hostile_input():
    assert qr.derive_rules("Bash", {"command": "ls " + "x" * 10000}) == []
    assert qr.derive_rules("Bash", {"command": "ls\x00x; ls\x07"}) == []
    for odd in (None, "ls", ["ls"], 5, {"command": None}, {"command": 5}, {"command": ["ls"]}):
        assert qr.derive_rules("Bash", odd) == []
    assert qr.derive_rules(None, {"command": "ls"}) == []
    assert qr.derive_rules("Bash", {"command": "ls " + "'" * 9999}) == []


def test_every_derived_rule_passes_the_shape_check_without_privilege():
    rules = qr.derive_rules("Bash", {"command": DT})
    assert qr.check_rules(rules, "Bash", []) is None


def test_the_sidecar_round_trip_with_and_without_the_flag(tmp_path):
    rule = {"toolName": "Bash", "ruleContent": "./dt.sh act:*"}
    qr.write_remember("c1", "Bash", [rule], tmp_path, derived=True)
    assert qr.read_remember("c1", tmp_path) == {"tool": "Bash", "rules": [rule], "derived": True}
    qr.write_remember("c1", "Bash", [NPM], tmp_path)
    assert qr.read_remember("c1", tmp_path)["derived"] is False
    qr.remember_path("c1", tmp_path).write_text(json.dumps({"tool": "Bash", "rules": [], "derived": "yes"}))
    assert qr.read_remember("c1", tmp_path)["derived"] is False  # only a real true counts; old sidecars have none


def test_hook_keeps_a_derived_rule_when_there_is_no_suggestion(tmp_path):
    w = World(tmp_path, answer="Allow", answer_after=2)
    seen = _sidecar_while_waiting(w, perm_input(tool_input={"command": DT}))
    assert [r["ruleContent"] for r in seen["rules"]] == ["./dt.sh act:*", "./shot.sh 14-publish:*"]
    assert seen["derived"] is True


def test_hook_does_not_derive_when_claude_code_suggested(tmp_path):
    w = World(tmp_path, answer="Allow", answer_after=2)
    inp = {**perm_input(tool_input={"command": DT}), **suggest({"toolName": "Bash", "ruleContent": "npm test"})}
    seen = _sidecar_while_waiting(w, inp)
    assert seen["rules"] == [NPM] and seen["derived"] is False


def test_hook_derives_nothing_for_a_wrapper(tmp_path):
    w = World(tmp_path, answer="Allow", answer_after=2)
    seen = _sidecar_while_waiting(w, perm_input(tool_input={"command": "python3 x.py"}))
    assert seen["rules"] == [] and seen["derived"] is False
