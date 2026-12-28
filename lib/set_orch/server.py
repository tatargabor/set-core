"""FastAPI application factory for the set-core unified web service.

Creates the app with CORS, lifespan management (watcher, Discord, supervisor,
issue engine), API routes, WebSocket endpoints, and static SPA file serving.

This is the SINGLE entry point — replaces both set-orch-core and set-manager.
"""

from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .api import router as api_router, include_optional_routers
from .chat import router as chat_router, session_manager
from .watcher import WatcherManager
from .websocket import router as ws_router, connection_manager

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Start watchers, Discord, supervisor, and issue engine on startup."""
    watcher = app.state.watcher_manager
    await watcher.start(connection_manager)

    # Start unified service (supervisor + issue engine)
    try:
        from .api.lifecycle import startup as service_startup, shutdown as service_shutdown
        await service_startup(app)
    except Exception as e:
        import traceback
        print(f"[SET] Service startup failed: {e}", flush=True)
        traceback.print_exc()

    # Start the account-usage poller. It owns its own clock so that reading the
    # endpoint never issues an upstream call — see lib/set_orch/usage/poller.py.
    try:
        from .usage import UsagePoller, default_sources
        app.state.usage_poller = UsagePoller(sources=default_sources())
        app.state.usage_poller.start()
    except Exception as e:
        app.state.usage_poller = None
        print(f"[SET] Usage poller startup failed: {e}", flush=True)

    # Start the usage-history collector the same way: it owns its own scanning
    # thread so reading /api/usage/history never opens a transcript — see
    # lib/set_orch/usage/history.py. A failed start leaves no collector, and
    # the route answers "not-running" rather than erroring.
    try:
        from .usage import UsageHistory
        app.state.usage_history = UsageHistory()
        app.state.usage_history.start()
    except Exception as e:
        app.state.usage_history = None
        print(f"[SET] Usage history startup failed: {e}", flush=True)

    # Start the remote usage scanner the same way: one thread that reads the
    # configured hosts' usage over ssh every five minutes — see
    # lib/set_orch/usage/remote.py. Reading /api/usage/history never starts a
    # process; an empty host list (the default) contacts no host at all.
    try:
        from .usage import RemoteUsageHistory
        app.state.usage_remote = RemoteUsageHistory()
        app.state.usage_remote.start()
    except Exception as e:
        app.state.usage_remote = None
        print(f"[SET] Usage remote startup failed: {type(e).__name__}", flush=True)

    # Start Discord bot if configured
    discord_bot = None
    try:
        from .config import get_discord_config, load_config_file
        orch_path = _find_orch_config()
        print(f"[SET] Discord: orch_config={'found' if orch_path else 'none'}", flush=True)
        config = load_config_file(orch_path) if orch_path else {}
        discord_config = get_discord_config(config)
        if discord_config:
            from .discord import DiscordBot
            from .discord.events import setup_event_handler
            project_name = config.get("project_name", "") or "set-core"
            discord_bot = DiscordBot(discord_config, project_name=project_name)
            await discord_bot.start()
            print("[SET] Discord bot starting...", flush=True)
            if await discord_bot.wait_ready(timeout=15):
                await setup_event_handler(discord_bot, discord_config)
                print("[SET] Discord bot connected", flush=True)
            else:
                print("[SET] Discord bot timeout — not connected", flush=True)
        else:
            print("[SET] Discord not configured", flush=True)
    except Exception as e:
        import traceback
        print(f"[SET] Discord bot startup failed: {e}", flush=True)
        traceback.print_exc()

    # The memory bound of each agent (B-411). The owner writes it too, before a start, but the owner
    # keeps the code it started with, and restarting it ends every agent it holds.
    try:
        import asyncio
        from .fleet import scopes
        await asyncio.to_thread(scopes.prepare_start)
    except Exception as e:
        print(f"[SET] Agent memory bound not written: {e}", flush=True)

    # The desk sweep: a project's desk with nothing open and no movement is stopped
    # by the framework, not by its own good intentions.
    desk_sweep = None
    try:
        import asyncio
        from .api.fleet_mandate import sweep_loop
        desk_sweep = asyncio.create_task(sweep_loop())
    except Exception as e:
        print(f"[SET] Desk sweep startup failed: {e}", flush=True)

    # The takeover watch: an open request whose desk stopped moving is interrupted, then
    # handed to a fresh desk (fleet-engagement-takeover).
    takeover_watch = None
    try:
        import asyncio
        from .api.fleet_mandate import takeover_loop
        takeover_watch = asyncio.create_task(takeover_loop())
    except Exception as e:
        print(f"[SET] Takeover watch startup failed: {e}", flush=True)

    # The parked-worker wake: a fleet work agent that stayed parked while its bus rooms were
    # written in is typed one line pointing at those rooms (fleet-parked-worker-wake, B-276).
    parked_wake = None
    try:
        import asyncio
        from .api.fleet_mandate import parked_wake_loop
        parked_wake = asyncio.create_task(parked_wake_loop())
    except Exception as e:
        print(f"[SET] Parked-worker wake startup failed: {e}", flush=True)

    # Opt-in worktree trust inheritance (B-451): when enabled via `fleet.auto_trust_worktrees`,
    # auto-approves startup folder-trust prompts ONLY for git-verified worktrees of registered
    # projects whose main tree is already trusted by the same runtime.
    worktree_trust = None
    try:
        import asyncio
        from .fleet.trust_prompt import worktree_trust_loop
        worktree_trust = asyncio.create_task(worktree_trust_loop())
    except Exception as e:
        print(f"[SET] Worktree trust sweep startup failed: {e}", flush=True)

    yield

    # Shutdown: desk sweep → Discord → service → sessions → watchers
    if desk_sweep is not None:
        desk_sweep.cancel()
    if takeover_watch is not None:
        takeover_watch.cancel()
    if parked_wake is not None:
        parked_wake.cancel()
    if worktree_trust is not None:
        worktree_trust.cancel()
    if discord_bot:
        try:
            await discord_bot.stop()
        except Exception:
            pass
    try:
        poller = getattr(app.state, "usage_poller", None)
        if poller is not None:
            poller.stop()
    except Exception:
        pass
    try:
        history = getattr(app.state, "usage_history", None)
        if history is not None:
            import asyncio
            # Off the event loop: stop() joins the scanning thread for a few
            # seconds, and a blocked loop stalls the rest of the shutdown.
            await asyncio.to_thread(history.stop)
    except Exception as e:
        print(f"[SET] Usage history stop failed: {type(e).__name__}", flush=True)
    try:
        usage_remote = getattr(app.state, "usage_remote", None)
        if usage_remote is not None:
            import asyncio
            # Off the event loop for the same reason: stop() joins the scan
            # thread, and a scan in flight is ended rather than waited for.
            await asyncio.to_thread(usage_remote.stop)
    except Exception as e:
        print(f"[SET] Usage remote stop failed: {type(e).__name__}", flush=True)
    try:
        from .api.lifecycle import shutdown as service_shutdown
        await service_shutdown()
    except Exception:
        pass
    await session_manager.stop_all()
    await watcher.stop()


def _find_orch_config() -> str | None:
    """Find orchestration config file for Discord settings."""
    for candidate in [
        Path.cwd() / ".claude" / "orchestration.yaml",
        Path.cwd() / "set" / "orchestration" / "config.yaml",
    ]:
        if candidate.is_file():
            return str(candidate)
    return None


_SAFE_HTTP_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


class _FleetSameOriginMiddleware:
    """Enforce same-origin on mutating `/api/fleet/*` HTTP routes and `/ws/fleet/*` WebSockets (B-448)."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        scope_type = scope.get("type")
        path = scope.get("path") or ""
        if scope_type == "http":
            method = (scope.get("method") or "GET").upper()
            if method not in _SAFE_HTTP_METHODS and (path == "/api/fleet" or path.startswith("/api/fleet/")):
                err = self._origin_error(scope)
                if err:
                    response = JSONResponse(status_code=403, content={"detail": err})
                    await response(scope, receive, send)
                    return
        elif scope_type == "websocket":
            if path == "/ws/fleet" or path.startswith("/ws/fleet/"):
                err = self._origin_error(scope)
                if err:
                    await send({"type": "websocket.close", "code": 1008, "reason": err})
                    return
        await self.app(scope, receive, send)

    @staticmethod
    def _origin_error(scope) -> str | None:
        from .api.media import check_same_origin
        origin = ""
        host = ""
        for raw_k, raw_v in scope.get("headers") or ():
            k = raw_k.decode("latin-1").lower()
            if k == "origin":
                origin = raw_v.decode("latin-1")
            elif k == "host":
                host = raw_v.decode("latin-1")
        return check_same_origin(origin, host)


