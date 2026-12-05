"""The two recall hooks (recall-delivery): pure decision functions plus their event wrappers.

- `correction_event(event)` → the UserPromptSubmit output for an owner correction: one line of
  context pointing at the capability map, and a queued candidate. It never blocks a prompt.
- `handback_event(event)` → the Stop output for a covered handback: block once, quoting the
  map entry. It is bounded so that it cannot loop and cannot nag (design D8).

Both fail open. A broken recall hook must never cost the owner a prompt or a stop.
"""
from __future__ import annotations

import json
import logging
import os
import re
import time
from pathlib import Path
from typing import List, Optional

from . import capabilities as cm
from . import candidates as cd

logger = logging.getLogger(__name__)

#: Prompts that are harness or relay traffic, not the owner typing a correction.
NOT_OWNER_PREFIXES = ("<", "[fleet]", "[set-agent-comm]", "[system notification", "this session is being continued")

CORRECTION_CONTEXT = (
    "The owner's message says this step is already automated on this machine. Before asking "
    "the owner again, check the section \"This machine's own tools\" in .claude/rules/project-role.md "
    "and run `set-kb search \"<what you need>\"`. Use the tool you find, or say in one line why it "
    "cannot do this case. A recurring correction like this is queued for the owner as a rule "
    "candidate (`set-recall candidates`)."
)

# A handback: the agent's final text ASKS the owner to do a step. Folded text (no diacritics).
# Request-shaped only: a sign-in term is an entry's keyword, never a handback by itself. Measured
# 2026-12-05: with "(log|sign) in" here as well, every mention of a sign-in in a status report
# fired (the phrase matched both signals at once).
HANDBACK_PATTERNS = [
    r"\bneed input\b",
    r"\bkerlek\b",
    r"\bszolj,? ha\b",
    r"\b(ird|ird be|irda be|add meg|kuldd( el)?|masold( be)?|beirod|beirnad|toltsd ki|hagyd jova|jovahagyod|"
    r"kattints|nyomd meg|jelentkezz be|lepj be|bejelentkezel|futtasd|valaszd)\b",
    r"\bkezzel\b",
    r"\b(te kellesz|kellesz hozza|rad van szukseg|toled kell)\b",
    r"\bkerem a\b",
    r"\b(please|could you|can you|would you)\b",
    r"\b(enter|type|paste|send me|give me)\b",
    r"\b(by hand|manually)\b",
    r"\byou (need|have) to\b",
]


def _switch(key: str, default: bool = True) -> bool:
    try:
        from .. import local_config

        v = local_config.get(key, default=default)
    except Exception:  # noqa: BLE001 — a config error reads as the default, logged
        logger.warning("recall: %s unreadable, using default %s", key, default)
        return default
    if isinstance(v, str):
        return v.strip().lower() not in ("0", "false", "off", "no")
    return bool(v)


def is_owner_prompt(prompt: str) -> bool:
    p = (prompt or "").lstrip().lower()
    return bool(p) and not p.startswith(NOT_OWNER_PREFIXES)


def correction_event(event: dict) -> Optional[dict]:
    """UserPromptSubmit: the hook output for a recognised correction, else None."""
    if not _switch("recall.correction_hook"):
        return None
    prompt = str(event.get("prompt") or "")
    if not is_owner_prompt(prompt):
        return None
    pattern = cd.is_correction(prompt)
    if not pattern:
        return None
    try:
        cd.record_correction(prompt, cwd=str(event.get("cwd") or os.getcwd()),
                             session=str(event.get("session_id") or ""),
                             transcript_path=str(event.get("transcript_path") or ""), pattern=pattern)
    except OSError as e:
        logger.warning("recall candidate not queued (%s)", type(e).__name__)
    return {"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": CORRECTION_CONTEXT}}


def is_handback(text: str) -> bool:
    t = cm.fold(text)
    return any(re.search(p, t) for p in HANDBACK_PATTERNS)


def covering(text: str, caps: List[cm.Capability], project: str) -> List[cm.Capability]:
    """Entries whose keywords appear in `text` (folded, word-bounded), for this project."""
    t = cm.fold(text)
    out = []
    for c in caps:
        if not c.applies_to(project):
            continue
        for k in c.keywords:
            fk = cm.fold(k)
            if fk and re.search(r"(?<![a-z0-9])" + re.escape(fk), t):
                out.append(c)
                break
    return out


