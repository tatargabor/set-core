"""The fleet arranged by the work it does: who started whom, for what, and how far it is.

One answer for two drawings — the project column's `work` mode and the connections view — so
the two cannot disagree. Everything here is arranged from facts the listing, the close records
and the cards already carry; the one thing this module measures is whether a wait is over.

## The states, and why nothing is guessed

`need`   a question or a permission prompt is open, or the turn ended on `NEED INPUT:`
`work`   a turn is running
`done`   the turn ended on `ALL DONE:` and no command of it runs in the background
`over`   it ended on `WAITING ON:` and the check that line names has passed
`wait`   it ended on `WAITING ON:`
`quiet`  anything else

A message that merely reads as finished is `quiet`. `done` is what the view offers to close, so
a guess there would offer an agent somebody still needs.

## Confidentiality

Lines are session content from projects that are not this framework's. They are answered at
request time and never logged, cached or written.
"""

from __future__ import annotations

import logging
import os
import re
import subprocess
import threading
import time
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Tuple

from ..providers.defaults import DEFAULT_MODEL_IDS, DEFAULT_MODEL_IDS_PROVIDER
from . import cards as cards_mod
from . import memory_kills
from . import requester as requester_mod

logger = logging.getLogger(__name__)

NEED, WORK, DONE, OVER, WAIT, QUIET = "need", "work", "done", "over", "wait", "quiet"
STATES = (NEED, WORK, OVER, WAIT, QUIET, DONE)

LINE_CHARS = 180
#: One command running longer than this is worth a look: it is as often stuck as busy.
LONG_COMMAND_SECONDS = 2 * 3600.0

#: Openings of runtime titles that describe the framework's own prompt, not the work.
GENERIC_TITLES = ("agent mandate session", "autopilot continue", "auto-continue after",
                  "idle wait", "project desk session", "handoff")


# --------------------------------------------------------------------------- #
# Is the wait over
# --------------------------------------------------------------------------- #

_TAG_CHECK = re.compile(r"git tag --contains[ =]+([0-9a-f]{7,40})\b")
_AGENT_CHECK = re.compile(r"\bagent:([A-Za-z0-9][A-Za-z0-9._-]{0,80})")
TAG_CACHE_SECONDS = 60.0
_tag_cache: Dict[Tuple[str, str], Tuple[float, Optional[List[str]]]] = {}
_tag_lock = threading.Lock()


def tags_containing(root: str, sha: str, *, now: Optional[float] = None) -> Optional[List[str]]:
    """Tags of the repository at `root` that contain a commit; None when it cannot be told.

    Only a validated hex string reaches the command line. Nothing is fetched: this reads the
    tags the checkout already has.
    """
    if not re.fullmatch(r"[0-9a-f]{7,40}", sha) or not os.path.isdir(root):
        return None
    now = time.monotonic() if now is None else now
    with _tag_lock:
        hit = _tag_cache.get((root, sha))
        if hit is not None and now - hit[0] < TAG_CACHE_SECONDS:
            return hit[1]
    answer: Optional[List[str]] = None
    try:
        proc = subprocess.run(["git", "-C", root, "tag", "--sort=creatordate", "--contains", sha],
                              capture_output=True, text=True, timeout=5)
        if proc.returncode == 0:
            answer = [t for t in proc.stdout.split("\n") if t.strip()]
    except (OSError, subprocess.SubprocessError) as exc:
        logger.debug("fleet work view: tag check failed (%s)", type(exc).__name__)
    with _tag_lock:
        if len(_tag_cache) > 500:
            _tag_cache.clear()
        _tag_cache[(root, sha)] = (now, answer)
    return answer


