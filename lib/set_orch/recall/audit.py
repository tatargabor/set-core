"""`set-recall audit`: the B-313 measurement as a command (recall-delivery, design D10).

It scans this machine's Claude Code transcripts (`<claude dir>/projects/*/*.jsonl`) modified in
the window, and counts over interactive sessions (`entrypoint: cli`):

- owner turns that match the correction patterns (the same matcher the hook uses);
- agent turns that hand a step to the owner (the guard's handback shape);
- sessions that searched the knowledge base (MCP `kb_search`/`kb_get`, or the `set-kb` CLI);
- sessions that read a native memory file.

The exclusions are the measured ones. Without them, "already have" matched 222 compaction
summaries out of 242 hits. Excluded: compaction summaries, artifact text, harness and relay
notices, and agent briefs.

It prints counts only. Transcript text is consumer content, so excerpts appear only with
`--show`, on the terminal, and never in a file.
"""
from __future__ import annotations

import glob
import json
import logging
import os
import re
import time
from dataclasses import asdict, dataclass, field
from multiprocessing import Pool
from typing import Dict, List, Optional

from . import capabilities as cm
from . import candidates as cd
from . import hooks

logger = logging.getLogger(__name__)

BRIEF_PREFIXES = ("this session is being continued", "you are ", "read the file", "read your bus inbox",
                  "read the whole brief", "diff ", "# ")
EXCERPT = 300
_ROW = re.compile(r'"type":\s*"(user|assistant)"')


def projects_dir() -> str:
    base = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")
    return os.path.join(base, "projects")


def is_owner_turn(text: str) -> bool:
    t = (text or "").lstrip()
    low = t.lower()
    return (hooks.is_owner_prompt(t) and not low.startswith(BRIEF_PREFIXES)
            and "<artifact-content" not in low and "caveat:" not in low[:20])


@dataclass
class SessionStat:
    project: str
    interactive: bool = False
    owner_turns: int = 0
    corrections: int = 0
    handbacks: int = 0
    kb: bool = False
    memory_read: bool = False
    would_fire: Dict[str, int] = field(default_factory=dict)
    excerpts: List[dict] = field(default_factory=list)


_CAPS: List[cm.Capability] = []
_SHOW = False


def _init(caps: List[dict], show: bool, names: Optional[Dict[str, str]] = None) -> None:
    global _CAPS, _SHOW, _SLUG_TO_NAME
    _CAPS = [cm.Capability(**c) for c in caps]
    _SHOW = show
    _SLUG_TO_NAME = dict(names or {})


def _text_blocks(content) -> tuple:
    if isinstance(content, str):
        return content, False
    parts, tool_result = [], False
    for b in content or []:
        if isinstance(b, dict):
            if b.get("type") == "text":
                parts.append(b.get("text", ""))
            elif b.get("type") == "tool_result":
                tool_result = True
    return "\n".join(parts), tool_result


_SLUG_TO_NAME: Dict[str, str] = {}


def slug_names() -> Dict[str, str]:
    """Transcript directory slug → registry name, so a `projects:`-scoped entry replays the way
    the live guard sees it (the live hook resolves the registry name from its cwd)."""
    out: Dict[str, str] = {}
    try:
        from set_kb.lifecycle import registry_path

        reg = json.loads(open(registry_path(None), encoding="utf-8").read()).get("projects") or {}
    except (OSError, ValueError, ImportError):
        return out
    for name, entry in reg.items():
        p = os.path.realpath(os.path.expanduser(str((entry or {}).get("path") or "")))
        if p:
            out[re.sub(r"[^A-Za-z0-9]", "-", p)] = name
    return out


