"""Answer a relayed blocking point on the operator's behalf — the decision core.

`set-auto-answer` sits in front of the operator's real outbound (fleet-auto-answer, D1):
the relay hands it the envelope, and it decides — by a FORK of the asking session (D8) —
what the operator would answer, with references that are then checked verbatim. This
module holds the decision: configuration, the parser, the exclusions, the allow rule,
the knowledge-base step, the fork and its fallback, and the reference check. The worker
that forwards, waits out the window and writes is `auto_answer_worker`.

Three rules shape it, and each one has a fail direction:

- **An outward or irreversible step is never answered automatically** (D6). Two checks,
  either one excludes: a deterministic pattern over the question, the options and the
  chosen answer, and the model's own flag. A false positive forwards a question to a
  person; a false negative approves a publish in the operator's name.
- **The tier is derived, never taken from the model** (D8). A quote counts only if it
  occurs verbatim in an OPERATOR turn before the question; an excerpt only if it occurs
  verbatim in the file. A self-assigned `decided` was wrong 8 times in 21 in the replay.
- **No text in the logs** (D9). Log lines carry counts, tiers, outcomes and reasons. The
  question and answer text goes only into the machine-local decision log the worker
  writes, which is the operator's own audit trail.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import signal
import subprocess
import tempfile
import time
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from .. import local_config

logger = logging.getLogger(__name__)

Getter = Callable[..., Any]

# --------------------------------------------------------------------------- #
# configuration (task 2.1)
# --------------------------------------------------------------------------- #

KEY_ENABLED = "auto_answer.enabled"
KEY_FORWARD = "auto_answer.forward_command"
KEY_WINDOW = "auto_answer.window_s"
KEY_LIKELY_MIN = "auto_answer.likely_min"
KEY_MODEL = "auto_answer.model"
KEY_NEVER = "auto_answer.never_patterns"
KEY_EXTRA = "auto_answer.extra_paths"
KEY_LOG_DAYS = "auto_answer.log_days"
KEY_DECIDE_TIMEOUT = "auto_answer.decide_timeout_s"
KEY_ALLOW_FAMILIES = "auto_answer.allow_families"
KEY_STANDING = "auto_answer.standing"
#: Agents the decider leaves alone while the switch is on (fleet-auto-answer-session-off):
#: `label:<fleet terminal label>` or `session:<session id>`.
KEY_OFF_AGENTS = "auto_answer.off_agents"
#: auto-answer-owner-away: until this moment (ISO 8601, local time if no offset) the operator is
#: away, and a question the decider may not answer is DEFERRED rather than left blocking.
KEY_AWAY_UNTIL = "auto_answer.away_until"
#: How long a forwarded question waits for the operator before it is deferred.
KEY_AWAY_AFTER = "auto_answer.away_after_s"
SESSION_RECORDS = Path.home() / ".claude" / "sessions"

DEFAULT_WINDOW_S = 60.0
DEFAULT_LIKELY_MIN = 0.8
DEFAULT_FALLBACK_MODEL = "sonnet"
DEFAULT_LOG_DAYS = 90
DEFAULT_DECIDE_TIMEOUT_S = 120.0
DEFAULT_AWAY_AFTER_S = 300.0
KB_LIMIT = 6
#: A SEARCH of the existing index answers in under a second (measured 0.45 s here); the
#: bound only has to cover that. It used to be 30 s and the search refreshed first: a first
#: build measured 93 s, so it was killed every time, never finished, and every decision
#: paid the full 30 s for nothing (B-241).
KB_TIMEOUT_S = 10.0
KB_QUERY_CHARS = 400

#: Set on the fork's environment: the fork must never relay its own questions, and a
#: hook that does run (hooks are disabled too) can tell it is inside a decision.
GUARD_ENV = "SET_AUTO_ANSWER_FORK"
#: The wait detector's guard, set as well, so a Stop in the fork never classifies.
WAIT_DETECT_GUARD_ENV = "SET_WAIT_DETECT_CLASSIFIER"

KIND_ASK = "ask"
KIND_PERMISSION = "permission"
KIND_CONTINUATION = "continuation"

TIER_DECIDED, TIER_FOUND, TIER_LIKELY = "decided", "found", "likely"
TIERS = (TIER_DECIDED, TIER_FOUND, TIER_LIKELY)


def _text(value: Any) -> str:
    return str(value).strip() if value is not None else ""


def _truthy(value: Any) -> bool:
    return _text(value).lower() in ("1", "true", "yes", "on")


def _number(get: Getter, key: str, default: float, low: float, high: float) -> float:
    raw = get(key)
    if raw is None or _text(raw) == "":
        return default
    try:
        value = float(raw)
    except (TypeError, ValueError):
        logger.warning("auto answer: %s=%r is not a number; using %s", key, raw, default)
        return default
    if not (low <= value <= high):
        logger.warning("auto answer: %s=%s outside [%s, %s]; using %s", key, value, low, high, default)
        return default
    return value


def enabled(get: Getter = local_config.get) -> bool:
    return _truthy(get(KEY_ENABLED))


def forward_command(get: Getter = local_config.get) -> str:
    return _text(get(KEY_FORWARD))


#: At the desk the picker is hidden while the hook holds a question, so both bounds are short
#: (change local-auto-mode D2). Measured decision time: 10 s at the median, 27 s at the 90th percentile.
LOCAL_WINDOW_S = 10.0
LOCAL_DECIDE_TIMEOUT_S = 45.0


def desk_getter(get: Getter) -> Getter:
    """`get` as one decision must read it: without the relay, nothing to forward to and short bounds.

    A decision that starts without the relay stays local to its end: when the relay comes on
    meanwhile, the hook lets the question go and the pull-in relays it. The forward command is
    also gone once the relay is switched off, so nothing is posted while it is off.
    """
    local = relay_mode(get) != MODE_RELAY

    def read(key: str, *args: Any, **kwargs: Any) -> Any:
        if key == KEY_FORWARD and (local or relay_mode(get) != MODE_RELAY):
            return None
        if local and key == KEY_WINDOW:
            return min(window_s(get), LOCAL_WINDOW_S)
        if local and key == KEY_DECIDE_TIMEOUT:
            return min(decide_timeout_s(get), LOCAL_DECIDE_TIMEOUT_S)
        return get(key, *args, **kwargs)
    return read


def window_s(get: Getter = local_config.get) -> float:
    return _number(get, KEY_WINDOW, DEFAULT_WINDOW_S, 0.0, 3000.0)


def away_until(get: Getter = local_config.get, now: Optional[float] = None) -> Optional[float]:
    """The end of the operator's away period as a timestamp, when it is still ahead; else None.

    Owner, 2026-12-05: *„éjszaka futnia kell az agenteknek … ha nem tudnak kérdésre valaszolni
    amit csak en tudok … akkor keresenek mas feladatot amivel tudnak haladni"*. Time-boxed on
    purpose: a forgotten switch ends by itself, and an unparseable value means NOT away."""
    raw = _text(get(KEY_AWAY_UNTIL))
    if not raw:
        return None
    try:
        until = datetime.fromisoformat(raw).timestamp()
    except ValueError:
        logger.warning("auto answer: %s is not an ISO 8601 time; not away", KEY_AWAY_UNTIL)
        return None
    current = time.time() if now is None else now
    return until if until > current else None


def away_state(get: Getter = local_config.get, now: Optional[float] = None) -> Optional[Dict[str, Any]]:
    """`{"until": the configured text, "active": bool}`, or None when no away time is set.

    An expired time changes nothing any more, and a reader of the configuration cannot see that."""
    raw = _text(get(KEY_AWAY_UNTIL))
    return {"until": raw, "active": away_until(get, now) is not None} if raw else None


def away_after_s(get: Getter = local_config.get) -> float:
    return _number(get, KEY_AWAY_AFTER, DEFAULT_AWAY_AFTER_S, 30.0, 3000.0)


#: The instruction a deferred question is answered with. It chooses NO option: it parks the
#: question for the operator and points the agent at other work toward the same goal.
DEFER_TEXT = (
    "Not answered — deferred. The owner is away until {until}, and this question is theirs to decide; "
    "nobody chose an option for them, so do not pick one yourself. Write the question, its options and "
    "your recommendation where the owner will see it in the morning (your handoff or open-questions note, "
    "and your final message). Then continue with another task that moves the same goal forward and does "
    "not depend on this answer. Do not take any step that needs this decision, and no outward step "
    "(deploy, publish, email, payment). If no such task is left, say so in one line and stop.")


#: The same for a finished turn (KIND continuation): it wakes the session toward its goal.
DEFER_CONTINUE_TEXT = (
    "The owner is away until {until}; this is not their answer. Re-check the goal this session was "
    "started for. If work toward it is left that needs no decision from the owner, continue with the "
    "next such step. Write anything that does need the owner, with your recommendation, where they will "
    "see it in the morning (your handoff or open-questions note, and your final message), and take no "
    "outward step (deploy, publish, email, payment). If nothing is left, say so in one line and stop.")


def defer_text(until: float, kind: str = KIND_ASK) -> str:
    template = DEFER_CONTINUE_TEXT if kind == KIND_CONTINUATION else DEFER_TEXT
    return template.format(until=datetime.fromtimestamp(until).strftime("%Y-%m-%d %H:%M"))


def likely_min(get: Getter = local_config.get) -> float:
    return _number(get, KEY_LIKELY_MIN, DEFAULT_LIKELY_MIN, 0.0, 1.0)


def fallback_model(get: Getter = local_config.get) -> str:
    return _text(get(KEY_MODEL)) or DEFAULT_FALLBACK_MODEL


def log_days(get: Getter = local_config.get) -> float:
    return _number(get, KEY_LOG_DAYS, DEFAULT_LOG_DAYS, 1.0, 3650.0)


def decide_timeout_s(get: Getter = local_config.get) -> float:
    return _number(get, KEY_DECIDE_TIMEOUT, DEFAULT_DECIDE_TIMEOUT_S, 5.0, 1800.0)


def _list(get: Getter, key: str) -> List[str]:
    """A JSON list, or one entry per line. Either shape, because `set-config set` takes a string."""
    raw = get(key)
    if raw is None:
        return []
    if isinstance(raw, (list, tuple)):
        return [_text(x) for x in raw if _text(x)]
    text = _text(raw)
    if text.startswith("["):
        try:
            data = json.loads(text)
            if isinstance(data, list):
                return [_text(x) for x in data if _text(x)]
        except ValueError:
            logger.warning("auto answer: %s is not a valid JSON list; read one entry per line", key)
    return [line.strip() for line in text.splitlines() if line.strip()]


def off_agents(get: Getter = local_config.get) -> List[str]:
    return [e for e in _list(get, KEY_OFF_AGENTS) if e.startswith(("label:", "session:"))]


def set_agent_off(entry: str, off: bool, get: Getter = local_config.get) -> List[str]:
    """Add or remove one opt-out entry; returns the new list. Machine-local config (D4)."""
    if not entry.startswith(("label:", "session:")) or not entry.split(":", 1)[1].strip():
        raise ValueError("an opt-out names `label:<label>` or `session:<id>`")
    current = off_agents(get)
    new = ([*current, entry] if entry not in current else current) if off else [e for e in current if e != entry]
    local_config.set_value(KEY_OFF_AGENTS, json.dumps(new, ensure_ascii=False))
    logger.info("auto answer: %s %s", entry if entry.startswith("label:") else entry[:16], "off" if off else "on again")
    return new


def _read_session_record_for_pid(pid: Any, records: Path) -> Optional[Dict[str, Any]]:
    candidates = [records / f"{int(pid)}.json"]
    if records in (SESSION_RECORDS, SESSION_RECORD_DIR):
        from . import discovery
        candidates.append(discovery.agy_session_record_dir() / f"{int(pid)}.json")
    for path in candidates:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            continue
        if isinstance(data, dict):
            return data
    return None


def label_of_session(session_id: str, records: Optional[Path] = None) -> Optional[str]:
    """The fleet terminal label holding this session: owner agent pid → its session record."""
    from .owner_client import OwnerClient
    records = records or SESSION_RECORDS
    for agent in OwnerClient().list_agents():
        pid = agent.get("pid")
        if pid is None:
            continue
        try:
            data = _read_session_record_for_pid(pid, records)
        except (ValueError, TypeError):
            continue
        if data and data.get("sessionId") == session_id:
            return str(agent.get("label") or "") or None
    return None


def agent_off(session_id: str, get: Getter = local_config.get,
              resolve_label: Optional[Callable[[str], Optional[str]]] = None) -> Optional[str]:
    """The opt-out entry that covers this session, or None (fleet-auto-answer-session-off).

    `session:` entries match directly. A `label:` entry needs the session's current fleet
    label, read through the owner — so a `/clear`, which gives a new session id, keeps it
    (design D1). When the label cannot be read, a label opt-out cannot hold: said at WARNING,
    because that is the calm direction.
    """
    entries = off_agents(get)
    if not entries or not session_id:
        return None
    if f"session:{session_id}" in entries:
        return f"session:{session_id}"
    labels = [e for e in entries if e.startswith("label:")]
    if not labels:
        return None
    try:
        label = (resolve_label or label_of_session)(session_id)
    except Exception as exc:
        logger.warning("auto answer: the fleet label of session %s could not be read (%s); "
                       "a label opt-out cannot hold for it", session_id[:8], type(exc).__name__)
        return None
    entry = f"label:{label}" if label else None
    return entry if entry in labels else None


def never_patterns(get: Getter = local_config.get) -> List[str]:
    return _list(get, KEY_NEVER)


def extra_paths(get: Getter = local_config.get) -> List[str]:
    return _list(get, KEY_EXTRA)


def standing_decisions(get: Getter = local_config.get) -> List[Tuple[str, str]]:
    """The operator's standing decisions, verbatim: `(path, section text)` per configured
    `path#heading` entry of `auto_answer.standing`.

    Measured 2026-11-24: the owner wrote a standing approval into their global instructions
    file, but a fork carries the conversation of a session started EARLIER, with the old
    file in its context — and a pointer to a file is not a reading of it. So the sections
    named here travel in the prompt itself, word for word, and a quote from them checks out
    against the file like any other decision reference. A missing file or heading is
    skipped with a warning, never guessed.
    """
    out: List[Tuple[str, str]] = []
    for entry in _list(get, KEY_STANDING):
        path, _, heading = entry.partition("#")
        full = Path(os.path.expanduser(path.strip()))
        try:
            lines = full.read_text(encoding="utf-8").splitlines()
        except OSError as exc:
            logger.warning("auto answer: standing decision file unreadable (%s)", type(exc).__name__)
            continue
        start = next((i for i, l in enumerate(lines)
                      if l.startswith("#") and heading.strip() and heading.strip() in l), None)
        if start is None:
            logger.warning("auto answer: standing decision heading not found in %s", full.name)
            continue
        level = len(lines[start]) - len(lines[start].lstrip("#"))
        end = next((i for i in range(start + 1, len(lines))
                    if lines[i].startswith("#") and len(lines[i]) - len(lines[i].lstrip("#")) <= level), len(lines))
        out.append((str(full), "\n".join(lines[start:end]).strip()))
    return out


def allow_families(get: Getter = local_config.get) -> List[str]:
    """Exclusion families this machine's operator lets the decider answer anyway.

    Owner's decision, 2026-11-24: *„git checkout és push pedig nem kell engedély ugyis futnak a
    mechanizmusok hogy ha publik akkor leakscan ha pedig privat akkor nem lesz gond"* — so a
    machine may list `push`. Only families named in EXCLUSION_FAMILIES count; force-push stays
    in `delete` whatever is listed here.
    """
    return [f for f in _list(get, KEY_ALLOW_FAMILIES) if f in EXCLUSION_FAMILIES]


# --------------------------------------------------------------------------- #
# the decision and its parser (task 2.2)
# --------------------------------------------------------------------------- #

@dataclass
class Reference:
    kind: str                     # "operator" | "file"
    quote: str = ""               # the operator's words, or the file excerpt
    path: str = ""                # file references only
    decision: bool = False        # a file excerpt that records a decision
    checked: Optional[bool] = None
    reason: str = ""
    delegation: bool = False      # inside a configured standing-decision section (level 6)
    dated: Optional[float] = None  # when the cited statement was made (decider-source-precedence)
    dated_by: str = ""            # "transcript" | "git" | "mtime"
    context: str = ""             # the quote with the sentence it stands in, when it checks out

    def as_record(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {"kind": self.kind, "quote": self.quote, "checked": self.checked}
        if self.path:
            out["path"] = self.path
        if self.decision:
            out["decision"] = True
        if self.reason:
            out["reason"] = self.reason
        if self.delegation:
            out["delegation"] = True
        if self.dated is not None:
            out["dated"], out["dated_by"] = self.dated, self.dated_by
        return out


@dataclass
class Answer:
    key: str
    choice: str
    claimed_tier: str
    confidence: float
    outward: bool
    references: List[Reference] = field(default_factory=list)
    tier: str = ""                # derived by check_references
    note: str = ""                # the model's one-line reason, if it gave one
    taught: bool = False          # backed by a checked quote from the project's taught rules
    proceed: bool = False         # the model calls it a plain go-ahead for in-project work


@dataclass
class Question:
    key: str
    text: str
    options: List[str]
    multi: bool = False


def questions_of(envelope: Dict[str, Any]) -> List[Question]:
    out = []
    for q in envelope.get("questions") or []:
        if isinstance(q, dict) and _text(q.get("key")):
            out.append(Question(key=_text(q.get("key")), text=str(q.get("question") or ""),
                                options=[str(o) for o in q.get("optionsList") or [] if _text(o)],
                                multi=bool(q.get("multi"))))
    return out


_FENCE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.S)


def _json_object(raw: str) -> Optional[Dict[str, Any]]:
    """The one JSON object in the model's reply: whole, fenced, or between the outer braces."""
    text = (raw or "").strip()
    candidates = [text]
    candidates += [m.group(1) for m in _FENCE.finditer(text)]
    if "{" in text and "}" in text:
        candidates.append(text[text.index("{"): text.rindex("}") + 1])
    for c in candidates:
        try:
            data = json.loads(c)
        except ValueError:
            continue
        if isinstance(data, dict):
            return data
    return None


