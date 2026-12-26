#!/usr/bin/env python3
from __future__ import annotations
"""
set-core MCP Server

Exposes set-core functionality to Claude Code and other MCP clients.
Enables agents to see worktree status, Ralph loop status, and team activity.
"""

import subprocess
import json
import os
import re
import sys
import uuid
import weakref
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from datetime import datetime, timezone
from typing import Optional

# FastMCP for simple MCP server creation
from fastmcp import FastMCP

# Logging to stderr (stdout is reserved for JSON-RPC protocol)
import logging
logging.basicConfig(level=logging.INFO, stream=sys.stderr)
logger = logging.getLogger(__name__)


class _NoDocketFastMCP(FastMCP):
    """FastMCP without the idle Docket background-task worker (B-389).

    fastmcp 2.14.x starts an in-memory Docket Worker inside `_docket_lifespan`
    that wakes ~100 times/s per idle server even when no tool uses background
    tasks. Keeping only the `_current_server` ContextVar eliminates the idle
    polling while preserving CurrentFastMCP dependencies and all tools/resources.
    """

    @asynccontextmanager
    async def _docket_lifespan(self) -> AsyncIterator[None]:
        try:
            from fastmcp.server.dependencies import _current_server
        except ImportError as exc:
            logger.warning(
                "B-389: fastmcp _current_server unavailable (%s); continuing without ContextVar",
                type(exc).__name__,
            )
            yield
            return
        server_token = _current_server.set(weakref.ref(self))
        try:
            yield
        finally:
            _current_server.reset(server_token)


mcp = _NoDocketFastMCP(name="set-core")

#: Lets a client tell the reading tools from the one that sends.
READ_ONLY = {"readOnlyHint": True}

# Project root - where set-core is installed
SET_TOOLS_ROOT = Path(__file__).parent.parent
SCRIPT_DIR = SET_TOOLS_ROOT / "bin"
CONFIG_DIR = Path.home() / ".config" / "set-core"
PROJECTS_FILE = CONFIG_DIR / "projects.json"


def run_command(cmd: list[str], cwd: str = None) -> str:
    """Run a shell command and return output"""
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=10,
            cwd=cwd or str(SET_TOOLS_ROOT)
        )
        if result.returncode == 0:
            return result.stdout.strip() if result.stdout else "(no output)"
        else:
            return f"Error (exit {result.returncode}): {result.stderr.strip()}"
    except subprocess.TimeoutExpired:
        return "Error: Command timed out"
    except Exception as e:
        return f"Error: {str(e)}"


def get_projects() -> dict:
    """Load projects from set-core config"""
    if not PROJECTS_FILE.exists():
        return {}
    try:
        data = json.loads(PROJECTS_FILE.read_text())
        return data.get("projects", {})
    except Exception as e:
        logger.error(f"Error reading projects: {e}")
        return {}


def get_worktrees_for_project(project_path: str) -> list[dict]:
    """Get all worktrees for a project using git"""
    worktrees = []
    try:
        result = subprocess.run(
            ["git", "worktree", "list", "--porcelain"],
            capture_output=True,
            text=True,
            timeout=5,
            cwd=project_path
        )
        if result.returncode != 0:
            return []

        current_wt = {}
        for line in result.stdout.strip().split("\n"):
            if line.startswith("worktree "):
                if current_wt:
                    worktrees.append(current_wt)
                current_wt = {"path": line[9:]}
            elif line.startswith("branch "):
                current_wt["branch"] = line[7:]
            elif line.startswith("HEAD "):
                current_wt["head"] = line[5:]

        if current_wt:
            worktrees.append(current_wt)

    except Exception as e:
        logger.error(f"Error getting worktrees for {project_path}: {e}")

    return worktrees


def get_ralph_state(wt_path: str) -> Optional[dict]:
    """Read Ralph loop state from a worktree"""
    state_file = Path(wt_path) / ".set" / "loop-state.json"
    if not state_file.exists():
        return None

    try:
        return json.loads(state_file.read_text())
    except Exception as e:
        logger.error(f"Error reading Ralph state from {state_file}: {e}")
        return None


def get_activity_state(wt_path: str) -> Optional[dict]:
    """Read activity state from a worktree"""
    activity_file = Path(wt_path) / ".set" / "activity.json"
    if not activity_file.exists():
        return None

    try:
        return json.loads(activity_file.read_text())
    except Exception as e:
        logger.error(f"Error reading activity from {activity_file}: {e}")
        return None


