"""Recall candidates (recall-delivery, design D4–D7).

Two sources feed one machine-local queue, and the owner decides every line:

- **correction**: an owner prompt that corrects the agent toward automation the machine already
  has ("why do you need me for a test account", "the login tool does that"). The
  `UserPromptSubmit` hook recognises it, points the agent at the capability map in that same
  turn, and queues it.
- **relay-answer**: a relayed question the auto-answer decider abstained on and the owner then
  answered by hand. `collect()` reads the decision log; the decider is not changed.

The queue is ``<data dir>/set-core/recall/candidates.jsonl``, append-only. A decision is an
appended ``{"op": "accept"|"dismiss", "ids": [...]}`` line, never a deletion. A candidate holds
the owner's words and the agent's text before them, which can be consumer content. So the queue
stays on this machine, and log lines carry an id and a project only.

Ranking is by recurrence, not by a model's judgement (design D6). Recurrence is what predicted
a useful lesson in the upstream measurement; a judge's "lesson-ness" did not.
"""
from __future__ import annotations

import json
import logging
import os
import re
import secrets
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional

from .capabilities import fold

logger = logging.getLogger(__name__)

TEXT_LIMIT = 600
SIMILARITY = 0.5
# A relay answer is a lesson only when its question comes back in another session. Measured on
# the first live collect (2026-12-05): 327 hand answers made 321 groups, and the six groups of
# two were each one session's question relayed twice. Counted by entries, the doctor reported
# 321 groups waiting, and none of them was a recurring lesson.
RELAY_MIN_SESSIONS = 2

# Measured on the owner's own corrections (B-313, 21 days of transcripts), matched on folded
# text (lower case, no diacritics), so "miért kellek én" and "miert kellek en" are one pattern.
# A false positive costs one extra line of context and one candidate the owner can dismiss
# (design D4), so these lean broad.
CORRECTION_PATTERNS = [
    r"\bne viccel",
    r"\bmiert kell(ek|unk)?( en| nekem)?\b.{0,40}(fiok|jelszo|belep|login|kezzel|teszt)",
    r"\bmiert kellek\b",
    r"\bmiert (kezzel|nem (te|o|az)\b)",
    r"\b(nem kell|ne) kezzel\b",
    r"\b(erre|ra|hozza) (mar )?van (egy )?(eszkoz|tool|skill|script|rendszer|automat)",
    r"\bvan ra (eszkoz|tool|skill|script|rendszer|automat)",
    r"\bbiztos van ra\b",
    r"\b(az|o|ez) megoldja\b",
    r"\b\w+ oldja meg\b",
    r"\b(neked|nektek|ennek|az adott \w+) (kell|kellene|kene) tudni",
    r"\bfel kell tudni hozni\b",
    r"\btudnia kell(ene)?\b",
    r"\bkellett volna (belep|o|neki|az)",
    r"\ble tudod (futtatni|csinalni|kerni)\b",
    r"\b(erre|ezert) epitettunk\b",
    r"\bmar (megbeszeltuk|mondtam|leirtam|megcsinaltuk|automatizaltuk)\b",
    r"\bhanyszor mondtam\b",
    r"\bwhy do (you|i) need (me|to)\b",
    r"\b(we|you) already ha(ve|s) (a |an )?(tool|skill|script|system|automation)\b",
    r"\bthere is (already )?a (tool|skill|script) for\b",
    r"\b(i|we) (already )?told you\b",
    r"\byou can (run|do) (it|this|that) yourself\b",
    r"\bdon'?t ask me to\b",
]


def data_dir() -> Path:
    root = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(root) / "set-core" / "recall"


def queue_path() -> Path:
    return data_dir() / "candidates.jsonl"


def extra_patterns_path() -> Path:
    from .capabilities import map_path

    return map_path().parent / "recall-patterns.txt"


def _compiled() -> List[re.Pattern]:
    pats = list(CORRECTION_PATTERNS)
    try:
        for line in extra_patterns_path().read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                pats.append(fold(line))
    except OSError:
        pass
    out = []
    for p in pats:
        try:
            out.append(re.compile(p))
        except re.error as e:
            logger.warning("recall pattern skipped (%s): %r", e, p)
    return out


def is_correction(text: str) -> Optional[str]:
    """The matched pattern's text when `text` corrects the agent toward existing automation."""
    t = fold(text)
    if not t:
        return None
    for rx in _compiled():
        m = rx.search(t)
        if m:
            return m.group(0)
    return None


def _trunc(text: str, limit: int = TEXT_LIMIT) -> str:
    text = str(text or "").strip()
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _append(rec: dict) -> None:
    path = queue_path()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    new = not path.exists()
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    if new:
        path.chmod(0o600)


def new_id() -> str:
    return "c-" + secrets.token_hex(4)


