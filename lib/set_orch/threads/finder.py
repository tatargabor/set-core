"""The finder: which sessions are read, by which model, and what may be stored.

OpenSpec change: thread-ledger-find (tasks 1.3, 2.1-2.7, 4.1, 4.2, 4.4). A settled,
person-driven session of a watched project is reduced to a digest (``digest.py``) and
read once by a model — GLM where the project allows it, Sonnet through the
Anthropic-only headless runner where ``glm_read.deny`` matches. There is NO path from
a denied project to GLM: not on failure, not on timeout, not on budget. A session
unread for three runs falls back to Sonnet (allowed wherever GLM is), never the
other way.

Every candidate must pass the admissibility gate before it is stored: a title, a
state from the fixed set, and a quote that — whitespace normalised — is a substring
of the digest of the session the candidate NAMES. What fails is counted and dropped,
never stored; the finder never closes, drops, removes or reorders any record, and
never touches a record whose source is not ``found``.

The cursor moves only past a session that was read. A call that fails, times out or
never names a session leaves it unread, to be tried again next run; GLM out of
credit ends the GLM part of the run while the Sonnet part still runs.

The LOGGING RULE: log lines, the run summary and ``last_run`` carry counts, project
keys, reader kinds, model names and reason classes only — never a prompt, a quote, a
title, a trace text, a session's words or a path inside a project. A digest is piped
to the reader on STDIN and is never written to a file.
"""

from __future__ import annotations

import fcntl
import fnmatch
import hashlib
import json
import logging
import os
import re
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

from .. import bulk_call, glm_read
from . import digest as tdigest
from . import evalsample
from . import ledger as th
from . import links
from . import transcripts
from . import view as tview

logger = logging.getLogger(__name__)

CURSOR_NAME = "find-cursor.json"
WORK_DIR = "find-work"
LOCK_NAME = "find.lock"
CURSOR_VERSION = 1

KEY_SKIP = "threads.find.skip"
KEY_MARKERS = "threads.find.dictation_markers"

DEFAULT_SETTLE_HOURS = 2.0
DEFAULT_WINDOW_DAYS = 30.0
DEFAULT_BATCH_TOKENS = 24000
DEFAULT_MAX_CALLS = 40
DEFAULT_TIMEOUT_S = 900.0
DEFAULT_GLM_MODEL = "glm-5.3"
DEFAULT_SONNET_MODEL = "sonnet"
#: The effort levels the CLI accepts for ``--effort``. The GLM reader's wall time is
#: its reasoning: measured, one 12 000-character prompt took 125 s at the CLI's
#: default (9 342 output tokens for a 1 900-character answer), 107 s at ``medium``
#: and 9 s at ``low``. On four labelled sessions ``low`` found 24 of 50 items (10 of
#: the 13 marked sure) in 64 s; the CLI's default found 34 (the same 10) in 1 156 s,
#: and with the default batch its first real call timed out. So the default is
#: ``low``: a night that ends. The word ``default`` passes no ``--effort`` at all.
GLM_EFFORTS = ("low", "medium", "high", "xhigh", "max")
GLM_EFFORT_CLI_DEFAULT = "default"
DEFAULT_GLM_EFFORT = "low"
DEFAULT_HOUR = 2
DEFAULT_DIGEST_CHARS = tdigest.DEFAULT_DIGEST_CHARS

#: The fixed state set of a candidate (spec: a-candidate-without-an-exact-quote-is-dropped).
STATE_WORDS = ("never-started", "started-not-finished", "waiting-on-person",
               "handed-to-another-agent", "deferred-on-purpose")

#: The upper bound of a stored quote, on the normalised text.
MAX_QUOTE_CHARS = 600

#: The bulk reader's name in the cursor and the run report. Since 2026-12-22 it runs on agy
#: unless `bulk_model.provider` is `glm`; the word stays so stored cursors keep their meaning.
READER_GLM = "glm"
READER_SONNET = "sonnet"

#: The reader flags shared by both models: headless, no tools, no persistence.
_READER_FLAGS = ["--restricted", "--strict-mcp-config", "--tools", "",
                 "--no-session-persistence", "--disable-slash-commands",
                 "--permission-mode", "dontAsk", "--permission-prompts", "none"]

PROMPT_FILE = Path(__file__).with_name("finder_prompt.txt")
# thread-ledger-asks: the prompt that starts from the person's own lines and answers
# every separate instruction, finished or open. Used when `threads.find.asks` is on.
ASKS_PROMPT_FILE = Path(__file__).with_name("finder_prompt_asks.txt")
# Measured (thread-ledger-asks 3.5, the same 27 sessions): the new prompt raised the
# candidates that quote the person from 1 to 16 on the Sonnet reader and from 2 to 10
# on the GLM reader, where it also halved the agent-said candidates, left a session
# unanswered and doubled the wall time. So the instruction pass is on, and read by
# Sonnet unless `threads.find.asks_reader` says `project`.
DEFAULT_ASKS = "on"
DEFAULT_ASKS_READER = "sonnet"          # or "project": the project's rules choose

Getter = Callable[..., Any]


def _int(value: Any) -> int:
    """A cursor or facts field read as a count: a malformed entry counts as 0, never
    a traceback — one bad entry must not sink a status line or a run."""
    try:
        return int(value or 0)
    except (TypeError, ValueError, OverflowError):   # json accepts Infinity and 1e999
        return 0


class CursorUnreadable(Exception):
    """The cursor file exists but cannot be read or parsed. Reading it as fresh would
    re-read every session of every project in one run; the run refuses instead."""


# --------------------------------------------------------------------------- #
# settings
# --------------------------------------------------------------------------- #

def _num(get: Getter, key: str, default: float) -> float:
    raw = get(key)
    try:
        value = float(raw)
    except (TypeError, ValueError):
        if raw not in (None, ""):
            logger.warning("threads find: %s is not a number; using %s", key, default)
        return default
    return value if value > 0 else default


def _str(get: Getter, key: str, default: str) -> str:
    value = get(key)
    return str(value) if value not in (None, "") else default


def _markers(get: Getter) -> Tuple[str, ...]:
    raw = get(KEY_MARKERS)
    if raw is None:
        return tuple(tdigest.DEFAULT_MARKERS)
    items = [str(x).strip() for x in raw] if isinstance(raw, (list, tuple)) \
        else [x.strip() for x in str(raw).split(",") if x.strip()]
    return tuple(items) or tuple(tdigest.DEFAULT_MARKERS)


def _effort(get: Getter) -> str:
    """``threads.find.glm_effort`` as a level the CLI accepts; empty for the word
    ``default`` (pass no ``--effort``). An unknown word must not reach argv, where
    the CLI would refuse the whole call and every session of the night would read as
    failed — it falls back to the built-in default, with a warning."""
    value = _str(get, "threads.find.glm_effort", DEFAULT_GLM_EFFORT).strip().lower()
    if value == GLM_EFFORT_CLI_DEFAULT:
        return ""
    if value not in GLM_EFFORTS:
        logger.warning("threads find: threads.find.glm_effort is not a known level; "
                       "the built-in default is used")
        return DEFAULT_GLM_EFFORT
    return value


def find_skipped(name: str, get: Getter) -> bool:
    """``threads.find.skip``: fnmatch patterns on the registry name."""
    return any(fnmatch.fnmatchcase(name, pattern)
               for pattern in tview._patterns(get, KEY_SKIP))


@dataclass(frozen=True)
class Settings:
    settle_s: float
    window_s: float
    batch_tokens: float
    max_calls: int
    timeout_s: float
    glm_model: str
    sonnet_model: str
    digest_chars: int
    markers: Tuple[str, ...]
    glm_effort: str = DEFAULT_GLM_EFFORT
    asks: bool = False
    asks_reader: str = DEFAULT_ASKS_READER
    #: agy, glm, or empty: the route names a model this reader cannot run, and `bulk_why` says which.
    bulk_provider: str = bulk_call.GLM
    bulk_why: str = ""


#: Bytes / 3, as `_batch` counts them for agy: 135 000 bytes, which leaves room for the prompt. A larger batch would be refused every night.
MAX_AGY_BATCH_TOKENS = 45_000.0


def settings(get: Getter) -> Settings:
    route = bulk_call.choice(get)
    on_agy = route.provider == bulk_call.AGY
    return Settings(
        bulk_provider=route.provider,
        bulk_why=route.why,
        settle_s=_num(get, "threads.find.settle_hours", DEFAULT_SETTLE_HOURS) * 3600.0,
        window_s=_num(get, "threads.find.window_days", DEFAULT_WINDOW_DAYS) * 86400.0,
        batch_tokens=min(_num(get, "threads.find.batch_tokens", DEFAULT_BATCH_TOKENS),
                         MAX_AGY_BATCH_TOKENS if on_agy else float("inf")),
        max_calls=max(1, int(_num(get, "threads.find.max_calls", DEFAULT_MAX_CALLS))),
        timeout_s=_num(get, "threads.find.timeout_s", DEFAULT_TIMEOUT_S),
        glm_model=route.model if on_agy else _str(get, "threads.find.glm_model", route.model or DEFAULT_GLM_MODEL),
        sonnet_model=_str(get, "threads.find.sonnet_model", DEFAULT_SONNET_MODEL),
        digest_chars=int(_num(get, "threads.find.digest_chars", DEFAULT_DIGEST_CHARS)),
        markers=_markers(get),
        glm_effort=_effort(get),
        asks=_str(get, "threads.find.asks", DEFAULT_ASKS).strip().lower() == "on",
        asks_reader=("project" if _str(get, "threads.find.asks_reader",
                                       DEFAULT_ASKS_READER).strip().lower() == "project"
                     else "sonnet"),
    )


