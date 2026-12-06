"""A two-way Discord bridge for the question relay.

OpenSpec change: relay-discord-bridge.

The relay hands every blocking point to a configured command and reads the answer back from
its answer store. This module is that command for Discord, built on the REST API alone:

- `post`   — the relay envelope on stdin → one message per question in the channel, with the
             options as number reactions; a post record per question. Exit 0 only if all landed.
- `notify` — the relay's notification envelope → one plain message.
- `poll`   — run every minute by a user timer: for each open post, the allowed users'
             reactions and replies → `decide()` → `<answer dir>/<id>__<key>.json` → an
             acknowledgement on the post. A post whose question no longer waits is closed.
- `setup` / `status` / `test` — wire one machine, report, probe.

The contract it reads (measured, unchanged by this module): the envelope
`{"questions": [{id, key, question, optionsList, multi, audience, source, valasz_tar}]}`, the
answer file `{"valasz": text}`, and `<relay state>/waiting/<session>.json` carrying `id` while the
call waits. Logs carry call ids, keys, HTTP statuses and outcomes, never a question's or an
answer's text.
"""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import http.client
import json
import logging
import os
import re
import shutil
import stat
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from .. import local_config
from . import question_relay as qr

logger = logging.getLogger(__name__)

API = "https://discord.com/api/v10"
USER_AGENT = "DiscordBot (https://github.com/tatargabor/set-core, 1)"
HTTP_TIMEOUT_S = 15.0

KEY_CHANNEL = "relay_discord.channel_id"
KEY_ALLOWED = "relay_discord.allowed_users"
KEY_BOT_ID = "relay_discord.bot_id"
KEY_PREVIOUS = "relay_discord.previous"
KEY_AA_FORWARD = "auto_answer.forward_command"
TOKEN_NAME = "relay-discord.token"

# relay-discord-card-board: board mode (the default) keeps only the open questions in the channel.
KEY_MODE = "relay_discord.mode"
KEY_LINGER = "relay_discord.board_linger_s"
KEY_NOTIFY_TTL = "relay_discord.notify_ttl_s"
KEY_NOTIFY_CHANNEL = "relay_discord.notify_channel_id"
KEY_GUILD = "relay_discord.guild_id"
#: relay-discord-forum-delete (B-341): `archive` keeps the old rename+archive+lock end of a
#: forum post; unset or any other value deletes the ended post's thread.
KEY_FORUM_ENDED = "relay_discord.forum_ended"
MODE_BOARD, MODE_LOG, MODE_FORUM = "board", "log", "forum"
#: The one value of `relay_discord.forum_ended` that keeps the archive-and-lock end.
ARCHIVE_MODE = "archive"
#: relay-discord-forum-board: Discord's limits and the channel type, read from its docs 2026-12-01.
CHANNEL_TYPE_FORUM = 15
THREAD_NAME_LIMIT = 100
FORUM_ARCHIVE_MINUTES = 10080
TAG_NAME_LIMIT = 20
FORUM_TAG_MAX = 20
ARCHIVE_TRIES = 5
DEFAULT_LINGER_S = 120.0
DEFAULT_NOTIFY_TTL_S = 3600.0
EMBED_TITLE_LIMIT = 256
EMBED_DESC_LIMIT = 4096
HEADER_QUESTION_CHARS = 80
BOARD_LOCK_WAIT_S = 20.0
PIN_TRIES = 3
#: The card colour per state: open blue, waiting grey, a problem amber, done green, ended grey.
CARD_COLOURS = {"open": 0x3B82F6, "defer": 0x9CA3AF, "unclear": 0xF59E0B, "recorded": 0x22C55E,
                "elsewhere": 0x22C55E, "closed": 0x6B7280, "late-held": 0xF59E0B,
                "late-delivered": 0x22C55E}

NUMBERS = ("1️⃣", "2️⃣", "3️⃣", "4️⃣", "5️⃣")
DEFER = "❌"
CLOSE = "✅"
RECORDED = "🖥️"
GRACE_S = 120.0
RETENTION_S = 7 * 24 * 3600
MESSAGE_LIMIT = 2000
REPLY_PAGES = 10
#: Discord limits reactions per channel to roughly four a second; a burst of 4–6 on one post
#: answers 429. Spacing them keeps the post's exit code clean.
REACTION_GAP_S = 0.3
RATE_LIMIT_TRIES = 3

KIND_LABELS = {"ask": "question", "permission": "permission prompt", "continuation": "what next?"}

UNIT_NAME = "set-relay-discord"

Getter = Callable[..., Any]


# --------------------------------------------------------------------------- #
# configuration
# --------------------------------------------------------------------------- #

def _text(value: Any) -> str:
    return str(value).strip() if value is not None else ""


def token_path() -> Path:
    return local_config.config_dir() / TOKEN_NAME


def read_token(path: Optional[Path] = None) -> Optional[str]:
    path = path or token_path()
    try:
        token = path.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    try:
        if path.stat().st_mode & (stat.S_IRWXG | stat.S_IRWXO):
            logger.warning("relay discord: %s is readable by others; chmod 600 it", path.name)
    except OSError:
        pass
    return token or None


def allowed_users(get: Getter = local_config.get) -> List[str]:
    """A JSON list, or ids separated by commas, spaces or lines (`set-config` stores a string)."""
    raw = get(KEY_ALLOWED)
    if raw is None:
        return []
    if isinstance(raw, (list, tuple)):
        items = [_text(x) for x in raw]
    else:
        text = _text(raw)
        items = []
        if text.startswith("["):
            try:
                data = json.loads(text)
                items = [_text(x) for x in data] if isinstance(data, list) else []
            except ValueError:
                logger.warning("relay discord: %s is not a valid JSON list", KEY_ALLOWED)
        if not items:
            items = re.split(r"[\s,]+", text)
    return [i for i in items if i.isdigit()]


def missing(get: Getter = local_config.get, token: Optional[str] = None) -> List[str]:
    """What the bridge cannot work without — named, so a half-configured machine says so."""
    out = []
    if not (token if token is not None else read_token()):
        out.append(f"the bot token ({token_path()})")
    if not _text(get(KEY_CHANNEL)).isdigit():
        out.append(KEY_CHANNEL)
    if not allowed_users(get):
        out.append(KEY_ALLOWED)
    return out


def mode(get: Getter = local_config.get) -> str:
    """`log` and `forum` as written; anything else is `board` — board is what the owner asked for."""
    value = _text(get(KEY_MODE)).lower()
    return value if value in (MODE_LOG, MODE_FORUM) else MODE_BOARD


def rec_mode(rec: Dict[str, Any]) -> str:
    """The mode a post was made in. A record from before board mode existed was a plain message."""
    return rec["mode"] if rec.get("mode") in (MODE_BOARD, MODE_FORUM) else MODE_LOG


def forum_ended_archive(get: Getter = local_config.get) -> bool:
    """True only when `relay_discord.forum_ended` is `archive` (case-insensitive, stripped):
    keep renaming, archiving and locking ended forum posts. Unset or any other value —
    the default — deletes them (B-341: an archived post keeps asking for attention)."""
    return _text(get(KEY_FORUM_ENDED)).lower() == ARCHIVE_MODE


def carded(rec: Dict[str, Any]) -> bool:
    """Board and forum posts are cards: state by editing, an end after the linger."""
    return rec_mode(rec) in (MODE_BOARD, MODE_FORUM)


#: The decider's first line on a forwarded question (`auto_answer_worker.headline`): kept on the
#: card, but in a post's name only its mark — the name is what the forum list shows.
_HEADLINE = re.compile(r"^\s*(🔴 YOU DECIDE|🤖 AUTO) — [^\n]*\n\s*\n")
_NO_AUTO = re.compile(r"\[no-auto\]\s*", re.I)


def post_title(question: Any) -> str:
    """A forum post's name: the question on one line, cut to Discord's 100 characters.

    Measured on the first live forum post (2026-12-01): its name was the decider's banner
    "🔴 YOU DECIDE — the auto-answer will not answer this (…)", the same on every such post.
    The banner becomes its mark, and the `[no-auto]` marker is dropped from the name."""
    text = _text(question)
    mark = ""
    m = _HEADLINE.match(text)
    if m:
        mark, text = m.group(1).split()[0] + " ", text[m.end():]
    line = mark + (" ".join(_NO_AUTO.sub("", text).split()) or "a question")
    return line if len(line) <= THREAD_NAME_LIMIT else line[:THREAD_NAME_LIMIT - 1] + "…"


def project_of(source: Any) -> str:
    """The asking project from the envelope's `source` ("<project> · <session>"), tag-sized."""
    return _text(source).split(" · ")[0].strip()[:TAG_NAME_LIMIT]


def seconds(get: Getter, key: str, default: float) -> float:
    """A non-negative number of seconds from config; anything else is the default, said once per run."""
    raw = get(key)
    if raw is None or _text(raw) == "":
        return default
    try:
        value = float(raw)
    except (TypeError, ValueError):
        value = -1.0
    if value < 0:
        logger.warning("relay discord: %s is not a non-negative number; using %s", key, default)
        return default
    return value


# --------------------------------------------------------------------------- #
# the answer rules — pure
# --------------------------------------------------------------------------- #

@dataclass
class Verdict:
    state: str                 # "answer" | "defer" | "wait" | "unclear"
    text: str = ""
    how: str = ""


_NUMBERED = re.compile(r"^\s*([1-9])(?!\d)\s*[.,:;)—–-]?\s*(.*)$", re.S)


def decide(options: List[str], multi: bool, reactions: Dict[str, List[str]],
           replies: List[Dict[str, str]], allowed: List[str], bot_id: str = "") -> Verdict:
    """The answer to one post, from who reacted with what and who replied what.

    `reactions` maps an emoji to the user ids that added it; `replies` are the replies to the
    post in time order (`{"author": id, "text": str}`). Only allowed users count, never the bot.
    ❌ defers. Multi-select collects numbers and replies and only ✅ closes. Single-select: the
    last reply wins ("2, note" = option 2 plus the note), else exactly one number reaction.
    """
    ok = set(allowed) - ({bot_id} if bot_id else set())

    def by_allowed(emoji: str) -> bool:
        return any(u in ok for u in reactions.get(emoji, []))

    if by_allowed(DEFER):
        return Verdict("defer", how="reaction")
    chosen = [i for i, e in enumerate(NUMBERS[:len(options)]) if by_allowed(e)]
    texts = [r["text"].strip() for r in replies if r.get("author") in ok and _text(r.get("text"))]
    if multi:
        if not by_allowed(CLOSE):
            return Verdict("wait", how="collecting" if (chosen or texts) else "nothing yet")
        parts = [options[i] for i in chosen] + texts
        if not parts:
            return Verdict("unclear", how="✅ with nothing chosen")
        return Verdict("answer", " · ".join(parts), "reactions+text" if texts else "reactions")
    if texts:
        last = texts[-1]
        m = _NUMBERED.match(last)
        if m and int(m.group(1)) <= len(options):
            option = options[int(m.group(1)) - 1]
            note = m.group(2).strip()
            return Verdict("answer", f"{option} — {note}" if note else option, "number reply")
        return Verdict("answer", last, "reply")
    if len(chosen) == 1:
        return Verdict("answer", options[chosen[0]], "reaction")
    if len(chosen) > 1:
        return Verdict("unclear", how="more than one option on a single-select question")
    return Verdict("wait", how="nothing yet")


def kind_label(kind: str) -> str:
    return KIND_LABELS.get(_text(kind), "question")


def message_text(entry: Dict[str, Any], kind: str) -> str:
    """The post: who asks, what kind, the question, the numbered options, how to answer."""
    options = [str(o) for o in entry.get("optionsList") or []]
    multi = bool(entry.get("multi"))
    head = f"❓ **{_text(entry.get('source')) or 'an agent'}** — {kind_label(kind)}"
    lines = []
    for i, o in enumerate(options):
        mark = NUMBERS[i] if i < len(NUMBERS) else f"{i + 1}."
        lines.append(f"{mark} {o}")
    if multi:
        how = "Pick any numbers, add a reply for anything else, then ✅ to send. ❌ leaves it for later."
    else:
        how = ("React with a number, or reply with text (\"2, …\" adds a note to option 2). "
               "❌ leaves it for later.")
    tail = [*lines, "", how, f"`{entry.get('id')}#{entry.get('key')}`"]
    question = _text(entry.get("question"))
    room = MESSAGE_LIMIT - len(head) - sum(len(t) + 1 for t in tail) - 4
    if len(question) > room:
        question = question[:max(room - 1, 0)] + "…"
    return "\n".join([head, question, "", *tail])[:MESSAGE_LIMIT]


# --------------------------------------------------------------------------- #
# board mode: the card, the board state, the header (relay-discord-card-board)
# --------------------------------------------------------------------------- #

#: What a card says in each state. The same words log mode posts as replies, so the two modes
#: tell the operator the same thing; `{text}` / `{how}` come from the decided answer.
STATE_LINES = {
    "open": "",
    "defer": "⏸ Left for later (❌). Remove the ❌ to answer it here.",
    "unclear": "⚠ Not taken as an answer: {how}. Change the reactions or reply with text.",
    "recorded": "🖥️ Recorded ({how}): {text}",
    "elsewhere": "✔ Answered elsewhere (the fleet, the terminal or the automatic answer); "
                 "nothing was taken from here.",
    "closed": "🔒 Closed — this question no longer waits (it was answered at the terminal, "
              "released, or timed out) and no answer was decided here.",
    "late-held": "📬 Your answer arrived after the question stopped waiting. It is kept, and will "
                 "be handed to the session as soon as it is reachable.",
    "late-delivered": "📬 Handed to the session (late — the question's call had already ended): {text}",
}


