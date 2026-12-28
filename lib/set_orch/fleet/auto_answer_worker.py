"""The decider's outbound and its worker — `set-auto-answer` (fleet-auto-answer, group 3).

The relay runs `set-auto-answer` as its outbound. With the switch off it is a pipe to
the operator's real outbound (`auto_answer.forward_command`), byte for byte. With the
switch on it hands the envelope to a DETACHED worker and returns at once (D2): the relay
records its waiting state only after its outbound exits, so a model call inside that
exit would hide the waiting agent from the fleet.

The worker decides (bounded), writes a pending record, forwards the question WITH the
proposal (D4), and — only for an allowed answer — writes it after the window unless a
human answer arrived first or the proposal was cancelled (D7: an exclusive create, never
an overwrite). It keeps watching until the question ends, so the decision log records the
operator's own answer next to the proposal: that pair is the live accuracy (D14).

What is stored, and where (D9): the pending record beside the relay's answer store, and
one decision-log record per question under `~/.local/share/set-core/auto-answer/`, mode
600. Both hold question text; neither is ever written into a repository, and the log
lines of this module carry ids, counts, tiers and outcomes only.
"""

from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from .. import local_config
from . import auto_answer as aa
from . import question_relay as qr

logger = logging.getLogger(__name__)

Getter = Callable[..., Any]

POLL_S = 1.0
#: Decide a question already posted, without posting it again (fleet-relay-backfill D5).
ENV_NO_FORWARD = "SET_RELAY_NO_FORWARD"
#: The call was open in front of the owner before this run (a pull-in): it is not pushed back.
ENV_SHOWN = "SET_RELAY_ALREADY_SHOWN"
PENDING_RETENTION_S = qr.ANSWER_RETENTION_S
RECORD_WAIT_S = 15.0          # how long to wait for the relay's waiting record to appear
EXCERPT_CHARS = 140

OUT_WRITTEN = "written"
OUT_EXCLUDED = aa.OUTCOME_EXCLUDED
OUT_BELOW_BAR = aa.OUTCOME_BELOW_BAR
OUT_CANCELLED = "cancelled"
OUT_OVERTAKEN = "overtaken"
OUT_NO_DECISION = "no-decision"
OUT_RELEASED = "released"         # the question ended with no answer this worker saw
OUT_FORWARD_FAILED = "forward-failed"
OUT_CLOSED = "closed"             # a finished turn with nothing worth doing: left idle, not posted
OUT_HELD = "held"                 # allowed, but another question of the same call is not
OUT_NARROWED = "narrowed"         # pushed back to the agent with sources; the owner was not asked
OUT_DEFERRED = "deferred"         # owner away: parked for them, the agent works on something else
OUT_OFF = "off"                   # the decider did not read it: the auto-answer is off (B-323)


# --------------------------------------------------------------------------- #
# where things live
# --------------------------------------------------------------------------- #

def log_path() -> Path:
    return aa.decision_log_path()


def pending_dir(base: Path) -> Path:
    return base / "auto-answer"


def pending_path(base: Path, cid: str) -> Path:
    return pending_dir(base) / f"{qr._safe_id(cid)}.json"


def _private_write(path: Path, data: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(path.parent, 0o700)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".tmp-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=1)
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def read_pending(base: Path, cid: str) -> Optional[Dict[str, Any]]:
    try:
        data = json.loads(pending_path(base, cid).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def list_pending(base: Optional[Path] = None) -> List[Dict[str, Any]]:
    folder = pending_dir(base or qr.state_dir())
    out = []
    for path in sorted(folder.glob("*.json")) if folder.is_dir() else []:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict):
            out.append(data)
    return out


def cancel(cid: str, base: Optional[Path] = None) -> bool:
    """Mark a pending proposal cancelled. The worker re-reads it before writing (D7)."""
    base = base or qr.state_dir()
    record = read_pending(base, cid)
    if record is None or record.get("state") != "proposed":
        return False
    record["cancelled"] = True
    record["cancelled_at"] = time.time()
    _private_write(pending_path(base, cid), record)
    logger.info("auto answer [%s]: cancelled from the fleet", qr._safe_id(cid)[-12:])
    return True


def prune_pending(base: Path, now: float) -> int:
    folder = pending_dir(base)
    removed = 0
    for path in [*folder.glob("*.json"), *folder.glob("narrowed/*")] if folder.is_dir() else []:
        try:
            if now - path.stat().st_mtime > PENDING_RETENTION_S:
                path.unlink()
                removed += 1
        except OSError:
            continue
    return removed


def append_log(records: List[Dict[str, Any]], *, get: Getter = local_config.get,
               path: Optional[Path] = None, now: Optional[float] = None) -> None:
    """Append, then drop records older than `auto_answer.log_days`. Owner-only, always."""
    path = path or log_path()
    now = time.time() if now is None else now
    path.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(path.parent, 0o700)
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    with os.fdopen(fd, "a", encoding="utf-8") as handle:
        for r in records:
            handle.write(json.dumps(r, ensure_ascii=False) + "\n")
    os.chmod(path, 0o600)
    horizon = now - aa.log_days(get) * 86400
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return
    kept = []
    for line in lines:
        try:
            ts = float(json.loads(line).get("ts", now))
        except (ValueError, AttributeError, TypeError):
            continue
        if ts >= horizon:
            kept.append(line)
    if len(kept) != len(lines):
        fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".tmp-")
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write("".join(l + "\n" for l in kept))
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
        logger.info("auto answer: pruned %d decision-log record(s)", len(lines) - len(kept))


def read_log(limit: int = 50, path: Optional[Path] = None) -> List[Dict[str, Any]]:
    """The newest records first. Read on request, never cached (D13)."""
    path = path or log_path()
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    out = []
    for line in reversed(lines):
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
        if len(out) >= limit:
            break
    return out


# --------------------------------------------------------------------------- #
# what the fleet reads (task 4.1)
# --------------------------------------------------------------------------- #

def set_enabled(enabled: bool) -> None:
    local_config.set_value(aa.KEY_ENABLED, bool(enabled))
    logger.info("auto answer: switch %s", "on" if enabled else "off")