def create_app(web_dist_dir: str | None = None) -> FastAPI:
    """Create and configure the unified FastAPI application.

    Args:
        web_dist_dir: Path to the built SPA directory (web/dist/).
                      If None, tries to find it relative to the package.
    """
    # INFO on stderr unless SET_LOG_LEVEL says otherwise — B-162. A no-op when the
    # CLI entry point has already configured logging.
    from .log_setup import configure as _configure_logging
    _configure_logging()
    app = FastAPI(
        title="set-core",
        version="0.2.0",
        lifespan=lifespan,
    )

    # Enforce same-origin on mutating /api/fleet/* HTTP routes and /ws/fleet/* WebSockets
    # across every fleet router (B-448). Added before CORSMiddleware so CORS preflight OPTIONS
    # is handled cleanly on the outer layer while non-safe cross-origin requests are refused.
    app.add_middleware(_FleetSameOriginMiddleware)

    # CORS for dev (Vite dev server on different port)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Compress JSON responses — B-181. `/api/fleet/agents` is ~200 KB raw and
    # ~19 KB gzipped, and every open dashboard tab polls it every ~5 s; measured
    # 2026-11-17 at 39 KiB/s of steady upload for ONE remote tab. Starlette's
    # GZip already skips `text/event-stream`, so the status follow stream stays
    # unbuffered; WebSockets do not pass through HTTP middleware at all.
    # Level 6, not the default 9: the body is re-serialised on every poll, and
    # 9 costs noticeably more CPU for a few percent of size.
    app.add_middleware(GZipMiddleware, minimum_size=1024, compresslevel=6)

    # State
    app.state.watcher_manager = WatcherManager()

    # Service status endpoint
    @app.get("/api/service/status")
    async def service_status():
        from .api.lifecycle import get_service
        svc = get_service()
        if not svc:
            return {"status": "not_initialized"}
        return svc.status()

    # Core API routes (orchestration, sessions, media, actions, learnings, sentinel events)
    app.include_router(api_router)
    # Optional routes (sentinel control, issues, plugins) — depend on lifecycle
    include_optional_routers(app.router)
    # WebSocket and chat routes
    app.include_router(ws_router)
    app.include_router(chat_router)

    # Static SPA serving
    if web_dist_dir is None:
        candidate = Path(__file__).resolve().parent.parent.parent / "web" / "dist"
        if candidate.is_dir():
            web_dist_dir = str(candidate)

    if web_dist_dir and Path(web_dist_dir).is_dir():
        dist_path = Path(web_dist_dir)
        index_html = dist_path / "index.html"

        assets_dir = dist_path / "assets"
        if assets_dir.is_dir():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        @app.get("/{file_path:path}")
        async def spa_catchall(request: Request, file_path: str):
            # An `/api/` path that reached the catch-all has NO route in this
            # process. Answering it with index.html (HTTP 200) made a stale
            # server look like a broken client: measured 2026-11-24, a service
            # started before a pull answered three new routes with the SPA and
            # the fleet header read "Unexpected token '<' ... is not valid
            # JSON". A JSON 404 that names the likely cause is what a reader
            # can act on.
            if file_path == "api" or file_path.startswith("api/"):
                logger.warning("no API route for /%s — server older than the UI? "
                               "(pid %d)", file_path, os.getpid())
                return JSONResponse(status_code=404, content={
                    "detail": f"no API route /{file_path} in this server process",
                    "hint": "the server may predate the code on disk — restart set-web",
                })
            real_file = dist_path / file_path
            if file_path and real_file.is_file() and ".." not in file_path:
                # `/index.html` reached by NAME is the same document as `/`, and
                # it is the one the stale-build probe (`buildFreshness.ts`)
                # fetches — so it revalidates too. Measured 2026-09-21: `/` said
                # no-cache and `/index.html` said nothing, leaving the probe to
                # heuristic caching, the very thing it exists to see past.
                if real_file.suffix == ".html":
                    return FileResponse(str(real_file), headers={"Cache-Control": "no-cache"})
                return FileResponse(str(real_file))
            # The HTML must revalidate on every load: it names the hashed
            # bundles, and a tab that trusts it from cache runs the JS it
            # loaded the day the tab opened — every fix shipped since is
            # invisible to a dashboard that stays open for days. The assets
            # themselves are content-hashed, so they can cache freely.
            return FileResponse(str(index_html), headers={"Cache-Control": "no-cache"})

    return app