def project_for(cwd: str) -> str:
    """The registry name whose path contains `cwd`, else the directory name."""
    cwd = os.path.realpath(cwd or os.getcwd())
    try:
        from set_kb.lifecycle import registry_path

        reg = json.loads(Path(registry_path(None)).read_text(encoding="utf-8")).get("projects") or {}
    except (OSError, ValueError, ImportError):
        reg = {}
    best, best_len = None, -1
    for name, entry in reg.items():
        p = os.path.realpath(os.path.expanduser(str((entry or {}).get("path") or "")))
        if p and (cwd == p or cwd.startswith(p + os.sep)) and len(p) > best_len:
            best, best_len = name, len(p)
    return best or os.path.basename(cwd)


def last_assistant_text(transcript_path: str, max_bytes: int = 2_000_000) -> str:
    """The text of the last assistant message in a Claude Code transcript; '' when none."""
    try:
        size = os.path.getsize(transcript_path)
        with open(transcript_path, "rb") as f:
            if size > max_bytes:
                f.seek(size - max_bytes)
            lines = f.read().decode("utf-8", errors="replace").splitlines()
    except OSError:
        return ""
    for line in reversed(lines):
        if '"assistant"' not in line:
            continue
        try:
            o = json.loads(line)
        except ValueError:
            continue
        if o.get("type") != "assistant" or o.get("isSidechain"):
            continue
        parts = [b.get("text", "") for b in (o.get("message") or {}).get("content") or []
                 if isinstance(b, dict) and b.get("type") == "text"]
        if any(p.strip() for p in parts):
            return "\n".join(parts)
    return ""


def record_correction(text: str, *, cwd: str, session: str = "", transcript_path: str = "",
                      pattern: str = "") -> dict:
    rec = {"id": new_id(), "kind": "correction", "project": project_for(cwd), "session": session,
           "ts": time.time(), "pattern": pattern, "text": _trunc(text),
           "prev": _trunc(last_assistant_text(transcript_path)[-TEXT_LIMIT:]) if transcript_path else ""}
    _append(rec)
    logger.info("recall candidate queued: %s (%s)", rec["id"], rec["project"])
    return rec


# ---------------------------------------------------------------- relay answers (design D5)

COLLECT_OUTCOMES = {"no-decision", "below-bar"}


def _skip_reason(reason: str) -> bool:
    r = (reason or "").lower()
    return r.startswith("permission") or r.startswith("outward")


def collect(decision_log: Optional[Path] = None, registry: Optional[dict] = None) -> int:
    """Queue hand-answered relayed questions; idempotent by decision id. Returns how many."""
    if decision_log is None:
        from ..fleet.auto_answer import decision_log_path

        decision_log = decision_log_path()
    if registry is None:
        try:
            from set_kb.lifecycle import registry_path

            registry = json.loads(Path(registry_path(None)).read_text(encoding="utf-8")).get("projects") or {}
        except (OSError, ValueError):
            registry = {}
    seen = {r.get("decision") for r in read_queue() if r.get("kind") == "relay-answer"}
    added = 0
    try:
        fh = open(decision_log, encoding="utf-8", errors="replace")
    except OSError:
        logger.warning("decision log unreadable: %s", decision_log)
        return 0
    with fh:
        for line in fh:
            try:
                d = json.loads(line)
            except ValueError:
                continue
            did = d.get("id")
            if (not did or did in seen or d.get("kind") != "ask" or d.get("outcome") not in COLLECT_OUTCOMES
                    or not d.get("human_answer") or _skip_reason(str(d.get("reason") or ""))
                    or (registry and d.get("project") not in registry)):
                continue
            rec = {"id": new_id(), "kind": "relay-answer", "decision": did, "project": d.get("project"),
                   "session": d.get("session") or "", "ts": d.get("ts") or time.time(),
                   "text": _trunc(d.get("question")), "answer": _trunc(d.get("human_answer"))}
            _append(rec)
            seen.add(did)
            added += 1
    if added:
        logger.info("recall collect: %d relay answer(s) queued", added)
    return added


# ---------------------------------------------------------------- queue, groups, decisions

def read_queue(path: Optional[Path] = None) -> List[dict]:
    path = path or queue_path()
    out = []
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                try:
                    out.append(json.loads(line))
                except ValueError:
                    continue
    except OSError:
        pass
    return out


_STOP = set("a az es is hogy nem de meg mar ez egy van kell the and to of for it is you me this that "
            "in on be with".split())


def _tokens(text: str) -> set:
    return {w for w in re.findall(r"[a-z0-9]{3,}", fold(text)) if w not in _STOP}


def _jaccard(a: set, b: set) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


@dataclass
class Group:
    id: str
    project: str
    kind: str
    members: List[dict] = field(default_factory=list)
    state: str = "waiting"   # waiting | accepted | dismissed

    @property
    def count(self) -> int:
        """Occurrences: distinct sessions. An entry without a session counts on its own."""
        return len({m.get("session") or f"#{m.get('id')}" for m in self.members})

    @property
    def entries(self) -> int:
        return len(self.members)

    @property
    def recurring(self) -> bool:
        """A correction is the owner's own signal and always counts; a relay answer must recur."""
        return self.kind != "relay-answer" or self.count >= RELAY_MIN_SESSIONS

    @property
    def first(self) -> float:
        return min(m.get("ts") or 0 for m in self.members)

    @property
    def last(self) -> float:
        return max(m.get("ts") or 0 for m in self.members)

    @property
    def excerpt(self) -> str:
        m = self.members[-1]
        tail = f" => {m['answer']}" if m.get("answer") else ""
        return (str(m.get("text") or "")[:160] + tail[:100]).replace("\n", " ")