def wired(get: Getter = local_config.get) -> bool:
    """Whether the relay's outbound IS this decider — without it the switch does nothing."""
    command = aa._text(get(qr.KEY_COMMAND))
    first = command.split()[0] if command else ""
    return os.path.basename(first) == "set-auto-answer"


def pending_view(now: float, base: Optional[Path] = None) -> List[Dict[str, Any]]:
    """The live proposals: what will be written, when, from which checked sources."""
    out = []
    for rec in list_pending(base):
        if rec.get("state") != "proposed" or rec.get("cancelled"):
            continue
        write_at = rec.get("write_at")
        for q in rec.get("questions") or []:
            if q.get("outcome") != aa.OUTCOME_ALLOWED:
                continue
            out.append({
                "id": rec.get("id"), "key": q.get("key"), "session_id": rec.get("session_id"),
                "agent": rec.get("source"), "project": rec.get("project"), "kind": rec.get("kind"),
                "question": q.get("question"), "choice": q.get("choice"), "tier": q.get("tier"),
                "confidence": q.get("confidence"),
                # Shown as the channel shows them: relative to the tree, never a home path
                # (seen on the running screen: the fork had cited an absolute path).
                "references": [{**r, **({"path": _shown_path(str(r["path"]), str(rec.get("cwd") or ""))}
                                        if r.get("path") else {})}
                               for r in q.get("references") or [] if r.get("checked")],
                "seconds_left": max(0.0, write_at - now) if isinstance(write_at, (int, float)) else None,
            })
    return out


def send_proposal(call_id: str, base: Optional[Path] = None) -> Optional[str]:
    """Send the decider's proposal as the OPERATOR's answer, now. None on success, else why not.

    Asked for by the owner (2026-11-24): an excluded or below-bar proposal is often right, and
    the one-click way to say so was missing. This is the person answering — through the same
    answer file the chat bridge and the fleet's own answer box write — so the exclusion, the
    bar and the window do not apply: they govern what the DECIDER may write on its own. The
    worker sees the answer like any human one and logs it as the operator's (`overtaken`).
    """
    base = base or qr.state_dir()
    rec = read_pending(base, call_id)
    if rec is None:
        return "no proposal is recorded for that question"
    if rec.get("state") == "done":
        return "the proposal was already written"
    questions = rec.get("questions") or []
    if len(questions) != 1:
        return "the agent asked several questions at once; answer them in its terminal"
    choice = questions[0].get("choice")
    if not isinstance(choice, str) or not choice.strip():
        return "the decider made no proposal for this question"
    session_id = str(rec.get("session_id") or "")
    record = qr.waiting_record(session_id, base)
    if not record or record.get("id") != call_id:
        return "the question is no longer waiting on the relay"
    why = qr.deliver_answer(session_id, choice, base, call_id=call_id)
    if why is None:
        logger.info("auto answer [%s]: the operator sent the proposal from the fleet", qr._safe_id(call_id)[-12:])
    return why


def verdict_view(now: float, base: Optional[Path] = None) -> Dict[str, Dict[str, Any]]:
    """The decider's verdict per relayed call, for the relay's waiting list.

    Asked for by the owner (2026-11-24): four questions sat on the relay panel with no sign
    that the decider had looked at them — it had (two excluded, one abstained), and nothing
    on the screen said so. One entry per call id: the first question's outcome, the proposal,
    and the countdown only while an allowed proposal is still due to be written.
    """
    out: Dict[str, Dict[str, Any]] = {}
    for rec in list_pending(base):
        qs = rec.get("questions") or []
        if not qs or not rec.get("id"):
            continue
        q = next((x for x in qs if x.get("outcome") == aa.OUTCOME_ALLOWED), qs[0])
        write_at = rec.get("write_at")
        due = (rec.get("state") == "proposed" and not rec.get("cancelled")
               and q.get("outcome") == aa.OUTCOME_ALLOWED and isinstance(write_at, (int, float)))
        out[str(rec["id"])] = {
            "state": "cancelled" if rec.get("cancelled") else rec.get("state"),
            "outcome": q.get("outcome"), "reason": q.get("reason") or "",
            "choice": q.get("choice"), "tier": q.get("tier"),
            "seconds_left": max(0.0, write_at - now) if due else None,
        }
    return out


def status(get: Getter = local_config.get, base: Optional[Path] = None,
           now: Optional[float] = None) -> Dict[str, Any]:
    now = time.time() if now is None else now
    pending = pending_view(now, base)
    # The relay's current outbound, so the "not wired" hint can name it — or say there is
    # none to keep (B-236). Local config shown on a local screen; never logged.
    return {"enabled": aa.enabled(get), "mode": qr.mode(get), "away": aa.away_state(get, now),
            "wired": wired(get), "forward": bool(aa.forward_command(get)),
            "off_agents": aa.off_agents(get),
            "relay_command": aa._text(get(qr.KEY_COMMAND)),
            "window_s": aa.window_s(aa.desk_getter(get)), "likely_min": aa.likely_min(get),
            "pending": pending, "pending_count": len(pending)}


# --------------------------------------------------------------------------- #
# the proposal, as the operator reads it
# --------------------------------------------------------------------------- #

def _shown_path(path: str, cwd: str) -> str:
    """A source path as it may appear in a channel: relative to the tree, never a home path."""
    p = os.path.expanduser(path)
    if cwd and os.path.isabs(p) and (p == cwd or p.startswith(cwd.rstrip("/") + "/")):
        return os.path.relpath(p, cwd)
    if os.path.isabs(p):
        home = str(Path.home())
        return "~/" + os.path.relpath(p, home) if p.startswith(home + "/") else os.path.basename(p)
    return path


def _shown_source(r: aa.Reference, cwd: str, chars: int, operator: str) -> str:
    quote = aa.normalise(r.quote)
    quote = quote if len(quote) <= chars else quote[:chars - 1] + "…"
    return f"{operator if r.kind == 'operator' else _shown_path(r.path, cwd)}: “{quote}”"


def source_line(answer: aa.Answer, cwd: str) -> str:
    checked = [r for r in answer.references if r.checked]
    if not checked:
        return "no checked source"
    more = f" (+{len(checked) - 1} more)" if len(checked) > 1 else ""
    return _shown_source(checked[0], cwd, EXCERPT_CHARS, "your words") + more