# --------------------------------------------------------------------------- #
# the reader outcome and the default reader
# --------------------------------------------------------------------------- #

@dataclass
class ReadOutcome:
    """What a reader call came back with: ``ok`` or one of the unread reasons
    ``failed`` / ``timeout`` / ``no-credit``. ``text`` is the model's stdout."""
    status: str
    text: str = ""


def _resolve_anthropic(model: str) -> Any:
    from ..providers import resolve
    from ..providers.config import load_or_legacy
    cfg, _notice = load_or_legacy()
    return resolve(provider="anthropic", model=model, config=cfg)


def _has_json_line(text: str) -> bool:
    """Whether stdout holds an ANSWER line: one that parses to a JSON object naming a
    ``session``. Any line starting with ``{`` used to count, so a provider's JSON
    error body with exit 0 and a 1113/1302 code inside read as ``ok``. A session id
    is a UUID: the four-digit groups ``1113``/``1302`` sit between its hyphens, so a
    NUMBER in a legitimate answer must not be read as the credit-error code either."""
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if isinstance(obj, dict) and "session" in obj:
            return True
    return False


def default_reader(get: Getter, directory: Path,
                   run: Callable[..., subprocess.CompletedProcess] = subprocess.run,
                   resolve: Callable[[str], Any] = _resolve_anthropic
                   ) -> Callable[[str, str], ReadOutcome]:
    """The production reader behind the ``World.find_reader`` seam. The prompt goes
    on STDIN (``input=``), never in argv — argv is visible to every process on the
    machine. ``run`` and ``resolve`` are injectable so the branches are tested
    without a model. The Sonnet child environment is built exactly as
    bin/set-verdict's ``build`` builds it: resolve provider ``anthropic``, pop
    ``plan.unset``, update ``plan.env``, append ``plan.launch_args``,
    ``merge_settings_args``."""
    conf = settings(get)
    work = directory / WORK_DIR

    def call(kind: str, prompt: str) -> ReadOutcome:
        try:
            work.mkdir(mode=0o700, parents=True, exist_ok=True)
            os.chmod(work, 0o700)
        except OSError as exc:
            logger.warning("threads find: the work directory cannot be created (%s)",
                           type(exc).__name__)
            return ReadOutcome("failed", "")
        env: Optional[Dict[str, str]] = None
        if kind == READER_GLM and not conf.bulk_provider:
            logger.warning("threads find: nothing sent, %s", conf.bulk_why)
            return ReadOutcome("reader-missing", "")
        if kind == READER_GLM and conf.bulk_provider == bulk_call.AGY:
            got = bulk_call.call_agy(prompt, reads=False, timeout=conf.timeout_s, get=get, run=run)
            if got.status != "ok":
                logger.warning("threads find: agy %s (%s)", got.status, got.detail)
            return ReadOutcome({"missing": "reader-missing", "too-large": "failed"}.get(got.status, got.status),
                               got.text)
        if kind == READER_GLM:
            model = conf.glm_model
            argv = ["set-glm", "-p", "--model", model, *_READER_FLAGS]
            if conf.glm_effort:
                argv += ["--effort", conf.glm_effort]
        else:
            model = conf.sonnet_model
            try:
                plan = resolve(model)
            except Exception as exc:                    # noqa: BLE001 — provider refused
                logger.warning("threads find: the sonnet plan could not be built (%s)",
                               type(exc).__name__)
                return ReadOutcome("failed", "")
            env = dict(os.environ)
            for key in plan.unset:
                env.pop(key, None)
            env.update(plan.env)
            # The check bin/set-verdict's `build` makes: every key of plan.env must
            # have SURVIVED in the child environment with its value. If a later step
            # of the build overwrote one, the call would go to the wrong endpoint —
            # fail it before anything is run.
            lost = [k for k, v in plan.env.items() if env.get(k) != v]
            if lost:
                logger.warning("threads find: the sonnet child environment lost %d "
                               "resolved key(s); call failed", len(lost))
                return ReadOutcome("failed", "")
            from ..providers.resolver import merge_settings_args
            argv = ["claude", "-p", "--model", model, *_READER_FLAGS]
            argv += list(plan.launch_args(argv[1:]))
            argv = merge_settings_args(argv)
        try:
            proc = run(argv, cwd=str(work), env=env, capture_output=True, text=True,
                       timeout=conf.timeout_s, input=prompt)
        except subprocess.TimeoutExpired:
            return ReadOutcome("timeout", "")
        except (FileNotFoundError, PermissionError):
            # The binary is not on PATH or not runnable — the usual case under a
            # systemd user timer. Counted per reader kind, never as a per-session
            # miss: three nights of this must not move every session to Sonnet,
            # which would fail the same way.
            return ReadOutcome("reader-missing", "")
        except OSError:
            return ReadOutcome("failed", "")
        text = proc.stdout or ""
        # Out of credit is a GLM-only verdict, and only when the run FAILED or the
        # stdout holds no JSON line: a session id is a UUID and carries four-digit
        # groups between its hyphens. Sonnet never yields no-credit.
        if kind == READER_GLM \
                and glm_read.NO_CREDIT.search(text + "\n" + (proc.stderr or "")) \
                and (proc.returncode != 0 or not _has_json_line(text)):
            return ReadOutcome("no-credit", "")
        if proc.returncode != 0:
            return ReadOutcome("failed", "")
        return ReadOutcome("ok", text)

    return call


def _as_outcome(result: Any) -> ReadOutcome:
    if isinstance(result, ReadOutcome):
        return result
    return ReadOutcome(status=str(getattr(result, "status", "failed")),
                       text=str(getattr(result, "text", "") or ""))


# --------------------------------------------------------------------------- #
# the cursor
# --------------------------------------------------------------------------- #

def cursor_path(directory: Path) -> Path:
    return directory / CURSOR_NAME


def load_cursor(directory: Path) -> Dict[str, Any]:
    """The run cursor. A MISSING file reads as fresh; a file that exists but cannot
    be read, parsed or shaped raises :class:`CursorUnreadable` — the run then refuses
    and writes nothing. Creates nothing."""
    path = cursor_path(directory)
    try:
        raw = path.read_text(encoding="utf-8")
        data = json.loads(raw)
        if not isinstance(data, dict) or not isinstance(data.get("sessions"), dict):
            raise ValueError("not a cursor shape")
    except FileNotFoundError:
        return {"version": CURSOR_VERSION, "sessions": {}, "last_run": None}
    except (OSError, ValueError) as exc:
        logger.warning("threads find: the cursor file cannot be read (%s)",
                       type(exc).__name__)
        raise CursorUnreadable(path.name) from exc
    data.setdefault("version", CURSOR_VERSION)
    data.setdefault("sessions", {})
    data.setdefault("last_run", None)
    return data


def save_cursor(directory: Path, cursor: Dict[str, Any]) -> None:
    """Atomic, owner-only — the same write discipline as the ledger."""
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = directory / f".{CURSOR_NAME}.{os.getpid()}.tmp"
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(cursor, indent=1, sort_keys=True) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, cursor_path(directory))
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    os.chmod(cursor_path(directory), 0o600)


# --------------------------------------------------------------------------- #
# selection and batching
# --------------------------------------------------------------------------- #

@dataclass
class SessionRead:
    """One session selected for this run, with its digest built."""
    pkey: str
    name: str
    session: str
    size: int
    reader: str
    digest: Optional[tdigest.Digest]

    @property
    def key(self) -> str:
        return f"{self.pkey}/{self.session}"


def _reader_for(names: Sequence[str], entry: Dict[str, Any], get: Getter) -> str:
    """GLM unless the project denies it, and Sonnet for a session with three or more
    misses. There is no path the other way: Sonnet is allowed wherever GLM is.

    ``names`` is EVERY registry name of the project's resolved path — also names of
    archived or skipped entries. A path registered as ``acme-app`` and as
    ``aiplus-acme`` is denied when ANY of its names matches: the deny decision must
    not depend on which entry the registry walk happened to keep."""
    if _int(entry.get("misses")) >= 3:
        return READER_SONNET
    for name in names:
        if name == DENY_UNKNOWN or glm_read.denied_by(name, get) is not None:
            return READER_SONNET
    return READER_GLM