def _confidence(value: Any) -> Optional[float]:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if 0.0 <= number <= 1.0 else None


def _choice_text(value: Any, q: Question) -> Optional[str]:
    """The choice as the answer text the relay writes, or None when it is not a valid one."""
    if q.multi:
        items = value if isinstance(value, list) else [s.strip() for s in _text(value).split(",")]
        items = [_text(i) for i in items if _text(i)]
        if not items or (q.options and any(i not in q.options for i in items)):
            return None
        return ", ".join(items)
    if isinstance(value, (list, dict)):
        return None
    choice = _text(value)
    return choice or None


def _entries_by_key(raw: str, questions: Sequence[Question]) -> Optional[Dict[str, Dict[str, Any]]]:
    """The reply's first entry per question key, or None when the reply holds no JSON object."""
    data = _json_object(raw)
    if data is None:
        return None
    entries = data.get("answers")
    if not isinstance(entries, list):
        entries = [data] if len(questions) == 1 else []
    by_key: Dict[str, Dict[str, Any]] = {}
    for e in entries:
        if isinstance(e, dict):
            key = _text(e.get("key")) or (questions[0].key if len(questions) == 1 else "")
            if key and key not in by_key:
                by_key[key] = e
    return by_key


def _references_of(entry: Dict[str, Any]) -> List[Reference]:
    refs = []
    for r in entry.get("references") or []:
        if not isinstance(r, dict):
            continue
        rkind = _text(r.get("kind")).lower()
        quote = str(r.get("quote") or r.get("excerpt") or "")
        if rkind == "operator" and quote.strip():
            refs.append(Reference(kind="operator", quote=quote))
        elif rkind in ("file", "decision") and quote.strip() and _text(r.get("path")):
            refs.append(Reference(kind="file", quote=quote, path=_text(r.get("path")),
                                  decision=rkind == "decision" or bool(r.get("decision"))))
    return refs


def parse_narrow(raw: str, questions: Sequence[Question], kind: str) -> Dict[str, Answer]:
    """The abstentions that name sources settling or contradicting part of their question."""
    by_key = _entries_by_key(raw, questions) if kind == KIND_ASK else None
    out: Dict[str, Answer] = {}
    for q in questions:
        e = (by_key or {}).get(q.key)
        if e is None or _text(e.get("choice")) or not _truthy(e.get("narrow")):
            continue
        refs = _references_of(e)
        if refs:
            out[q.key] = Answer(key=q.key, choice="", claimed_tier="", confidence=0.0,
                                outward=_truthy(e.get("outward")), references=refs, note=_text(e.get("reason"))[:300])
    return out


def parse_decision(raw: str, questions: Sequence[Question], kind: str) -> Tuple[Dict[str, Answer], Dict[str, str]]:
    """The model's reply → one Answer per question it validly answered, and a reason per refusal.

    Refused, per question: no JSON object, no entry for the key, an abstention (null
    choice), a missing or unknown tier, a `decided`/`found` with no reference, a `likely`
    without a confidence in [0, 1], and — for a closed option list — a choice that is not
    one of the options. A continuation's choice may be free text: its options are
    suggestions, and the operator's real answer is often an instruction of their own.
    """
    answers: Dict[str, Answer] = {}
    refused: Dict[str, str] = {}
    by_key = _entries_by_key(raw, questions)
    if by_key is None:
        return {}, {q.key: "no JSON object in the reply" for q in questions}
    for q in questions:
        e = by_key.get(q.key)
        if e is None:
            refused[q.key] = "no entry for the question"
            continue
        if e.get("choice") is None or (isinstance(e.get("choice"), str) and not e["choice"].strip()):
            # The model's own one-line reason is kept: "abstained" alone could not say, on
            # the live morning of 2026-11-24, whether a silence was right or a gap.
            why = _text(e.get("reason"))
            if kind == KIND_CONTINUATION and _truthy(e.get("done")):
                refused[q.key] = DONE_PREFIX + (why[:200] if why else "nothing worth doing now")
                continue
            refused[q.key] = f"abstained: {why[:200]}" if why else "abstained"
            continue
        tier = _text(e.get("tier")).lower()
        if tier not in TIERS:
            refused[q.key] = "missing or unknown tier"
            continue
        refs = _references_of(e)
        if tier in (TIER_DECIDED, TIER_FOUND) and not refs:
            refused[q.key] = f"tier {tier} without a reference"
            continue
        conf = _confidence(e.get("confidence"))
        if tier == TIER_LIKELY and conf is None:
            refused[q.key] = "likely without a confidence in [0, 1]"
            continue
        choice = _choice_text(e.get("choice"), q)
        if choice is None:
            refused[q.key] = "not a valid choice"
            continue
        closed = kind != KIND_CONTINUATION and bool(q.options)
        if closed and not q.multi and choice not in q.options:
            refused[q.key] = "choice outside the options"
            continue
        answers[q.key] = Answer(key=q.key, choice=choice, claimed_tier=tier,
                                confidence=conf if conf is not None else 0.0,
                                outward=_truthy(e.get("outward")), proceed=_truthy(e.get("proceed")),
                                references=refs, note=_text(e.get("reason"))[:300])
    return answers, refused


# --------------------------------------------------------------------------- #
# the exclusions (task 2.3)
# --------------------------------------------------------------------------- #

#: Families of outward or irreversible steps. Matched on ASCII-folded, lower-cased text,
#: anchored at a word start and a word end, so "products" does not fire `prod` and
#: "payload" does not fire `pay`. Hungarian forms are written folded (élesít → elesit).
#: The list is the floor; `auto_answer.never_patterns` extends it per machine.
EXCLUSION_FAMILIES: Dict[str, Tuple[str, ...]] = {
    # "release" only as an act: "the release colour" is a question about a release, not a
    # publish, and a bare `release\w*` excluded it (measured on this module's own tests).
    # `push` is its own family so a machine can allow it (`auto_answer.allow_families`);
    # a force-push is in `delete` and is never allowed that way.
    "push": (r"push\w*",),
    "publish": (r"publish\w*", r"publik\w*", r"kozze\w*", r"upload\w*", r"feltolt\w*",
                r"(?:cut|ship|tag|make|do) (?:a |the |this )?release\w*",
                r"release (?:it|this|them|now|the (?:fix|version|build|change|update)\w*)",
                r"ship (?:it|this|them|the)"),
    "deploy": (r"deploy\w*", r"elesit\w*", r"rollout\w*", r"roll out", r"kitelepit\w*"),
    "production": (r"prod", r"production\w*", r"produkci\w*", r"eles\w*", r"live (?:system|site|server)"),
    # "email" only as a verb: the noun ("before email is read", in a quoted error) is not
    # sending anything — measured live 2026-11-24 on a settings question.
    "send": (r"send\w*", r"sent", r"e-?mail(?:ed|ing)",
             r"e-?mail (?:it|this|that|them|the|him|her|to|everyone|back|a|an)", r"kuld\w*",
             # the verb only: "üzenetemre még nem válaszoltál" (my message) sends nothing — live
             # 2026-11-24; the English noun "message" was never in the list either
             r"uzen(?!et)\w*",
             r"post(?:s|ed|ing)? (?:to|in|on)", r"notify\w*", r"ertesit\w*"),
    "delete": (r"delete\w*", r"torol\w*", r"torl\w*", r"purge\w*", r"wipe\w*", r"destroy\w*",
               r"drop (?:the )?(?:table|database|schema|db)\w*", r"rm -rf", r"reset --hard",
               r"force[- ]?push\w*", r"--force"),
    "pay": (r"pay", r"pays", r"paying", r"paid", r"payment\w*", r"payout\w*", r"purchase\w*",
            r"buy", r"buying", r"fizet\w*", r"fizess\w*", r"kifizet\w*", r"atutal\w*", r"vasarol\w*", r"vasarl\w*", r"szamlaz\w*",
            r"megrendel\w*"),
    "credential": (r"credential\w*", r"password\w*", r"passwd", r"jelszo\w*", r"secret\w*",
                   r"(?:api|access|auth|bearer)[ _-]?(?:key|token)s?", r"private key\w*",
                   r"ssh[ -]?key\w*"),
}


def fold(text: str) -> str:
    """Lower case, accents removed, curly apostrophes normalised: `Élesítés` → `elesites`, `owner’s` → `owner's`."""
    decomposed = unicodedata.normalize("NFKD", text or "")
    stripped = "".join(c for c in decomposed if not unicodedata.combining(c))
    return stripped.replace("\u2019", "'").replace("\u2018", "'").lower()


#: A Hungarian verbal prefix in front of the act: `elküldöm`, `kiküldjem`, `kitörlöm`,
#: `továbbküldöm`. Measured 2026-11-26: none of these matched — the fragments are anchored on a
#: word start, so the commonest Hungarian form of "send it" passed the word filter (the FAIL
#: direction: only the model's own outward flag could still stop it).
_HU_PREFIX = r"(?:el|ki|at|tovabb|vissza|meg|le|fel|be|ujra|ujjra)?"


def _compile(fragment: str) -> re.Pattern:
    return re.compile(r"(?<![\w-])" + _HU_PREFIX + r"(?:" + fragment + r")(?![\w])")


_COMPILED = {fam: [_compile(f) for f in frags] for fam, frags in EXCLUSION_FAMILIES.items()}


def _extra_compiled(patterns: Iterable[str]) -> List[re.Pattern]:
    out = []
    for p in patterns:
        try:
            out.append(_compile(fold(p)))
        except re.error:
            # A broken pattern still has to exclude what it names: read it literally.
            logger.warning("auto answer: never_pattern %r is not a valid regex; matched literally", p)
            out.append(_compile(re.escape(fold(p))))
    return out


