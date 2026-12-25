"""What a caller does with a route: start an agent on it, or tell a session about it."""
from __future__ import annotations

import json
import logging
import os
import subprocess
from dataclasses import dataclass
from typing import Any, List, Mapping, Optional, Tuple

from .. import local_config
from ..providers.errors import ProviderError
from .errors import RoutingError
from .resolver import Route, resolve, routes

logger = logging.getLogger(__name__)

COORDINATE = "coordinate"
#: The kind an agent was started as, in its own environment. The session-start hooks read it.
ENV_KIND = "SET_FLEET_KIND"
#: What a coordinator hands out; the other kinds are its own route and the session-internal default.
NOT_HANDED_OUT = (COORDINATE, "subagent")


@dataclass(frozen=True)
class StartChoice:
    kind: Optional[str]
    provider: Optional[str]
    model: Optional[str]
    effort: Optional[str]


def choose_start(kind: Optional[str], provider: Optional[str], model: Optional[str], *,
                 project: Optional[str], root: Optional[str]) -> StartChoice:
    """What a new agent runs on. A named provider or model wins; otherwise its kind's route, `coordinate` when the
    start names nothing. Raises RoutingError when the kind has no route: nothing may start on an unlisted model."""
    if provider or model:
        if kind:
            resolve_known(kind)
        return StartChoice(kind, provider, model, None)
    route = resolve(kind or COORDINATE, project, root)
    return StartChoice(route.kind, route.chosen.provider, route.chosen.model, route.chosen.effort)


def resolve_known(kind: str) -> None:
    from . import store
    known = store.layers()[-1].kinds
    if kind not in known:
        raise RoutingError(f"unknown kind {kind!r}; known: {', '.join(known)}")


def place(cwd: Optional[str]) -> Tuple[Optional[str], Optional[str]]:
    """(project name, repository root) of a folder; (None, None) outside a repository."""
    try:
        out = subprocess.run(["git", "-C", cwd or os.getcwd(), "rev-parse", "--path-format=absolute", "--show-toplevel",
                              "--git-common-dir"], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None, None
    lines = out.stdout.splitlines()
    if out.returncode != 0 or len(lines) != 2:
        return None, None
    root, common = lines
    # A worktree belongs to the project its git folder is in, whatever the worktree's own folder is called.
    main = os.path.dirname(common) if os.path.basename(common) == ".git" else root
    return _registered_name(main) or os.path.basename(main), root


def _registered_name(root: str) -> Optional[str]:
    """The registry's name of a project folder, which need not be the folder's own name."""
    try:
        data = json.loads((local_config.config_dir() / "projects.json").read_text(encoding="utf-8"))
        rows = data.get("projects") or {}
        return next((name for name, row in rows.items()
                     if isinstance(row, dict) and row.get("path") and os.path.realpath(row["path"]) == root), None)
    except (OSError, ValueError, AttributeError) as exc:
        logger.debug("routing: no registry name for %s (%s)", root, type(exc).__name__)
        return None


def brief(cwd: Optional[str], environ: Mapping[str, str] = os.environ) -> str:
    """This machine's routes for the session in `cwd`, and a coordinator's duties. At most 25 lines; never raises."""
    try:
        project, root = place(cwd)
        found: Any = routes(project, root)
    except (RoutingError, ProviderError, OSError) as exc:
        logger.warning("routing: no brief for %s (%s)", cwd, type(exc).__name__)
        return ("## Which model does which work: NOT AVAILABLE\n"
                f"The routing configuration cannot be used: {str(exc)[:300]}\n"
                "Do not guess a model. Tell the owner, and run `set-route check` after it is fixed.")
    kind = (environ.get(ENV_KIND) or "").strip()
    lines: List[str] = ["## Which model does which work - on this machine, for this project"]
    for name, route in found.items():
        if isinstance(route, Route):
            lines.append(f"- {name}: {route.chosen.text} - {route.purpose}")
        else:
            lines.append(f"- {name}: NO ROUTE ({str(route)[:160]})")
    lines.append("An agent of a kind: `set-fleet-start <label> --kind <kind> --title \"…\" --goal \"…\"`. "
                 "Why, or to change one: `set-route explain|set <kind>`.")
    own = found.get(kind)
    if kind == COORDINATE and isinstance(own, Route):
        handed = ", ".join(k for k in found if k not in NOT_HANDED_OUT)
        lines.append(f"You are this work's COORDINATOR. You hand out: {handed}. Your duties:")
        lines += [f"- {duty}" for duty in own.duties]
    elif kind:
        lines.append(f"You were started as `{kind}`.")
    if len(lines) > 25:
        lines = [*lines[:24], "- More: `set-route explain coordinate`."]
    return "\n".join(lines)