def proposal_text(answer: aa.Answer, cwd: str, *, write_at: Optional[float], reason: str = "") -> str:
    tier = answer.tier if answer.tier != aa.TIER_LIKELY else f"likely {answer.confidence:.2f}"
    src = source_line(answer, cwd)
    if write_at is not None:
        when = datetime.fromtimestamp(write_at).strftime("%H:%M:%S")
        return (f"\n\n🤖 Auto-answer: «{answer.choice}» — {tier}; {src}. "
                f"Written at {when} unless you answer first.")
    return f"\n\n🤖 Recommendation (not written automatically — {reason}): «{answer.choice}» — {tier}; {src}."


#: Who decides a forwarded question (auto-answer-owner-marker): carried as
#: `auto_answer.status` on each envelope entry.
STATUS_AUTO = "auto"
STATUS_OWNER = "owner"
HEADLINE_REASON_CHARS = 140


def away_line(defer_at: float) -> str:
    """auto-answer-owner-away: the second line of a question that will be deferred."""
    when = datetime.fromtimestamp(defer_at).strftime("%H:%M")
    return (f"🌙 Owner away — unless you answer by {when}, the agent is told to park this "
            f"for you and work on something else toward its goal\n\n")


def headline(mine: bool, write_at: Optional[float], reason: str, answer: Optional[aa.Answer]) -> str:
    """The first line of a forwarded question: whether the operator must decide it."""
    if mine and write_at is not None and answer is not None:
        when = datetime.fromtimestamp(write_at).strftime("%H:%M")
        return f"🤖 AUTO — «{answer.choice}» will be answered at {when} unless you answer first\n\n"
    why = aa.normalise(reason or "no decision")
    why = why if len(why) <= HEADLINE_REASON_CHARS else why[:HEADLINE_REASON_CHARS - 1] + "…"
    return f"🔴 YOU DECIDE — the auto-answer will not answer this ({why})\n\n"


# --------------------------------------------------------------------------- #
# the outbound entry point (task 3.1)
# --------------------------------------------------------------------------- #

Runner = Callable[..., int]


def _record_unread(payload: str, relay_vars: Dict[str, str], why: str) -> None:
    """Keep a question the decider will not read, so the board can still show it (B-323).

    The board reads a call's text and options only from this record. On the switch-off path
    nothing wrote one, so a question waiting on the owner showed on the board as "the decider
    has no record of this call" — no text, no buttons — and could be answered only at a terminal
    (measured 2026-12-05, relay-6e754a4f-d359df9a). The record carries no verdict: outcome `off`.
    A permission prompt is left out: the board answers it with its own Allow / Deny buttons."""
    kind = relay_vars.get(qr.ENV_KIND) or aa.KIND_ASK
    if kind == aa.KIND_PERMISSION:
        return
    try:
        envelope = json.loads(payload)
        questions = aa.questions_of(envelope) if isinstance(envelope, dict) else []
        first = (envelope.get("questions") or [{}])[0] if questions else {}
        cid = str(first.get("id") or "")
        store = str(first.get("valasz_tar") or "")
        if not questions or not cid or not store:
            return  # the relay always names its answer store; without one there is no board to feed
        base = Path(store).parent
        cwd = relay_vars.get(qr.ENV_CWD) or ""
        _private_write(pending_path(base, cid), {
            "id": cid, "session_id": relay_vars.get(qr.ENV_SESSION) or "", "kind": kind,
            "source": str(first.get("source") or ""),
            "project": os.path.basename(cwd.rstrip("/")) if cwd else "", "cwd": cwd,
            "created": time.time(), "write_at": None, "state": "forwarded", "cancelled": False,
            "method": OUT_OFF, "defer_at": None,
            "questions": [{"key": q.key, "question": q.text, "options": q.options, "multi": q.multi,
                           "outcome": OUT_OFF, "reason": why} for q in questions],
        })
        logger.info("auto answer [%s]: %s — question kept for the board, not decided",
                    qr._safe_id(cid)[-12:], why)
    except (ValueError, OSError, AttributeError) as exc:
        logger.warning("auto answer: the off-path record was not written (%s)", type(exc).__name__)


def outbound(payload: str, *, get: Getter = local_config.get, environ: Optional[Dict[str, str]] = None,
             run: Runner = qr._run_command, spawn: Optional[Callable[[str, Dict[str, str]], None]] = None,
             opted_out: Optional[Callable[[str], Optional[str]]] = None) -> int:
    """What `set-auto-answer` does with one envelope. Returns its exit code."""
    get = aa.desk_getter(get)
    environ = dict(os.environ if environ is None else environ)
    forward = aa.forward_command(get)
    relay_vars = {k: environ.get(k, "") for k in (qr.ENV_KIND, qr.ENV_SESSION, qr.ENV_CWD)}
    off_here = None
    if aa.enabled(get):
        # One agent's opt-out takes the switch-off path for that agent only
        # (fleet-auto-answer-session-off D2): the channel sees what it sees with the switch off.
        off_here = (opted_out or (lambda sid: aa.agent_off(sid, get)))(relay_vars.get(qr.ENV_SESSION) or "")
        if off_here:
            logger.info("auto answer: off for this agent (%s) — forwarding unchanged",
                        off_here if off_here.startswith("label:") else off_here[:16])
    if not aa.enabled(get) or off_here:
        _record_unread(payload, relay_vars, "the auto-answer is off for this agent" if off_here
                       else "the auto-answer is off")
        if not forward:
            logger.warning("auto answer: off and %s is not set; nothing to forward to", aa.KEY_FORWARD)
            return 1
        code = run(forward, payload, env={k: v for k, v in relay_vars.items() if v})
        logger.info("auto answer: off — forwarded unchanged (exit %s)", code)
        return code
    try:
        envelope = json.loads(payload)
        ok = isinstance(envelope, dict) and bool(aa.questions_of(envelope))
    except ValueError:
        ok = False
    if not ok:
        logger.warning("auto answer: the envelope carries no question; forwarded unchanged")
        return run(forward, payload, env={k: v for k, v in relay_vars.items() if v}) if forward else 1
    (spawn or spawn_worker)(payload, relay_vars)
    logger.info("auto answer: worker started for kind %s", relay_vars.get(qr.ENV_KIND) or "?")
    return 0