def _md(value: Any) -> str:
    """An answer inside the bold state line: one line, Discord's markdown characters escaped."""
    return re.sub(r"([\\*_~`|>])", r"\\\1", " ".join(_text(value).split()))


def card_embed(rec: Dict[str, Any]) -> Dict[str, Any]:
    """The card of one post, rendered from its record alone (so every poll renders the same card)."""
    options = [str(o) for o in rec.get("options") or []]
    multi = bool(rec.get("multi"))
    state = rec.get("card_state") or "open"
    title = f"❓ {_text(rec.get('source')) or 'an agent'} — {kind_label(rec.get('kind') or 'ask')}"
    lines = [f"{NUMBERS[i] if i < len(NUMBERS) else f'{i + 1}.'} {o}" for i, o in enumerate(options)]
    if multi:
        how = "Pick any numbers, add a reply for anything else, then ✅ to send. ❌ leaves it for later."
    else:
        how = "React with a number, or reply with text (\"2, …\" adds a note to option 2). ❌ leaves it for later."
    detail = rec.get("card_detail") or {}
    status = STATE_LINES.get(state, "").format(text=_md(detail.get("text", "")), how=_md(detail.get("how", "")))
    tail = [*lines, "", how]
    if status:
        tail += ["", f"**{status}**"]
    tail += [f"_{n}_" for n in rec.get("card_notes") or []]
    question = _text(rec.get("question"))
    room = EMBED_DESC_LIMIT - sum(len(t) + 1 for t in tail) - 2
    if len(question) > room:
        question = question[:max(room - 1, 0)] + "…"
    return {"title": title[:EMBED_TITLE_LIMIT],
            "description": "\n".join([question, "", *tail])[:EMBED_DESC_LIMIT],
            "footer": {"text": f"{rec.get('id')}#{rec.get('key')}"},
            "color": CARD_COLOURS.get(state, CARD_COLOURS["open"])}


def _digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]


def board_path(base: Optional[Path] = None) -> Path:
    """Beside `posts/`, never inside it: `load_records` must not read the board as a post."""
    return (base or qr.state_dir()) / "discord" / "board.json"


def load_board(base: Optional[Path] = None) -> Dict[str, Any]:
    unreadable = False
    try:
        data = json.loads(board_path(base).read_text(encoding="utf-8"))
    except FileNotFoundError:
        data = {}
    except (OSError, ValueError) as exc:
        logger.warning("relay discord: the board state is unreadable (%s); it is left as it is", type(exc).__name__)
        data, unreadable = {}, True
    if not isinstance(data, dict):
        data, unreadable = {}, True
    data.setdefault("channels", {})
    data.setdefault("notifications", [])
    data.setdefault("forums", {})
    if unreadable:
        # Saving an empty board over it would forget the header id (a second header) and every
        # notification's expiry; left alone, a person can repair or remove the file (review W3).
        data["_unreadable"] = True
    return data


def save_board(board: Dict[str, Any], base: Optional[Path] = None) -> None:
    if board.get("_unreadable"):
        logger.warning("relay discord: the board state was unreadable; not overwritten")
        return
    _private_write(board_path(base), board)


class _BoardLock:
    """One writer of the board at a time: the relay hook's `post`/`notify` and the timer's `poll`
    each read-modify-write `board.json` across HTTP calls (review W4/W5). Bounded: a holder
    that hangs costs the waiter `BOARD_LOCK_WAIT_S`, then the waiter goes on without it and
    says so — a late header is repaired by the next poll; a lost question is not acceptable."""

    def __init__(self, base: Optional[Path]):
        self.path = board_path(base).with_name("board.lock")
        self.fd: Optional[int] = None

    def __enter__(self) -> bool:
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.fd = os.open(self.path, os.O_WRONLY | os.O_CREAT, 0o600)
        deadline = time.monotonic() + BOARD_LOCK_WAIT_S
        while True:
            try:
                fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return True
            except OSError:
                if time.monotonic() >= deadline:
                    logger.warning("relay discord: the board lock is held for over %ss; going on without it",
                                   BOARD_LOCK_WAIT_S)
                    return False
                time.sleep(0.2)

    def __exit__(self, *exc: Any) -> None:
        if self.fd is not None:
            try:
                fcntl.flock(self.fd, fcntl.LOCK_UN)
            finally:
                os.close(self.fd)
                self.fd = None


def header_text(open_recs: List[Dict[str, Any]], guild: str, channel: str) -> str:
    """The board's header: the open count, and one line per open card with a jump link."""
    if not open_recs:
        return "📋 **No open questions.**"
    head = f"📋 **Open questions: {len(open_recs)}**"
    lines: List[str] = []
    for n, rec in enumerate(sorted(open_recs, key=lambda r: int(r["message_id"]))):
        q = " ".join(_text(rec.get("question")).split())
        if len(q) > HEADER_QUESTION_CHARS:
            q = q[:HEADER_QUESTION_CHARS - 1] + "…"
        link = f" → https://discord.com/channels/{guild}/{channel}/{rec['message_id']}" if guild else ""
        line = f"• {_text(rec.get('source')) or 'an agent'} — {kind_label(rec.get('kind') or 'ask')}: {q}{link}"
        rest = f"… and {len(open_recs) - n} more"
        if len(head) + sum(len(x) + 1 for x in lines) + len(line) + len(rest) + 3 > MESSAGE_LIMIT:
            lines.append(rest)
            break
        lines.append(line)
    return "\n".join([head, *lines])


# --------------------------------------------------------------------------- #
# post records
# --------------------------------------------------------------------------- #

def posts_dir(base: Optional[Path] = None) -> Path:
    return (base or qr.state_dir()) / "discord" / "posts"


def _private_write(path: Path, data: Dict[str, Any]) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    # Per process: the relay hook's `post` and the timer's `poll` may write at once (review W3).
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(json.dumps(data, ensure_ascii=False, indent=1) + "\n")
    os.replace(tmp, path)


def record_path(cid: str, key: str, base: Optional[Path] = None) -> Path:
    return posts_dir(base) / f"{qr._safe_id(cid)}__{qr._safe_id(key)}.json"


def load_records(base: Optional[Path] = None) -> List[Dict[str, Any]]:
    out = []
    folder = posts_dir(base)
    if not folder.is_dir():
        return out
    for path in sorted(folder.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            logger.warning("relay discord: post record %s unreadable (%s)", path.name, type(exc).__name__)
            continue
        if isinstance(data, dict):
            out.append(data)
    return out


def save_record(rec: Dict[str, Any], base: Optional[Path] = None) -> None:
    _private_write(record_path(rec["id"], rec["key"], base), rec)


def prune(base: Optional[Path] = None, now: Optional[float] = None) -> int:
    now = time.time() if now is None else now
    removed = 0
    for rec in load_records(base):
        age = now - (_num(rec.get("ended")) or 0.0)
        if carded(rec) and not rec.get("deleted") and age <= 4 * RETENTION_S:
            # A card or post that has not left the board yet (the timer was off, Discord refused)
            # keeps its record, or nothing would ever remove it (forum review #3).
            continue
        if rec.get("state") in ("answered", "closed") and age > RETENTION_S:
            try:
                record_path(rec["id"], rec["key"], base).unlink()
                removed += 1
            except OSError:
                pass
    return removed


def waiting_ids(base: Optional[Path] = None) -> Optional[set]:
    """The call ids the relay waits on now; None when that cannot be known (then close nothing)."""
    folder = (base or qr.state_dir()) / "waiting"
    try:
        names = [n for n in os.listdir(folder) if n.endswith(".json")]
    except OSError:
        # A MISSING folder is unknown too, not "nothing waits": a post exists only because the
        # relay handed a call over, and the relay writes `waiting/` for it. A missing folder
        # means this process looks at a different state dir than the hook did (an env var the
        # timer lacks), and reading it as empty would close every live post.
        return None
    ids = set()
    for name in names:
        try:
            cid = json.loads((folder / name).read_text(encoding="utf-8")).get("id")
        except (OSError, ValueError, AttributeError):
            return None
        if not isinstance(cid, str) or not cid:
            return None
        ids.add(cid)
    return ids


def _num(value: Any) -> Optional[float]:
    """A record's numeric field, or None when it is missing or not a number (NOTE-4: one
    hand-edited record must never raise out of the loop that reads it)."""
    try:
        out = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return out


def released_ids(base: Optional[Path] = None) -> Dict[str, Optional[float]]:
    """The call ids the relay has RELEASED to the terminal (B-296), each mapped to when the
    call was parked — the release's own time — or to None when the parked record carries no
    usable time (the caller then counts from its first sight of the release). Every released
    `AskUserQuestion` call is parked with the session and tool-use ids its call id is made of.
    The grace exists only for a post whose hook has not written `waiting/` yet; a parked call
    is past that, so an answer decided on its post must not be written as if the hook still
    read it. A pulled-in call is in `waiting/` again and stays live. Never raises."""
    try:
        out: Dict[str, Optional[float]] = {}
        for r in qr.list_parked(base):
            at = r.get("parked")
            out[qr.call_id(str(r["session_id"]), str(r["tool_use_id"]))] = (
                float(at) if isinstance(at, (int, float)) and not isinstance(at, bool) else None)
        return out
    except Exception as exc:
        logger.warning("relay discord: the parked questions could not be read (%s)", type(exc).__name__)
        return {}


def ended_ids(base: Optional[Path] = None, now: Optional[float] = None,
              only: Optional[set] = None) -> Dict[str, float]:
    """The call ids the relay recorded as ended, each mapped to the epoch its wait ended
    (relay-discord-forum-delete). Records older than a day are ignored, as are a missing
    or unreadable folder and unreadable or malformed files — "cannot be read" is "none",
    and the grace keeps applying rather than closing a post that may still wait. The time
    lets the caller check the record against the post's own age (review C1: an ended
    record predating the post says nothing about it — the id was reused). `only` names the
    call ids the caller cares about, and nothing else is read (NOTE-1: a poll must not
    parse every ended file on every run); without it every file is read, as before.
    Never raises."""
    now = time.time() if now is None else now
    folder = (base or qr.state_dir()) / "ended"
    out: Dict[str, float] = {}
    try:
        names = [n for n in os.listdir(folder) if n.endswith(".json")]
    except OSError:
        return out
    if only is not None:
        wanted = {qr._safe_id(str(c)) for c in only}
        names = [n for n in names if n[:-5] in wanted]
    for name in names:
        try:
            data = json.loads((folder / name).read_text(encoding="utf-8"))
        except Exception as exc:  # NOTE-2: OverflowError, RecursionError — never raises
            logger.warning("relay discord: ended record %s unreadable (%s)", name[:-5], type(exc).__name__)
            continue
        cid = data.get("id") if isinstance(data, dict) else None
        ended = data.get("ended") if isinstance(data, dict) else None
        when = _num(ended) if isinstance(ended, (int, float)) and not isinstance(ended, bool) else None
        if isinstance(cid, str) and cid and when is not None and now - when <= qr.ENDED_RETENTION_S:
            out[cid] = when
    return out


def answer_path(rec: Dict[str, Any]) -> Path:
    return qr.answer_file(Path(rec["answer_dir"]), rec["id"], rec["key"])


def write_answer(rec: Dict[str, Any], text: str, how: str = "") -> bool:
    """`{"valasz": text}` (plus provenance when `how` is given), mode 600, never over an
    existing file. False when one already exists."""
    path = answer_path(rec)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload: Dict[str, Any] = {"valasz": text}
    if how:
        payload["forras"] = "discord"
        payload["hogyan"] = how
    # Written whole into a private temp file, then linked into place: the link is atomic and
    # fails if the answer exists, so a crash never leaves an empty answer file that the relay
    # cannot read and the next poll would take for "answered elsewhere".
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(payload, ensure_ascii=False))
        try:
            os.link(tmp, path)
        except FileExistsError:
            return False
        return True
    finally:
        try:
            tmp.unlink()
        except OSError:
            pass


# --------------------------------------------------------------------------- #
# Discord REST
# --------------------------------------------------------------------------- #

class DiscordError(Exception):
    def __init__(self, status: int, where: str):
        super().__init__(f"Discord answered {status} on {where}")
        self.status = status


Opener = Callable[[urllib.request.Request, float], Tuple[int, bytes, Dict[str, str]]]


def _urlopen(req: urllib.request.Request, timeout: float) -> Tuple[int, bytes, Dict[str, str]]:
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - fixed API host
            return resp.status, resp.read(), dict(resp.headers)
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read() if exc.fp else b"", dict(exc.headers or {})


