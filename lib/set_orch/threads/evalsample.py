"""The labelled sample and ``set-threads eval`` (thread-ledger-asks, group 7).

The sample is the owner's: instructions written by hand for a few sessions, kept in the
machine's state directory (``<state dir>/eval/sample.json``), never in a repository. This
module reads it, keeps what the finder cannot store in the ledger for those sessions only
(the instructions a session FINISHED, ``eval/finished.json``), and compares the two.

Output rule: the command prints label ids and counts. It never prints a quote, the label's
words or the path of a place. Log lines hold counts and reason words only.

The finder imports this module, so it must not import the finder at module level.
"""
from __future__ import annotations

import json
import logging
import os
import re
import time
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from . import ledger as th

logger = logging.getLogger(__name__)

EVAL_DIR = "eval"
SAMPLE_NAME = "sample.json"
FINISHED_NAME = "finished.json"
SAID_VALUES = ("typed", "dictated")
PERSON_SAID = ("person", "person-dictated")
# design D7: the figure and the size under which the rule does not apply yet
MIN_WORDS = 3
RULE_MIN_LABELS = 20
RULE_SHARE = 0.6


def sample_path(directory: Path) -> Path:
    return directory / EVAL_DIR / SAMPLE_NAME


def finished_path(directory: Path) -> Path:
    return directory / EVAL_DIR / FINISHED_NAME


def fold(text: Any) -> str:
    """Normalised for matching: whitespace collapsed, case-folded, diacritics removed."""
    decomposed = unicodedata.normalize("NFKD", " ".join(str(text).split()))
    return "".join(c for c in decomposed if not unicodedata.combining(c)).casefold()


def words_of(text: Any) -> List[str]:
    """The word sequence matching works on: case, diacritics and punctuation folded."""
    return re.sub(r"[\W_]+", " ", fold(text)).split()


# --------------------------------------------------------------------------- #
# the sample
# --------------------------------------------------------------------------- #

class SampleError(Exception):
    """The sample cannot be used. ``kind``: ``missing``, ``unreadable`` or ``malformed``;
    ``detail`` says where (a session index and a label id, never a word of the sample)."""

    def __init__(self, kind: str, detail: str = ""):
        super().__init__(f"{kind}: {detail}" if detail else kind)
        self.kind = kind
        self.detail = detail


@dataclass
class Label:
    id: str
    words: List[str]                # the folded word sequence
    said: str
    finished: bool
    about: Optional[Dict[str, str]]


@dataclass
class SampleSession:
    index: int                      # 1-based position in the file
    project: str
    session: str
    labels: List[Label]


def _bad(where: str, what: str) -> SampleError:
    return SampleError("malformed", f"{where}: {what}")


def _label(raw: Any, where: str) -> Label:
    if not isinstance(raw, dict):
        raise _bad(where, "an instruction is not an object")
    lid = raw.get("id")
    if not isinstance(lid, str) or not lid.strip():
        raise _bad(where, "an instruction has no id")
    where = f"{where}, instruction {lid}"
    words = raw.get("words")
    if not isinstance(words, str) or not words_of(words):
        raise _bad(where, "words missing")
    if len(words_of(words)) < MIN_WORDS:
        raise _bad(where, f"words are fewer than {MIN_WORDS} words")
    said = raw.get("said")
    if said not in SAID_VALUES:
        raise _bad(where, "said is not typed or dictated")
    finished = raw.get("finished")
    if not isinstance(finished, bool):
        raise _bad(where, "finished is not true or false")
    about = raw.get("about")
    out_about: Optional[Dict[str, str]] = None
    if about is not None:
        if not isinstance(about, dict) or not isinstance(about.get("project"), str) \
                or not isinstance(about.get("path"), str) \
                or not about["project"].strip() or not about["path"].strip() \
                or not isinstance(about.get("heading", ""), str):
            raise _bad(where, "about needs a project and a path")
        out_about = {"project": about["project"].strip(), "path": about["path"].strip(),
                     "heading": fold(about.get("heading") or "")}
    return Label(lid.strip(), words_of(words), said, finished, out_about)