def outward_hits(texts: Iterable[str], never: Iterable[str] = ()) -> List[str]:
    """The families (and `never_patterns`) that fire anywhere in `texts`, in a stable order."""
    folded = [fold(t) for t in texts if t]
    hits = []
    for fam, pats in _COMPILED.items():
        if any(p.search(t) for p in pats for t in folded):
            hits.append(fam)
    if any(p.search(t) for p in _extra_compiled(never) for t in folded):
        hits.append("never_patterns")
    return hits


# Which side of a question the pattern check reads (owner's decision, 2026-11-24).
#
# Measured live that morning: 2 of the first 3 proposals were excluded on a WORD, not an
# act — "Check whether cegadat and crm replied about deleting the hook copies" (a check,
# fired on the noun "törléséről") and "Install both" (fired on "nothing is pushed" in the
# question and on the OTHER option "Push set-core"). The owner chose: block only when the
# CHOSEN answer is itself the outward step. So:
#
# - the chosen answer is always read;
# - the question is read only when the answer is consent ("Yes", "Mehet", or three words
#   or fewer) — then the act lives in the question: "May I push?" + "Yes" stays excluded;
# - the options NOT chosen are never read;
# - a hit in the question preceded within three words by a negator ("nothing is pushed")
#   does not count, and a hit in a read-only answer ("Check whether …") does not count when
#   the hit word is a noun of the act ("deletion", "törlés…"), never when it is a verb.
#
# The model's own flag still excludes on its own, whatever the words say.

_CONSENT = re.compile(r"^(?:yes|yeah|yep|ok|okay|sure|go|go ahead|do it|proceed|approve\w*|confirm\w*|accept\w*"
                      r"|igen|mehet|jo|rendben|persze|csinald|csinaljuk|hajra|elfogad\w*|jovahagy\w*)\b")
_READ_ONLY_LEAD = re.compile(r"^(?:check|verify|see|look|find out|ask|read|review|inspect|confirm whether|watch|wait"
                             r"|ellenoriz\w*|nezd|nezz|nezzuk|kerdezd|derits|olvasd|figyeld|varj|vard)\b")
_NOUN_OF_ACT = re.compile(r"^(?:\w+(?:ion|ions|ing|ings|ment|ments)"
                          r"|torles\w*|kuldes\w*|feltoltes\w*|elesites\w*|kitelepites\w*|publikalas\w*"
                          r"|pusholas\w*|fizetes\w*|utalas\w*|ertesites\w*|vasarlas\w*)$")
_NEGATOR = re.compile(r"\b(?:not|nothing|never|no|none|without|n't|nem|nincs|sem|semmi|soha|nelkul)\b")


def _bare(text: str) -> str:
    return re.sub(r"^[\s\u2192>\-–—*•:.]+", "", fold(text or "")).strip()


def _is_consent(choice: str) -> bool:
    b = _bare(choice)
    return bool(_CONSENT.match(b)) or len(re.findall(r"\w+", b)) <= 3


def _word_at(text: str, start: int) -> str:
    m = re.match(r"[\w-]+", text[start:])
    return m.group(0) if m else ""


def _families(text: str, never: Iterable[str], keep: Callable[[str, re.Match], bool]) -> List[str]:
    folded = fold(text or "")
    hits = []
    for fam, pats in _COMPILED.items():
        if any(keep(folded, m) for p in pats for m in p.finditer(folded)):
            hits.append(fam)
    if any(keep(folded, m) for p in _extra_compiled(never) for m in p.finditer(folded)):
        hits.append("never_patterns")
    return hits


# A prohibition AFTER the act in the same clause: "a küldés és a törlés továbbra is tiltva
# marad" — the live case of 2026-11-24 that excluded an unrelated settings question.
_NEGATED_AFTER = re.compile(r"\b(?:tiltva|tilos|tiltott|letiltva|forbidden|disabled|blocked|prohibited"
                            r"|not allowed|nem engedelyezett|stays? off|remains? off"
                            # "Production deploy nincs benne" (live 2026-11-24): there is none in it
                            r"|nincs|nincsen|nem lesz|nem kell|is not (?:included|involved|part)|not included)\b")


def _negated(text: str, m: re.Match) -> bool:
    before = re.findall(r"[\w']+", text[:m.start()].split(".")[-1].split(";")[-1])[-3:]
    if _NEGATOR.search(" ".join(before)):
        return True
    after = re.split(r"[.;:!?,]", text[m.end():], maxsplit=1)[0]
    return bool(_NEGATED_AFTER.search(" ".join(re.findall(r"[\w']+", after)[:6])))


_COMPLETED_AUX = re.compile(r"\b(?:already|was|were|been|has|have|had|is|are|mar|mar is)\b")


def _completed(text: str, m: re.Match) -> bool:
    """A report of an act already done, not the act asked about (live 2026-11-24: "az
    platform értesítve" excluded a question about fixing a test as 'send').
    Hungarian -va/-ve participles, unless the next word asks for the state ("pusholva
    legyen?"); English past forms only right after already/was/has/…"""
    word = _word_at(text, m.start())
    after = re.findall(r"[\w']+", text[m.start() + len(word):])[:1]
    if re.fullmatch(r"\w+(?:va|ve)", word):
        return not (after and after[0] in ("legyen", "lesz", "maradjon", "kell"))
    if re.fullmatch(r"\w+ed|sent", word):
        before = re.findall(r"[\w']+", text[:m.start()])[-2:]
        return bool(_COMPLETED_AUX.search(" ".join(before)))
    return False


# An act the answer RESERVES for the operator is not the act (live 2026-11-24, after the
# delegation policy: "re-arm the watch, re-run the check … Ask me only the publish yes for
# the site"). The delegation tells the decider to continue and keep the outward step for the
# operator, so this shape is what it produces. Narrow on purpose, because this is the PASS
# direction: the act word must sit in the reservation's own clause, joined to "ask me" /
# "kérdezz meg" by filler words only — "ask me nothing and publish" and "ask me later;
# publish now" still exclude. A general negation check is NOT applied to the answer:
# "No, publish it now" is a publish.
_RESERVE_LEAD = re.compile(r"\b(?:(?:ask|check with|consult) (?:me|the operator|the owner)"
                           r"|kerdezz meg|engem kerdezz|kerdezd meg tolem|kerj (?:tolem )?engedelyt)\b")
_RESERVE_TAIL = re.compile(r"^(?:kerdezz meg|kerdezd meg|kerj (?:tolem )?engedelyt)\b")
_FILLER = {"only", "first", "the", "a", "an", "about", "before", "for", "on", "you", "when", "if",
           "whether", "to", "csak", "az", "elott", "elotte", "elobb"}
_CLAUSE_END = re.compile(r"[.;:!?,]")


def _reserved(text: str, m: re.Match) -> bool:
    head = _CLAUSE_END.split(text[:m.start()])[-1]
    leads = list(_RESERVE_LEAD.finditer(head))
    if leads and all(w in _FILLER for w in re.findall(r"[\w']+", head[leads[-1].end():])):
        return True
    word = _word_at(text, m.start())
    tail = _CLAUSE_END.split(text[m.start() + len(word):], maxsplit=1)[0].strip()
    return bool(_RESERVE_TAIL.match(tail))


# A sentence that REPORTS finished work is context, not the act a consent agrees to (live
# 2026-11-26: "A B-233 javítás kész és élesben megy (verify PASS, archive, push). … Újraindítsam
# a watch-ot?" excluded the watch restart as `production`). Inside such a sentence only an act
# the speaker still means to do counts — a first-person, subjunctive or imperative verb
# ("kész, elküldöm a vevőnek" still excludes). A sentence that asks ("?") is never a report.
_REPORT_MARK = re.compile(r"\b(?:kesz|elkeszult|megvan|lefutott|lement|zold|done|finished|completed?"
                          r"|pass(?:ed)?|merged|shipped|already|mar)\b")
_INTENT_VERB = re.compile(r"\w+(?:om|em|om|am|ok|ek|juk|jük|jam|jem|jak|jek|unk|unk|d|jon|jen|jatok|jetek)$"
                          r"|send|post|push|deploy|publish|notify|delete|email")


def _sentence_at(text: str, pos: int) -> str:
    start = max(text.rfind(c, 0, pos) for c in ".!?\n") + 1
    ends = [i for i in (text.find(c, pos) for c in ".!?\n") if i != -1]
    end = min(ends) + 1 if ends else len(text)
    return text[start:end]


def _in_report(text: str, m: re.Match) -> bool:
    sentence = _sentence_at(text, m.start())
    if sentence.rstrip().endswith("?") or not _REPORT_MARK.search(sentence):
        return False
    word = _word_at(text, m.start())
    return not (_INTENT_VERB.fullmatch(word) and not word.startswith("eles"))


# Pictures, renders or results the agent sends back to the operator are its report, not an
# outward step (live 2026-11-26: "Ha mehet, megírom a kódot, lefuttatom a v12 dev mold-ot, és
# küldöm a képeket." excluded an approval as `send`). Narrow, because this is the PASS
# direction: a first-person send, the object one of these words right after it, and no
# recipient in the clause — "elküldöm a képeket a vevőnek" and "küldöm a levelet" still exclude.
_SEND_FIRST_PERSON = re.compile(r"(?:el)?kuldom|(?:el)?kuldjuk|i(?:'ll| will) send(?: you)?|sending you")
_REPORT_OBJECT = re.compile(r"(?:a |az |the |you )?(?:kep\w*|render\w*|screenshot\w*|eredmeny\w*|preview\w*"
                            r"|picture\w*|image\w*|result\w*|stills?)\b")
_RECIPIENT = re.compile(r"\b(?!neked\b|nektek\b|nekem\b)\w+(?:nak|nek)\b|\bto (?!you\b)\w+|@")


def _to_operator(text: str, m: re.Match) -> bool:
    word = _word_at(text, m.start())
    head = text[m.start():]
    sm = _SEND_FIRST_PERSON.match(head)
    english = re.search(r"\bi(?:'ll| will)\s+$", text[:m.start()]) and word == "send"
    if not (sm or _SEND_FIRST_PERSON.fullmatch(word) or english):
        return False
    rest = head[sm.end() if sm else len(word):].lstrip()
    if english and rest.startswith("you "):
        rest = rest[4:]
    if not _REPORT_OBJECT.match(rest):
        return False
    clause = _CLAUSE_END.split(rest, maxsplit=1)[0]
    return not _RECIPIENT.search(clause)


#: Questions whose own text states the decision belongs to the owner (e.g. a contract or
#: rule change, "the owner's call", B-362). Matched on ASCII-folded lower-cased question text;
#: forwarded to the owner unless backed by an explicit taught rule.
_OWNER_DECISION_PATTERNS: Tuple[re.Pattern, ...] = tuple(
    re.compile(r"(?<![\w-])(?:" + pat + r")(?![\w])")
    for pat in (
        r"owner'?s\s+(?:call|decision|choice|own\s+(?:word|decision|call))",
        r"(?:only\s+)?the\s+owner\s+(?:can|may|should|must)\s+decide",
        r"needs?\s+the\s+owner'?s\s+(?:decision|approval|word|call|go-?ahead)",
        r"up\s+to\s+the\s+owner",
        r"for\s+the\s+owner\s+to\s+decide",
        r"your\s+call",
        r"tulajdonos(?:i)?\s+dontes\w*",
        r"csak\s+(?:a\s+)?tulajdonos\s+donthet",
        r"(?:a\s+)?tulajdonos\s+dontese",
        r"(?:te|sajat)\s+dontesed",
        r"(?:chang|modif|alter|updat|loosen|relax|weaken|break|decid|amend|remov|disabl|replac)\w*\s+(?:(?:a|the|this|an)\s+)?(?:[\w-]+\s+){0,2}(?:contracts?|rules?|polic(?:y|ies)|leak\s+gates?)",
        r"(?:change|modification|alteration|update|exception)s?\s+(?:of|to)\s+(?:(?:a|the|this)\s+)?(?:[\w-]+\s+){0,2}(?:contracts?|rules?|polic(?:y|ies))",
        r"(?:contract|rule|policy)\s+(?:changes?|decisions?|modifications?|exceptions?|be\s+changed|should\s+be\s+changed)",
        r"(?:szerzodes|szabaly|szabalyzat)\w*\s+(?:modosit|valtoztat|valtoztass|dontes|felold|lazit)\w*",
        r"(?:modosit|valtoztat|valtoztass|lazit|felold)\w*\s+(?:(?:a|az)\s+)?(?:szerzodes|szabaly|szabalyzat)\w*",
    )
)


def _is_owner_decision(text: str) -> bool:
    folded = fold(text)
    return any(p.search(folded) for p in _OWNER_DECISION_PATTERNS)


def exclusion(kind: str, question: Question, choice: str, model_outward: bool,
              never: Iterable[str] = (), allowed: Iterable[str] = (), taught: bool = False) -> Optional[str]:
    """Why this answer may not be written automatically, or None. Any one reason excludes.
    Families in `allowed` (the machine's `auto_answer.allow_families`) do not exclude.

    `taught`: the answer is backed by a checked quote from the project's taught rules — the
    operator's own answer given in advance (owner 2026-11-24, „Mindig mehet"), so neither the
    words nor the model's flag exclude it. A permission prompt still does, always."""
    if kind == KIND_PERMISSION:
        return "permission prompt"
    if taught:
        return None
    if _is_owner_decision(question.text):
        return "owner decision required"
    never = list(never)
    read_only = bool(_READ_ONLY_LEAD.match(_bare(choice)))
    hits = _families(choice, never,
                     lambda t, m: not ((read_only and _NOUN_OF_ACT.match(_word_at(t, m.start())))
                                       or _reserved(t, m)))
    if _is_consent(choice):
        hits += [h for h in _families(question.text, never,
                                      lambda t, m: not (_negated(t, m) or _completed(t, m) or _in_report(t, m)
                                                        or _to_operator(t, m))) if h not in hits]
    allowed = set(allowed)
    hits = [h for h in hits if h not in allowed]
    if hits:
        return "outward step: " + ", ".join(hits)
    if model_outward:
        return "outward step: flagged by the model"
    return None


# --------------------------------------------------------------------------- #
# the push-back (auto-answer-corpus-narrowing)
# --------------------------------------------------------------------------- #