def is_activity_stale(activity: dict, stale_minutes: int = 5) -> bool:
    """Check if activity data is stale (older than stale_minutes)"""
    updated_at = activity.get("updated_at", "")
    if not updated_at:
        return True
    try:
        updated = updated_at.replace("+", "Z").split("Z")[0]
        updated_dt = datetime.fromisoformat(updated)
        now_utc = datetime.now(timezone.utc).replace(tzinfo=None)
        elapsed = now_utc - updated_dt
        return elapsed.total_seconds() > stale_minutes * 60
    except Exception:
        return True


def format_duration(started_at: str) -> str:
    """Format duration from ISO timestamp to human readable"""
    try:
        # Parse ISO format with timezone
        started = started_at.replace("+", "Z").split("Z")[0]
        start_dt = datetime.fromisoformat(started)
        elapsed = datetime.now() - start_dt

        hours = int(elapsed.total_seconds() // 3600)
        mins = int((elapsed.total_seconds() % 3600) // 60)

        if hours > 0:
            return f"{hours}h {mins}m"
        return f"{mins}m"
    except Exception:
        return "?"


# ============================================================================
# TOOLS - Actions that agents can perform
# ============================================================================

@mcp.tool(annotations=READ_ONLY)
def list_worktrees() -> str:
    """List all git worktrees across all projects.

    Shows worktree path, branch, and status for each active worktree.
    """
    projects = get_projects()
    if not projects:
        return "No projects configured in set-core"

    lines = ["Git Worktrees:", ""]

    for name, info in projects.items():
        project_path = info.get("path", "")
        if not project_path or not Path(project_path).exists():
            continue

        worktrees = get_worktrees_for_project(project_path)
        if len(worktrees) <= 1:  # Only main worktree
            continue

        lines.append(f"  {name}:")
        for wt in worktrees:
            wt_path = wt.get("path", "")
            branch = wt.get("branch", "").replace("refs/heads/", "")

            # Skip main worktree
            if wt_path == project_path:
                continue

            # Check for Ralph loop
            ralph_state = get_ralph_state(wt_path)
            ralph_indicator = ""
            if ralph_state:
                status = ralph_state.get("status", "")
                if status == "running":
                    ralph_indicator = " [Ralph running]"
                elif status == "done":
                    ralph_indicator = " [Ralph done]"
                elif status == "stuck":
                    ralph_indicator = " [Ralph stuck]"

            # Extract change-id from path
            wt_name = Path(wt_path).name
            lines.append(f"    - {wt_name}: {branch}{ralph_indicator}")

    return "\n".join(lines) if len(lines) > 2 else "No active worktrees"


@mcp.tool(annotations=READ_ONLY)
def get_ralph_status(change_id: str = None) -> str:
    """Get Ralph loop status for a worktree.

    Args:
        change_id: Optional change ID to check. If not provided, shows all active loops.

    Returns status including: running/stopped, iteration count, last activity.
    """
    projects = get_projects()
    if not projects:
        return "No projects configured"

    all_loops = []

    for name, info in projects.items():
        project_path = info.get("path", "")
        if not project_path or not Path(project_path).exists():
            continue

        worktrees = get_worktrees_for_project(project_path)

        for wt in worktrees:
            wt_path = wt.get("path", "")
            if wt_path == project_path:
                continue

            ralph_state = get_ralph_state(wt_path)
            if not ralph_state:
                continue

            loop_change_id = ralph_state.get("change_id", "")

            # Filter by change_id if specified
            if change_id and loop_change_id != change_id:
                continue

            status = ralph_state.get("status", "unknown")
            iteration = ralph_state.get("current_iteration", 0)
            max_iter = ralph_state.get("max_iterations", 0)
            task = ralph_state.get("task", "")[:60]
            started = ralph_state.get("started_at", "")

            # Status emoji
            status_icon = {
                "running": "🔄",
                "done": "✅",
                "stuck": "⚠️",
                "stopped": "⏹️",
                "starting": "🚀"
            }.get(status, "❓")

            duration = format_duration(started) if started else "?"

            loop_info = {
                "project": name,
                "change_id": loop_change_id,
                "status": status,
                "status_icon": status_icon,
                "iteration": iteration,
                "max_iterations": max_iter,
                "task": task,
                "duration": duration,
                "wt_path": wt_path
            }
            all_loops.append(loop_info)

    if not all_loops:
        if change_id:
            return f"No Ralph loop found for: {change_id}"
        return "No active Ralph loops"

    # Format output
    lines = ["Ralph Loop Status:", ""]

    for loop in all_loops:
        lines.append(f"  {loop['status_icon']} {loop['change_id']} ({loop['project']})")
        lines.append(f"     Status: {loop['status']}")
        lines.append(f"     Iteration: {loop['iteration']}/{loop['max_iterations']}")
        lines.append(f"     Running for: {loop['duration']}")
        lines.append(f"     Task: {loop['task']}...")
        lines.append("")

    return "\n".join(lines)


@mcp.tool(annotations=READ_ONLY)
def get_worktree_tasks(worktree_path: str) -> str:
    """Get tasks for a worktree.

    Args:
        worktree_path: Path to the worktree directory.

    Returns the tasks.md content showing implementation progress.
    """
    wt_path = Path(worktree_path)

    # Prefer worktree root
    root_tasks = wt_path / "tasks.md"
    if root_tasks.exists():
        return root_tasks.read_text()

    # Fallback: search subdirectories (maxdepth 3), excluding archive/node_modules
    for tasks_file in sorted(wt_path.rglob("tasks.md"), key=lambda p: len(p.parts)):
        rel = tasks_file.relative_to(wt_path)
        if len(rel.parts) > 3:
            continue
        if any(part in ("archive", "node_modules") for part in rel.parts):
            continue
        return tasks_file.read_text()

    return "No tasks file found in this worktree"


@mcp.tool(annotations=READ_ONLY)
def get_team_status() -> str:
    """Get team member activity from set-control.

    Shows which team members are active, what they're working on,
    and their current agent status (idle/working).
    """
    # Read from the GUI's team data cache if available
    team_cache = Path.home() / ".cache" / "set-core" / "team_status.json"
    if team_cache.exists():
        try:
            data = json.loads(team_cache.read_text())
            lines = ["Team Status:", ""]
            for member in data.get("members", []):
                status = member.get("agent_status", "idle")
                change = member.get("change_id", "none")
                name = member.get("member_full", member.get("member", "?"))
                broadcast = member.get("broadcast")
                line = f"  {name}: {status} - working on: {change}"
                if broadcast:
                    line += f" | broadcast: {broadcast}"
                lines.append(line)
            return "\n".join(lines) if len(lines) > 2 else "No team members found"
        except Exception as e:
            return f"Error reading team status: {e}"

    return "Team status not available (GUI not running or no team sync)"


@mcp.tool(annotations=READ_ONLY)
def get_activity(change_id: str = None) -> str:
    """Get agent activity from all local worktrees.

    Reads .set/activity.json from each worktree to show what agents
    are currently doing. This is the fast path for same-machine coordination.

    Args:
        change_id: Optional change ID to filter by. If not provided, shows all.

    Returns activity including: skill, skill_args, broadcast, staleness.
    """
    projects = get_projects()
    if not projects:
        return "No projects configured"

    all_activity = []

    for name, info in projects.items():
        project_path = info.get("path", "")
        if not project_path or not Path(project_path).exists():
            continue

        worktrees = get_worktrees_for_project(project_path)

        for wt in worktrees:
            wt_path = wt.get("path", "")
            branch = wt.get("branch", "").replace("refs/heads/", "")

            activity = get_activity_state(wt_path)
            if not activity:
                continue

            # Derive change_id from branch or worktree name
            wt_change_id = Path(wt_path).name if wt_path != project_path else branch

            # Filter by change_id if specified
            if change_id and wt_change_id != change_id:
                continue

            stale = is_activity_stale(activity)

            entry = {
                "project": name,
                "worktree": wt_path,
                "change_id": wt_change_id,
                "skill": activity.get("skill"),
                "skill_args": activity.get("skill_args"),
                "broadcast": activity.get("broadcast"),
                "updated_at": activity.get("updated_at"),
                "stale": stale,
            }
            all_activity.append(entry)

    if not all_activity:
        if change_id:
            return f"No agent activity found for: {change_id}"
        return "No agent activity found"

    # Sort by updated_at (most recent first)
    all_activity.sort(
        key=lambda x: x.get("updated_at") or "",
        reverse=True,
    )

    # Format output
    lines = ["Agent Activity:", ""]

    for act in all_activity:
        stale_tag = " (stale)" if act["stale"] else ""
        skill_str = act["skill"] or "unknown"
        if act["skill_args"]:
            skill_str += f" {act['skill_args']}"

        lines.append(f"  {act['change_id']} ({act['project']}){stale_tag}")
        lines.append(f"     Skill: {skill_str}")
        if act["broadcast"]:
            lines.append(f"     Broadcast: {act['broadcast']}")
        lines.append(f"     Updated: {act['updated_at'] or '?'}")
        lines.append(f"     Path: {act['worktree']}")
        lines.append("")

    return "\n".join(lines)


def _get_member_name() -> str:
    """Get the current member name (user@hostname) matching set-control-sync format"""
    try:
        result = subprocess.run(["git", "config", "user.name"], capture_output=True, text=True)
        user_name = result.stdout.strip() if result.returncode == 0 else os.environ.get("USER", "unknown")
    except Exception:
        user_name = os.environ.get("USER", "unknown")
    try:
        result = subprocess.run(["hostname", "-s"], capture_output=True, text=True)
        hostname = result.stdout.strip()
    except Exception:
        import socket
        hostname = socket.gethostname().split(".")[0]
    user_clean = user_name.lower().replace(" ", "-")
    user_clean = re.sub(r"[^a-z0-9-]", "", user_clean)
    return f"{user_clean}@{hostname.lower()}"


def _find_control_worktree() -> Optional[Path]:
    """Find the first project's .set-control worktree"""
    projects = get_projects()
    for name, info in projects.items():
        project_path = info.get("path", "")
        if project_path:
            control = Path(project_path) / ".set-control"
            if control.exists():
                return control
    return None


def _find_control_worktree_for_project(project_name: str) -> Optional[Path]:
    """Find .set-control for a specific project"""
    projects = get_projects()
    info = projects.get(project_name, {})
    project_path = info.get("path", "")
    if project_path:
        control = Path(project_path) / ".set-control"
        if control.exists():
            return control
    return None


def _resolve_project_name() -> Optional[str]:
    """Resolve the project name for messaging (first available project)"""
    projects = get_projects()
    for name, info in projects.items():
        project_path = info.get("path", "")
        if project_path:
            control = Path(project_path) / ".set-control"
            if control.exists():
                return name
    return None


@mcp.tool
def send_message(recipient: str, message: str) -> str:
    """Send a directed message to another agent or team member.

    Appends the message to the local outbox file. The message is delivered
    on the next sync cycle (~15 seconds). Zero additional git operations.

    Args:
        recipient: Target member name (e.g., "tg@linux" or "tg@linux/change-id").
        message: Message text (supports multiline).

    Returns confirmation or error message.
    """
    project_name = _resolve_project_name()
    if not project_name:
        return "Error: No project with set-control found"

    control = _find_control_worktree()
    if not control:
        return "Error: No .set-control worktree found"

    # Use set-control-chat with --no-push
    try:
        cmd = [
            str(SCRIPT_DIR / "set-control-chat"),
            "--path", str(control.parent),
            "--no-push",
            "send", recipient, message
        ]
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
        if result.returncode == 0:
            msg_id = str(uuid.uuid4())[:8]
            return json.dumps({
                "status": "queued",
                "id": msg_id,
                "delivery": "next sync cycle (~15s)"
            })
        else:
            error = result.stderr.strip() or result.stdout.strip()
            return f"Error: {error}"
    except Exception as e:
        return f"Error sending message: {e}"


@mcp.tool(annotations=READ_ONLY)
def get_inbox(since: str = None) -> str:
    """Get directed messages for the current agent.

    Reads local outbox files (no git operations). Messages are filtered
    to those addressed to the current member.

    Args:
        since: Optional ISO timestamp to filter messages (e.g., "2026-02-08T08:00:00Z").

    Returns formatted inbox messages or "No messages".
    """
    project_name = _resolve_project_name()
    if not project_name:
        return "Error: No project with set-control found"

    control = _find_control_worktree()
    if not control:
        return "Error: No .set-control worktree found"

    # Use set-control-chat to read messages
    try:
        cmd = [
            str(SCRIPT_DIR / "set-control-chat"),
            "--path", str(control.parent),
            "--json",
            "read"
        ]
        if since:
            cmd.extend(["--since", since])

        result = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
        if result.returncode == 0:
            messages = json.loads(result.stdout)
            if not messages:
                return "No messages"

            # Format as readable text
            lines = []
            for msg in messages:
                ts = msg.get("ts", "")[:19].replace("T", " ")
                sender = msg.get("from", "?")
                text = msg.get("text", "[encrypted]")
                lines.append(f"[{ts}] {sender}: {text}")
            return "\n".join(lines)
        else:
            error = result.stderr.strip() or result.stdout.strip()
            return f"Error: {error}"
    except Exception as e:
        return f"Error reading inbox: {e}"


# ============================================================================
# KNOWLEDGE-BASE TOOLS - thin shells over the set-kb CLI (the single surface)
# ============================================================================

# Long timeout: the FIRST search in a project builds the whole index before it
# answers, and the largest registered corpora are thousands of files. Every
# later call is an incremental refresh.
_KB_TIMEOUT_S = 600


def _kb_project(name: str) -> tuple[Optional[str], Optional[str], Optional[str]]:
    """(registry name, directory, None) for a loosely given project name, else
    (None, None, why). Matched as `fleet_project` matches it, archived and session-denied
    projects out (B-351)."""
    brief = _fleet_brief()
    from set_kb.lifecycle import ProjectError, registry_path, registry_project_root
    from set_kb.project import resolve_root
    from set_orch import glm_read

    try:
        with open(registry_path(), encoding="utf-8") as f:
            entries = json.load(f).get("projects") or {}
        reg_list = [
            {"name": n, "path": os.path.expanduser(str(e["path"]))}
            for n, e in entries.items()
            if isinstance(e, dict) and e.get("path")
        ]
        denied_names, denied_paths = glm_read.denied_registry_sets(reg_list)
        names = sorted(
            n for n, e in entries.items()
            if not (isinstance(e, dict) and e.get("archived"))
            and not glm_read.is_denied(
                n,
                os.path.expanduser(str(e["path"])) if isinstance(e, dict) and e.get("path") else None,
                denied_names=denied_names,
                denied_paths=denied_paths,
            )
        )
    except (OSError, ValueError, AttributeError) as e:
        return None, None, f"the project registry could not be read: {e}"
    found = brief.match_projects(name, names)
    if not found:
        return None, None, f"no registered project matches {name!r}"
    if len(found) > 1:
        return None, None, f"{len(found)} projects match {name!r}, say which one: {', '.join(found)}"
    try:
        root = registry_project_root(found[0])
        top = resolve_root(root)
    except ProjectError as e:
        return None, None, str(e)
    if glm_read.is_denied(found[0], root, denied_names=denied_names, denied_paths=denied_paths):
        return None, None, f"no registered project matches {name!r}"
    # set-kb serves the whole repository around its cwd: a folder registered
    # inside another repository would answer with the parent's documents.
    if os.path.realpath(top) != os.path.realpath(root):
        return None, None, f"{found[0]} is a folder inside the repository {top}, not a repository of its own"
    return found[0], root, None


def _run_set_kb(args: list[str], timeout: int = _KB_TIMEOUT_S, project_dir: Optional[str] = None) -> tuple[int, str, str]:
    """Run `bin/set-kb` in one project: `project_dir` when given, else
    CLAUDE_PROJECT_DIR — the directory this server was registered for — so an
    agent in any initialized project gets hits from its OWN index (AC: agent in
    a project calls the tool)."""
    project_dir = project_dir or os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()
    exe = str(SCRIPT_DIR / "set-kb")
    try:
        result = subprocess.run(
            [exe, *args],
            capture_output=True,
            text=True,
            timeout=timeout,
            cwd=project_dir,
        )
        return result.returncode, result.stdout, result.stderr
    except subprocess.TimeoutExpired:
        return 124, "", f"set-kb {' '.join(args[:1])} timed out after {timeout}s"
    except OSError as e:
        return 127, "", f"could not run {exe}: {e}"


def _kb_result(code: int, out: str, err: str, what: str) -> str:
    """Success passes the JSON contract through verbatim; failure returns the
    engine's error text, never an empty result (AC: engine failure surfaces —
    an empty hit list would read as 'the corpus has nothing', which is a
    different and FALSE statement than 'the engine could not run')."""
    if code == 0:
        return out
    detail = (err.strip() or out.strip() or f"exit {code}")
    return f"set-kb {what} failed (exit {code}): {detail}"


def _kb_call(args: list[str], project: Optional[str], what: str) -> str:
    """One set-kb call. With `project`, the answer names the project the loose
    name resolved to, so a wrong match cannot pass for the intended one."""
    if not project:
        return _kb_result(*_run_set_kb(args), what)
    name, root, why = _kb_project(project)
    if why:
        return f"set-kb {what} failed: {why}"
    code, out, err = _run_set_kb(args, project_dir=root)
    if code != 0:
        return f"{_kb_result(code, out, err, what)} (project {name})"
    try:
        return json.dumps({"project": name, **json.loads(out)}, ensure_ascii=False, indent=2)
    except (ValueError, TypeError):
        return out


@mcp.tool(annotations=READ_ONLY)
def kb_search(
    query: str,
    limit: int = 10,
    root: Optional[str] = None,
    channel: Optional[str] = None,
    scope: Optional[str] = None,
    exclude_path: Optional[str] = None,
    linked: bool = True,
    project: Optional[str] = None,
) -> str:
    """Search this project's knowledge base (markdown, section-level BM25),
    and the linked projects its kb.json names (`linked`), each in its own index.

    Returns the versioned JSON contract: hits (repository-relative path,
    headingPath, heading, snippet, score, channel, scope, suppressedSections,
    duplicateCount), plus what the page did NOT search (total, hasMore,
    exclusions, refreshed, notes). `linked` holds one page per linked project
    (its hits carry `project`; fetch one with kb_get(path, project=...)), or
    that link's `error` when it could not be searched.

    Args:
        query: The search text.
        limit: Maximum hits on the page (default 10).
        root: Restrict to one configured source root.
        channel: Restrict to one configured channel.
        scope: Restrict to one captured scope (name=value).
        exclude_path: A path fragment to exclude from the page.
        linked: Also search the linked projects (default True).
        project: Search this registered project instead of the current one (a
            name `fleet_overview` lists; a part of it is enough).
    """
    args = ["search", query, "--limit", str(int(limit)), "--json"]
    if not linked:
        args.append("--no-linked")
    if root:
        args += ["--root", root]
    if channel:
        args += ["--channel", channel]
    if scope:
        args += ["--scope", scope]
    if exclude_path:
        args += ["--exclude-path", exclude_path]
    return _kb_call(args, project, "search")


@mcp.tool(annotations=READ_ONLY)
def kb_get(path: str, section: Optional[str] = None, project: Optional[str] = None) -> str:
    """Print a file from this project's knowledge base, or one section of it,
    verbatim. `path` is a hit's repository-relative path, accepted unchanged.

    With `section` (a heading path, or an unambiguous leaf heading), prints
    exactly that section. An ambiguous leaf lists its full heading paths and
    prints neither section.

    Args:
        path: Repository-relative path, exactly as a hit carried it.
        section: Optional heading path / unambiguous leaf heading.
        project: The registered project to read from: the one you searched, or
            the `project` a linked hit carried.
    """
    args = ["get", path, "--json"]
    if section:
        args += ["--section", section]
    return _kb_call(args, project, "get")


# ============================================================================
# RESOURCES - Data that agents can read
# ─── Fleet (spoken-length, read-only) ────────────────────────────


def _fleet_brief():
    """The fleet reader, imported on first use: the server's other tools do not need it."""
    lib = str(SET_TOOLS_ROOT / "lib")
    if lib not in sys.path:
        sys.path.insert(0, lib)
    from set_orch.fleet import brief
    return brief


@mcp.tool(annotations=READ_ONLY)
def fleet_overview() -> str:
    """
    Every registered project with a live agent session or an open wave board: what it works
    on, done/open/blocked, live sessions. Most urgent first, short enough to read aloud.
    """
    return _fleet_brief().overview()


@mcp.tool(annotations=READ_ONLY)
def fleet_project(name: str) -> str:
    """
    One project: current wave, items in progress and blocked, what waits for the owner,
    latest commits.

    Args:
        name: the project name or a part of it; case and accents are ignored
    """
    return _fleet_brief().project(name)


@mcp.tool(annotations=READ_ONLY)
def fleet_waiting() -> str:
    """
    Everything that waits for the owner over all projects, oldest first.
    """
    return _fleet_brief().waiting_for_owner()


# ============================================================================

@mcp.resource("set://worktrees")
def worktrees_resource() -> str:
    """Current worktree list as a resource"""
    return list_worktrees()


@mcp.resource("set://ralph/status")
def ralph_status_resource() -> str:
    """Current Ralph loop status as a resource"""
    return get_ralph_status()


@mcp.resource("set://team")
def team_resource() -> str:
    """Team member status as a resource"""
    return get_team_status()


# ============================================================================
# MAIN
# ============================================================================

if __name__ == "__main__":
    logger.info("Starting set-core MCP server...")
    mcp.run(transport="stdio")
