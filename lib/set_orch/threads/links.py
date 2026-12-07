"""What a thread is about: the project it names and the places in that project's own
knowledge index it points at.

OpenSpec change: thread-ledger-asks (group 5, requirements ``thread-links``). Everything
here is a script: no model is called and no index is rebuilt.

* ``about_projects`` reads the digest LINE a person's instruction stands in and names the
  registered projects in it, by whole word, by registry name or by a configured alias.
  A part of a name never matches: a wrong project is worse than none, because the link
  search then runs in the wrong index and returns plausible places.
* ``find_links`` searches the title and quote in the knowledge index of that project, with
  that project's own configuration, as it stands. The search runs as a child process,
  ``set-kb search --json --no-reindex --no-linked`` with the project as working
  directory, because the in-process search API has no time limit and a stuck index must
  cost one bounded wait, never the night.

The LOGGING RULE (design D8): log lines and the run summary carry counts, project keys,
and reason words only; never a quote, a title, a path of another project, a project name
or an alias.
"""

from __future__ import annotations

import json
import logging
import math
import os
import re
import shutil
import subprocess
import sys
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

logger = logging.getLogger(__name__)

KEY_LINKS = "threads.links"
KEY_ALIASES = "threads.links.aliases"
KEY_TIMEOUT = "threads.links.timeout_s"
KEY_MAX = "threads.links.max_searches"
DEFAULT_TIMEOUT_S = 10.0
DEFAULT_MAX_SEARCHES = 200
MAX_LINKS = 3
SEARCH_LIMIT = 20                     # hits asked for: specs and changes first, documents fill
ALIAS_SUFFIX_LETTERS = 4              # a Hungarian case suffix after an alias
MIN_ALIAS = 4                         # a shorter alias matches too many ordinary words

SEARCHED = "searched"
NOT_SEARCHED = "not-searched"
REASONS = ("no-index", "no-checkout", "failed", "timeout", "budget")

SPEC_PREFIX = "openspec/specs/"
CHANGE_PREFIX = "openspec/changes/"

Getter = Callable[..., Any]
#: (project root, query, time limit) -> the hits as dicts with ``path`` and ``heading``
Searcher = Callable[[Path, str, float], List[Dict[str, Any]]]


