"""Pilot B measurement: per main-thread session of one project, in a time window.
Usage: python3 controller_pilot_measure.py ~/.claude/projects/<project-slug> <from-iso> <to-iso>

Written for the check-runner pilot in docs/research/token-usage-2026-11-28.md (controller sessions).
A Bash call counts as read-only unless it matches the write pattern below.
Reports weighted cost, calls, share of calls in read-only runs >=3, the context those runs ran at,
context growth per call, resets, and the check-runner subagent's own cost (sidechain usage)."""
import json, sys, glob, os, re, statistics as st, datetime as dt
W=re.compile(r"""git\s+(-C\s+\S+\s+)?(commit|push|add|checkout|reset|stash|merge|rebase|tag|mv|rm|cherry-pick|revert)\b|sed\s+-i|\bmv\s|\brm\s|\bcp\s|\btee\b|[^2&]>>?\s*[\w/~$."']|systemctl|\bkill\b|\bpnpm\b|\bnpm\s|\bnpx\s|pytest|set-project|openspec\s+(new|archive)|curl[^|]*-X\s?(POST|PUT|DELETE|PATCH)|mkdir|chmod|write_text|\.write\(|cat\s+<<|wrangler|gh\s+(pr|release|issue)\s+(create|edit|merge|close|comment)""")
def is_write(cmd): return bool(W.search(cmd))

d, a, b = sys.argv[1], sys.argv[2], sys.argv[3]
T = lambda s: dt.datetime.fromisoformat(s.replace('Z', '+00:00'))
A, B = T(a), T(b)
CHECK = {'Bash', 'Read', 'Grep', 'Glob'}
w = lambda u: u.get('cache_read_input_tokens', 0)*.1 + u.get('cache_creation_input_tokens', 0)*1.25 + u.get('input_tokens', 0) + u.get('output_tokens', 0)*5
tot = {'cost': 0, 'calls': 0, 'run_calls': 0, 'side_cost': 0, 'checker': 0, 'resets': 0}
rows = []
for p in glob.glob(os.path.join(d, '*.jsonl')):
    if os.path.getmtime(p) < A.timestamp(): continue
    calls = []; seen = {}; side = 0; checker = 0
    for l in open(p, errors='replace'):
        try: r = json.loads(l)
        except Exception: continue
        if r.get('type') != 'assistant' or not r.get('timestamp'): continue
        t = T(r['timestamp'])
        if not (A <= t < B): continue
        m = r.get('message') or {}; u = m.get('usage'); rid = r.get('requestId')
        tools = []
        for c in m.get('content') or []:
            if isinstance(c, dict) and c.get('type') == 'tool_use':
                n = c['name']; inp = c.get('input') or {}
                if n == 'Bash': n = 'BashW' if (is_write(inp.get('command', '')) or inp.get('run_in_background')) else 'Bash'
                if n in ('Agent', 'Task') and 'check-runner' in json.dumps(inp): checker += 1
                tools.append(n)
        if rid in seen: seen[rid][2] += tools; continue
        if not u: continue
        if r.get('isSidechain'): side += w(u); continue
        e = [u.get('cache_read_input_tokens', 0) + u.get('cache_creation_input_tokens', 0) + u.get('input_tokens', 0), w(u), tools]
        seen[rid] = e; calls.append(e)
    # subagent transcripts live beside the session
    sub = os.path.join(p[:-6], 'subagents')
    for sp in glob.glob(os.path.join(sub, '*.jsonl')):
        sr = set()
        for l in open(sp, errors='replace'):
            try: r = json.loads(l)
            except Exception: continue
            if r.get('type') != 'assistant' or not r.get('timestamp'): continue
            if not (A <= T(r['timestamp']) < B): continue
            u = (r.get('message') or {}).get('usage'); rid = r.get('requestId')
            if u and rid not in sr: sr.add(rid); side += w(u)
    if len(calls) < 10: continue
    run = 0; runctx = []; i = 0
    while i < len(calls):
        if calls[i][2] and set(calls[i][2]) <= CHECK:
            j = i
            while j < len(calls) and calls[j][2] and set(calls[j][2]) <= CHECK: j += 1
            if j - i >= 3: run += j - i; runctx += [c[0] for c in calls[i:j]]
            i = j
        else: i += 1
    resets = sum(1 for x, y in zip(calls, calls[1:]) if y[0] < x[0] - 100000)
    cost = sum(c[1] for c in calls)
    rows.append((cost, os.path.basename(p)[:8], len(calls), run, int(st.median(runctx)) if runctx else 0, int(st.median(c[0] for c in calls)), resets, side, checker))
    for k, v in zip(('cost', 'calls', 'run_calls', 'resets', 'side_cost', 'checker'), (cost, len(calls), run, resets, side, checker)): tot[k] += v
rows.sort(reverse=True)
print(f'window {a} .. {b}')
print('session   weightedM calls  in-runs  run-ctx-med  ctx-med  resets  subagentM  check-runner')
for r in rows[:12]: print(f'{r[1]}  {r[0]/1e6:8.2f} {r[2]:5} {r[3]:6} ({r[3]/r[2]*100:3.0f}%) {r[4]:10} {r[5]:8} {r[6]:6} {r[7]/1e6:9.2f} {r[8]:6}')
print(f"TOTAL main {tot['cost']/1e6:.1f}M over {tot['calls']} calls; {tot['run_calls']} ({tot['run_calls']/max(tot['calls'],1)*100:.0f}%) in read-only runs>=3; subagents {tot['side_cost']/1e6:.1f}M; check-runner spawns {tot['checker']}")
