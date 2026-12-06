"""Lean start: switch off plugins and MCP servers a fleet-started session never uses.

Every plugin and connector a session loads adds tool definitions and skill listings
to its start context, whether or not anybody in that session uses them. Which ones
are dead weight is a fact about one machine, so this module carries NO names: it
reads two machine-local config keys (``set_orch.local_config``) and turns them into
one ``--settings`` argument.

Keys (resolution: env ``SETCORE_<KEY>`` > project file > machine file):

* ``fleet_start_disabled_plugins`` -- plugin ids to disable, e.g. ``example-plugin@synced``
* ``fleet_start_denied_mcp_servers`` -- MCP server names to deny, e.g. ``claude.ai Example``

A value is a JSON list of strings, or ONE comma-separated string (what the env form
and ``set-config set`` produce). Names may contain spaces and colons, so a value is
split on commas and nowhere else. A project-level value of ``none`` (any case) or an
empty list means "this project keeps everything" and overrides the machine list.

Nothing here may fail a start: any error is logged (key and exception type, never the
value) and yields no arguments.
"""

from __future__ import annotations

import json
import logging
from typing import Any, List, Optional, Tuple

from .. import local_config

logger = logging.getLogger(__name__)

KEY_PLUGINS = "fleet_start_disabled_plugins"
KEY_SERVERS = "fleet_start_denied_mcp_servers"


def _names(raw: Any) -> List[str]:
    """Normalise a stored value to a de-duplicated list of names, order kept."""
    if raw is None:
        return []
    if isinstance(raw, str):
        text = raw.strip()
        if text.lower() == "none":
            return []
        if text.startswith("["):
            raw = json.loads(text)          # a JSON list stored as a string
        else:
            raw = text.split(",")
    if not isinstance(raw, (list, tuple)):
        raise TypeError("expected a list or a comma-separated string")
    out: List[str] = []
    for item in raw:
        if not isinstance(item, str):
            raise TypeError("list items must be strings")
        name = item.strip()
        if name and name.lower() != "none" and name not in out:
            out.append(name)
    return out


def _read(key: str, project: Optional[str]) -> List[str]:
    try:
        return _names(local_config.get(key, project=project))
    except Exception as exc:  # noqa: BLE001 -- a start must never fail on this
        logger.warning("lean_start: cannot read %s (%s); ignoring it", key, type(exc).__name__)
        return []


def plan(project: Optional[str]) -> Tuple[List[str], int, int]:
    """``(args, disabled plugin count, denied server count)`` from ONE read. Never raises."""
    try:
        plugins = _read(KEY_PLUGINS, project)
        servers = _read(KEY_SERVERS, project)
        settings: dict = {}
        if plugins:
            settings["enabledPlugins"] = {name: False for name in plugins}
        if servers:
            settings["deniedMcpServers"] = [{"serverName": name} for name in servers]
        if not settings:
            return [], 0, 0
        return ["--settings", json.dumps(settings)], len(plugins), len(servers)
    except Exception as exc:  # noqa: BLE001
        logger.warning("lean_start: cannot build launch args (%s)", type(exc).__name__)
        return [], 0, 0


def launch_args(project: Optional[str]) -> List[str]:
    """``["--settings", <json>]`` for the configured names, or ``[]``. Never raises."""
    return plan(project)[0]
