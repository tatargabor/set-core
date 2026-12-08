#!/usr/bin/env python3
"""The size a fresh or a cleared session starts at.

Reads the first main-thread answer of every session transcript modified in the last N days
and prints the spread of its input side (input + cache write + cache read tokens), apart for
sessions whose start reloaded a handoff (the mark of an automatic clear). Counts only: no
session id, no project name, no text. The first group also holds headless runs.

    python3 docs/research/scripts/fresh_first_request_scan.py <days>
"""
import os, sys, json, time
root = os.path.expanduser("~/.claude/projects"); since = time.time() - float(sys.argv[1]) * 86400
vals = []; hand = []
for folder, _d, files in os.walk(root):
    if os.sep + "subagents" in folder: continue
    for name in files:
        if not name.endswith(".jsonl") or name.startswith("agent-"): continue
        p = os.path.join(folder, name)
        try:
            if os.path.getmtime(p) < since: continue
            reloaded = False
            with open(p, encoding="utf-8", errors="replace") as h:
                for n, line in enumerate(h):
                    if n > 400: break
                    if not reloaded and "handoff reloaded" in line: reloaded = True
                    if '"usage"' in line and '"assistant"' in line:
                        try: e = json.loads(line)
                        except ValueError: continue
                        if e.get("type") != "assistant" or e.get("isSidechain"): continue
                        u = (e.get("message") or {}).get("usage") or {}
                        v = sum(int(u.get(k) or 0) for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
                        if v: (hand if reloaded else vals).append(v)
                        break
        except OSError: pass
def q(a, s): return a[min(len(a) - 1, int(len(a) * s))]
for label, a in (("no handoff reload before the first answer", sorted(vals)), ("handoff reloaded (after a clear)", sorted(hand))):
    if a: print(f"{label}: n {len(a)} · p10 {q(a,.1)} · median {q(a,.5)} · p90 {q(a,.9)} · at or under 60000: {sum(1 for v in a if v <= 60000)}")
    else: print(f"{label}: none")
