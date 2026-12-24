"""The card of an agent: a short title, and the work it is part of.

An agent's label is its address and its goal is its instructions. Neither says in five words
what it is doing, which is what a list of thirty agents has to say. The card does, and it is
separate from the mandate because an agent a person opened by hand has none.

Found by scope unit first, then by session id. The unit survives a `/clear` and a rename;
the session ids carry the card across a close and a resume, where the unit is new.

Titles are the operator's and the agents' own words about possibly private work: this file is
per-user local state, and log lines carry ids and field names only.
"""

from __future__ import annotations

import json
import logging
import os
import secrets
import threading
import time
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Tuple

from .mandate import atomic_write_json, default_store_path, file_lock

logger = logging.getLogger(__name__)

VERSION = 1
TITLE_MAX = 80
WORK_MAX = 100
#: Enough for every `/clear` of a long-lived agent; the oldest ones go first.
SESSIONS_MAX = 60
RETENTION_SECONDS = 90 * 24 * 3600

_cache: Dict[str, Tuple[tuple, Dict[str, Dict[str, Any]]]] = {}
_cache_lock = threading.Lock()


class CardsUnreadable(RuntimeError):
    """The file exists and could not be parsed. It is never overwritten in that state."""


def default_path() -> str:
    return os.path.join(os.path.dirname(default_store_path()), "fleet-cards.json")


def clean(value: Any, limit: int) -> Optional[str]:
    """One trimmed line, or None. A longer text is cut, not refused."""
    if not isinstance(value, str):
        return None
    text = " ".join(value.split())
    if not text:
        return None
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


class CardStore:
    def __init__(self, path: Optional[str] = None, *, clock: Callable[[], float] = time.time) -> None:
        self.path = path or default_path()
        self._clock = clock

    def _load(self) -> Dict[str, Dict[str, Any]]:
        try:
            with open(self.path, encoding="utf-8") as fh:
                raw = json.load(fh)
        except FileNotFoundError:
            return {}
        except (OSError, ValueError) as exc:
            raise CardsUnreadable(type(exc).__name__) from exc
        cards = raw.get("cards") if isinstance(raw, dict) else None
        if not isinstance(cards, dict):
            raise CardsUnreadable("unexpected shape")
        return {str(k): v for k, v in cards.items() if isinstance(v, dict)}

    def all(self) -> Dict[str, Dict[str, Any]]:
        """Every card. Cached on the file's identity: the fleet listing asks on every poll."""
        try:
            st = os.stat(self.path)
        except OSError:
            return {}
        key = (st.st_ino, st.st_mtime_ns, st.st_size)
        with _cache_lock:
            hit = _cache.get(self.path)
        if hit is not None and hit[0] == key:
            return hit[1]
        cards = self._load()
        with _cache_lock:
            _cache[self.path] = (key, cards)
        return cards

    def set(self, *, unit: Optional[str], session_id: Optional[str], label: Optional[str],
            fields: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
        """Write `title` and/or `work` for one agent; an empty value removes the field.

        Returns the card, or None when nothing is left on it.
        """
        if not unit and not session_id:
            raise ValueError("a card needs a scope unit or a session id")
        with file_lock(self.path):
            cards = self._load()
            found = find(cards, unit=unit, session_id=session_id)
            card = dict(found) if found else {"id": "c-" + secrets.token_hex(6), "sessions": []}
            for name, limit in (("title", TITLE_MAX), ("work", WORK_MAX)):
                if name in fields:
                    card[name] = clean(fields[name], limit)
            card["label"] = label or card.get("label")
            card["unit"] = unit or card.get("unit")
            if session_id and session_id not in card["sessions"]:
                card["sessions"] = (card["sessions"] + [session_id])[-SESSIONS_MAX:]
            now = self._clock()
            card["updated_at"] = now
            if card.get("title") or card.get("work"):
                cards[card["id"]] = card
            else:
                cards.pop(card["id"], None)
            for key in [k for k, c in cards.items()
                        if now - float(c.get("updated_at") or now) > RETENTION_SECONDS]:
                del cards[key]
            atomic_write_json({"version": VERSION, "cards": cards}, self.path)
        logger.info("fleet cards: %s written (%s)", card["id"], ", ".join(sorted(fields)))
        return card if card.get("title") or card.get("work") else None

    def begin(self, *, unit: str, label: str, fields: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
        """The card of an agent that has just been started: a new one, or none.

        A label given again names the same scope unit as before, so an earlier card still
        holding that unit would put its title on an unrelated agent. It lets go of the unit
        here and keeps its sessions, by which a resume still finds it.
        """
        with file_lock(self.path):
            cards = self._load()
            held = [key for key, card in cards.items() if card.get("unit") == unit]
            for key in held:
                cards[key] = {**cards[key], "unit": None}
            title, work = clean(fields.get("title"), TITLE_MAX), clean(fields.get("work"), WORK_MAX)
            card = None
            if title or work:
                card = {"id": "c-" + secrets.token_hex(6), "sessions": [], "title": title, "work": work,
                        "label": label, "unit": unit, "updated_at": self._clock()}
                cards[card["id"]] = card
            if held or card:
                atomic_write_json({"version": VERSION, "cards": cards}, self.path)
        return card

    def observe(self, seen: Iterable[Tuple[Optional[str], Optional[str], Optional[str]]]) -> int:
        """Note the current (unit, session, label) of agents that have a card.

        Writes only when something changed, so an unchanged fleet costs a read.
        """
        seen = list(seen)

        def stale(cards: Dict[str, Dict[str, Any]]) -> List[Tuple[str, str, str, Optional[str]]]:
            out = []
            for unit, session_id, label in seen:
                card = find(cards, unit=unit, session_id=session_id)
                if card is None or not session_id or not unit:
                    continue
                if (session_id not in card.get("sessions", []) or card.get("unit") != unit
                        or (label and card.get("label") != label)):
                    out.append((card["id"], unit, session_id, label))
            return out

        if not stale(self.all()):
            return 0
        with file_lock(self.path):
            cards = self._load()
            changed = stale(cards)
            for card_id, unit, session_id, label in changed:
                card = cards[card_id] = dict(cards[card_id])
                card["unit"], card["label"] = unit, label or card.get("label")
                if session_id not in card.get("sessions", []):
                    card["sessions"] = (card.get("sessions", []) + [session_id])[-SESSIONS_MAX:]
                card["updated_at"] = self._clock()
            if changed:
                atomic_write_json({"version": VERSION, "cards": cards}, self.path)
        return len(changed)


def find(cards: Mapping[str, Mapping[str, Any]], *, unit: Optional[str] = None,
         session_id: Optional[str] = None) -> Optional[Mapping[str, Any]]:
    """The card of one agent. Its session first when both are known.

    A scope unit is named after a label, and a label can be used again by a different agent.
    A session id cannot, so a card holding this session wins over one holding this unit.
    """
    by_unit = None
    for card in cards.values():
        if session_id and session_id in (card.get("sessions") or []):
            return card
        if unit and card.get("unit") == unit:
            if by_unit is None or (card.get("updated_at") or 0) > (by_unit.get("updated_at") or 0):
                by_unit = card
    return by_unit


def of_label(cards: Mapping[str, Mapping[str, Any]], label: Optional[str]) -> Optional[Mapping[str, Any]]:
    """The newest card last seen under a label — for an agent that is no longer running."""
    held = [c for c in cards.values() if label and c.get("label") == label]
    return max(held, key=lambda c: c.get("updated_at") or 0) if held else None
