#!/usr/bin/env python3
"""Second pass: count a handoff as taken up when its HEADER ('HANDOFF: ... ID: <id>') enters
another session by any carrier (Read result, /handoff, SessionStart injection)."""
import collections, json, os, re, sys, time, datetime
ROOT = os.path.expanduser("~/.claude/projects")
cut = time.time() - 31 * 86400
PATH = re.compile(r"\.set/handoff/(\d{4}-[0-9a-f]{4})--")
HDR = re.compile(r"HANDOFF: [^\n\\]{0,200}?ID: (\d{4}-[0-9a-f]{4})")
writers = collections.defaultdict(set); seen = collections.defaultdict(set)
carrier = collections.defaultdict(collections.Counter); first = {}
for d in os.scandir(ROOT):
    if not d.is_dir(): continue
    for f in os.scandir(d.path):
        if not f.name.endswith(".jsonl") or f.stat().st_mtime < cut: continue
        with open(f.path, "r", errors="replace") as fh:
            for line in fh:
                if "andoff" not in line: continue
                is_asst = '"type":"assistant"' in line[:400] or line.startswith('{"type":"assistant"')
                try: r = json.loads(line)
                except Exception: continue
                t = r.get("type")
                if r.get("isSidechain"): continue
                if t == "assistant":
                    c = (r.get("message") or {}).get("content")
                    if isinstance(c, list):
                        for b in c:
                            if isinstance(b, dict) and b.get("type") == "tool_use" and b.get("name") in ("Write", "Edit"):
                                mm = PATH.search(str((b.get("input") or {}).get("file_path") or ""))
                                if mm:
                                    writers[mm.group(1)].add(f.name); first.setdefault(mm.group(1), r.get("timestamp"))
                    continue
                if t in ("user", "attachment"):
                    for mm in HDR.finditer(line):
                        seen[mm.group(1)].add(f.name); carrier[mm.group(1)][t] += 1
ids = set(writers); now = time.time()
picked = 0; age = collections.Counter(); car = collections.Counter()
for h in ids:
    others = seen[h] - writers[h]
    if others:
        picked += 1
    else:
        try: a = (now - datetime.datetime.fromisoformat(first[h].replace("Z", "+00:00")).timestamp()) / 86400
        except Exception: a = -1
        age["<1d" if 0 <= a < 1 else "1-3d" if a < 3 else "3-7d" if a < 7 else "7-14d" if a < 14 else "14d+"] += 1
for h in ids:
    for k, v in carrier[h].items(): car[k] += 1
print(f"ids written: {len(ids)}  header entered another session: {picked}  never: {len(ids)-picked}  by age: {dict(age)}")
print("carrier (ids with a header hit per record type, writer sessions included):", dict(car))
