"""Spoken-length, read-only answers about the whole fleet (change `fleet-mcp-brief`).

Three answers for an MCP client that reads them out: every project with something going
on, one project by a loose name, and everything that waits for the owner. Built from
files and local read-only commands only: nothing is written, no cursor moves, no model
is called. Board, bus and commit text is returned to the caller and never logged.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import time
import unicodedata
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .. import glm_read
from ..project_registry import load_projects
from . import discovery, instruct, waiting, waveboards

logger = logging.getLogger(__name__)

#: Longest answer: what can still be listened to.
LIMIT = 2000
LINE_MAX = 110
_OPEN = ("todo", "doing", "blocked")


def _clip(text: Any, size: int = LINE_MAX) -> str:
    line = " ".join(str(text or "").split())
    return line if len(line) <= size else line[: size - 1].rstrip() + "…"


def _age(since: Optional[float], now: float) -> str:
    if since is None:
        return "age unknown"
    seconds = max(0, now - since)
    if seconds >= 2 * 86400:
        return f"{int(seconds // 86400)} days"
    if seconds >= 2 * 3600:
        return f"{int(seconds // 3600)} h"
    return f"{int(seconds // 60)} min"


def _stamp(value: Any) -> Optional[float]:
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _fit(head: str, blocks: List[str], noun: str) -> str:
    """Head plus as many blocks as fit, most urgent first; says how many were left out."""
    out = head
    for index, block in enumerate(blocks):
        left = len(blocks) - index
        tail = f"\n(+{left} more {noun} not read out)"
        reserve = len(tail) if left > 1 else 0
        if len(out) + 1 + len(block) + reserve > LIMIT:
            return _clip_answer(out + tail)
        out += "\n" + block
    return _clip_answer(out)


def _clip_answer(text: str) -> str:
    return text if len(text) <= LIMIT else text[: LIMIT - 1] + "…"


def _projects_and_denied() -> Tuple[List[Dict[str, str]], bool, set[str], set[str]]:
    """`(visible_projects, registry_had_entries, denied_names, denied_paths)` (B-351)."""
    raw = load_projects()
    denied_names, denied_paths = glm_read.denied_registry_sets(raw)
    visible = [
        {"name": p["name"], "root": os.path.realpath(p["path"])}
        for p in raw
        if p.get("name") and p.get("path") and not p.get("archived")
        and not glm_read.is_denied(
            p["name"], p["path"], denied_names=denied_names, denied_paths=denied_paths
        )
    ]
    return visible, bool(raw), denied_names, denied_paths


def _item_denied(item: Dict[str, Any], denied_names: set[str], denied_paths: set[str]) -> bool:
    """Whether a waiting-queue item belongs to a denied project in this session (B-351)."""
    if not glm_read.is_glm_session():
        return False
    proj = str(item.get("project") or "").strip()
    if proj and glm_read.is_denied(proj, denied_names=denied_names, denied_paths=denied_paths):
        return True
    agent = str(item.get("agent") or "").strip()
    if agent:
        prefix = agent.split("#", 1)[0].strip()
        if prefix and glm_read.is_denied(prefix, denied_names=denied_names, denied_paths=denied_paths):
            return True
    room = str(item.get("room") or "").strip()
    if room.startswith("dm-") and "--" in room:
        for party in room[3:].split("--"):
            if party and glm_read.is_denied(party, denied_names=denied_names, denied_paths=denied_paths):
                return True
    return False


def _boards(project: Dict[str, str], unread: List[str]) -> List[Tuple[Dict[str, Any], Dict[str, Any]]]:
    """(summary, data) of every board of one project; one that cannot be read is named."""
    folder = Path(project["root"]) / waveboards.JOB_DIR
    out = []
    for path in sorted(folder.glob("*.json")) if folder.is_dir() else []:
        label = f"board {project['name']}/{path.stem}"
        try:
            summary = waveboards.summarise_board(project["name"], path)
            if summary.get("unreadable"):
                unread.append(label)
                continue
            out.append((summary, json.loads(path.read_text(encoding="utf-8"))))
        except Exception as exc:  # one malformed board must not empty the whole answer
            logger.warning("fleet brief: a board of %s could not be read: %s",
                           project["name"], type(exc).__name__)
            unread.append(label)
    return out


def _list(value: Any) -> list:
    return value if isinstance(value, list) else []


def _items(data: Dict[str, Any]):
    for wave in _list(data.get("waves")):
        for item in _list(wave.get("items")) if isinstance(wave, dict) else []:
            if isinstance(item, dict):
                yield item


def _not_read(unread: List[str]) -> str:
    if not unread:
        return ""
    names = list(dict.fromkeys(unread))
    more = f" and {len(names) - 4} more" if len(names) > 4 else ""
    return f" Not read: {', '.join(names[:4])}{more}."


def _counts(boards) -> Dict[str, int]:
    total = {s: 0 for s in waveboards.STATUSES}
    for summary, _ in boards:
        for status, number in summary["counts"].items():
            total[status] = total.get(status, 0) + number
    return total


def _board_waits(project: str, boards) -> List[Dict[str, Any]]:
    """Unanswered waits of unfinished items. A wait has no time of its own: the item's is used."""
    out = []
    for _, data in boards:
        for item in _items(data):
            if item.get("status") in waveboards.FINISHED:
                continue
            for wait in _list(item.get("waits")):
                if not isinstance(wait, dict) or wait.get("answered"):
                    continue
                out.append({
                    "source": "board", "project": project,
                    "kind": str(wait.get("kind") or "wait"),
                    "who": wait.get("who"), "title": wait.get("text") or item.get("title"),
                    "since": _stamp(item.get("updated")),
                })
    return out


