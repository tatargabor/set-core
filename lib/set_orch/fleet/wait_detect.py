"""Turn an agent's prose wait into a structured question while the question relay is on.

The relay (`question_relay.py`) carries a question asked with `AskUserQuestion`. An agent
that ends its turn waiting in prose — "Then tell me 'done'" — reaches nobody away from the
terminal. This module is the `Stop` hook's decision (`bin/set-hook-wait-detect`):

- relay off, an empty message, running inside the classifier's own session, or the
  continuation of this detector's own re-ask (`stop_hook_active` after a WAITING verdict)
  → nothing (the turn ends as it always did);
- otherwise a small model reads the final message; if the agent is waiting on the user, the
  stop is blocked ONCE with an instruction to ask again with `AskUserQuestion`.

Measured before it was built (real session, 2026-10-11): told to re-ask, the model wrote the
steps into the question and built fitting options itself, and the relay carried it; the
continuation's own Stop carries `stop_hook_active: true`, so this cannot loop.

Everything that fails fails toward today: a missed wait is the status quo, and nothing here
logs the message text.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from .. import local_config
from . import question_relay as qr

logger = logging.getLogger(__name__)

KEY_MODEL = "question_relay.classifier_model"
DEFAULT_MODEL = "haiku"
CLASSIFY_TIMEOUT_S = 25          # inside the hook entry's 60 s
MAX_CHARS = 4000                 # the end of the message is where a wait lives
GUARD_ENV = "SET_WAIT_DETECT_CLASSIFIER"
#: A one-decision headless call starts LEAN: no settings files (so no CLAUDE.md, rules, memory
#: index or skill list), no tools, no MCP, a one-line system prompt. The prompt it is sent is
#: self-contained. Measured 2026-11-28 on haiku with this module's PROMPT, 5 real-shaped
#: messages x 4 runs each: the default start read ~40 000 context tokens per call and was WRONG
#: 6 of 20 times (a SELF wait read as WAITING 4 of 4, so the agent would have been told to ask
#: the user a question it did not have; a status report read as WAITING once) — the global
#: instructions it loaded pulled the verdict. The lean start read ~920 tokens and was right
#: 20 of 20; a single call cost 0.00012 USD against 0.0054.
LEAN_HEADLESS_ARGS = ("--strict-mcp-config", "--tools", "", "--setting-sources", "",
                      "--system-prompt", "You are a classifier inside a tool. Follow the user message exactly.")
#: Effort per purpose: one word out of three needs no deliberation; the suggester composes.
CLASSIFY_EFFORT = "low"
#: A set-copilot dictation scoped to the session (`/ds` sets SET_COPILOT_DIR to this folder
#: under the session's cwd) keeps its capture PID here. While it lives, the user is at the
#: microphone and ends it with `/dd` typed in this terminal — not on a phone.
DICTATION_PID = Path(".set") / "copilot" / "{session}" / "capture.pid"

PROMPT = """You classify the final message an AI coding agent sent before ending its turn.
Answer with exactly one word: WAITING, SELF or DONE.

WAITING — THIS agent's own next step is blocked until the USER answers a question, makes a
decision, confirms something, or does something by hand and reports back (e.g. "tell me when done").
SELF — the agent's next step waits only for work it started itself or asked another agent for: a
subagent, a verifier, a build, a test run, a background command, a reply on the agent bus. That work
wakes the agent when it ends; the user is asked nothing.
DONE — the agent finished or reported, and any closing offer ("tell me if you want more") does not
block the work. A status report is DONE even when it lists things that wait for the user ELSEWHERE —
in other sessions, on a chat channel, in a queue.

If the message both waits on its own work AND asks the user something it needs, answer WAITING.