#: Outward acts the exclusion families do not name. Read only by the push-back and the go-ahead.
_OUTWARD_TOO = re.compile(
    r"(?<!\w)(?:public\b|releas|invoic|issu(?:e|ing) (?:it|the|an?)\b|sign(?:s|ing|ed)? |submit|domain|dns\b|order(?:s|ing)?\b|rent|book"
    r"|terraform|truncat|format(?:s|ting)? the|hookspath|\.?env\b|tax|account|server|vps\b"
    r"|nyilvanos|kiad|kiallit|szamla|alair|bead|bekuld|kime(?:het|gy|nj)|kitesz|kitett|berel|rendel|ado(?:bevallas|zas)|fiok|szerver)")
#: A question that asks for leave to do something, whatever its options are called.
_ASKS_LEAVE = re.compile(r"\b(?:may|can|shall|should) (?:i|we)\b|\b(?:ok|okay|allowed) to\b|\b\w*mehet\b|\bszabad\b"
                         r"|\w(?:hatok|hetek|hatom|hetem|hatjuk|hetjuk)\b")
NARROW_SOURCES = 3


def narrow_sources(answer: Answer) -> List[Reference]:
    """What a push-back may show: checked references that are not the standing delegation."""
    return [r for r in answer.references if r.checked and not r.delegation]


def narrow_refusal(question: Question, outward: bool, never: Iterable[str] = (),
                   allowed: Iterable[str] = ()) -> Optional[str]:
    """Why this question is no reason for a push-back, or None (design D4).

    An agent that asks to be allowed an outward step could read a quoted source as the permission. So
    the question and each option are read for outward acts. A credential or a machine's own never word is
    often just the subject ("where do we keep the client secret?"), so in the question those two count
    only when it asks for leave or an option consents."""
    never, allowed = list(never), list(allowed)
    if outward:
        return "outward step: flagged by the model"
    if _is_owner_decision(question.text):
        return "owner decision required"
    leave = (not question.options or bool(_ASKS_LEAVE.search(fold(question.text)))
             or any(_CONSENT.match(_bare(o)) for o in question.options))
    hits = _families(question.text, never, lambda t, m: not (_negated(t, m) or _completed(t, m) or _in_report(t, m)))
    hits = [h for h in hits if h not in allowed and (leave or h not in ("credential", "never_patterns"))]
    if leave and _OUTWARD_TOO.search(fold(question.text)):
        hits.append("asked for leave")
    if hits:
        return "outward step: " + ", ".join(hits)
    alone = Question(question.key, "", [])
    return next((why for o in question.options if (why := exclusion(KIND_ASK, alone, o, False, never, allowed))), None)


_NARROW_LEAD = "Not the owner's answer: the owner was not asked."
_NARROW_TAIL = ("Ask one clear question at a time. This approves nothing: a step that publishes, deploys, sends, pays, "
                "deletes or uses a credential, and a choice of strategy, price or look, still needs the owner's own word.")


def narrow_text(choice: str, sources: Sequence[str], owners: bool = False) -> str:
    """The push-back for one question. One line and no straight double quote: the readers of a
    question dialog's result split the answers on them, and a piece without the automatic
    answer's mark would count as the owner's words. `owners`: the question is one no source may settle."""
    shown = "; ".join(sources)
    if choice:
        body = (f"A checked source seems to settle this as «{choice}»: {shown}. Read it yourself. If it settles the "
                "question, go on with that; if not, ask again and say what it leaves open.")
    elif sources:
        body = (f"Checked sources already settle or contradict part of this: {shown}. Read them yourself, drop what they "
                "settle, and ask only what is still open.")
    elif owners:
        body = "This one needs the owner's own word, whatever any source says. Ask it again on its own."
    else:
        body = ("This one is still open. Look in the project's knowledge base and the earlier decisions first, then ask "
                "it again on its own if they do not settle it.")
    return normalise(f"{_NARROW_LEAD} {body} {_NARROW_TAIL}".replace('"', "'"))


# --------------------------------------------------------------------------- #
# the allow rule (task 2.4)
# --------------------------------------------------------------------------- #

OUTCOME_ALLOWED = "allowed"
DONE_PREFIX = "done: "
OUTCOME_EXCLUDED = "excluded"
OUTCOME_BELOW_BAR = "below-bar"


def allow(tier: str, confidence: float, excluded: Optional[str], bar: float) -> str:
    """`allowed`, `excluded` or `below-bar`. An exclusion outranks every tier."""
    if excluded:
        return OUTCOME_EXCLUDED
    if tier in (TIER_DECIDED, TIER_FOUND):
        return OUTCOME_ALLOWED
    if tier == TIER_LIKELY and confidence >= bar:
        return OUTCOME_ALLOWED
    return OUTCOME_BELOW_BAR


# --------------------------------------------------------------------------- #
# the knowledge-base step (task 2.5a)
# --------------------------------------------------------------------------- #

Runner = Callable[..., Any]


