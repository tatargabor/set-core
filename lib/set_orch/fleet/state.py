"""What an agent is doing — the log says what it is stopped on, the record says whether it runs.

Tasks 3.1/3.2/3.3/3.6 of the `fleet-view` change, and the attention axis of
`fleet-input-attention`.

⚠ **This file used to say "never from a status field", and that is now wrong in
one direction. The correction is kept here rather than deleted, because the way
it was wrong is the useful part.** Measured 2026-08-18 across 23 live sessions,
the record's `status` had a median age of **11 hours**, and it was read as
STALE. It was not: the runtime writes the record only when the status CHANGES,
so an `idle` stamp eleven hours old is an eleven-hour WAIT, correctly recorded.
The proxy — age of the field — was measured instead of the thing: whether the
value is true.

Re-measured 2026-08-28 on runtime 2.1.251, both directions:

- `statusUpdatedAt` equalled the last log ENTRY's own timestamp in **10 of 10**
  live sessions holding a log;
- the log file's **mtime** was up to **90 minutes** later than any entry it held
  in **2 of those 10** — the file is rewritten without new entries, so mtime
  OVER-reports movement;
- a pty probe measured `idle → busy` at **0.6 s**, `busy → shell` when the agent
  backgrounded a command, and `shell → busy → idle` at the turn's end, each stamp
  landing within **0.2 s** of the change.

So the division of labour is: **the log decides working-versus-not** (an
outstanding `tool_use` is structural, and which tool it is cannot be read
anywhere else), and **the record decides whether a person is needed and since
when** — the difference between a finished turn, a finished turn with a
background command still running, and a permission prompt. Neither is
authoritative over the other's question.

Working is defined structurally rather than by a label: a `tool_use` block in
the tail with no matching `tool_result` means a call is outstanding, so the
session is mid-turn. Everything else is *unknown*, never *idle* — an agent whose
state cannot be determined must not be reported as resting, because that is the
reading someone acts on by leaving it alone.

The list path costs one `stat` plus a bounded tail per agent. No full parse.
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from dataclasses import dataclass, field, replace
from typing import Dict, List, Optional, Set

logger = logging.getLogger(__name__)

#: How much of the log's end to read for the outstanding-call scan. A turn's
#: worth of entries is far smaller than this; the bound is what keeps listing
#: every agent from reading every log in full (task 3.6).
TAIL_BYTES = 256 * 1024

#: Sentinel for "this state could not be determined". Never "idle".
UNKNOWN = "unknown"
WORKING = "working"
QUIET = "quiet"
#: Waiting for a PERSON. Not measurable from the log at all — see `read_state`.
WAITING = "waiting"
#: Stopped in front of a person by a tool that IS a question — see `QUESTION_TOOLS`.
#: Structurally certain, unlike WAITING, which is a declaration the record makes.
#:
#: ⚠ NOT called `blocked`, and the reason is a collision found while wiring this
#: up rather than foreseen: the envelope ALREADY carries `declared.blocked` —
#: the agent's own claim that something is holding it up, which may be a
#: dependency, a missing credential, anything. Two fields named `blocked` in one
#: payload, one a declaration and one a measurement, is the ambiguity this
#: codebase spends its comments warning about. `asking` says what was actually
#: measured: a question tool is open, so the agent is asking.
ASKING = "asking"

#: Tools whose outstanding call means the agent is stopped in front of a PERSON.
#:
#: Measured 2026-08-20 on a real session log, three instances: the `tool_use`
#: entry lands 8m13s, 9m32s and 1m43s BEFORE its matching `tool_result`. So the
#: call sits outstanding for the whole time the person is thinking, and reading
#: it as `working` — which is what this module did until then — reported the one
#: blockage a reader could act on immediately as the case needing nothing.
#:
#: ⚠ A PERMISSION PROMPT IS DELIBERATELY NOT HERE, and the reason is the whole
#: point of the list being a list. From the log, an agent waiting for permission
#: to run `Bash` and an agent running a slow `Bash` are the SAME entry: one
#: outstanding `tool_use` named `Bash`. Adding it by elapsed time would queue
#: every long-running command — a false positive on the busiest tool there is.
#: A tool joins this set when its outstanding call means a person is being
#: asked, never because its name sounds like it might be.
QUESTION_TOOLS = frozenset({"AskUserQuestion", "ExitPlanMode", "ask_question"})

#: Entry types written by the Antigravity CLI (`agy`) in `transcript.jsonl`.
AGY_ENTRY_TYPES = frozenset({"USER_INPUT", "PLANNER_RESPONSE", "GENERIC", "SYSTEM_MESSAGE"})
AGY_ACTIVE_STATUSES = frozenset({"RUNNING", "PENDING", "WAITING"})
_AGY_USER_REQUEST_RE = re.compile(r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", re.DOTALL)
_AGY_TASK_ID_RE = re.compile(r"task id:\s*([^\s\"']+)", re.IGNORECASE)
_AGY_TASK_DONE_RE = re.compile(r'Task id\s+"([^"]+)"\s+(?:finished|was canceled|canceled)', re.IGNORECASE)


def _agy_user_text(raw: object) -> str:
    if not isinstance(raw, str):
        return ""
    match = _AGY_USER_REQUEST_RE.search(raw)
    return (match.group(1) if match else raw).strip()

#: The hand-over an agent DECLARES at the end of a turn, in its own words.
#:
#: Not invented here: it is the consumer family's existing convention, adopted
#: rather than paralleled. Their keep-going hook tells an agent to stop only
#: when it needs a concrete decision from the person — *"put it on its own line
#: starting with `NEED INPUT:`"* — or when everything is finished — *"start a
#: line with `ALL DONE:`"*; `set-agent-comm`'s stop hook honours the same two
#: lines. Reported 2026-11-23 from the live screen: a session ended its turn on
#: `NEED INPUT: …` and the fleet rendered it as an ordinary finished turn —
#: green, "ready to read" — which is the calm direction B-168 already closed for
#: an open `AskUserQuestion`.
#:
#: The pattern is the hook's own: anchored at a LINE start, allowing only
#: whitespace, a quote mark and markdown emphasis before the word, so a turn
#: that merely MENTIONS the marker mid-sentence is not read as one — the
#: prose-read-as-fact class this module refuses elsewhere.
HANDOVER_NEED_INPUT = "need_input"
HANDOVER_ALL_DONE = "all_done"
#:
#: `WAITING ON:` is the third line of the same convention (`keep-going.mjs` lets a turn end on
#: it): the agent ended its turn on a wait and named it.
HANDOVER_WAITING_ON = "waiting_on"
_HANDOVER_RE = re.compile(r"^[\s>*_`-]*(NEED INPUT|ALL DONE|WAITING ON)\s*\**\s*:",
                          re.IGNORECASE | re.MULTILINE)
_HANDOVER_OF = {"NEED INPUT": HANDOVER_NEED_INPUT, "WAITING ON": HANDOVER_WAITING_ON,
                "ALL DONE": HANDOVER_ALL_DONE}
#: With more than one marker in a message the careful one wins: an agent that also waits or
#: asks has not finished.
_HANDOVER_ORDER = (HANDOVER_NEED_INPUT, HANDOVER_WAITING_ON, HANDOVER_ALL_DONE)
#: How much of the line's own paragraph is carried. The check a wait names is often its end.
HANDOVER_TEXT_CHARS = 700


# --------------------------------------------------------------------------- #
# The ATTENTION axis — is a person needed here, and for how long
#
# A second axis rather than more `state` values, deliberately. Every existing
# reader of `state` — the tally, the header, the PM queue's candidate selection —
# stays correct, and a reader that has not learned this axis renders nothing
# rather than something wrong.
# --------------------------------------------------------------------------- #

#: The runtime's own four-value status, verbatim. Measured 2026-08-28 in the
#: binary of runtime 2.1.251: the validator accepts exactly
#: `["busy","shell","idle","waiting"]` and rejects anything else.
STATUS_BUSY = "busy"
STATUS_SHELL = "shell"
STATUS_IDLE = "idle"
STATUS_WAITING = "waiting"

#: Something is running: the model's turn is in flight.
ATTENTION_WORKING = "working"
#: Waiting for a person, AND a backgrounded command is still running.
#:
#: ⚠ **This class was read as "not waiting for anybody" for exactly one hour on
#: 2026-08-28, and the correction is kept here because the evidence was already
#: in hand when the mistake was made.** The runtime's own expression is
#: `base === "idle" && hasRunningBackgroundBash ? "shell" : base` — the base is
#: **idle**, so the prompt IS free and the turn HAS ended. The runtime's own
#: idle notification agrees explicitly: `notify(R === "idle" || R === "shell",
#: R === "busy")`. Both halves of that line were measured before the first
#: version shipped; the first half was read and the second was not.
#:
#: What went wrong is a category slip worth naming: *a command the agent
#: launched* was treated as *the agent working*. A dev server or a monitor runs
#: for hours, and the person is needed the whole time. Reported from the live
#: screen: a session had been waiting **20 minutes** with a question on screen
#: and carried no colour at all, because a `dev` server was still up.
#:
#: So it is a WAITING class, and the background command is carried beside it as
#: a separate fact rather than as a reason to stay silent.
ATTENTION_BACKGROUND = "background"
#: Waiting for a PERSON, with nothing running. The class a reader acts on.
ATTENTION_INPUT = "input"
#: Stopped at a permission prompt or a worker request — blocked on a person by
#: construction, so it does not need elapsed time to be believed.
ATTENTION_PROMPT = "prompt"
#: The record could not answer. NEVER `input`: see `attention_of`.
ATTENTION_UNMEASURED = "unmeasured"

#: Every class this build knows. A list, not an if/else chain, so a class added
#: later shows up as uncounted rather than vanishing — the same discipline the
#: API's state tally already uses.
ATTENTION_CLASSES = (
    ATTENTION_WORKING,
    ATTENTION_BACKGROUND,
    ATTENTION_INPUT,
    ATTENTION_PROMPT,
    ATTENTION_UNMEASURED,
)

#: The classes that mean a PERSON is needed. `background` belongs here — see the
#: correction on it above — and `working` never does.
ATTENTION_WAITING_CLASSES = (
    ATTENTION_INPUT,
    ATTENTION_PROMPT,
    ATTENTION_BACKGROUND,
)

#: Status -> class. The mapping is data so that an unrecognised status cannot
#: fall through into a neighbour: `attention_of` looks the value up and reports
#: `unmeasured` on a miss, naming the value it did not know.
_STATUS_ATTENTION = {
    STATUS_BUSY: ATTENTION_WORKING,
    STATUS_SHELL: ATTENTION_BACKGROUND,
    STATUS_IDLE: ATTENTION_INPUT,
    STATUS_WAITING: ATTENTION_PROMPT,
}

#: When an input wait starts being marked, and when it turns loud. Declared HERE
#: and carried to the surface in the API envelope, because a threshold written
#: once in Python and once in TypeScript is two thresholds that drift silently —
#: a screen colouring at 20 s beside a count colouring at 15 s reports two
#: different fleets.
INPUT_WAIT_AMBER_SECONDS = 15.0
INPUT_WAIT_RED_SECONDS = 180.0

#: When a wait stops being a request and becomes an ABANDONED one.
#:
#: The escalation is deliberately NOT monotonic in age, and the reason is a
#: report from the live screen on 2026-08-28: *"set-core piros eltűnt … ha egy
#: várakozó is van akkor kell a szín"* — and, one step further, a project whose
#: oldest session has been waiting two hours renders red forever, so the
#: forty-second wait the reader is actually working with never surfaces.
#:
#: A two-hour wait and a forty-second wait are not the same fact at two volumes.
#: The first is *abandoned*; nobody is coming for it. Measured the same day on
#: the live fleet: the session waiting **129.9 minutes** had also had no human
#: input for 129.9 minutes, while the two the user was working with had human
#: input **0.2** and **9.5** minutes ago. Past this threshold the mark goes cold
#: rather than louder, which frees red for the band where somebody really is
#: waiting on the reader.
#:
#: **The NUMBER is not measured; it is bracketed by two reports from the user,
#: and it moved once already.** It shipped at 900 s (15 min) as a guess, and the
#: next screen the user looked at carried a session waiting **20 minutes** that
#: they expected to be coloured — so 900 was too aggressive, and the guess was
#: wrong in the direction that hides work. The other end comes from their own
#: description of an abandoned one: *"már be van állva, mondjuk fél napja, vagy
#: 1 órája"*. So: live at 20 minutes, abandoned by an hour. 45 minutes sits
#: between them and is honest about being a choice rather than a measurement.
INPUT_WAIT_PARKED_SECONDS = 2700.0

TONE_PARKED = "parked"

TONE_PLAIN = "plain"
TONE_AMBER = "amber"
TONE_RED = "red"


def tone_for(seconds: Optional[float]) -> Optional[str]:
    """Which band an input wait of `seconds` falls in.

    Rises to red and then goes COLD — see `INPUT_WAIT_PARKED_SECONDS`. A band
    table that only ever climbs hands the loudest mark to the most neglected
    session, permanently.

    `None` in, `None` out: an unmeasured wait has no tone, and a zero would
    place it in the calmest band — the false-absence direction this screen
    refuses everywhere.
    """
    if seconds is None:
        return None
    if seconds >= INPUT_WAIT_PARKED_SECONDS:
        return TONE_PARKED
    if seconds >= INPUT_WAIT_RED_SECONDS:
        return TONE_RED
    if seconds >= INPUT_WAIT_AMBER_SECONDS:
        return TONE_AMBER
    return TONE_PLAIN


def attention_of(record: Optional[Dict]) -> str:
    """The attention class the runtime's record supports, or `unmeasured`.

    A missing record, a record without a `status` key, and a status this build
    does not recognise all return `unmeasured` — never `input`. Measured
    2026-08-28 and unchanged since 2026-08-18: a headless run
    (`entrypoint: "sdk-cli"`) registers a record with **no `status` key at all**,
    so reading absence as idle would report a working orchestration agent as a
    person's problem.
    """
    if not record:
        return ATTENTION_UNMEASURED
    status = record.get("status")
    if not status or not isinstance(status, str):
        # An absent key and an empty value are the same answer here — nobody
        # wrote a status down — and neither is worth a warning. A NON-empty
        # value this build does not know is a different thing entirely, and it
        # gets one below.
        return ATTENTION_UNMEASURED
    known = _STATUS_ATTENTION.get(status)
    if known is None:
        # Named, not swallowed. A renamed status in a future runtime shows up
        # here as a log line with the value in it, rather than as a fleet that
        # quietly went calm.
        logger.warning(
            "fleet state: session record carries a status this build does not know: %r", status
        )
        return ATTENTION_UNMEASURED
    return known


def _status_age(record: Optional[Dict], reference: float) -> Optional[float]:
    """How long the record's CURRENT status has held, in seconds.

    From `statusUpdatedAt`, which the runtime writes only when the status
    changes — so the stamp is the age of the STATE, not of the observation.
    Measured 2026-08-28 across 10 live sessions holding a log: the stamp equalled
    the last log entry's own timestamp in 10 of 10, while the log file's **mtime**
    was up to 90 minutes later than any entry in 2 of the 10, because the file is
    rewritten without new entries. The stamp is the precise instrument here and
    the mtime is the noisy one — which is the reverse of what this module assumed
    until this measurement.
    """
    if not record:
        return None
    stamp = record.get("statusUpdatedAt")
    if not isinstance(stamp, (int, float)) or stamp <= 0:
        return None
    age = reference - (stamp / 1000.0)
    if age < 0:
        # A clock that disagrees with itself is not a negative wait.
        return 0.0
    return age


#: How far a `waiting` stamp may lie before the call it belongs to. Two clocks write them.
_PROMPT_STAMP_SLACK_S = 2.0


def _open_prompt(record: Optional[Dict], call_started: Optional[str], reference: float) -> Optional[str]:
    """What the runtime waits for a person about while a call is open, or None.

    B-406. A permission prompt ALWAYS has an outstanding call: the log has the `tool_use`, and the
    result comes only after somebody allows it. So `waiting` beside an open call was read as a
    stale record, and an agent stopped for eleven hours was shown as working.

    The stamp tells the two apart. Measured 2026-12-24 on three live prompts: `statusUpdatedAt` is
    0.1-0.2 s after the call's own timestamp. A stamp from before the call describes an earlier
    moment, and stays the contradiction it was.
    """
    if not record or record.get("status") != STATUS_WAITING:
        return None
    since, open_for = _status_age(record, reference), _age_seconds(call_started, reference)
    if since is None or open_for is None or since > open_for + _PROMPT_STAMP_SLACK_S:
        return None
    return str(record.get("waitingFor") or "permission prompt")


@dataclass
class AgentState:
    """The measured state of one agent.

    `quiet` means the log was read and no call is outstanding — the agent
    finished its turn. It is deliberately not called *idle*: idle claims the
    agent has nothing to do, which this cannot know.
    """

    state: str = UNKNOWN
    #: Seconds since the session log last changed, or None when unmeasurable.
    last_movement_age: Optional[float] = None
    #: Seconds since any subagent of this session last wrote its own transcript, or None when
    #: there is none. A parent waiting on a background subagent writes nothing itself.
    subagent_movement_age: Optional[float] = None
    #: The tool whose call is outstanding, when the state is `working` or
    #: `blocked`. For `blocked` it is the QUESTION tool, not the oldest call —
    #: which one is outstanding is the reason for the state, so naming a
    #: different one would describe the wrong fact.
    tool: Optional[str] = None
    #: How long that call has been outstanding, in seconds.
    tool_elapsed: Optional[float] = None
    #: Why the state is unknown, when it is. Present for exactly that case.
    reason: Optional[str] = None
    #: Tools outstanding beyond the first, if any.
    other_tools: List[str] = field(default_factory=list)
    #: What the agent says it is waiting for, when the state is `waiting`.
    #: Verbatim from the runtime's record — this layer does not interpret it.
    waiting_for: Optional[str] = None
    #: Set when the record DECLARED a state the log contradicts. The measured
    #: state wins, and this says the declaration disagreed rather than hiding it:
    #: a contradiction the surface cannot see is one nobody will ever fix.
    declaration_ignored: Optional[str] = None
    #: The last thing said in this session, for the tile — task 7.3.
    #:
    #: `None` means no text was found, which is NOT the same as an empty
    #: session and must not render as one: an agent whose tail holds only tool
    #: traffic has said nothing recently, and a blank line would claim it said
    #: nothing at all.
    #:
    #: ⚠ CONFIDENTIALITY. This carries verbatim content from a session that may
    #: be running in a consumer project. The boundary in `CLAUDE.md` is
    #: PERSISTENCE, not display: this may be shown at runtime, and must never be
    #: written to a log, a cache, a memory or any committed artifact. Nothing
    #: here logs it, and nothing downstream may either.
    excerpt: Optional[str] = None
    #: Who said it — `agent` or `user`. Carried rather than guessed at by the
    #: surface, because the same sentence means different things depending on
    #: which end of the conversation it came from.
    excerpt_from: Optional[str] = None
    #: When the AGENT said the last thing of a turn that is over, epoch seconds. None while a turn
    #: runs (what it says on the way is not a message to read yet) and when a person spoke last.
    #: The surface compares it with what the reader has already looked at.
    said_at: Optional[float] = None
    #: Is a person needed here — see the ATTENTION axis above. Defaults to
    #: `unmeasured`, so an agent nothing could be read for never arrives at the
    #: surface claiming to be waiting for somebody.
    attention: str = ATTENTION_UNMEASURED
    #: How long this session has been waiting for a person with nothing running,
    #: in seconds. Set only for `input` and `prompt`; `None` everywhere else —
    #: including for a working agent, whose zero would sort it with the fresh
    #: waits rather than out of the question entirely.
    input_wait_seconds: Optional[float] = None
    #: The record's status verbatim (`busy` / `shell` / `idle` / `waiting`), or
    #: None. Carried uninterpreted so the surface can show what was actually
    #: read when the derived class surprises somebody.
    runtime_status: Optional[str] = None
    #: True when a backgrounded command is running — the case that looks idle
    #: and is not waiting for anybody.
    background_running: bool = False
    #: Seconds since a PERSON last wrote into this session, or None when the
    #: whole transcript holds no human entry.
    #:
    #: Measured beyond the bounded tail when the tail holds none
    #: (`_deep_human_epoch`), so `None` means *this transcript holds no message
    #: from a person* — still not neglect, and the surface must not render it
    #: as a long silence.
    last_human_input_age: Optional[float] = None
    #: Absolute epoch when the terminal's prompt input line was last submitted
    #: in the transcript tail, or None. Narrower than `last_human_input_age`:
    #: excludes `AskUserQuestion`/tool results and Esc interrupt markers.
    last_prompt_submitted_at: Optional[float] = None
    #: Seconds since this transcript began, or None. See `attended_seconds`.
    session_age: Optional[float] = None
    #: The hand-over the agent declared at the end of its finished turn —
    #: `need_input`, `all_done`, or None. See `_HANDOVER_RE`. Only the class
    #: crosses the API; the line itself is session content and is never logged.
    handover: Optional[str] = None
    #: The words after the marker. Session content like `excerpt`: shown, never written down.
    handover_text: Optional[str] = None


#: The entry kinds that ARE the conversation. Anything else that carries a `message`
#: is a copy of one, not a turn.
TURN_ENTRY_TYPES = ("assistant", "user")


def _replayed(entry: Dict) -> bool:
    """True for a log entry that copies an earlier message instead of being a turn.

    Measured 2026-12-06 on runtime-written session logs: an `api-request-blob` entry
    (53 in one log, no `timestamp`, no `isSidechain`) carries `message` with
    `role: "assistant"` and the request's `tool_use` blocks. It lands AFTER the
    call's `tool_result`, and the bounded tail often starts between the two — so the
    old call read as outstanding, a finished desk showed `working` with tool `Bash`,
    and idle-close kept it as busy. An entry with no `type` stays a turn: fixtures
    and older runtimes write the role only in `message`.
    """
    kind = entry.get("type")
    return kind is not None and kind not in TURN_ENTRY_TYPES


def _tail(path: str, limit: int = TAIL_BYTES) -> Optional[List[str]]:
    """The last `limit` bytes of a file, as whole lines.

    Returns None when the file cannot be read at all — which is a different
    answer from "the file is empty", and the caller must not collapse the two.
    """
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as fh:
            if size > limit:
                fh.seek(size - limit)
                fh.readline()  # discard the partial line the seek landed inside
            raw = fh.read()
    except OSError as exc:
        logger.debug("fleet state: cannot tail %s: %s", path, exc)
        return None
    text = raw.decode("utf-8", errors="replace")
    return text.splitlines()


#: How much of the last utterance the tile carries. Long enough to recognise
#: what is going on, short enough that a tile stays a tile — the density rule
#: in `ui-quality.md` is about the first screenful answering the question.
EXCERPT_CHARS = 240


def _last_text(lines: List[str], limit: int = EXCERPT_CHARS) -> tuple[Optional[str], Optional[str]]:
    """`_last_said` without the time."""
    return _last_said(lines, limit)[:2]


def _last_said(
    lines: List[str], limit: int = EXCERPT_CHARS, *, people_only: bool = False,
) -> tuple[Optional[str], Optional[str], Optional[str]]:
    """The last thing actually SAID in this session, by whom, and its timestamp as written.

    With `people_only` a user turn the runtime or the framework wrote (a task notification, a stop
    hook's feedback) is passed over: it is not somebody who has read what the agent said before it.

    Read backwards from the tail the state pass already loaded, so this costs
    no extra I/O — the file is read once for both answers.

    What counts as "said" is text a person would recognise: an assistant's
    prose or a user's message. Tool calls, tool results and thinking blocks are
    skipped, because a tile showing `Bash` tells the reader nothing they do not
    already get from the state line, and a tile showing a thinking block shows
    something the conversation never contained.

    Returns three `None`s when nothing qualifies. That is deliberately not
    `("", ...)`: a tail made entirely of tool traffic means *nothing was said
    recently*, and an empty string on the tile would read as *nothing was ever
    said* — the false-absence class this module already refuses for state.
    """
    for line in reversed(lines):
        line = line.strip()
        if not line or not line.startswith("{"):
            continue
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if not isinstance(entry, dict):
            continue
        etype = entry.get("type")
        if people_only and etype in ("user", "USER_INPUT") and _human_entry_epoch(line) is None:
            continue
        if etype in AGY_ENTRY_TYPES:
            if etype == "PLANNER_RESPONSE":
                raw_text = entry.get("content")
                if isinstance(raw_text, str):
                    text = " ".join(raw_text.split())
                    if text:
                        if len(text) > limit:
                            text = text[: limit - 1].rstrip() + "\u2026"
                        return text, "agent", entry.get("created_at")
            elif etype == "USER_INPUT" and entry.get("source") == "USER_EXPLICIT":
                text = " ".join(_agy_user_text(entry.get("content")).split())
                if text:
                    if len(text) > limit:
                        text = text[: limit - 1].rstrip() + "\u2026"
                    return text, "user", entry.get("created_at")
            continue
        if _replayed(entry):
            continue
        message = entry.get("message")
        if not isinstance(message, dict):
            continue
        role = message.get("role")
        if role not in ("assistant", "user"):
            continue
        content = message.get("content")
        # A string content is the plain-text shape; a list is the block shape.
        blocks = [{"type": "text", "text": content}] if isinstance(content, str) else content
        if not isinstance(blocks, list):
            continue
        for block in reversed(blocks):
            if not isinstance(block, dict) or block.get("type") != "text":
                continue
            text = block.get("text")
            if not isinstance(text, str):
                continue
            text = " ".join(text.split())
            if not text:
                continue
            if len(text) > limit:
                text = text[: limit - 1].rstrip() + "\u2026"
            return text, ("agent" if role == "assistant" else "user"), entry.get("timestamp")
    return None, None, None


def _last_handover(lines: List[str]) -> Optional[str]:
    """The class of `_last_declaration`, or None."""
    found = _last_declaration(lines)
    return found[0] if found else None


def _last_declaration(lines: List[str]) -> Optional[tuple]:
    """The hand-over marker of the turn that ended last and the words after it, or None.

    Reads the agent's text AFTER its last tool traffic — the closing message of
    the turn, which may span several text blocks or entries — and matches
    `_HANDOVER_RE` against it unflattened, because the marker is a LINE start.

    None when the last thing said was said by a PERSON: an answer typed after
    the marker is the request being met, and keeping the mark would hold a
    question open that the reader already closed.
    """
    texts: List[str] = []
    for line in reversed(lines):
        line = line.strip()
        if not line or not line.startswith("{"):
            continue
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if not isinstance(entry, dict):
            continue
        etype = entry.get("type")
        if etype in AGY_ENTRY_TYPES:
            if etype == "USER_INPUT" and entry.get("source") == "USER_EXPLICIT":
                if _agy_user_text(entry.get("content")) and not texts:
                    return None
                break
            if etype == "GENERIC":
                break
            if etype == "PLANNER_RESPONSE":
                if entry.get("tool_calls"):
                    break
                raw_text = entry.get("content")
                if isinstance(raw_text, str) and raw_text.strip():
                    texts.append(raw_text)
            continue
        if _replayed(entry):
            continue
        message = entry.get("message")
        if not isinstance(message, dict):
            continue
        # The entry's own `type` stands in when the message carries no role.
        role = message.get("role") or entry.get("type")
        content = message.get("content")
        blocks = [{"type": "text", "text": content}] if isinstance(content, str) else content
        if not isinstance(blocks, list):
            continue
        if role == "user":
            said = any(
                isinstance(b, dict) and b.get("type") == "text"
                and isinstance(b.get("text"), str) and b["text"].strip()
                for b in blocks
            )
            if said and not texts:
                return None
            # A tool result or a person's message ends the closing stretch.
            break
        if role != "assistant":
            continue
        stop = False
        for block in reversed(blocks):
            if not isinstance(block, dict):
                continue
            if block.get("type") == "tool_use":
                stop = True
                break
            if block.get("type") == "text" and isinstance(block.get("text"), str):
                texts.append(block["text"])
        if stop:
            break
    for text in texts:
        said = {}
        for match in _HANDOVER_RE.finditer(text):
            words = text[match.end():].split("\n\n", 1)[0].strip(" *\n")
            said[_HANDOVER_OF[" ".join(match.group(1).upper().split())]] = words[:HANDOVER_TEXT_CHARS]
        for kind in _HANDOVER_ORDER:
            if kind in said:
                return kind, said[kind]
    return None


#: How a turn begins that the framework TYPED into a session's terminal. The runtime records
#: such a turn as `origin.kind: human`, `promptSource: typed`, because a keystroke is all it
#: can see. Measured 2026-12-24: 9 of 18 work agents read as "the operator took over" on the
#: auto-clear watcher's own text, and were never closed (B-400). The two start prompts are
#: held equal to `mandate_delivery` by a test.
INJECTED_PREFIXES = (
    "[fleet]",
    "[set-agent-comm]",
    "You were started as this project's desk.",
    "You were started by another agent with a mandate.",
    "Autopilot continue after an automatic /clear",
    "IDLE WAIT RELOADED",
    "This session is being continued from a previous conversation",
    "The auto-answer chose this next step on the owner's behalf",
)

from .question_relay import (
    extract_human_backfill_answers as _extract_human_backfill_answers,
    is_auto_answer_text as _is_auto_answer_text,
)

#: Formats of `AskUserQuestion` results (B-418).
_ASK_ANSWERED_PREFIXES = ("Your questions have been answered:", "The user answered:")
_ASK_ANSWER_PAIR = re.compile(r'"=\s*"(.*?)"(?=\s*(?:,\s*"|\.\s+[A-Z]|\.?\s*$))', re.S)

#: Commands the watcher types itself. A person types them too, and nothing in the entry
#: tells the two apart, so they are not evidence of a person. `/handoff` counts as the
#: watcher's only without an argument: that is the form it types.
_WATCHER_COMMAND_RE = re.compile(r"<command-name>/(clear|compact|handoff)</command-name>")
#: The same commands as `agy` records them: the bare text, no wrapper (B-468).
_WATCHER_COMMAND_TEXTS = ("/clear", "/compact", "/handoff")
_COMMAND_ARGS_RE = re.compile(r"<command-args>\s*[^\s<]")
#: A long typed text is recorded inside this wrapper.
_PASTED_RE = re.compile(r"^<pasted_content[^>]*>\s*(.*?)\s*(?:</pasted_content[^>]*>\s*(.*))?$", re.DOTALL)


def _is_human_backfill_answer(text: str) -> bool:
    """True when a pulled-in `[fleet] Your question(s) … answered` line carries at least
    one answer not written by the auto-answer decider (B-418, B-362)."""
    human = _extract_human_backfill_answers(text)
    return bool(human)


def _is_injected(text: str) -> bool:
    """True when the framework, not a person, wrote this turn."""
    text = text.strip()
    if text in _WATCHER_COMMAND_TEXTS:
        return True
    command = _WATCHER_COMMAND_RE.search(text) if text.startswith("<command-") else None
    if command is not None:
        return command.group(1) != "handoff" or _COMMAND_ARGS_RE.search(text) is None
    pasted = _PASTED_RE.match(text)
    if pasted is not None:
        if (pasted.group(2) or "").strip():
            return False  # somebody wrote below the paste
        text = pasted.group(1)
    if _is_human_backfill_answer(text):
        return False
    return text.startswith(INJECTED_PREFIXES)


def _human_question_answer_epoch(entry: Dict[str, Any], blocks: Optional[List[Any]]) -> Optional[float]:
    """Epoch of an `AskUserQuestion` answer given by a person, or None (B-418).

    Distinguishes a person's answer (at the terminal, dashboard, or Discord) from one written
    by the auto-answer decider (marked `[via auto-answer]`). An ordinary tool result such as
    `Bash` or `Read` carries a non-question `toolUseResult` and is always rejected here so
    quoted text inside a file read or command output can never count as a person.
    """
    if isinstance(blocks, list) and any(
        isinstance(b, dict) and b.get("type") == "tool_result" and b.get("is_error")
        for b in blocks
    ):
        return None
    tur = entry.get("toolUseResult")
    if tur is not None:
        if not (isinstance(tur, dict) and "questions" in tur and isinstance(tur.get("answers"), dict)):
            return None
        vals = [v.strip() for v in tur["answers"].values() if isinstance(v, str) and v.strip()]
        if vals and any(not _is_auto_answer_text(v) for v in vals):
            return _epoch(entry.get("timestamp"))
        return None
    if not isinstance(blocks, list):
        return None
    for b in blocks:
        if not isinstance(b, dict) or b.get("type") != "tool_result" or b.get("is_error"):
            continue
        raw = b.get("content")
        if isinstance(raw, list):
            text = " ".join(
                part.get("text", "") for part in raw
                if isinstance(part, dict) and part.get("type") == "text"
            )
        elif isinstance(raw, str):
            text = raw
        else:
            continue
        if not text.startswith(_ASK_ANSWERED_PREFIXES):
            continue
        vals = [a.strip() for a in _ASK_ANSWER_PAIR.findall(text) if a.strip()]
        if vals and any(not _is_auto_answer_text(v) for v in vals):
            return _epoch(entry.get("timestamp"))
    return None


def _human_entry_epoch(line: str) -> Optional[float]:
    """The epoch of one transcript line if it is a HUMAN entry, else None.

    A "human entry" is a `user` entry carrying typed TEXT or a person's answer to an
    `AskUserQuestion` call (B-418). Other tool results and auto-answer decider replies
    (`[via auto-answer]`) are not a person — reading those as human input would make every
    busy or auto-answered agent look freshly attended, which is the reassuring direction.
    A `<command-name>` wrapper is a slash command the person typed, so it counts — except
    the ones the auto-clear watcher types, and the texts the framework types: `_is_injected`.

    One definition, shared by the tail measurement and the deep search, so the
    two cannot disagree about what a person is.
    """
    line = line.strip()
    if not line or not line.startswith("{"):
        return None
    try:
        entry = json.loads(line)
    except ValueError:
        return None
    if not isinstance(entry, dict):
        return None
    if entry.get("type") == "USER_INPUT":
        if entry.get("source") != "USER_EXPLICIT":
            return None
        said = _agy_user_text(entry.get("content"))
        if not said or _is_injected(said):
            return None
        return _epoch(entry.get("created_at"))
    if entry.get("type") != "user" or entry.get("isSidechain"):
        return None
    # So do the harness's own turns. Measured 2026-11-23 on a live transcript: a
    # stop-hook feedback (`isMeta: true`) and a background task's notification
    # (`origin.kind: "task-notification"`) both passed as a PERSON, so every time an
    # agent's bus watch fired it looked freshly attended — and idle-close, which keys
    # on this, never closed an agent that kept a watch (B-205). The runtime states
    # who produced a turn in `origin.kind`; where it does, only `human` is a person.
    # Where it does not (an older runtime), the text rule below still decides.
    # A compaction's summary carries neither mark, and the model wrote it.
    if entry.get("isMeta") or entry.get("isCompactSummary"):
        return None
    origin = entry.get("origin")
    if isinstance(origin, dict) and origin.get("kind") not in (None, "human"):
        return None
    message = entry.get("message")
    if not isinstance(message, dict):
        return None
    content = message.get("content")
    blocks = [{"type": "text", "text": content}] if isinstance(content, str) else content
    if not isinstance(blocks, list):
        return None
    # A tool result wears the user's clothes. It is the agent's own traffic — EXCEPT an
    # `AskUserQuestion` answer given by a person (B-418).
    if entry.get("toolUseResult") is not None:
        return _human_question_answer_epoch(entry, blocks)
    texts = [b["text"] for b in blocks
             if isinstance(b, dict) and b.get("type") == "text" and isinstance(b.get("text"), str)
             and b["text"].strip()]
    if texts:
        if _is_injected("\n".join(texts)):
            return None
        return _epoch(entry.get("timestamp"))
    return _human_question_answer_epoch(entry, blocks)


#: Claude Code user entries that do NOT come from submitting the terminal prompt box.
_NON_PROMPT_PREFIXES = (
    "[Request interrupted by user",
    "<local-command-stdout>",
    "<local-command-caveat>",
)


def _prompt_submitted_epoch(line: str) -> Optional[float]:
    """Epoch of one transcript line if it proves the terminal's prompt input line was submitted.

    Narrower than `_human_entry_epoch`: excludes `AskUserQuestion`/tool results (which can be
    answered from Discord or the dashboard without touching the input box) and Esc interrupt
    markers (`[Request interrupted by user...]`, which may leave a typed draft standing).
    """
    line = line.strip()
    if not line or not line.startswith("{"):
        return None
    try:
        entry = json.loads(line)
    except ValueError:
        return None
    if not isinstance(entry, dict):
        return None
    if entry.get("type") == "USER_INPUT":
        if entry.get("source") != "USER_EXPLICIT":
            return None
        said = _agy_user_text(entry.get("content"))
        if not said or said.startswith(_NON_PROMPT_PREFIXES):
            return None
        return _epoch(entry.get("created_at"))
    if entry.get("type") != "user" or entry.get("isSidechain"):
        return None
    if entry.get("isMeta") or entry.get("isCompactSummary"):
        return None
    origin = entry.get("origin")
    if isinstance(origin, dict) and origin.get("kind") not in (None, "human"):
        return None
    if entry.get("promptSource") not in (None, "typed", "suggestion_accepted"):
        return None
    if entry.get("toolUseResult") is not None:
        return None
    message = entry.get("message")
    if not isinstance(message, dict):
        return None
    content = message.get("content")
    blocks = [{"type": "text", "text": content}] if isinstance(content, str) else content
    if not isinstance(blocks, list):
        return None
    texts = [
        b["text"] for b in blocks
        if isinstance(b, dict) and b.get("type") == "text" and isinstance(b.get("text"), str)
        and b["text"].strip()
    ]
    if not texts:
        return None
    joined = "\n".join(texts).strip()
    if joined.startswith(_NON_PROMPT_PREFIXES):
        return None
    return _epoch(entry.get("timestamp"))


def _newest_prompt_submitted_epoch(lines: List[str]) -> Optional[float]:
    """The epoch of the newest submitted-prompt entry in `lines`, or None."""
    for line in reversed(lines):
        epoch = _prompt_submitted_epoch(line)
        if epoch is not None:
            return epoch
    return None


def _newest_human_epoch(lines: List[str]) -> Optional[float]:
    """The epoch of the newest human entry in `lines`, or None."""
    for line in reversed(lines):
        epoch = _human_entry_epoch(line)
        if epoch is not None:
            return epoch
    return None


def _last_human_input(lines: List[str], now: float) -> Optional[float]:
    """Seconds since a person last wrote into this session, from `lines` alone.

    The signal that separates *the agent I am working with* from *the one I let
    go*, and it is a different question from how long the agent has been
    waiting. Measured on the live fleet 2026-08-28: 0.2, 9.5 and 129.9 minutes
    across three sessions whose waits said far less about which one mattered.

    Returns None when `lines` hold no human entry. The state pass does not stop
    there — see `_deep_human_epoch`.
    """
    epoch = _newest_human_epoch(lines)
    if epoch is None:
        return None
    return max(0.0, now - epoch)


#: A deep search that reads more than this is logged at WARNING: it is a
#: transcript big enough that its cold start is worth noticing.
DEEP_SEARCH_WARN_BYTES = 64 * 1024 * 1024

#: `{path: (inode, size_searched, epoch | None)}` — the deep search's memory.
#: Process memory only, and a timestamp per path, never message text: nothing
#: derived from a transcript is persisted (the boundary in CLAUDE.md).
_human_cache: Dict[str, tuple] = {}
_human_cache_lock = threading.Lock()

#: Bytes read by deep searches since start. Read by tests to prove a cached
#: answer was reused without reading, and by nothing else.
deep_search_bytes_read = 0


def _search_backwards(path: str, lower: int, upper: int, *, strict: bool = False) -> Optional[float]:
    """The newest human entry between byte offsets `lower` and `upper`.

    Read backwards in `TAIL_BYTES` chunks and stopped at the first hit. A line
    crossing a chunk boundary is carried into the next (earlier) chunk, so no
    entry is split; a line crossing `lower` is parsed from `lower` and fails as
    JSON, which only drops a line the earlier search already read whole.
    """
    global deep_search_bytes_read
    if upper <= lower:
        return None
    read = 0
    carry = b""
    pos = upper
    try:
        with open(path, "rb") as fh:
            while pos > lower:
                start = max(lower, pos - TAIL_BYTES)
                fh.seek(start)
                chunk = fh.read(pos - start)
                read += len(chunk)
                data = chunk + carry
                if start > lower:
                    cut = data.find(b"\n")
                    if cut < 0:
                        carry, body = data, b""
                    else:
                        carry, body = data[:cut], data[cut + 1:]
                else:
                    carry, body = b"", data
                for raw in reversed(body.split(b"\n")):
                    epoch = _human_entry_epoch(raw.decode("utf-8", errors="replace"))
                    if epoch is not None:
                        return epoch
                pos = start
            return None
    except OSError as exc:
        logger.debug("fleet state: deep human search cannot read %s: %s", path, exc)
        if strict:
            raise
        return None
    finally:
        deep_search_bytes_read += read
        if read >= DEEP_SEARCH_WARN_BYTES:
            logger.warning("fleet state: deep human search read %d bytes of %s", read, path)
        elif read:
            logger.debug("fleet state: deep human search read %d bytes of %s", read, path)


def _deep_human_epoch(path: str, tail_epoch: Optional[float]) -> Optional[float]:
    """The newest human entry in the WHOLE transcript, remembered by growth.

    The tail is bounded, and a long tool run fills it: measured 2026-10-19, the
    tail-only value was absent for 6 of 19 live agents, one of them working.
    This answers from the cache while the file only grows (design D5 of
    `fleet-latest-mode`):

    - the tail found a human entry → it is the newest; refresh the cache with it;
    - same inode, grown, and every new byte lies inside the tail just read → the
      cached answer is still the newest, reuse it without reading;
    - same inode, grown past the tail → read only the gap the tail did not cover;
    - inode changed, file shrank, or no entry → search the whole file once.
    """
    try:
        st = os.stat(path)
    except OSError as exc:
        logger.debug("fleet state: deep human search cannot stat %s: %s", path, exc)
        return tail_epoch
    size, inode = st.st_size, st.st_ino
    if tail_epoch is not None:
        with _human_cache_lock:
            _human_cache[path] = (inode, size, tail_epoch)
        return tail_epoch

    with _human_cache_lock:
        cached = _human_cache.get(path)
    tail_start = max(0, size - TAIL_BYTES)
    if cached is not None and cached[0] == inode and size >= cached[1]:
        _, searched, epoch = cached
        if tail_start > searched:
            # Up to the END, not to the tail's start: the line the tail's seek
            # landed inside was discarded by `_tail`, so the tail did not read
            # it whole. Re-reading the tail once costs at most `TAIL_BYTES`.
            found = _search_backwards(path, searched, size)
            if found is not None:
                epoch = found
    else:
        if cached is not None:
            logger.debug("fleet state: deep human cache invalidated for %s", path)
        epoch = _search_backwards(path, 0, size)
    with _human_cache_lock:
        _human_cache[path] = (inode, size, epoch)
    return epoch


#: `{path: (inode, epoch)}` — when each transcript began. It never changes for a file.
_started_cache: Dict[str, tuple] = {}


def _session_started_epoch(path: str) -> Optional[float]:
    """The first timestamp in a transcript, or None when its head holds none."""
    try:
        inode = os.stat(path).st_ino
        cached = _started_cache.get(path)
        if cached is not None and cached[0] == inode:
            return cached[1]
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            for _ in range(200):
                line = fh.readline()
                if not line:
                    return None  # still being written: ask again next time
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                epoch = _epoch(entry.get("timestamp")) if isinstance(entry, dict) else None
                if epoch is not None:
                    _started_cache[path] = (inode, epoch)
                    return epoch
    except OSError as exc:
        logger.debug("fleet state: cannot read the head of %s: %s", path, exc)
    return None


def last_human_epoch(path: str) -> Optional[float]:
    """When a person last wrote into this transcript, or None when nobody did.

    Raises OSError where it cannot be read: "nobody wrote" and "nobody could look" are two answers.
    """
    return _search_backwards(path, 0, os.path.getsize(path), strict=True)


def attended_seconds(row: Dict) -> Optional[float]:
    """Seconds since a person was last known to be at this session, from a listing row.

    Their last input; when the transcript holds none, the session's own age. A `/clear`
    starts a new transcript with nobody in it yet, so "no input here" is not "unattended
    for ever": the session's age is the longest silence that was actually observed. For a
    reader about to close or type into a session, that is the careful answer.
    """
    for key in ("last_human_input_seconds", "session_age_seconds"):
        value = row.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return float(value)
    return None


def prune_human_cache(live_paths) -> None:
    """Forget transcripts no longer listed, so the caches are bounded by the fleet."""
    keep = set(p for p in live_paths if p)
    for path in [p for p in list(_started_cache) if p not in keep]:
        _started_cache.pop(path, None)
    with _human_cache_lock:
        for path in [p for p in _human_cache if p not in keep]:
            del _human_cache[path]


def _open_agy_calls(entry: dict, status: str, opened: Dict[str, dict]) -> Set[str]:
    """Open the calls an `agy` reply makes, each under the step its result will have.

    B-407. `agy` writes the reply as `DONE` the moment it is generated, calls included, and the
    result of call i as a `GENERIC` step numbered reply + 1 + i. Nothing in the log ever says
    `WAITING`. Measured 2026-12-24 over 400 transcripts: 6857 of 6857 `DONE` replies with calls
    follow that numbering, and the three replies without results were `ERROR` or `CANCELED`.
    """
    step, calls = entry.get("step_index"), entry.get("tool_calls")
    if status != "DONE" or not isinstance(step, int) or not isinstance(calls, list):
        return set()
    keys: Set[str] = set()
    for offset, call in enumerate(calls):
        if isinstance(call, dict):
            key = f"agy:{step + 1 + offset}"
            opened[key] = {"name": call.get("name"), "timestamp": entry.get("created_at"),
                           "unanswered": True}
            keys.add(key)
    return keys


def _without_abandoned_agy_calls(outstanding: Dict[str, dict], record: Optional[Dict]) -> Dict[str, dict]:
    """Drop the `agy` calls nobody will answer: the session went idle after they were made.

    An agent stopped at a prompt and then resumed in a new process has such a call at the end of
    its log for ever. A background command is not one of them: it goes on in an idle session.
    """
    if not record or record.get("harness") != "agy" or record.get("status") != STATUS_IDLE:
        return outstanding
    idle_ms = record.get("statusUpdatedAt")
    if not isinstance(idle_ms, (int, float)):
        return outstanding
    return {
        key: meta for key, meta in outstanding.items()
        if not (meta.get("unanswered") and (_epoch(meta.get("timestamp")) or 0.0) <= idle_ms / 1000)
    }


def _outstanding_calls(lines: List[str]) -> tuple[Dict[str, dict], bool]:
    """Tool calls in the tail with no matching result.

    Returns (outstanding by tool_use id, saw_any_entry).

    Sidechain entries are skipped: a session's own task children are out of this
    capability's scope, and counting their calls would report the parent as
    working on a tool it never invoked.
    """
    opened: Dict[str, dict] = {}
    closed: Set[str] = set()
    agy_task_to_key: Dict[str, str] = {}
    agy_calls: Set[str] = set()
    saw = False

    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if not isinstance(entry, dict):
            continue
        saw = True
        etype = entry.get("type")
        if etype in AGY_ENTRY_TYPES:
            step_key = f"agy:{entry.get('step_index', len(opened))}"
            agy_calls.discard(step_key)  # its result is here; a RUNNING one stays open below
            status = str(entry.get("status") or "").upper()
            if etype == "SYSTEM_MESSAGE":
                content = entry.get("content")
                if isinstance(content, str):
                    for match in _AGY_TASK_DONE_RE.finditer(content):
                        key = agy_task_to_key.get(match.group(1))
                        if key:
                            closed.add(key)
                continue
            if etype == "USER_INPUT" and entry.get("source") == "USER_EXPLICIT":
                # A new human turn supersedes any historical open `agy` step.
                for k in opened:
                    if k.startswith("agy:"):
                        closed.add(k)
                continue
            if etype == "PLANNER_RESPONSE" and status == "DONE" and not entry.get("tool_calls"):
                # A completed final assistant reply means earlier backgrounded `GENERIC`
                # steps from previous tool rounds (which `agy` never appends a second
                # `DONE` line for) are no longer blocking the turn.
                if isinstance(entry.get("content"), str) and entry["content"].strip():
                    for k in opened:
                        if k.startswith("agy:"):
                            closed.add(k)
                continue
            if status in AGY_ACTIVE_STATUSES:
                tool_name = None
                calls = entry.get("tool_calls")
                if isinstance(calls, list) and calls and isinstance(calls[0], dict):
                    tool_name = calls[0].get("name")
                opened[step_key] = {
                    "name": tool_name or entry.get("tool_name") or etype.lower(),
                    "timestamp": entry.get("created_at"),
                }
                if etype == "GENERIC" and isinstance(entry.get("content"), str):
                    m = _AGY_TASK_ID_RE.search(entry["content"])
                    if m:
                        agy_task_to_key[m.group(1)] = step_key
            elif step_key in opened:
                closed.add(step_key)
            if etype == "PLANNER_RESPONSE":
                # The next reply comes only after every call was answered, so an older
                # unanswered one is not open any more.
                closed.update(agy_calls)
                agy_calls = _open_agy_calls(entry, status, opened)
            continue
        if entry.get("isSidechain") or _replayed(entry):
            continue
        content = (entry.get("message") or {}).get("content")
        if not isinstance(content, list):
            continue
        for block in content:
            if not isinstance(block, dict):
                continue
            kind = block.get("type")
            if kind == "tool_use":
                call_id = block.get("id")
                if call_id:
                    opened[call_id] = {
                        "name": block.get("name"),
                        "timestamp": entry.get("timestamp"),
                    }
            elif kind == "tool_result":
                result_for = block.get("tool_use_id")
                if result_for:
                    closed.add(result_for)

    return {cid: meta for cid, meta in opened.items() if cid not in closed}, saw


def _age_seconds(iso_timestamp: Optional[str], now: Optional[float] = None) -> Optional[float]:
    if not iso_timestamp:
        return None
    try:
        from datetime import datetime

        parsed = datetime.fromisoformat(str(iso_timestamp).replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return None
    reference = now if now is not None else time.time()
    return max(0.0, reference - parsed.timestamp())


#: `resumed_since` verdicts. Three, not a boolean — see the function.
RESUMED = "resumed"
NOT_RESUMED = "not-resumed"
RESUMPTION_UNKNOWN = "unknown"


def _epoch(iso_timestamp) -> Optional[float]:
    """An ISO timestamp as epoch seconds, or None when it cannot be parsed.

    A number passes through unchanged: the attention queue records its
    blockage points as epochs taken from the log's mtime, and making every
    caller format one into ISO just to have it parsed back is a conversion
    that exists only to satisfy a signature.
    """
    if isinstance(iso_timestamp, (int, float)) and not isinstance(iso_timestamp, bool):
        return float(iso_timestamp)
    if not iso_timestamp:
        return None
    try:
        from datetime import datetime

        return datetime.fromisoformat(str(iso_timestamp).replace("Z", "+00:00")).timestamp()
    except (ValueError, TypeError):
        return None


#: Who is expected to speak next, measured from the log's last substantive entry.
FLOOR_AGENT = "agent"      # the agent owes the next utterance — it is mid-turn
FLOOR_PERSON = "person"    # the agent spoke last; a person may be the next mover
FLOOR_UNKNOWN = "unknown"  # unreadable, empty, or a tail that says nothing


def who_has_the_floor(session_log: Optional[str]) -> str:
    """Whose turn it is, from the log alone.

    ## Why this exists, and why the outstanding-call test is not enough

    Measured 2026-08-20 on a live session that the screen showed as
    `Running 2 shell commands… Razzmatazzing… (10m 9s)`: the log carried NO
    outstanding tool call, because the runtime writes a `tool_use` and its
    `tool_result` together rather than at the moment the call starts. So an
    agent that is visibly working reads as `quiet`, and PM mode put it in front
    of a person as something waiting on them.

    The floor is measurable even when the outstanding call is not. A
    `tool_result` is never the end of a turn — the model always speaks after
    one. A user entry with no reply after it is the same: the agent owes the
    answer. Only a log whose last substantive entry is the AGENT'S OWN
    utterance can be waiting on a person at all.

    Measured across 18 live agents the same day: 11 `person`, 5 `agent`
    (including this session, mid-command), 1 unknown — and the three the mode
    had wrongly queued were all `agent`.
    """
    lines = _tail(session_log) if session_log else None
    if not lines:
        return FLOOR_UNKNOWN
    floor = FLOOR_UNKNOWN
    for line in lines:
        try:
            entry = json.loads(line)
        except (ValueError, TypeError):
            continue
        if not isinstance(entry, dict):
            continue
        etype = entry.get("type")
        if etype in AGY_ENTRY_TYPES:
            if etype == "USER_INPUT" or etype == "GENERIC":
                floor = FLOOR_AGENT
            elif etype == "PLANNER_RESPONSE":
                if entry.get("tool_calls"):
                    floor = FLOOR_AGENT
                elif isinstance(entry.get("content"), str) and entry["content"].strip():
                    floor = FLOOR_PERSON
            continue
        if _replayed(entry):
            continue
        if entry.get("isSidechain"):
            continue  # a subagent's turn is not the parent's floor
        message = entry.get("message") or {}
        role = message.get("role") or entry.get("type")
        content = message.get("content")
        blocks = content if isinstance(content, list) else []
        if role == "assistant":
            if any(b.get("type") == "tool_use" for b in blocks):
                floor = FLOOR_AGENT     # a call was made; its result is owed back
            elif any(b.get("type") == "text" and (b.get("text") or "").strip() for b in blocks):
                floor = FLOOR_PERSON
        elif role == "user":
            # A tool result and a typed prompt are the same shape here: in both
            # cases the next word is the agent's.
            if blocks or isinstance(content, str):
                floor = FLOOR_AGENT
    return floor


def resumed_since(session_log: Optional[str], since: Optional[str]) -> str:
    """Has this agent taken a new turn since `since`?

    The question the attention queue asks to decide whether a person dealt with
    the item on screen. Three answers, and the third is why this is not a bool:
    an unreadable log, an unparsable point, or a tail that does not reach back
    far enough are all *no information*, and reporting them as `not-resumed`
    would freeze the queue on an item nobody can ever clear.

    ## A new USER entry is not resumption, and that is the whole finding

    Measured on a live log 2026-08-19: interrupting a session writes a `user`
    entry whose text is `[Request interrupted by user]`. So the obvious test —
    *did the person type something* — reads an abandoned turn as an answered
    one, and pressing Esc would advance the queue. The alternative repair, a
    list of the runtime's synthetic markers, is a second copy of somebody else's
    format and drifts the day they add one.

    What this measures instead is the EFFECT: the agent moved. An assistant
    utterance, or a fresh tool call, recorded after `since`. Nothing a person
    types counts, which also makes it indifferent to whatever the runtime
    invents next.

    ## Why the boundary has to be visible for a negative

    The tail is bounded (`TAIL_BYTES`). If its earliest entry is already newer
    than `since`, entries between the two were never read — and one of them
    could be the assistant utterance being looked for. A positive is still safe
    (finding one is finding one); a negative is not, so it returns unknown.
    """
    if session_log is None or not os.path.exists(session_log):
        return RESUMPTION_UNKNOWN
    point = _epoch(since)
    if point is None:
        return RESUMPTION_UNKNOWN
    lines = _tail(session_log)
    if lines is None:
        return RESUMPTION_UNKNOWN

    earliest: Optional[float] = None
    for line in lines:
        line = line.strip()
        if not line or not line.startswith("{"):
            continue
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if not isinstance(entry, dict) or entry.get("isSidechain"):
            continue
        if entry.get("type") in AGY_ENTRY_TYPES:
            stamp = _epoch(entry.get("created_at"))
            if stamp is None:
                continue
            if earliest is None or stamp < earliest:
                earliest = stamp
            if stamp <= point:
                continue
            if entry.get("type") == "PLANNER_RESPONSE":
                if entry.get("tool_calls") or (
                    isinstance(entry.get("content"), str) and entry["content"].strip()
                ):
                    return RESUMED
            continue
        stamp = _epoch(entry.get("timestamp"))
        if stamp is None:
            continue
        if earliest is None or stamp < earliest:
            earliest = stamp
        if stamp <= point:
            continue
        message = entry.get("message")
        if not isinstance(message, dict):
            continue
        # Both carriers, because both exist and a fixture may set only one.
        # Measured on a real log: where both are present they always agree
        # (231 `user`/`user`, 396 `assistant`/`assistant`), and every entry
        # kind that carries neither has no `message` at all.
        if (message.get("role") or entry.get("type")) != "assistant":
            continue
        content = message.get("content")
        blocks = [{"type": "text", "text": content}] if isinstance(content, str) else content
        if not isinstance(blocks, list):
            continue
        for block in blocks:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "tool_use":
                return RESUMED
            if block.get("type") == "text" and str(block.get("text") or "").strip():
                return RESUMED

    if earliest is None or earliest > point:
        # The tail never reached back to the point, so "nothing found" is not
        # the same as "nothing happened".
        return RESUMPTION_UNKNOWN
    return NOT_RESUMED


def _compose_attention(
    state: AgentState, record: Optional[Dict], reference: float
) -> AgentState:
    """Fill the ATTENTION axis on a state the log already decided.

    The division of labour, which is the design rather than a detail of it:

    - the **log** answers *what is this session stopped on* — an outstanding
      call, and whether it is a question. That is the more specific claim
      wherever it exists, so `asking` and `working` are never overturned here;
    - the **record** answers *is this loop running, and since when*. That is the
      only source for the difference between a turn that ended, a turn that
      ended while a background command runs, and a session held at a permission
      prompt.

    The two compose. A record that contradicts the log loses the STATE and keeps
    its contribution to the axis, because the disagreement is worth showing and
    a dropped fact is not.
    """
    status = record.get("status") if record else None
    background = status == STATUS_SHELL

    if state.state == ASKING:
        # Measured: a question tool is open. No record can make that not so.
        attention = ATTENTION_PROMPT
        wait = _status_age(record, reference)
        if wait is None:
            # The record said nothing; how long the question has been open is
            # the honest fallback, and it is measured from the log.
            wait = state.tool_elapsed
    elif state.state == WORKING:
        attention = ATTENTION_WORKING
        wait = None
    else:
        attention = attention_of(record)
        if (
            state.handover == HANDOVER_NEED_INPUT
            and attention in (ATTENTION_INPUT, ATTENTION_BACKGROUND)
        ):
            # The agent DECLARED it cannot go on without the person — the same
            # fact as an open question tool, said in prose with the family's
            # marker. Raised only from a class that already means the turn
            # ended: a record saying `busy` has moved past the marker.
            attention = ATTENTION_PROMPT
        # Every waiting class gets a duration, `background` included. For it the
        # stamp is the moment the turn ended and the command went to the
        # background, which is exactly when the person started being needed.
        wait = (
            _status_age(record, reference)
            if attention in ATTENTION_WAITING_CLASSES
            else None
        )

    return replace(
        state,
        attention=attention,
        input_wait_seconds=wait,
        runtime_status=status if isinstance(status, str) else None,
        background_running=background,
    )


def _subagent_movement_age(session_log: str, reference: float) -> Optional[float]:
    """Age of the newest write in `<session>/subagents/`, beside the session's own log."""
    folder = os.path.join(os.path.splitext(session_log)[0], "subagents")
    newest = None
    failed: List[OSError] = []
    # Recursive: a workflow's agents write under `subagents/workflows/<run>/`.
    for base, _dirs, names in os.walk(folder, onerror=failed.append):
        for name in names:
            if not name.endswith(".jsonl"):
                continue
            try:
                stamp = os.path.getmtime(os.path.join(base, name))
            except OSError as exc:
                failed.append(exc)
                continue
            newest = stamp if newest is None else max(newest, stamp)
    unreadable = [exc for exc in failed if not isinstance(exc, FileNotFoundError)]
    if unreadable:
        logger.warning("fleet state: subagent logs could not be read (%s)", type(unreadable[0]).__name__)
        return 0.0  # unmeasured counts as just moved: the sweep keeps what it cannot see
    return None if newest is None else max(0.0, reference - newest)


def _apply_declared_wait(state: AgentState, record: Optional[Dict]) -> AgentState:
    """Add *waiting for a person* to a quiet state, from the runtime's record.

    Task 3.8, and the division of labour is the finding rather than the code.
    The log can tell **working from not-working** — an outstanding `tool_use` is
    structural. It cannot tell **stopped at a prompt** from **finished its turn**,
    because both look like a turn that ended. Only the record knows, and the
    record is a declaration.

    So the two are composed rather than ranked: the measurement decides the
    state, and the declaration may refine a QUIET one into `waiting`. A record
    claiming `waiting` while a call is outstanding is a permission prompt when its
    stamp is not older than the call (`_open_prompt`); an older one is contradicted
    and ignored, with the disagreement carried (see `declaration_ignored`).

    **The task asked for a freshness check on the record's timestamps, and there
    is none to make.** Measured 2026-08-19 on 25 live records: `updatedAt` equals
    `statusUpdatedAt` in **22 of 22** that carry both, so the record is written
    only when the status CHANGES. Its timestamp is therefore the age of the
    STATE, not the age of the observation — an agent waiting for three hours
    honestly carries a three-hour-old stamp, and rejecting it as stale would
    throw away the true positives first. (Measured the same day: the one agent
    whose record said `waiting` had a 9.5-hour-old stamp and was genuinely
    quiet.) An mtime cross-check does not work either: **22 of 22** logs had
    moved since their status stamp, so it rejects everything, including that
    true positive.

    Re-measured 2026-08-28 on runtime 2.1.251, and the second half now has a
    cause: **10 of 10** stamps equalled the last log entry's own timestamp, while
    **2 of 10** log files carried an mtime up to 90 minutes later than any entry
    inside them. The mtime moves without the session moving. That is why this
    module keeps `last_movement_age` as the age of the FILE and takes the input
    wait from `statusUpdatedAt` instead — see `_status_age`.

    This function still only promotes `quiet → waiting`. The four-value status is
    read on the separate attention axis (`_compose_attention`), so nothing that
    consumes `state` had to learn a new name to stay correct.

    What is left is the contradiction test above, and it is the one that fires on
    the real staleness: a record still saying `busy` while the log shows no
    outstanding call — measured on this machine, one of 22.
    """
    if not record:
        # No record is NOT "not waiting". The surface must be able to tell an
        # agent reported as not waiting from one nobody could ask.
        return state
    if record.get("status") != WAITING:
        return state
    waiting_for = record.get("waitingFor")
    # `replace`, not a fresh AgentState. Building a new one here dropped every
    # field the caller had already measured — the tile's excerpt among them — so
    # an agent waiting for a person, the one case a reader most wants context
    # for, was the one rendered with none. Found 2026-08-28 while adding a field
    # that would have been silently dropped the same way.
    return replace(
        state,
        state=WAITING,
        waiting_for=str(waiting_for) if waiting_for else None,
    )


def read_state(
    session_log: Optional[str],
    *,
    now: Optional[float] = None,
    record: Optional[Dict] = None,
) -> AgentState:
    """Measure one agent's state from its session log.

    Every path that cannot reach an answer returns `unknown` **with a reason**.
    A missing key and an empty value are distinguished deliberately: a log that
    exists and holds no parsable entry is not the same as a log that is absent,
    and neither is the same as an agent that has finished its turn.
    """
    reference = now if now is not None else time.time()

    def measured(state: AgentState) -> AgentState:
        """Every exit goes through here.

        A return that skips the attention axis is an agent rendered with no
        class at all — which the surface would draw as *unmeasured* while the
        record sitting right there could have answered. One funnel, so a path
        added later cannot forget.
        """
        started = _session_started_epoch(session_log) if session_log else None
        if started is not None:
            state.session_age = max(0.0, reference - started)
        state = _compose_attention(state, record, reference)
        # A question or a permission prompt is the middle of a turn, and has marks of its own.
        if spoke == "agent" and state.state not in (WORKING, ASKING) and state.attention != ATTENTION_WORKING:
            state.said_at = _epoch(said)
        if prompt_submitted_at is not None:
            state.last_prompt_submitted_at = prompt_submitted_at
        return state

    spoke = said = None
    prompt_submitted_at: Optional[float] = None
    if session_log is None:
        return measured(
            AgentState(state=UNKNOWN, reason="no session log is bound to this agent")
        )
    if not os.path.exists(session_log):
        return measured(
            AgentState(state=UNKNOWN, reason="the bound session log does not exist")
        )

    try:
        movement = max(0.0, reference - os.path.getmtime(session_log))
    except OSError as exc:
        logger.warning("fleet state: cannot stat %s: %s", session_log, exc)
        return measured(
            AgentState(state=UNKNOWN, reason="the session log could not be stat'ed")
        )

    subagent_age = _subagent_movement_age(session_log, reference)
    lines = _tail(session_log)
    if lines is None:
        return measured(
            AgentState(
                state=UNKNOWN,
                last_movement_age=movement,
                reason="the session log could not be read",
            )
        )

    excerpt, excerpt_from = _last_text(lines)
    _, spoke, said = _last_said(lines, people_only=True)
    # The tail first; beyond it only when the tail held no person, and from the
    # cache whenever the file has only grown.
    prompt_submitted_at = _newest_prompt_submitted_epoch(lines)
    human_epoch = _deep_human_epoch(session_log, _newest_human_epoch(lines))
    human_age = None if human_epoch is None else max(0.0, reference - human_epoch)

    outstanding, saw_entry = _outstanding_calls(lines)
    outstanding = _without_abandoned_agy_calls(outstanding, record)
    if record and record.get("harness") == "agy" and record.get("status") == STATUS_WAITING and not outstanding:
        # An `agy` prompt always belongs to an open call. Without one the mark is left over.
        record = {**record, "status": STATUS_BUSY}
    if not saw_entry:
        return measured(
            AgentState(
                state=UNKNOWN,
                last_movement_age=movement,
                last_human_input_age=human_age,
                reason="the session log holds no parsable entry",
                # Carried even here: a log with no parsable ENTRY can still hold
                # a readable line, and the excerpt is the one thing that helps a
                # reader work out why the state could not be measured.
                excerpt=excerpt,
                excerpt_from=excerpt_from,
            )
        )

    if not outstanding:
        declared = _last_declaration(lines)
        return measured(
            _apply_declared_wait(
                AgentState(
                    state=QUIET,
                    last_movement_age=movement,
                    subagent_movement_age=subagent_age,
                    last_human_input_age=human_age,
                    excerpt=excerpt,
                    excerpt_from=excerpt_from,
                    # Only a finished turn can hand over — a running one has
                    # not reached its last line yet.
                    handover=declared[0] if declared else None,
                    handover_text=declared[1] if declared else None,
                ),
                record,
            )
        )

    ordered = sorted(
        outstanding.values(),
        key=lambda meta: meta.get("timestamp") or "",
    )

    # A tool that IS a question decides the state, whatever else is open, and it
    # is the one named — see `QUESTION_TOOLS`. Ordering picks the oldest such
    # call rather than the oldest call overall: the question is the reason for
    # the state, so naming a Bash that happens to be older would describe a fact
    # that is not the one the reader needs.
    asking = [m for m in ordered if m.get("name") in QUESTION_TOOLS]
    if asking:
        blocking = asking[0]
        return measured(
            AgentState(
                state=ASKING,
                last_movement_age=movement,
                last_human_input_age=human_age,
                tool=blocking.get("name"),
                tool_elapsed=_age_seconds(blocking.get("timestamp"), reference),
                other_tools=[
                    m.get("name") for m in ordered if m is not blocking and m.get("name")
                ],
                # A record saying `waiting` AGREES with this state, so there is
                # no contradiction to carry — unlike the working case below.
                excerpt=excerpt,
                excerpt_from=excerpt_from,
            )
        )

    first = ordered[0]
    # An `agy` command in the background is open too, and it is not what the person is asked about.
    first = next((m for m in ordered if m.get("unanswered")), first)
    prompt = _open_prompt(record, first.get("timestamp"), reference)
    if prompt:
        # ASKING, not WAITING: a turn is open and the next key answers a question. Whatever acts
        # on agents by itself leaves an asking one alone, and an Esc here would refuse the call.
        return measured(
            AgentState(
                state=ASKING,
                waiting_for=prompt,
                last_movement_age=movement,
                last_human_input_age=human_age,
                tool=first.get("name"),
                tool_elapsed=_age_seconds(first.get("timestamp"), reference),
                other_tools=[m.get("name") for m in ordered if m is not first and m.get("name")],
                excerpt=excerpt,
                excerpt_from=excerpt_from,
            )
        )
    first = ordered[0]
    # A record claiming the prompt is FREE while a call is outstanding is
    # describing a moment that has passed. The measurement wins; the
    # disagreement is carried rather than dropped, and the value it disagreed
    # with is named — `waiting` was the only one named until 2026-08-28, which
    # made the far more common `idle` disagreement invisible.
    declared = (record or {}).get("status")
    ignored = declared if declared in (STATUS_WAITING, STATUS_IDLE, STATUS_SHELL) else None
    return measured(
        AgentState(
            state=WORKING,
            declaration_ignored=ignored,
            last_movement_age=movement,
            last_human_input_age=human_age,
            tool=first.get("name"),
            tool_elapsed=_age_seconds(first.get("timestamp"), reference),
            other_tools=[m.get("name") for m in ordered[1:] if m.get("name")],
            excerpt=excerpt,
            excerpt_from=excerpt_from,
        )
    )