class SearchFailed(Exception):
    """A link search that cannot answer. ``reason`` is one of ``REASONS``."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


# --------------------------------------------------------------------------- #
# settings
# --------------------------------------------------------------------------- #

@dataclass(frozen=True)
class LinkSettings:
    on: bool = True
    timeout_s: float = DEFAULT_TIMEOUT_S
    max_searches: int = DEFAULT_MAX_SEARCHES
    aliases: Dict[str, str] = field(default_factory=dict)


def _aliases(raw: Any) -> Dict[str, str]:
    """``threads.links.aliases`` as alias -> registry name, from a dict or a JSON object
    string. Anything else is no aliases; a pair that is not text is skipped."""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            logger.warning("threads links: %s is not valid JSON; no aliases", KEY_ALIASES)
            return {}
    if not isinstance(raw, dict):
        return {}
    return {str(k).strip(): str(v).strip() for k, v in raw.items()
            if isinstance(k, str) and isinstance(v, str) and k.strip() and v.strip()}


def _positive(raw: Any, default: float) -> float:
    try:
        value = float(raw)
    except (TypeError, ValueError, OverflowError):
        return default
    return value if math.isfinite(value) and value > 0 else default


def link_settings(get: Getter) -> LinkSettings:
    """The settings, each falling back to its default on anything that is not a usable
    value (inf, nan, negative, garbage): a bad key must never abort a find run."""
    on = str(get(KEY_LINKS) or "on").strip().lower() != "off"
    timeout = _positive(get(KEY_TIMEOUT), DEFAULT_TIMEOUT_S)
    raw = get(KEY_MAX)
    try:
        value = float(raw)
        bound = int(value) if math.isfinite(value) and value >= 0 else DEFAULT_MAX_SEARCHES
    except (TypeError, ValueError, OverflowError):
        bound = DEFAULT_MAX_SEARCHES
    return LinkSettings(on=on, timeout_s=timeout, max_searches=bound,
                        aliases=_aliases(get(KEY_ALIASES)))


def alias_problems(aliases: Dict[str, str], registered: Iterable[str]) -> List[str]:
    """The aliases whose target is no registered project (their keys: the owner's own
    vocabulary, printed on his terminal by ``status``, never logged)."""
    known = set(registered)
    return sorted(a for a, target in aliases.items() if target not in known)


def short_aliases(aliases: Dict[str, str]) -> List[str]:
    """The aliases shorter than ``MIN_ALIAS`` characters: they match nothing."""
    return sorted(a for a in aliases if len(fold(a)) < MIN_ALIAS)


# --------------------------------------------------------------------------- #
# which project
# --------------------------------------------------------------------------- #

def fold(text: str) -> str:
    """Lower case without diacritics."""
    decomposed = unicodedata.normalize("NFKD", str(text))
    return "".join(c for c in decomposed if not unicodedata.combining(c)).lower()


def _pattern(word: str, direct_suffix: bool) -> "re.Pattern[str]":
    """The word as a whole word. A name continues through letters, digits and a hyphen
    followed by one, so it is not found inside ``web-<name>``. After it may stand a
    hyphenated case suffix of 1-4 letters (``<name>-be``), and, for an alias only, up
    to four letters directly (``<alias>be``)."""
    letters = f"[a-z]{{1,{ALIAS_SUFFIX_LETTERS}}}"
    tail = f"(?:-{letters}|[a-z]{{0,{ALIAS_SUFFIX_LETTERS}}})" if direct_suffix \
        else f"(?:-{letters})?"
    return re.compile(r"(?<![a-z0-9])(?<![a-z0-9]-)" + re.escape(word) + tail
                      + r"(?![a-z0-9])(?!-[a-z0-9])")


def about_projects(line: str, own: str, names: Iterable[str],
                   aliases: Optional[Dict[str, str]] = None,
                   canonical: Optional[Dict[str, str]] = None) -> List[str]:
    """The registered projects the digest line names, in the order they stand; the
    session's own project when it names none. A registry name matches as a whole word
    (with an optional hyphenated suffix); an alias, at least ``MIN_ALIAS`` characters
    long, may also carry up to four letters directly after it, and only counts when it
    points at a registered name. Where two matches overlap the longer registered name
    wins (``acme`` is not found inside ``acme-app``). Every name is returned as its
    PRIMARY registry name (``canonical``: any name -> primary), once."""
    text = fold(line)
    registered = [n for n in names if n]
    candidates: List[Tuple[int, int, int, str]] = []   # (-word length, start, end, name)
    for name in registered:
        word = fold(name)
        match = _pattern(word, False).search(text) if word else None
        if match:
            candidates.append((-len(word), match.start(), match.end(), name))
    for alias, target in (aliases or {}).items():
        word = fold(alias)
        if len(word) < MIN_ALIAS or target not in registered:
            continue                        # too short, or points nowhere: matches nothing
        match = _pattern(word, True).search(text)
        if match:
            candidates.append((-len(word), match.start(), match.end(), target))
    taken: List[Tuple[int, int]] = []
    chosen: List[Tuple[int, str]] = []
    for _neg, begin, end, name in sorted(candidates):
        if any(begin < b and a < end for a, b in taken):
            continue
        taken.append((begin, end))
        chosen.append((begin, name))
    out: List[str] = []
    for _pos, name in sorted(chosen):
        primary = (canonical or {}).get(name, name)
        if primary not in out:
            out.append(primary)
    return out or [own]


# --------------------------------------------------------------------------- #
# the links
# --------------------------------------------------------------------------- #

def _kind(path: str) -> str:
    if path.startswith(SPEC_PREFIX):
        return "capability"
    if path.startswith(CHANGE_PREFIX):
        return "change"
    return "document"


def select_links(project: str, hits: Iterable[Dict[str, Any]]) -> List[Dict[str, str]]:
    """Up to three links as project, kind, path and heading, and no text: sections under
    the project's OpenSpec specifications and changes first, documents for the places
    left, each group in the search's own order."""
    first: List[Dict[str, str]] = []
    rest: List[Dict[str, str]] = []
    seen = set()
    for hit in hits:
        if not isinstance(hit, dict):
            continue
        path = str(hit.get("path") or "").replace("\\", "/").lstrip("/")
        heading = str(hit.get("heading") or "")
        if not path or (path, heading) in seen:
            continue
        seen.add((path, heading))
        link = {"project": project, "kind": _kind(path), "path": path, "heading": heading}
        (first if link["kind"] != "document" else rest).append(link)
    return (first + rest)[:MAX_LINKS]