def spawn_worker(payload: str, relay_vars: Dict[str, str]) -> None:
    """A detached worker: its own session, the envelope on stdin, nothing tied to the relay."""
    exe = Path(__file__).resolve().parents[3] / "bin" / "set-auto-answer"
    argv = [str(exe), "--worker"] if exe.is_file() else [sys.executable, "-m", "set_orch.fleet.auto_answer_worker", "--worker"]
    env = {**os.environ, **relay_vars}
    proc = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            env=env, text=True, start_new_session=True, close_fds=True)
    assert proc.stdin is not None
    proc.stdin.write(payload)
    proc.stdin.close()


# --------------------------------------------------------------------------- #
# the worker (tasks 3.2, 3.3, 3.4)
# --------------------------------------------------------------------------- #

@dataclass
class World:
    """Everything the worker touches that a test replaces."""
    get: Getter = local_config.get
    decide: Callable[..., aa.Decision] = aa.decide
    run: Runner = qr._run_command
    wall: Callable[[], float] = time.time
    sleep: Callable[[float], None] = time.sleep
    log: Optional[Path] = None
    lead_of: Callable[[str], Optional[Dict[str, str]]] = lambda session_id: lead_of(session_id)
    spoke_since: Callable[[str, float, float], bool] = lambda sid, since, now: spoke_since(sid, since, now)


#: The `by` an answer file carries when the decider wrote it (B-246).
AUTO_WRITER = "auto-answer"


def _scrub_home_paths(text: str) -> str:
    """Remove local home directory paths and their Claude project-slug form from provenance text."""
    home = str(Path.home()).rstrip("/")
    if not home:
        return text
    out = text.replace(home, "~")
    slug_prefix = re.sub(r"[^A-Za-z0-9-]", "-", home)
    if slug_prefix:
        out = out.replace(slug_prefix, "~")
    return out


def _answer_reason(answer: aa.Answer, cwd: str) -> str:
    """Short provenance reason written into the answer file so the asking session sees why
    the decider chose it and never mistakes it for the owner's own decision (B-362).

    Puts tier and source first so truncation never hides the source, labels the model's
    note as rationale (not an instruction), and scrubs home paths and username slugs."""
    tier = f"{answer.tier} {answer.confidence:.2f}" if answer.tier == aa.TIER_LIKELY else answer.tier
    src = source_line(answer, cwd)
    note = " ".join((answer.note or "").split())
    parts = [tier]
    if src:
        parts.append(src)
    if note:
        parts.append(f"rationale: {note}")
    return _scrub_home_paths("; ".join(parts))


def _write_answer(answer_dir: Path, cid: str, key: str, text: str, *, reason: str = "") -> bool:
    """Create the answer file only if none exists: a link, never a rename over it (D7)."""
    target = qr.answer_file(answer_dir, cid, key)
    answer_dir.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(answer_dir), prefix=".auto-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            # B-246 / B-362: the writer and reason are named, so the asking session sees
            # who answered and why instead of treating it as the owner's own word.
            payload: Dict[str, Any] = {"valasz": text, "by": AUTO_WRITER}
            if reason:
                payload["reason"] = reason
            json.dump(payload, handle, ensure_ascii=False)
        os.link(tmp, target)
        return True
    except FileExistsError:
        return False
    finally:
        Path(tmp).unlink(missing_ok=True)


def _read_one(path: Path) -> Optional[str]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    value = data.get("valasz") if isinstance(data, dict) else None
    return value.strip() if isinstance(value, str) and value.strip() else None


def lead_of(session_id: str) -> Optional[Dict[str, str]]:
    """The live agent that started this one: `{session_id, label, cwd}`, or None.

    A desk's "starter" is only who woke it last, so a desk has none. Read from the work view, which
    already resolves a recorded requester to the agent that runs now.
    """
    from .ask_cli import _http
    status, body = _http("GET", "/api/fleet/work", None, 10.0)
    if status != 200 or not isinstance(body, dict):
        logger.info("auto answer: the asker's lead could not be read (status %s)", status)
        return None
    agents = {a.get("pid"): a for g in body.get("groups") or [] for a in g.get("agents") or []}
    own = next((a for a in agents.values() if a.get("session_id") == session_id), None)
    if own is None or own.get("desk"):
        return None
    lead = agents.get((own.get("started_by") or {}).get("pid"))
    if lead is None or not lead.get("session_id") or lead is own or lead.get("desk"):
        return None
    return {"session_id": str(lead["session_id"]), "label": str(lead.get("label") or lead.get("name") or ""),
            "cwd": str(lead.get("cwd") or "")}


def _ask_the_lead(w: "World", decision: aa.Decision, envelope: Dict[str, Any], session_id: str, cwd: str,
                  asked_at: float, label: str) -> aa.Decision:
    """A second reading of the same question, from the conversation of the agent that gave the work.

    The person told the lead what the worker was never told. The lead itself is not interrupted: the
    reading is a fork of its session. It may only repeat the person: an answer counts when it quotes
    a line the person typed there, and nothing else the lead knows or believes is carried over. A lead
    in another project is not read, because that project's rules and words do not belong here.
    Whatever goes wrong leaves the first decision.
    """
    try:
        lead = w.lead_of(session_id)
        if lead is None or not lead["cwd"]:
            return decision  # a session can only be forked from its own directory
        if not _same_project(cwd, lead["cwd"]):
            logger.info("auto answer [%s]: its lead works in another project; not read", label)
            return decision
        if aa.agent_off(lead["session_id"], w.get):
            logger.info("auto answer [%s]: its lead is switched off for automatic answers; not read", label)
            return decision
        second = w.decide(envelope, kind=aa.KIND_ASK, session_id=lead["session_id"], cwd=lead["cwd"],
                          asked_at=asked_at, get=w.get)
    except Exception as exc:
        logger.warning("auto answer [%s]: the lead could not be consulted (%s)", label, type(exc).__name__)
        return decision
    answers = {}
    for key, answer in second.answers.items():
        said = [r for r in answer.references if r.kind == "operator" and r.checked]
        # The model must itself call it decided: a line that only stands near its guess decides nothing.
        if said and answer.claimed_tier == aa.TIER_DECIDED:
            answer.references = said
            answer.note = f"from the conversation of its lead, {lead['label']}. {answer.note or ''}".strip()
            answers[key] = answer
    logger.info("auto answer [%s]: read from its lead's conversation — %d answered, %d of them in the person's words",
                label, len(second.answers), len(answers))
    if second.method != "fork" or not answers:
        decision.notes.append("the lead's conversation does not settle it either")
        return decision
    # The first reading's outward flags hold for the second one too, and so do the sources it named.
    flagged = {k for k, a in [*decision.answers.items(), *decision.narrow.items()] if a.outward}
    for key in flagged & set(answers):
        answers[key].outward = True
    second.answers = answers
    second.narrow = {**{k: a for k, a in decision.answers.items() if k not in answers}, **decision.narrow}
    second.notes = [*decision.notes, f"read from the lead ({lead['label']})", *second.notes]
    return second


