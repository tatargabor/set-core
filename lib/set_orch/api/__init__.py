from __future__ import annotations

"""Unified API package — modular FastAPI routers for the set-core web dashboard.

Modules:
    helpers         — shared utilities (project registry, state paths, worktrees)
    projects        — /api/projects CRUD + enriched stats
    orchestration   — /api/{p}/state, changes, plans, digest, coverage, requirements
    sessions        — /api/{p}/sessions, logs, activity
    sentinel        — /api/{p}/sentinel/* (supervisor control + events)
    issues          — /api/{p}/issues/* (issue management engine)
    actions         — /api/{p}/approve, stop, start, pause, resume, skip, processes
    media           — /api/{p}/screenshots, worktree logs, soniox
    learnings       — /api/{p}/review-findings, gate-stats, reflections, timeline, scoreboard
    project_status  — /api/{p}/project-status (the project's own contract: releases, bugs, …)
    status_follow   — /api/{p}/project-status/follow (SSE over a file the project declared)
    lifecycle       — startup/shutdown, background supervisor + issue ticks
    plugins         — entry_points route discovery
"""

from fastapi import APIRouter

from .fleet import router as fleet_router
from .fleet_mandate import router as fleet_mandate_router
from .fleet_work_view import router as fleet_work_view_router
from .fleet_capture import router as fleet_capture_router
from .fleet_copilot import router as fleet_copilot_router
from .fleet_relay_teach import router as fleet_relay_teach_router
from .now import router as now_router
from .fleet_watchdog import router as fleet_watchdog_router
from .fleet_threads import router as fleet_threads_router
from .files import router as files_router
from .desktop import router as desktop_router
from .paste import router as paste_router
from .projects import router as projects_router
from .orchestration import router as orchestration_router
from .sessions import router as sessions_router
from .actions import router as actions_router
from .media import router as media_router
from ._sentinel_orch import router as sentinel_orch_router
from .learnings import router as learnings_router
from .activity import router as activity_router
from .activity_detail import router as activity_detail_router
from .lineages import router as lineages_router
from .project_status import router as project_status_router
from .status_follow import router as status_follow_router
from .usage import router as usage_router

# Unified router that combines all domain routers
router = APIRouter()
# FIRST, and the order is load-bearing (finding CB-16): FastAPI resolves routes in
# registration order, so the `/api/{project}/...` families below would otherwise
# swallow `/api/fleet/...` and answer it as a project named "fleet".
router.include_router(fleet_router)
# `/api/fleet/mandates`, `/desks`, `/engagements`, `/map` — the same family, so the same
# place in the order (CB-16).
router.include_router(fleet_mandate_router)
router.include_router(fleet_work_view_router)
router.include_router(fleet_capture_router)
router.include_router(fleet_copilot_router)
# `/api/fleet/question-relay/{id}/detail|teach` — the same family (CB-16).
router.include_router(fleet_relay_teach_router)
# `/api/fleet/now...` — the Now card; a `/api/fleet/...` family, so also before
# the `/api/{project}/...` routers (CB-16).
router.include_router(now_router)
# `/api/fleet/watchdog` — the same family (CB-16).
router.include_router(fleet_watchdog_router)
# `/api/fleet/threads` — the same family (CB-16).
router.include_router(fleet_threads_router)
# Also a `/api/fleet/...` family, and therefore also BEFORE the `/api/{project}/...`
# routers below, for the same reason (CB-16).
router.include_router(files_router)
# `/api/usage/accounts` — before the `/api/{project}/...` families for the same
# reason (CB-16): registered later, a project named "usage" would claim it.
router.include_router(usage_router)
# `/api/desktop/open` — before the `/api/{project}/...` families for the same
# reason as the two above (CB-16): a two-segment route registered later would be
# answered as a project named "desktop".
router.include_router(desktop_router)
router.include_router(paste_router)
router.include_router(projects_router)
router.include_router(orchestration_router)
router.include_router(sessions_router)
router.include_router(actions_router)
router.include_router(media_router)
router.include_router(sentinel_orch_router)
router.include_router(learnings_router)
router.include_router(activity_router)
router.include_router(activity_detail_router)
router.include_router(lineages_router)
router.include_router(project_status_router)
router.include_router(status_follow_router)

# Optional routers (sentinel control, issues) — added when lifecycle starts
# These are registered dynamically in lifecycle.py since they need service instances


def include_optional_routers(parent_router: APIRouter):
    """Register optional routers that may not be available at import time."""
    try:
        from .sentinel import router as sentinel_router
        parent_router.include_router(sentinel_router)
    except ImportError:
        pass
    try:
        from .issues import router as issues_router
        parent_router.include_router(issues_router)
    except ImportError:
        pass
    try:
        from .plugins import discover_and_register
        discover_and_register(parent_router)
    except ImportError:
        pass
