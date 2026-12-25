"""Tests for notification helpers (Discord webhook, Resend email, notify-email.sh)."""

import http.client
import json
import logging
import os
import stat
import subprocess
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch


class _FakeResponse:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class TestResolveWebhookUrl:
    """Test _resolve_webhook_url() priority order."""

    def setup_method(self):
        # Reset cache between tests
        import set_orch.notifications as n
        n._webhook_url_cache = None
        n._webhook_url_resolved = False

    def test_env_var_highest_priority(self):
        from set_orch.notifications import _resolve_webhook_url
        with patch.dict(os.environ, {"DISCORD_WEBHOOK_URL": "https://env.example.com/webhook"}):
            assert _resolve_webhook_url() == "https://env.example.com/webhook"

    def test_discord_json_fallback(self, tmp_path):
        from set_orch.notifications import _resolve_webhook_url

        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("DISCORD_WEBHOOK_URL", None)
            with patch("set_orch.notifications.Path.home", return_value=tmp_path / "fake"):
                config_dir = tmp_path / "fake" / ".config" / "set-core"
                config_dir.mkdir(parents=True)
                (config_dir / "discord.json").write_text(
                    json.dumps({"webhook_url": "https://json.example.com/webhook"})
                )
                url = _resolve_webhook_url()
                assert url == "https://json.example.com/webhook"

    def test_returns_empty_when_nothing_configured(self):
        from set_orch.notifications import _resolve_webhook_url
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("DISCORD_WEBHOOK_URL", None)
            with patch("set_orch.notifications.Path.home", return_value=Path("/nonexistent")):
                assert _resolve_webhook_url() == ""