def _live() -> Tuple[Dict[str, list], List[str]]:
    """Live agents by project root, and the source that could not be read."""
    try:
        agents = discovery.discover_agents()
    except Exception as exc:  # one unread source must not empty the whole answer
        logger.warning("fleet brief: discovery failed (%s)", type(exc).__name__)
        return {}, ["live sessions"]
    out: Dict[str, list] = {}
    for agent in agents:
        if agent.project_root:
            out.setdefault(os.path.realpath(agent.project_root), []).append(agent)
    return out, []


def _focus(agents: list, seats) -> Optional[str]:
    """The newest scope a live session of this project declared on the bus."""
    declared = [seats[a.session_id] for a in agents if seats and a.session_id in seats]
    declared = [s for s in declared if s.focus_text]
    if not declared:
        return None
    return max(declared, key=lambda s: str(s.focus_at or "")).focus_text


def _commits(root: str, count: int) -> List[str]:
    try:
        proc = subprocess.run(
            ["git", "-C", root, "log", f"-{count}", "--format=%s"],
            stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=3,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        logger.warning("fleet brief: git log failed (%s)", type(exc).__name__)
        return []
    return proc.stdout.splitlines() if proc.returncode == 0 else []


def overview() -> str:
    seats = instruct.read_seats(timeout=3.0)
    live, unread = _live()
    rows = []
    projects, had_registry, _dn, _dp = _projects_and_denied()
    if not projects and not had_registry:
        unread.append("project registry")
    for project in projects:
        agents = live.get(project["root"], [])
        boards = _boards(project, unread)
        counts = _counts(boards)
        open_boards = [s for s, _ in boards if any(s["counts"].get(k) for k in _OPEN)]
        if not agents and not open_boards:
            continue
        waits = len(_board_waits(project["name"], boards))
        what = _focus(agents, seats)
        if not what and open_boards:
            newest = max(open_boards, key=lambda s: s.get("updated") or "")
            wave = newest.get("current_wave") or {}
            what = wave.get("title") or newest.get("title")
        if not what:
            what = next(iter(_commits(project["root"], 1)), "no description")
        numbers = []
        if boards:
            numbers.append(f"{counts['done']} done, {counts['todo'] + counts['doing']} open, "
                           f"{counts['blocked']} blocked")
        if waits:
            numbers.append(f"{waits} waiting")
        numbers.append(f"{len(agents)} live session(s)")
        rows.append(((waits, bool(agents), counts["blocked"], counts["doing"]),
                     f"- {project['name']}: {_clip(what, 80)} [{'; '.join(numbers)}]"))
    rows.sort(key=lambda r: r[0], reverse=True)
    head = f"{len(rows)} project(s) with something going on."
    head += _not_read(unread)
    return _fit(head, [r[1] for r in rows], "project(s)")


def _fold(text: str) -> str:
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return "".join(c if c.isalnum() else "-" for c in plain.lower()).strip("-")


def match_projects(name: str, names: List[str]) -> List[str]:
    """Exact name, else a trailing part of it (`konyvelo` → `shop-konyvelo`), else any part."""
    query = _fold(name)
    if not query:
        return []
    for test in (lambda n: n == query,
                 lambda n: n.endswith("-" + query),
                 lambda n: query in n):
        found = [n for n in names if test(_fold(n))]
        if found:
            return found
    return []


def project(name: str) -> str:
    projects, had_registry, denied_names, denied_paths = _projects_and_denied()
    found = match_projects(name, [p["name"] for p in projects])
    if not projects and not had_registry:
        return "The project registry could not be read."
    if not found:
        return _clip_answer(f"No registered project matches '{_clip(name, 60)}'.")
    if len(found) > 1:
        return _fit(f"{len(found)} projects match '{_clip(name, 60)}'; say which one:",
                    [f"- {n}" for n in found], "name(s)")
    target = next(p for p in projects if p["name"] == found[0])
    live, unread = _live()
    boards = _boards(target, unread)
    agents = live.get(target["root"], [])
    counts = _counts(boards)
    head = f"{target['name']}: {len(agents)} live session(s)"
    if boards:
        head += (f"; {counts['done']} done, {counts['todo'] + counts['doing']} open, "
                 f"{counts['blocked']} blocked")
    head += "."
    queued, queue_unread = _queue_for(target, denied_names, denied_paths)
    head += _not_read(unread + queue_unread)
    waits = [*_board_waits(target["name"], boards), *queued]
    waves, doing, blocked = [], [], []
    for summary, data in sorted(boards, key=lambda b: b[0].get("updated") or "", reverse=True):
        wave = summary.get("current_wave")
        if wave:
            waves.append(f"Current wave ({summary['job']}): "
                         f"{_clip(wave.get('title') or wave.get('id'), 60)}")
        for item in _items(data):
            status = item.get("status")
            if status not in ("doing", "blocked"):
                continue
            note = item.get("note")
            text = _clip(f"{item.get('title') or item.get('id')}" + (f" — {note}" if note else ""), 130)
            if status == "doing":
                doing.append((str(item.get("updated") or ""), f"In progress: {text}"))
            else:
                blocked.append((str(item.get("updated") or ""), f"Blocked: {text}"))

    lines: List[str] = []
    focus = _focus(agents, instruct.read_seats(timeout=3.0))
    if focus:
        lines.append(f"Working on: {_clip(focus, 160)}")
    # Each section has its own cap, so a long one cannot push the others out of the answer.
    lines += _capped([_wait_line(w) for w in waits], 3, "waiting")
    lines += _capped([t for _, t in sorted(blocked, reverse=True)], 3, "blocked")
    lines += _capped(waves, 2, "wave(s)")
    lines += _capped([t for _, t in sorted(doing, reverse=True)], 4, "in progress")
    commits = [f"Commit: {_clip(s, 80)}" for s in _commits(target["root"], 3)]
    # Room is kept for the commits: they come last and would be the part that is cut.
    room = LIMIT - len(head) - sum(len(c) + 1 for c in commits) - 40
    body = [head]
    for index, line in enumerate(lines):
        if len(line) + 1 > room:
            body.append(f"(+{len(lines) - index} more line(s) not read out)")
            break
        body.append(line)
        room -= len(line) + 1
    return _clip_answer("\n".join([*body, *commits]))


def _capped(lines: List[str], most: int, noun: str) -> List[str]:
    if len(lines) <= most:
        return lines
    return [*lines[:most], f"(+{len(lines) - most} more {noun})"]


def _wait_line(wait: Dict[str, Any]) -> str:
    who = f" (on {wait['who']})" if wait.get("who") else ""
    return f"Waiting{who}: {_clip(wait.get('title') or wait['kind'], 100)}"


def _queue() -> Tuple[List[Dict[str, Any]], List[str]]:
    """The dashboard's waiting queue without its one writing path, and the unread sources."""
    queue = waiting.build_queue(adapters={
        waiting.SOURCE_AGENT_QUESTIONS:
            lambda now: waiting.collect_agent_questions(now, prune=False),
        waiting.SOURCE_RUN_STATE: waiting.collect_run_state,
        waiting.SOURCE_BUS_OWNER: waiting.collect_bus_owner,
    })
    # `project-questions` has no reader yet, so it is not a failure to report.
    unread = [s["name"] for s in queue["sources"]
              if not s["measured"] and s["name"] != waiting.SOURCE_PROJECT_QUESTIONS]
    return queue["items"], unread


def _aliases(projects: List[Dict[str, str]]) -> Dict[str, str]:
    """Folder name → registered name: sessions and bus seats are named after the folder."""
    out = {os.path.basename(p["root"]): p["name"] for p in projects}
    out.update({p["name"]: p["name"] for p in projects})
    return out


def _project_of(item: Dict[str, Any], aliases: Dict[str, str]) -> Optional[str]:
    """A bus entry names no project; its sender's name starts with it."""
    name = item.get("project")
    if not name:
        agent = item.get("agent")
        name = agent.split("#")[0] if agent else None
    return aliases.get(name, name) if name else None


def _queue_for(
    target: Dict[str, str],
    denied_names: Optional[set[str]] = None,
    denied_paths: Optional[set[str]] = None,
) -> Tuple[List[Dict[str, Any]], List[str]]:
    items, unread = _queue()
    aliases = _aliases([target])
    dn = denied_names or set()
    dp = denied_paths or set()
    return [
        i for i in items
        if not _item_denied(i, dn, dp) and _project_of(i, aliases) == target["name"]
    ], unread


def waiting_for_owner() -> str:
    now = time.time()
    items, unread = _queue()
    projects, had_registry, denied_names, denied_paths = _projects_and_denied()
    if not projects and not had_registry:
        unread.append("project registry")
    items = [i for i in items if not _item_denied(i, denied_names, denied_paths)]
    for entry in projects:
        items += _board_waits(entry["name"], _boards(entry, unread))
    aliases = _aliases(projects)
    items.sort(key=lambda i: (i.get("since") is None, i.get("since") or 0.0))
    note = _not_read(unread)
    if not items:
        return "Nothing found." + note if unread else "Nothing waits for you."
    asking = sum(1 for i in items if i["source"] == waiting.SOURCE_AGENT_QUESTIONS)
    if asking:
        # They are the newest, so the oldest-first list would cut them first.
        note = f" {asking} of them are agents asking right now." + note
    # A watcher that repeats one message is one thing to hear, not ten.
    groups: Dict[Tuple[str, str], List[Dict[str, Any]]] = {}
    for item in items:
        key = (_project_of(item, aliases) or "unknown project", _clip(item.get("title"), 80))
        groups.setdefault(key, []).append(item)
    blocks = []
    for (name, title), same in groups.items():
        item = same[0]
        who = f", on {item['who']}" if item.get("who") else ""
        times = f" (×{len(same)})" if len(same) > 1 else ""
        blocks.append(f"- {name} ({item['kind']}{who}, {_age(item.get('since'), now)}): {title}{times}")
    return _fit(f"{len(items)} waiting, oldest first.{note}", blocks, "item(s)")