MESSAGE:
"""

#: What a re-ask may still ask (auto-answer-corpus-narrowing), in both modes.
ONLY_WHAT_IS_OPEN = (
    " Before you ask, look in the project's knowledge base (`set-kb search`), its recorded decisions and any "
    "signed document: leave out what they already settle, and name where you looked. Ask one decision per "
    "question, never a bundle of settled points and open ones."
)

REASON = (
    "The user is away from this terminal: the question relay is on, so they answer from a chat "
    "channel on their phone. You ended your turn waiting on them. Ask it again now with the "
    "AskUserQuestion tool. Put into the question the context they need to answer without seeing "
    "this terminal (the steps, what to check, what you will do next), and offer short options "
    "that fit — for manual steps, for example 'Done' and 'There was a problem'. They can also "
    "answer in free text." + ONLY_WHAT_IS_OPEN
)

#: The same instruction while the relay is off (change local-auto-mode): the owner may be sitting
#: right here, and a routine choice is answered without them.
LOCAL_REASON = (
    "You ended your turn waiting on the user in prose. Ask it again now with the AskUserQuestion "
    "tool: a routine choice may then be answered automatically, and anything else reaches the user "
    "as a clear question. Put the context needed to answer into the question itself, offer short "
    "options that fit, and mark the one you recommend. If you can decide it yourself under the "
    "project's rules, decide it and go on instead of asking." + ONLY_WHAT_IS_OPEN
)

Classifier = Callable[[str], Optional[str]]

#: The verdict a turn got, for the continuation carrier (`continuation.py`): it acts only on
#: DONE, so a WAITING turn is never asked twice. No message text is ever written here.
VERDICTS = ("WAITING", "SELF", "DONE", "SKIPPED", "UNKNOWN")


def turn_key(hook_input: Dict[str, Any]) -> str:
    """The Stop payload's `prompt_id` (measured present on 2.1.330), else a message hash."""
    pid = qr._safe_id(str(hook_input.get("prompt_id") or ""))
    if pid:
        return pid
    message = hook_input.get("last_assistant_message")
    text = message if isinstance(message, str) else ""
    return "msg-" + hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()[:16]


def verdict_path(session_id: str, base: Optional[Path] = None) -> Path:
    return (base or qr.state_dir()) / "verdicts" / f"{qr._safe_id(session_id)}.json"


def read_verdict(session_id: str, base: Optional[Path] = None) -> Optional[Dict[str, Any]]:
    """The session's latest verdict record, or None when there is none or it is unreadable."""
    path = verdict_path(session_id, base)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as exc:
        logger.warning("wait detect: verdict record %s unreadable: %s", path.name, type(exc).__name__)
        return None
    return data if isinstance(data, dict) else None


def _record(hook_input: Dict[str, Any], verdict: str, base: Optional[Path]) -> None:
    session_id = str(hook_input.get("session_id") or "")
    if not qr._safe_id(session_id):
        return
    try:
        qr._write_json(verdict_path(session_id, base),
                       {"turn": turn_key(hook_input), "verdict": verdict, "at": time.time()})
    except OSError as exc:  # a missing record only makes the continuation do nothing
        logger.warning("wait detect: verdict record not written: %s", type(exc).__name__)


def run_headless(prompt: str, get=local_config.get, timeout: float = CLASSIFY_TIMEOUT_S,
                 label: str = "classifier", effort: str = CLASSIFY_EFFORT) -> Optional[str]:
    """One headless model call: hooks disabled, no session persisted, `cwd=/`, the guard env
    set. Returns stdout, or None on any failure (logged with the outcome and the latency,
    never the text)."""
    exe = shutil.which("claude")
    if not exe:
        logger.warning("wait detect: no `claude` on PATH; %s not run", label)
        return None
    model = qr._text(get(KEY_MODEL)) or DEFAULT_MODEL
    cmd = [exe, "-p", "--model", model, "--settings", json.dumps({"disableAllHooks": True}),
           "--no-session-persistence", *LEAN_HEADLESS_ARGS, "--effort", effort]
    env = {**os.environ, GUARD_ENV: "1"}
    t0 = time.monotonic()
    try:
        res = subprocess.run(cmd, input=prompt, text=True, env=env,
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                             timeout=timeout, cwd="/")
    except subprocess.TimeoutExpired:
        logger.warning("wait detect: %s timed out after %ss", label, timeout)
        return None
    except OSError as exc:
        logger.warning("wait detect: %s could not start (%s)", label, type(exc).__name__)
        return None
    took = time.monotonic() - t0
    if res.returncode != 0:
        logger.warning("wait detect: %s exited %s after %.1fs", label, res.returncode, took)
        return None
    logger.debug("wait detect: %s answered in %.1fs", label, took)
    return res.stdout