def scan_file(path: str) -> SessionStat:
    slug = os.path.basename(os.path.dirname(path))
    st = SessionStat(project=_SLUG_TO_NAME.get(slug, slug))
    last_agent = ""

    def close_turn(text: str) -> None:
        if not text:
            return
        if hooks.is_handback(text):
            st.handbacks += 1
        for c in hooks.would_fire(text, _CAPS, st.project) if _CAPS else []:
            st.would_fire[c.need] = st.would_fire.get(c.need, 0) + 1
            if _SHOW:
                st.excerpts.append({"kind": "would-fire", "entry": c.need, "text": text[-hooks.TAIL:]})

    try:
        fh = open(path, encoding="utf-8", errors="replace")
    except OSError:
        return st
    with fh:
        for line in fh:
            if not _ROW.search(line):
                continue
            try:
                o = json.loads(line)
            except ValueError:
                continue
            if o.get("entrypoint") == "cli":
                st.interactive = True
            msg = o.get("message") if isinstance(o.get("message"), dict) else {}
            if o.get("type") == "assistant":
                texts = []
                for b in msg.get("content") or []:
                    if not isinstance(b, dict):
                        continue
                    if b.get("type") == "text":
                        texts.append(b.get("text", ""))
                    elif b.get("type") == "tool_use":
                        name, inp = str(b.get("name", "")), b.get("input") or {}
                        if "kb_search" in name or "kb_get" in name or (
                                name == "Bash" and re.search(r"\bset-kb\b", str(inp.get("command", "")))):
                            st.kb = True
                        fp = str(inp.get("file_path", "")) + " " + str(inp.get("command", ""))
                        if "/.claude/projects/" in fp and "/memory/" in fp:
                            st.memory_read = True
                if texts:
                    last_agent = "\n".join(texts)
                continue
            if o.get("isMeta") or o.get("isSidechain"):
                continue
            text, tool_result = _text_blocks(msg.get("content"))
            if tool_result or not text.strip():
                continue
            close_turn(last_agent)
            last_agent = ""
            if not is_owner_turn(text):
                continue
            st.owner_turns += 1
            pat = cd.is_correction(text)
            if pat:
                st.corrections += 1
                if _SHOW:
                    st.excerpts.append({"kind": "correction", "pattern": pat, "text": text[:EXCERPT]})
    close_turn(last_agent)
    return st


def run(days: int = 21, caps: Optional[List[cm.Capability]] = None, show: bool = False,
        workers: Optional[int] = None, root: Optional[str] = None) -> dict:
    cutoff = time.time() - days * 86400
    files = [f for f in glob.glob(os.path.join(root or projects_dir(), "*", "*.jsonl"))
             if os.path.getmtime(f) >= cutoff]
    capd = [{k: v for k, v in asdict(c).items()} for c in (caps or [])]
    n = workers or max(1, min(4, (os.cpu_count() or 2) // 2))
    names = slug_names()
    if n == 1 or len(files) < 20:
        _init(capd, show, names)
        stats = [scan_file(f) for f in files]
    else:
        with Pool(n, initializer=_init, initargs=(capd, show, names)) as p:
            stats = p.map(scan_file, files, chunksize=16)
    inter = [s for s in stats if s.interactive]
    wf: Dict[str, int] = {}
    for s in inter:
        for k, v in s.would_fire.items():
            wf[k] = wf.get(k, 0) + v
    result = {
        "days": days, "transcripts": len(files), "interactive_sessions": len(inter),
        "owner_turns": sum(s.owner_turns for s in inter),
        "corrections": sum(s.corrections for s in inter),
        "sessions_with_correction": sum(1 for s in inter if s.corrections),
        "handback_turns": sum(s.handbacks for s in inter),
        "sessions_with_kb_search": sum(1 for s in inter if s.kb),
        "sessions_with_memory_read": sum(1 for s in inter if s.memory_read),
        "guard_would_fire": wf,
    }
    if show:
        result["excerpts"] = [dict(e, project=s.project) for s in inter for e in s.excerpts]
    logger.info("recall audit: %d transcripts, %d interactive, %d corrections", len(files), len(inter),
                result["corrections"])
    return result


def format_text(r: dict) -> str:
    n = max(r["interactive_sessions"], 1)
    pct = lambda k: f"{r[k]} ({100 * r[k] / n:.1f}%)"  # noqa: E731
    lines = [
        f"recall audit — last {r['days']} days: {r['transcripts']} transcripts, "
        f"{r['interactive_sessions']} interactive sessions, {r['owner_turns']} owner turns",
        f"  owner corrections toward existing automation: {r['corrections']} "
        f"in {pct('sessions_with_correction')} sessions",
        f"  agent turns handing a step to the owner:      {r['handback_turns']}",
        f"  sessions that searched the knowledge base:    {pct('sessions_with_kb_search')}",
        f"  sessions that read a native memory file:      {pct('sessions_with_memory_read')}",
    ]
    if "guard_would_fire" in r and r.get("replayed"):
        total = sum(r["guard_would_fire"].values())
        lines.append(f"  handback guard replay: would fire {total} time(s)")
        for k, v in sorted(r["guard_would_fire"].items(), key=lambda kv: -kv[1]):
            lines.append(f"    {v:5d}  {k}")
    for e in r.get("excerpts") or []:
        tag = e["kind"] + (f" [{e.get('entry') or e.get('pattern')}]")
        lines.append(f"\n--- {e['project']} · {tag}\n{e['text']}")
    return "\n".join(lines)
