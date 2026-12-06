#!/usr/bin/env python3
"""First-call context of main sessions over N days, by start class, project and day."""
import glob, json, os, sys, time, collections, statistics
days = float(sys.argv[1])
root = os.path.expanduser("~/.claude/projects")
cutoff = time.time() - days * 86400
out = []
for f in glob.glob(root + "/*/*.jsonl"):
    if os.path.getmtime(f) < cutoff:
        continue
    first_typed = None
    with open(f, errors="replace") as fh:
        for n, line in enumerate(fh):
            if n > 400:
                break
            try:
                rec = json.loads(line)
            except Exception:
                continue
            t = rec.get("type")
            if t == "user" and first_typed is None:
                c = (rec.get("message") or {}).get("content")
                if isinstance(c, list):
                    c = " ".join(b.get("text", "") for b in c if isinstance(b, dict) and b.get("type") == "text")
                if isinstance(c, str):
                    first_typed = c.lstrip()[:80]
            if t == "assistant":
                u = (rec.get("message") or {}).get("usage")
                if not u or rec.get("entrypoint") != "cli":
                    break
                ctx = (u.get("input_tokens") or 0) + (u.get("cache_read_input_tokens") or 0) + (u.get("cache_creation_input_tokens") or 0)
                ft = first_typed or ""
                k = "desk" if ft.startswith("You were started as this project's desk") else "worker" if ft.startswith("You were started by another agent") else "command" if ft.startswith("<") else "typed"
                out.append((rec.get("timestamp", "")[:10], os.path.basename(os.path.dirname(f)), k, ctx, (rec.get("message") or {}).get("model")))
                break
print("sessions", len(out))
by = collections.defaultdict(list)
for d, p, k, ctx, m in out:
    by[(k, d)].append(ctx)
for k in ("desk", "worker", "command", "typed"):
    print(k)
    for (kk, d), v in sorted(by.items()):
        if kk == k and len(v) >= 3:
            print(f"  {d}  n={len(v):3d}  median={statistics.median(v)/1e3:6.1f}k  p25={sorted(v)[len(v)//4]/1e3:6.1f}k  min={min(v)/1e3:6.1f}k")
byp = collections.defaultdict(list)
for d, p, k, ctx, m in out:
    if k in ("desk", "worker") and d >= sys.argv[2]:
        byp[p].append(ctx)
print("desk+worker first-call context by project since", sys.argv[2])
for p, v in sorted(byp.items(), key=lambda x: -len(x[1]))[:16]:
    print(f"  {p[:46]:46s} n={len(v):3d} median={statistics.median(v)/1e3:6.1f}k min={min(v)/1e3:6.1f}k")