def classify(message: str, get=local_config.get) -> Optional[str]:
    """`WAITING`, `SELF`, `DONE`, or None when the classifier gave none of the three.

    `SELF` (the turn waits only on the agent's own background work, which wakes it) was split
    out of the two-word prompt on 2026-11-24: measured 3 samples x 8 real-shaped messages, the
    two-word prompt was right 17/24 (a bus-reply wait was WAITING 3/3, so the agent was told to
    ask the user a question it did not have) and the three-word one 24/24. Only `WAITING` blocks;
    the continuation acts only on `DONE`, so a `SELF` turn gets neither."""
    t0 = time.monotonic()
    out = run_headless(PROMPT + message[-MAX_CHARS:], get, CLASSIFY_TIMEOUT_S)
    if out is None:
        return None
    took = time.monotonic() - t0
    word = out.strip().strip(".").upper()
    if word not in ("WAITING", "SELF", "DONE"):
        logger.warning("wait detect: classifier gave an unexpected answer (%d chars) after %.1fs",
                       len(out), took)
        return None
    logger.info("wait detect: classified %s in %.1fs", word, took)
    return word


#: A background task that is ALWAYS running in a bus-enrolled session — the inbox watch
#: (`sac … wait --once`, started by the SessionStart hook's instruction). It wakes the
#: session only for mail, so it is not work the turn waits for; counting it would silence
#: the detector in every enrolled session.
STANDING_WATCH = re.compile(r"\bsac(?:\.mjs)?\b.*\bwait\b")


#: B-281: the reload marker of a non-owner wait (set-claude-handoff 15945c9, B-277). By that
#: contract `WAITING ON:` names a process, agent or bus notice and `NEED INPUT:` the owner's question.
#: B-300: the same shape keep-going's STOP_MARK accepts (any line, a markdown prefix such as
#: `**` or `> ` allowed). The two hooks read one marker; when this one was narrower (first
#: line only), a turn keep-going let stop with `WAITING ON:` on its second line was sent back
#: here to re-ask the owner a question it did not have.
WAITING_ON_LINE = re.compile(r"^[\s>*_`-]*WAITING ON\s*:", re.MULTILINE | re.IGNORECASE)
NEED_INPUT_LINE = re.compile(r"^[\s>*_`-]*NEED INPUT\s*:", re.MULTILINE | re.IGNORECASE)


def declares_non_owner_wait(message: str) -> bool:
    """True when a line starts with `WAITING ON:` and no line starts with `NEED INPUT:`.

    Measured 2026-11-29: a reloaded session ended "WAITING ON: the fleet desks' bus replies and
    the first real 🔴 question …", its only background task was the standing inbox watch, and the
    classifier said WAITING, so the session was told to re-ask the owner a question it did not
    have. The marker is the agent's own declaration, so it decides without the classifier; a
    `NEED INPUT:` line anywhere still goes to the classifier, because then the owner IS asked.

    Any line, not only the first (B-300, measured 2026-12-02): keep-going accepts the marker on
    any line, and a turn whose marker sat on its second line was re-asked twice.
    """
    return bool(WAITING_ON_LINE.search(message)) and not NEED_INPUT_LINE.search(message)


def own_background_work(hook_input: Dict[str, Any]) -> list:
    """The in-flight tasks of this session that its own notification will wake it for.

    B-220: Claude Code's Stop payload carries `background_tasks` "to distinguish 'session is
    done' from 'session is paused waiting for background work to wake it back up'" (hooks
    reference, Stop input). A turn that ends while one of these runs is not waiting on the
    user: the task's completion starts the next turn, and that turn's end is judged again.
    Missing or malformed field → [] (the classifier decides, as before).
    """
    tasks = hook_input.get("background_tasks")
    if not isinstance(tasks, list):
        return []
    own = []
    for task in tasks:
        if not isinstance(task, dict):
            continue
        if STANDING_WATCH.search(str(task.get("command") or "")):
            continue
        own.append(task)
    return own


def dictation_live(hook_input: Dict[str, Any]) -> bool:
    """True while a dictation capture scoped to this session runs (its PID file names a live pid).

    Measured 2026-11-24: `/ds` ended its turn with "Dictation active … `/dd` to finish", the
    classifier said WAITING, and the re-ask was relayed to the phone while the user stood at
    the mic. The `/dd` they typed then only queued behind the held question (B-214).
    """
    cwd = hook_input.get("cwd")
    session_id = str(hook_input.get("session_id") or "")
    if not cwd or not session_id or "/" in session_id:
        return False
    pid_file = Path(cwd) / str(DICTATION_PID).format(session=session_id)
    try:
        pid = int(pid_file.read_text().strip())
    except (OSError, ValueError):
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