class TestSendDiscordWebhook:
    """Test _send_discord_webhook() uses no-redirect urllib (no curl argv) and safe logging."""

    def test_normal_urgency_green(self):
        from set_orch.notifications import _NO_REDIRECT_OPENER, _send_discord_webhook
        with patch.object(_NO_REDIRECT_OPENER, "open", return_value=_FakeResponse()) as mock_open, \
             patch("subprocess.run") as mock_run:
            _send_discord_webhook(
                "https://example.com/webhook/SECRET_TOKEN",
                "change merged: auth", "25K tokens", "normal", "micro-web",
            )
            mock_run.assert_not_called()
            mock_open.assert_called_once()
            req = mock_open.call_args[0][0]
            assert req.full_url == "https://example.com/webhook/SECRET_TOKEN"
            assert req.get_method() == "POST"
            assert req.get_header("Content-type") == "application/json"
            payload = json.loads(req.data.decode("utf-8"))
            assert payload["embeds"][0]["color"] == 0x2ECC71
            assert "auth" in payload["embeds"][0]["title"]
            assert payload["embeds"][0]["footer"]["text"] == "micro-web"

    def test_critical_urgency_red(self):
        from set_orch.notifications import _NO_REDIRECT_OPENER, _send_discord_webhook
        with patch.object(_NO_REDIRECT_OPENER, "open", return_value=_FakeResponse()) as mock_open:
            _send_discord_webhook(
                "https://example.com/webhook",
                "STUCK", "no progress", "critical", "test-proj",
            )
            req = mock_open.call_args[0][0]
            payload = json.loads(req.data.decode("utf-8"))
            assert payload["embeds"][0]["color"] == 0xE74C3C

    def test_truncates_long_body(self):
        from set_orch.notifications import _NO_REDIRECT_OPENER, _send_discord_webhook
        with patch.object(_NO_REDIRECT_OPENER, "open", return_value=_FakeResponse()) as mock_open:
            _send_discord_webhook(
                "https://example.com/webhook",
                "title", "x" * 3000, "normal", "proj",
            )
            req = mock_open.call_args[0][0]
            payload = json.loads(req.data.decode("utf-8"))
            assert len(payload["embeds"][0]["description"]) == 2000

    def test_rejects_non_https_whitespace_and_control_chars(self, caplog):
        from set_orch.notifications import _NO_REDIRECT_OPENER, _send_discord_webhook
        with caplog.at_level(logging.WARNING, logger="set_orch.notifications"), \
             patch.object(_NO_REDIRECT_OPENER, "open") as mock_open:
            _send_discord_webhook("file:///etc/passwd", "t", "b", "normal", "p")
            _send_discord_webhook("http://example.com/wh", "t", "b", "normal", "p")
            _send_discord_webhook("https://example.com/wh\r\nX: y", "t", "b", "normal", "p")
            _send_discord_webhook(
                "https://example.com/api/webhooks/1/SECRET TOKEN", "t", "b", "normal", "p"
            )
            mock_open.assert_not_called()
        assert "SECRET" not in caplog.text
        assert "TOKEN" not in caplog.text

    def test_error_logs_only_exception_type_and_status_not_webhook_url(self, caplog):
        from set_orch.notifications import _NO_REDIRECT_OPENER, _send_discord_webhook
        secret_url = "https://discord.com/api/webhooks/12345/SUPER_SECRET_TOKEN"
        errors = [
            urllib.error.URLError(f"timed out talking to {secret_url}"),
            http.client.InvalidURL(f"URL can't contain control characters. '{secret_url}'"),
            urllib.error.HTTPError(secret_url, 429, "Too Many Requests", {}, None),
        ]
        for err in errors:
            caplog.clear()
            with caplog.at_level(logging.WARNING, logger="set_orch.notifications"), \
                 patch.object(_NO_REDIRECT_OPENER, "open", side_effect=err):
                _send_discord_webhook(secret_url, "t", "b", "normal", "p")
            assert type(err).__name__ in caplog.text
            assert "SUPER_SECRET_TOKEN" not in caplog.text
            assert secret_url not in caplog.text
        assert "HTTP 429" in caplog.text

    def test_malformed_url_does_not_raise_or_leak(self, caplog):
        from set_orch.notifications import _NO_REDIRECT_OPENER, _send_discord_webhook
        with caplog.at_level(logging.WARNING, logger="set_orch.notifications"), \
             patch.object(_NO_REDIRECT_OPENER, "open") as mock_open:
            _send_discord_webhook("https://[bad/SECRET_TOKEN", "t", "b", "normal", "p")
            mock_open.assert_not_called()
        assert "ValueError" in caplog.text
        assert "SECRET_TOKEN" not in caplog.text

    def test_no_redirect_handler_refuses_redirects(self):
        from set_orch.notifications import _NO_REDIRECT_OPENER, _NoRedirectHandler
        assert any(isinstance(h, _NoRedirectHandler) for h in _NO_REDIRECT_OPENER.handlers)
        handler = _NoRedirectHandler()
        req = urllib.request.Request("https://api.resend.com/emails", data=b"{}", method="POST")
        assert handler.redirect_request(req, None, 302, "Found", {}, "https://evil.example/") is None