def _kb_command() -> List[str]:
    tool = Path(__file__).resolve().parents[3] / "bin" / "set-kb"
    if tool.is_file():
        return [sys.executable, str(tool)]
    found = shutil.which("set-kb")
    if not found:
        raise SearchFailed("failed")
    return [found]


#: What the child keeps of the environment: nothing that could carry a token.
KEPT_ENV = ("PATH", "HOME", "LANG", "LC_ALL", "PYTHONPATH")


def _document(text: str) -> Optional[Any]:
    """The first JSON document that starts a line: a notice line before it, or text
    after it, does not hide it."""
    offset = 0
    for line in str(text).splitlines(keepends=True):
        if line.startswith("{"):
            try:
                return json.JSONDecoder().raw_decode(text, offset)[0]
            except ValueError:
                return None
        offset += len(line)
    return None


def kb_search(root: Path, query: str, timeout_s: float) -> List[Dict[str, Any]]:
    """The default searcher: ``set-kb search --json --no-reindex --no-linked`` run with the
    project as working directory, so the project's own configuration and its own index
    answer, the index as it stands. A project with no index file raises ``no-index``
    without starting anything; a child past the time limit is killed (``timeout``)."""
    try:
        from set_kb.project import index_paths      # same lookup the tool itself uses
        db_path, _lock = index_paths(root)
    except Exception:                                # noqa: BLE001
        raise SearchFailed("failed") from None
    if not os.path.exists(db_path):
        raise SearchFailed("no-index")
    # the query goes after `--`: a title or quote that begins with a dash must not be
    # read as an option of the tool
    command = _kb_command() + ["search", "--json", "--no-reindex", "--no-linked",
                               "--limit", str(SEARCH_LIMIT), "--", query]
    env = {k: v for k, v in os.environ.items()
           if k in KEPT_ENV or k.startswith(("SET_", "XDG_"))}
    try:
        done = subprocess.run(command, cwd=str(root), capture_output=True, text=True,
                              timeout=timeout_s, env=env, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        raise SearchFailed("timeout") from None
    except OSError:
        raise SearchFailed("failed") from None
    if done.returncode != 0:
        raise SearchFailed("failed")
    payload = _document(done.stdout)
    if payload is None:
        raise SearchFailed("failed")
    hits = payload.get("hits") if isinstance(payload, dict) else None
    return [h for h in (hits or []) if isinstance(h, dict)]


@dataclass
class LinkResult:
    state: str                              # SEARCHED | NOT_SEARCHED
    reason: Optional[str] = None
    links: List[Dict[str, str]] = field(default_factory=list)


def find_links(project: str, root: Optional[Path], title: str, quote: str,
               timeout_s: float, search: Optional[Searcher] = None) -> LinkResult:
    """Search the title and quote in the project's index. Never raises: a project that is
    not checked out, has no index, fails or is slow is a ``not-searched`` result with a
    reason word, so the candidate is kept and searched again on a later run."""
    if root is None or not Path(root).is_dir():
        return LinkResult(NOT_SEARCHED, "no-checkout")
    query = f"{title} {quote}".strip()
    try:
        hits = (search or kb_search)(Path(root), query, timeout_s)
    except SearchFailed as exc:
        return LinkResult(NOT_SEARCHED, exc.reason if exc.reason in REASONS else "failed")
    except (TimeoutError, subprocess.TimeoutExpired):
        return LinkResult(NOT_SEARCHED, "timeout")
    except Exception as exc:                        # noqa: BLE001 - a search must not sink a run
        logger.warning("threads links: a search raised (%s)", type(exc).__name__)
        return LinkResult(NOT_SEARCHED, "failed")
    return LinkResult(SEARCHED, None, select_links(project, hits))


def link_fields(names: List[str], result: Optional[LinkResult]) -> Dict[str, Any]:
    """The record fields this module owns."""
    out: Dict[str, Any] = {"about_project": names[0] if names else None,
                           "about_projects": list(names)}
    if result is not None:
        out["links"] = result.links
        out["links_state"] = result.state
        out["links_reason"] = result.reason
    return out


def first_link_text(record: Dict[str, Any]) -> Optional[str]:
    """``kind path › heading`` of the first link, for a view; None when there is none."""
    links = record.get("links")
    if not isinstance(links, list) or not links or not isinstance(links[0], dict):
        return None
    link = links[0]
    text = f"{link.get('kind')} {link.get('path')}"
    heading = str(link.get("heading") or "")
    return f"{text} › {heading}" if heading else text