def _same_project(one: str, other: str) -> bool:
    """Two directories of one repository, worktrees included. Unknown is no."""
    a, b = ({p.resolve() for p in aa._project_roots(d)} for d in (one, other))
    return bool(a & b)


def spoke_since(session_id: str, since: float, now: float) -> bool:
    """Whether the owner typed or answered anything in the session after `since`. Unknown is no."""
    turns = aa.operator_turns_dated(aa.transcript_of(session_id), now, aa.own_written_answers(session_id))
    return any(at > since for _, at in turns)


def _may_narrow(w: "World", base: Path, session_id: str, label: str) -> bool:
    """Take the session's one push-back, or refuse it (design D3).

    A second one needs the owner's word since the first. The re-asked call has a new id and often new
    words, so the mark is the session's. It is written first: a push-back that cannot be remembered
    could repeat for ever."""
    sid = qr._safe_id(session_id)
    if not sid:
        return False
    mark = pending_dir(base) / "narrowed" / sid
    now = w.wall()
    try:
        if mark.exists() and not w.spoke_since(session_id, float(mark.read_text(encoding="utf-8")), now):
            logger.info("auto answer [%s]: pushed back once already and the owner has not spoken since", label)
            return False
        mark.parent.mkdir(parents=True, exist_ok=True)
        mark.write_text(str(now), encoding="utf-8")
        return True
    except Exception as exc:  # the question has to reach the owner whatever went wrong here
        logger.warning("auto answer [%s]: the push-back could not be recorded (%s); none is made", label,
                       type(exc).__name__)
        return False


def _narrow_texts(questions: List[aa.Question], decision: aa.Decision, allowed: List[str], cwd: str,
                  get: Getter) -> Dict[str, str]:
    """The push-back per question, or {} when no question has a source to show."""
    points: Dict[str, aa.Answer] = {}
    owners = set()
    for q in questions:
        read = decision.answers.get(q.key) or decision.narrow.get(q.key)
        # An allowed one too: a taught yes to an outward step is written alone, not pushed back.
        if aa.narrow_refusal(q, bool(read and read.outward), aa.never_patterns(get), aa.allow_families(get)):
            owners.add(q.key)
            continue
        # An answer that may not be given still names its sources ("where do we keep the secret?").
        point = read
        if point is not None and aa.narrow_sources(point):
            points[q.key] = point
    if not points:
        return {}
    out = {}
    for q in questions:
        point = points.get(q.key)
        shown = [_shown_source(replace(r, quote=r.context), cwd, aa.CONTEXT_CHARS, "what the owner said")
                 for r in aa.narrow_sources(point)[:aa.NARROW_SOURCES]] if point else []
        # A choice is shown only when it may be given and is an option: free text would be the model's prose.
        # It rests on all its sources, so one that cannot be shown takes the choice with it.
        rests = [r for r in point.references if r.checked and not r.delegation] if point else []
        choice = point.choice if point and q.key in allowed and q.options and all(r.context for r in rests) else ""
        out[q.key] = _scrub_home_paths(aa.narrow_text(choice, shown, q.key in owners))
    return out


def _record_live(base: Path, session_id: str, cid: str) -> bool:
    record = qr.waiting_record(session_id, base)
    return bool(record and record.get("id") == cid and not record.get("release_requested")
                and not qr.release_path(session_id, base).exists())