#: The handback phrase and the entry's keyword must sit this close (folded characters). Measured
#: 2026-12-05 on 21 days: with the two signals anywhere in the text, about 35–40% of the
#: would-fires were real handbacks (a sample of 24); a status report that mentions a test machine
#: and asks an unrelated question fired too.
PROXIMITY = 160


#: Only the end of the final text is read: that is where a turn hands something over ("NEED
#: INPUT: …"). Reading the whole text fired on status reports that merely mention a sign-in.
TAIL = 700


def tool_name(c: cm.Capability) -> str:
    """The first word of `use` (folded): when the agent already names it, it knows the tool."""
    for w in re.findall(r"[a-z0-9][a-z0-9_.-]{2,}", cm.fold(c.use)):
        if w not in _ARTICLES:
            return w
    return ""


_ARTICLES = {"the", "this", "that", "its", "our", "egy", "machine", "machines"}


def would_fire(text: str, caps: List[cm.Capability], project: str) -> List[cm.Capability]:
    """The guard's matcher alone, for the audit replay: both signals, close together, at the end
    of the text, and the tool not already named. No session cap."""
    if not text:
        return []
    t = cm.fold(text)[-TAIL:]
    spots = [m.span() for p in HANDBACK_PATTERNS for m in re.finditer(p, t)]
    if not spots:
        return []

    def near(m) -> bool:
        a, b = m.span()
        return any(not (a < e and s < b) and min(abs(a - e), abs(s - b)) <= PROXIMITY for s, e in spots)

    out = []
    for c in caps:
        if not c.applies_to(project):
            continue
        name = tool_name(c)
        if name and re.search(r"(?<![a-z0-9])" + re.escape(name), t):
            continue
        for k in c.keywords:
            fk = cm.fold(k)
            if not fk:
                continue
            if any(near(m) for m in re.finditer(r"(?<![a-z0-9])" + re.escape(fk), t)):
                out.append(c)
                break
    return out


def _state_path() -> Path:
    base = os.environ.get("XDG_RUNTIME_DIR") or str(cd.data_dir())
    return Path(base) / "set-core-recall-handback.json"


def _fired(session: str) -> dict:
    try:
        data = json.loads(_state_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    cutoff = time.time() - 7 * 86400
    return {k: v for k, v in data.items() if isinstance(v, dict) and v.get("ts", 0) > cutoff}


def _mark(session: str, keys: List[str]) -> None:
    data = _fired(session)
    entry = data.get(session) or {"keys": [], "ts": 0}
    entry["keys"] = sorted(set(entry.get("keys") or []) | set(keys))
    entry["ts"] = time.time()
    data[session] = entry
    path = _state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    tmp.replace(path)


def handback_event(event: dict, caps: Optional[List[cm.Capability]] = None) -> Optional[dict]:
    """Stop: a block decision for a covered handback, else None (allow the stop)."""
    if event.get("stop_hook_active"):
        return None
    if not _switch("recall.handback_guard"):
        return None
    caps = cm.load_or_warn() if caps is None else caps
    if not caps:
        return None
    text = str(event.get("last_assistant_message") or "") or cd.last_assistant_text(
        str(event.get("transcript_path") or ""))
    project = cd.project_for(str(event.get("cwd") or os.getcwd()))
    hits = would_fire(text, caps, project)
    if not hits:
        return None
    session = str(event.get("session_id") or "")
    done = set((_fired(session).get(session) or {}).get("keys") or [])
    fresh = [c for c in hits if cm.fold(c.need) not in done]
    if not fresh:
        return None
    _mark(session, [cm.fold(c.need) for c in fresh])
    logger.info("handback guard fired: %d entr(y/ies), project %s, session %s", len(fresh), project, session[:8])
    lines = ["Before handing this step to the owner: this machine already automates it (capability map, "
             ".claude/rules/project-role.md):"]
    for c in fresh:
        lines.append(f"- {c.need} → {c.use}" + (f" — {c.how}" if c.how else ""))
    lines.append("Use that tool now. If it cannot do this case, say why in one line, then hand the step "
                 "over. This reminder fires once per tool per session.")
    return {"decision": "block", "reason": "\n".join(lines)}