#: A name that always denies GLM: a worktree whose main checkout could not be named.
DENY_UNKNOWN = "\0unnamed-worktree"


def _path_names(resolved: Path, registry_names: Dict[Path, List[str]]) -> List[str]:
    """Names a project goes by BESIDES its own registry names, for the deny decision.

    The registry name is a label somebody typed; ``glm_read.deny`` is a pattern on
    names. A denied project registered under a label the pattern does not match would
    go to GLM, so the decision also consults the DIRECTORY name, and for a git
    worktree the main checkout's directory name and every registry name of the main
    checkout. A worktree whose ``.git`` file cannot be read or parsed is denied: an
    unnamed tree is not a tree GLM may read. KNOWN BLINDNESS: a separate clone under a
    plain directory name and a plain registry name is not recognised as its origin."""
    out = [resolved.name]
    marker = resolved / ".git"
    try:
        if not marker.is_file():
            return out                              # a main checkout, or not a repository
        text = marker.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return out + [DENY_UNKNOWN]
    main: Optional[Path] = None
    for line in text.splitlines():
        if line.startswith("gitdir:"):
            gitdir = line[len("gitdir:"):].strip()
            head, sep, _tail = gitdir.partition("/.git/worktrees/")
            if sep and head:
                try:
                    main = Path(head).resolve()
                except OSError:
                    main = None
            break
    if main is None:
        return out + [DENY_UNKNOWN]
    return out + [main.name] + list(registry_names.get(main, []))


def _transcript_path(root: Path, resolved: Path, session: str) -> Path:
    return root / transcripts.session_slug(resolved) / f"{session}.jsonl"


def _select_project(w: Any, conf: Settings, directory: Path, resolved: Path, name: str,
                    names: Sequence[str], pkey: str, cursor: Dict[str, Any], now: float,
                    only_keys: Optional[Set[str]] = None
                    ) -> Tuple[List[SessionRead], List[Tuple[str, int]], int]:
    """The eligible sessions of one project, newest first, the sessions that read as
    finished by script alone (a digest that builds to None — an ``sdk``-only
    transcript), and how many transcripts could not be READ (an OSError from the
    digest builder skips that ONE session — never the whole project). Raises
    :class:`transcripts.FactsUnreadable`; the facts cache is read without persisting
    (the hourly scan owns it under its lock)."""
    root = Path(w.sessions_root) if w.sessions_root is not None else transcripts.default_root()
    # skip_unreadable: a transcript that cannot be OPENED is skipped and counted here,
    # so one bad new file costs one session, never the project's whole night. The
    # hourly scan keeps the strict behaviour (the default): it refuses on it.
    facts, store_unreadable = transcripts.read_facts(
        directory, resolved, w.sessions_root, now, persist=False, skip_unreadable=True)
    out: List[SessionRead] = []
    auto: List[Tuple[str, int]] = []
    unreadable = store_unreadable
    for fact in facts:
        if fact.get("gone"):
            continue
        if not isinstance(fact, dict) or _int(fact.get("typed_prompts")) < 2:
            continue                        # not a person-driven session
        last_ts = fact.get("last_ts")
        mtime = fact.get("mtime")
        if not isinstance(last_ts, (int, float)) or not isinstance(mtime, (int, float)):
            continue
        age = now - float(last_ts)
        if age < conf.settle_s or now - float(mtime) < conf.settle_s:
            continue                        # not settled: the session may still be live
        if age > conf.window_s:
            continue                        # older than the reading window
        session = str(fact.get("session") or "")
        if not session:
            continue
        path = _transcript_path(root, resolved, session)
        try:
            size = path.stat().st_size
        except OSError:
            continue
        if only_keys is not None and f"{pkey}/{session}" not in only_keys:
            continue                        # `eval --read`: exactly the sample's sessions
        raw_entry = cursor["sessions"].get(f"{pkey}/{session}")
        # a malformed (non-dict) cursor entry counts as no entry, never a traceback
        entry = raw_entry if isinstance(raw_entry, dict) else {}
        if only_keys is None and entry.get("read_at") is not None \
                and size <= _int(entry.get("size")) \
                and not (conf.asks and entry.get("asks") is not True):
            # read before and has not grown — and, with the instruction pass on, read
            # WITH it: a session read by the older prompt is read once more
            continue
        try:
            digest = tdigest.build_digest(path, conf.markers, conf.digest_chars)
        except OSError as exc:
            # One unreadable transcript must not hide the project's other sessions.
            # No miss, cursor untouched: the session is counted under `unreadable`.
            logger.warning("threads find: a transcript could not be read (%s); "
                           "session skipped", type(exc).__name__)
            unreadable += 1
            continue
        if digest is None:
            auto.append((f"{pkey}/{session}", size))
            continue
        reader = READER_SONNET if conf.asks and conf.asks_reader != "project" \
            else _reader_for(names, entry, w.get)
        out.append(SessionRead(pkey=pkey, name=name, session=session, size=size,
                               reader=reader, digest=digest))
    # Newest first: the session that ended last is read first, so a bounded run
    # spends its calls on the freshest work and a backlog is read backwards in time.
    # A session without a timestamp sorts last; the session id breaks a tie.
    out.sort(key=lambda s: s.session)
    out.sort(key=lambda s: s.digest.last_ts or "", reverse=True)
    return out, auto, unreadable