def load_sample(directory: Path) -> List[SampleSession]:
    """The labelled sample, or :class:`SampleError`. Never an empty sample in place of
    an error: a missing or broken file is a report, not a result of zero."""
    path = sample_path(directory)
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise SampleError("missing") from exc
    except (OSError, UnicodeDecodeError) as exc:
        raise SampleError("unreadable", type(exc).__name__) from exc
    try:
        data = json.loads(raw)
    except (ValueError, RecursionError) as exc:
        raise SampleError("unreadable", "not JSON") from exc
    if not isinstance(data, dict) or not isinstance(data.get("sessions"), list):
        raise SampleError("malformed", "no sessions list")
    out: List[SampleSession] = []
    for i, item in enumerate(data["sessions"], start=1):
        where = f"session {i}"
        if not isinstance(item, dict):
            raise _bad(where, "not an object")
        project, session = item.get("project"), item.get("session")
        if not isinstance(project, str) or not project.strip() \
                or not isinstance(session, str) or not session.strip():
            raise _bad(where, "project or session missing")
        if not isinstance(item.get("instructions"), list):
            raise _bad(where, "no instructions list")
        labels = [_label(raw_label, where) for raw_label in item["instructions"]]
        ids = [label.id for label in labels]
        if len(set(ids)) != len(ids):
            raise _bad(where, "an instruction id is used twice")
        out.append(SampleSession(i, project.strip(), session.strip(), labels))
    return out


def sample_keys(directory: Path, registry: Iterable[Tuple[str, Path]]) -> Set[str]:
    """``<project key>/<session>`` of every sample session whose project is in
    ``registry`` ((registry name, resolved path) pairs). An absent or unusable sample
    is the empty set — the finder keeps nothing and does not complain."""
    try:
        sample = load_sample(directory)
    except SampleError:
        return set()
    except Exception as exc:                            # noqa: BLE001 - never the run
        logger.warning("threads eval: the sample could not be read (%s)", type(exc).__name__)
        return set()
    pkeys = {name: th.project_key(path) for name, path in registry}
    return {f"{pkeys[s.project]}/{s.session}" for s in sample if s.project in pkeys}


# --------------------------------------------------------------------------- #
# what the finder keeps: the finished instructions of the sample's sessions
# --------------------------------------------------------------------------- #
# {"<project key>/<session>": {"kept_at": <time>, "asks": [<normalised ask>, ...]}}
# An entry exists for every sample session answered by a find run, also with an empty
# list: it is the marker that the session's finished lines were kept.

def load_finished(directory: Path) -> Dict[str, Dict[str, Any]]:
    try:
        data = json.loads(finished_path(directory).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, RecursionError) as exc:
        logger.warning("threads eval: the finished file cannot be read (%s)",
                       type(exc).__name__)
        raise
    if not isinstance(data, dict):
        raise ValueError("not an object")
    out: Dict[str, Dict[str, Any]] = {}
    for key, value in data.items():
        if isinstance(value, dict) and isinstance(value.get("asks"), list):
            out[str(key)] = {"kept_at": value.get("kept_at"),
                             "asks": [str(a) for a in value["asks"]]}
    return out


def _move_aside(directory: Path, now: float) -> None:
    src = finished_path(directory)
    dest = src.with_name(f"{FINISHED_NAME}.unreadable-{int(now)}")
    os.replace(src, dest)
    logger.warning("threads eval: the unreadable finished file was moved aside")


def keep_finished(directory: Path, key: str, asks: List[str], now: float) -> None:
    """Replace what is kept for one ANSWERED sample session with the instructions this
    read found finished (de-duplicated, possibly none: the entry is the marker).
    Atomic, owner-only, never raises. A file that cannot be read is moved aside before
    a new one is started, so other sessions' entries are never silently replaced."""
    try:
        try:
            kept = load_finished(directory)
        except (OSError, ValueError, RecursionError) as exc:
            logger.warning("threads eval: the finished file is unusable (%s)",
                           type(exc).__name__)
            _move_aside(directory, now)
            kept = {}
        kept[key] = {"kept_at": now,
                     "asks": list(dict.fromkeys(" ".join(a.split()) for a in asks))}
        folder = directory / EVAL_DIR
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        tmp = folder / f".{FINISHED_NAME}.{os.getpid()}.tmp"
        try:
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(json.dumps(kept, indent=1, sort_keys=True) + "\n")
            os.replace(tmp, finished_path(directory))
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
        os.chmod(finished_path(directory), 0o600)
    except Exception as exc:                            # noqa: BLE001 - never the run
        logger.warning("threads eval: the finished instructions could not be kept (%s)",
                       type(exc).__name__)


# --------------------------------------------------------------------------- #
# the comparison
# --------------------------------------------------------------------------- #

def _contains(hay: List[str], needle: List[str]) -> bool:
    n = len(needle)
    return n > 0 and any(hay[i:i + n] == needle for i in range(len(hay) - n + 1))