def work(payload: str, relay_vars: Dict[str, str], world: Optional[World] = None) -> Dict[str, str]:
    """Decide, forward, wait, write. Returns the outcome per question key."""
    w = world or World()
    w = replace(w, get=aa.desk_getter(w.get))  # local-auto-mode D2
    envelope = json.loads(payload)
    questions = aa.questions_of(envelope)
    first = (envelope.get("questions") or [{}])[0]
    cid = str(first.get("id") or "")
    answer_dir = Path(str(first.get("valasz_tar") or (qr.state_dir() / "answers")))
    base = answer_dir.parent
    kind = relay_vars.get(qr.ENV_KIND) or aa.KIND_ASK
    session_id = relay_vars.get(qr.ENV_SESSION) or ""
    cwd = relay_vars.get(qr.ENV_CWD) or ""
    label = qr._safe_id(cid)[-12:] or "?"
    asked_at = w.wall()
    prune_pending(base, asked_at)

    was_local = qr.mode(w.get) == qr.MODE_LOCAL

    def handed_over() -> bool:
        """The relay was switched on since: the pull-in took this call over, with a worker of its own.

        Its record carries the same id, so writing or releasing here would act on ITS question.
        """
        if not was_local or qr.mode(w.get) != qr.MODE_RELAY:
            return False
        logger.info("auto answer [%s]: the relay was switched on meanwhile; left to the relay", label)
        return True

    t0 = time.monotonic()
    # The project's never rule outranks everything the decider could find, a taught rule
    # included, so it is checked before the decider runs (relay-project-never-marker D1).
    never_reason = aa.hard_never(questions, cwd)
    if never_reason:
        logger.info("auto answer [%s]: %s — not decided, forwarded", label, never_reason)
        decision = aa.Decision({}, {}, "none", [never_reason])
    else:
        decision = w.decide(envelope, kind=kind, session_id=session_id, cwd=cwd, asked_at=asked_at, get=w.get)
        # Not when the person answered during the first reading: the hook's record is gone then.
        if (kind == aa.KIND_ASK and all(a.tier == aa.TIER_LIKELY and a.confidence < aa.likely_min(w.get)
                                        for a in decision.answers.values())
                and (relay_vars.get(ENV_NO_FORWARD) == "1" or _record_live(base, session_id, cid))):
            decision = _ask_the_lead(w, decision, envelope, session_id, cwd, asked_at, label)
    latency = round(time.monotonic() - t0, 1)
    if handed_over():
        return {q.key: OUT_RELEASED for q in questions}

    never = aa.never_patterns(w.get)
    bar = aa.likely_min(w.get)
    taught_files = aa.taught_files(cwd) if any(decision.answers.values()) else []
    outcome: Dict[str, str] = {}
    reasons: Dict[str, str] = {}
    for q in questions:
        a = decision.answers.get(q.key)
        if never_reason:
            outcome[q.key], reasons[q.key] = OUT_EXCLUDED, never_reason
            continue
        if a is None:
            outcome[q.key], reasons[q.key] = OUT_NO_DECISION, decision.refused.get(q.key, "no decision")
            continue
        a.taught = any(aa.is_taught_reference(r, cwd, taught_files) for r in a.references)
        excl = (aa.exclusion(kind, q, a.choice, a.outward, never, aa.allow_families(w.get), taught=a.taught)
                # decider-source-precedence: the standing delegation alone proposes, never writes.
                or aa.delegation_only(a, q))
        outcome[q.key] = aa.allow(a.tier, a.confidence, excl, bar)
        reasons[q.key] = excl or ("" if outcome[q.key] == aa.OUTCOME_ALLOWED else
                                  f"likely {a.confidence:.2f} below {bar:.2f}")
    allowed = [q.key for q in questions if outcome[q.key] == aa.OUTCOME_ALLOWED]
    narrow: Dict[str, str] = {}
    if (kind == aa.KIND_ASK and not never_reason and len(allowed) < len(questions)
            and "1" not in (relay_vars.get(ENV_NO_FORWARD), relay_vars.get(ENV_SHOWN))):
        narrow = _narrow_texts(questions, decision, allowed, cwd, w.get)
    if allowed and len(allowed) < len(questions):
        # All or nothing (measured live 2026-11-24): a two-question call had Q1 written and
        # Q2 abstained. The relay waits for EVERY key, so the agent stayed blocked for 27 min,
        # and the written Q1 would have pre-empted the operator's own Q1 answer. One call is
        # answered by one party: the decider only when it may answer all of it.
        for key in allowed:
            outcome[key], reasons[key] = OUT_HELD, "another question in the same call needs you"
        logger.info("auto answer [%s]: %d of %d questions allowed — none written, all forwarded",
                    qr._safe_id(cid)[-12:], len(allowed), len(questions))
        allowed = []

    forwarded_at = w.wall()
    write_at = forwarded_at + aa.window_s(w.get) if allowed else None
    # auto-answer-owner-away: while the operator is away, a call the decider may not answer is
    # deferred after a wait instead of blocking the agent until morning. Never a permission
    # prompt (its answer is an approval), never a call the project's never rule keeps.
    away = None if (allowed or never_reason or kind == aa.KIND_PERMISSION) else aa.away_until(w.get, now=forwarded_at)
    defer_at = None
    if away is not None:
        defer_at = min(forwarded_at + aa.away_after_s(w.get), forwarded_at + qr.timeout_s(w.get) - 60)
    pending = {
        "id": cid, "session_id": session_id, "kind": kind, "source": str(first.get("source") or ""),
        "project": os.path.basename(cwd.rstrip("/")) if cwd else "", "cwd": cwd, "created": forwarded_at,
        "write_at": write_at, "state": "proposed" if allowed else "forwarded", "cancelled": False,
        "method": decision.method, "defer_at": defer_at,
        "questions": [{
            "key": q.key, "question": q.text, "options": q.options, "multi": q.multi,
            "outcome": outcome[q.key],
            "reason": reasons[q.key],
            **({"choice": decision.answers[q.key].choice, "tier": decision.answers[q.key].tier,
                "confidence": decision.answers[q.key].confidence,
                "note": decision.answers[q.key].note,
                "references": [r.as_record() for r in decision.answers[q.key].references]}
               if q.key in decision.answers else {}),
        } for q in questions],
    }
    _private_write(pending_path(base, cid), pending)

    # auto-answer-corpus-narrowing: back to the agent with the sources, before the owner sees it.
    if (narrow and _wait_for_record(base, session_id, cid, w) and _record_live(base, session_id, cid)
            and not handed_over() and _may_narrow(w, base, session_id, label)):
        human: Dict[str, str] = {}
        for q in questions:
            if _write_answer(answer_dir, cid, q.key, narrow[q.key], reason="not the owner's answer"):
                outcome[q.key] = OUT_NARROWED
            else:
                human[q.key] = _read_one(qr.answer_file(answer_dir, cid, q.key)) or ""
                outcome[q.key] = OUT_OVERTAKEN
        logger.info("auto answer [%s]: pushed back to the agent with sources; the owner was not asked", label)
        return _close(w, pending, decision, outcome, reasons, human, latency, base, cid)

    # Forward the question, with the proposal or the recommendation attached (D4).
    shown = json.loads(payload)
    for entry in shown.get("questions") or []:
        key = str(entry.get("key"))
        a = decision.answers.get(key)
        mine = key in allowed
        reason = "" if mine else reasons.get(key, "")
        # auto-answer-owner-marker: who decides is the FIRST line (a phone notification shows
        # only the start of a post) and a field a poster can route on (a separate channel, a
        # mention). Before, a question the decider could not answer carried no mark at all.
        entry["auto_answer"] = {"status": STATUS_AUTO if mine else STATUS_OWNER,
                                "write_at": write_at if mine else None, "reason": reason}
        body = str(entry.get("question") or "")
        if a is not None:
            body += proposal_text(a, cwd, write_at=write_at if mine else None, reason=reason)
        if defer_at is not None:
            entry["auto_answer"]["defer_at"] = defer_at
            body = away_line(defer_at) + body
        entry["question"] = headline(mine, write_at, reason, a) + body
    if kind == aa.KIND_CONTINUATION and questions and all(
            reasons.get(q.key, "").startswith(aa.DONE_PREFIX) for q in questions):
        # Nothing worth doing: close quietly — no post on the channel, no wake, no tokens.
        for q in questions:
            outcome[q.key] = OUT_CLOSED
        logger.info("auto answer [%s]: finished turn, nothing worth doing; left idle, not posted", label)
        _wait_for_record(base, session_id, cid, w)
        qr.request_release(session_id, base)
        return _close(w, pending, decision, outcome, reasons, {}, latency, base, cid)
    forward = aa.forward_command(w.get)
    # Decide-only (fleet-relay-backfill D5): the question is already on the operator's
    # channel, so nothing is posted again, and a question this worker cannot answer keeps
    # waiting there — it is never released to the terminal.
    no_forward = relay_vars.get(ENV_NO_FORWARD) == "1"
    if no_forward:
        logger.info("auto answer [%s]: decide-only — already on the channel, not forwarded again", label)
    elif forward:
        try:
            code = w.run(forward, json.dumps(shown, ensure_ascii=False),
                         env={k: v for k, v in relay_vars.items() if v})
        except Exception as exc:
            logger.warning("auto answer [%s]: forward could not run (%s)", label, type(exc).__name__)
            code = -1
        if code != 0:
            # The operator cannot see the proposal, so nothing may act on it: hand back.
            logger.warning("auto answer [%s]: forward exited %s; released to the terminal, nothing written", label, code)
            for key in list(outcome):
                if outcome[key] == aa.OUTCOME_ALLOWED:
                    outcome[key] = OUT_FORWARD_FAILED
            allowed, write_at = [], None
            _wait_for_record(base, session_id, cid, w)
            qr.request_release(session_id, base)
            return _close(w, pending, decision, outcome, reasons, {}, latency, base, cid)
    elif not allowed:
        logger.info("auto answer [%s]: no forward command and no automatic answer; released", label)
        _wait_for_record(base, session_id, cid, w)
        qr.request_release(session_id, base)
        return _close(w, pending, decision, outcome, reasons, {}, latency, base, cid)
    logger.info("auto answer [%s]: %s via %s — %s", label, kind, decision.method,
                ", ".join(f"{k}={v}" for k, v in outcome.items()))

    # Watch: until the window ends (allowed keys), then until the question ends (the log).
    human = {}
    written: Dict[str, str] = {}
    if not _wait_for_record(base, session_id, cid, w):
        logger.warning("auto answer [%s]: the relay recorded no waiting state; nothing written", label)
        for key in allowed:
            outcome[key] = OUT_RELEASED
        return _close(w, pending, decision, outcome, reasons, human, latency, base, cid)
    deadline = qr.timeout_s(w.get) + forwarded_at + 60
    while True:
        if handed_over():
            return {q.key: OUT_WRITTEN if q.key in written else OUT_RELEASED for q in questions}
        for q in questions:
            if q.key not in human and q.key not in written:
                text = _read_one(qr.answer_file(answer_dir, cid, q.key))
                if text is not None:
                    human[q.key] = text
        current = read_pending(base, cid)
        if allowed and (current is None or current.get("cancelled")):
            for key in allowed:
                if key not in human:
                    outcome[key] = OUT_CANCELLED
            logger.info("auto answer [%s]: cancelled before the write", label)
            allowed, write_at = [], None
            if not forward and not no_forward:
                # Nobody else was asked: held on, the question would only stay hidden.
                qr.request_release(session_id, base)
            pending["state"] = "cancelled"
            if current is not None:
                _private_write(pending_path(base, cid), {**current, "state": "cancelled"})
        for key in list(allowed):
            if key in human:
                outcome[key] = OUT_OVERTAKEN
                allowed.remove(key)
        if allowed and not _record_live(base, session_id, cid):
            # The question ended elsewhere (typed prompt, terminal answer, the hook gone): stop
            # now, so the panel and the tile do not count down to a write that cannot happen.
            for key in allowed:
                outcome[key] = OUT_RELEASED
            logger.info("auto answer [%s]: the question ended before the window — nothing written", label)
            allowed = []
        if defer_at is not None and w.wall() >= defer_at:
            if _record_live(base, session_id, cid):
                text = aa.defer_text(away, kind)
                for q in questions:
                    if q.key in human or q.key in written:
                        continue
                    if _write_answer(answer_dir, cid, q.key, text):
                        written[q.key], outcome[q.key] = text, OUT_DEFERRED
                    else:
                        human.setdefault(q.key, _read_one(qr.answer_file(answer_dir, cid, q.key)) or "")
                logger.info("auto answer [%s]: owner away — %d deferred to other work", label,
                            sum(1 for v in outcome.values() if v == OUT_DEFERRED))
                _private_write(pending_path(base, cid), {**(read_pending(base, cid) or pending), "state": "deferred"})
            defer_at = None
        if allowed and write_at is not None and w.wall() >= write_at:
            if not _record_live(base, session_id, cid):
                for key in allowed:
                    outcome[key] = OUT_RELEASED
            else:
                for key in allowed:
                    ans = decision.answers[key]
                    choice = ans.choice
                    if _write_answer(answer_dir, cid, key, choice, reason=_answer_reason(ans, cwd)):
                        written[key], outcome[key] = choice, OUT_WRITTEN
                    else:
                        human.setdefault(key, _read_one(qr.answer_file(answer_dir, cid, key)) or "")
                        outcome[key] = OUT_OVERTAKEN
                logger.info("auto answer [%s]: window over — %d written", label, len(written))
            allowed = []
            _private_write(pending_path(base, cid), {**(read_pending(base, cid) or pending), "state": "done"})
        everyone = all(q.key in human or q.key in written for q in questions)
        if not allowed and (everyone or not _record_live(base, session_id, cid) or w.wall() > deadline):
            break
        w.sleep(POLL_S)
    return _close(w, pending, decision, outcome, reasons, human, latency, base, cid)