def _batch(plan: List[SessionRead], batch_tokens: float, *, in_bytes: bool = False) -> List[List[SessionRead]]:
    """Digests of one project and one reader packed in plan order while the estimated
    tokens (characters / 3, rounded up) stay within the budget; a digest that alone
    exceeds it goes alone. `in_bytes` counts UTF-8 bytes: the agy call's limit is in bytes."""
    batches: List[List[SessionRead]] = []
    current: List[SessionRead] = []
    tokens = 0
    for session in plan:
        size = len(session.digest.text.encode("utf-8")) if in_bytes else len(session.digest.text)
        cost = -(-size // 3)
        if current and tokens + cost > batch_tokens:
            batches.append(current)
            current, tokens = [], 0
        current.append(session)
        tokens += cost
    if current:
        batches.append(current)
    return batches


# --------------------------------------------------------------------------- #
# the prompt, the answer and the admissibility gate
# --------------------------------------------------------------------------- #

def build_prompt(batch: Sequence[SessionRead], header: Optional[str] = None) -> str:
    """The batch prompt. ``header`` is the prompt file's text, read ONCE per run by
    the caller (``_find_body``) — reading it per call would re-open the file forty
    times a night and lose the cannot-be-read refusal to the first call."""
    if header is None:
        header = PROMPT_FILE.read_text(encoding="utf-8")
    parts = [header.rstrip("\n")]
    for session in batch:
        parts.append(f"<<<SESSION {session.session}>>>")
        parts.append(session.digest.text)
        parts.append(f"<<<END SESSION {session.session}>>>")
    return "\n\n".join(parts) + "\n"


def parse_answer(text: str, batch_ids: Set[str]) -> Tuple[Dict[str, List[dict]],
                                                          Set[str], Dict[str, int]]:
    """(candidates by session, none-line sessions, dropped counts). Blank and
    code-fence lines are ignored; a non-JSON line or a non-object JSON value is
    ``not-an-object``; an object naming no session of THIS batch (or no session at
    all) is ``unknown-session``."""
    candidates: Dict[str, List[dict]] = {}
    nones: Set[str] = set()
    dropped: Dict[str, int] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("```"):
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            dropped["not-an-object"] = dropped.get("not-an-object", 0) + 1
            continue
        if not isinstance(obj, dict):
            dropped["not-an-object"] = dropped.get("not-an-object", 0) + 1
            continue
        session = obj.get("session")
        if not isinstance(session, str) or session not in batch_ids:
            dropped["unknown-session"] = dropped.get("unknown-session", 0) + 1
            continue
        if obj.get("none") is True:
            nones.add(session)
        else:
            candidates.setdefault(session, []).append(obj)
    return candidates, nones, dropped


def _norm(text: str) -> str:
    return " ".join(str(text).split())


def _clean(text: str) -> str:
    """Control characters (everything below 0x20 and 0x7f) removed AFTER
    normalisation: a stored escape sequence — ``\\x1b[31m`` — must never reach a
    terminal that prints the ledger."""
    # A control character becomes a SPACE and the result is whitespace-normalised: a
    # newline deleted outright glued two words together. Covered: C0, DEL, C1 (which
    # holds the one-byte CSI) and the bidi overrides — none may reach a terminal or a
    # panel from text a model wrote.
    return " ".join("".join(
        " " if (ord(ch) < 0x20 or 0x7f <= ord(ch) <= 0x9f
                or 0x202a <= ord(ch) <= 0x202e or 0x2066 <= ord(ch) <= 0x2069) else ch
        for ch in str(text)).split())


#: What the digest builder writes where it cut a person's line or left lines out. A
#: quote that includes one is a sentence nobody said: the words on its two sides were
#: not next to each other.
_CUT_IN_QUOTE = re.compile(r"\[cut: \d+ characters\]|\[\.\.\. \d+ items left out \.\.\.\]")


def crosses_a_cut(quote: str) -> bool:
    """True when the quote includes a cut marker or a left-out marker."""
    return _CUT_IN_QUOTE.search(_norm(quote)) is not None


def _before_cut(text: str) -> str:
    """The normalised text up to the first cut or left-out marker."""
    norm = _norm(text)
    found = _CUT_IN_QUOTE.search(norm)
    return norm[:found.start()].strip() if found else norm


def admit(cand: dict, digests: Dict[str, tdigest.Digest]) -> Optional[str]:
    """None when the candidate may be stored, else the drop reason. The quote rule is
    checked against the digest of the session the candidate NAMES — a quote found
    only in another session's digest of the same batch is dropped. Case is not folded
    and nothing else is normalised."""
    title = cand.get("title")
    if not isinstance(title, str) or not _clean(title):
        return "no-title"                  # judged on what would be stored
    if cand.get("state") not in STATE_WORDS:
        return "bad-state"
    quote = cand.get("quote")
    if not isinstance(quote, str) or len(_norm(quote).split()) < 4:
        return "quote-too-short"
    if len(_norm(quote)) > MAX_QUOTE_CHARS:
        # A quote that is a true substring is otherwise stored WHOLE — a 40 000
        # character quote would land in the ledger verbatim.
        return "quote-too-long"
    digest = digests.get(str(cand.get("session")))
    if digest is None or _norm(quote) not in _norm(digest.text):
        return "quote-not-in-digest"
    if crosses_a_cut(quote):
        return "quote-across-a-cut"
    return None


# --------------------------------------------------------------------------- #
# who said the quote — read from the digest's own line labels, never from the answer
# --------------------------------------------------------------------------- #

# The label the digest builder writes at the start of every item line, after an
# optional `[time] ` (digest.py). A header or a left-out marker line has none.
_LINE_LABEL = re.compile(r"^(?:\[([^\]]*)\] )?(PERSON \(dictated\)|PERSON|AGENT)(?=[ :(])")
_SAID_BY = {"PERSON": "person", "PERSON (dictated)": "person-dictated", "AGENT": "agent"}
SAID_UNKNOWN = "unknown"
_UNCAPPED = 10 ** 9                     # a digest size no session reaches
PERSON_SAID = ("person", "person-dictated")


def said_by(quote: str, digest_text: str) -> Tuple[str, Optional[str]]:
    """(who, when) for a quote: the label of the digest line the quote STARTS in —
    ``person`` | ``person-dictated`` | ``agent`` | ``header`` — and, for a person's
    line, the time that line carries. ``unknown`` when the quote is not in the
    digest. The match is the quote rule's own (whitespace-normalised substring); a
    quote that stands twice is read at its first place. The model's answer is never
    consulted: a reader that names the wrong speaker cannot change this."""
    who, when, _index, _line = _locate(quote, digest_text)
    return (who, when)


_CUT_STRIP = re.compile(r" \[cut: \d+ characters\]")


def _locate(quote: str, digest_text: str, _stripped: bool = False
            ) -> Tuple[str, Optional[str], int, str]:
    """(who, when, line number, line text) of the digest line a quote starts in; the
    line number counts the non-empty lines from 0. ``unknown`` with -1 when the quote
    is not in the digest. A quote not found as it stands is looked up once more in a
    copy without the ``[cut: N characters]`` markers: a candidate stored before the
    markers existed may run from the end of a capped line into the next one. That is
    for LOCATING only — ``admit`` still refuses a quote across a cut."""
    target = _norm(quote)
    position = _norm(digest_text).find(target) if target else -1
    if position < 0:
        if not _stripped and _CUT_STRIP.search(str(digest_text)):
            return _locate(quote, _CUT_STRIP.sub("", str(digest_text)), True)
        return (SAID_UNKNOWN, None, -1, "")
    who: str = "header"
    when: Optional[str] = None
    offset = 0
    index = -1
    text = ""
    for raw in str(digest_text).splitlines():
        line = _norm(raw)
        if not line:
            continue
        if offset > position:
            break
        index += 1
        text = line
        match = _LINE_LABEL.match(line)
        if match:
            who = _SAID_BY[match.group(2)]
            when = (match.group(1) or None) if who in PERSON_SAID else None
        else:
            who, when = "header", None
        offset += len(line) + 1
    return (who, when, index, text)


# --------------------------------------------------------------------------- #
# finished lines — the person's instructions the reader says the session finished
# --------------------------------------------------------------------------- #

FINISHED = "finished"
_COMMITS_LABEL = "COMMITS MADE:"        # the digest builder's header line (digest.py)
UNPROVEN = "unproven"
ASK_COUNTS = ("listed", "finished", "open", "unproven", "dropped")


def is_finished_line(obj: dict) -> bool:
    """A finished line carries ``ask`` and ``done`` and is not a candidate (it has no
    ``quote``): {"session": …, "ask": …, "done": …}."""
    return "ask" in obj and "done" in obj and "quote" not in obj


def judge_finished(line: dict, digests: Dict[str, tdigest.Digest]) -> Tuple[str, str]:
    """(verdict, reason) for a finished line. ``finished``: the instruction quote
    stands in a PERSON line of the named session's digest and the proof quote stands
    elsewhere in the same digest. ``unproven``: the instruction is the person's, the
    proof is not in the digest (or is the instruction itself) — the caller stores it
    as an open candidate, because an accepted finish without proof would hide open
    work quietly. Any other verdict is the drop reason: the reader may not create an
    instruction from words the person did not say."""
    digest = digests.get(str(line.get("session")))
    ask = line.get("ask")
    if not isinstance(ask, str) or len(_norm(ask).split()) < 4:
        return ("ask-too-short", "ask-too-short")
    if len(_norm(ask)) > MAX_QUOTE_CHARS:
        return ("ask-too-long", "ask-too-long")
    if digest is None:
        return ("ask-not-in-person-line", "ask-not-in-person-line")
    asker, _when, ask_line, _text = _locate(ask, digest.text)
    if asker not in PERSON_SAID:
        return ("ask-not-in-person-line", "ask-not-in-person-line")
    if crosses_a_cut(ask):
        # the instruction is the person's: what stands before the marker is kept as
        # an open candidate (unproven_candidate trims it); too little of it, or not
        # in a PERSON line, and the line is dropped
        before = _before_cut(ask)
        if len(before.split()) < 4 \
                or _locate(before, digest.text)[0] not in PERSON_SAID:
            return ("quote-across-a-cut", "quote-across-a-cut")
        return (UNPROVEN, "quote-across-a-cut")
    done = line.get("done")
    if not isinstance(done, str) or len(_norm(done).split()) < 3 \
            or len(_norm(done)) > MAX_QUOTE_CHARS:
        return (UNPROVEN, "no-proof-quote")
    if crosses_a_cut(done):
        # a proof is not accepted across a cut, but the instruction is the person's and
        # stays open: dropping it would hide open work
        return (UNPROVEN, "quote-across-a-cut")
    proof, asked = _norm(done), _norm(ask)
    if proof in asked or asked in proof:
        return (UNPROVEN, "proof-is-the-ask")
    prover, _when, proof_line, proof_text = _locate(done, digest.text)
    if prover == SAID_UNKNOWN:
        return (UNPROVEN, "proof-not-in-digest")
    # WHERE the proof stands decides whether it can be one. That a quote exists
    # somewhere in the digest shows nothing: "COMMITS MADE: none", the left-out
    # marker, another piece of the person's own line and a line from before the
    # instruction all exist too.
    if prover == "agent":
        if proof_line <= ask_line:
            return (UNPROVEN, "proof-before-the-ask")
        return (FINISHED, "")
    if prover == "header":
        # only the subject of a commit: never the label, never "none", never the
        # edited-files line (an edited file is not a finished instruction)
        if not proof_text.startswith(_COMMITS_LABEL) \
                or proof_text == _COMMITS_LABEL + " none" \
                or proof not in proof_text[len(_COMMITS_LABEL):]:
            return (UNPROVEN, "proof-not-a-result")
        return (FINISHED, "")
    # the person's own words — the same line, a later repeat of the instruction —
    # are not accepted: a repeat reads the same as a confirmation to a script
    return (UNPROVEN, "proof-not-a-result")


def unproven_candidate(line: dict) -> dict:
    """The open candidate an unproven finish becomes: the person's own words as the
    quote, and as the title (its first twelve words — the reader gave none)."""
    ask = _before_cut(str(line.get("ask")))
    return {"session": line.get("session"), "title": " ".join(ask.split()[:12]),
            "quote": ask, "state": "started-not-finished", "trace": ""}


def _backfill_said_by(w: Any, conf: Settings, directory: Path, resolved: Path,
                      pkey: str) -> int:
    """Found records stored before ``said_by`` existed get it: the digest of each such
    record's session is built again (a script, no model) and the stored quote is
    located in it. A session whose transcript is gone or builds no digest gives
    ``unknown`` — never ``agent``. Returns how many records were written; a busy or
    unreadable ledger writes none and is tried again on the next run."""
    try:
        ledger = th.load_ledger(directory, pkey)
    except th.LedgerUnreadable:
        return 0
    wanted: Dict[str, List[str]] = {}
    for tid, record in (ledger.get("threads") or {}).items():
        if isinstance(record, dict) and record.get("source") == "found" \
                and record.get("said_by") in (None, SAID_UNKNOWN):
            wanted.setdefault(str(record.get("session") or ""), []).append(tid)
    if not wanted:
        return 0
    root = Path(w.sessions_root) if w.sessions_root is not None else transcripts.default_root()
    found: Dict[str, Tuple[str, Optional[str]]] = {}
    for session, tids in wanted.items():
        text: Optional[str] = None
        if session:
            try:
                # Built WITHOUT the size cap: the capped digest leaves out the middle
                # of a long session, and which lines fall there changes as the session
                # grows — a person's line the reader saw could be missing today.
                digest = tdigest.build_digest(_transcript_path(root, resolved, session),
                                              conf.markers, _UNCAPPED)
                text = digest.text if digest is not None else None
            except OSError:
                text = None                 # the transcript is gone: unknown
            except Exception as exc:        # noqa: BLE001 - one bad transcript, not the run
                logger.warning("threads find: a transcript could not be reduced (%s); "
                               "said_by left unknown", type(exc).__name__)
                text = None
        for tid in tids:
            quote = str(ledger["threads"][tid].get("quote") or "")
            found[tid] = said_by(quote, text) if text is not None else (SAID_UNKNOWN, None)
    try:
        lock = th.ScanLock(directory)
    except OSError as exc:
        logger.warning("threads find: the scan lock cannot be opened (%s); "
                       "said_by not written", type(exc).__name__)
        return 0
    with lock as mine:
        if not mine:
            return 0
        try:
            fresh = th.load_ledger(directory, pkey)
        except th.LedgerUnreadable:
            return 0
        changed = 0
        for tid, (who, when) in found.items():
            record = (fresh.get("threads") or {}).get(tid)
            if not isinstance(record, dict) or record.get("source") != "found":
                continue
            before = record.get("said_by")
            # `unknown` is tried again on every run (a transcript may be readable
            # again); it is written once, and never over a known speaker.
            if before is None or (before == SAID_UNKNOWN and who != SAID_UNKNOWN):
                record["said_by"] = who
                record["said_at"] = when
                changed += 1
        if changed:
            try:
                th.save_ledger(directory, pkey, fresh)
            except OSError as exc:
                logger.warning("threads find: the ledger could not be saved (%s); "
                               "said_by not written", type(exc).__name__)
                return 0
        logger.info("threads find: said_by written for %d record(s) of project %s",
                    changed, pkey)
        return changed


# --------------------------------------------------------------------------- #
# links — what a person's instruction is about (thread-ledger-asks, group 5)
# --------------------------------------------------------------------------- #

class _NoLock:
    """Stands in for a scan lock that could not even be opened: never obtained."""
    def __enter__(self) -> bool:
        return False

    def __exit__(self, *exc: Any) -> None:
        return None


def _new_link_tally() -> Dict[str, Any]:
    return {"searches": 0, "searched": 0, "linked": 0, "reasons": {}}


def _link_pass(w: Any, lconf: "links.LinkSettings", conf: Settings, directory: Path,
               entries: Sequence[Tuple[str, Path, Tuple[str, ...]]],
               name_paths: Dict[str, Path], reg_names: Sequence[str],
               tally: Dict[str, Any],
               canonical: Optional[Dict[str, str]] = None) -> None:
    """A script pass, no model: every stored ``found`` record the person said that has no
    links state, or has ``not-searched``, gets the project it is about and a link search
    in that project's own index. Written under the ledger's scan lock exactly like
    ``_backfill_said_by`` (read outside, re-load inside, only this module's fields). One
    bound for all searches of the run: what is over it stays ``not-searched`` with the
    reason ``budget`` and is tried again on the next run. A failure of one record is
    logged by its type name and skipped; it never makes a session unread."""
    search = getattr(w, "link_search", None)
    root = Path(w.sessions_root) if w.sessions_root is not None else transcripts.default_root()
    for name, resolved, _names in entries:
        pkey = th.project_key(resolved)
        try:
            ledger = th.load_ledger(directory, pkey)
        except th.LedgerUnreadable:
            continue
        wanted = [(tid, rec) for tid, rec in (ledger.get("threads") or {}).items()
                  if isinstance(rec, dict) and rec.get("source") == "found"
                  and rec.get("state") != "closed" and rec.get("said_by") in PERSON_SAID
                  and rec.get("links_state") in (None, links.NOT_SEARCHED)]
        if not wanted:
            continue
        digests: Dict[str, Optional[str]] = {}
        results: Dict[str, Dict[str, Any]] = {}
        for tid, rec in wanted:
            try:
                names = rec.get("about_projects")
                if not (isinstance(names, list) and names):
                    session = str(rec.get("session") or "")
                    if session not in digests:
                        try:
                            built = tdigest.build_digest(
                                _transcript_path(root, resolved, session), conf.markers,
                                _UNCAPPED)
                            digests[session] = built.text if built is not None else None
                        except OSError:
                            digests[session] = None
                    text = digests[session]
                    if text is None:
                        continue            # the digest is gone: nothing to name, tried again
                    _who, _when, index, line = _locate(str(rec.get("quote") or ""), text)
                    if index < 0:
                        # the quote is not in the rebuilt digest: naming the own project
                        # would be a guess written as a fact; tried again next run
                        tally["reasons"]["quote-not-located"] = \
                            tally["reasons"].get("quote-not-located", 0) + 1
                        continue
                    names = links.about_projects(line, name, reg_names, lconf.aliases,
                                                 canonical)
                target = str(names[0])
                if tally["searches"] >= lconf.max_searches:
                    result = links.LinkResult(links.NOT_SEARCHED, "budget")
                else:
                    result = links.find_links(target, name_paths.get(target),
                                              str(rec.get("title") or ""),
                                              str(rec.get("quote") or ""),
                                              lconf.timeout_s, search)
                    if result.reason not in ("no-checkout", "no-index"):
                        tally["searches"] += 1
                results[tid] = links.link_fields([str(n) for n in names], result)
            except Exception as exc:        # noqa: BLE001 - one record, not the run
                logger.warning("threads find: a link search failed for a record (%s)",
                               type(exc).__name__)
        if not results:
            continue
        try:
            lock = th.ScanLock(directory)
        except OSError as exc:
            logger.warning("threads find: the scan lock cannot be opened (%s); "
                           "links not written", type(exc).__name__)
            lock = None
        with (lock if lock is not None else _NoLock()) as mine:
            if not mine:
                tally["reasons"]["ledger-busy"] = \
                    tally["reasons"].get("ledger-busy", 0) + len(results)
                logger.warning("threads find: the ledger of project %s is busy; "
                               "%d record(s) get their links on the next run",
                               pkey, len(results))
                continue
            try:
                fresh = th.load_ledger(directory, pkey)
            except th.LedgerUnreadable:
                continue
            written: List[Dict[str, Any]] = []
            for tid, fields in results.items():
                record = (fresh.get("threads") or {}).get(tid)
                if not isinstance(record, dict) or record.get("source") != "found":
                    continue
                record.update(fields)
                written.append(fields)
            try:
                th.save_ledger(directory, pkey, fresh)
            except OSError as exc:
                logger.warning("threads find: the ledger could not be saved (%s); "
                               "links not written", type(exc).__name__)
                continue
        for fields in written:
            if fields["links_state"] == links.SEARCHED:
                tally["searched"] += 1
                if fields["links"]:
                    tally["linked"] += 1
            else:
                reason = str(fields["links_reason"])
                tally["reasons"][reason] = tally["reasons"].get(reason, 0) + 1
        logger.info("threads find: links written for %d record(s) of project %s",
                    len(written), pkey)


# --------------------------------------------------------------------------- #
# storing — per call, under the ledger's scan lock
# --------------------------------------------------------------------------- #

def _source_key(session: str, quote: str) -> str:
    return f"{session}:{hashlib.sha1(_norm(quote).encode('utf-8')).hexdigest()[:12]}"


def _store(directory: Path, pkey: str, name: str, model: str, now: float,
           candidates: List[dict], sleep: Callable[[float], None] = time.sleep,
           tries: int = 30, session_ends: Optional[Dict[str, Optional[float]]] = None,
           digests: Optional[Dict[str, tdigest.Digest]] = None,
           about: Optional[Callable[[str], List[str]]] = None) -> Tuple[str, int, int]:
    """Merge admissible candidates into the project's ledger under the existing
    ScanLock (tried up to ``tries`` times, one second apart). Returns
    (outcome, new, seen-again) with outcome ``ok`` | ``ledger-busy`` |
    ``ledger-unreadable``. The finder never closes, drops or reorders a record and
    never touches a record whose source is not ``found``."""
    for _ in range(tries):
        try:
            lock = th.ScanLock(directory)
        except OSError as exc:
            logger.warning("threads find: the scan lock cannot be opened (%s)",
                           type(exc).__name__)
            return ("ledger-busy", 0, 0)
        with lock as mine:
            if not mine:
                sleep(1.0)
                continue
            try:
                ledger = th.load_ledger(directory, pkey)
            except th.LedgerUnreadable:
                logger.warning("threads find: a ledger file could not be read "
                               "(LedgerUnreadable); batch left unread")
                return ("ledger-unreadable", 0, 0)
            threads = ledger.setdefault("threads", {})
            new = again = 0
            for cand in candidates:
                session = str(cand.get("session"))
                # The stored quote is the NORMALISED one — the 600-character bound is
                # checked on the normalised text, and a quote padded with whitespace
                # runs must not be stored whole — and every stored field is stripped
                # of control characters after normalisation.
                quote = _clean(_norm(str(cand.get("quote"))))
                key = _source_key(session, quote)
                tid = th.thread_id("found", pkey, key)
                record = threads.get(tid)
                # who said it: from the digest line the quote starts in, by script
                digest = (digests or {}).get(session)
                # located with the quote the gate admitted, before control characters
                # were cleaned out of the stored copy
                who, when = said_by(str(cand.get("quote")), digest.text) \
                    if digest is not None else (SAID_UNKNOWN, None)
                # which project a person's instruction is about: the registered names in
                # the digest LINE the quote starts in (thread-ledger-asks, D4); the
                # links themselves are searched by the pass after the run's reads
                about_fields: Dict[str, Any] = {}
                if about is not None and who in PERSON_SAID and digest is not None:
                    line = _locate(str(cand.get("quote")), digest.text)[3]
                    about_fields = links.link_fields(about(line), None)
                # written only onto a record STORED as the person's (a seen-again record
                # stored as the agent's stays without)
                if record is None:
                    threads[tid] = {
                        "id": tid,
                        "project": name,
                        "title": _clean(str(cand.get("title")))[:120],
                        "source": "found",
                        "origin": "found",
                        "state": "candidate",
                        "source_key": key,
                        "pointer": session,
                        "pointer_kind": "session",
                        "session": session,
                        "quote": quote,
                        "state_word": str(cand.get("state")),
                        "trace": _clean(str(cand.get("trace") or ""))[:300],
                        "model": model,
                        "first_seen": now,
                        "last_seen": now,
                        "later_until": None,
                        "closed": None,
                        # when the session ended: the trace check's reference time
                        "session_end": (session_ends or {}).get(session),
                        "said_by": who,
                        "said_at": when,
                        **about_fields,
                    }
                    new += 1
                elif record.get("source") == "found":
                    # The same session and quote is the SAME record: only last_seen
                    # (and the model) move; its state is left exactly as it is.
                    record["last_seen"] = now
                    record["model"] = model
                    record["project"] = name
                    if record.get("session_end") is None:
                        record["session_end"] = (session_ends or {}).get(session)
                    if record.get("said_by") in (None, SAID_UNKNOWN) and who != SAID_UNKNOWN:
                        record["said_by"] = who
                        record["said_at"] = when
                    if about_fields and "about_projects" not in record \
                            and record.get("said_by") in PERSON_SAID:
                        record.update(about_fields)
                    again += 1
            ledger["project"] = name
            try:
                th.save_ledger(directory, pkey, ledger)
            except OSError as exc:
                # A ledger that cannot be WRITTEN (full disk, unwritable directory)
                # is a per-batch unread with its own reason, never a crash and never
                # a silent half-write.
                logger.warning("threads find: the ledger could not be saved (%s)",
                               type(exc).__name__)
                return ("ledger-write-failed", 0, 0)
            return ("ok", new, again)
    return ("ledger-busy", 0, 0)


# --------------------------------------------------------------------------- #
# the run
# --------------------------------------------------------------------------- #

@dataclass
class _Project:
    pkey: str
    name: str
    names: Tuple[str, ...] = ()
    plan: List[SessionRead] = field(default_factory=list)
    auto: List[Tuple[str, int]] = field(default_factory=list)
    unreadable: int = 0
    batches: List[List[SessionRead]] = field(default_factory=list)


def _registry_projects(w: Any, get: Getter
                       ) -> Tuple[List[Tuple[str, Path, Tuple[str, ...]]], int]:
    """(name, resolved path, every registry name of that path) per watched project —
    the scan's own walk: a path is read when at least one non-archived, non-skipped
    entry names it, and read once. EVERY name of the path is collected — also names
    of archived or skipped entries — because a name is a name: the deny decision
    (`glm_read.denied_by`) consults them all, so a path registered under a plain name
    and a denied alias never reaches GLM through the entry the walk kept."""
    names: Dict[Path, List[str]] = {}
    primary: Dict[Path, str] = {}
    readable: Set[Path] = set()
    order: List[Path] = []
    skipped = 0
    for entry in w.projects() or []:
        name = tview._text(entry.get("name"))
        path_text = tview._text(entry.get("path"))
        if not name or not path_text:
            skipped += 1
            continue
        try:
            resolved = Path(path_text).resolve()
        except OSError:
            skipped += 1
            continue
        if resolved not in names:
            names[resolved] = []
            order.append(resolved)
        if name not in names[resolved]:
            names[resolved].append(name)
        if entry.get("archived") or tview.skipped(name, get) or find_skipped(name, get):
            skipped += 1
            continue
        readable.add(resolved)
        primary.setdefault(resolved, name)
    out: List[Tuple[str, Path, Tuple[str, ...]]] = []
    for resolved in order:
        if resolved not in readable:
            continue
        every = list(names[resolved])
        for extra in _path_names(resolved, names):
            if extra not in every:
                every.append(extra)
        out.append((primary.get(resolved) or names[resolved][0], resolved, tuple(every)))
    return out, skipped


def _reasons_line(reasons: Dict[str, int]) -> str:
    return " · ".join(f"{reason}: {count}" for reason, count in sorted(reasons.items()))


def find(args: Any, w: Any) -> int:
    conf = settings(w.get)
    directory = w.state_dir or th.state_dir()
    dry = bool(getattr(args, "dry_run", False))
    # The cursor and the prompt file are read BEFORE anything is created: a refused
    # run leaves the directory listing exactly as it was — no find-work/, no
    # find.lock, and no state directory that was not there before.
    try:
        cursor = load_cursor(directory)
    except CursorUnreadable:
        w.out("✗ the find cursor cannot be read; nothing was changed")
        return 1
    try:
        prompt_header = (ASKS_PROMPT_FILE if conf.asks else PROMPT_FILE).read_text(
            encoding="utf-8")
    except OSError as exc:
        logger.error("threads find: the finder prompt cannot be read (%s)",
                     type(exc).__name__)
        w.out("✗ the finder prompt cannot be read")
        return 1
    if not dry:
        try:
            directory.mkdir(mode=0o700, parents=True, exist_ok=True)
            os.chmod(directory, 0o700)
            (directory / WORK_DIR).mkdir(mode=0o700, parents=True, exist_ok=True)
            os.chmod(directory / WORK_DIR, 0o700)
        except OSError as exc:
            logger.error("threads find: the state directory cannot be created (%s)",
                         type(exc).__name__)
            w.out("✗ the state directory cannot be created")
            return 1
        try:
            lock_fd = os.open(directory / LOCK_NAME, os.O_CREAT | os.O_RDWR, 0o600)
        except OSError as exc:
            logger.error("threads find: the run lock cannot be opened (%s)",
                         type(exc).__name__)
            w.out("✗ the run lock cannot be opened")
            return 1
        try:
            try:
                fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                w.out("find already running")
                return 0
            # Read AGAIN under the lock: the copy above was only for the refusal check,
            # and a run that finished between that read and this lock moved the cursor.
            # Working from the stale copy would pay for its sessions a second time and
            # overwrite its entries.
            try:
                cursor = load_cursor(directory)
            except CursorUnreadable:
                w.out("✗ the find cursor cannot be read; nothing was changed")
                return 1
            return _find_body(w, args, conf, directory, dry=False, cursor=cursor,
                              prompt_header=prompt_header)
        finally:
            os.close(lock_fd)
    return _find_body(w, args, conf, directory, dry=True, cursor=cursor,
                      prompt_header=prompt_header)


def _find_body(w: Any, args: Any, conf: Settings, directory: Path, dry: bool,
               cursor: Dict[str, Any], prompt_header: str) -> int:
    only = getattr(args, "project", None)
    try:
        registry, skipped_count = _registry_projects(w, w.get)
    except Exception as exc:                            # noqa: BLE001
        logger.warning("threads find: the project registry cannot be read (%s)",
                       type(exc).__name__)
        w.out("✗ the project registry cannot be read")
        return 1
    all_registry = registry
    if only:
        registry = [(n, p, names) for n, p, names in registry if n == only]
    # `set-threads eval --read` names exactly the sessions to read again; every other
    # session and project is left alone, and the ordinary eligibility test is waived
    # for the named ones only.
    only_keys = getattr(args, "only_sessions", None)
    # `eval --read` stamps every cursor entry this run writes, so that eval can tell a
    # session re-read now from one that only carries an earlier read's entry
    run_token = getattr(args, "run_token", None)
    if only_keys is not None:
        wanted = {k.split("/", 1)[0] for k in only_keys}
        registry = [(n, p, names) for n, p, names in registry
                    if th.project_key(p) in wanted]
    try:
        sample_set = evalsample.sample_keys(
            directory, [(n, p) for n, p, _names in all_registry]) if not dry else set()
    except Exception as exc:                            # noqa: BLE001 - never the run
        logger.warning("threads find: the sample could not be read (%s)", type(exc).__name__)
        sample_set = set()
    try:
        lconf = links.link_settings(w.get)
    except Exception as exc:                            # noqa: BLE001 - never the run
        logger.warning("threads find: the link settings cannot be read (%s)",
                       type(exc).__name__)
        lconf = links.LinkSettings()
    name_paths: Dict[str, Path] = {nm: p for _n, p, names in all_registry for nm in names}
    canonical: Dict[str, str] = {nm: n for n, _p, names in all_registry for nm in names}
    reg_names = sorted(name_paths)

    def about_for(own: str) -> Optional[Callable[[str], List[str]]]:
        if not lconf.on:
            return None
        return lambda line: links.about_projects(line, own, reg_names, lconf.aliases,
                                                 canonical)

    now = w.now()
    sessions = cursor["sessions"]
    projects: List[_Project] = []
    # Projects whose SESSION STORE could not be read are not "nothing changed": the
    # count is printed, stored in last_run, and fails the run — a night that skipped
    # a project is not a green night.
    store_skipped = 0
    for name, resolved, all_names in registry:
        pkey = th.project_key(resolved)
        project = _Project(pkey=pkey, name=name, names=all_names)
        try:
            project.plan, project.auto, project.unreadable = _select_project(
                w, conf, directory, resolved, name, all_names, pkey, cursor, now, only_keys)
        except transcripts.FactsUnreadable:
            logger.warning("threads find: the session store could not be read; "
                           "project skipped")
            skipped_count += 1
            store_skipped += 1
            continue
        except OSError as exc:
            logger.warning("threads find: a transcript could not be read (%s); "
                           "project skipped", type(exc).__name__)
            skipped_count += 1
            store_skipped += 1
            continue
        if not dry:
            # records from before `said_by` existed: a script pass, no model call
            _backfill_said_by(w, conf, directory, resolved, pkey)
        by_reader: Dict[str, List[SessionRead]] = {}
        for session in project.plan:
            by_reader.setdefault(session.reader, []).append(session)
        for reader in (READER_GLM, READER_SONNET):
            project.batches.extend(_batch(
                by_reader.get(reader, []), conf.batch_tokens, in_bytes=conf.bulk_provider == bulk_call.AGY))
        projects.append(project)

    if dry:
        total_sessions = total_calls = 0
        for project in projects:
            proj_path = str(name_paths.get(project.name) or "") or None
            if any(glm_read.project_denied_in_session(nm, proj_path, get=w.get)
                   for nm in (project.names or (project.name,))):
                continue
            readers = sorted({s.reader for s in project.plan}) or ["none"]
            total_sessions += len(project.plan) + len(project.auto)
            total_calls += len(project.batches)
            w.out(f"{project.name} ({project.pkey}): {len(project.plan)} session(s) "
                  f"to read · reader(s) {', '.join(readers)} · {len(project.batches)} "
                  f"call(s)")
        w.out(f"find --dry-run: {total_sessions} session(s), {total_calls} call(s)")
        return 0

    # The prompt file was read ONCE, before anything was created (see find): an
    # unreadable prompt refuses the run up front instead of failing on the first
    # batch after the state was touched.
    reader = w.find_reader if getattr(w, "find_reader", None) is not None \
        else default_reader(w.get, directory)
    sleep = w.sleep if getattr(w, "sleep", None) is not None else time.sleep
    # An explicit --max-calls of 0 or a negative number is floored at 1 — it must
    # mean "at least one call", never "every batch left by budget" (a silent no-op
    # night after night).
    raw_calls = getattr(args, "max_calls", None)
    max_calls = conf.max_calls if raw_calls is None else max(1, int(raw_calls))

    calls_made = 0
    glm_dead = False
    dead_readers: Set[str] = set()
    # per project key: counts only (the logging rule)
    stats: Dict[str, Dict[str, Any]] = {}
    dropped_total: Dict[str, Dict[str, int]] = {READER_GLM: {}, READER_SONNET: {}}
    # thread-ledger-asks: the person's instructions per reader — counts only
    asks_total: Dict[str, Dict[str, int]] = {}
    unread_total: Dict[str, int] = {}
    read_total = new_total = again_total = left_total = unreadable_total = 0
    cut_sessions = 0                    # sessions read here with a PERSON line cut

    def bucket(pkey: str) -> Dict[str, Any]:
        return stats.setdefault(pkey, {"read": 0, "unread": {}, "new": 0, "again": 0,
                                       "left": 0, "calls": 0})

    def checkpoint() -> None:
        # The cursor is saved after EVERY call: an exception ten paid calls in must
        # not cost ten calls' worth of cursor. ``last_run`` moves only at the end.
        try:
            save_cursor(directory, cursor)
        except OSError as exc:
            logger.warning("threads find: a mid-run cursor save failed (%s)",
                           type(exc).__name__)

    def miss(session: SessionRead, reason: str) -> None:
        # a malformed (non-dict) cursor entry is replaced, never trusted
        entry = sessions.get(session.key)
        if not isinstance(entry, dict):
            entry = {}
            sessions[session.key] = entry
        entry["misses"] = _int(entry.get("misses")) + 1
        entry["last_reason"] = reason
        if run_token:
            entry["miss_run"] = run_token
        b = bucket(session.pkey)
        b["unread"][reason] = b["unread"].get(reason, 0) + 1
        unread_total[reason] = unread_total.get(reason, 0) + 1

    def note_unread(session: SessionRead, reason: str) -> None:
        # Counted in the summary only: a reader that cannot be started is not the
        # session's miss — three nights of it must not move the session to Sonnet.
        b = bucket(session.pkey)
        b["unread"][reason] = b["unread"].get(reason, 0) + 1
        unread_total[reason] = unread_total.get(reason, 0) + 1

    def mark_read(session: SessionRead, model: str, candidates: int,
                  dropped: int = 0) -> None:
        sessions[session.key] = {"size": session.size, "read_at": now, "model": model,
                                 "candidates": candidates, "misses": 0,
                                 "dropped": dropped, "asks": conf.asks,
                                 "person_cut": session.digest.person_cut}
        if run_token:
            sessions[session.key]["run"] = run_token
        bucket(session.pkey)["read"] += 1
        nonlocal read_total, cut_sessions
        read_total += 1
        if session.digest.person_cut:
            cut_sessions += 1

    for project in projects:
        unreadable_total += project.unreadable
        if project.unreadable:
            bucket(project.pkey)["unread"]["unreadable-transcript"] = project.unreadable
            unread_total["unreadable-transcript"] = \
                unread_total.get("unreadable-transcript", 0) + project.unreadable

    # round-robin across projects: first batch of every project, then the second…
    order: List[Tuple[_Project, List[SessionRead]]] = []
    depth = max((len(p.batches) for p in projects), default=0)
    for i in range(depth):
        for project in projects:
            if i < len(project.batches):
                order.append((project, project.batches[i]))

    # Wall time per reader kind, per call: a reader that slows down shows here
    # before it shows as a night of timeouts.
    call_s: Dict[str, List[float]] = {}

    for project, batch in order:
        kind = batch[0].reader
        model = conf.glm_model if kind == READER_GLM else conf.sonnet_model
        if calls_made >= max_calls:
            left_total += len(batch)
            bucket(project.pkey)["left"] += len(batch)
            continue                        # cursor untouched: no miss for the unattempted
        if kind == READER_GLM and glm_dead:
            for session in batch:
                miss(session, "no-credit")  # unread without a call
            continue
        if kind in dead_readers:
            for session in batch:
                note_unread(session, "reader-missing")
            continue
        prompt = build_prompt(batch, prompt_header)
        started = time.monotonic()
        try:
            outcome = _as_outcome(reader(kind, prompt))
        except Exception as exc:                        # noqa: BLE001 — a reader crash is a failed read
            logger.warning("threads find: the reader raised (%s)", type(exc).__name__)
            outcome = ReadOutcome("failed", "")
        call_s.setdefault(kind, []).append(time.monotonic() - started)
        calls_made += 1
        bucket(project.pkey)["calls"] += 1
        if outcome.status == "reader-missing":
            # That reader kind is dead for the rest of the run: the sessions of this
            # batch and of the remaining batches of the kind get no miss and their
            # cursor entries stay untouched.
            logger.error("threads find: the %s reader could not be started", kind)
            dead_readers.add(kind)
            for session in batch:
                note_unread(session, "reader-missing")
            continue
        if outcome.status == "no-credit" and kind == READER_GLM:
            glm_dead = True
        if outcome.status != "ok":
            for session in batch:
                miss(session, outcome.status)
            checkpoint()
            continue
        batch_ids = {s.session for s in batch}
        digests = {s.session: s.digest for s in batch}
        candidates_by_session, nones, dropped = parse_answer(outcome.text, batch_ids)
        for reason, count in dropped.items():
            dropped_total[kind][reason] = dropped_total[kind].get(reason, 0) + count
        admissible: List[dict] = []
        dropped_per_session: Dict[str, int] = {}
        # counted per answer line, and added to the run's totals only once the batch
        # is stored: a batch that is left unread and read again must not count twice
        asks_now = {name: 0 for name in ASK_COUNTS}
        finished_now: Dict[str, List[str]] = {}
        for sid, cands in candidates_by_session.items():
            for cand in cands:
                if conf.asks and is_finished_line(cand):
                    # an instruction the reader says the session finished
                    verdict, why = judge_finished(cand, digests)
                    if verdict == FINISHED:
                        asks_now["listed"] += 1
                        asks_now["finished"] += 1
                        finished_now.setdefault(sid, []).append(_norm(str(cand.get("ask"))))
                        continue
                    if verdict != UNPROVEN:
                        asks_now["dropped"] += 1
                        dropped_per_session[sid] = dropped_per_session.get(sid, 0) + 1
                        dropped_total[kind][why] = dropped_total[kind].get(why, 0) + 1
                        continue
                    asks_now["unproven"] += 1
                    cand = unproven_candidate(cand)
                reason = admit(cand, digests)
                if reason is None:
                    admissible.append(cand)
                    if conf.asks and said_by(str(cand.get("quote")),
                                             digests[str(cand.get("session"))].text
                                             )[0] in PERSON_SAID:
                        asks_now["listed"] += 1
                        asks_now["open"] += 1
                else:
                    dropped_per_session[sid] = dropped_per_session.get(sid, 0) + 1
                    dropped_total[kind][reason] = dropped_total[kind].get(reason, 0) + 1
        if admissible:
            outcome_store, new, again = _store(
                directory, project.pkey, project.name, model, now, admissible, sleep=sleep,
                session_ends={s.session: transcripts._epoch(s.digest.last_ts)
                              for s in batch},
                digests=digests, about=about_for(project.name))
            if outcome_store != "ok":
                for session in batch:
                    miss(session, outcome_store)
                checkpoint()
                continue
            new_total += new
            again_total += again
            bucket(project.pkey)["new"] += new
            bucket(project.pkey)["again"] += again
        if conf.asks:
            totals = asks_total.setdefault(kind, {name: 0 for name in ASK_COUNTS})
            for name in ASK_COUNTS:
                totals[name] += asks_now[name]
        # the sample's sessions keep their finished instructions (eval): nothing is
        # kept for any other session, and the helper never raises
        for session in batch:
            if session.key in sample_set and (session.session in nones
                                              or session.session in candidates_by_session):
                evalsample.keep_finished(directory, session.key,
                                         finished_now.get(session.session, []), now)
        stored_per_session: Dict[str, int] = {}
        for cand in admissible:
            stored_per_session[str(cand.get("session"))] = \
                stored_per_session.get(str(cand.get("session")), 0) + 1
        for session in batch:
            if session.session in nones or session.session in candidates_by_session:
                mark_read(session, model, stored_per_session.get(session.session, 0),
                          dropped_per_session.get(session.session, 0))
            else:
                miss(session, "not-answered")
        checkpoint()

    # the links: a script pass over the person's instructions stored now or earlier
    link_tally = _new_link_tally()
    if lconf.on:
        try:
            _link_pass(w, lconf, conf, directory, registry if not only else
                       [e for e in registry if e[0] == only], name_paths, reg_names,
                       link_tally, canonical)
        except Exception as exc:                        # noqa: BLE001 - never the run
            logger.warning("threads find: the link pass failed (%s)", type(exc).__name__)

    # sessions whose digest built to None: read by script, zero candidates, no call
    for project in projects:
        for key, _size in project.auto:
            sessions[key] = {"size": _size, "read_at": now, "model": "none",
                             "candidates": 0, "misses": 0, "dropped": 0,
                             "asks": conf.asks}
            if run_token:
                sessions[key]["run"] = run_token
            bucket(project.pkey)["read"] += 1
            read_total += 1
    checkpoint()

    last_run = {
        "at": now,
        "calls": calls_made,
        "total": {
            "read": read_total,
            "unread": unread_total,
            "new": new_total,
            "again": again_total,
            "dropped": {k: v for k, v in dropped_total.items() if v},
            "left_by_budget": left_total,
            "unreadable": unreadable_total,
            "person_line_cut": cut_sessions,
            "skipped_projects": store_skipped,
            "asks": {k: v for k, v in sorted(asks_total.items()) if conf.asks},
            "links": {"searched": link_tally["searched"], "linked": link_tally["linked"],
                      "not_searched": dict(sorted(link_tally["reasons"].items()))},
        },
        "projects": {pkey: data for pkey, data in sorted(stats.items())},
        "wall_s": {kind: {"calls": len(times), "total": round(sum(times)),
                          "longest": round(max(times))}
                   for kind, times in sorted(call_s.items())},
    }
    if only_keys is not None:
        # `eval --read` is not the night: the night's record stays what `status` shows.
        # (The backfill and link passes above also ran over the named projects' other
        # ledger records; they are idempotent script passes and may stay.)
        cursor["last_eval_run"] = last_run
    else:
        cursor["last_run"] = last_run
    try:
        save_cursor(directory, cursor)
    except OSError as exc:
        logger.error("threads find: the cursor cannot be saved (%s)", type(exc).__name__)
        w.out("✗ the cursor could not be saved")
        return 1
    dropped_count = sum(sum(v.values()) for v in dropped_total.values())
    w.out(f"find: calls {calls_made} · read {read_total} · unread {sum(unread_total.values())}"
          + (f" ({_reasons_line(unread_total)})" if unread_total else "")
          + f" · left by budget {left_total}"
          + f" · stored {new_total + again_total} ({new_total} new · {again_total} seen again)"
          + f" · dropped {dropped_count}"
          + (f" · unreadable transcripts {unreadable_total}" if unreadable_total else ""))
    for pkey in sorted(stats):
        data = stats[pkey]
        w.out(f"  {pkey}: calls {data['calls']} · read {data['read']}"
              + (f" · unread {_reasons_line(data['unread'])}" if data["unread"] else "")
              + f" · left {data['left']}")
    for kind in (READER_GLM, READER_SONNET):
        if dropped_total[kind]:
            w.out(f"  dropped by {kind}: {_reasons_line(dropped_total[kind])}")
    if conf.asks:
        for kind, counts in sorted(asks_total.items()):
            w.out(f"  instructions of the person ({kind}): listed {counts['listed']}"
                  f" · finished {counts['finished']} · open {counts['open']}"
                  f" · unproven finishes {counts['unproven']}"
                  f" · dropped {counts['dropped']}")
    if cut_sessions:
        w.out(f"  digests with a person's line cut: {cut_sessions} of {read_total} session(s) read")
    if link_tally["searched"] or link_tally["reasons"]:
        w.out(f"  links: searched {link_tally['searched']} · linked {link_tally['linked']}"
              + (f" · not searched {_reasons_line(link_tally['reasons'])}"
                 if link_tally["reasons"] else ""))
    for kind, times in sorted(call_s.items()):
        w.out(f"  {kind} wall time: {len(times)} call(s) · {round(sum(times))} s in all"
              f" · longest {round(max(times))} s of {round(conf.timeout_s)} s allowed")
    if store_skipped:
        w.out(f"skipped projects {store_skipped} (session store unreadable)")
    for kind in sorted(dead_readers):
        w.out(f"✗ the {kind} reader could not be started")
    logger.info("threads find: calls=%d read=%d unread=%d left=%d new=%d again=%d "
                "dropped=%d unreadable=%d skipped_projects=%d readers_missing=%d",
                calls_made, read_total, sum(unread_total.values()), left_total,
                new_total, again_total, dropped_count, unreadable_total,
                store_skipped, len(dead_readers))
    # A project whose session store cannot be read is NAMED (the line above, last_run,
    # status) but does not fail the run: a registry entry whose folder is gone reads
    # that way every night, and a unit that is always red hides the night a reader
    # could not be started.
    return 1 if dead_readers else 0
