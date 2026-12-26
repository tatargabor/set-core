from __future__ import annotations

"""Multi-channel notification dispatch for orchestration engine.

Migrated from: lib/orchestration/state.sh send_notification() L365-399

Supports desktop (notify-send) and email (Resend API) channels.
"""

import html as _html
import http.client
import json
import logging
import os
import shutil
import subprocess
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

logger = logging.getLogger(__name__)


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Refuse HTTP redirects so POST auth headers and webhook bodies are never forwarded."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_NO_REDIRECT_OPENER = urllib.request.build_opener(_NoRedirectHandler())


def _format_http_error(exc: Exception) -> str:
    """Return a secret-safe error summary (exception class + HTTP status if any)."""
    if isinstance(exc, urllib.error.HTTPError):
        return f"{type(exc).__name__} (HTTP {exc.code})"
    return type(exc).__name__


def send_notification(
    title: str,
    body: str,
    urgency: str = "normal",
    channels: str = "desktop",
    project_name: str = "",
) -> None:
    """Dispatch notification to configured channels.

    Migrated from: state.sh send_notification() L365-399

    Args:
        title: Notification title.
        body: Notification body.
        urgency: "normal" or "critical".
        channels: Channel string — "desktop", "email", "desktop,email", or "none".
        project_name: Project name for email context.
    """
    if channels == "none":
        logger.info("Notification [%s]: %s — %s", urgency, title, body)
        return

    if not project_name:
        project_name = Path.cwd().name

    # Desktop channel: notify-send
    if "desktop" in channels and shutil.which("notify-send"):
        try:
            subprocess.run(
                ["notify-send", "-u", urgency, title, body],
                capture_output=True,
                timeout=5,
            )
        except (subprocess.TimeoutExpired, OSError) as e:
            logger.debug("Desktop notification failed: %s", type(e).__name__)

    # Email channel: Resend API
    if "email" in channels:
        _send_email(title, body, urgency, project_name)

    # Discord channel — auto-enable when webhook is configured
    webhook_url = _resolve_webhook_url()
    if "discord" in channels or webhook_url:
        if webhook_url:
            _send_discord_webhook(webhook_url, title, body, urgency, project_name)
        else:
            _send_discord_sync(title, body, urgency, project_name)

    logger.info("Notification [%s]: %s — %s", urgency, title, body)


def send_summary_email(
    state_file: str,
    coverage_summary: str = "",
    project_name: str = "",
) -> None:
    """Send HTML summary email with orchestration state and coverage results.

    Args:
        state_file: Path to orchestration state file.
        coverage_summary: Coverage check summary string.
        project_name: Project name for email context.
    """
    api_key = os.environ.get("RESEND_API_KEY")
    to_addr = os.environ.get("RESEND_TO")
    if not api_key or not to_addr:
        return

    from .state import load_state

    state = load_state(state_file)
    if not project_name:
        project_name = Path.cwd().name

    total = len(state.changes)
    merged = sum(1 for c in state.changes if c.status == "merged")
    failed = sum(1 for c in state.changes if c.status == "failed")
    blocked = sum(1 for c in state.changes if c.status == "merge-blocked")
    total_tokens = sum(c.tokens_used for c in state.changes)
    active_secs = state.extras.get("active_seconds", 0)

    status_emoji = "done" if state.status == "done" else state.status
    subject = f"[orch] {project_name} — {status_emoji} ({merged}/{total} merged)"

    # Build HTML body
    rows = ""
    for c in state.changes:
        rows += (
            f"<tr><td>{_html.escape(str(c.name or ''))}</td><td>{_html.escape(str(c.status or ''))}</td>"
            f"<td>{(c.tokens_used or 0):,}</td></tr>"
        )

    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    esc_project = _html.escape(project_name)
    html = (
        f"<h2>Orchestration Summary — {esc_project}</h2>"
        f"<p><b>Status:</b> {_html.escape(str(state.status or ''))} | <b>Time:</b> {active_secs // 60}m {active_secs % 60}s | "
        f"<b>Tokens:</b> {total_tokens:,}</p>"
        f"<p><b>Changes:</b> {merged} merged, {failed} failed, {blocked} blocked / {total} total</p>"
        f"<table border='1' cellpadding='4' cellspacing='0'>"
        f"<tr><th>Change</th><th>Status</th><th>Tokens</th></tr>"
        f"{rows}</table>"
    )

    if coverage_summary:
        html += f"<h3>Coverage</h3><pre>{_html.escape(coverage_summary)}</pre>"

    html += (
        f'<p style="color:#888;font-size:12px;">'
        f"Generated at {ts} by set-core orchestrator</p>"
    )

    if _send_email(subject, html, "normal", project_name, html_body=html):
        logger.info("Summary email sent for %s", project_name)


