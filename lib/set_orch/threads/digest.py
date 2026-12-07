"""The session digest: what a script keeps of a transcript before a model reads it.

OpenSpec change: thread-ledger-find. A person-driven session reduces to the person's
prompts (typed, queued and dictated), the closing text of each agent turn, the paths
of files written or edited, the subjects of commits made and how the session ended —
about 0.7 % of the transcript's size (measured, docs/research/unfinished-threads).
Subagent records, tool input and tool output are left out; the ONLY tool output kept
is the text a dictation stop hands over, which arrives as a tool_result.

A commit is counted only when ``git commit`` stands at COMMAND position (the start of
the command, after ``;``, ``&``, ``|``, ``(`` or a newline) — a heredoc body or a
quoted string that merely contains the words is not a commit, and the wrong input is
a test fixture.

The digest text is the only thing a model ever sees, and it is capped twice: per item
(a pasted document cannot fill the digest) and as a whole (``threads.find.digest_chars``).
Ported from docs/research/scripts/thread_session_digest.py with the decisions of the
change applied (no NOISE-prefix heuristic; promptSource decides).
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Sequence

logger = logging.getLogger(__name__)

#: The whole-digest character budget (``threads.find.digest_chars``).
DEFAULT_DIGEST_CHARS = 48000

#: The command whose result carries a dictated text (``threads.find.dictation_markers``).
DEFAULT_MARKERS: Sequence[str] = ("set-copilot stop --print",)

#: Command position: the start of the command, after ``;``, ``&``, ``|``, ``(`` or at
#: the start of a line, after ``then`` / ``do`` / ``else`` as whole words followed by
#: whitespace, or after one or more leading ``NAME=value`` assignments.
# ``then`` / ``do`` / ``else`` count only right after a separator or a line start: as a
# free-standing word anywhere (``echo to do git commit``) they are prose, not shell.
_POS = (r"(?:^|[;&|(]|\n)\s*(?:(?:then|do|else)\s+)?"
        r"(?:[A-Za-z_][A-Za-z0-9_]*=\S+\s+)*")

#: Generic git options before the verb (``-c k=v``, ``-C path``, ``--flag``, and
#: combinations of them); an option may take one argument. The argument may not
#: START with ``-``: with it, an argument and the next option would be ambiguous and
#: the star-quantified group could backtrack exponentially on a hostile command.
# Only the options known to TAKE an argument consume one (``-C path``, ``-c k=v``,
# ``--git-dir x`` / ``--git-dir=x`` …); any other option is a flag. The first version let
# every option take the next word, so ``git --no-pager log commit`` read as a commit — a
# false commit tells the model the work was finished.
_GIT_OPTS = (r"(?:\s+(?:-[Cc]\s+\S+"
             r"|--(?:git-dir|work-tree|namespace|exec-path)(?:=\S+|\s+\S+)"
             r"|--[\w-]+(?:=\S+)?"
             r"|-[A-Za-z]))*")

#: ``git commit`` at command position — and the word ``commit`` followed by whitespace
#: or the end, so ``git commit-tree`` and ``git commit-graph`` are not commits. A
#: heredoc body or a quoted string that merely CONTAINS the words does not match —
#: :func:`blank_quotes` sees to the quoted case, :func:`strip_heredocs` to the heredoc
#: one. KNOWN BLINDNESS: ``bash -c 'git commit …'`` stays unrecognised — the quoted
#: argument is blanked, and a commit hidden behind an inner shell is not counted.
COMMIT_AT = re.compile(_POS + r"git" + _GIT_OPTS + r"\s+commit(?=\s|$)")

#: Where the commit's own command ends: the first separator after it, looked for in the
#: quote-blanked copy so a separator inside the message does not count.
_SEGMENT_END = re.compile(r"[;&|\n]")

#: The subject after ``-m`` — quoted or bare, cut as the prototype cut it.
SUBJECT = re.compile(r"""-m\s+["']?([^\n"']{5,120})""")

#: ``-m "$(cat <<'TAG'`` — the subject is the heredoc BODY, not the command text.
SUBJECT_HEREDOC = re.compile(
    r"""-m\s*["']?\$\(cat\s+<<-?\s*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\1""")

#: A heredoc opener: ``<<TAG``, ``<<-TAG``, ``<<'TAG'``, ``<<"TAG"`` — never ``<<<``,
#: which is a here-string: the third ``<`` blocks the match from either side.
HEREDOC_START = re.compile(r"(?<!<)<<(?!<)-?\s*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\1")


def strip_heredocs(command: str) -> str:
    """Remove heredoc BODIES before the commit pattern looks at a command.

    A small reimplementation of the rule bin/set-hook-leakscan carries (B-203): only
    the BODY lines go, the line that OPENS the heredoc stays a command line, and
    several heredocs opened on one line are read in order, one body each.
    """
    out: List[str] = []
    pending: List[str] = []
    for line in command.split("\n"):
        if pending:
            if line.strip() == pending[0]:
                pending.pop(0)
            continue
        markers = list(HEREDOC_START.finditer(line))
        if markers:
            pending = [m.group(2) for m in markers]
            for m in reversed(markers):
                line = line[:m.start()] + line[m.end():]
        out.append(line)
    return "\n".join(out)


def blank_quotes(command: str) -> str:
    """Quoted spans replaced by a same-length filler of ``_``, structure kept: the
    copy the commit pattern is matched against, so a ``;`` or a newline INSIDE a
    quoted string is not a separator and the words ``git commit`` inside quotes are
    not a command. The filler is ``_`` and never a space: a space is itself a
    separator, and ``git -C "path" commit`` blanked with spaces stopped matching
    ``-C <path>``. A ``#`` at the start of a word, outside quotes, starts a comment
    that runs to the end of the line — decided BEFORE the quote toggle, so an
    apostrophe inside a comment cannot flip the quote state. The unquoted original
    stays the source of the subject (:func:`_commit_subject`)."""
    out: List[str] = []
    in_single = in_double = False
    i = 0
    n = len(command)
    while i < n:
        c = command[i]
        if c == "\\" and not in_single and i + 1 < n:
            # a backslash (outside single quotes) makes the next character
            # non-special: `\"` does not close or open a double-quoted span
            out.append("_" if in_double else c)
            out.append("_" if in_double else command[i + 1])
            i += 2
            continue
        if c == "#" and not in_single and not in_double \
                and (i == 0 or command[i - 1] in " \t\n;&|("):
            # A shell comment: everything up to the end of the line is blanked with
            # the same `_` filler, quotes inside it included.
            while i < n and command[i] != "\n":
                out.append("_")
                i += 1
            continue
        if c == "'" and not in_double:
            in_single = not in_single
            out.append("_")
        elif c == '"' and not in_single:
            in_double = not in_double
            out.append("_")
        else:
            out.append("_" if (in_single or in_double) else c)
        i += 1
    return "".join(out)


def _commit_subject(command: str, stripped: str, commit_end: int) -> Optional[str]:
    """The subject of a commit command: the first non-empty line of the heredoc body
    when ``-m`` takes a ``$(cat <<'TAG' … )`` (cut at 120), else the ``-m`` argument.
    ``command`` is the ORIGINAL, heredoc bodies intact — the commit-position test runs
    on the heredoc-stripped, quote-blanked copy, which no longer holds the body. The
    plain ``-m`` is searched in ``stripped`` only FROM ``commit_end`` — the end of the
    matched ``git … commit`` — so a ``-m`` belonging to an earlier command in the same
    line (``grep -m 5 x; git commit -m "s"``) is never read as the subject."""
    m = SUBJECT_HEREDOC.search(command)
    if m is not None:
        for line in command[m.end():].split("\n")[1:]:
            if line.strip() == m.group(2):
                break
            if line.strip():
                return line.strip()[:120]
        return None
    # ... and only up to the END of the commit's own command: a ``-m`` of a LATER command
    # (``git commit -F f && git tag -m "release"``) is not this commit's subject.
    cut = _SEGMENT_END.search(blank_quotes(stripped), commit_end)
    match = SUBJECT.search(stripped, commit_end, cut.start() if cut else len(stripped))
    return match.group(1) if match else None


@dataclass
class Digest:
    """One session's digest. ``text`` is what a model sees; the counts are for the
    run summary, and the timestamps delimit the session (raw ISO strings)."""
    text: str
    typed_prompts: int
    dictated: int
    first_ts: Optional[str]
    last_ts: Optional[str]
    ended: str


def _collapse(text: str) -> str:
    return " ".join(str(text).split())


def _result_body(block: dict) -> str:
    body = block.get("content")
    if isinstance(body, str):
        return body
    if isinstance(body, list):
        return "\n".join(str(b.get("text") or "") for b in body if isinstance(b, dict))
    return ""


def _cap_items(items: List[str], budget: int) -> str:
    """The item lines under a character budget: the header lines are kept whole (the
    caller adds them), the first fifth and the last four fifths of the item budget of
    the item list are kept, with one ``[... N items left out ...]`` line between."""
    head_budget = max(0, (budget - 40) // 5)     # 40 reserved for the marker line
    tail_budget = max(0, budget - 40 - head_budget)
    head: List[str] = []
    used = 0
    i = 0
    while i < len(items) and used + len(items[i]) + 1 <= head_budget:
        head.append(items[i])
        used += len(items[i]) + 1
        i += 1
    tail: List[str] = []
    used = 0
    j = len(items)
    while j > i and used + len(items[j - 1]) + 1 <= tail_budget:
        tail.insert(0, items[j - 1])
        used += len(items[j - 1]) + 1
        j -= 1
    if j <= i:
        return "\n".join(items)
    return "\n".join(head + [f"[... {j - i} items left out ...]"] + tail)


def build_digest(path: Path, dictation_markers: Sequence[str] = DEFAULT_MARKERS,
                 digest_chars: int = DEFAULT_DIGEST_CHARS) -> Optional[Digest]:
    """Reduce one transcript to a :class:`Digest`, reading it line by line (the whole
    file is never json-loaded). Returns None when the session has no typed or queued
    prompt and no dictation — an ``sdk``-only transcript builds no digest. Raises
    OSError when the file cannot be opened or read."""
    markers = tuple(m for m in (dictation_markers or DEFAULT_MARKERS) if m)
    items: List[str] = []
    files: List[str] = []
    commits: List[str] = []
    first: Optional[str] = None
    last: Optional[str] = None
    typed = 0
    dictated = 0
    turn_text: Optional[str] = None
    pending: Optional[str] = None
    dictation_calls: set = set()

    def flush() -> None:
        nonlocal turn_text
        if turn_text:
            items.append("AGENT (closing text of the turn): " + turn_text[-900:])
        turn_text = None

    with open(path, "r", errors="replace") as handle:
        for line in handle:
            if '"type"' not in line:
                continue
            try:
                record = json.loads(line)
            except ValueError:
                continue                     # a torn line is skipped, never fatal
            if record.get("type") not in ("user", "assistant") or record.get("isSidechain"):
                continue
            ts = record.get("timestamp")
            if ts:
                first = first or str(ts)
                last = str(ts)
            content = (record.get("message") or {}).get("content")
            if record["type"] == "user":
                if isinstance(content, list) and any(
                        isinstance(b, dict) and b.get("type") == "tool_result"
                        for b in content):
                    pending = None
                    for block in content:
                        # A dictation reaches the session as the RESULT of a tool call,
                        # not as a typed prompt — the first prototype dropped every one.
                        if isinstance(block, dict) and block.get("tool_use_id") in dictation_calls:
                            said = " ".join(
                                l for l in _result_body(block).splitlines()
                                if l.strip() and not l.startswith("["))
                            said = _collapse(said)
                            if said:
                                flush()
                                dictated += 1
                                items.append(f"[{str(ts or '')[:16]}] PERSON (dictated): "
                                             + said[:6000])
                    continue
                if record.get("promptSource") in ("typed", "queued"):
                    text = content if isinstance(content, str) else (
                        "\n".join(str(b.get("text") or "") for b in content
                                  if isinstance(b, dict) and b.get("type") == "text")
                        if isinstance(content, list) else "")
                    text = _collapse(text)
                    if text:
                        flush()
                        pending = None      # the person came back: the turn ended
                        typed += 1
                        items.append(f"[{str(ts or '')[:16]}] PERSON: " + text[:2500])
                continue
            if isinstance(content, list):
                for block in content:
                    if not isinstance(block, dict):
                        continue
                    if block.get("type") == "text" and str(block.get("text") or "").strip():
                        turn_text = _collapse(str(block["text"]))
                    elif block.get("type") == "tool_use":
                        pending = str(block.get("name") or "")
                        name = block.get("name")
                        tool_input = block.get("input") or {}
                        if name == "Bash":
                            command = str(tool_input.get("command") or "")
                            if any(marker in command for marker in markers):
                                dictation_calls.add(block.get("id"))
                            stripped = strip_heredocs(command)
                            commit_match = COMMIT_AT.search(blank_quotes(stripped))
                            if commit_match:
                                subject = _commit_subject(command, stripped,
                                                          commit_match.end())
                                commits.append(subject if subject
                                               else "(commit, subject not parsed)")
                        if name in ("Write", "Edit") and tool_input.get("file_path"):
                            files.append(str(tool_input["file_path"]))
    flush()
    if not typed and not dictated:
        return None
    ended = f"cut off inside tool {pending}" if pending else "after agent text"
    header = [
        f"SESSION {first} .. {last}   person prompts: {typed}   ended: {ended}",
        "FILES WRITTEN/EDITED: "
        # collapsed: a path or a subject with a line break must not start a digest
        # line of its own (a line that begins `PERSON:` would read as the person's)
        + (", ".join(_collapse(f)[:200] for f in sorted(set(files))[:60]) or "none"),
        # a subject is already capped at 120 by _commit_subject — no second cut here
        "COMMITS MADE: " + (" | ".join(_collapse(c) for c in commits[:40]) or "none"),
    ]
    body_budget = digest_chars - sum(len(h) + 1 for h in header) - 1
    if len("\n".join(items)) <= max(0, body_budget):
        text = "\n".join(header) + "\n" + "\n".join(items)
    else:
        text = "\n".join(header) + "\n" + _cap_items(items, max(0, body_budget))
    return Digest(text=text, typed_prompts=typed, dictated=dictated,
                  first_ts=first, last_ts=last, ended=ended)
