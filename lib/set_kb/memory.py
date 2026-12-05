"""The Claude Code native memory directory of a project, as an implicit source.

Claude Code keeps a per-project memory under
`<config dir>/projects/<slug>/memory`, where `<slug>` is the absolute project
root with every character that is not a letter or digit replaced by `-`
(measured against `ls ~/.claude/projects`: `/tmp/x` -> `-tmp-x`, and `/.` ->
`--`). The index reads that directory as an extra source with the id
`@memory` in the channel `memory`, so a note saved there is found by the same
search as the repository (change recall-delivery, design D9).

The source is NOT part of `config.sources`: it is not a repository-relative
root, and the corpus-config hash, the findability census and the root-priority
table all key on repository roots. Keeping it out of the config keeps all of
those untouched; the lifecycle adds it at refresh time.
"""

from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass
from typing import Optional

logger = logging.getLogger(__name__)

MEMORY_ROOT_ID = "@memory"
MEMORY_CHANNEL = "memory"
# Tests (and unusual setups) point the projects folder somewhere else.
PROJECTS_DIR_ENV = "SET_KB_CLAUDE_PROJECTS_DIR"


@dataclass
class MemoryState:
    """Whether the memory source is in force, and why not when it is not."""

    state: str  # "on" | "off" | "absent"
    path: str  # the resolved directory (always filled, even when absent)

    @property
    def active(self) -> bool:
        return self.state == "on"

    def describe(self) -> str:
        if self.state == "on":
            return f"{MEMORY_ROOT_ID}  {self.path}"
        if self.state == "off":
            return f"{MEMORY_ROOT_ID}  off by config (\"memory\": false)  [{self.path}]"
        return f"{MEMORY_ROOT_ID}  absent (no such directory)  [{self.path}]"


def project_slug(root: str) -> str:
    """Claude Code's folder name for a project root."""
    return re.sub(r"[^A-Za-z0-9]", "-", str(root))


def projects_dir(environ=None) -> str:
    e = os.environ if environ is None else environ
    override = e.get(PROJECTS_DIR_ENV, "").strip()
    if override:
        return os.path.expanduser(override)
    cfg = e.get("CLAUDE_CONFIG_DIR", "").strip()
    base = os.path.expanduser(cfg) if cfg else os.path.join(os.path.expanduser("~"), ".claude")
    return os.path.join(base, "projects")


def memory_dir(root: str, environ=None) -> str:
    return os.path.join(projects_dir(environ), project_slug(root), "memory")


def memory_state(project, environ=None) -> MemoryState:
    """The memory source's state for one loaded project."""
    path = memory_dir(project.root, environ)
    if not getattr(project.config, "memory", True):
        state = "off"
    elif os.path.isdir(path):
        state = "on"
    else:
        state = "absent"
    logger.debug("kb memory source: %s (%s)", state, path)
    return MemoryState(state=state, path=path)


def split_memory_ref(rel: str) -> Optional[str]:
    """`@memory/<file>` -> `<file>` (POSIX, no traversal); anything else -> None.
    A path that tries to climb out of the directory is refused (None)."""
    prefix = MEMORY_ROOT_ID + "/"
    if not rel.startswith(prefix):
        return None
    inner = rel[len(prefix):]
    parts = inner.split("/")
    if not inner or any(p in ("", "..") for p in parts):
        return None
    return inner