#: B-366: a session past the clear threshold that has just written its handoff is not waiting on
#: anybody and has no "next step" to be offered: the auto-clear watcher clears it and reloads the
#: handoff. Measured 2026-12-07: such a turn ("the handoff is up to date, I stop here") was
#: re-asked as a wait on the user, then posted as a continuation decision, answered by the
#: auto-answer, and the session was woken in its 414 k context instead of being cleared.
KEY_CLEAR_FLOOR = "question_relay.clear_floor_tokens"
DEFAULT_CLEAR_FLOOR = 400000     # the handoff gate's default clear threshold
#: The windows are the handoff gate's own, so this rule never claims a clear the gate would
#: refuse: a handoff that work trails by more than 600 s is stale to the gate, and a token count
#: older than 300 s is not trusted by it.
HANDOFF_FRESH_S = 600.0
TOKENS_FRESH_S = 300.0
WATCHER_ALIVE_S = 180.0          # three of the watcher's 60 s passes
#: Files in the tree's `.set/handoff` that mean the watcher will NOT clear this session.
OPT_OUTS = (".no-autoclear", ".no-autoclear-{sid}", ".excluded-{sid}")


def awaiting_clear(hook_input: Dict[str, Any], get=local_config.get,
                   wall: Optional[Callable[[], float]] = None) -> Optional[str]:
    """Why this turn's next step is the automatic clear, or None.

    True only when every one of these is measured, in the session's own tree
    (`<cwd>/.set/handoff`, the folder the watcher itself matches; no parent is searched):

    - the turn asks the owner nothing by its own declaration (no `NEED INPUT:` line);
    - the statusline's context size (`.context-tokens-<session8>`) is fresh and at or above the floor;
    - the session's handoff passed the gate within the gate's own freshness window (`.written-<session8>`);
    - a watcher is alive in this tree (`.watcher-alive`) and nothing opts the session out.

    Anything missing, unreadable, old or unexpected is None: the turn is then judged as before.
    The fail direction is deliberate: a missed case costs one question on the relay, a wrong
    claim would drop a question and leave the session with nobody to move it.
    """
    try:
        raw = get(KEY_CLEAR_FLOOR)
        try:
            floor = DEFAULT_CLEAR_FLOOR if raw is None else int(str(raw).strip())
        except (TypeError, ValueError):
            floor = DEFAULT_CLEAR_FLOOR
        sid = qr._safe_id(str(hook_input.get("session_id") or ""))[:8]
        cwd = str(hook_input.get("cwd") or "")
        if floor <= 0 or not sid or not cwd:
            return None
        message = hook_input.get("last_assistant_message")
        if isinstance(message, str) and NEED_INPUT_LINE.search(message):
            return None
        folder = Path(cwd) / ".set" / "handoff"
        if not folder.is_dir():
            return None
        if any((folder / name.format(sid=sid)).exists() for name in OPT_OUTS):
            return None
        now = (wall or time.time)()
        if not (-60.0 <= now - (folder / ".watcher-alive").stat().st_mtime <= WATCHER_ALIVE_S):
            return None
        count = json.loads((folder / f".context-tokens-{sid}").read_text(encoding="utf-8"))
        tokens = int(count["totalInputTokens"])
        counted = datetime.fromisoformat(str(count["updatedAt"]).replace("Z", "+00:00")).timestamp()
        age = now - (folder / f".written-{sid}").stat().st_mtime
        if tokens < floor or not (-60.0 <= now - counted <= TOKENS_FRESH_S) or not (-60.0 <= age <= HANDOFF_FRESH_S):
            return None
        return f"context {tokens} >= {floor} and its handoff was written {max(0, int(age))} s ago"
    except (OSError, ValueError, KeyError, TypeError, OverflowError, RuntimeError, AttributeError) as exc:
        logger.debug("wait detect: the clear state could not be read (%s); judged as before", type(exc).__name__)
        return None