class Discord:
    """The handful of REST calls the bridge makes. `opener` is injectable for tests."""

    def __init__(self, token: str, opener: Opener = _urlopen, sleep: Callable[[float], None] = time.sleep):
        self.token, self.opener, self.sleep = token, opener, sleep

    def call(self, method: str, path: str, body: Optional[Dict[str, Any]] = None) -> Any:
        where = f"{method} {re.sub(r'/[0-9]{6,}', '/<id>', path.split('?')[0])}"
        data = json.dumps(body).encode() if body is not None else None
        for attempt in range(1, RATE_LIMIT_TRIES + 1):
            req = urllib.request.Request(API + path, data=data, method=method, headers={
                "Authorization": f"Bot {self.token}", "User-Agent": USER_AGENT,
                **({"Content-Type": "application/json"} if data is not None else {})})
            try:
                status, raw, headers = self.opener(req, HTTP_TIMEOUT_S)
            except (OSError, urllib.error.URLError, http.client.HTTPException) as exc:
                logger.warning("relay discord: %s failed (%s)", where, type(exc).__name__)
                raise DiscordError(0, where) from exc
            if status == 429 and attempt < RATE_LIMIT_TRIES:
                try:
                    wait = float(json.loads(raw or b"{}").get("retry_after", 1.0))
                except ValueError:
                    wait = 1.0
                self.sleep(min(max(wait, 0.1), 10.0))
                continue
            if status >= 300:
                logger.warning("relay discord: %s → %s", where, status)
                raise DiscordError(status, where)
            try:
                return json.loads(raw) if raw else None
            except ValueError as exc:
                logger.warning("relay discord: %s → %s with a body that is not JSON", where, status)
                raise DiscordError(status, where) from exc
        raise DiscordError(429, where)

    def me(self) -> Dict[str, Any]:
        return self.call("GET", "/users/@me")

    def channel(self, channel_id: str) -> Dict[str, Any]:
        return self.call("GET", f"/channels/{channel_id}")

    def send(self, channel_id: str, content: str, reply_to: Optional[str] = None) -> Dict[str, Any]:
        body: Dict[str, Any] = {"content": content[:MESSAGE_LIMIT], "allowed_mentions": {"parse": []}}
        if reply_to:
            body["message_reference"] = {"message_id": reply_to, "fail_if_not_exists": False}
        return self.call("POST", f"/channels/{channel_id}/messages", body)

    def react(self, channel_id: str, message_id: str, emoji: str) -> None:
        self.call("PUT", f"/channels/{channel_id}/messages/{message_id}/reactions/"
                         f"{urllib.parse.quote(emoji)}/@me")

    def message(self, channel_id: str, message_id: str) -> Dict[str, Any]:
        return self.call("GET", f"/channels/{channel_id}/messages/{message_id}")

    def send_card(self, channel_id: str, embed: Dict[str, Any]) -> Dict[str, Any]:
        """A message that is only a card: empty content, so the channel list shows the embed."""
        return self.call("POST", f"/channels/{channel_id}/messages",
                         {"content": "", "embeds": [embed], "allowed_mentions": {"parse": []}})

    def edit_card(self, channel_id: str, message_id: str, embed: Dict[str, Any]) -> None:
        self.call("PATCH", f"/channels/{channel_id}/messages/{message_id}", {"embeds": [embed]})

    def edit_text(self, channel_id: str, message_id: str, content: str) -> None:
        self.call("PATCH", f"/channels/{channel_id}/messages/{message_id}",
                  {"content": content[:MESSAGE_LIMIT], "allowed_mentions": {"parse": []}})

    def delete(self, channel_id: str, message_id: str) -> bool:
        """True when deleted now, False when it was already gone (404 is the goal, not an error)."""
        try:
            self.call("DELETE", f"/channels/{channel_id}/messages/{message_id}")
        except DiscordError as exc:
            if exc.status == 404:
                return False
            raise
        return True

    def delete_thread(self, thread_id: str) -> str:
        """Delete a forum post's thread: "deleted", or "gone" when Discord already removed
        it. A refusal (403, Manage Threads) raises — the caller decides whether to archive
        the post instead (relay-discord-forum-delete). An empty id is refused outright
        (review W4): `DELETE /channels/` must never be built from nothing."""
        if not _text(thread_id):
            raise ValueError("delete_thread needs a thread id")
        try:
            self.call("DELETE", f"/channels/{thread_id}")
        except DiscordError as exc:
            if exc.status == 404:
                return "gone"
            raise
        return "deleted"

    def start_post(self, forum_id: str, name: str, embed: Optional[Dict[str, Any]] = None,
                   content: str = "", tags: Optional[List[str]] = None) -> Dict[str, Any]:
        """A forum post: the thread and its starter message, which has the thread's id."""
        message: Dict[str, Any] = {"content": content[:MESSAGE_LIMIT], "allowed_mentions": {"parse": []}}
        if embed is not None:
            message["embeds"] = [embed]
        body: Dict[str, Any] = {"name": name[:THREAD_NAME_LIMIT], "auto_archive_duration": FORUM_ARCHIVE_MINUTES,
                                "message": message}
        if tags:
            body["applied_tags"] = tags[:5]
        return self.call("POST", f"/channels/{forum_id}/threads", body)

    def unarchive(self, thread_id: str) -> None:
        self.call("PATCH", f"/channels/{thread_id}", {"archived": False})

    def close_post(self, thread_id: str, name: str, lock: bool = True) -> str:
        """Rename, archive and lock a forum post: "locked", "archived" (lock refused) or "gone".

        Locking needs Manage Threads; the creator may archive without it, so a 403 is retried
        once without the lock. An already archived post takes no rename: a 400 reopens it once
        and tries again (Discord docs, threads topic, read 2026-12-01)."""
        name = name[:THREAD_NAME_LIMIT]
        steps = ([({"name": name, "archived": True, "locked": True}, "locked")] if lock else []) \
            + [({"name": name, "archived": True}, "archived")]
        reopened = False
        i = 0
        while i < len(steps):
            body, result = steps[i]
            try:
                self.call("PATCH", f"/channels/{thread_id}", body)
                return result
            except DiscordError as exc:
                if exc.status == 404:
                    return "gone"
                if exc.status == 400 and not reopened:
                    reopened = True
                    self.unarchive(thread_id)
                    continue
                if exc.status != 403 or result == "archived":
                    raise
            i += 1
        return "archived"

    def forum_tags(self, forum_id: str) -> List[Dict[str, Any]]:
        return list((self.channel(forum_id) or {}).get("available_tags") or [])

    def add_forum_tag(self, forum_id: str, name: str, existing: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Append one tag to the forum's tags (Manage Channels); returns the forum's tags after it."""
        tags = [{k: t[k] for k in ("id", "name", "moderated", "emoji_id", "emoji_name") if k in t} for t in existing]
        out = self.call("PATCH", f"/channels/{forum_id}", {"available_tags": [*tags, {"name": name}]}) or {}
        return list(out.get("available_tags") or [])

    def pin(self, channel_id: str, message_id: str) -> None:
        """The current pins route; the older `/pins/<id>` one when this API answers 404/405 to it."""
        try:
            self.call("PUT", f"/channels/{channel_id}/messages/pins/{message_id}")
        except DiscordError as exc:
            if exc.status not in (404, 405):
                raise
            self.call("PUT", f"/channels/{channel_id}/pins/{message_id}")

    def reactors(self, channel_id: str, message_id: str, emoji: str) -> List[str]:
        users = self.call("GET", f"/channels/{channel_id}/messages/{message_id}/reactions/"
                                 f"{urllib.parse.quote(emoji)}?limit=100") or []
        return [str(u.get("id")) for u in users if isinstance(u, dict)]

    def messages_after(self, channel_id: str, after: str, pages: int = REPLY_PAGES) -> List[Dict[str, Any]]:
        """Every message after `after`, oldest first (Discord's page order is not relied on)."""
        out: Dict[int, Dict[str, Any]] = {}
        cursor = after
        for _ in range(pages):
            batch = self.call("GET", f"/channels/{channel_id}/messages?after={cursor}&limit=100") or []
            for m in batch:
                out[int(m["id"])] = m
            if len(batch) < 100:
                break
            cursor = str(max(int(m["id"]) for m in batch))
        return [out[k] for k in sorted(out)]


# --------------------------------------------------------------------------- #
# the commands
# --------------------------------------------------------------------------- #

@dataclass
class World:
    get: Getter = local_config.get
    client: Optional[Discord] = None
    base: Optional[Path] = None
    now: Callable[[], float] = time.time
    # Late-answer delivery (B-269): the live fleet terminals, the session records they are
    # matched through, and the typing itself — injectable so a test never touches a terminal.
    fleet: Optional[Callable[[], List[Dict[str, Any]]]] = None
    records: Optional[Path] = None
    type_line: Optional[Callable[[str, str], None]] = None

    def discord(self) -> Discord:
        if self.client is None:
            self.client = Discord(read_token() or "")
        return self.client


def post(payload: str, kind: str, w: World) -> int:
    """The forward command: one message per question. 0 only when every question was posted."""
    gaps = missing(w.get, token=None if w.client is None else "injected")
    if gaps:
        print("set-relay-discord: not configured — missing " + ", ".join(gaps), file=sys.stderr)
        logger.warning("relay discord post: not configured (%s)", ", ".join(gaps))
        return 2
    try:
        envelope = json.loads(payload)
        entries = [e for e in envelope.get("questions") or [] if isinstance(e, dict)]
    except (ValueError, AttributeError):
        entries = []
    if not entries:
        logger.warning("relay discord post: the envelope carries no question")
        return 4
    channel = _text(w.get(KEY_CHANNEL))
    d = w.discord()
    m = mode(w.get)
    board, forum = m == MODE_BOARD, m == MODE_FORUM
    cards_posted = False
    for e in entries:
        cid, key = _text(e.get("id")), _text(e.get("key"))
        options = [str(o) for o in e.get("optionsList") or []]
        multi = bool(e.get("multi"))
        try:
            already = json.loads(record_path(cid, key, w.base).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            already = None
        if isinstance(already, dict) and already.get("state") == "open":
            # A retried envelope (an earlier run failed on a later question): this one is up.
            logger.info("relay discord post [%s#%s]: already posted; not posted again", cid, key)
            continue
        rec = {"id": cid, "key": key, "kind": _text(kind) or "ask", "channel_id": channel,
               "message_id": "", "options": options, "multi": multi,
               "question": _text(e.get("question")), "source": _text(e.get("source")),
               "answer_dir": _text(e.get("valasz_tar")) or str((w.base or qr.state_dir()) / "answers"),
               "posted": w.now(), "state": "open", "mode": m}
        try:
            if forum:
                # One forum post per question; its starter message has the thread's id, so the
                # record addresses the thread as both channel and message (forum-board D2).
                project = project_of(e.get("source"))
                tag = _forum_tag(d, channel, project, w)
                rec["title"] = post_title(e.get("question"))
                try:
                    msg = d.start_post(channel, rec["title"], card_embed(rec), tags=[tag] if tag else None)
                except DiscordError as exc:
                    if not tag or exc.status not in (400, 403):
                        raise
                    # A post never fails because of a tag (forum review #1): a deleted or
                    # moderated tag is forgotten, and the post goes out without it.
                    logger.warning("relay discord post [%s#%s]: the project tag was refused (%s); posting "
                                   "without it", cid, key, exc.status)
                    _forget_tag(w, channel, project)
                    msg = d.start_post(channel, rec["title"], card_embed(rec))
                rec["forum_id"], rec["channel_id"] = channel, str(msg["id"])
            elif board:
                msg = d.send_card(channel, card_embed(rec))
            else:
                msg = d.send(channel, message_text(e, kind))
        except DiscordError as exc:
            if cards_posted:
                _refresh_headers(w, d)
            logger.warning("relay discord post [%s#%s]: not posted (%s)", cid, key, exc.status)
            return 3
        rec["message_id"] = str(msg["id"])
        if board or forum:
            rec["card_hash"] = _digest(card_embed(rec))
            cards_posted = cards_posted or board
        save_record(rec, w.base)
        for n, emoji in enumerate([*NUMBERS[:len(options)], *((CLOSE,) if multi else ()), DEFER]):
            if n:
                d.sleep(REACTION_GAP_S)
            try:
                d.react(rec["channel_id"], rec["message_id"], emoji)
            except DiscordError as exc:  # a missing reaction still leaves the reply path
                logger.warning("relay discord post [%s#%s]: reaction not added (%s)", cid, key, exc.status)
        logger.info("relay discord post [%s#%s]: posted (%d option(s)%s%s)", cid, key, len(options),
                    ", multi" if multi else "", ", card" if board else ", forum post" if forum else "")
    if cards_posted:
        _refresh_headers(w, d)
    return 0


def _forum_tag(d: Discord, forum_id: str, name: str, w: World) -> Optional[str]:
    """The forum's tag for the asking project: found, made when allowed, or None — never an error.

    The HTTP calls run outside the board lock; only the cache write takes it (forum review #4)."""
    if not name:
        return None
    st = load_board(w.base)["forums"].get(forum_id, {})
    cached = (st.get("tags") or {}).get(name)
    if cached:
        return cached
    flags: Dict[str, Any] = {}
    found = None
    try:
        tags = d.forum_tags(forum_id)
        found = next((str(t["id"]) for t in tags if _text(t.get("name")).casefold() == name.casefold()), None)
        if not found and len(tags) >= FORUM_TAG_MAX:
            if not st.get("tags_full"):
                logger.warning("relay discord: forum %s already has %d tags; posts go out without a project tag",
                               forum_id, FORUM_TAG_MAX)
            flags["tags_full"] = True
        elif not found and not st.get("tags_refused"):
            try:
                tags = d.add_forum_tag(forum_id, name, tags)
                found = next((str(t["id"]) for t in tags if _text(t.get("name")).casefold() == name.casefold()), None)
            except DiscordError as exc:
                if exc.status != 403:
                    raise
                logger.warning("relay discord: the bot may not add tags to forum %s (Manage Channels); "
                               "posts go out without a project tag", forum_id)
                flags["tags_refused"] = True
    except DiscordError as exc:
        logger.warning("relay discord: forum %s tags not read (%s); the post goes out untagged", forum_id, exc.status)

    def store(board: Dict[str, Any]) -> None:
        fst = board["forums"].setdefault(forum_id, {})
        fst.update(flags)
        if found:
            fst.setdefault("tags", {})[name] = found

    if found or flags:
        _update_board(w.base, store)
    return found


def _forget_tag(w: World, forum_id: str, name: str) -> None:
    """A cached tag Discord refused (deleted, renamed, moderated): drop it so the next post looks again."""
    def drop(board: Dict[str, Any]) -> None:
        (board["forums"].get(forum_id, {}).get("tags") or {}).pop(name, None)
    _update_board(w.base, drop)


def notify(payload: str, w: World) -> int:
    gaps = missing(w.get, token=None if w.client is None else "injected")
    if gaps:
        print("set-relay-discord: not configured — missing " + ", ".join(gaps), file=sys.stderr)
        return 2
    try:
        env = json.loads(payload)
    except ValueError:
        return 4
    if not isinstance(env, dict):
        return 4
    agent = _text(env.get("agent")) or _text(env.get("project")) or "an agent"
    text = f"🔔 **{agent}** — {_text(env.get('message')) or 'needs you at its terminal'}"
    m = mode(w.get)
    board = m in (MODE_BOARD, MODE_FORUM)
    own = _text(w.get(KEY_NOTIFY_CHANNEL))
    # Board and forum mode: a notification is an event, not a question — it goes to its own
    # channel and stays, or onto the board with an expiry so the board keeps only what still waits.
    main = _text(w.get(KEY_CHANNEL))
    channel = own if board and own.isdigit() and own != main else main
    as_post = m == MODE_FORUM and channel == main
    try:
        if as_post:
            # Nothing can be sent directly in a forum: the notification is a short post.
            msg = w.discord().start_post(channel, post_title(f"🔔 {agent}"), content=text)
        else:
            msg = w.discord().send(channel, text)
    except DiscordError as exc:
        logger.warning("relay discord notify: not posted (%s)", exc.status)
        return 3
    if board and channel == main:
        entry = {"channel": str(msg["id"]) if as_post else channel, "message_id": str(msg["id"]),
                 "expires": w.now() + seconds(w.get, KEY_NOTIFY_TTL, DEFAULT_NOTIFY_TTL_S)}
        if as_post:
            entry.update(thread=True, title=" ".join(agent.split()), forum=channel)
        _update_board(w.base, lambda b: b["notifications"].append(entry))
    logger.info("relay discord notify: posted%s", " (expires from the board)" if board and channel == main else "")
    return 0


def _reply(d: Discord, rec: Dict[str, Any], text: str) -> None:
    try:
        d.send(rec["channel_id"], text, reply_to=rec["message_id"])
    except DiscordError as exc:
        logger.warning("relay discord [%s#%s]: reply not posted (%s)", rec["id"], rec["key"], exc.status)


def _deleted_at_once(rec: Dict[str, Any], w: World, *, from_discord: bool, known_end: bool) -> bool:
    """Whether this post's removal is due in the SAME poll it ends (N4): an acknowledgement
    message or a card edit on it right before the delete is a wasted call. Only a forum
    post in delete mode whose end is KNOWN (an answer file, a release, an ended record at
    or after the post's time — W2) goes at once; one that closes merely because its record
    is gone past the grace keeps the normal linger, and its acknowledgement with it."""
    return (carded(rec) and rec_mode(rec) == MODE_FORUM and not from_discord
            and known_end and not forum_ended_archive(w.get))


def _end(rec: Dict[str, Any], state: str, w: World, how: str = "", from_discord: bool = False,
         known_end: bool = True) -> None:
    rec.update(state=state, ended=w.now(), how=how)
    if carded(rec):
        # The final state stays readable for the linger, then the sweep deletes the card
        # (board) or ends the post (forum). A forum post that did not end on Discord has
        # nothing left to read on it: in delete mode it goes at once, no linger (B-341) —
        # but only when the end is KNOWN (W2); an orphaned record is not knowledge.
        linger = seconds(w.get, KEY_LINGER, DEFAULT_LINGER_S)
        if _deleted_at_once(rec, w, from_discord=from_discord, known_end=known_end):
            linger = 0.0
        rec["delete_after"] = rec["ended"] + linger
    save_record(rec, w.base)


def _show(d: Discord, rec: Dict[str, Any], w: World) -> None:
    """Board mode: edit the card when its rendered form changed since the last edit, else nothing."""
    embed = card_embed(rec)
    digest = _digest(embed)
    if rec.get("card_hash") == digest:
        return
    try:
        try:
            d.edit_card(rec["channel_id"], rec["message_id"], embed)
        except DiscordError as exc:
            if rec_mode(rec) != MODE_FORUM or exc.status != 400:
                raise
            # An archived post (Discord's own 7-day auto-archive, or by hand) takes no edits:
            # reopen it once — its question still waits or has just ended (forum review #2).
            d.unarchive(rec["channel_id"])
            d.edit_card(rec["channel_id"], rec["message_id"], embed)
    except DiscordError as exc:
        logger.warning("relay discord [%s#%s]: card not edited (%s)", rec["id"], rec["key"], exc.status)
        return
    rec["card_hash"] = digest
    save_record(rec, w.base)


def _ack(d: Discord, rec: Dict[str, Any], w: World, state: str, log_text: Optional[str],
         text: str = "", how: str = "") -> None:
    """One acknowledgement, in the post's own mode: a reply under it (log), or the card's state (board)."""
    if rec_mode(rec) == MODE_LOG:
        if log_text:
            _reply(d, rec, log_text)
        return
    if rec.get("card_state") != state or rec.get("card_detail") != {"text": text, "how": how}:
        rec["card_state"] = state
        rec["card_detail"] = {"text": text, "how": how}
        save_record(rec, w.base)
    _show(d, rec, w)


def _note(d: Discord, rec: Dict[str, Any], w: World, slot: str, note: str, log_text: str) -> None:
    """A notice that is not a state: a reply (log), or a line on the card under `slot` (board)."""
    if rec_mode(rec) == MODE_LOG:
        _reply(d, rec, log_text)
        return
    notes = dict(rec.get("card_note_slots") or {})
    notes[slot] = note
    rec["card_note_slots"] = notes
    rec["card_notes"] = [notes[k] for k in sorted(notes)]
    save_record(rec, w.base)
    _show(d, rec, w)


def _emoji_key(name: str) -> str:
    """One form for a unicode emoji: variation selectors dropped (1️⃣ and 1⃣ are the same key)."""
    return name.replace("\ufe0f", "").replace("\ufe0e", "")


_WANTED = {_emoji_key(e): e for e in (*NUMBERS, DEFER, CLOSE)}


def gather(d: Discord, rec: Dict[str, Any], message: Dict[str, Any]) -> Dict[str, List[str]]:
    """Who added which of the bridge's emoji, keyed by the bridge's own form.

    Matched on the normalised name and nothing looser — a custom emoji (it has an id) never
    counts — and the users are fetched with the name exactly as Discord stored it; two stored
    forms of one key are unioned. Only emoji somebody besides the bot added are fetched.
    """
    wanted = {_emoji_key(e) for e in (*NUMBERS[:len(rec["options"])], DEFER, CLOSE)}
    out: Dict[str, List[str]] = {}
    for r in message.get("reactions") or []:
        emoji = r.get("emoji") or {}
        if emoji.get("id"):
            continue
        raw = _text(emoji.get("name"))
        key = _emoji_key(raw)
        if not raw or key not in wanted:
            continue
        if int(r.get("count") or 0) - (1 if r.get("me") else 0) <= 0:
            continue
        users = d.reactors(rec["channel_id"], rec["message_id"], raw)
        out.setdefault(_WANTED[key], [])
        out[_WANTED[key]] += [u for u in users if u not in out[_WANTED[key]]]
    return out


_RECORD_KEYS = ("id", "key", "channel_id", "message_id", "options", "answer_dir")


def _late_line(rec: Dict[str, Any]) -> str:
    """The typed line that hands a late answer to the session (B-269). Provenance is in the
    line itself: the call it answers has already ended, so the tool result cannot carry it."""
    head = " ".join(str(rec.get("question") or "").split())
    if not head:
        head = " / ".join(str(o) for o in rec.get("options") or []) or "the question"
    late = rec.get("late") or {}
    return ("[fleet] An answer arrived on Discord after the question's call had already ended "
            f"(it was not applied to the call): “{head[:120]}” → {late.get('text') or ''} "
            "[via discord] — act on it as you see fit.")


def _label_for_session(cid: str, w: World) -> Optional[str]:
    """The fleet terminal label of the session a call id belongs to. The cid's second leg is
    the first 8 characters of the session id; a live fleet agent whose session record starts
    with them gives the label. None when the session is not reachable."""
    parts = str(cid).split("-")
    if len(parts) < 3 or not parts[1]:
        return None
    leg = parts[1]
    if w.fleet is not None:
        agents = w.fleet()
    else:
        from .relay_backfill import _fleet_agents
        try:
            agents = _fleet_agents()
        except Exception as exc:
            logger.warning("relay discord: the fleet's terminals could not be listed (%s)",
                           type(exc).__name__)
            agents = []
    records = w.records
    if records is None:
        from .relay_backfill import SESSION_RECORDS
        records = SESSION_RECORDS
    from .relay_backfill import _session_record
    for agent in agents:
        record = _session_record(agent.get("pid"), records) if agent.get("pid") else None
        sid = str((record or {}).get("sessionId") or "")
        if sid.startswith(leg):
            label = str(agent.get("label") or "")
            if label:
                return label
    return None


def _type_line(w: World, label: str, line: str) -> None:
    if w.type_line is not None:
        w.type_line(label, line)
        return
    from .takeover import owner_interrupt
    owner_interrupt(label, line)


def _deliver_late(rec: Dict[str, Any], verdict, w: World, d: Discord, can_reply: bool) -> str:
    """A decided answer on a post whose question no longer waits: held, then typed into the
    session's terminal — never dropped, never fabricated into the ended call (B-269/B-242)."""
    tag = f"{rec['id']}#{rec['key']}"
    if not rec.get("late"):
        rec["late"] = {"text": verdict.text, "how": verdict.how, "at": w.now()}
        save_record(rec, w.base)
        logger.info("relay discord [%s]: an answer was decided after the question stopped "
                    "waiting; held for delivery", tag)
    label = _label_for_session(rec["id"], w)
    if label is not None:
        try:
            _type_line(w, label, _late_line(rec))
        except Exception as exc:
            logger.warning("relay discord [%s]: the late answer could not be typed into its "
                           "terminal (%s); still held", tag, type(exc).__name__)
            label = None
    if label is not None:
        rec["late"]["delivered"] = {"label": label, "at": w.now()}
        if can_reply:
            _ack(d, rec, w, "late-delivered", f"📬 Handed to the session (late — the question's call had "
                                              f"already ended): {verdict.text}", text=verdict.text)
        _end(rec, "answered", w, "late", from_discord=True)
        logger.info("relay discord [%s]: late answer handed to the session", tag)
        return "answered-late"
    if can_reply and not rec.get("late_said"):
        _ack(d, rec, w, "late-held", "📬 Your answer arrived after the question stopped waiting. It is "
                                     "kept, and will be handed to the session as soon as it is reachable.")
        rec["late_said"] = True
        save_record(rec, w.base)
    return "late-held"


def _ended_for(rec: Dict[str, Any], ended: Optional[Dict[str, float]]) -> Optional[float]:
    """When this post's call was recorded as ended, or None when it was not — or when the
    record's time predates the post (the id was reused by a later hand-over, and an ended
    record says nothing about a post created after the call ended: review C1), or when the
    post's own time is missing or unreadable (then the grace decides, as before)."""
    if not ended:
        return None
    when = ended.get(rec["id"])
    if when is None:
        return None
    try:
        posted = float(rec["posted"])
    except (KeyError, TypeError, ValueError):
        return None
    return when if when >= posted else None


def _poll_one(rec: Dict[str, Any], w: World, d: Discord, waiting: Optional[set], allowed: List[str],
              bot_id: str, replies: Dict[str, List[Dict[str, str]]], empty_refs: set,
              released: Optional[Dict[str, Any]] = None, ended: Optional[Dict[str, float]] = None) -> str:
    """One open post → its outcome name. Raises DiscordError for a failed read."""
    tag = f"{rec['id']}#{rec['key']}"
    if answer_path(rec).exists():
        if not _deleted_at_once(rec, w, from_discord=False, known_end=True):
            _ack(d, rec, w, "elsewhere", "✔ Answered elsewhere (the fleet, the terminal or the automatic "
                                         "answer); nothing was taken from here.")
        _end(rec, "answered", w, "elsewhere")
        logger.info("relay discord [%s]: answered elsewhere", tag)
        return "answered-elsewhere"
    gone = waiting is not None and rec["id"] not in waiting
    young = w.now() - (_num(rec.get("posted")) or 0.0) <= GRACE_S
    ended_at = _ended_for(rec, ended)
    if ended_at is not None and w.now() - ended_at < END_SETTLE_S:
        # CRITICAL-1 (2): the end is seconds old — a call handed to another carrier is
        # writing its waiting record back right now. Not knowledge yet: the post is left
        # as it is, and a later poll decides.
        ended_at = None
    in_released = released is not None and rec["id"] in released
    released_at: Optional[float] = None
    if in_released:
        at = released.get(rec["id"]) if isinstance(released, dict) else None
        if at is None and isinstance(released, dict):
            seen = rec.get("released_seen")
            at = float(seen) if isinstance(seen, (int, float)) and not isinstance(seen, bool) else None
        if at is None:
            # A release with no time of its own counts from the poll that first saw it
            # (kept in the post's record, so the NEXT poll can settle).
            rec["released_seen"] = w.now()
            save_record(rec, w.base)
            at = rec["released_seen"]
        if w.now() - float(at) < END_SETTLE_S:
            in_released = False            # the release is seconds old: same settle rule
        else:
            released_at = float(at)
    # A known end (a release or an ended record for THIS post, and SETTLED) may close a
    # young post; a record merely gone past the grace is not knowledge (W2) — it only
    # makes the post stale once young no longer holds.
    stale = gone and (not young or in_released or ended_at is not None)
    if stale and young:
        if in_released:
            logger.info("relay discord [%s]: released to the terminal inside the grace; not live", tag)
        else:
            logger.info("relay discord [%s]: the relay recorded this call as ended; not live", tag)
    if not stale:
        try:
            message = d.message(rec["channel_id"], rec["message_id"])
        except DiscordError as exc:
            if exc.status == 404:
                _end(rec, "closed", w, "post deleted")
                logger.info("relay discord [%s]: the post is gone; closed", tag)
                return "closed"
            raise
        reactions = gather(d, rec, message)
        if rec["message_id"] in empty_refs and not rec.get("empty_said"):
            _note(d, rec, w, "empty", "⚠ A reply arrived with no readable text: the bot's Message Content "
                                      "intent is off. Reactions still work.",
                  "⚠ A reply here arrived with no readable text: the bot's Message Content intent "
                  "is off (Developer Portal → Bot). Reactions still work; or reply with the ping on.")
            rec["empty_said"] = True
            save_record(rec, w.base)
        verdict = decide(rec["options"], bool(rec.get("multi")), reactions,
                         replies.get(rec["message_id"], []), allowed, bot_id)
        if verdict.state != "answer" and carded(rec):
            # The card shows the CURRENT state: a removed ❌ or a fixed reaction goes back to open.
            state = verdict.state if verdict.state in ("defer", "unclear") else "open"
            _ack(d, rec, w, state, None, how=verdict.how if state == "unclear" else "")
            return verdict.state
        if verdict.state != "answer":
            if verdict.state == "unclear" and rec.get("unclear_said") != verdict.how:
                _reply(d, rec, f"⚠ Not taken as an answer: {verdict.how}. Change the reactions or reply with text.")
                rec["unclear_said"] = verdict.how
                save_record(rec, w.base)
            if verdict.state == "defer" and not rec.get("defer_said"):
                _reply(d, rec, "⏸ Left for later (❌). Remove the ❌ to answer it here.")
                rec["defer_said"] = True
                save_record(rec, w.base)
            return verdict.state
        if not write_answer(rec, verdict.text, verdict.how):
            if not _deleted_at_once(rec, w, from_discord=False, known_end=True):
                _ack(d, rec, w, "elsewhere", None)
            _end(rec, "answered", w, "elsewhere")
            return "answered-elsewhere"
        try:
            d.react(rec["channel_id"], rec["message_id"], RECORDED)
        except DiscordError:
            pass
        _ack(d, rec, w, "recorded", f"{RECORDED} Recorded ({verdict.how}): {verdict.text}",
             text=verdict.text, how=verdict.how)
        _end(rec, "answered", w, verdict.how, from_discord=True)
        logger.info("relay discord [%s]: answer written (%s)", tag, verdict.how)
        return "answered"
    # The question no longer waits (answered at the terminal, released, timed out — or its
    # call was rejected by another hook). Decide first: a decided answer is delivered late,
    # never dropped; only a post with no decided answer gets the lock message (B-269/B-242).
    message: Optional[Dict[str, Any]] = None
    try:
        message = d.message(rec["channel_id"], rec["message_id"])
    except DiscordError as exc:
        if exc.status != 404:
            raise
    reactions = gather(d, rec, message) if message else {}
    verdict = decide(rec["options"], bool(rec.get("multi")), reactions,
                     replies.get(rec["message_id"], []), allowed, bot_id)
    if verdict.state == "answer":
        return _deliver_late(rec, verdict, w, d, can_reply=message is not None)
    if message is None:
        _end(rec, "closed", w, "post deleted", known_end=False)
        logger.info("relay discord [%s]: the post is gone; closed", tag)
        return "closed"
    # The end is known only with a SETTLED release or ended record for THIS post (W2);
    # the zero-linger skip of the acknowledgement rides the same condition (N4).
    known_end = in_released or ended_at is not None
    if not _deleted_at_once(rec, w, from_discord=False, known_end=known_end):
        _ack(d, rec, w, "closed", "🔒 Closed — this question no longer waits (it was answered at the "
                                  "terminal, released, or timed out) and no answer was decided here.")
    _end(rec, "closed", w, "no longer waits", known_end=known_end)
    logger.info("relay discord [%s]: closed, no longer waits", tag)
    return "closed"


def poll(w: World) -> Dict[str, int]:
    """One pass over the open posts. Returns counts by outcome (ids only reach the log).

    One bad record or one failed read never stops the others; a refused token (401/403) is
    counted as `auth-failed`, which makes the CLI exit non-zero so the timer shows as failed.
    """
    counts: Dict[str, int] = {}

    def bump(name: str) -> None:
        counts[name] = counts.get(name, 0) + 1

    allowed = allowed_users(w.get)
    if missing(w.get, token=None if w.client is None else "injected"):
        logger.warning("relay discord poll: not configured; nothing read")
        return {"not-configured": 1}
    records = load_records(w.base)
    open_recs = []
    for r in records:
        if r.get("state") != "open":
            continue
        if any(k not in r for k in _RECORD_KEYS):
            logger.warning("relay discord poll: a post record lacks fields (%s); skipped", r.get("id"))
            bump("bad-record")
            continue
        open_recs.append(r)
    prune(w.base, w.now())
    # Board cards that ended but are not deleted yet: a reply that lands in the linger (a
    # "thanks") must leave with the card, so their replies are still collected (review W1).
    lingering = [r for r in records if rec_mode(r) == MODE_BOARD and r.get("state") in ("answered", "closed")
                 and not r.get("deleted") and all(k in r for k in _RECORD_KEYS)]
    if not open_recs and not lingering:
        _board_housekeeping(w, counts)
        return counts
    d = w.discord()
    bot_id = _text(w.get(KEY_BOT_ID))
    waiting = waiting_ids(w.base)
    released = released_ids(w.base)
    ended = ended_ids(w.base, w.now(), only={r["id"] for r in open_recs})
    if waiting is None:
        logger.info("relay discord poll: the relay's waiting records are unreadable in %s; nothing is "
                    "closed this run", w.base or qr.state_dir())
    by_channel: Dict[str, List[Dict[str, Any]]] = {}
    for rec in open_recs:
        by_channel.setdefault(rec["channel_id"], []).append(rec)
    replies: Dict[str, List[Dict[str, str]]] = {}
    empty_refs: set = set()
    # An allowed user's message that is not a reply to any post: counted by shape only
    # (author, length — never its text), warned about once, and acknowledged on the newest
    # open post of its channel as not taken (B-269: an ignored answer shape is never silent).
    loose: Dict[str, List[tuple]] = {}
    scan: Dict[str, List[Dict[str, Any]]] = {}
    for rec in [*open_recs, *lingering]:
        scan.setdefault(rec["channel_id"], []).append(rec)
    for channel, recs in scan.items():
        # A forum post is its own thread: every message in it answers its card, reply or not
        # (forum-board D3); the starter is the card itself.
        thread = channel if any(rec_mode(r) == MODE_FORUM for r in recs) else ""
        try:
            after = str(min(int(r["message_id"]) for r in recs) - 1)
            for m in d.messages_after(channel, after):
                if thread and _text(m.get("id")) == thread:
                    continue
                ref = thread or _text((m.get("message_reference") or {}).get("message_id"))
                author = _text((m.get("author") or {}).get("id"))
                if not ref:
                    text = _text(m.get("content"))
                    if author in allowed and text and author != bot_id:
                        loose.setdefault(channel, []).append((author, len(text)))
                    continue
                if author in allowed and not _text(m.get("content")) and not m.get("attachments"):
                    empty_refs.add(ref)
                replies.setdefault(ref, []).append({"author": author, "text": _text(m.get("content")),
                                                    "id": _text(m.get("id"))})
        except DiscordError as exc:
            logger.warning("relay discord poll: replies in a channel unreadable this run (%s)", exc.status)
            if exc.status in (401, 403):
                bump("auth-failed")
        except ValueError:
            logger.warning("relay discord poll: a post record holds a bad message id")
    if empty_refs:
        logger.warning("relay discord poll: an allowed reply arrived with no text — is the bot's "
                       "Message Content intent on?")
    for rec in lingering:
        _keep_reply_ids(rec, replies, allowed, w)
    for rec in open_recs:
        if rec_mode(rec) == MODE_BOARD:
            _keep_reply_ids(rec, replies, allowed, w)
        try:
            bump(_poll_one(rec, w, d, waiting, allowed, bot_id, replies, empty_refs, released, ended))
        except DiscordError as exc:
            bump("auth-failed" if exc.status in (401, 403) else "unreadable")
        except Exception as exc:  # one record must never stop the rest
            logger.warning("relay discord [%s#%s]: skipped this run (%s)", rec.get("id"), rec.get("key"),
                           type(exc).__name__)
            bump("error")
    for channel, shapes in loose.items():
        recs = [r for r in by_channel.get(channel, []) if r.get("state") == "open"]
        if not recs:
            for author, length in shapes:
                logger.warning("relay discord poll: a channel message from an allowed user (%s, "
                               "length %d) is not a reply to any open post; not taken", author, length)
            continue
        newest = max(recs, key=lambda r: int(r["message_id"]))
        seen = int(newest.get("loose_said") or 0)
        for author, length in shapes[seen:]:
            logger.warning("relay discord poll: a channel message from an allowed user (%s, "
                           "length %d) is not a reply to a post; not taken", author, length)
        if len(shapes) > seen:
            _note(d, newest, w, "loose", f"⚠ {len(shapes)} message(s) in this channel were not taken as "
                                         "an answer — reply to the card itself.",
                  "⚠ A message in this channel was not taken as an answer — it was "
                  "not a reply to the post. Reply to the post itself to answer it.")
            newest["loose_said"] = len(shapes)
            save_record(newest, w.base)
    _board_housekeeping(w, counts)
    return counts


def _keep_reply_ids(rec: Dict[str, Any], replies: Dict[str, List[Dict[str, str]]], allowed: List[str],
                    w: World) -> None:
    """The allowed users' replies to a card leave the board with it (the sweep deletes them)."""
    seen = [r["id"] for r in replies.get(rec["message_id"], []) if r.get("id") and r["author"] in allowed]
    new = [i for i in seen if i not in (rec.get("reply_ids") or [])]
    if new:
        rec["reply_ids"] = [*(rec.get("reply_ids") or []), *new]
        save_record(rec, w.base)


def _update_board(base: Optional[Path], change: Callable[[Dict[str, Any]], None]) -> None:
    """Read, change and save the board under its lock — and nothing else under it: the HTTP
    calls happen before, so a slow Discord never holds `post` or `notify` up (forum review #4)."""
    with _BoardLock(base):
        board = load_board(base)
        change(board)
        save_board(board, base)


#: The board-state flags a housekeeping run may set; merged into a fresh read, never overwritten.
_FLAG_KEYS = ("replies_refused", "lock_refused", "delete_refused")


def _board_housekeeping(w: World, counts: Dict[str, int]) -> None:
    """After the answers: delete or archive what has ended, expire notifications, refresh headers.

    Each step is its own failure domain — a refused delete never stops the header, and nothing
    here makes the poll exit non-zero (a refused token on the bot's reads already does that).
    """
    def bump(name: str, n: int = 1) -> None:
        if n:
            counts[name] = counts.get(name, 0) + n

    now = w.now()
    records = load_records(w.base)
    board = load_board(w.base)
    # NOTE-3: what each refusal flag held when this run loaded the board. A flag whose
    # value this run did not TOUCH is the on-disk state's to keep or clear — a poll must
    # not resurrect a flag another poll cleared after this one loaded the board.
    loaded_flags = {(section, key): {f: st.get(f) for f in _FLAG_KEYS}
                    for section in ("channels", "forums") for key, st in board[section].items()}
    # NOTE-4: a non-numeric `delete_after` / `expires` is treated as missing, and one bad
    # record must not stop the others.
    due = [r for r in records if carded(r) and r.get("state") in ("answered", "closed")
           and not r.get("deleted") and (_num(r.get("delete_after")) or 0.0) <= now and r.get("message_id")]
    expired = [n for n in board["notifications"] if (_num(n.get("expires")) or 0.0) <= now]
    if not due and not expired and not _headers_due(w, records, board):
        return
    try:
        d = w.discord()
    except Exception as exc:  # no client, no housekeeping this run
        logger.warning("relay discord: board housekeeping skipped (%s)", type(exc).__name__)
        return
    spaced = 0                       # thread deletes sent this poll, for the W3 gap
    drops: List[tuple] = []          # refusal flags this run CLEARED: (section, key, flag, was)
    started = w.now()                # NOTE-4: the deletes of one poll are budgeted
    for rec in due:
        if w.now() - started > DELETE_BUDGET_S:
            logger.info("relay discord: this poll's delete budget is spent; the rest wait for the next poll")
            break
        tag = f"{rec['id']}#{rec['key']}"
        if rec_mode(rec) == MODE_FORUM:
            # An unspaced burst of thread deletes is a plausible 429 trigger (W3): the
            # same gap the reactions use, through the client's injected sleep.
            if spaced:
                d.sleep(REACTION_GAP_S)
            spaced += 1
            if forum_ended_archive(w.get):
                _archive_post(d, rec, board, w, tag, bump)
            else:
                cleared = _delete_post(d, rec, board, w, tag, bump)
                if cleared:
                    drops.append(("forums", cleared[0], "delete_refused", cleared[1]))
            continue
        try:
            d.delete(rec["channel_id"], rec["message_id"])
        except DiscordError as exc:
            logger.warning("relay discord [%s]: card not deleted this run (%s)", tag, exc.status)
            bump("delete-failed")
            continue
        chan = board["channels"].setdefault(rec["channel_id"], {})
        pending = []
        for rid in rec.get("reply_ids") or []:
            try:
                d.delete(rec["channel_id"], rid)
            except DiscordError as exc:
                if exc.status == 403:
                    if not chan.get("replies_refused"):
                        logger.warning("relay discord: the bot may not delete replies in channel %s "
                                       "(Manage Messages); replies are left in place", rec["channel_id"])
                    chan["replies_refused"] = True
                    continue
                # 429 past its retries, 5xx, the network: tried again next poll (review W2).
                logger.warning("relay discord [%s]: a reply not deleted this run (%s)", tag, exc.status)
                pending.append(rid)
        rec["reply_ids"] = pending
        if pending:
            save_record(rec, w.base)
            bump("delete-failed")
            continue
        rec["deleted"] = now
        save_record(rec, w.base)
        logger.info("relay discord [%s]: card deleted from the board", tag)
        bump("deleted")
    done = set()
    for n in expired:
        if w.now() - started > DELETE_BUDGET_S:
            logger.info("relay discord: this poll's delete budget is spent; the rest wait for the next poll")
            break
        try:
            if n.get("thread"):
                if spaced:
                    d.sleep(REACTION_GAP_S)
                spaced += 1
                popped = _end_notification_thread(d, n, board, w)
                if popped is not None:
                    drops.append(("forums", _text(n.get("forum")) or _text(w.get(KEY_CHANNEL)),
                                  "delete_refused", popped))
            else:
                d.delete(_text(n.get("channel")), _text(n.get("message_id")))
            bump("notification-expired")
            done.add(_text(n.get("message_id")))
        except DiscordError as exc:
            logger.warning("relay discord: an expired notification not removed (%s)", exc.status)

    def merge(fresh: Dict[str, Any]) -> None:
        for section in ("channels", "forums"):
            for key, st in board[section].items():
                before = loaded_flags.get((section, key), {})
                for flag in _FLAG_KEYS:
                    value = st.get(flag)
                    if not value or before.get(flag) == value:
                        continue      # untouched (NOTE-3): the on-disk state wins
                    # The VALUE is kept, not flattened to True: `delete_refused` holds the
                    # time of the refusal (N3), which `status` reports and the retry window
                    # reads — and of two refusals, the one with the LATER time survives.
                    fst = fresh[section].setdefault(key, {})
                    if _flag_later(value, fst.get(flag)):
                        fst[flag] = value
        for section, key, flag, was in drops:
            fst = fresh[section].get(key)
            if fst is None:
                continue
            # A clear made by THIS poll wins over a loaded older refusal — unless a newer
            # refusal landed on disk after this poll's clear (NOTE-3).
            was_at, now_at = _num(was), _num(fst.get(flag))
            if was_at is not None and now_at is not None and now_at > was_at:
                continue
            fst.pop(flag, None)
        fresh["notifications"] = [n for n in fresh["notifications"] if _text(n.get("message_id")) not in done]

    _update_board(w.base, merge)
    _refresh_headers(w, d)


def _flag_later(new: Any, current: Any) -> bool:
    """NOTE-3: whether a refusal flag this poll TOUCHED overwrites the on-disk value —
    of two refusals, the one with the later time wins; a value with no time (a bool)
    stands for a refusal whose time is unknown and does not lose to a number it cannot
    be compared with."""
    a, b = _num(new), _num(current)
    if a is not None and b is not None:
        return a >= b
    return True


#: How long a transiently failing delete (the network, 429, 5xx) is retried without
#: counting, after the post ended (review W3).
DELETE_RETRY_S = 24 * 3600.0
#: CRITICAL-1 (2): an end (an ended record, a release) counts for the zero-linger delete
#: only once it is at least this old — a call handed to another carrier has its waiting
#: record back first, and a poll inside the window leaves the post as it is.
END_SETTLE_S = 20.0
#: NOTE-4: the deletes of one poll stop after this many seconds on the injected clock;
#: the rest wait for the next poll.
DELETE_BUDGET_S = 20.0
#: How long a forum stays delete-refused after a 403 before ONE delete is tried again
#: (review N3: a granted permission must not wait for a hand-edited board file).
REFUSE_RETRY_S = 6 * 3600.0


def _delete_guard(thread_id: Any, forum_id: Any, message_id: Any, w: World, *, is_post: bool) -> bool:
    """Review W4: whether this id may be sent to `DELETE /channels/{id}`. It must be
    non-empty, differ from the record's forum (deleting THAT would remove the whole
    forum), differ from every configured channel the bridge knows (the forum/board
    channel and the notify channel), and — for a post record — equal the record's own
    `message_id` (a forum post's thread id IS its starter message id)."""
    tid = _text(thread_id)
    if not tid or tid == _text(forum_id):
        return False
    if is_post and tid != _text(message_id):
        return False
    return all(tid != _text(w.get(key)) for key in (KEY_CHANNEL, KEY_NOTIFY_CHANNEL))


def _delete_refused(st: Dict[str, Any], now: float) -> bool:
    """Whether forum deletes stay refused at `now` (N3): a refusal holds for six hours,
    then one delete is tried again; a new 403 renews the time, a success clears the flag."""
    at = st.get("delete_refused")
    if not at:
        return False
    if isinstance(at, bool):
        return True                 # a flag from before the time was kept
    try:
        return now - float(at) < REFUSE_RETRY_S
    except (TypeError, ValueError):
        return True


def _refuse_delete(forum_id: str, st: Dict[str, Any], now: float) -> None:
    """Discord refused the delete (403, Manage Threads): said once per forum, recorded for
    `status` WITH THE TIME (N3), and held for six hours — ended posts are archived and
    locked meanwhile (relay-discord-forum-delete)."""
    if not st.get("delete_refused"):
        logger.warning("relay discord: the bot may not delete posts in forum %s (Manage Threads); "
                       "ended posts are archived and locked instead", forum_id)
    st["delete_refused"] = now


def _waits_again(rec: Dict[str, Any], w: World) -> bool:
    """CRITICAL-1 (3): a FRESH read of the waiting records — never the snapshot the poll
    began with. True when the post's call id waits on disk again (or the records cannot be
    read, which is not proof that nothing waits): a call handed to another carrier must
    not lose the post its question still uses."""
    ids = waiting_ids(w.base)
    return ids is None or rec["id"] in ids


def _kept_for_a_waiting_call(d: Discord, rec: Dict[str, Any], w: World, tag: str) -> bool:
    """The check every end-of-life act on a forum post passes first — delete AND archive: a
    post whose call waits again on disk is neither deleted nor locked, because it is the only
    place its question can be answered from a phone. True when the post was kept.

    A `closed` post goes back to open: polled and answerable again, with the outcome an
    earlier failed delete wrote on its card taken back. An `answered` post is left as it is
    for the next poll — its answer was taken already, and polling it again would decide the
    same reactions a second time."""
    if not _waits_again(rec, w):
        return False
    if rec.get("state") != "closed":
        logger.info("relay discord [%s]: the call's record is still there; the post is left "
                    "for the next poll", tag)
        return True
    rec["state"] = "open"
    rec.pop("delete_after", None)
    rec.pop("outcome_ack", None)
    save_record(rec, w.base)
    logger.info("relay discord [%s]: the call waits again; the post is open again", tag)
    if rec.get("card_state") not in (None, "open"):
        try:
            _ack(d, rec, w, "open", None)
        except DiscordError as exc:
            logger.warning("relay discord [%s]: the reopened post's card was not redrawn (%s)",
                           tag, exc.status)
    return True


def _outcome_ack(d: Discord, rec: Dict[str, Any], w: World) -> None:
    """WARNING-3: a post whose delete did not succeed must not keep looking open — the
    acknowledgement the linger path would have shown is applied ONCE (remembered in the
    record) so the card does not invite an answer, and the delete keeps retrying. A card
    that already carries its outcome (it was answered here, or acked in an earlier poll)
    keeps what it has."""
    if rec.get("outcome_ack") or rec.get("card_state") not in (None, "open"):
        return
    if rec.get("state") == "answered":
        _ack(d, rec, w, "elsewhere", "✔ Answered elsewhere (the fleet, the terminal or the automatic "
                                     "answer); nothing was taken from here.")
    else:
        _ack(d, rec, w, "closed", "🔒 Closed — this question no longer waits (it was answered at the "
                                  "terminal, released, or timed out) and no answer was decided here.")
    rec["outcome_ack"] = True
    save_record(rec, w.base)


def _delete_post(d: Discord, rec: Dict[str, Any], board: Dict[str, Any], w: World, tag: str,
                 bump: Callable[..., None]) -> Optional[Tuple[str, Any]]:
    """Forum: delete the ended post's thread (B-341: an archived post keeps asking for
    attention in the forum list). A 403 falls back to `_archive_post` and refuses further
    deletes in that forum for six hours. The network, 429 and 5xx are retried on later
    polls WITHOUT counting, for at most a day after the post ended; other failures count
    toward `ARCHIVE_TRIES`, after which the bridge falls back to the archive path so the
    post never stays open in the forum list (W3). A post the W4 guard refuses is archived
    instead of left (WARNING-3), and no post whose call waits again is deleted at all
    (CRITICAL-1). Returns (forum id, refusal value) whose flag a successful delete
    cleared, for the board merge — else None."""
    fid = _text(rec.get("forum_id"))
    st = board["forums"].setdefault(fid, {})
    if _kept_for_a_waiting_call(d, rec, w, tag):
        return None
    if not _delete_refused(st, w.now()):
        if not _delete_guard(rec.get("channel_id"), rec.get("forum_id"), rec.get("message_id"),
                             w, is_post=True):
            # W4: the recorded target is not certainly this post's own thread — refuse,
            # say nothing beyond the record id, and archive it so it never looks open
            # for ever (WARNING-3); `status` counts it as refused by the guard.
            logger.warning("relay discord [%s]: delete refused — the recorded target is not this "
                           "post's own thread; archived and left for a person", tag)
            bump("delete-refused")
            _archive_post(d, rec, board, w, tag, bump)
            rec["archive_result"] = "refused-guard"
            save_record(rec, w.base)
            return None
        if _waits_again(rec, w):
            # CRITICAL-1 (3): read again right before the call — the guard above may have
            # taken a moment, and a pull-in under the same id can land in it.
            _kept_for_a_waiting_call(d, rec, w, tag)
            return None
        try:
            result = d.delete_thread(rec["channel_id"])
            # A retry after the six-hour window succeeded: the refusal flag is cleared.
            popped = st.pop("delete_refused", None)
            rec["deleted"] = w.now()
            rec["archive_result"] = result
            save_record(rec, w.base)
            logger.info("relay discord [%s]: post deleted (%s)", tag, result)
            bump("deleted")
            return (fid, popped) if popped is not None else None
        except DiscordError as exc:
            if exc.status == 403:
                _refuse_delete(fid, st, w.now())
            elif exc.status == 0 or exc.status == 429 or exc.status >= 500:
                # Transient (W3): retried on later polls without counting, for at most a
                # day after the post ended; past that, the archive path takes it over.
                if w.now() - (_num(rec.get("ended")) or 0.0) <= DELETE_RETRY_S:
                    _outcome_ack(d, rec, w)
                    logger.warning("relay discord [%s]: post not deleted this run (%s); retried later",
                                   tag, exc.status)
                    bump("delete-failed")
                    return None
                logger.warning("relay discord [%s]: post not deleted for over a day (%s); archiving "
                               "instead", tag, exc.status)
            else:
                rec["delete_tries"] = int(rec.get("delete_tries") or 0) + 1
                if rec["delete_tries"] < ARCHIVE_TRIES:
                    _outcome_ack(d, rec, w)
                    save_record(rec, w.base)
                    logger.warning("relay discord [%s]: post not deleted this run (%s)", tag, exc.status)
                    bump("delete-failed")
                    return None
                logger.warning("relay discord [%s]: post not deleted after %d tries (%s); archiving "
                               "instead", tag, rec["delete_tries"], exc.status)
    _archive_post(d, rec, board, w, tag, bump)
    return None


def _end_notification_thread(d: Discord, n: Dict[str, Any], board: Dict[str, Any], w: World) -> Any:
    """An expired forum notification post: deleted after its TTL, or archived when deleting
    is kept by configuration or was refused in its forum (relay-discord-forum-delete).
    Returns the refusal-flag value a successful delete cleared (None when there was none
    to clear); None as well when the post was archived — by refusal or by the W4 guard,
    which leaves a post it may not delete archived rather than looking live (WARNING-3)."""
    thread, title = _text(n.get("channel")), f"🔔 {_text(n.get('title'))}"
    if not forum_ended_archive(w.get):
        fid = _text(n.get("forum")) or _text(w.get(KEY_CHANNEL))
        st = board["forums"].setdefault(fid, {})
        if not _delete_refused(st, w.now()):
            if not _delete_guard(thread, fid, None, w, is_post=False):
                # W4: refuse, say nothing beyond the id, and archive the post (WARNING-3:
                # the notification path does the same). The board entry itself is only
                # expiry bookkeeping and still leaves.
                logger.warning("relay discord: notification %s delete refused — the target is not "
                               "its own post; archived", _text(n.get("message_id")))
                d.close_post(thread, title)
                return None
            try:
                d.delete_thread(thread)
                return st.pop("delete_refused", None)
            except DiscordError as exc:
                if exc.status != 403:
                    raise
                _refuse_delete(fid, st, w.now())
    d.close_post(thread, title)
    return None


def _archive_post(d: Discord, rec: Dict[str, Any], board: Dict[str, Any], w: World, tag: str,
                  bump: Callable[..., None]) -> None:
    """Forum: rename the ended post with its outcome, archive and lock it (forum-board D4).

    Never a post whose call waits again: a locked post cannot be answered, which for the
    person is the same loss as a deleted one. Every caller comes through this check."""
    if _kept_for_a_waiting_call(d, rec, w, tag):
        return
    mark = "✅" if rec.get("state") == "answered" else "🔒"
    name = f"{mark} {rec.get('title') or post_title(rec.get('question'))}"
    if len(name) > THREAD_NAME_LIMIT:
        name = name[:THREAD_NAME_LIMIT - 1] + "…"
    st = board["forums"].setdefault(_text(rec.get("forum_id")), {})
    try:
        result = d.close_post(rec["channel_id"], name, lock=not st.get("lock_refused"))
    except DiscordError as exc:
        rec["archive_tries"] = int(rec.get("archive_tries") or 0) + 1
        if rec["archive_tries"] < ARCHIVE_TRIES:
            save_record(rec, w.base)
            logger.warning("relay discord [%s]: post not archived this run (%s)", tag, exc.status)
            bump("archive-failed")
            return
        logger.warning("relay discord [%s]: post not archived after %d tries (%s); given up", tag,
                       rec["archive_tries"], exc.status)
        result = "given-up"
    if result == "archived" and not st.get("lock_refused"):
        logger.warning("relay discord: the bot may not lock posts in forum %s (Manage Threads); "
                       "posts are archived unlocked", rec.get("forum_id"))
        st["lock_refused"] = True
    rec["deleted"] = rec["archived"] = w.now()
    rec["archive_result"] = result
    save_record(rec, w.base)
    logger.info("relay discord [%s]: post archived (%s)", tag, result)
    bump("archived" if result in ("locked", "archived") else f"archive-{result}")


def _board_channels(records: List[Dict[str, Any]], board: Dict[str, Any]) -> List[str]:
    chans = set(board["channels"])
    chans |= {r["channel_id"] for r in records if rec_mode(r) == MODE_BOARD and r.get("state") == "open"}
    return sorted(c for c in chans if c)


def _open_cards(records: List[Dict[str, Any]], channel: str) -> List[Dict[str, Any]]:
    return [r for r in records if rec_mode(r) == MODE_BOARD and r.get("state") == "open"
            and r.get("channel_id") == channel and r.get("message_id")]


def _headers_due(w: World, records: List[Dict[str, Any]], board: Dict[str, Any]) -> bool:
    """True when some board channel's header would read differently from its last post."""
    for ch in _board_channels(records, board):
        st = board["channels"].get(ch, {})
        guild = _text(w.get(KEY_GUILD)) or _text(st.get("guild_id"))
        if not st.get("header_id") or st.get("header_hash") != _digest(header_text(_open_cards(records, ch), guild, ch)):
            return True
        if not st.get("pinned") and not st.get("pin_refused"):
            return True
    return False


def _refresh_headers(w: World, d: Discord, locked: bool = False) -> None:
    """Post, edit or re-post each board channel's header; pin it once when allowed."""
    if not locked:
        with _BoardLock(w.base):
            _refresh_headers(w, d, locked=True)
        return
    records = load_records(w.base)
    board = load_board(w.base)
    for ch in _board_channels(records, board):
        st = board["channels"].setdefault(ch, {})
        guild = _text(w.get(KEY_GUILD)) or _text(st.get("guild_id"))
        if not guild:
            try:
                guild = _text((d.channel(ch) or {}).get("guild_id"))
            except DiscordError as exc:
                logger.warning("relay discord: channel %s unreadable for the header's links (%s)", ch, exc.status)
            if guild:
                st["guild_id"] = guild
        text = header_text(_open_cards(records, ch), guild, ch)
        digest = _digest(text)
        try:
            if st.get("header_id") and st.get("header_hash") != digest:
                try:
                    d.edit_text(ch, st["header_id"], text)
                except DiscordError as exc:
                    if exc.status != 404:
                        raise
                    logger.info("relay discord: the header of channel %s is gone; posting it again", ch)
                    st["header_id"], st["pinned"] = None, False
            if not st.get("header_id"):
                st["header_id"] = str(d.send(ch, text)["id"])
                st["pinned"] = False
            st["header_hash"] = digest
        except DiscordError as exc:
            logger.warning("relay discord: the header of channel %s not updated (%s)", ch, exc.status)
            continue
        if not st.get("pinned") and not st.get("pin_refused"):
            try:
                d.pin(ch, st["header_id"])
                st["pinned"], st["pin_tries"] = True, 0
            except DiscordError as exc:
                st["pin_tries"] = int(st.get("pin_tries") or 0) + 1
                if exc.status == 403 or st["pin_tries"] >= PIN_TRIES:
                    # Refused, or failing every time (the channel's pin limit): stop asking each
                    # poll; status names it (review: a failure that never settles).
                    logger.warning("relay discord: the header in channel %s is not pinned (%s); not tried again",
                                   ch, exc.status)
                    st["pin_refused"] = True
                else:
                    logger.warning("relay discord: the header not pinned this run (%s)", exc.status)
    save_board(board, w.base)


# --------------------------------------------------------------------------- #
# setup, status, test
# --------------------------------------------------------------------------- #

def bridge_command(sub: str) -> str:
    here = Path(__file__).resolve().parents[3] / "bin" / "set-relay-discord"
    exe = shutil.which("set-relay-discord") or str(here)
    return f"{exe} {sub}"


def auto_answer_command() -> Optional[str]:
    """The auto-answer outbound, so the decider can sit in front of the bridge (the owner's shape)."""
    found = shutil.which("set-auto-answer")
    here = Path(__file__).resolve().parents[3] / "bin" / "set-auto-answer"
    return found or (str(here) if here.exists() else None)


def wiring_key(get: Getter = local_config.get) -> str:
    """D7: behind the auto-answer outbound when that is the relay's command, else the relay's own."""
    cmd = _text(get(qr.KEY_COMMAND))
    first = cmd.split()[0] if cmd else ""
    return KEY_AA_FORWARD if Path(first).name == "set-auto-answer" else qr.KEY_COMMAND


#: Carried into the unit when set at setup time, so the timer reads the same state and config
#: the relay hook does (a timer started by systemd has none of the shell's environment).
CARRIED_ENV = ("SET_QUESTION_RELAY_DIR", "SET_CONFIG_DIR")


def unit_texts(command: str, env: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    env = {k: v for k, v in (env if env is not None else os.environ).items() if k in CARRIED_ENV and v}
    lines = "".join(f'Environment="{k}={v}"\n' for k, v in sorted(env.items()))
    service = ("[Unit]\nDescription=Take question-relay answers from Discord\n\n"
               "[Service]\nType=oneshot\n"
               f"{lines}ExecStart={command}\n")
    timer = ("[Unit]\nDescription=Read question-relay answers from Discord every minute\n\n"
             "[Timer]\nOnActiveSec=30\nOnBootSec=60\nOnUnitActiveSec=60\nAccuracySec=5\n\n"
             "[Install]\nWantedBy=timers.target\n")
    return {f"{UNIT_NAME}.service": service, f"{UNIT_NAME}.timer": timer}


def unit_dir() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "systemd" / "user"


def install_timer(systemctl: Callable[..., Any] = subprocess.run, folder: Optional[Path] = None) -> Path:
    folder = folder or unit_dir()
    folder.mkdir(parents=True, exist_ok=True)
    for name, text in unit_texts(bridge_command("poll")).items():
        (folder / name).write_text(text, encoding="utf-8")
    systemctl(["systemctl", "--user", "daemon-reload"], check=True)
    systemctl(["systemctl", "--user", "enable", "--now", f"{UNIT_NAME}.timer"], check=True)
    logger.info("relay discord: timer installed in %s", folder)
    return folder


def remove_timer(systemctl: Callable[..., Any] = subprocess.run, folder: Optional[Path] = None) -> None:
    folder = folder or unit_dir()
    systemctl(["systemctl", "--user", "disable", "--now", f"{UNIT_NAME}.timer"], check=False)
    for name in unit_texts("x"):
        try:
            (folder / name).unlink()
        except FileNotFoundError:
            pass
    systemctl(["systemctl", "--user", "daemon-reload"], check=False)


def setup(args: argparse.Namespace, w: World, *, set_value: Callable[[str, Any], Any] = local_config.set_value,
          systemctl: Callable[..., Any] = subprocess.run, out: Callable[[str], None] = print,
          token_file: Optional[Path] = None, units: Optional[Path] = None) -> int:
    token_file = token_file or token_path()
    try:
        previous = json.loads(_text(w.get(KEY_PREVIOUS)) or "{}")
    except ValueError:
        previous = {}
    previous = previous if isinstance(previous, dict) else {}
    if args.remove:
        # Every relay key setup ever changed goes back to what it was before the FIRST setup;
        # a key that was empty is unset again, so nothing keeps posting with no timer to read.
        for key, value in previous.items():
            set_value(key, value)
            out(f"restored {key}" if value is not None else f"unset {key}")
        set_value(KEY_PREVIOUS, None)
        remove_timer(systemctl, units)
        out(f"timer {UNIT_NAME}.timer removed; the token file and the channel settings were kept")
        return 0

    def change(key: str, value: Any) -> None:
        """Set a relay key, remembering its value from before the first setup (merged, never lost)."""
        if key not in previous:
            previous[key] = w.get(key)
            set_value(KEY_PREVIOUS, json.dumps(previous, ensure_ascii=False))
        set_value(key, value)

    if args.token_stdin:
        token = sys.stdin.readline().strip()
        if token.lower().startswith("bot "):
            token = token[4:].strip()
        if not token:
            out("✗ no token on stdin")
            return 1
        token_file.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(token_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(token + "\n")
        os.chmod(token_file, 0o600)
        out(f"✓ token stored in {token_file} (mode 600)")
    if args.channel:
        set_value(KEY_CHANNEL, args.channel)
        out(f"✓ {KEY_CHANNEL} set")
    if args.allow:
        ids = [i for i in re.split(r"[\s,]+", " ".join(args.allow)) if i.isdigit()]
        set_value(KEY_ALLOWED, json.dumps(ids))
        out(f"✓ {KEY_ALLOWED}: {len(ids)} user(s)")
    gaps = missing(w.get, token=read_token(token_file))
    if gaps:
        out("✗ still missing: " + ", ".join(gaps))
        return 1
    d = w.client or Discord(read_token(token_file) or "")
    try:
        me = d.me()
        set_value(KEY_BOT_ID, str(me.get("id")))
        out(f"✓ token works — bot {me.get('username')} ({me.get('id')})")
        ch = d.channel(_text(w.get(KEY_CHANNEL))) or {}
        out("✓ the bot can see the channel")
        if _text(ch.get("guild_id")):
            # The board header's jump links name the server (relay-discord-card-board).
            set_value(KEY_GUILD, _text(ch.get("guild_id")))
        # The channel type decides between board and forum: a board pointed at a forum would
        # fail every post, since nothing can be sent directly in a forum (forum-board D7).
        is_forum = ch.get("type") == CHANNEL_TYPE_FORUM
        if is_forum and mode(w.get) != MODE_FORUM:
            set_value(KEY_MODE, MODE_FORUM)
            out(f"✓ the channel is a forum: {KEY_MODE} = {MODE_FORUM} (one post per question)")
        elif is_forum:
            out(f"· the channel is a forum: {KEY_MODE} stays {MODE_FORUM}")
        elif mode(w.get) == MODE_FORUM:
            set_value(KEY_MODE, MODE_BOARD)
            out(f"✓ the channel is a text channel, not a forum: {KEY_MODE} = {MODE_BOARD}")
    except DiscordError as exc:
        out(f"✗ Discord refused: {exc} — check the token, and that the bot is in the channel's server")
        return 1
    if not _text(w.get(qr.KEY_COMMAND)):
        # Nothing configured yet: the decider goes in front, the bridge behind it — the same
        # shape as a machine that already runs both. With automatic answers off (the default)
        # the decider forwards every envelope unchanged, so this costs nothing until wanted.
        front = auto_answer_command()
        if front:
            change(qr.KEY_COMMAND, front)
            change(qr.KEY_TARGET, "command")
            out(f"✓ {qr.KEY_COMMAND} → {front} (the automatic-answer switch sits in front; off by default)")
    key = wiring_key(w.get)
    current = _text(w.get(key))
    want = bridge_command("post")
    if current and current != want and not args.replace:
        out(f"✗ {key} already points to another command:\n    {current}\n"
            "  Nothing was rewired. Run setup again with --replace to use this bridge instead.")
        return 2
    change(key, want)
    out(f"✓ {key} → {want}")
    if key == qr.KEY_COMMAND:
        change(qr.KEY_TARGET, "command")
    notify_cmd = _text(w.get(qr.KEY_NOTIFY_COMMAND))
    want_notify = bridge_command("notify")
    if not notify_cmd or (args.replace and notify_cmd != want_notify):
        change(qr.KEY_NOTIFY_COMMAND, want_notify)
        out(f"✓ {qr.KEY_NOTIFY_COMMAND} → {want_notify}")
    elif notify_cmd != want_notify:
        out(f"· {qr.KEY_NOTIFY_COMMAND} kept (another command; --replace to change it)")
    if not _text(w.get(qr.KEY_AUDIENCE)):
        change(qr.KEY_AUDIENCE, "DEV")
        out(f"✓ {qr.KEY_AUDIENCE} = DEV (the relay needs one)")
    try:
        folder = install_timer(systemctl, units)
        out(f"✓ timer {UNIT_NAME}.timer installed in {folder}, every minute")
        try:
            res = systemctl(["loginctl", "show-user", os.environ.get("USER", ""), "-p", "Linger"],
                            capture_output=True, text=True, check=False)
            if res is not None and "Linger=no" in (getattr(res, "stdout", "") or ""):
                out("· A user timer stops when you log out. To keep answers flowing while logged "
                    "out: loginctl enable-linger $USER")
        except OSError:
            pass
    except (OSError, subprocess.CalledProcessError) as exc:
        logger.warning("relay discord: the timer could not be installed (%s)", type(exc).__name__)
        out(f"⚠ no user systemd here ({type(exc).__name__}): answers are read only when "
            f"`{bridge_command('poll')}` runs. Add it to cron, every minute:\n"
            f"    * * * * * {bridge_command('poll')}")
    state = qr.readiness(w.get)
    out(f"· question relay: {'ON' if state['enabled'] else 'off'}"
        + ("" if state["ready"] else f", missing {', '.join(state['missing'])}")
        + " — switch it on in the fleet header or with `set-config set question_relay.enabled true`.")
    out("· The bot needs the Message Content intent (Developer Portal → Bot) to read replies; "
        "`set-relay-discord test` checks it.")
    return 0


def status(w: World, out: Callable[[str], None] = print, systemctl: Callable[..., Any] = subprocess.run) -> int:
    gaps = missing(w.get)
    out(f"token file: {token_path()} ({'present' if read_token() else 'missing'})")
    out(f"channel: {_text(w.get(KEY_CHANNEL)) or '—'} · allowed users: {len(allowed_users(w.get))}")
    out(f"relay command ({wiring_key(w.get)}): {_text(w.get(wiring_key(w.get))) or '—'}")
    out(f"notify command: {_text(w.get(qr.KEY_NOTIFY_COMMAND)) or '—'}")
    relay = qr.readiness(w.get)
    out(f"question relay: {'ON' if relay['enabled'] else 'off'}, "
        + ("ready" if relay["ready"] else f"missing {', '.join(relay['missing'])}"))
    try:
        res = systemctl(["systemctl", "--user", "is-active", f"{UNIT_NAME}.timer"],
                        capture_output=True, text=True, check=False)
        out(f"timer: {(res.stdout or '').strip() or 'unknown'}")
    except OSError:
        out("timer: unknown")
    recs = load_records(w.base)
    out("posts: " + ", ".join(f"{s} {sum(1 for r in recs if r.get('state') == s)}"
                              for s in ("open", "answered", "closed")))
    m = mode(w.get)
    out(f"mode: {m}" + (" (every post and reply stays in the channel)" if m == MODE_LOG else ""))
    forum_recs = [r for r in recs if rec_mode(r) == MODE_FORUM]
    if m == MODE_FORUM or forum_recs:
        fb = load_board(w.base)
        given_up = sum(1 for r in forum_recs if r.get("archive_result") == "given-up")
        guard = sum(1 for r in forum_recs if r.get("archive_result") == "refused-guard")
        out(f"forum: {sum(1 for r in forum_recs if r.get('state') == 'open')} open post(s), "
            f"{sum(1 for r in forum_recs if r.get('state') in ('answered', 'closed') and not r.get('deleted'))} "
            f"waiting for removal{f', {given_up} given up' if given_up else ''}"
            f"{f', {guard} refused by the guard' if guard else ''}")
        for fid, st in sorted(fb["forums"].items()):
            refused = []
            for what, flag in (("deleting posts", st.get("delete_refused")),
                               ("locking posts", st.get("lock_refused")),
                               ("adding tags", st.get("tags_refused")),
                               ("adding tags (forum full)", st.get("tags_full"))):
                if not flag:
                    continue
                # N3: the refusal flag holds the TIME — say since when. A bool is a flag
                # from before the time was kept, and a hand-edited string, list or number
                # beyond the clock (NOTE-5) is shown refused with no time, never raising.
                if isinstance(flag, bool) or not isinstance(flag, (int, float)):
                    refused.append(what)
                    continue
                try:
                    refused.append(f"{what} (since {time.strftime('%Y-%m-%d %H:%M', time.localtime(flag))})")
                except (ValueError, OSError, OverflowError):
                    refused.append(what)
            out(f"forum {fid}: " + (f"refused: {', '.join(refused)} — posts archived instead of "
                                    "deleted / unlocked / untagged" if refused else "no refusals"))
    board_recs = [r for r in recs if rec_mode(r) == MODE_BOARD]
    if m == MODE_BOARD or board_recs:
        now = w.now()
        b = load_board(w.base)
        out(f"board: {sum(1 for r in board_recs if r.get('state') == 'open')} open card(s), "
            f"{sum(1 for r in board_recs if r.get('state') in ('answered', 'closed') and not r.get('deleted'))} "
            f"waiting for deletion; notifications past expiry not yet deleted: "
            f"{sum(1 for n in b['notifications'] if float(n.get('expires') or 0) <= now)}")
        for ch, st in sorted(b["channels"].items()):
            header = ("pinned" if st.get("pinned") else "not pinned") if st.get("header_id") else "none"
            refused = [what for what, flag in (("deleting replies", st.get("replies_refused")),
                                               ("pinning", st.get("pin_refused"))) if flag]
            out(f"board channel {ch}: header {header}"
                + (f"; refused: {', '.join(refused)} (Manage Messages) — left in place" if refused else ""))
    if gaps:
        out("missing: " + ", ".join(gaps))
        return 1
    try:
        me = w.discord().me()
        out(f"token check: ok — bot {me.get('username')}")
    except DiscordError as exc:
        out(f"token check: FAILED ({exc.status})")
        return 1
    return 0


def test(w: World, out: Callable[[str], None] = print) -> int:
    gaps = missing(w.get, token=None if w.client is None else "injected")
    if gaps:
        out("missing: " + ", ".join(gaps))
        return 1
    try:
        msg = w.discord().send(_text(w.get(KEY_CHANNEL)),
                               "🧪 set-relay-discord test — reply to this message with any word within "
                               "two minutes and run `set-relay-discord test --check` to see whether the "
                               "bot can read replies (the Message Content intent).")
    except DiscordError as exc:
        out(f"✗ the probe was not posted ({exc.status})")
        return 1
    try:
        w.discord().react(_text(w.get(KEY_CHANNEL)), str(msg["id"]), CLOSE)
    except DiscordError as exc:
        out(f"✗ the bot may post but not react ({exc.status}): give it the Add Reactions permission")
        return 1
    _private_write((w.base or qr.state_dir()) / "discord" / "probe.json",
                   {"channel_id": _text(w.get(KEY_CHANNEL)), "message_id": str(msg["id"])})
    out("✓ probe posted — reply to it, then run `set-relay-discord test --check`")
    return 0


def test_check(w: World, out: Callable[[str], None] = print) -> int:
    try:
        probe = json.loads(((w.base or qr.state_dir()) / "discord" / "probe.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        out("no probe yet — run `set-relay-discord test` first")
        return 1
    allowed = allowed_users(w.get)
    try:
        msgs = w.discord().messages_after(probe["channel_id"], str(int(probe["message_id"]) - 1), pages=1)
    except DiscordError as exc:
        out(f"✗ messages unreadable ({exc.status})")
        return 1
    replies = [m for m in msgs if _text((m.get("message_reference") or {}).get("message_id")) == probe["message_id"]
               and _text((m.get("author") or {}).get("id")) in allowed]
    if not replies:
        out("no reply from an allowed user yet")
        return 1
    if all(not _text(m.get("content")) for m in replies):
        out("✗ the reply arrived with NO text: turn on the bot's Message Content intent "
            "(Developer Portal → your app → Bot → Privileged Gateway Intents)")
        return 1
    out("✓ replies are readable — reactions and text answers will both work")
    return 0


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #

def _log_to_file() -> None:
    path = qr.state_dir() / "relay-discord.log"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        handler = logging.FileHandler(path, encoding="utf-8")
    except OSError:
        return
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger("set_orch")
    root.addHandler(handler)
    root.setLevel(logging.INFO)


def poll_exit(counts: Dict[str, int]) -> int:
    """Non-zero when the poll could not do its job at all, so the timer unit shows as failed."""
    return 1 if counts.get("auth-failed") or counts.get("not-configured") else 0


SETUP_GUIDE = """\
first setup, once per machine:
  1. discord.com/developers/applications → New Application → Bot:
     Reset Token (copy it), and turn ON "Message Content Intent".
  2. OAuth2 → URL Generator: scope "bot"; permissions View Channel, Send Messages,
     Read Message History, Add Reactions, Manage Messages and Pin Messages (board mode:
     it deletes your replies with an ended card and pins the header; without them they
     stay) → open the URL, add the bot to your server.
  3. In Discord: Settings → Advanced → Developer Mode ON; right-click the channel →
     Copy Channel ID; right-click your own name → Copy User ID.
  4. read -rs T   (paste the token, Enter — it stays out of the shell history), then
     printf %s "$T" | set-relay-discord setup --token-stdin --channel <channel id> --allow <user id>
     (add --replace if another bridge is configured; setup --remove undoes it)
  5. set-relay-discord test → reply to the probe → set-relay-discord test --check
  6. Switch the question relay on: the fleet header, or
     set-config set question_relay.enabled true
  check: systemctl --user start set-relay-discord.service; journalctl --user -u set-relay-discord

board mode (the default): the channel holds one card per question that waits now and a pinned
header listing them; an answered or closed card shows its final state for
relay_discord.board_linger_s (120 s), then is deleted. Notifications go to
relay_discord.notify_channel_id, or expire from the board after relay_discord.notify_ttl_s.
set-config set relay_discord.mode log keeps every post and reply in the channel instead.

forum mode: give setup a FORUM channel's id and it switches to forum mode by itself. Each
question is then one forum post (title = the question, tag = the project); every message you
write in the post counts as an answer, reply or not. An ended post is DELETED: at once when it
ended anywhere but on Discord (answered at the terminal, released, timed out), or after
relay_discord.board_linger_s when it was answered here, so the acknowledgement can be read; a
notification post is deleted after relay_discord.notify_ttl_s. Keep the old behaviour — rename
✅/🔒, archive and lock ended posts — with: set-config set relay_discord.forum_ended archive.
Bot permissions on the forum: View Channel, Send Messages, Send Messages in Threads, Read
Message History, Add Reactions, Embed Links, Manage Threads (to delete and to lock), Manage
Channels (to add project tags; without it posts go out untagged). A private forum: add the bot
to the forum's own permissions too. Do not set the forum to "require tags" unless the bot may
add them. Without Manage Threads posts cannot be deleted and are archived unlocked, and a
message typed into one later reopens it. Discord archives a post with no activity after 7
days, even while its question still waits.
"""


def main(argv: Optional[List[str]] = None, w: Optional[World] = None) -> int:
    parser = argparse.ArgumentParser(prog="set-relay-discord", description=__doc__.split("\n\n")[0],
                                     formatter_class=argparse.RawDescriptionHelpFormatter, epilog=SETUP_GUIDE)
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("post", help="the relay's forward command: the envelope on stdin")
    sub.add_parser("notify", help="the relay's notify command: the notification on stdin")
    sub.add_parser("poll", help="read answers from Discord once (the timer runs this)")
    s = sub.add_parser("setup", help="wire this machine")
    s.add_argument("--channel", help="the channel id")
    s.add_argument("--allow", nargs="*", default=[], help="Discord user ids whose answers count")
    s.add_argument("--token-stdin", action="store_true", help="read the bot token from stdin")
    s.add_argument("--replace", action="store_true", help="replace another configured bridge")
    s.add_argument("--remove", action="store_true", help="stop the timer and restore the previous commands")
    sub.add_parser("status", help="what is configured and whether it works")
    t = sub.add_parser("test", help="post a probe message")
    t.add_argument("--check", action="store_true", help="check the reply to the probe")
    args = parser.parse_args(argv)
    _log_to_file()
    w = w or World()
    if args.cmd == "post":
        return post(sys.stdin.read(), os.environ.get(qr.ENV_KIND, "ask"), w)
    if args.cmd == "notify":
        return notify(sys.stdin.read(), w)
    if args.cmd == "poll":
        counts = poll(w)
        if counts:
            logger.info("relay discord poll: %s", ", ".join(f"{k} {v}" for k, v in sorted(counts.items())))
        return poll_exit(counts)
    if args.cmd == "setup":
        return setup(args, w)
    if args.cmd == "status":
        return status(w)
    if args.cmd == "test":
        return test_check(w) if args.check else test(w)
    return 1
