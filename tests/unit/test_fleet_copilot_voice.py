"""Unit tests for `fleet-copilot-voice` backend (Soniox fallback, ds/dd, meeting-copilot)."""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from set_orch.api import fleet_copilot as api_fc
from set_orch.api import media as api_media
from set_orch.fleet import copilot_bridge as cb
from set_orch.fleet.owner_client import OwnerClientError


def _req(origin: str | None = None, host: str = "127.0.0.1:7400"):
    headers = {"host": host}
    if origin is not None:
        headers["origin"] = origin
    return SimpleNamespace(headers=headers)


# --------------------------------------------------------------------------- #
# Soniox key fallback + same-origin guard (`GET /api/soniox-key`)
# --------------------------------------------------------------------------- #


def test_soniox_key_falls_back_to_set_copilot_env_file(tmp_path, monkeypatch):
    monkeypatch.delenv("SONIOX_API_KEY", raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    env_file = tmp_path / "set-copilot" / ".env"
    env_file.parent.mkdir(parents=True)
    env_file.write_text('# comment\nexport SONIOX_API_KEY="sk-from-copilot-env"\n', encoding="utf-8")

    out = asyncio.run(api_media.get_soniox_key(_req(origin="http://127.0.0.1:7400")))
    assert out == {"api_key": "sk-from-copilot-env"}


def test_soniox_key_prefers_process_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("SONIOX_API_KEY", "sk-from-process")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    env_file = tmp_path / "set-copilot" / ".env"
    env_file.parent.mkdir(parents=True)
    env_file.write_text("SONIOX_API_KEY=sk-from-file\n", encoding="utf-8")

    out = asyncio.run(api_media.get_soniox_key(_req()))
    assert out == {"api_key": "sk-from-process"}


def test_soniox_key_returns_404_when_absent_everywhere(tmp_path, monkeypatch):
    monkeypatch.delenv("SONIOX_API_KEY", raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    with pytest.raises(HTTPException) as exc:
        asyncio.run(api_media.get_soniox_key(_req()))
    assert exc.value.status_code == 404


def test_same_origin_guard_rejects_cross_origin_requests(tmp_path, monkeypatch):
    monkeypatch.setenv("SONIOX_API_KEY", "sk-secret")
    with pytest.raises(HTTPException) as exc:
        asyncio.run(api_media.get_soniox_key(_req(origin="https://evil.example", host="127.0.0.1:7400")))
    assert exc.value.status_code == 403

    with pytest.raises(HTTPException) as exc2:
        api_fc.fleet_copilot_state(_req(origin="https://evil.example", host="127.0.0.1:7400"))
    assert exc2.value.status_code == 403

    # A meeting's wall is served on another port of the dashboard's own address: not the same site.
    for origin, host in (("http://100.64.0.9:4210", "100.64.0.9:7400"), ("http://box.ts.net:4210", "box.ts.net")):
        assert api_media.check_same_origin(origin, host)
    assert api_media.check_same_origin("http://100.64.0.9:7400", "100.64.0.9:7400") is None
    assert api_media.check_same_origin("http://localhost:5173", "127.0.0.1:7400") is None  # the dev server

    # Same-origin tailnet host is allowed
    out = asyncio.run(api_media.get_soniox_key(_req(origin="https://box.tailnet.ts.net", host="box.tailnet.ts.net")))
    assert out == {"api_key": "sk-secret"}


# --------------------------------------------------------------------------- #
# copilot_bridge unit tests
# --------------------------------------------------------------------------- #


def test_session_dir_rejects_traversal_and_falls_back_to_shared(tmp_path):
    assert cb.session_dir(str(tmp_path), "abc-123") == tmp_path / ".set" / "copilot" / "abc-123"
    assert cb.session_dir(str(tmp_path), "../evil") == tmp_path / ".set" / "copilot" / "shared"
    assert cb.session_dir(str(tmp_path), None) == tmp_path / ".set" / "copilot" / "shared"


@pytest.mark.parametrize("raw,expected", [
    ("http://127.0.0.1:4210/wall\n", "http://127.0.0.1:4210/wall"),
    ("https://example.ts.net/wall", "https://example.ts.net/wall"),
    ("http://:80/wall", None),
    ("javascript:alert(1)", None),
    ("file:///etc/passwd", None),
    ("not a url", None),
    ("", None),
])
def test_safe_http_url_filters_unsafe_schemes_and_empty_hosts(raw, expected):
    assert cb.safe_http_url(raw) == expected


def test_inspect_dir_distinguishes_modes_rejects_reused_pid_and_unsafe_wall(tmp_path):
    rdir = tmp_path / ".set" / "copilot" / "sess-1"
    rdir.mkdir(parents=True)
    (rdir / "capture.pid").write_text("4242\n", encoding="utf-8")
    (rdir / "wall.pid").write_text("4243\n", encoding="utf-8")
    (rdir / "wall.url").write_text("http://127.0.0.1:4321/wall\n", encoding="utf-8")
    (rdir / "mirror.pid").write_text("4244\n", encoding="utf-8")
    (rdir / "wall-mirror.enabled").write_text("", encoding="utf-8")

    meeting = cb.inspect_dir(
        rdir,
        pid_alive=lambda p: p in (4242, 4243, 4244),
        read_cmdline=lambda p: "node set-copilot capture --max-minutes 360" if p == 4242 else "",
    )
    assert meeting["active"] is True
    assert meeting["mode"] == "meeting"
    assert meeting["wall_url"] == "http://127.0.0.1:4321/wall"
    assert meeting["mirror"] is True

    dictation = cb.inspect_dir(
        rdir,
        pid_alive=lambda p: p == 4242,
        read_cmdline=lambda p: "node set-copilot capture --mic-only --max-minutes 30",
    )
    assert dictation["active"] is True
    assert dictation["mode"] == "dictation"

    # Unreadable cmdline on alive PID reports mode="unknown" rather than misclassifying as meeting
    unknown = cb.inspect_dir(rdir, pid_alive=lambda p: p == 4242, read_cmdline=lambda _p: "")
    assert unknown["active"] is True and unknown["mode"] == "unknown"

    # Reused PID belonging to an unrelated process is treated as inactive
    reused = cb.inspect_dir(rdir, pid_alive=lambda p: p == 4242, read_cmdline=lambda _p: "/usr/bin/python3 server.py")
    assert reused["active"] is False and reused["mode"] is None

    # Unsafe wall.url is dropped even when wall.pid is alive
    (rdir / "wall.url").write_text("javascript:alert(1)\n", encoding="utf-8")
    unsafe = cb.inspect_dir(
        rdir,
        pid_alive=lambda p: p in (4242, 4243),
        read_cmdline=lambda _p: "node set-copilot capture",
    )
    assert unsafe["wall_url"] is None


def test_agent_copilot_state_does_not_bleed_shared_into_named_session(tmp_path):
    shared = tmp_path / ".set" / "copilot" / "shared"
    shared.mkdir(parents=True)
    (shared / "capture.pid").write_text("4242\n", encoding="utf-8")

    named = cb.agent_copilot_state(
        str(tmp_path), "sess-own",
        pid_alive=lambda p: p == 4242,
        read_cmdline=lambda _p: "node set-copilot capture --mic-only",
    )
    assert named["active"] is False

    unscoped = cb.agent_copilot_state(
        str(tmp_path), None,
        pid_alive=lambda p: p == 4242,
        read_cmdline=lambda _p: "node set-copilot capture --mic-only",
    )
    assert unscoped["active"] is True


def test_clean_dictation_output_strips_real_set_copilot_and_bracketed_status_lines():
    # Fixture includes real `set-copilot stop --print` lines measured on this host
    raw = (
        "[set-copilot] Capture already stopped\n"
        "[set-copilot] Transcript saved: /tmp/transcript.jsonl\n"
        "[set-copilot] Readable:         /tmp/transcript.md\n"
        "[set-copilot] Structured:       /tmp/transcript-stitched.jsonl\n"
        "[set-copilot] Not saved to the repo (public remote)\n"
        "[voice-cli] Stopped capture (pid 999)\n"
        "Implement the dictation button in every window.\n"
        "Also wire meeting copilot.\n"
    )
    assert cb.clean_dictation_output(raw) == (
        "Implement the dictation button in every window.\n"
        "Also wire meeting copilot."
    )
    assert cb.clean_dictation_output("[set-copilot] No capture running\n") == ""


def test_meeting_command_builds_expected_variants():
    assert cb.meeting_command("start") == "/meeting-copilot start wall"
    assert cb.meeting_command("start", mode="lite", wall=True, mirror=True) == "/meeting-copilot start --lite wall mirror"
    assert cb.meeting_command("start", mode="zero", wall=False, mirror=True) == "/meeting-copilot start --zero"
    assert cb.meeting_command("stop") == "/meeting-copilot stop"


def test_start_and_stop_dictation_enforce_mode_conflicts(tmp_path):
    rdir = tmp_path / ".set" / "copilot" / "sid-meet"
    rdir.mkdir(parents=True)
    (rdir / "capture.pid").write_text("8888\n", encoding="utf-8")

    with pytest.raises(cb.CopilotConflict):
        cb.start_dictation(
            str(tmp_path), "sid-meet",
            which=lambda _: "/usr/bin/set-copilot",
            pid_alive=lambda p: p == 8888,
            read_cmdline=lambda _p: "node set-copilot capture --max-minutes 360",
        )

    with pytest.raises(cb.CopilotConflict):
        cb.stop_dictation(
            str(tmp_path), "sid-meet",
            which=lambda _: "/usr/bin/set-copilot",
            pid_alive=lambda p: p == 8888,
            read_cmdline=lambda _p: "node set-copilot capture --max-minutes 360",
        )


def test_start_and_stop_dictation_scope_env_and_handle_idempotency(tmp_path):
    calls = []

    def fake_run(argv, *, cwd, env, timeout):
        calls.append((list(argv), cwd, env["SET_COPILOT_DIR"]))
        if "capture" in argv:
            rdir = Path(env["SET_COPILOT_DIR"])
            (rdir / "capture.pid").write_text("9999\n", encoding="utf-8")
            return SimpleNamespace(returncode=0, stdout="[set-copilot] started\n", stderr="")
        return SimpleNamespace(
            returncode=0,
            stdout="[set-copilot] Stopped capture (pid 9999)\nFix the navbar layout.\n",
            stderr="",
        )

    res1 = cb.start_dictation(
        str(tmp_path), "sid-1", max_minutes=15,
        which=lambda _: "/usr/bin/set-copilot",
        run=fake_run,
        pid_alive=lambda p: False,
    )
    assert res1["ok"] is True and res1["already_active"] is False
    assert calls[0][0] == ["/usr/bin/set-copilot", "capture", "--mic-only", "--max-minutes", "15", "--detach"]
    assert calls[0][2] == str(tmp_path / ".set" / "copilot" / "sid-1")

    res2 = cb.start_dictation(
        str(tmp_path), "sid-1",
        which=lambda _: "/usr/bin/set-copilot",
        run=fake_run,
        pid_alive=lambda p: p == 9999,
        read_cmdline=lambda p: "node set-copilot capture --mic-only",
    )
    assert res2["already_active"] is True
    assert len(calls) == 1

    stopped = cb.stop_dictation(
        str(tmp_path), "sid-1",
        which=lambda _: "/usr/bin/set-copilot",
        run=fake_run,
        pid_alive=lambda p: p == 9999,
        read_cmdline=lambda p: "node set-copilot capture --mic-only",
    )
    assert stopped == {"ok": True, "text": "Fix the navbar layout.", "empty": False}
    assert calls[-1][0] == ["/usr/bin/set-copilot", "stop", "--print"]


# --------------------------------------------------------------------------- #
# API endpoint tests (`fleet_copilot.py`) — C1/W3 terminal safety + launch
# --------------------------------------------------------------------------- #


def _listing(tmp_path, **agent_over):
    agent = {"pid": 100, "terminal_label": "demo-1", "cwd": str(tmp_path), "session_id": "s-1", **agent_over}
    return {"projects": [{"name": "demo", "agents": [agent]}], "unattached": []}


def test_api_dictate_stop_types_into_pty_and_skips_when_empty(tmp_path, monkeypatch):
    monkeypatch.setattr(api_fc.fleet_api, "fleet_agents_route", lambda **kw: _listing(tmp_path))
    monkeypatch.setattr(api_fc.drafts, "stands", lambda _l, **_kw: False)
    typed = []
    monkeypatch.setattr(api_fc.takeover, "owner_type", lambda label, line: typed.append((label, line)))

    monkeypatch.setattr(api_fc.cb, "stop_dictation", lambda cwd, sid: {"ok": True, "text": "Hello fleet", "empty": False})
    res = api_fc.fleet_agent_dictate_stop("demo-1", _req(), api_fc.DictateStopBody(submit=True))
    assert res == {"ok": True, "label": "demo-1", "text": "Hello fleet", "empty": False, "submitted": True}
    assert typed == [("demo-1", "Hello fleet")]

    typed.clear()
    monkeypatch.setattr(api_fc.cb, "stop_dictation", lambda cwd, sid: {"ok": True, "text": "", "empty": True})
    res_empty = api_fc.fleet_agent_dictate_stop("demo-1", _req(), api_fc.DictateStopBody(submit=True))
    assert res_empty == {"ok": True, "label": "demo-1", "text": "", "empty": True, "submitted": False}
    assert typed == []


def test_api_dictate_stop_refuses_dialog_draft_and_command_prefix_and_preserves_text(tmp_path, monkeypatch):
    typed = []
    monkeypatch.setattr(api_fc.takeover, "owner_type", lambda label, line: typed.append((label, line)))
    monkeypatch.setattr(api_fc.cb, "stop_dictation", lambda cwd, sid: {"ok": True, "text": "Keep going", "empty": False})

    # Open permission/question dialog -> 409 preserving transcript
    monkeypatch.setattr(api_fc.fleet_api, "fleet_agents_route", lambda **kw: _listing(tmp_path, attention="prompt"))
    monkeypatch.setattr(api_fc.drafts, "stands", lambda _l, **_kw: False)
    with pytest.raises(HTTPException) as exc1:
        api_fc.fleet_agent_dictate_stop("demo-1", _req(), api_fc.DictateStopBody(submit=True))
    assert exc1.value.status_code == 409
    assert exc1.value.detail["error"] == "dialog-open"
    assert exc1.value.detail["text"] == "Keep going"

    # Half-written draft -> 409 preserving transcript
    monkeypatch.setattr(api_fc.fleet_api, "fleet_agents_route", lambda **kw: _listing(tmp_path, attention="input"))
    monkeypatch.setattr(api_fc.drafts, "stands", lambda _l, **_kw: True)
    with pytest.raises(HTTPException) as exc2:
        api_fc.fleet_agent_dictate_stop("demo-1", _req(), api_fc.DictateStopBody(submit=True))
    assert exc2.value.status_code == 409
    assert exc2.value.detail["error"] == "draft-open"
    assert exc2.value.detail["text"] == "Keep going"

    # Command prefix (! / # @) -> 409 preserving transcript
    monkeypatch.setattr(api_fc.drafts, "stands", lambda _l, **_kw: False)
    monkeypatch.setattr(api_fc.cb, "stop_dictation", lambda cwd, sid: {"ok": True, "text": "!rm -rf /tmp/x", "empty": False})
    with pytest.raises(HTTPException) as exc3:
        api_fc.fleet_agent_dictate_stop("demo-1", _req(), api_fc.DictateStopBody(submit=True))
    assert exc3.value.status_code == 409
    assert exc3.value.detail["error"] == "command-prefix"
    assert exc3.value.detail["text"] == "!rm -rf /tmp/x"

    # PTY write error -> 503 preserving transcript
    monkeypatch.setattr(api_fc.cb, "stop_dictation", lambda cwd, sid: {"ok": True, "text": "Saved words", "empty": False})
    monkeypatch.setattr(api_fc.takeover, "owner_type", lambda *_a: (_ for _ in ()).throw(OwnerClientError("boom")))
    with pytest.raises(HTTPException) as exc4:
        api_fc.fleet_agent_dictate_stop("demo-1", _req(), api_fc.DictateStopBody(submit=True))
    assert exc4.value.status_code == 503
    assert exc4.value.detail["text"] == "Saved words"
    assert typed == []


def test_api_meeting_start_and_stop_check_dialog_and_type_commands(tmp_path, monkeypatch):
    monkeypatch.setattr(api_fc.fleet_api, "fleet_agents_route", lambda **kw: _listing(tmp_path))
    monkeypatch.setattr(api_fc.drafts, "stands", lambda _l, **_kw: False)
    typed = []
    monkeypatch.setattr(api_fc.takeover, "owner_type", lambda label, line: typed.append((label, line)))

    r1 = api_fc.fleet_agent_meeting_start("demo-1", _req(), api_fc.MeetingStartBody(mode="lite", wall=True, mirror=True))
    assert r1["command"] == "/meeting-copilot start --lite wall mirror"
    r2 = api_fc.fleet_agent_meeting_stop("demo-1", _req())
    assert r2["command"] == "/meeting-copilot stop"
    assert typed == [
        ("demo-1", "/meeting-copilot start --lite wall mirror"),
        ("demo-1", "/meeting-copilot stop"),
    ]

    # A session fed by a browser is told so, on the same line.
    api_fc.fleet_agent_meeting_start("demo-1", _req(), api_fc.MeetingStartBody(wall=False, remote_mic=True))
    line = typed[-1][1]
    assert line.startswith("/meeting-copilot start (") and "another device" in line and "\n" not in line
    # Without a wall the word must not appear: the skill reads it as an option.
    assert "wall" not in line and "wall" not in cb.remote_mic_hint(True)

    # Refuses when dialog is open
    monkeypatch.setattr(api_fc.fleet_api, "fleet_agents_route", lambda **kw: _listing(tmp_path, attention="prompt"))
    with pytest.raises(HTTPException) as exc:
        api_fc.fleet_agent_meeting_stop("demo-1", _req())
    assert exc.value.status_code == 409


def test_api_meeting_launch_starts_dedicated_anthropic_agent(tmp_path, monkeypatch):
    monkeypatch.setattr(api_fc, "load_projects", lambda: [{"name": "demo", "path": str(tmp_path)}])
    started_bodies = []

    def fake_start(body):
        started_bodies.append(body)
        return {"label": body.label, "pid": 555}

    monkeypatch.setattr(api_fc.fleet_api, "fleet_start_agent", fake_start)
    out = api_fc.fleet_copilot_meeting_launch(
        api_fc.MeetingLaunchBody(project="demo", mode="default", wall=True, mirror=False),
        _req(),
    )
    assert out["ok"] is True
    assert out["command"] == "/meeting-copilot start wall"
    assert len(started_bodies) == 1
    body = started_bodies[0]
    assert body.provider == "anthropic"
    assert body.requested_by == "operator"
    assert body.cwd == str(tmp_path)
    assert "/meeting-copilot start wall" in body.mandate.goal
    assert "another device" not in body.mandate.goal
    api_fc.fleet_copilot_meeting_launch(api_fc.MeetingLaunchBody(project="demo", remote_mic=True), _req())
    assert "another device" in started_bodies[1].mandate.goal


def test_the_wall_link_leads_to_the_wall_from_the_host_and_from_another_device(tmp_path, monkeypatch):
    monkeypatch.setattr(api_fc.fleet_api, "fleet_agents_route", lambda **kw: _listing(tmp_path))
    walls = {"wall_url": "http://localhost:4210"}
    monkeypatch.setattr(api_fc.cb, "agent_copilot_state", lambda _c, _s: walls)
    shared = []

    async def share(key, url, still_there):
        shared.append((key, url, still_there()))
        return "http://100.64.0.9:4210/"

    monkeypatch.setattr(api_fc.wall_share, "share", share)

    def go(host, **headers):
        req = _req(host=host)
        req.headers.update(headers)
        return asyncio.run(api_fc.fleet_agent_wall("demo-1", req)).headers["location"]

    assert go("localhost:7400") == "http://localhost:4210" and shared == []
    assert go("box.example.ts.net") == "http://100.64.0.9:4210/"
    assert shared == [(str(cb.session_dir(str(tmp_path), "s-1")), "http://localhost:4210", True)]
    with pytest.raises(HTTPException) as exc:
        go("box.example.ts.net", **{"sec-fetch-site": "cross-site"})
    assert exc.value.status_code == 403
    walls["wall_url"] = None
    with pytest.raises(HTTPException) as exc:
        go("box.example.ts.net")
    assert exc.value.status_code == 404


def test_api_dictate_stop_rechecks_state_after_stop_and_preserves_text(tmp_path, monkeypatch):
    import subprocess

    real_stop = cb.stop_dictation
    typed = []
    monkeypatch.setattr(api_fc.takeover, "owner_type", lambda label, line: typed.append((label, line)))
    monkeypatch.setattr(api_fc.drafts, "stands", lambda _l, **_kw: False)
    monkeypatch.setattr(api_fc.cb, "stop_dictation", lambda cwd, sid: {"ok": True, "text": "Important instruction", "empty": False})

    # 1. Free before stop, permission dialog opens during stop -> 409 with text
    seq1 = iter([_listing(tmp_path, attention="input"), _listing(tmp_path, attention="prompt")])
    monkeypatch.setattr(api_fc.fleet_api, "fleet_agents_route", lambda **kw: next(seq1))
    with pytest.raises(HTTPException) as exc1:
        api_fc.fleet_agent_dictate_stop("demo-1", _req(), api_fc.DictateStopBody(submit=True))
    assert exc1.value.status_code == 409
    assert exc1.value.detail["error"] == "dialog-open"
    assert exc1.value.detail["text"] == "Important instruction"

    # 2. Free before stop, runtime_status becomes "waiting" (even with need_input) -> 409 with text
    seq2 = iter([_listing(tmp_path), _listing(tmp_path, runtime_status="waiting", handover="need_input")])
    monkeypatch.setattr(api_fc.fleet_api, "fleet_agents_route", lambda **kw: next(seq2))
    with pytest.raises(HTTPException) as exc2:
        api_fc.fleet_agent_dictate_stop("demo-1", _req(), api_fc.DictateStopBody(submit=True))
    assert exc2.value.status_code == 409
    assert exc2.value.detail["text"] == "Important instruction"

    # 3. Free before stop, agent exits during stop -> 409 preserving text (not bare 404)
    seq3 = iter([_listing(tmp_path), {"projects": [], "unattached": []}])
    monkeypatch.setattr(api_fc.fleet_api, "fleet_agents_route", lambda **kw: next(seq3))
    with pytest.raises(HTTPException) as exc3:
        api_fc.fleet_agent_dictate_stop("demo-1", _req(), api_fc.DictateStopBody(submit=True))
    assert exc3.value.status_code == 409
    assert exc3.value.detail["error"] == "agent-gone"
    assert exc3.value.detail["text"] == "Important instruction"
    assert typed == []

    # 4. Timeout during stop recovers printed text into CopilotError.text -> HTTP 502 with detail.text
    def timeout_run(*_a, **_kw):
        raise subprocess.TimeoutExpired(
            cmd=["set-copilot", "stop", "--print"],
            timeout=20.0,
            output=b"[set-copilot] Stopped capture (pid 1)\nRecovered despite handover timeout.\n",
        )

    with pytest.raises(cb.CopilotError) as cerr:
        real_stop(
            str(tmp_path), "sid-to",
            which=lambda _: "/usr/bin/set-copilot",
            run=timeout_run,
            pid_alive=lambda _p: False,
        )
    assert cerr.value.text == "Recovered despite handover timeout."

    monkeypatch.setattr(api_fc.fleet_api, "fleet_agents_route", lambda **kw: _listing(tmp_path))
    monkeypatch.setattr(api_fc.cb, "stop_dictation", lambda *_a, **_kw: (_ for _ in ()).throw(cerr.value))
    with pytest.raises(HTTPException) as exc4:
        api_fc.fleet_agent_dictate_stop("demo-1", _req(), api_fc.DictateStopBody(submit=True))
    assert exc4.value.status_code == 502
    assert exc4.value.detail["text"] == "Recovered despite handover timeout."


def test_dictate_stop_submit_false_marks_draft_standing_w3(tmp_path, monkeypatch):
    """W3: writing dictated text with submit=False feeds drafts so capture/copilot sends will not collide."""
    from set_orch.fleet import drafts

    written = []

    class _FakeOwnerClient:
        def write(self, label: str, data: bytes) -> None:
            written.append((label, data))

    monkeypatch.setattr(api_fc.fleet_api, "fleet_agents_route", lambda **kw: _listing(tmp_path))
    monkeypatch.setattr(api_fc.cb, "stop_dictation", lambda *_a, **_kw: {"text": "Dictated draft", "empty": False})
    monkeypatch.setattr(api_fc, "OwnerClient", _FakeOwnerClient)
    drafts.feed("demo-1", b"\r")
    try:
        res = api_fc.fleet_agent_dictate_stop("demo-1", _req(), api_fc.DictateStopBody(submit=False))
        assert res["ok"] is True and res["submitted"] is False
        assert written == [("demo-1", b"Dictated draft")]
        assert drafts.stands("demo-1") is True
    finally:
        drafts.feed("demo-1", b"\r")


def test_api_dictate_deliver_types_browser_text_under_the_same_checks(tmp_path, monkeypatch):
    """Text dictated on the browser's microphone never touches the host capture."""
    monkeypatch.setattr(api_fc.fleet_api, "fleet_agents_route", lambda **kw: _listing(tmp_path))
    monkeypatch.setattr(api_fc.drafts, "stands", lambda _l, **_kw: False)
    monkeypatch.setattr(api_fc.cb, "stop_dictation", lambda *_a: pytest.fail("no host capture to stop"))
    typed = []
    monkeypatch.setattr(api_fc.takeover, "owner_type", lambda label, line: typed.append((label, line)))

    res = api_fc.fleet_agent_dictate_deliver("demo-1", api_fc.DictateDeliverBody(text=" Hello fleet "), _req())
    assert res == {"ok": True, "label": "demo-1", "text": "Hello fleet", "empty": False, "submitted": True}
    assert typed == [("demo-1", "Hello fleet")]

    assert api_fc.fleet_agent_dictate_deliver("demo-1", api_fc.DictateDeliverBody(text="  "), _req())["empty"] is True

    for text, over, error in (("Keep it", {"attention": "prompt"}, "dialog-open"), ("/clear", {}, "command-prefix")):
        monkeypatch.setattr(api_fc.fleet_api, "fleet_agents_route", lambda _o=over, **kw: _listing(tmp_path, **_o))
        with pytest.raises(HTTPException) as exc:
            api_fc.fleet_agent_dictate_deliver("demo-1", api_fc.DictateDeliverBody(text=text), _req())
        assert exc.value.status_code == 409
        assert exc.value.detail["error"] == error
        assert exc.value.detail["text"] == text

    with pytest.raises(HTTPException) as foreign:
        api_fc.fleet_agent_dictate_deliver(
            "demo-1", api_fc.DictateDeliverBody(text="Hello"), _req(origin="https://evil.example"))
    assert foreign.value.status_code == 403
    assert len(typed) == 1
