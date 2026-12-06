#!/usr/bin/env python3
"""Aggregate-only scan of main session transcripts. Prints counts, never content.

A session counts as a PERSON's session when at least two prompts carry promptSource typed or
queued. The first version counted any two prompts, which let SDK-driven runs in (auto-answer
forks, headless verdicts): 584 "interactive" sessions with 159 cut off inside a tool call, where
the person-typed measure gives 236 and 14. Files touched in the last two hours may still be
running and are left out of the end-state count.
usage: thread_session_scan.py [days]
"""
import collections
import json
import os
import re
import sys
import time

ROOT = os.path.expanduser("~/.claude/projects")
DAYS = float(sys.argv[1]) if len(sys.argv) > 1 else 7
cut = time.time() - DAYS * 86400

NOISE = ("<task-notification", "<system-reminder", "<local-command", "[SYSTEM NOTIFICATION",
         "Caveat:", "<bash-", "<command-stdout")
HANDOFF_LOAD = re.compile(r"<command-name>/handoff</command-name>.*?<command-args>\s*([0-9a-f-]{4,})", re.S)
HANDOFF_PATH = re.compile(r"\.set/handoff/([0-9A-Za-z]+-[0-9A-Za-z]+)--")

stats = collections.Counter()
entry = collections.Counter()
psrc = collections.Counter()
tools = collections.Counter()
prompt_hist = collections.Counter()
raw_bytes = digest_bytes = 0
inter_raw = inter_digest = 0
per_session_digest = []
loaded_ids = set()
written_ids = set()
end_state = collections.Counter()

files = []
for d in os.scandir(ROOT):
    if not d.is_dir():
        continue
    for f in os.scandir(d.path):
        if f.name.endswith(".jsonl") and f.stat().st_mtime >= cut:
            files.append(f.path)

for path in files:
    size = os.path.getsize(path)
    raw_bytes += size
    n_prompts = 0
    n_typed = 0
    dig = 0
    ep = None
    last_role = None
    last_text = ""
    last_stop = None
    todo_open = None
    pending_tool = False
    asked = 0
    try:
        fh = open(path, "r", errors="replace")
    except OSError:
        continue
    with fh:
        for line in fh:
            if '"type":"user"' not in line and '"type":"assistant"' not in line:
                continue
            try:
                r = json.loads(line)
            except Exception:
                continue
            t = r.get("type")
            if t not in ("user", "assistant") or r.get("isSidechain"):
                continue
            ep = ep or r.get("entrypoint")
            m = r.get("message") or {}
            c = m.get("content")
            if t == "user":
                texts = []
                is_result = False
                if isinstance(c, str):
                    texts = [c]
                elif isinstance(c, list):
                    for b in c:
                        if not isinstance(b, dict):
                            continue
                        if b.get("type") == "tool_result":
                            is_result = True
                        elif b.get("type") == "text":
                            texts.append(b.get("text") or "")
                if is_result:
                    pending_tool = False
                    last_role = "tool_result"
                    continue
                txt = "\n".join(texts).strip()
                if not txt:
                    continue
                for mm in HANDOFF_LOAD.finditer(txt):
                    loaded_ids.add(mm.group(1))
                if txt.startswith(NOISE) and "<command-name>" not in txt:
                    continue
                psrc[str(r.get("promptSource"))] += 1
                n_prompts += 1
                if r.get("promptSource") in ("typed", "queued"):
                    n_typed += 1
                dig += len(txt.encode())
                last_role = "user"
            else:
                last_stop = m.get("stop_reason") or last_stop
                if isinstance(c, list):
                    for b in c:
                        if not isinstance(b, dict):
                            continue
                        if b.get("type") == "text":
                            tx = b.get("text") or ""
                            dig += len(tx.encode())
                            if tx.strip():
                                last_text = tx.strip()
                                last_role = "assistant"
                        elif b.get("type") == "tool_use":
                            name = b.get("name")
                            tools[name] += 1
                            pending_tool = True
                            last_role = "tool_use"
                            inp = b.get("input") or {}
                            if name == "TodoWrite":
                                todos = inp.get("todos") or []
                                todo_open = sum(1 for x in todos if x.get("status") != "completed")
                            elif name == "AskUserQuestion":
                                asked += 1
                            elif name == "Write":
                                mm = HANDOFF_PATH.search(str(inp.get("file_path") or ""))
                                if mm:
                                    written_ids.add(mm.group(1))
    digest_bytes += dig
    entry[str(ep)] += 1
    b = "0" if n_prompts == 0 else "1" if n_prompts == 1 else "2-5" if n_prompts <= 5 else "6-20" if n_prompts <= 20 else "21+"
    prompt_hist[b] += 1
    interactive = n_typed >= 2
    if interactive and os.path.getmtime(path) > time.time() - 7200:
        stats["maybe_live"] += 1
    if interactive:
        stats["interactive"] += 1
        inter_raw += size
        inter_digest += dig
        per_session_digest.append(dig)
        if todo_open:
            stats["ended_with_open_todos"] += 1
        if os.path.getmtime(path) > time.time() - 7200:
            end_state["touched in the last 2 h (not judged)"] += 1
        elif last_role == "tool_use" or pending_tool:
            end_state["mid-tool (cut off)"] += 1
        elif last_role == "user":
            end_state["user prompt unanswered"] += 1
        elif last_role == "tool_result":
            end_state["after tool result, no closing text"] += 1
        elif last_text.rstrip().endswith("?"):
            end_state["assistant ended on a question"] += 1
        else:
            end_state["assistant closing statement"] += 1

print(f"window: {DAYS} days   main transcripts: {len(files)}   raw: {raw_bytes/1e9:.2f} GB")
print("entrypoint:", dict(entry.most_common(8)))
print("promptSource:", dict(psrc.most_common(8)))
print("typed-prompt count per session:", dict(sorted(prompt_hist.items())))
print(f"person sessions (>=2 typed prompts): {stats['interactive']}  raw {inter_raw/1e9:.2f} GB  digest {inter_digest/1e6:.1f} MB "
      f"({100*inter_digest/max(inter_raw,1):.2f} % of raw)")
if per_session_digest:
    s = sorted(per_session_digest)
    print(f"digest per interactive session: median {s[len(s)//2]/1024:.1f} KB  p90 {s[int(len(s)*.9)]/1024:.1f} KB  max {s[-1]/1024:.0f} KB")
print("end state of interactive sessions:", dict(end_state.most_common()))
print("ended with open TodoWrite items:", stats["ended_with_open_todos"])
print("top tools:", [n for n, _ in tools.most_common(25)])
print(f"handoff ids written (Write to .set/handoff): {len(written_ids)}  loaded via /handoff <id>: {len(loaded_ids)}  "
      f"written and later loaded: {len(written_ids & loaded_ids)}")