def overlap(label_words: List[str], quote_words: List[str]) -> int:
    """How many words the two share as one contiguous run, 0 for no match. The label
    stands inside the quote, or the quote inside the label; a quote shorter than
    MIN_WORDS can match only by containing the label."""
    if _contains(quote_words, label_words):
        return len(label_words)
    if len(quote_words) >= MIN_WORDS and _contains(label_words, quote_words):
        return len(quote_words)
    return 0


def _group() -> Dict[str, int]:
    return {"labelled": 0, "found": 0, "missed": 0}


def compare(sample: List[SampleSession], directory: Path,
            index: Dict[str, Tuple[str, Path]], cursor: Dict[str, Any],
            finished: Dict[str, Dict[str, Any]], reread: Optional[Set[str]] = None,
            reasons: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    """The recall figures, as one object. ``index``: project key → (name, path).
    ``reread``: with ``--read``, the session keys this run read again; a counted
    session outside it is marked ``earlier``."""
    by_name = {name: key for key, (name, _p) in index.items()}
    sessions: List[Dict[str, Any]] = []
    total = {"labelled": 0, "found": 0, "missed": 0, "extra": 0, "agree": 0, "disagree": 0,
             "typed": _group(), "dictated": _group()}
    details: List[Dict[str, Any]] = []
    for s in sample:
        pkey = by_name.get(s.project)
        row: Dict[str, Any] = {"session": s.index, "project": s.project}
        if pkey is None:
            sessions.append(dict(row, state="not-read", why="project-not-registered"))
            continue
        key = f"{pkey}/{s.session}"
        entry = (cursor.get("sessions") or {}).get(key)
        if not isinstance(entry, dict) or entry.get("asks") is not True:
            sessions.append(dict(row, state="not-read",
                                 why="not-read-with-the-instruction-pass"))
            continue
        if key not in finished:
            sessions.append(dict(row, state="not-kept", why="read-before-it-joined-the-sample"))
            continue
        ledger = th.load_ledger(directory, pkey)          # LedgerUnreadable reaches the caller
        records = [r for r in (ledger.get("threads") or {}).values()
                   if r.get("source") == "found" and r.get("session") == s.session
                   and r.get("said_by") in PERSON_SAID]
        returned: List[Tuple[List[str], Optional[Dict[str, Any]]]] = (
            [(words_of(r.get("quote") or ""), r) for r in records]
            + [(words_of(a), None) for a in finished[key]["asks"]])
        pairs = []
        for li, label in enumerate(s.labels):
            for ri, (q, rec) in enumerate(returned):
                ov = overlap(label.words, q)
                if ov:
                    pairs.append((-ov, rec is None, li, ri))
        pairs.sort()
        label_hit: Dict[int, int] = {}
        used: Set[int] = set()
        for _neg, _fin, li, ri in pairs:
            if li in label_hit or ri in used:
                continue
            label_hit[li] = ri
            used.add(ri)
        found: List[str] = []
        missed: List[str] = []
        agree = disagree = 0
        grp = {"typed": _group(), "dictated": _group()}
        for li, label in enumerate(s.labels):
            grp[label.said]["labelled"] += 1
            if li not in label_hit:
                missed.append(label.id)
                grp[label.said]["missed"] += 1
                details.append({"session": s, "label": label, "record": None, "found": False})
                continue
            record = returned[label_hit[li]][1]
            found.append(label.id)
            grp[label.said]["found"] += 1
            # a record is an open candidate; a kept finished quote has none
            if (record is None) == label.finished:
                agree += 1
            else:
                disagree += 1
            details.append({"session": s, "label": label, "record": record, "found": True})
        extra = len(returned) - len(used)
        earlier = reread is not None and key not in reread
        sessions.append(dict(row, state="read", labelled=len(s.labels), found=len(found),
                             missed=missed, extra=extra, agree=agree, disagree=disagree,
                             typed=grp["typed"], dictated=grp["dictated"],
                             earlier=earlier,
                             why=(reasons or {}).get(key, "not-selected") if earlier else None))
        total["labelled"] += len(s.labels)
        total["found"] += len(found)
        total["missed"] += len(missed)
        total["extra"] += extra
        total["agree"] += agree
        total["disagree"] += disagree
        for kind in SAID_VALUES:
            for name in ("labelled", "found", "missed"):
                total[kind][name] += grp[kind][name]
    return {"sessions": sessions, "total": total,
            "not_read": sum(1 for r in sessions if r["state"] == "not-read"),
            "not_kept": sum(1 for r in sessions if r["state"] == "not-kept"),
            "_details": details}


LINK_CLASSES = ("not_found", "no_record", "wrong_project", "not_searched", "first",
                "among_three", "no_hit")


def link_figures(details: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Link quality, apart for dictated and typed. The group is every labelled
    instruction WITH a place in a session that counts as read; the classes are
    exclusive and in this order. ``among_three`` here means in the first three but not
    first; ``first_or_among_three`` is the figure of design D7."""
    groups = {kind: {"group": 0, **{c: 0 for c in LINK_CLASSES}} for kind in SAID_VALUES}
    for item in details:
        label: Label = item["label"]
        if label.about is None:
            continue
        g = groups[label.said]
        g["group"] += 1
        record = item["record"]
        if not item["found"]:
            g["not_found"] += 1
            continue
        if record is None:
            g["no_record"] += 1
            continue
        about = record.get("about_project") or record.get("project")
        if about != label.about["project"]:
            g["wrong_project"] += 1
            continue
        if record.get("links_state") != "searched":
            g["not_searched"] += 1
            continue
        links = [l for l in (record.get("links") or []) if isinstance(l, dict)][:3]

        def has(link: Dict[str, Any], want: Dict[str, str] = label.about) -> bool:
            if " ".join(str(link.get("path") or "").split()) != want["path"]:
                return False
            return not want["heading"] or fold(link.get("heading") or "") == want["heading"]
        if links and has(links[0]):
            g["first"] += 1
        elif any(has(l) for l in links):
            g["among_three"] += 1
        else:
            g["no_hit"] += 1
    for g in groups.values():
        g["first_or_among_three"] = g["first"] + g["among_three"]
    d = groups["dictated"]
    applies = d["group"] >= RULE_MIN_LABELS
    decision = None
    if applies:
        decision = "propose-a-semantic-lane" \
            if d["first_or_among_three"] * 10 < 6 * d["group"] else "none-needed"
    return {"groups": groups, "rule": {"applies": applies, "min_labels": RULE_MIN_LABELS,
                                       "dictated_group": d["group"], "decision": decision}}


# --------------------------------------------------------------------------- #
# the command
# --------------------------------------------------------------------------- #

def _report(w: Any, error: SampleError, directory: Path) -> int:
    where = sample_path(directory)
    if error.kind == "missing":
        w.out(f"✗ the sample is missing: it is read from {where}")
    else:
        w.out(f"✗ the sample is {error.kind} ({error.detail}): it is read from {where}")
    return 1


def run(args: Any, w: Any) -> int:
    from .. import glm_read
    from . import finder as tfinder              # lazy: the finder imports this module
    from . import view as tview
    directory = w.state_dir or th.state_dir()
    try:
        sample = load_sample(directory)
    except SampleError as exc:
        return _report(w, exc, directory)
    index = tview._registry_index(w)
    if index is None:
        w.out("✗ the project registry cannot be read")
        return 1
    denied_names, denied_paths = tview._denied_sets(w)
    sample = [
        s for s in sample
        if not glm_read.is_denied(s.project, denied_names=denied_names,
                                  denied_paths=denied_paths, get=w.get)
    ]
    reading = bool(getattr(args, "read", False))
    keys = {f"{pk}/{s.session}" for s in sample
            for pk, (name, _p) in index.items() if name == s.project}
    token = f"{time.time_ns()}-{os.getpid()}"
    find_lines: List[str] = []
    if reading and not tfinder.settings(w.get).asks:
        w.out("✗ threads.find.asks is off: the instruction pass would not run, so nothing "
              "was read")
        return 1
    if reading:
        # the find summary is held back: eval's own verdict on the read comes first
        real_out, w.out = w.out, find_lines.append
        try:
            tfinder.find(SimpleNamespace(dry_run=False, project=None, max_calls=None,
                                         only_sessions=keys, run_token=token), w)
        finally:
            w.out = real_out
    try:
        cursor = tfinder.load_cursor(directory)
    except tfinder.CursorUnreadable:
        w.out("✗ the find cursor cannot be read")
        return 1
    try:
        finished = load_finished(directory)
    except (OSError, ValueError, RecursionError):
        w.out("✗ the kept finished instructions cannot be read")
        return 1
    reread: Optional[Set[str]] = None
    reasons: Dict[str, str] = {}
    if reading:
        reread = set()
        for key, entry in (cursor.get("sessions") or {}).items():
            if isinstance(entry, dict) and entry.get("run") == token:
                reread.add(key)
            elif isinstance(entry, dict) and entry.get("miss_run") == token:
                reasons[key] = f"missed: {entry.get('last_reason')}"
    try:
        result = compare(sample, directory, index, cursor, finished, reread, reasons)
    except th.LedgerUnreadable:
        w.out("✗ a ledger cannot be read; no figure is printed")
        return 1
    details = result.pop("_details")
    nothing_reread = reading and not (reread & keys)
    code = 1 if nothing_reread else 0
    links_mode = bool(getattr(args, "links", False))
    figures = link_figures(details) if links_mode else None
    if getattr(args, "json", False):
        payload = dict(figures, not_read=result["not_read"], not_kept=result["not_kept"]) \
            if links_mode else result
        if reading:
            payload = dict(payload, re_read=len(reread & keys))
        w.out(json.dumps(payload, indent=1, sort_keys=True))
        return code
    if nothing_reread:
        w.out("✗ no session of the sample was re-read by this run; every figure below "
              "comes from an EARLIER read")
    for line in find_lines:
        w.out(line)
    if find_lines and not nothing_reread:
        for line in find_lines:
            w.out(line)
    if links_mode:
        _print_links(w, figures, result)
    else:
        _print_recall(w, result)
    logger.info("threads eval: sessions=%d not_read=%d not_kept=%d labelled=%d found=%d "
                "missed=%d", len(result["sessions"]), result["not_read"],
                result["not_kept"], result["total"]["labelled"], result["total"]["found"],
                result["total"]["missed"])
    return code


def _notes(w: Any, result: Dict[str, Any]) -> None:
    if result["not_read"]:
        w.out(f"  not-read sessions: {result['not_read']} (run `set-threads eval --read`)")
    if result["not_kept"]:
        w.out(f"  not-kept sessions: {result['not_kept']}: read before they joined the "
              "sample, so their finished instructions were not kept; `set-threads eval "
              "--read` reads such sessions again")


def _print_recall(w: Any, result: Dict[str, Any]) -> None:
    now_rows = [r for r in result["sessions"] if not r.get("earlier")]
    old_rows = [r for r in result["sessions"] if r.get("earlier")]

    def show(row: Dict[str, Any]) -> None:
        head = f"session {row['session']} ({row['project']})"
        if row["state"] != "read":
            w.out(f"{head}: {row['state']} ({row['why']}); its labels are in no count")
            return
        w.out(f"{head}: labelled {row['labelled']} · found {row['found']} · missed "
              f"{len(row['missed'])}"
              + (f" ({', '.join(row['missed'])})" if row["missed"] else "")
              + f" · returned, not labelled {row['extra']}")
    for row in now_rows:
        show(row)
    if old_rows:
        w.out("from an EARLIER read, not re-read by this run:")
        for row in old_rows:
            w.out(f"  not re-read ({row['why']}):")
            show(row)
    t = result["total"]
    w.out(f"in all: labelled {t['labelled']} · found {t['found']} · missed {t['missed']}"
          f" · returned, not labelled {t['extra']}"
          + (f" (includes {len(old_rows)} session(s) from an earlier read)" if old_rows else ""))
    for kind in SAID_VALUES:
        g = t[kind]
        w.out(f"  {kind}: labelled {g['labelled']} · found {g['found']} · missed {g['missed']}")
    w.out(f"  of the found: {t['agree']} agree with the label's finished value · "
          f"{t['disagree']} disagree")
    _notes(w, result)


def _print_links(w: Any, figures: Dict[str, Any], result: Dict[str, Any]) -> None:
    for kind in ("dictated", "typed"):
        g = figures["groups"][kind]
        w.out(f"{kind}: group {g['group']} · not found {g['not_found']} · no record "
              f"{g['no_record']} · wrong project {g['wrong_project']} · not searched "
              f"{g['not_searched']} · first {g['first']} · among three (not first) "
              f"{g['among_three']} · no hit {g['no_hit']} · first or among three "
              f"{g['first_or_among_three']} of {g['group']}")
    rule = figures["rule"]
    state = f"applies; outcome: {rule['decision']}" if rule["applies"] else \
        f"too few to decide ({rule['dictated_group']} of {rule['min_labels']})"
    w.out("decision rule (D7): fewer than six in ten among three for dictated instructions "
          f"→ propose a semantic lane; {state}")
    _notes(w, result)