def wait_over(text: Optional[str], root: Optional[str],
              agent_finished: Callable[[str], Optional[bool]],
              tags: Callable[[str, str], Optional[List[str]]] = tags_containing) -> Optional[str]:
    """What ended the wait, in a few words, or None while it lasts or cannot be checked.

    With several checks named, all of them have to pass.
    """
    text = text or ""
    evidence: List[str] = []
    for sha in dict.fromkeys(_TAG_CHECK.findall(text)):
        found = tags(root, sha) if root else None
        if not found:
            return None
        evidence.append(f"{sha[:8]} is released in {found[0]}")
    for label in dict.fromkeys(_AGENT_CHECK.findall(text)):
        if agent_finished(label) is not True:
            return None
        evidence.append(f"{label} has finished")
    return "; ".join(evidence) or None


# --------------------------------------------------------------------------- #
# One agent
# --------------------------------------------------------------------------- #

def _short(text: Any, limit: int = LINE_CHARS) -> str:
    """One plain line: markdown emphasis, links and code marks removed."""
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", str(text or ""))
    text = " ".join(re.sub(r"[*`#>|]+", " ", text).split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


#: Every desk has the same goal and a runtime title from whichever request it answered last.
DESK_TITLE = "Desk: answers other projects"


def title_of(card: Optional[Mapping[str, Any]], runtime: Any, goal: Any, label: Any,
             *, desk: bool = False) -> Tuple[str, str]:
    """(title, where it came from): the card, the runtime, the goal, or the label."""
    if card and card.get("title"):
        return str(card["title"]), "card"
    if desk:
        return DESK_TITLE, "label"
    runtime = _short(runtime, cards_mod.TITLE_MAX)
    if runtime and runtime != label and not runtime.lower().startswith(GENERIC_TITLES):
        return runtime, "runtime"
    first = next((line for line in str(goal or "").splitlines() if line.strip()), "")
    if first:
        return _short(first, cards_mod.TITLE_MAX), "goal"
    return str(label or "no name"), "label"


def cut_off(row: Mapping[str, Any], now: Optional[float] = None) -> bool:
    """True when the open command is older than the process: it died with an earlier one.

    A resumed session's log still ends on the call its last process was making, and the log
    alone reads as "a command is running" — for ever, because nothing will answer it.
    """
    started, elapsed = row.get("process_started_at"), row.get("tool_elapsed_seconds")
    if not isinstance(started, (int, float)) or not isinstance(elapsed, (int, float)):
        return False
    age = (time.time() if now is None else now) - started
    return elapsed > age and row.get("runtime_status") != "busy"


def state_of(row: Mapping[str, Any]) -> str:
    """The state before a wait is checked. The order is the rule: see the module docstring."""
    handover = row.get("handover")
    if row.get("state") in ("asking", "working") and cut_off(row):
        return QUIET
    if row.get("state") == "asking" or row.get("attention") == "prompt" or handover == "need_input":
        return NEED
    if row.get("state") == "working" or row.get("attention") == "working":
        return WORK
    if handover == "all_done":
        # With a command of its own still running it is not over: `done` is what gets closed.
        return QUIET if row.get("background_running") else DONE
    if handover == "waiting_on":
        return WAIT
    return QUIET


def _hours(seconds: float) -> str:
    return f"{seconds / 3600:.0f} h"


def line_of(row: Mapping[str, Any], state: str) -> str:
    said = _short(row.get("handover_text"))
    if state == NEED:
        tp = row.get("trust_prompt")
        if isinstance(tp, Mapping):
            return f"trust prompt: {tp.get('folder') or tp.get('label') or 'workspace'}"
        if row.get("state") == "asking" and row.get("waiting_for"):
            return f"{row['waiting_for']}: {row.get('tool') or 'a tool'}"
        return said or ("a question is open" if row.get("state") == "asking" else "a prompt is open")
    if state == WORK:
        elapsed = row.get("tool_elapsed_seconds")
        if isinstance(elapsed, (int, float)) and elapsed > LONG_COMMAND_SECONDS:
            return f"one command has been running for {_hours(elapsed)}"
        return ""
    if state in (DONE, WAIT):
        return said
    if cut_off(row):
        return "brought back; the command it was running when it closed was cut off"
    if row.get("background_running"):
        return ("it says it has finished, and a background command of it is still running"
                if row.get("handover") == "all_done" else "a background command is running")
    return _short(row.get("excerpt")) if row.get("excerpt_from") == "agent" else ""


_CLOCK = re.compile(r"(?<![\d:.-])([01]?\d|2[0-3]):([0-5]\d)(?![\d:])")


def brief_of(row: Mapping[str, Any], state: str) -> Optional[str]:
    """What a one-line row says beside the title, or None where the state and its age say it all.

    Only what is measured or named in a form the framework knows. A clock time counts only beside
    the scheduler's own name: other times in the text say when something happened.
    """
    if state == WORK:
        elapsed = row.get("tool_elapsed_seconds")
        if isinstance(elapsed, (int, float)) and elapsed > LONG_COMMAND_SECONDS:
            return f"one command, {_hours(elapsed)}"
    if state == WAIT:
        text = str(row.get("handover_text") or "")
        clocks = {m.group(0) for m in _CLOCK.finditer(text)}
        if "ScheduleWakeup" in text and len(clocks) == 1:
            return f"until {clocks.pop()}"
        if _AGENT_CHECK.search(text):
            return "for an agent"
        if row.get("background_running"):
            return "for its command"
    return None


def _project_of(row: Mapping[str, Any]) -> str:
    """The project, also for an agent whose checkout is gone (`<name> (deleted)`)."""
    name = str((row.get("mandate") or {}).get("project") or row.get("project") or "unknown")
    return name[: -len(" (deleted)")] if name.endswith(" (deleted)") else name


# --------------------------------------------------------------------------- #
# What it runs as
# --------------------------------------------------------------------------- #

_WINDOW = re.compile(r"(\[1m\]|-\d{8})+$")
#: A name specific enough to be compared: a family with a version, not a shorthand.
_FULL_ID = re.compile(r"^(claude|gemini|glm)-.*\d")
_EFFORT = re.compile(r"-(low|medium|high|xhigh|max)$")


def _other_model(recorded: str, running: str, effort: Optional[str], table: Mapping[str, str]) -> bool:
    """True only when both names can be told and they are two models."""
    asked = _WINDOW.sub("", recorded)
    asked = _WINDOW.sub("", table.get(asked, asked))
    seen = _WINDOW.sub("", running)
    seen = _WINDOW.sub("", table.get(seen, seen))
    if asked == seen or not _FULL_ID.match(asked):
        return False
    # `agy` keeps the effort at the end of the name; a record may hold it apart.
    if asked.startswith("gemini-") and not _EFFORT.search(asked):
        return (_EFFORT.sub("", seen) if not effort else seen) != (asked if not effort else f"{asked}-{effort}")
    return True


def runs_of(row: Mapping[str, Any],
            model_ids: Optional[Mapping[str, Mapping[str, str]]] = None) -> Dict[str, Any]:
    """What the start record says the agent runs as, beside the model it is measured to run.

    `model_ids` is each provider's catalogue-name table; without one the shipped table is used.
    """
    record = row.get("provider") or {}
    if not record.get("recorded"):
        record = {}
    running = next((m for m in ((row.get(key) or {}).get("model") for key in ("context", "cache"))
                    if m and not str(m).startswith("<")), None)
    provider, model = record.get("provider"), record.get("model")
    table = (model_ids or {}).get(provider or DEFAULT_MODEL_IDS_PROVIDER)
    if table is None:
        table = DEFAULT_MODEL_IDS if provider in (None, DEFAULT_MODEL_IDS_PROVIDER) else {}
    return {"kind": record.get("kind"), "provider": provider, "model": model, "effort": record.get("effort"),
            "running_model": running,
            "differs": bool(model and running and _other_model(model, running, record.get("effort"), table))}


# --------------------------------------------------------------------------- #
# The arrangement
# --------------------------------------------------------------------------- #

def arrange(
    listing: Mapping[str, Any],
    *,
    cards: Optional[Mapping[str, Mapping[str, Any]]] = None,
    closes: Optional[Iterable[Mapping[str, Any]]] = None,
    mandates: Optional[Mapping[str, Mapping[str, Any]]] = None,
    sessions: Optional[List[requester_mod.RecordedSession]] = None,
    closed_since: Optional[float] = None,
    kills: Optional[Mapping[str, List[memory_kills.Kill]]] = None,
    tags: Callable[[str, str], Optional[List[str]]] = tags_containing,
    model_ids: Optional[Mapping[str, Mapping[str, str]]] = None,
) -> Dict[str, Any]:
    """`{"groups": […], "counts": {…}, "closed_count": n}` — see the module docstring.

    `closes` are read only when `closed_since` is given; each closed label appears once.
    `kills` are the last day's memory kills by unit: a running agent one happened in says so.
    """
    cards = cards or {}
    # An agent in a directory that is no known repository has no project of its own; the listing's
    # group is then the name every other control uses for it.
    rows = [{**row, "project": row.get("project") or group.get("name")}
            for group in listing.get("projects") or [] for row in group.get("agents") or []
            if row.get("pid") and (row.get("kind") or "interactive") == "interactive"]
    by_pid = {row["pid"]: row for row in rows}
    by_label = {row["terminal_label"]: row for row in rows if row.get("terminal_label")}
    directory = requester_mod.Directory(requester_mod.live_from_listing(listing), mandates, sessions)
    card_of = {row["pid"]: cards_mod.find(cards, unit=row.get("unit"), session_id=row.get("session_id"))
               for row in rows}

    def is_desk(row: Mapping[str, Any]) -> bool:
        return (row.get("mandate") or {}).get("kind") == "desk"

    def starter(row: Mapping[str, Any]) -> Optional[Mapping[str, Any]]:
        """The live agent this one is placed under. A desk is always at the top (design D3)."""
        return None if is_desk(row) else by_pid.get((row.get("started_by") or {}).get("pid"))

    def group_key(row: Mapping[str, Any]) -> Tuple[str, str]:
        seen = set()
        while True:
            seen.add(row["pid"])
            card = card_of.get(row["pid"])
            if card and card.get("work"):
                return "work", str(card["work"])
            above = starter(row)
            if above is None or above["pid"] in seen:
                break
            row = above
        # The chain ends at an agent that is gone: its card still names the work.
        gone = row.get("started_by") or {}
        if not is_desk(row) and gone.get("state") == requester_mod.ENDED:
            card = cards_mod.of_label(cards, gone.get("label"))
            if card and card.get("work"):
                return "work", str(card["work"])
        return "project", _project_of(row)

    def finished(label: str) -> Optional[bool]:
        row = by_label.get(label)
        if row is not None:
            return state_of(row) == DONE
        return True if directory.resolve(label)["state"] == requester_mod.ENDED else None

    nodes: Dict[int, Dict[str, Any]] = {}
    for row in rows:
        mandate = row.get("mandate") or {}
        card = card_of[row["pid"]]
        title, source = title_of(card, row.get("runtime_name"), mandate.get("goal"),
                                 row.get("terminal_label") or row.get("name"), desk=is_desk(row))
        state, line = state_of(row), None
        if state == WAIT:
            root = next((r for r in (row.get("cwd"), row.get("project_root"), mandate.get("cwd"))
                         if r and os.path.isdir(str(r))), None)
            over = wait_over(row.get("handover_text"), root, finished, tags)
            if over:
                state, line = OVER, over
        kill = memory_kills.last_since(kills, row.get("unit"), row.get("process_started_at"))
        nodes[row["pid"]] = {
            "pid": row["pid"], "label": row.get("terminal_label"), "name": row.get("name"),
            "project": row.get("project"), "session_id": row.get("session_id"), "cwd": row.get("cwd"),
            "title": title, "title_source": source, "work": (card or {}).get("work"),
            "goal": mandate.get("goal"), "done_when": mandate.get("done_when"),
            "desk": is_desk(row), "state": state,
            "line": line if line is not None else line_of(row, state),
            "brief": brief_of(row, state), "said_at": row.get("said_at"),
            "started_by": row.get("started_by"),
            "context_tokens": (row.get("context") or {}).get("tokens"),
            "last_movement_seconds": row.get("last_movement_seconds"),
            # How long the person has been needed. The log file is touched while a prompt is open, so
            # the last movement said 5 minutes over a wait of eleven hours (B-406).
            "needed_seconds": row.get("input_wait_seconds") if state == NEED else None,
            "background_running": bool(row.get("background_running")),
            "memory_kill_at": kill.at if kill else None,
            "runs": runs_of(row, model_ids),
        }

    groups: Dict[Tuple[str, str], Dict[str, Any]] = {}

    def group(key: Tuple[str, str]) -> Dict[str, Any]:
        return groups.setdefault(key, {"kind": key[0], "name": key[1], "agents": [], "closed": []})

    keys = {row["pid"]: group_key(row) for row in rows}
    children: Dict[Optional[int], List[int]] = {}
    for row in rows:
        above = starter(row)
        same = above is not None and keys[above["pid"]] == keys[row["pid"]] and above["pid"] != row["pid"]
        children.setdefault(above["pid"] if same else None, []).append(row["pid"])

    placed = set()

    def place(pid: int, depth: int, parent: Optional[int]) -> None:
        if pid in placed:
            return
        placed.add(pid)
        group(keys[pid])["agents"].append({**nodes[pid], "depth": depth, "parent_pid": parent})
        for child in sorted(children.get(pid, [])):
            place(child, depth + 1, pid)

    for pid in sorted(children.get(None, [])):
        place(pid, 0, None)
    for pid in sorted(nodes):  # two records naming each other: neither is a root, both are shown
        place(pid, 0, None)

    projects = _projects(rows, starter, is_desk)

    closed = _closed(closes or [], by_label, rows, cards, closed_since) if closed_since is not None else []
    latest = {c["label"]: c for c in closed}
    for item in closed:
        group(_closed_group(item, latest, directory, keys, cards))["closed"].append(item)

    order = sorted(groups.values(), key=lambda g: (not g["agents"], g["kind"] != "work", g["name"].lower()))
    counts = {state: sum(1 for n in nodes.values() if n["state"] == state) for state in STATES}
    return {"groups": order, "projects": projects, "counts": counts, "agents": len(nodes), "closed_count": len(closed)}


def _projects(rows: List[Mapping[str, Any]], starter: Callable[[Mapping[str, Any]], Optional[Mapping[str, Any]]],
              is_desk: Callable[[Mapping[str, Any]], bool]) -> List[Dict[str, Any]]:
    """The same agents as one entry per project, by name: `{name, lead_pid, agents: [{pid, depth}]}`.

    An agent belongs to the project of the topmost agent of its start chain, whatever work its card
    names: a declared work is a label here, not a second place to look for a project's agents. The
    lead is who the person talks to about the project: a session nobody started (the coordinating
    one first, then the oldest), else the desk, else the first agent. The choice reads nothing that
    changes while a session lives, so the entry keeps its lead from one poll to the next.
    """
    above = {row["pid"]: starter(row) for row in rows}

    def top(row: Mapping[str, Any]) -> Mapping[str, Any]:
        seen = {row["pid"]}
        while (up := above.get(row["pid"])) is not None and up["pid"] not in seen:
            seen.add(up["pid"])
            row = up
        return row

    def rank(row: Mapping[str, Any]) -> tuple:
        started = row.get("process_started_at")
        by_hand = not is_desk(row) and not row.get("started_by")
        return (0 if by_hand else 1 if is_desk(row) else 2,
                (row.get("provider") or {}).get("kind") != "coordinate",
                started if isinstance(started, (int, float)) else float("inf"), row["pid"])

    members: Dict[str, List[Mapping[str, Any]]] = {}
    for row in rows:
        members.setdefault(_project_of(top(row)), []).append(row)
    out = []
    for name, own in sorted(members.items(), key=lambda item: item[0].lower()):
        pids = {row["pid"] for row in own}
        under: Dict[Optional[int], List[Mapping[str, Any]]] = {}
        for row in own:
            up = above[row["pid"]]
            under.setdefault(up["pid"] if up is not None and up["pid"] in pids else None, []).append(row)
        lead = min(under.get(None) or own, key=rank)
        placed: Dict[int, int] = {}

        def place(row: Mapping[str, Any], depth: int) -> None:
            if row["pid"] not in placed:
                placed[row["pid"]] = depth
                for child in sorted(under.get(row["pid"], []), key=lambda r: r["pid"]):
                    place(child, depth + 1)

        for row in [lead, *sorted(under.get(None, []), key=rank), *sorted(own, key=rank)]:
            place(row, 0)
        out.append({"name": name, "lead_pid": lead["pid"],
                    "agents": [{"pid": pid, "depth": depth} for pid, depth in placed.items()]})
    return out


def _closed(closes: Iterable[Mapping[str, Any]], by_label: Mapping[str, Any],
            rows: List[Mapping[str, Any]], cards: Mapping[str, Mapping[str, Any]],
            since: float) -> List[Dict[str, Any]]:
    """Each label closed since then, once, under its latest close — unless it runs again."""
    running = {row.get("session_id") for row in rows}
    out: Dict[str, Dict[str, Any]] = {}
    for close in sorted(closes, key=lambda c: float(c.get("at") or 0), reverse=True):
        label, at = close.get("label"), float(close.get("at") or 0)
        if not label or at < since or label in by_label or close.get("session_id") in running:
            continue
        if label in out:
            out[label]["times"] += 1
            out[label]["requested_by"] = out[label]["requested_by"] or close.get("requested_by")
            out[label]["goal"] = out[label]["goal"] or close.get("goal")
            continue
        card = cards_mod.find(cards, session_id=close.get("session_id")) or cards_mod.of_label(cards, label)
        out[label] = {
            "id": close.get("id"), "label": label, "project": _project_of(close), "at": at,
            "reason": close.get("reason"),
            "cause": ((close.get("cause") or {}).get("value") or {}).get("cause"), "resumable": bool(close.get("resumable")),
            "resume_problem": close.get("resume_problem"), "goal": close.get("goal"),
            "requested_by": close.get("requested_by"), "desk": close.get("kind") == "desk",
            "work": (card or {}).get("work"), "card_title": (card or {}).get("title"), "times": 1,
        }
    for item in out.values():
        item["title"], item["title_source"] = title_of(
            {"title": item.pop("card_title")}, None, item["goal"], item["label"], desk=item["desk"])
    return list(out.values())


def _closed_group(item: Mapping[str, Any], latest: Mapping[str, Mapping[str, Any]],
                  directory: requester_mod.Directory, keys: Mapping[int, Tuple[str, str]],
                  cards: Mapping[str, Mapping[str, Any]]) -> Tuple[str, str]:
    """The group a closed agent belonged to, by the same rule the running ones follow."""
    seen = set()
    while True:
        seen.add(item["label"])
        if item.get("work"):
            return "work", str(item["work"])
        if item.get("desk") or not item.get("requested_by"):
            break
        found = directory.resolve(item["requested_by"], item.get("at"))
        if found["pid"] in keys:
            return keys[found["pid"]]
        card = cards_mod.of_label(cards, found["label"])
        if card and card.get("work"):
            return "work", str(card["work"])
        above = latest.get(found["label"] or "")
        if above is None or above["label"] in seen:
            break
        item = above
    return "project", str(item["project"])