def decide(hook_input: Dict[str, Any], *, get=local_config.get,
           classifier: Optional[Classifier] = None,
           env: Optional[Dict[str, str]] = None,
           base: Optional[Path] = None,
           opted_out: Optional[Callable[[str], Optional[str]]] = None) -> Optional[Dict[str, Any]]:
    """The Stop hook's output, or None to let the turn end.

    Every turn decided while the relay is on leaves a verdict record (no text). A turn with
    `stop_hook_active` is skipped only when it continues this detector's OWN re-ask (the
    previous verdict is WAITING) — that is the loop guard. A turn woken by the continuation
    carrier also ends with `stop_hook_active: true` (measured 2026-11-22), and skipping it
    would make a channel-continued session invisible after its first continuation.
    """
    env = os.environ if env is None else env
    if env.get(GUARD_ENV):
        return None
    mode = qr.mode(get)
    if mode == qr.MODE_OFF:
        return None
    session_id = str(hook_input.get("session_id") or "")
    sid = qr._safe_id(session_id)[:8] or "unknown"
    if mode == qr.MODE_LOCAL:
        from . import auto_answer
        if (opted_out or (lambda s: auto_answer.agent_off(s, get)))(session_id):
            return None
    guarded = False
    if hook_input.get("stop_hook_active"):
        previous = read_verdict(session_id, base)
        # No record = nothing proves this is not our own continuation: keep the guard.
        guarded = previous is None or previous.get("verdict") == "WAITING"
    message = hook_input.get("last_assistant_message")
    if not isinstance(message, str) or not message.strip():
        _record(hook_input, "SKIPPED", base)
        return None
    if guarded:
        # B-254: the guard forbids a SECOND re-ask, not a verdict. Measured 2026-11-27: a
        # session re-asked at 14:58 worked on in the same turn for twenty minutes and ended
        # with "ALL DONE" at 15:20; recorded SKIPPED, so the continuation never posted and the
        # work stopped with only a one-way notice. A guarded turn is still classified, a DONE
        # is recorded so the continuation can ask "what next?", and nothing here ever blocks.
        if dictation_live(hook_input):
            _record(hook_input, "SKIPPED", base)
            return None
        verdict = (classifier or (lambda m: classify(m, get)))(message)
        _record(hook_input, "DONE" if verdict == "DONE" else "SKIPPED", base)
        logger.info("wait detect [%s]: continued turn after a re-ask; verdict %s, no second re-ask", sid, verdict)
        return None
    if dictation_live(hook_input):
        logger.info("wait detect [%s]: a dictation runs in this session; the user is at the terminal", sid)
        _record(hook_input, "SKIPPED", base)
        return None
    clear = awaiting_clear(hook_input, get)
    if clear:
        logger.info("wait detect [%s]: %s; the auto-clear owns the next step, not a wait on the user", sid, clear)
        _record(hook_input, "SELF", base)
        return None
    own = own_background_work(hook_input)
    # B-293: a `NEED INPUT:` line is the agent's own declaration that the OWNER is asked — the
    # same contract B-281 already honours. Measured 2026-12-01: a session ended "NEED INPUT:
    # Mehet így a videó és a levél …?" with a monitor and a shell of its own running; this
    # shortcut recorded SELF, the question never reached the relay, and it was answered at the
    # terminal 10 h 44 min later. With the line present the background work does not decide.
    if own and NEED_INPUT_LINE.search(message):
        logger.info("wait detect [%s]: %d background task(s) running, but the turn declares NEED INPUT:; classifying",
                    sid, len(own))
        own = []
    if own:
        # Deterministic SELF: no classifier call. Measured 2026-11-28: a short status line
        # ("the workers run; when they finish I continue") was read WAITING by the classifier
        # while a background shell and a subagent were live.
        logger.info("wait detect [%s]: %d background task(s) of its own running (%s); not a wait on the user",
                    sid, len(own), ",".join(sorted({str(t.get("type") or "?") for t in own})))
        _record(hook_input, "SELF", base)
        return None
    if declares_non_owner_wait(message):
        logger.info("wait detect [%s]: the turn declares a WAITING ON: wait (B-281); not a wait on the user", sid)
        _record(hook_input, "SELF", base)
        return None
    verdict = (classifier or (lambda m: classify(m, get)))(message)
    _record(hook_input, verdict if verdict in VERDICTS else "UNKNOWN", base)
    if verdict != "WAITING":
        return None
    logger.info("wait detect [%s]: the turn ended waiting on the user; asking for a re-ask", sid)
    return {"decision": "block", "reason": LOCAL_REASON if mode == qr.MODE_LOCAL else REASON}