class TestSendEmail:
    """Test _send_email() uses no-redirect urllib, strips CR/LF from key, and logs safely."""

    def test_sends_via_urllib_without_subprocess_and_strips_crlf(self):
        from set_orch.notifications import _NO_REDIRECT_OPENER, _send_email
        env = {
            "RESEND_API_KEY": "re_test_secret\r\nX-Injected: bad",
            "RESEND_TO": "dev@example.com",
            "RESEND_FROM": "bot@example.com",
        }
        with patch.dict(os.environ, env, clear=False), \
             patch.object(_NO_REDIRECT_OPENER, "open", return_value=_FakeResponse()) as mock_open, \
             patch("subprocess.run") as mock_run:
            _send_email("Done", "All green", "normal", "demo")
            mock_run.assert_not_called()
            mock_open.assert_called_once()
            req = mock_open.call_args[0][0]
            assert req.full_url == "https://api.resend.com/emails"
            assert req.get_header("Authorization") == "Bearer re_test_secretX-Injected: bad"
            assert "\r" not in req.get_header("Authorization")
            assert "\n" not in req.get_header("Authorization")
            payload = json.loads(req.data.decode("utf-8"))
            assert payload["to"] == ["dev@example.com"]
            assert payload["from"] == "bot@example.com"

    def test_error_logs_only_exception_type_not_api_key(self, caplog):
        from set_orch.notifications import _NO_REDIRECT_OPENER, _send_email
        secret_key = "re_live_SUPER_SECRET_KEY_999"
        env = {
            "RESEND_API_KEY": secret_key,
            "RESEND_TO": "dev@example.com",
        }
        for err in (
            TimeoutError(f"failed with Authorization: Bearer {secret_key}"),
            http.client.BadStatusLine(f"bad line with {secret_key}"),
        ):
            caplog.clear()
            with patch.dict(os.environ, env, clear=False), \
                 caplog.at_level(logging.WARNING, logger="set_orch.notifications"), \
                 patch.object(_NO_REDIRECT_OPENER, "open", side_effect=err):
                _send_email("Done", "Body", "normal", "demo")
            assert type(err).__name__ in caplog.text
            assert secret_key not in caplog.text


class TestNotifyEmailSh:
    """Test lib/notify-email.sh passes Authorization via stdin (-H @-), not argv."""

    def test_curl_receives_api_key_on_stdin_not_argv_and_strips_crlf(self, tmp_path):
        fake_bin = tmp_path / "bin"
        fake_bin.mkdir()
        argv_log = tmp_path / "curl_argv.txt"
        stdin_log = tmp_path / "curl_stdin.txt"
        fake_curl = fake_bin / "curl"
        fake_curl.write_text(
            "#!/usr/bin/env bash\n"
            f'printf "%s\\n" "$@" > "{argv_log}"\n'
            f'cat > "{stdin_log}"\n'
            'printf \'{"id":"re_test_123"}\\n200\\n\'\n'
        )
        fake_curl.chmod(fake_curl.stat().st_mode | stat.S_IXUSR)

        repo_root = Path(__file__).resolve().parents[2]
        script = repo_root / "lib" / "notify-email.sh"
        secret = "re_bash_SUPER_SECRET_KEY"

        env = os.environ.copy()
        env["PATH"] = f"{fake_bin}:{env.get('PATH', '')}"
        env["RESEND_API_KEY"] = f"{secret}\r\n"
        env["RESEND_FROM"] = "bot@example.com"
        env["RESEND_TO"] = "dev@example.com"

        res = subprocess.run(
            ["bash", "-c", f'source "{script}" && send_email "Test Subject" "<p>Hi</p>"'],
            cwd=str(tmp_path),
            env=env,
            capture_output=True,
            text=True,
            timeout=10,
        )
        assert res.returncode == 0, res.stderr
        argv_text = argv_log.read_text()
        assert secret not in argv_text
        assert "@-" in argv_text.splitlines()
        assert stdin_log.read_bytes() == f"Authorization: Bearer {secret}\n".encode("utf-8")


class TestAutoEnable:
    """Test auto-enable adds discord to channels when webhook configured."""

    def test_auto_enables_when_webhook_set(self):
        from set_orch.notifications import send_notification
        with patch("set_orch.notifications._resolve_webhook_url", return_value="https://example.com/wh"), \
             patch("set_orch.notifications._send_discord_webhook") as mock_wh, \
             patch("subprocess.run"):  # for notify-send
            send_notification("test", "body", channels="desktop")
            mock_wh.assert_called_once()

    def test_no_auto_enable_without_webhook(self):
        from set_orch.notifications import send_notification
        with patch("set_orch.notifications._resolve_webhook_url", return_value=""), \
             patch("set_orch.notifications._send_discord_sync") as mock_bot, \
             patch("subprocess.run"):
            send_notification("test", "body", channels="desktop")
            mock_bot.assert_not_called()