def _wait_for_record(base: Path, session_id: str, cid: str, w: World) -> bool:
    """The relay writes its waiting record just after this outbound exits; give it a moment."""
    start = w.wall()
    while True:
        record = qr.waiting_record(session_id, base)
        if record and record.get("id") == cid:
            return True
        if w.wall() - start >= RECORD_WAIT_S:
            return False
        w.sleep(0.25)


def _close(w: World, pending: Dict[str, Any], decision: aa.Decision, outcome: Dict[str, str],
           reasons: Dict[str, str], human: Dict[str, str], latency: float, base: Path, cid: str) -> Dict[str, str]:
    now = w.wall()
    records = []
    for q in pending["questions"]:
        key = q["key"]
        a = decision.answers.get(key)
        point = a or decision.narrow.get(key)
        records.append({
            "ts": now, "id": cid, "key": key, "session": pending["session_id"], "kind": pending["kind"],
            "project": pending["project"], "agent": pending["source"],
            "question": q["question"], "options": q["options"],
            "choice": a.choice if a else None, "tier": a.tier if a else None,
            "claimed_tier": a.claimed_tier if a else None, "confidence": a.confidence if a else None,
            "references": [r.as_record() for r in point.references] if point else [],
            "note": point.note if point else "",
            "taught": bool(a and a.taught),
            "outcome": outcome.get(key), "reason": reasons.get(key, ""),
            "human_answer": human.get(key), "method": decision.method, "notes": decision.notes,
            "launch": decision.launch, "usage": decision.usage, "latency_s": latency,
        })
    try:
        append_log(records, get=w.get, path=w.log)
    except OSError as exc:
        logger.warning("auto answer [%s]: decision log not written (%s)", qr._safe_id(cid)[-12:], type(exc).__name__)
    # B-251: this watch ends at the relay hook's bound, but a carrier (B-247) keeps an
    # unanswered question on the relay for up to 24 h. Removing the record then made the board
    # say "the decider has no record of this call" and hide the question's text while it still
    # waited. Keep it while this call is still waiting; prune_pending removes it after retention.
    answered = bool(human) or any(v in (OUT_WRITTEN, OUT_OVERTAKEN, OUT_DEFERRED, OUT_NARROWED) for v in outcome.values())
    if not answered and _record_live(base, pending["session_id"], cid):
        logger.info("auto answer [%s]: watch over, the question still waits on the relay; verdict kept",
                    qr._safe_id(cid)[-12:])
        return outcome
    try:
        pending_path(base, cid).unlink(missing_ok=True)
    except OSError:
        pass
    return outcome