def groups(records: Optional[List[dict]] = None, include_decided: bool = False,
           include_single: bool = False) -> List[Group]:
    """Candidates grouped per project and kind by token similarity, most recurrent first.

    A relay-answer group seen in a single session is left out unless ``include_single``.
    """
    records = read_queue() if records is None else records
    decided: Dict[str, str] = {}
    for r in records:
        if r.get("op") in ("accept", "dismiss"):
            for i in r.get("ids") or []:
                decided[i] = "accepted" if r["op"] == "accept" else "dismissed"
    cands = sorted((r for r in records if r.get("kind") and r.get("id")), key=lambda r: r.get("ts") or 0)
    out: List[Group] = []
    toks: List[set] = []
    for c in cands:
        t = _tokens(str(c.get("text") or "") + " " + str(c.get("answer") or ""))
        home = None
        for g, gt in zip(out, toks):
            if g.project == c.get("project") and g.kind == c["kind"] and _jaccard(t, gt) >= SIMILARITY:
                home = g
                gt |= t
                break
        if home is None:
            home = Group(id=c["id"], project=str(c.get("project") or "?"), kind=c["kind"])
            out.append(home)
            toks.append(set(t))
        home.members.append(c)
    for g in out:
        states = {decided.get(m["id"], "waiting") for m in g.members}
        g.state = "waiting" if "waiting" in states else ("accepted" if "accepted" in states else "dismissed")
    if not include_decided:
        out = [g for g in out if g.state == "waiting"]
    if not include_single:
        out = [g for g in out if g.recurring]
    return sorted(out, key=lambda g: (-g.count, -g.entries, -g.last))


def find_group(gid: str) -> Optional[Group]:
    for g in groups(include_decided=True, include_single=True):
        if g.id == gid or any(m["id"] == gid for m in g.members):
            return g
    return None


def record_decision(op: str, group: Group, note: str = "") -> None:
    ids = [m["id"] for m in group.members]
    _append({"op": op, "ids": ids, "group": group.id, "ts": time.time(), "note": _trunc(note, 200)})
    logger.info("recall candidate group %s %s (%d member(s), %s)", group.id,
                "accepted" if op == "accept" else "dismissed", len(ids), group.project)


def accept_capability(group: Group, need: str, use: str, how: str = "", keywords: Iterable[str] = (),
                      regenerate: bool = True) -> Path:
    from . import capabilities as cm

    path = cm.append_entry(need, use, how=how, keywords=list(keywords))
    record_decision("accept", group, note=f"capability: {need}")
    if regenerate:
        regenerate_roles()
    return path


def regenerate_roles() -> int:
    """Re-render every project's role rule after a map change; returns how many were written."""
    from .. import project_roles as pr
    from . import capabilities as cm

    try:
        registry = json.loads(pr.registry_file().read_text(encoding="utf-8")).get("projects") or {}
    except (OSError, ValueError) as e:
        logger.warning("roles not regenerated, registry unreadable: %s", type(e).__name__)
        return 0
    out = pr.generate(registry, pr.load_roles(pr.role_file_path()), caps=cm.load_or_warn())
    logger.info("role rules regenerated: %d written, %d unchanged", len(out.written), len(out.unchanged))
    return len(out.written)


def accept_taught(group: Group, question: str, answer: str, explanation: str = "",
                  project_path: Optional[str] = None) -> Path:
    """Write the answer through the existing taught-answers path of the group's project
    (relay_teach: main checkout, pathspec commit, project hooks run, never pushed)."""
    import datetime as _dt

    from ..fleet import relay_teach as rt

    if project_path is None:
        from .. import project_roles as pr

        try:
            reg = json.loads(pr.registry_file().read_text(encoding="utf-8")).get("projects") or {}
        except (OSError, ValueError) as e:
            raise ValueError(f"registry unreadable ({type(e).__name__})") from None
        project_path = os.path.expanduser(str((reg.get(group.project) or {}).get("path") or ""))
    if not project_path or not os.path.isdir(project_path):
        raise ValueError(f"project {group.project!r} has no checkout on this machine")
    root = rt.main_checkout(project_path)
    if isinstance(root, str):
        raise ValueError(f"{group.project}: {root}")
    today = _dt.date.today().isoformat()
    path = rt.append_rule(root, question, answer, explanation, today)
    res = rt.commit_rule(root, path, today)
    if not res.sha:
        # The group stays waiting: a refused commit (a leak gate, a detached HEAD) is not an accept.
        logger.warning("taught rule written but not committed in %s: %s", group.project, res.reason)
        raise TaughtNotCommitted(f"written to {path} but not committed: {res.reason}")
    record_decision("accept", group, note=f"taught in {group.project} ({res.sha})")
    return path


class TaughtNotCommitted(ValueError):
    """The taught rule is in the project's working tree but its commit was refused."""


def waiting_count() -> int:
    return len(groups())