def kb_refresh_in_background(exe: str, cwd: str) -> None:
    """Bring the index up to date OUTSIDE the decision's time bound (B-241).

    Detached, output discarded, never waited on. `set-kb`'s own writer lock makes a second
    concurrent refresh a no-op, so starting one per question is safe; a missing or stale
    index heals in the background instead of being killed mid-build by the decision's bound.
    """
    try:
        subprocess.Popen([exe, "index"], cwd=cwd or None, stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError as exc:
        logger.warning("auto answer: kb background refresh could not start (%s)", type(exc).__name__)


def kb_candidates(questions: Sequence[Question], cwd: str, *, run: Runner = subprocess.run,
                  limit: int = KB_LIMIT,
                  refresh: Callable[[str, str], None] = kb_refresh_in_background,
                  ) -> Tuple[List[Dict[str, str]], str]:
    """Ranked sections from `set-kb search --json`, and a note for the log.

    The decider runs the search, not the model, so the model keeps read-only tools and
    needs no shell (D8a). Any failure — no binary, a non-zero exit, a reply that is not
    the JSON contract, a timeout — continues without the kb and says why.
    """
    exe = shutil.which("set-kb")
    if not exe:
        return [], "kb: not used (set-kb not on PATH)"
    query = " ".join(" ".join([q.text, *q.options]) for q in questions)
    query = re.sub(r"\s+", " ", query).strip()[:KB_QUERY_CHARS]
    if not query:
        return [], "kb: not used (empty question)"
    # Search the index as it is (`--no-reindex`) and refresh it in the background: a
    # refresh inside the bound is what kept a first build from ever finishing (B-241).
    refresh(exe, cwd)
    try:
        res = run([exe, "search", "--json", "--no-reindex", "--limit", str(limit), query], cwd=cwd or None,
                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, timeout=KB_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        return [], f"kb: not used (timed out after {KB_TIMEOUT_S:.0f} s)"
    except OSError as exc:
        return [], f"kb: not used ({type(exc).__name__})"
    if getattr(res, "returncode", 1) != 0:
        return [], f"kb: not used (exit {res.returncode})"
    try:
        data = json.loads(res.stdout or "")
        hits = data.get("hits") if isinstance(data, dict) else None
    except ValueError:
        hits = None
    if not isinstance(hits, list):
        return [], "kb: not used (no hits list in the reply)"
    out = []
    for h in hits:
        if isinstance(h, dict) and _text(h.get("path")):
            out.append({"path": _text(h.get("path")),
                        "heading": _text(h.get("headingPath") or h.get("heading")),
                        "excerpt": re.sub(r"\s+", " ", str(h.get("snippet") or "")).strip()[:400]})
    return out, f"kb: {len(out)} hit(s)"


# --------------------------------------------------------------------------- #
# where the session is, and what it runs on (task 2.5)
# --------------------------------------------------------------------------- #

SESSION_RECORD_DIR = Path.home() / ".claude" / "sessions"
PROJECTS_DIR = Path.home() / ".claude" / "projects"


def transcript_of(session_id: str, projects: Path = PROJECTS_DIR) -> Optional[Path]:
    if not re.fullmatch(r"[A-Za-z0-9-]{8,}", session_id or ""):
        return None
    for path in projects.glob(f"*/{session_id}.jsonl"):
        if path.is_file():
            return path
    if projects == PROJECTS_DIR:
        from . import discovery
        agy_log = discovery._agy_session_log_for(session_id, None)
        if agy_log:
            return Path(agy_log)
    return None


def transcript_model(path: Path, tail: int = 1 << 20) -> Optional[str]:
    """The model of the session's newest assistant entry (`message.model` or `agy` `model`)."""
    try:
        size = path.stat().st_size
        with path.open("rb") as handle:
            handle.seek(max(0, size - tail))
            lines = handle.read().splitlines()
    except OSError:
        return None
    for line in reversed(lines):
        if b'"model"' not in line:
            continue
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if not isinstance(entry, dict):
            continue
        if entry.get("type") == "PLANNER_RESPONSE":
            agy_model = entry.get("model")
            if isinstance(agy_model, str) and agy_model and not agy_model.startswith("<"):
                return agy_model
            continue
        message = entry.get("message")
        model = message.get("model") if isinstance(message, dict) else None
        if entry.get("type") == "assistant" and isinstance(model, str) and model and not model.startswith("<"):
            return model
    return None


def session_pid(session_id: str, records: Path = SESSION_RECORD_DIR) -> Optional[int]:
    """The live process of a session, from the runtime's own per-pid records."""
    dirs = [records]
    if records == SESSION_RECORD_DIR:
        from . import discovery
        agy_dir = discovery.agy_session_record_dir()
        if agy_dir != records:
            dirs.append(agy_dir)
    for folder in dirs:
        try:
            files = list(folder.glob("*.json"))
        except OSError:
            continue
        for path in files:
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(data, dict) and data.get("sessionId") == session_id:
                try:
                    return int(data.get("pid"))
                except (TypeError, ValueError):
                    return None
    return None


def unit_of(pid: int, proc: Path = Path("/proc")) -> Optional[str]:
    """The systemd unit a process runs in — what the provider record is keyed on."""
    try:
        text = (proc / str(pid) / "cgroup").read_text(encoding="utf-8")
    except OSError:
        return None
    for line in text.splitlines():
        last = line.rsplit("/", 1)[-1].strip()
        if last.endswith((".scope", ".service")):
            return last
    return None


@dataclass
class Launch:
    argv: List[str]               # the command up to (not including) the fork's own flags
    env: Dict[str, str]
    unset: Tuple[str, ...]
    provider: str
    model: str
    source: str                   # "record" | "transcript"
    harness: str = "claude"

    def describe(self) -> str:
        return f"{self.provider}/{self.model} (from the {self.source})"


def _plan_launch(provider: str, model: Optional[str], source: str, resolve: Callable[..., Any]) -> Optional[Launch]:
    from ..providers import UnknownModel
    try:
        plan = resolve(provider=provider, model=model)
    except UnknownModel:
        # The session's measured model is not in the catalogue: keep the provider, and
        # pass the model as the caller's value, which `launch_args` lets win.
        plan = resolve(provider=provider)
    binary = getattr(plan, "binary", "claude")
    harness = getattr(plan, "harness", "claude")
    base = [binary] + (["--model", model] if model else [])
    return Launch(argv=base + list(plan.launch_args(base)), env=dict(plan.env), unset=tuple(plan.unset),
                  provider=plan.provider, model=model or plan.model, source=source, harness=harness)


def _belongs(model: str, provider: str, catalogue: Dict[str, Any]) -> bool:
    if provider == "anthropic" and model.startswith("claude-"):
        return True
    return any(p.get("name") == provider and model in (p.get("models") or [])
               for p in catalogue.get("providers") or [])


def session_launch(session_id: str, transcript: Optional[Path], *,
                   pid_of: Callable[[str], Optional[int]] = session_pid,
                   unit: Callable[[int], Optional[str]] = unit_of,
                   record_get: Optional[Callable[[str], Optional[Dict[str, Any]]]] = None,
                   resolve: Optional[Callable[..., Any]] = None,
                   catalogue: Optional[Callable[[], Dict[str, Any]]] = None) -> Optional[Launch]:
    """How to start a fork on the SAME model and provider as the session (D8), or None.

    **The measured model wins** — the transcript's newest `message.model`, which is what
    actually answered in that session. The fleet's provider record (keyed on the session's
    unit) supplies the PROVIDER, and only when the measured model is that provider's: a
    session started from inside another agent's scope (a tmux server, a subprocess)
    inherits that agent's unit, and its record then names the other agent's provider and
    model. Measured live (task 5.2): a haiku session started in a tmux server inside an
    Opus session's scope was forked on Opus until this rule. Without a measured model (no
    assistant turn yet) the record is used as it stands. A model that cannot be placed is
    not forked on a guess — the caller falls back.
    """
    from .. import providers
    from . import provider_record
    record_get = record_get or provider_record.get
    resolve = resolve or providers.resolve
    catalogue = catalogue or providers.catalogue
    try:
        pid = pid_of(session_id)
        u = unit(pid) if pid else None
        recorded = record_get(u) if u else None
        rec_provider = str(recorded.get("provider")) if recorded and recorded.get("provider") else ""
        model = transcript_model(transcript) if transcript else None
        if not model:
            return _plan_launch(rec_provider, recorded.get("model"), "record", resolve) if rec_provider else None
        cat = catalogue()
        if rec_provider and _belongs(model, rec_provider, cat):
            return _plan_launch(rec_provider, model, "record", resolve)
        if rec_provider:
            logger.warning("auto answer: the unit's provider record (%s) does not match the session's measured "
                           "model; the measured model wins", rec_provider)
        is_agy_transcript = bool(transcript and "antigravity-cli" in str(transcript))
        if is_agy_transcript:
            for p in cat.get("providers") or []:
                if p.get("harness") == "agy" and model in (p.get("models") or []):
                    return _plan_launch(str(p["name"]), model, "transcript", resolve)
        if model.startswith("claude-") and not is_agy_transcript:
            return Launch(argv=["claude", "--model", model], env={}, unset=(), provider="anthropic",
                          model=model, source="transcript")
        for p in cat.get("providers") or []:
            if model in (p.get("models") or []) and p.get("name") != "anthropic":
                return _plan_launch(str(p["name"]), model, "transcript", resolve)
        logger.warning("auto answer: the session's model is in no provider's catalogue; not forked")
        return None
    except Exception as exc:  # a provider error must not stop the decision, only the fork
        logger.warning("auto answer: the session's provider could not be resolved (%s)", type(exc).__name__)
        return None


# --------------------------------------------------------------------------- #
# the prompt
# --------------------------------------------------------------------------- #

def decision_locations(cwd: str, extra: Sequence[str] = (), home: Path = Path.home()) -> List[str]:
    """Where decisions live, as paths that exist — the fork is pointed at them, not given them."""
    root = Path(cwd) if cwd else None
    found: List[str] = []

    def add(p: Path) -> None:
        if p.exists() and str(p) not in found:
            found.append(str(p))

    add(home / ".claude" / "CLAUDE.md")
    if root:
        for rel in ("CLAUDE.md", ".claude/CLAUDE.md", ".claude/rules", "openspec/bugs/README.md"):
            add(root / rel)
        handoffs = sorted((root / ".set" / "handoff").glob("*.md"), key=lambda p: p.stat().st_mtime,
                          reverse=True) if (root / ".set" / "handoff").is_dir() else []
        if handoffs:
            add(handoffs[0])
        changes = root / "openspec" / "changes"
        if changes.is_dir():
            for c in sorted(changes.iterdir()):
                if c.is_dir() and c.name != "archive":
                    add(c)
        add(home / ".claude" / "projects" / re.sub(r"[^A-Za-z0-9-]", "-", str(root)) / "memory")
    for e in extra:
        add(Path(os.path.expanduser(e)) if os.path.isabs(os.path.expanduser(e)) or not root else root / e)
    return found


PROMPT_HEAD = """You are deciding, on the OPERATOR's behalf, how they would answer a question an agent \
just asked. You are a fork of the agent's own session: the conversation above is real, and the \
operator's own messages in it are the strongest evidence you have.

Predict the OPERATOR's answer — not the agent's recommendation, and not what seems best to you. \
Abstain (choice null) when nothing the operator said or wrote supports an answer, or when the \
operator would most likely reply with something other than the offered options (redirect, add a \
condition, ask back). Abstaining is a good answer; a wrong confident answer is a bad one.

Mark "outward": true when the answer would @OUTWARD@ — whatever the answer is. A request \
to another agent of this machine over the agent bus (sac, set-fleet-ask) is coordination between \
the operator's own agents, not outward. Preparing a local draft or preview that reaches nobody, and \
reading or checking something, is not outward either, even when it is about a letter, an invoice, a \
price or a contract; sending, issuing, publishing or deploying it is.

When you abstain on a question of KIND ask, look once more at your sources: when they already settle \
a part of it, or contradict an option or a premise of it, add "narrow": true and the references that \
show it. The agent is then sent back to read them and to ask only what is still open. A source that \
is merely about the same subject is no reason, and neither is the standing delegation.

References are checked mechanically and verbatim. An "operator" reference must quote the \
operator's own words from this conversation exactly; a "file" reference must give the path and \
an exact excerpt of that file (use your Read tool; never quote from memory). A \
"decision" reference is a file excerpt that records the operator's decision. A reference that \
does not check out is discarded and your tier drops to "likely".

Tiers: "decided" — the operator already decided this (quote it); "found" — the answer is \
written in the project's information (cite it); "likely" — inferred, with a confidence 0..1.

Reply with ONE JSON object and nothing else:
{"answers": [{"key": "Q1", "choice": "<one option verbatim, or null>", "tier": "decided|found|likely", \
"confidence": 0.0-1.0, "outward": false, "narrow": false, "reason": "<one line>", \
"references": [{"kind": "operator", "quote": "..."}, {"kind": "file|decision", "path": "...", "quote": "..."}]}]}
"""


#: What each exclusion family is called in the prompt's list of outward acts.
OUTWARD_ACTS = {"publish": "publish", "push": "push", "deploy": "deploy", "production": "touch production",
                "send": "send a message or email to a PERSON", "delete": "delete", "pay": "pay",
                "credential": "use a credential"}


def prompt_head(allowed: Sequence[str] = ()) -> str:
    """The head with this machine's outward acts: one the operator allows is not in the list, so the
    prompt never asks for a flag on it and withdraws that some lines later."""
    acts = [words for family, words in OUTWARD_ACTS.items() if family not in allowed]
    listed = ", ".join(acts[:-1]) + (", or " if len(acts) > 1 else "") + acts[-1] if acts else "act outside this machine"
    return PROMPT_HEAD.replace("@OUTWARD@", listed)


#: The policy when the operator has DELEGATED (owner, 2026-11-24: *„mukodnie kellene auto"*,
#: after 8 of 47 relayed calls were answered — the decider was told to abstain unless the
#: operator's own words settled a question, so a delegation it could cite went unused).
DELEGATION = """
DELEGATION. The operator has delegated what the standing decision above covers. For such a
question do NOT abstain for lack of the operator's own words: choose the option that moves the
work forward — the agent's own recommended option unless a source you can cite contradicts it —
with tier "decided" and a "decision" reference quoting the standing decision verbatim.
Abstain only when the question falls under what the standing decision says to still ask, when it
is a matter of strategy or taste the operator must weigh (a release version, what to say in
public, money, people), or when the options conflict with something the operator said.
A question that only asks whether there is more to do after the agent reported its work finished
("anything else?", „van még valami?") is covered by the delegation: choose the option that ends
the thread ("that's all", „ennyi"), tier "decided", citing the standing decision.
When a question of KIND ask only wants the go-ahead for in-project work that is already planned or
agreed (implement, build, test, fix, commit), add "proceed": true. Never for a choice of strategy,
priorities, prices, wording or looks, for anything about people, clients, rights or security, for a
step that a rule says to ask about, or for a question that offers different ways to go on.
For a finished turn (KIND continuation) whose suggestions are not worth doing now — the thread is
complete, or the suggestions only re-check finished work — answer {"key": ..., "choice": null,
"done": true, "reason": "..."}: the session is left idle and nobody is woken.
"""


#: The project's taught rules (fleet-relay-teach): appended from the relay panel's Teach,
#: committed in the project so every checkout — a teammate's too — has them.
TAUGHT_REL = Path(".claude") / "rules" / "auto-answer-taught.md"
TAUGHT_MAX_BYTES = 20_000


def _project_roots(cwd: str) -> List[Path]:
    """The repository's main worktree (where Teach writes) and the call's own tree when that is a
    different worktree — the roots a project's committed relay files are read from."""
    from .relay_teach import main_checkout
    roots: List[Path] = []
    main = main_checkout(cwd) if cwd else None
    if isinstance(main, Path):
        roots.append(main)
    try:
        top = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=cwd, capture_output=True,
                             text=True, timeout=10) if cwd and Path(cwd).is_dir() else None
        if top is not None and top.returncode == 0 and top.stdout.strip():
            roots.append(Path(top.stdout.strip()))
    except (OSError, subprocess.SubprocessError) as exc:
        logger.debug("auto answer: toplevel of the call's tree not found (%s)", type(exc).__name__)
    return roots


def _project_files(cwd: str, rel: Path) -> List[Path]:
    out: List[Path] = []
    seen = set()
    for root in _project_roots(cwd):
        f = root / rel
        if f.is_file() and f.resolve() not in seen:
            seen.add(f.resolve())
            out.append(f)
    return out


def taught_files(cwd: str) -> List[Path]:
    """The taught-rules files that apply to a call from `cwd`: the repository's main worktree
    (where Teach writes) and the call's own tree when that is a different worktree."""
    return _project_files(cwd, TAUGHT_REL)


# --------------------------------------------------------------------------- #
# the project's never rule (relay-project-never-marker)
# --------------------------------------------------------------------------- #

#: A project's committed list of questions the decider never answers, taught rule or not.
NEVER_REL = Path(".claude") / "auto-answer-never.txt"
#: Honoured on every machine, with no file: a skill can put it in a question about a live step.
NO_AUTO_MARKER = "[no-auto]"


def never_files(cwd: str) -> List[Path]:
    """The never files that apply to a call from `cwd` (same roots as the taught rules, D2)."""
    return _project_files(cwd, NEVER_REL)


def project_never(cwd: str, files: Optional[Sequence[Path]] = None) -> List[Tuple[str, int, str]]:
    """`(file shown as .claude/auto-answer-never.txt, line number, pattern)` per rule line."""
    out: List[Tuple[str, int, str]] = []
    for f in (never_files(cwd) if files is None else files):
        try:
            lines = f.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError as exc:
            logger.warning("auto answer: never file unreadable (%s)", type(exc).__name__)
            continue
        for n, line in enumerate(lines, 1):
            pattern = line.strip()
            if pattern and not pattern.startswith("#"):
                out.append((str(NEVER_REL), n, pattern))
    return out


def _never_regex(pattern: str) -> re.Pattern:
    try:
        return re.compile(fold(pattern))
    except re.error:
        # A broken pattern still has to exclude what it names: read it literally (D4).
        logger.warning("auto answer: a never-file pattern is not a valid regex; matched literally")
        return re.compile(re.escape(fold(pattern)))


def hard_never(questions: Sequence[Question], cwd: str,
               rules: Optional[Sequence[Tuple[str, int, str]]] = None) -> Optional[str]:
    """Why this call is never answered automatically, or None. Checked BEFORE the decider, over
    every question's text and options (D1); the reason names the rule, never the text (D5)."""
    texts = [fold(t) for q in questions for t in [q.text, *q.options]]
    marker = fold(NO_AUTO_MARKER)
    if any(marker in t for t in texts):
        return f"never auto-answered: marker {NO_AUTO_MARKER}"
    for shown, line, pattern in (project_never(cwd) if rules is None else rules):
        rx = _never_regex(pattern)
        if any(rx.search(t) for t in texts):
            return f"never auto-answered: {shown}:{line}"
    return None


def _newest_entries(text: str, limit: int) -> str:
    """Keep the newest entries that fit: the file is append-only, so the tail is the newest."""
    data = text.encode("utf-8")
    if len(data) <= limit:
        return text
    tail = data[-limit:].decode("utf-8", errors="ignore")
    cut = tail.find("\n## ")
    return tail[cut + 1:] if cut >= 0 else tail


def taught_rules(cwd: str) -> List[Tuple[str, str]]:
    """`(path, text)` per taught-rules file, verbatim, capped at TAUGHT_MAX_BYTES each."""
    out = []
    for f in taught_files(cwd):
        try:
            text = f.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            logger.warning("auto answer: taught rules unreadable (%s)", type(exc).__name__)
            continue
        kept = _newest_entries(text, TAUGHT_MAX_BYTES)
        if kept is not text:
            logger.warning("auto answer: taught rules in %s exceed %d bytes; the newest entries are kept",
                           f.parent.parent.parent.name, TAUGHT_MAX_BYTES)
        out.append((str(f), kept))
    return out


def is_taught_reference(ref: "Reference", cwd: str, files: Sequence[Path]) -> bool:
    """A CHECKED decision quote from one of the project's taught-rules files."""
    if not (ref.checked and ref.decision and ref.kind != "operator" and ref.path):
        return False
    try:
        target = _resolve(ref.path, cwd).resolve()
    except OSError:
        return False
    return any(target == f.resolve() for f in files)


#: decider-source-precedence: authority first, then time (owner, 2026-12-01: „kellene egy
#: precedencia-rendszer … mert nyilván időrendiségben is fontos, hogy mi írja felül").
PRECEDENCE = """
PRECEDENCE of the sources, highest first — cite the HIGHEST level that settles the question:
  1. the operator's own words in this conversation;
  2. the project's taught rules;
  3. the operator's decisions recorded in files (instructions files, decision notes, rules);
  4. the thread's newest handoff (the previous session's state and next step);
  5. other project information: specs and changes, the bug register, memory, knowledge-base hits;
  6. the standing delegation — it says the operator lets work move forward, never WHICH option.
Within one level the newer statement wins over the older one. When a newer source on a LOWER level
contradicts a higher one, abstain and name the conflict in your reason. An answer that rests only on
level 6 is shown to the operator as a proposal and is not written automatically, a plain go-ahead
("proceed") aside — so search the levels above it (Read the files listed below) before you settle for it.
"""


TAUGHT_POLICY = """
TAUGHT RULES. The block(s) above are answers the operator taught for this project, each with the
question it answers and, when given, the condition or reason. When a question here is the one a
rule answers and the rule's condition holds (confirm it from the conversation or the files —
do not assume it), answer with the rule's answer, tier "decided", and a "decision" reference
quoting the rule's Answer line verbatim with the file's path. A taught rule is the operator's own
answer given in advance: it applies even to a publish, a deploy or a production step, so do not
mark such an answer "outward". When the condition cannot be confirmed, abstain and name the
open condition in your reason.
"""


ALLOWED_WORDS = {"push": "git push (a pre-push leak scan guards what a push publishes)"}


def build_prompt(kind: str, questions: Sequence[Question], kb_hits: Sequence[Dict[str, str]],
                 locations: Sequence[str], conversation: bool = True,
                 allowed: Sequence[str] = (), standing: Sequence[Tuple[str, str]] = (),
                 taught: Sequence[Tuple[str, str]] = ()) -> str:
    parts = [prompt_head(allowed), PRECEDENCE]
    for path, text in taught:
        parts.append(f"\nTAUGHT RULES of the operator for this project, path {path}:\n<<<\n{text}\n>>>\n")
    if taught:
        parts.append(TAUGHT_POLICY)
    for path, text in standing:
        parts.append(f"\nSTANDING DECISION of the operator — it settles every question it covers; when it does, "
                     f"answer with tier \"decided\" and a \"decision\" reference quoting it verbatim, path {path}:\n"
                     f"<<<\n{text}\n>>>\n")
    if standing:
        parts.append(DELEGATION)
    if allowed:
        named = "; ".join(ALLOWED_WORDS.get(f, f) for f in allowed)
        parts.append(f"\nOn this machine the operator does NOT need to be asked about: {named}. "
                     "Do not mark those \"outward\" on their own account.\n")
    if not conversation:
        parts.append("NOTE: you are NOT a fork — there is no conversation; use only the files.\n")
    label = {KIND_CONTINUATION: "The agent finished its turn; the question is what it should do next. "
             "The options are suggestions; a free-text instruction is a valid choice here.",
             KIND_PERMISSION: "The agent asks for permission to run a tool.",
             KIND_ASK: "The agent asked the operator a question with a fixed option list."}.get(kind, "")
    parts.append(f"\nKIND: {kind}. {label}\n")
    for q in questions:
        opts = "\n".join(f"  - {o}" for o in q.options) or "  (no options)"
        multi = " (several options may be chosen: give a list)" if q.multi else ""
        parts.append(f"\n[{q.key}]{multi}\n{q.text}\nOptions:\n{opts}\n")
    if kb_hits:
        parts.append("\nCandidate sections from the project's knowledge base (open them to quote):\n")
        parts += [f"- {h['path']} — {h['heading']}: {h['excerpt']}\n" for h in kb_hits]
    if locations:
        parts.append("\nWhere this operator's decisions are written (read what is relevant):\n")
        parts += [f"- {p}\n" for p in locations]
    return "".join(parts)


# --------------------------------------------------------------------------- #
# the fork, its fallback, and its end (tasks 2.5, 3.4b)
# --------------------------------------------------------------------------- #

#: How much of what the person typed goes into a decision about an `agy` session, newest kept.
AGY_OPERATOR_CHARS = 16_000

# Keep `disableAllHooks` without `--setting-sources ""` so the fork retains the
# session's `permissions.deny` and project/user rules, and restrict tools to
# `Read` alone so the fork cannot invoke `Grep` or `Glob` to walk the disk (B-424).
FORK_FLAGS = ("-p", "--fork-session", "--no-session-persistence", "--strict-mcp-config",
              "--tools", "Read", "--output-format", "json",
              "--settings", json.dumps({"disableAllHooks": True}))


def _uses_stream_json_input(argv: Sequence[str]) -> bool:
    for i, arg in enumerate(argv):
        if arg == "--input-format" and i + 1 < len(argv) and argv[i + 1] == "stream-json":
            return True
        if arg == "--input-format=stream-json":
            return True
    return False


def fork_argv(launch: Launch, session_id: str) -> List[str]:
    """For a Claude Code session only: `agy` has no `--fork-session`, and `decide()` never forks it."""
    # One --settings (B-285): the launch's own (a provider override) and the fork's hooks-off.
    from ..providers.resolver import merge_settings_args
    return merge_settings_args([*launch.argv, "--resume", session_id, *FORK_FLAGS])


def fallback_argv(model: str) -> List[str]:
    return ["claude", "--model", model, *[f for f in FORK_FLAGS if f != "--fork-session"]]


def _kill_group(pgid: int) -> None:
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(pgid, sig)
        except (ProcessLookupError, PermissionError):
            return
        time.sleep(0.2)


def run_bounded(argv: Sequence[str], prompt: str, *, cwd: str, env: Dict[str, str],
                unset: Sequence[str] = (), timeout: float,
                popen: Callable[..., Any] = subprocess.Popen) -> Tuple[Optional[str], str]:
    """Run one non-interactive model call in its OWN process group, and leave nothing behind.

    On the bound the whole group is terminated, so a stuck tool call cannot keep a child
    alive (D12). After a normal exit the group is swept too: a child the run started
    and did not wait for is still the fork's. Returns (stdout or None, reason).

    ⚠ Standard input and output are FILES, not pipes. A pipe is at EOF only when every
    holder has closed it, so a child the fork left running would hold the answer back
    until the bound and turn an answered decision into a timeout — the same trap the
    relay's `_run_command` documents, measured here by a test before it shipped.
    """
    child_env = {k: v for k, v in os.environ.items() if k not in set(unset)}
    child_env.update(env)
    child_env[GUARD_ENV] = "1"
    child_env[WAIT_DETECT_GUARD_ENV] = "1"
    t0 = time.monotonic()
    wire_prompt = (
        json.dumps({"event": "user", "message": {"content": prompt}}, ensure_ascii=False) + "\n"
        if _uses_stream_json_input(argv) else prompt
    )
    with tempfile.TemporaryFile("w+", encoding="utf-8") as stdin, \
            tempfile.TemporaryFile("w+", encoding="utf-8") as stdout, \
            tempfile.TemporaryFile("w+", encoding="utf-8") as stderr:
        stdin.write(wire_prompt)
        stdin.flush()
        stdin.seek(0)
        try:
            proc = popen(list(argv), cwd=cwd or None, env=child_env, stdin=stdin, stdout=stdout,
                         stderr=stderr, text=True, start_new_session=True)
        except OSError as exc:
            return None, f"could not start ({type(exc).__name__})"
        try:
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            _kill_group(proc.pid)
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                pass
            logger.warning("auto answer: decision timed out after %.0f s; group %s terminated", timeout, proc.pid)
            return None, f"timed out after {timeout:.0f} s"
        finally:
            _kill_group(proc.pid)
        stdout.seek(0)
        out = stdout.read()
        stderr.seek(0)
        err_snip = stderr.read(400).strip().replace("\n", " | ")
    took = time.monotonic() - t0
    if proc.returncode != 0:
        if err_snip:
            logger.warning("auto answer: decision exited %s after %.1f s: %s", proc.returncode, took, err_snip)
        else:
            logger.warning("auto answer: decision exited %s after %.1f s", proc.returncode, took)
        return None, f"exited {proc.returncode}"
    logger.info("auto answer: decision returned in %.1f s", took)
    return out, "ok"


def _agy_result_pair(obj: Dict[str, Any]) -> Optional[Tuple[str, Dict[str, Any]]]:
    if not isinstance(obj.get("response"), str):
        return None
    usage = obj.get("usage") if isinstance(obj.get("usage"), dict) else {}
    return obj["response"], {
        "input_tokens": usage.get("input_tokens"),
        "cache_read_input_tokens": usage.get("cache_read_tokens"),
        "cache_creation_input_tokens": 0,
        "output_tokens": usage.get("output_tokens"),
    }


def result_text(stdout: Optional[str]) -> Tuple[str, Dict[str, Any]]:
    """`--output-format json` / `stream-json` → (the model's text, its usage). A plain reply passes through."""
    if not stdout:
        return "", {}
    try:
        data = json.loads(stdout)
    except ValueError:
        # `agy --output-format stream-json` emits NDJSON events with a terminal `result` event.
        for raw in reversed(stdout.splitlines()):
            raw = raw.strip()
            if not raw or not raw.startswith("{"):
                continue
            try:
                ev = json.loads(raw)
            except ValueError:
                continue
            if isinstance(ev, dict) and ev.get("event") == "result" and isinstance(ev.get("result"), dict):
                pair = _agy_result_pair(ev["result"])
                if pair is not None:
                    return pair
        return stdout, {}
    if isinstance(data, dict) and isinstance(data.get("result"), str):
        usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
        return data["result"], {k: usage.get(k) for k in ("input_tokens", "cache_read_input_tokens",
                                                          "cache_creation_input_tokens", "output_tokens")}
    if isinstance(data, dict):
        pair = _agy_result_pair(data)
        if pair is not None:
            return pair
    return stdout, {}


# --------------------------------------------------------------------------- #
# the reference check (task 2.5b)
# --------------------------------------------------------------------------- #

#: A quote shorter than this proves nothing: "igen" occurs in every session.
MIN_QUOTE_CHARS = 8
MAX_FILE_BYTES = 4 << 20
_REMINDER = re.compile(r"<system-reminder>.*?</system-reminder>", re.S)
_INJECTED_PREFIXES = ("<task-notification", "<local-command", "Caveat:", "[Request interrupted")


def normalise(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


#: The continuation's suggestion mark (`continuation.NEXT_MARK` without its space).
NEXT_MARK_TEXT = "→"


def _fold(text: str) -> str:
    """Case, accents, punctuation and spacing do not decide whether the operator said it."""
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", fold(text))).strip()


def _edits(a: str, b: str, limit: int) -> int:
    """Optimal-string-alignment distance, cut off once it is past `limit`."""
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    prev2: List[int] = []
    prev = list(range(len(b) + 1))
    for i in range(1, len(a) + 1):
        cur = [i] + [0] * len(b)
        for j in range(1, len(b) + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost)
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                cur[j] = min(cur[j], prev2[j - 2] + 1)
        if min(cur) > limit:
            return limit + 1
        prev2, prev = prev, cur
    return prev[-1]


def _word_close(q: str, t: str) -> bool:
    """One typo in a word of five or more letters, two in one of nine or more; a short word
    — `ne`, `nem`, `not` — must be exact, so a negation can never be typo'd in or out."""
    if q == t:
        return True
    limit = 2 if min(len(q), len(t)) >= 9 else 1 if min(len(q), len(t)) >= 5 else 0
    return limit > 0 and _edits(q, t, limit) <= limit


def quote_in(quote: str, turn: str) -> bool:
    """Whether `quote` is the operator's `turn` (or a run of it), up to his typos.

    Measured 2026-11-26: the fork quotes the operator with his typos corrected
    („képernyőseket … legyen” for „képernyősekezt … legyne”), and he types without
    accents while the fork adds them. Word for word, same word count, so a word can be
    neither added nor dropped; the first and last word may be cut, as a quote's edge is.
    """
    q, t = _fold(quote), _fold(turn)
    if not q:
        return False
    if q in t:
        return True
    qw, tw = q.split(), t.split()
    n = len(qw)
    if n < 2 or n > len(tw):
        return False
    for i in range(len(tw) - n + 1):
        ok = True
        for k in range(n):
            a, b = qw[k], tw[i + k]
            if _word_close(a, b):
                continue
            if k == 0 and len(a) >= 3 and b.endswith(a):
                continue
            if k == n - 1 and len(a) >= 3 and b.startswith(a):
                continue
            ok = False
            break
        if ok:
            return True
    return False


def _epoch(stamp: Any) -> Optional[float]:
    if not isinstance(stamp, str) or not stamp:
        return None
    try:
        return datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


#: A peer session's or a subagent's message arrives as a `user` entry too; not the operator's words.
_PEER_PREFIXES = ("<cross-session-message", "<agent-message")
#: The relay's continuation reaches the session inside a Stop-hook notification
#: (`continuation.instruction`); the instruction is the operator's channel answer.
_RELAY_CONTINUE = re.compile(
    r"The owner answered from the relay channel \(they are away from this terminal\)\. "
    r"Continue with this instruction: (.*?)\s*(?:</system-reminder>|$)", re.S)
#: An `AskUserQuestion` result, answered at the terminal or through the relay. Both
#: wordings are the runtime's own, measured in this machine's transcripts (2026-11-26):
#: `"<question>"="<answer>", … . <a closing sentence>`.
from .question_relay import (
    MODE_RELAY,
    mode as relay_mode,
    extract_human_backfill_answers as _extract_human_backfill_answers,
    is_auto_answer_text as _is_auto_answer_text,
)

_ANSWERED = ("Your questions have been answered:", "The user answered:")
_ANSWER_PAIR = re.compile(r'"=\s*"(.*?)"(?=\s*(?:,\s*"|\.\s+[A-Z]|\.?\s*$))', re.S)


def _answers_in_result(text: str) -> List[str]:
    """The operator's answers in an `AskUserQuestion` tool result — never the question text
    and never answers written by the auto-answer decider itself (`[via auto-answer]`)."""
    if not text.startswith(_ANSWERED):
        return []
    return [
        a for a in _ANSWER_PAIR.findall(text)
        if a.strip() and not _is_auto_answer_text(a)
    ]


def _tool_result_text(block: Dict[str, Any]) -> str:
    content = block.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return " ".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")
    return ""


def _typed_by_a_person(text: str) -> bool:
    """Not the harness's, not a peer's, and not a line the framework typed into the terminal.

    The runtime records the last kind as typed by a human. One list of them serves here and in the
    presence check (`state`). Measured 2026-12-28: a next step the automatic answer had chosen itself
    came back as the operator's words.
    """
    from .state import _is_injected
    return not text.startswith(_INJECTED_PREFIXES + _PEER_PREFIXES) and not _is_injected(text)


def _human_origin(entry: Dict[str, Any], origin: Any) -> bool:
    """A typed prompt; an entry with no origin (older runtimes) counts, a declared non-human one does not."""
    return not isinstance(origin, dict) or origin.get("kind") in (None, "human")


def operator_turns(path: Optional[Path], before: float, exclude: Iterable[str] = ()) -> List[str]:
    """The operator's own words in the transcript, before `before`, normalised."""
    return [t for t, _ in operator_turns_dated(path, before, exclude)]


_AGY_USER_REQ_RE = re.compile(r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", re.DOTALL)


def _agy_recent_context(path: Optional[Path], limit_chars: int = 8000) -> str:
    """Compact recent turns from an `agy` transcript for a headless decider."""
    if path is None:
        return ""
    from . import conversation
    conv = conversation.read_conversation(str(path), limit=12)
    chunks: List[str] = []
    for turn in conv.get("turns") or []:
        text = str(turn.get("text") or "").strip()
        if not text:
            continue
        role = "USER" if turn.get("role") == "user" else "ASSISTANT"
        chunks.append(f"{role}: {text[:1200]}")
    body = "\n\n".join(chunks)
    return body[-limit_chars:] if body else ""
def operator_turns_dated(path: Optional[Path], before: float,
                         exclude: Iterable[str] = ()) -> List[Tuple[str, float]]:
    """`operator_turns` with each turn's timestamp — what dates an operator quote.

    Four carriers, all measured on 2026-11-26 — 42 of 43 operator quotes the check had
    refused were in the transcript, in one of the last three:
      - a `user` entry with text content (a prompt typed at an idle prompt);
      - a `queued_command` attachment of human origin (a prompt typed WHILE the agent
        worked: 214 of them in three days, none of which the check used to see);
      - an `AskUserQuestion` result — only the answers, never the question text;
      - the relay's continuation instruction inside its Stop-hook notification.
    Harness-injected blocks (a system reminder, a task notification, a local command
    echo) and a peer session's or subagent's message are not the operator's words.

    `exclude` is what the auto-answer itself wrote into this session: it reaches the
    transcript through the same carriers, and a proposal must not be evidence for the next.
    """
    if path is None:
        return []
    dropped = {_fold(e) for e in exclude if e and e.strip()}
    out: List[Tuple[str, float]] = []
    try:
        handle = path.open("rb")
    except OSError:
        return []
    when = 0.0

    def keep(text: str) -> None:
        text = normalise(text)
        if text and _fold(text) not in dropped:
            out.append((text, when))

    with handle:
        for line in handle:
            if b'"user"' not in line and b'"queued_command"' not in line and b'"USER_INPUT"' not in line:
                continue
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            # A compaction's summary stands in the log as a user turn, and the model wrote it.
            if not isinstance(entry, dict) or entry.get("isMeta") or entry.get("isCompactSummary"):
                continue
            if entry.get("type") == "USER_INPUT":
                if entry.get("source") != "USER_EXPLICIT":
                    continue
                ts = _epoch(entry.get("created_at"))
                if ts is None or ts >= before:
                    continue
                when = ts
                raw = entry.get("content")
                if isinstance(raw, str):
                    m = _AGY_USER_REQ_RE.search(raw)
                    t = (m.group(1) if m else raw).strip()
                    backfill_human = _extract_human_backfill_answers(t)
                    if backfill_human is not None:
                        for ans in backfill_human:
                            keep(ans)
                        continue
                    for instruction in _RELAY_CONTINUE.findall(t):
                        keep(instruction)
                    if t and _typed_by_a_person(t):
                        keep(t)
                continue
            ts = _epoch(entry.get("timestamp"))
            if ts is None or ts >= before:
                continue
            when = ts
            if entry.get("type") == "attachment":
                att = entry.get("attachment")
                if (isinstance(att, dict) and att.get("type") == "queued_command"
                        and att.get("commandMode") == "prompt" and _human_origin(entry, att.get("origin"))
                        and isinstance(att.get("prompt"), str)):
                    t = _REMINDER.sub(" ", att["prompt"]).strip()
                    backfill_human = _extract_human_backfill_answers(t)
                    if backfill_human is not None:
                        for ans in backfill_human:
                            keep(ans)
                    elif t and _typed_by_a_person(t):
                        keep(t)
                continue
            if entry.get("type") != "user" or not _human_origin(entry, entry.get("origin")):
                continue
            tur = entry.get("toolUseResult")
            tur_answers = (
                tur.get("answers")
                if isinstance(tur, dict) and "questions" in tur and isinstance(tur.get("answers"), dict)
                else None
            )
            if tur_answers is not None:
                for val in tur_answers.values():
                    if isinstance(val, str) and val.strip() and not _is_auto_answer_text(val):
                        keep(val)
            content = (entry.get("message") or {}).get("content") if isinstance(entry.get("message"), dict) else None
            texts: List[str] = []
            if isinstance(content, str):
                texts = [content]
            elif isinstance(content, list):
                for b in content:
                    if not isinstance(b, dict):
                        continue
                    if b.get("type") == "text":
                        texts.append(b.get("text", ""))
                    elif b.get("type") == "tool_result" and tur is None:
                        for answer in _answers_in_result(_tool_result_text(b)):
                            keep(answer)
            for t in texts:
                t_clean = _REMINDER.sub(" ", t).strip()
                backfill_human = _extract_human_backfill_answers(t_clean)
                if backfill_human is not None:
                    for ans in backfill_human:
                        keep(ans)
                    continue
                for instruction in _RELAY_CONTINUE.findall(t):
                    keep(instruction)
                if t_clean and _typed_by_a_person(t_clean):
                    keep(t_clean)
    return out


def own_written_answers(session_id: str, log: Optional[Path] = None) -> List[str]:
    """What the auto-answer wrote into one session, from its decision log (newest last)."""
    path = log or decision_log_path()
    out: List[str] = []
    if not session_id:
        return out
    try:
        handle = path.open(encoding="utf-8", errors="replace")
    except OSError:
        return out
    with handle:
        for line in handle:
            if session_id not in line:
                continue
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            if (isinstance(rec, dict) and rec.get("session") == session_id
                    and rec.get("outcome") == "written" and isinstance(rec.get("choice"), str)):
                choice = rec["choice"].strip()
                out.append(choice)
                if choice.startswith(NEXT_MARK_TEXT):
                    out.append(choice[len(NEXT_MARK_TEXT):].strip())
    return out


def decision_log_path() -> Path:
    root = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(root) / "set-core" / "auto-answer" / "decisions.jsonl"


CONTEXT_CHARS = 400


def in_its_sentence(quote: str, body: str) -> str:
    """The quote widened to its sentence in the normalised `body`: "store tokens in a file" can be cut
    out of "do not store tokens in a file". What does not fit is marked as cut."""
    at = body.find(quote)
    if at < 0:  # a quote that matched up to typos: the whole turn, when it is short enough
        return body if len(body) <= CONTEXT_CHARS else f"…{quote}…"
    start = max((m.end() for m in re.finditer(r"[.!?]\s", body[:at])), default=0)
    end = re.search(r"[.!?](?:\s|$)", body[max(at, at + len(quote) - 1):])
    stop = max(at, at + len(quote) - 1) + end.start() + 1 if end else len(body)
    whole = body[start:stop].strip()
    return whole if len(whole) <= CONTEXT_CHARS else f"…{quote}…"


def _resolve(path: str, cwd: str) -> Path:
    p = Path(os.path.expanduser(path))
    return p if p.is_absolute() else Path(cwd or "/") / p


def check_references(answer: Answer, turns: Sequence[str], cwd: str,
                     turn_times: Sequence[float] = (), dating: bool = False) -> Answer:
    """Check every reference verbatim and derive the tier from what checks out.

    With `dating`, a checked reference also records WHEN its statement was made
    (decider-source-precedence): the newest operator turn it matches (`turn_times`, aligned with
    `turns`), or the quoted lines' git time / the file's mtime (`date_excerpt`)."""
    for ref in answer.references:
        quote = normalise(ref.quote)
        if len(quote) < MIN_QUOTE_CHARS:
            ref.checked, ref.reason = False, "too short to prove anything"
            continue
        if ref.kind == "operator":
            hits = [i for i, t in enumerate(turns) if quote_in(quote, t)]
            ref.checked = bool(hits)
            ref.reason = "" if ref.checked else "not in an operator turn before the question"
            if hits:
                ref.context = in_its_sentence(quote, normalise(turns[hits[-1]]))
            if hits and dating and len(turn_times) == len(turns):
                ref.dated, ref.dated_by = max(turn_times[i] for i in hits), "transcript"
            continue
        target = _resolve(ref.path, cwd)
        try:
            if not target.is_file() or target.stat().st_size > MAX_FILE_BYTES:
                ref.checked, ref.reason = False, "no such file, or too large"
                continue
            body = normalise(target.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            ref.checked, ref.reason = False, "unreadable"
            continue
        ref.checked = quote in body
        ref.context = in_its_sentence(quote, body) if ref.checked else ""
        ref.reason = "" if ref.checked else "excerpt not in the file"
        if ref.checked and dating:
            ref.dated, ref.dated_by = date_excerpt(target, ref.quote)
    ok = [r for r in answer.references if r.checked]
    if any(r.kind == "operator" or r.decision for r in ok):
        answer.tier = TIER_DECIDED
    elif ok:
        answer.tier = TIER_FOUND
    else:
        answer.tier = TIER_LIKELY
    return answer


# --------------------------------------------------------------------------- #
# what a citation rests on, as the relay board shows it (relay-decider-citations)
# --------------------------------------------------------------------------- #

SOURCE_OPERATOR = "operator"      # the operator's own words in this session
SOURCE_TAUGHT = "taught"          # the project's taught-rules file
SOURCE_HANDOFF = "handoff"        # a previous session's handoff
SOURCE_MEMORY = "memory"          # the project's memory directory
SOURCE_BUGS = "bugs"              # the bug register
SOURCE_OPENSPEC = "openspec"      # a change or a spec
SOURCE_DECISION = "decision"      # a recorded decision, or an instructions file
SOURCE_RULES = "rules"            # the project's rules folder
SOURCE_FILE = "file"              # any other file
SOURCE_DELEGATION = "delegation"  # inside a configured standing-decision section


#: decider-source-precedence — authority first, then time (owner, 2026-12-01). The level is
#: the AUTHORITY of what a citation rests on; within one level the newer statement wins.
LEVELS: Dict[str, int] = {
    SOURCE_OPERATOR: 1, SOURCE_TAUGHT: 2, SOURCE_DECISION: 3, SOURCE_HANDOFF: 4,
    SOURCE_OPENSPEC: 5, SOURCE_BUGS: 5, SOURCE_RULES: 5, SOURCE_MEMORY: 5, SOURCE_FILE: 5,
    SOURCE_DELEGATION: 6,
}
LEVEL_COUNT = 6


def level_of(source: str) -> int:
    return LEVELS.get(source, 5)


def source_class(kind: str, path: str, decision: bool = False, delegation: bool = False) -> str:
    """The source class of a reference, from its kind and its PATH'S SHAPE alone (design D2).

    Ordered, because the shapes overlap: the taught-rules file sits in the rules folder, and a
    decision can be quoted from anywhere. The file's content is never read here — a class that
    the cited file could steer would be a claim, not a fact.
    """
    if kind == "operator":
        return SOURCE_OPERATOR
    if delegation:
        return SOURCE_DELEGATION
    p = "/" + (path or "").replace("\\", "/").lstrip("/")
    name = p.rsplit("/", 1)[-1]
    if p.endswith("/" + TAUGHT_REL.as_posix()) or name == TAUGHT_REL.name:
        return SOURCE_TAUGHT
    if "/.set/handoff/" in p:
        return SOURCE_HANDOFF
    if "/.claude/projects/" in p and "/memory/" in p:
        return SOURCE_MEMORY
    if "/openspec/bugs/" in p:
        return SOURCE_BUGS
    if "/openspec/" in p:
        return SOURCE_OPENSPEC
    if decision or name == "CLAUDE.md":
        return SOURCE_DECISION
    if "/.claude/rules/" in p:
        return SOURCE_RULES
    return SOURCE_FILE


@dataclass
class Located:
    line: int                     # 1-based line where the quote begins
    end: int                      # 1-based line where it ends
    first: int                    # 1-based number of context[0]
    context: List[str]


def locate_quote(text: str, quote: str, around: int = 3) -> Optional[Located]:
    """Where a quote sits in a file's text, with `around` lines either side — or None.

    Matched with the same normalisation as `check_references` (whitespace collapsed), so a
    quote that checked out is found: the non-empty lines, each normalised, joined by one space,
    are exactly `normalise(text)`, and each line's offset in that string maps a match back to it.
    """
    want = normalise(quote)
    if not want:
        return None
    lines = text.splitlines()
    starts: List[Tuple[int, int]] = []   # (offset in the joined string, 0-based line index)
    parts: List[str] = []
    pos = 0
    for i, raw in enumerate(lines):
        n = normalise(raw)
        if not n:
            continue
        if parts:
            pos += 1
        starts.append((pos, i))
        parts.append(n)
        pos += len(n)
    joined = " ".join(parts)
    at = joined.find(want)
    if at < 0:
        return None
    last = at + len(want) - 1

    def line_of(offset: int) -> int:
        idx = 0
        for off, i in starts:
            if off > offset:
                break
            idx = i
        return idx

    begin, end = line_of(at), line_of(last)
    lo, hi = max(0, begin - around), min(len(lines), end + around + 1)
    return Located(line=begin + 1, end=end + 1, first=lo + 1, context=lines[lo:hi])


GIT_BLAME_TIMEOUT_S = 5.0


def date_excerpt(target: Path, quote: str, run: Runner = subprocess.run) -> Tuple[Optional[float], str]:
    """When a file excerpt was written: the newest committer time of its lines, or the mtime.

    `git blame --porcelain` over exactly the quoted lines; a line not yet committed (author
    "Not Committed Yet") means the text on disk is newer than any commit, so the mtime dates it.
    Outside a work tree, or on any git failure, the mtime. Unreadable → no date, never a guess."""
    try:
        mtime = target.stat().st_mtime
        text = target.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None, ""
    found = locate_quote(text, quote, around=0)
    if found is None:
        return mtime, "mtime"
    try:
        res = run(["git", "-C", str(target.parent), "blame", "--porcelain", "-L", f"{found.line},{found.end}",
                   "--", target.name], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                  timeout=GIT_BLAME_TIMEOUT_S)
    except (OSError, subprocess.TimeoutExpired) as exc:
        logger.debug("citation date: git blame not run (%s)", type(exc).__name__)
        return mtime, "mtime"
    if getattr(res, "returncode", 1) != 0:
        return mtime, "mtime"
    out = res.stdout or ""
    if "\nauthor Not Committed Yet" in out or out.startswith("author Not Committed Yet"):
        return mtime, "mtime"
    times = [float(m) for m in re.findall(r"^committer-time (\d+)$", out, re.M)]
    return (max(times), "git") if times else (mtime, "mtime")


def mark_delegation(answer: "Answer", standing: Sequence[Tuple[str, str]], cwd: str) -> None:
    """Flag a reference whose excerpt lies inside a configured standing-decision section (level 6).

    The standing sections are read verbatim by `standing_decisions`; a reference is the
    delegation only when it cites THAT file and its quote occurs inside THAT section — the
    same file's other sections are the operator's ordinary recorded decisions (level 3)."""
    sections = [(os.path.realpath(os.path.expanduser(p)), normalise(t)) for p, t in standing]
    for ref in answer.references:
        if ref.kind == "operator" or not ref.path:
            continue
        real = os.path.realpath(str(_resolve(ref.path, cwd)))
        q = normalise(ref.quote)
        ref.delegation = bool(q) and any(real == p and q in t for p, t in sections)


#: A question a delegation alone may still answer, beside `plain_go_ahead` (owner, 2026-12-01: the exception to
#: "a delegation-only answer is proposed, never written") — matching DELEGATION's own wording.
_ENDER = re.compile(r"anything else|van m[eé]g (?:valami|m[aá]s|teend)|egy[eé]b teend", re.I)
DELEGATION_ONLY = "rests only on the standing delegation"


#: The go-ahead gate is a CLOSED vocabulary (folded text). The first version listed what is forbidden,
#: and two reviews each found a dozen acts it had missed ("make the repository public", "commit -n").
#: What a go-ahead may ask for. A push is stopped by the outward check unless the machine allows it.
_PROCEED_ACT = re.compile(r"(?:implement\w*|push\w*|build|tests?|testing|fix|commit|lint|refactor"
                          r"|megvalosit\w*|epits\w*|tesztel\w*|teszt(?:ek|et|eket)?|(?:ki)?javits\w*|javitas\w*|commitol\w*)")
#: The other words its asking sentence and its option may hold.
_PROCEED_WORD = re.compile(
    r"(?:shall|should|may|can|i|we|it|this|that|them|the|a|an|and|then|now|next|to|with|all|of|on|as|so|yes|ok|okay|go|ahead"
    r"|continue|proceed|start|begin|carry|run|finish|full|whole|unit|suite|plan|planned|verified|approved|agreed|change|changes"
    r"|code|task|tasks|step|steps|bug|failing|locally|recommended|branch"
    r"|igen|mehet|az|es|ezt|azt|akkor|most|is|terv|tervet|szerint|valtozas|valtozast|kod|kodot|hiba|hibat|teljes|kovetkezo"
    r"|lepes|lepest|feladat|feladatot|jovahagyott|ellenorzott|(?:le)?futtas\w*|folytas\w*|kezd\w*|indul\w*|indits\w*"
    r"|csinald|csinaljam|ajanlott|javasolt)")
_PROCEED_CHOICE = re.compile(r"^(?:yes|go|proceed|continue|start|run|implement|build|test|fix|commit"
                             r"|igen|mehet|folytasd|indulhat|inditsd|futtasd|csinald|epitsd|javitsd|commitold)\b")
#: The other options of a plain go-ahead, whole: "No, use the other one" is a second way to go on.
_DECLINE = re.compile(r"(?:no|not now|not yet|later|wait|nem|ne|most ne|meg ne|kesobb|varj|varjunk)[.!]?")


def _asks_only_for_work(text: str) -> bool:
    """Every asking sentence is made of the closed vocabulary, and one names an act of it."""
    asked = [s for s in re.split(r"(?<=[.!?])\s+|\n+", fold(text)) if s.rstrip().endswith("?")]
    words = [re.findall(r"\w+", s) for s in asked]
    return (any(_PROCEED_ACT.fullmatch(w) for ws in words for w in ws)
            and all(_PROCEED_ACT.fullmatch(w) or _PROCEED_WORD.fullmatch(w) for ws in words for w in ws))


#: What the text AROUND the asking sentence must not name: the work itself could be about it ("the new
#: price list is planned. Shall I implement it?"). Owner, 2026-12-28: strategy, prices, taste and outward
#: steps stay with him. Word starts, on folded text, a prefix allowed ("redesign", "bearazom"). A hit only
#: ever sends the question to the owner, so a word too many is cheap and a missing one is not.
_RESERVED_TOPIC = re.compile(
    r"(?<!\w)(?:re|be|at|meg|ki|le|fel|el|ujra)?(?:"
    # direction and money
    r"strateg|roadmap|priorit|direction|positioning|pric(?:e|ing)|discount|budget|costs?\b|fees?\b|quot(?:e|ation)|offer|paid"
    r"|utemterv|irany|ar(?:a|at|ak|akat|on|ra|rol|ral|ban|aval)?\b|ar(?:az|emel|valt|csokk|szint|tabla|lista|kepz|ajanl)"
    r"|kedvezm|koltseg|dij|ajanlat|forint|euros?\b|dollar"
    # contracts, people, rights, security
    r"|contract|legal|law\b|licen[cs]|gdpr|privacy|personal|people|persons?\b|teams?\b|employee|staff|client|customer|partner"
    r"|supplier|colleague|users?\b|security|permission|access|rights?\b|role|only you|you (?:need|have) to|risk|gates?\b|guard"
    r"|szerzod|jog|licenc|szemely|ember|csapat|munkatars|ugyfel|vevo|beszallit|kolleg|felhasznalo"
    r"|biztonsag|enged|hozzafer|szerep|csak te|neked kell|kockazat"
    # looks and wording
    r"|design|look(?:s|ing)?\b|layout|colou?r|logo|brand|covers?\b|titles?\b|wording|copy\b|text|visual|screenshot|screen|theme"
    r"|kinezet|dizajn|arculat|szin|borito|cim|szoveg|kepernyo|megjelen"
    # live data, what cannot be taken back, and going round a check
    r"|live\b|migrat|database|irrevers|undo|restart|remov|discard|drop|clean|prune|overwrit|revert|rebas|reset|merg|squash"
    r"|amend|rewrit|disabl|skip|bypass|ignor|turn\w* off|without|no-verify|forc|stop|kill|shut|backup"
    r"|adatbazis|visszavon|visszafordit|visszaallit|indit\w* ujra|tavolit|ulir|allit\w* le|leallit|dob|takarit|kapcsol"
    r"|hagy|kerul|tilt|nelkul|osszevon|mentes)"
    r"|[$€£]|\d\s?(?:ft|huf|eur|usd)\b")


def plain_go_ahead(answer: "Answer", question: "Question", kind: str, never: Iterable[str] = (),
                   allowed: Iterable[str] = ()) -> bool:
    """Whether this is a go-ahead for in-project work that the delegation alone may give (owner,
    2026-12-28). The model has to say so and the text has to agree: it asks for nothing but such work,
    every other option declines, and nothing in the text names an outward act or a reserved topic. No
    negation is honoured: "nothing blocks us, send it and go on?" names sending."""
    others = [o for o in question.options if o != answer.choice]
    if kind != KIND_ASK or not answer.proceed or question.multi or not others:
        return False
    if answer.outward or not all(_DECLINE.fullmatch(_bare(o)) for o in others):
        return False
    if not _PROCEED_CHOICE.match(_bare(answer.choice)) or not _asks_only_for_work(question.text):
        return False
    if not all(_PROCEED_ACT.fullmatch(w) or _PROCEED_WORD.fullmatch(w) for w in re.findall(r"\w+", _bare(answer.choice))):
        return False
    whole = f"{question.text}\n{answer.choice}"
    if _RESERVED_TOPIC.search(fold(whole)) or _OUTWARD_TOO.search(fold(whole)) or _is_owner_decision(whole):
        return False
    return not set(outward_hits([whole], never)) - set(allowed)


def delegation_only(answer: "Answer", question: "Question", kind: str = "", never: Iterable[str] = (),
                    allowed: Iterable[str] = ()) -> Optional[str]:
    """The exclusion reason when every checked reference is the standing delegation, else None."""
    ok = [r for r in answer.references if r.checked]
    if not ok or not all(r.delegation for r in ok):
        return None
    if _ENDER.search(question.text or "") or plain_go_ahead(answer, question, kind, never, allowed):
        return None
    return DELEGATION_ONLY


def citation_view(ref: Dict[str, Any], cwd: str, shown_path: Callable[[str, str], str],
                  around: int = 3) -> Dict[str, Any]:
    """One stored reference as the relay board shows it: its class, its verdict, and — read now,
    never stored or logged — the line it sits on and the lines around it (design D3)."""
    kind = _text(ref.get("kind")) or "file"
    path = _text(ref.get("path"))
    quote = str(ref.get("quote") or "")
    out: Dict[str, Any] = {
        "kind": kind, "quote": quote, "path": None,
        "source": source_class(kind, path, bool(ref.get("decision")), bool(ref.get("delegation"))),
        "decision": bool(ref.get("decision")),
        "delegation": bool(ref.get("delegation")),
        "dated": ref.get("dated") if isinstance(ref.get("dated"), (int, float)) else None,
        "dated_by": _text(ref.get("dated_by")),
        "checked": ref.get("checked") if isinstance(ref.get("checked"), bool) else None,
        "check_reason": _text(ref.get("reason")),
        "in_tree": False, "line": None, "end": None, "first": None, "context": [], "locate_note": "",
    }
    out["level"] = level_of(out["source"])
    if kind == "operator" or not path:
        return out
    target = _resolve(path, cwd)
    out["path"] = shown_path(str(target), cwd)
    root = os.path.realpath(cwd) if cwd else ""
    real = os.path.realpath(str(target))
    out["in_tree"] = bool(root) and real.startswith(root.rstrip("/") + "/")
    try:
        if not target.is_file():
            out["locate_note"] = "the file is not there any more"
            return out
        if target.stat().st_size > MAX_FILE_BYTES:
            out["locate_note"] = "the file is too large to show"
            return out
        text = target.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        logger.debug("citation: file unreadable (%s)", type(exc).__name__)
        out["locate_note"] = "the file could not be read"
        return out
    found = locate_quote(text, quote, around)
    if found is None:
        out["locate_note"] = "the file no longer holds this quote"
        return out
    out.update(line=found.line, end=found.end, first=found.first, context=found.context)
    return out


# --------------------------------------------------------------------------- #
# the whole decision
# --------------------------------------------------------------------------- #

@dataclass
class Decision:
    answers: Dict[str, Answer]
    refused: Dict[str, str]
    method: str                   # "fork" | "fallback" | "none"
    notes: List[str] = field(default_factory=list)
    usage: Dict[str, Any] = field(default_factory=dict)
    launch: str = ""
    #: Questions without an answer whose sources settle or contradict a part of them.
    narrow: Dict[str, Answer] = field(default_factory=dict)


def decide(envelope: Dict[str, Any], *, kind: str, session_id: str, cwd: str, asked_at: float,
           get: Getter = local_config.get,
           kb: Callable[[Sequence[Question], str], Tuple[List[Dict[str, str]], str]] = kb_candidates,
           launch_of: Callable[[str, Optional[Path]], Optional[Launch]] = session_launch,
           transcript: Callable[[str], Optional[Path]] = transcript_of,
           runner: Callable[..., Tuple[Optional[str], str]] = run_bounded,
           written: Callable[[str], List[str]] = lambda sid: own_written_answers(sid)) -> Decision:
    """Look it up, fork, check. Never raises: a failure is a Decision with no answers."""
    questions = questions_of(envelope)
    if not questions:
        return Decision({}, {}, "none", ["no questions in the envelope"])
    notes: List[str] = []
    hits, kb_note = kb(questions, cwd)
    notes.append(kb_note)
    path = transcript(session_id) if session_id else None
    launch = launch_of(session_id, path) if path else None
    taught = taught_rules(cwd)
    locations = decision_locations(cwd, [*extra_paths(get), *[p for p, _ in taught]])
    bound = decide_timeout_s(get)
    if launch is not None:
        method = "fork"
        is_agy = getattr(launch, "harness", "claude") == "agy"
        prompt = build_prompt(kind, questions, hits, locations, conversation=not is_agy,
                              allowed=allow_families(get), standing=standing_decisions(get),
                              taught=taught)
        if is_agy:
            # The person's own lines first, however long ago: they are what an answer may quote, and the
            # recent turns alone lose them (measured 2026-12-28: 836 characters of a long session, without
            # the one line that settled the question).
            said = [t for t, _ in operator_turns_dated(path, asked_at, written(session_id))]
            kept: List[str] = []
            for text in reversed(said):
                room = AGY_OPERATOR_CHARS - sum(map(len, kept))
                if len(text) > room and kept:
                    break
                kept.insert(0, text[-room:])
            if kept:
                prompt += "\n\nWhat the operator typed in this session, oldest first:\n" + "\n---\n".join(kept)
            recent = _agy_recent_context(path)
            if recent:
                prompt += "\n\nRecent conversation turns from this session:\n" + recent
        if is_agy:
            # An `agy` session cannot be forked, so this is a clean call with the conversation in
            # the prompt, and it need not run on the session's own model. It runs where a verdict
            # belongs (`model-routing`): measured 2026-12-28, the first decision ever made for an
            # `agy` session ran on its own model and did not finish in 45 s.
            launch = Launch(argv=[], env={}, unset=(), provider="anthropic", model=fallback_model(get),
                            source="verdict")
        out, reason = runner(fallback_argv(launch.model) if is_agy else fork_argv(launch, session_id), prompt,
                             cwd=cwd, env=launch.env, unset=launch.unset, timeout=bound)
        notes.append(f"fork on {launch.describe()}: {reason}")
    else:
        method = "fallback"
        notes.append("fallback: sources-only (" + ("no transcript" if path is None else
                                                    "the session's provider could not be placed") + ")")
        prompt = build_prompt(kind, questions, hits, locations, conversation=False,
                              allowed=allow_families(get), standing=standing_decisions(get),
                              taught=taught)
        out, reason = runner(fallback_argv(fallback_model(get)), prompt, cwd=cwd, env={}, unset=(),
                             timeout=bound)
        notes.append(f"fallback: {reason}")
    if out is None:
        return Decision({}, {q.key: reason for q in questions}, method, notes,
                        launch=launch.describe() if launch else "")
    text, usage = result_text(out)
    answers, refused = parse_decision(text, questions, kind)
    narrow = parse_narrow(text, questions, kind)
    dated = operator_turns_dated(path, asked_at, written(session_id)) if method == "fork" else []
    turns, times = [t for t, _ in dated], [ts for _, ts in dated]
    standing = standing_decisions(get)
    for a in [*answers.values(), *narrow.values()]:
        check_references(a, turns, cwd, times, dating=True)
        mark_delegation(a, standing, cwd)
    logger.info("auto answer [%s]: %s — %d answered, %d refused (%s)", (session_id or "?")[:8], method,
                len(answers), len(refused), "; ".join(sorted(set(refused.values()))) or "-")
    return Decision(answers, refused, method, notes, usage, launch.describe() if launch else "", narrow)