# --------------------------------------------------------------------------- #
# `set-auto-answer here off|on|status` (fleet-auto-answer-session-off D3)
# --------------------------------------------------------------------------- #

def _ppid(pid: int, proc_root: str = "/proc") -> Optional[int]:
    try:
        stat = Path(f"{proc_root}/{pid}/stat").read_text()
        return int(stat.rsplit(")", 1)[1].split()[1])
    except (OSError, ValueError, IndexError):
        return None


def own_session(start: Optional[int] = None, records: Optional[Path] = None,
                ppid: Callable[[int], Optional[int]] = _ppid) -> Optional[str]:
    """The session this command runs inside: the first ancestor with a session record."""
    records = records or aa.SESSION_RECORDS
    pid = start if start is not None else os.getppid()
    for _ in range(32):
        if not pid or pid <= 1:
            return None
        data = aa._read_session_record_for_pid(pid, records)
        if isinstance(data, dict) and data.get("sessionId"):
            return str(data["sessionId"])
        pid = ppid(pid)
    return None


def here(action: str, *, session_id: Optional[str] = None, get: Getter = local_config.get,
         resolve_label: Optional[Callable[[str], Optional[str]]] = None) -> Tuple[int, str]:
    """Opt this agent out, back in, or report it. Returns (exit code, the line to print)."""
    sid = session_id or own_session()
    if not sid:
        return 1, "No agent session found above this command; run it inside the agent (`! set-auto-answer here off`)."
    try:
        label = (resolve_label or aa.label_of_session)(sid)
    except Exception as exc:
        logger.warning("auto answer here: the fleet label could not be read (%s)", type(exc).__name__)
        label = None
    entry = f"label:{label}" if label else f"session:{sid}"
    who = f"this fleet terminal ({label})" if label else f"this session ({sid[:8]}, not a fleet terminal — a /clear ends it)"
    if action == "status":
        covered = aa.agent_off(sid, get, resolve_label=lambda _s: label)
        state = "OFF" if covered else ("on" if aa.enabled(get) else "on here, but the machine switch is off")
        return 0, f"Automatic answers for {who}: {state}."
    if action not in ("off", "on"):
        return 2, "usage: set-auto-answer here off|on|status"
    aa.set_agent_off(entry, action == "off", get)
    return 0, (f"Automatic answers are OFF for {who}; its questions go to you unchanged." if action == "off"
               else f"Automatic answers are back on for {who}.")


def main(argv: List[str]) -> int:
    if argv[:1] == ["here"]:
        code, line = here(argv[1] if len(argv) > 1 else "status")
        print(line)
        return code
    # Logs go to a file beside the relay's, never to stderr: the relay discards the
    # outbound's output, and the worker has no terminal at all.
    qr.state_dir().mkdir(parents=True, exist_ok=True)
    logging.basicConfig(filename=str(qr.state_dir() / "auto-answer.log"), level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    payload = sys.stdin.read()
    if "--worker" in argv:
        relay_vars = {k: os.environ.get(k, "") for k in (qr.ENV_KIND, qr.ENV_SESSION, qr.ENV_CWD, ENV_NO_FORWARD, ENV_SHOWN)}
        try:
            work(payload, relay_vars)
        except Exception:
            logger.exception("auto answer: worker failed")
            return 1
        return 0
    try:
        return outbound(payload)
    except Exception:
        logger.exception("auto answer: outbound failed")
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