def send_email(subject: str, html_body: str, to_addr: str = "") -> bool:
    """Send an HTML email via Resend API. Requires RESEND_API_KEY and RESEND_TO (or to_addr).

    Migrated from: lib/notify-email.sh send_email()
    """
    api_key = os.environ.get("RESEND_API_KEY")
    recipient = to_addr or os.environ.get("RESEND_TO", "")
    from_addr = os.environ.get("RESEND_FROM", "set-core@resend.dev")

    if not api_key or not recipient:
        logger.debug("Email notification skipped: RESEND_API_KEY or recipient not configured")
        return False

    clean_key = api_key.replace("\r", "").replace("\n", "").strip()
    if not clean_key:
        logger.warning("Email notification skipped: empty API key after sanitization")
        return False

    payload = json.dumps({
        "from": from_addr,
        "to": [recipient],
        "subject": subject,
        "html": html_body,
    }).encode("utf-8")

    try:
        req = urllib.request.Request(
            "https://api.resend.com/emails",
            data=payload,
            headers={
                "Authorization": f"Bearer {clean_key}",
                "Content-Type": "application/json",
                "User-Agent": "set-core/1.0",
            },
            method="POST",
        )
        with _NO_REDIRECT_OPENER.open(req, timeout=10):
            pass
    except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError) as e:
        logger.warning("Email notification failed: %s", _format_http_error(e))
        return False
    logger.info("Email notification delivered")
    return True


def _send_email(
    title: str, body: str, urgency: str, project_name: str,
    html_body: str = "",
) -> bool:
    """Send email via Resend API. Requires RESEND_API_KEY and RESEND_TO in env.

    Migrated from: lib/orchestration/email.sh send_email()
    """
    api_key = os.environ.get("RESEND_API_KEY")
    to_addr = os.environ.get("RESEND_TO")

    if not api_key or not to_addr:
        logger.debug("Email notification skipped: RESEND_API_KEY or RESEND_TO not configured")
        return False

    prefix = "[CRITICAL]" if urgency == "critical" else "[info]"
    subject = f"{prefix} {title} — {project_name}"
    if not html_body:
        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        html_body = (
            f"<h3>{_html.escape(title)}</h3>"
            f"<p>{_html.escape(body)}</p>"
            f'<p style="color:#888;font-size:12px;">'
            f"{ts} | {_html.escape(project_name)} | {_html.escape(urgency)}</p>"
        )

    return send_email(subject, html_body, to_addr=to_addr)


_webhook_url_cache: str | None = None
_webhook_url_resolved: bool = False


def _resolve_webhook_url() -> str:
    """Resolve Discord webhook URL from config sources (cached per process).

    Priority: DISCORD_WEBHOOK_URL env var → ~/.config/set-core/discord.json → empty.
    Project-level config (directives) is checked separately in send_notification().
    """
    global _webhook_url_cache, _webhook_url_resolved
    if _webhook_url_resolved:
        return _webhook_url_cache or ""
    _webhook_url_resolved = True

    # 1. Environment variable
    url = os.environ.get("DISCORD_WEBHOOK_URL", "")
    if url:
        _webhook_url_cache = url
        return url

    # 2. Global discord.json
    try:
        config_path = Path.home() / ".config" / "set-core" / "discord.json"
        if config_path.is_file():
            data = json.loads(config_path.read_text())
            url = data.get("webhook_url", "")
            if url:
                _webhook_url_cache = url
                return url
    except (OSError, json.JSONDecodeError):
        pass

    _webhook_url_cache = ""
    return ""


def _send_discord_webhook(
    url: str, title: str, body: str, urgency: str, project_name: str,
) -> None:
    """Send Discord notification via webhook POST with embed."""
    colors = {"normal": 0x2ECC71, "critical": 0xE74C3C, "info": 0x3498DB}
    color = colors.get(urgency, 0x2ECC71)

    clean_url = url.strip()
    if (
        not clean_url.startswith("https://")
        or any(ord(ch) <= 0x20 or ord(ch) == 0x7F for ch in clean_url)
    ):
        logger.warning("Discord webhook skipped: invalid URL scheme or control/whitespace characters")
        return

    payload = json.dumps({
        "embeds": [{
            "title": title[:256],
            "description": body[:2000],
            "color": color,
            "footer": {"text": project_name},
        }],
    }).encode("utf-8")

    try:
        req = urllib.request.Request(
            clean_url,
            data=payload,
            headers={
                "Content-Type": "application/json",
                "User-Agent": "set-core/1.0",
            },
            method="POST",
        )
        with _NO_REDIRECT_OPENER.open(req, timeout=10):
            pass
    except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError) as e:
        logger.warning("Discord webhook failed: %s", _format_http_error(e))


def _send_discord_sync(
    title: str, body: str, urgency: str, project_name: str,
) -> None:
    """Send notification via Discord bot (legacy fallback).

    Used when no webhook URL is configured but set-web bot is running.
    """
    try:
        from .discord import get_bot
    except ImportError:
        logger.debug("Discord module not available")
        return

    bot = get_bot()
    if not bot or not bot.is_connected or not bot.channel:
        logger.debug("Discord bot not connected — skipping notification")
        return

    import asyncio

    async def _send():
        try:
            import discord
            color = 0x2ECC71 if urgency == "normal" else 0xE74C3C
            embed = discord.Embed(
                title=title,
                description=body[:2000],
                color=color,
            )
            embed.set_footer(text=project_name)
            await bot.channel.send(embed=embed)
        except Exception as e:
            logger.debug("Discord notification failed: %s", type(e).__name__)

    try:
        loop = asyncio.get_running_loop()
        asyncio.run_coroutine_threadsafe(_send(), loop)
    except RuntimeError:
        logger.debug("No asyncio loop — Discord notification skipped")
