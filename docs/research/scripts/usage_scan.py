#!/usr/bin/env python3
"""Scan Claude Code transcripts: one row per unique request (requestId, or message.id where a provider sends none), with trigger and tool names.

usage: usage_scan.py <hours> <out.jsonl>
"""
import glob
import json
import os
import re
import sys
import time

hours = float(sys.argv[1])
out_path = sys.argv[2]
root = os.path.expanduser("~/.claude/projects")
cutoff = time.time() - hours * 3600
files = [f for f in glob.glob(root + "/**/*.jsonl", recursive=True) if os.path.getmtime(f) >= cutoff]
SUM = re.compile(r"<summary>(.*?)</summary>", re.S)


def classify_notif(s):
    m = SUM.search(s)
    summ = m.group(1).strip() if m else ""
    low = summ.lower()
    if low.startswith("monitor event"):
        kind = "notif-monitor"
    elif low.startswith("background command"):
        kind = "notif-bgcmd"
    elif low.startswith("agent") or "<task-id>a" in s[:80]:
        kind = "notif-agent"
    else:
        kind = "notif-other"
    return kind, summ[:200]


def trigger_of(rec):
    t = rec.get("type")
    if t == "user":
        c = (rec.get("message") or {}).get("content")
        if isinstance(c, list):
            kinds = {b.get("type") for b in c if isinstance(b, dict)}
            if "tool_result" in kinds:
                return "tool_result", ""
            c = " ".join(b.get("text", "") for b in c if isinstance(b, dict) and b.get("type") == "text")
        if isinstance(c, str):
            s = c.lstrip()
            if "task-notification" in s[:800]:
                return classify_notif(s)
            if s.startswith("<command-") or s.startswith("<local-command"):
                return "command", s[:200]
            return "typed", s[:300]
    if t == "attachment":
        a = rec.get("attachment") or {}
        at = a.get("type", "?")
        if at == "queued_command":
            p = str(a.get("prompt", ""))
            if "task-notification" in p[:800]:
                return classify_notif(p)
            return "queued", p[:300]
        if at == "hook_blocking_error":
            return "stop-hook", str(a.get("blockingError", ""))[:300]
        return None
    if t == "system" and rec.get("subtype") == "compact_boundary":
        return "compact", ""
    return None


seen = {}
for f in files:
    rel = os.path.relpath(f, root)
    parts = rel.split(os.sep)
    is_sub = "subagents" in parts
    last_trigger = (None, "")
    first_typed = None
    try:
        fh = open(f, "r", errors="replace")
    except OSError:
        continue
    with fh:
        for line in fh:
            if '"type"' not in line:
                continue
            try:
                rec = json.loads(line)
            except Exception:
                continue
            if rec.get("type") == "assistant":
                msg = rec.get("message") or {}
                u = msg.get("usage")
                # GLM records carry message.id and no requestId: keying on requestId alone counted
                # none of them (B-340).
                rid = rec.get("requestId") or (rec.get("message") or {}).get("id")
                if not u or not rid:
                    continue
                tools = []
                for b in msg.get("content") or []:
                    if isinstance(b, dict) and b.get("type") == "tool_use":
                        name = b.get("name", "?")
                        inp = b.get("input") or {}
                        if name == "Bash":
                            tools.append("Bash:" + str(inp.get("command", ""))[:120].replace("\n", " "))
                        elif name in ("Agent", "Task"):
                            tools.append("Agent:" + str(inp.get("subagent_type", "")) + ":" + str(inp.get("model", "")))
                        elif name == "Skill":
                            tools.append("Skill:" + str(inp.get("skill", "")))
                        else:
                            tools.append(name)
                prev = seen.get(rid)
                if prev is not None:
                    prev["tools"].extend(tools)
                    prev["out"] = max(prev["out"], u.get("output_tokens", 0) or 0)
                    continue
                cc = u.get("cache_creation") or {}
                seen[rid] = {
                    "rid": rid,
                    "ts": rec.get("timestamp"),
                    "file": rel,
                    "project": parts[0],
                    "sub": is_sub,
                    "model": msg.get("model"),
                    "in": u.get("input_tokens", 0) or 0,
                    "cr": u.get("cache_read_input_tokens", 0) or 0,
                    "cw": u.get("cache_creation_input_tokens", 0) or 0,
                    "cw5": cc.get("ephemeral_5m_input_tokens", 0) or 0,
                    "cw1h": cc.get("ephemeral_1h_input_tokens", 0) or 0,
                    "out": u.get("output_tokens", 0) or 0,
                    "effort": rec.get("effort"),
                    "entry": rec.get("entrypoint"),
                    "trig": last_trigger[0],
                    "trig_txt": last_trigger[1],
                    "first_typed": first_typed,
                    "tools": tools,
                }
                last_trigger = ("cont", "")
            else:
                tr = trigger_of(rec)
                if tr:
                    last_trigger = tr
                    if tr[0] in ("typed", "command", "queued") and first_typed is None:
                        first_typed = tr[1]

with open(out_path, "w") as o:
    for r in seen.values():
        if r["ts"]:
            o.write(json.dumps(r) + "\n")
print(f"files={len(files)} requests={len(seen)}")
