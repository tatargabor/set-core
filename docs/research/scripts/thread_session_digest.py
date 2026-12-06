#!/usr/bin/env python3
"""Reduce one session transcript to what a person said and what the agent concluded.
usage: digest.py <transcript.jsonl>   -> digest on stdout"""
import json, re, sys
NOISE = ("<task-notification", "<system-reminder", "<local-command", "[SYSTEM NOTIFICATION", "<bash-", "<command-stdout")
path = sys.argv[1]
out = []; files = set(); commits = []; first = last = None; n = 0; pending = None
dictation_calls = set()
turn_text = None
def flush():
    global turn_text
    if turn_text:
        out.append("AGENT (closing text of the turn): " + turn_text[-900:])
    turn_text = None
for line in open(path, errors="replace"):
    if '"type":"user"' not in line and '"type":"assistant"' not in line: continue
    try: r = json.loads(line)
    except Exception: continue
    if r.get("type") not in ("user", "assistant") or r.get("isSidechain"): continue
    ts = r.get("timestamp"); first = first or ts; last = ts or last
    c = (r.get("message") or {}).get("content")
    if r["type"] == "user":
        if isinstance(c, list) and any(isinstance(b, dict) and b.get("type") == "tool_result" for b in c):
            pending = None
            # A dictation reaches the session as the RESULT of a tool call, not as a typed prompt.
            for b in c:
                if isinstance(b, dict) and b.get("tool_use_id") in dictation_calls:
                    body = b.get("content")
                    body = body if isinstance(body, str) else "\n".join(
                        x.get("text") or "" for x in body or [] if isinstance(x, dict))
                    said = " ".join(l for l in body.splitlines() if l.strip() and not l.startswith("[set-copilot]"))
                    if said.strip():
                        flush(); n += 1
                        out.append(f"\n[{(ts or '')[:16]}] PERSON (dictated): " + said[:6000])
            continue
        txt = c if isinstance(c, str) else "\n".join(b.get("text") or "" for b in c if isinstance(b, dict) and b.get("type") == "text") if isinstance(c, list) else ""
        txt = txt.strip()
        if not txt or (txt.startswith(NOISE) and "<command-name>" not in txt): continue
        if txt.startswith("Base directory for this skill"): continue
        flush(); n += 1
        out.append(f"\n[{(ts or '')[:16]}] PERSON: " + re.sub(r"\s+", " ", txt)[:2500])
    elif isinstance(c, list):
        for b in c:
            if not isinstance(b, dict): continue
            if b.get("type") == "text" and (b.get("text") or "").strip():
                turn_text = re.sub(r"[ \t]+", " ", b["text"].strip())
            elif b.get("type") == "tool_use":
                pending = b.get("name"); inp = b.get("input") or {}
                if b.get("name") == "Bash" and "set-copilot stop --print" in str(inp.get("command")):
                    dictation_calls.add(b.get("id"))
                if b.get("name") in ("Write", "Edit") and inp.get("file_path"): files.add(inp["file_path"])
                # Anchor on command position: a script BODY that merely contains the words "git commit"
                # (a heredoc, a grep pattern) was counted as a commit by the first version.
                if b.get("name") == "Bash" and re.search(r"(?:^|[;&|(]\s*|\n\s*)git(?: -C \S+)? commit\b", str(inp.get("command"))):
                    m = re.search(r"-m\s+\"?\$?\(?(?:cat <<'?EOF'?\n)?([^\n\"]{5,120})", str(inp.get("command")))
                    commits.append(m.group(1) if m else "(commit, subject not parsed)")
flush()
print(f"SESSION {first} .. {last}   person prompts: {n}   ended: {'CUT OFF inside tool ' + pending if pending else 'after agent text'}")
print("FILES WRITTEN/EDITED:", ", ".join(sorted(files)[:60]) or "none")
print("COMMITS MADE:", " | ".join(commits[:40]) or "none")
print("\n".join(out))
