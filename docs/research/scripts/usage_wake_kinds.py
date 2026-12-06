#!/usr/bin/env python3
"""Session classes, wake kinds and their cost over the last N hours (main interactive sessions)."""
import collections
import datetime as dt
import json
import re
import statistics
import sys

hours = float(sys.argv[1])
rows = [json.loads(l) for l in open(sys.argv[2])]
now = dt.datetime.now(dt.timezone.utc)
lo = now - dt.timedelta(hours=hours)
for r in rows:
    r["t"] = dt.datetime.fromisoformat(r["ts"].replace("Z", "+00:00"))
    r["ctx"] = r["in"] + r["cr"] + r["cw"]
    r["w"] = r["in"] + 0.1 * r["cr"] + 1.25 * r["cw5"] + 2.0 * r["cw1h"] + 5 * r["out"]
by_file = collections.defaultdict(list)
for r in rows:
    if not r["sub"] and r["entry"] == "cli":
        by_file[r["file"]].append(r)


def klass(v):
    ft = (v[0]["first_typed"] or v[0]["trig_txt"] or "").lstrip()
    if ft.startswith("You were started by another agent"):
        return "worker (fleet mandate)"
    if ft.startswith("You were started as this project's desk"):
        return "desk"
    if ft.startswith("<local-command") or ft.startswith("<command-"):
        return "command start (/clear, /ds..)"
    return "typed start"


BUS = re.compile(r"agent-comm inbox|inbox watch|sac(\.mjs)? wait", re.I)
STARTS = {"typed", "notif-monitor", "notif-bgcmd", "notif-other", "notif-agent", "queued", "stop-hook", "command", "compact", None}
turns = []
sess = []
for f, v in by_file.items():
    v.sort(key=lambda r: r["t"])
    k = klass(v)
    cur = None
    for i, r in enumerate(v):
        gap = (r["t"] - v[i - 1]["t"]).total_seconds() if i else None
        if cur is None or r["trig"] in STARTS:
            kind = r["trig"] or "start"
            if kind == "notif-bgcmd":
                kind = "bus wake (inbox watch exit)" if BUS.search(r["trig_txt"]) else "bg command done"
            if kind == "notif-monitor":
                kind = "monitor: meeting transcript" if re.search(r"meeting|transcript|copilot", r["trig_txt"], re.I) else "monitor: other"
            cur = dict(f=f, k=k, kind=kind, txt=r["trig_txt"], t=r["t"], gap=gap, ctx0=r["ctx"], calls=0, w=0.0, tools=[], idx=i)
            turns.append(cur)
        cur["calls"] += 1
        cur["w"] += r["w"]
        cur["tools"].extend(r["tools"])
    win = [r for r in v if r["t"] >= lo]
    if win:
        sess.append(dict(f=f, k=k, w=sum(r["w"] for r in win), calls=len(win), ctx=statistics.median(r["ctx"] for r in win), start=v[0]["ctx"], mx=max(r["ctx"] for r in v), model=v[0]["model"]))
turns = [t for t in turns if t["t"] >= lo]
tot = sum(t["w"] for t in turns)
print(f"main interactive: sessions={len(sess)} turns={len(turns)} weighted={tot/1e6:.1f}M")

print("\nby session class")
agg = collections.defaultdict(list)
for s in sess:
    agg[s["k"]].append(s)
print(f"  {'class':32s} {'sess':>5s} {'calls':>6s} {'wM':>7s} {'%':>5s} {'start medK':>10s} {'ctx medK':>8s} {'max medK':>8s}")
for k, ss in sorted(agg.items(), key=lambda x: -sum(s["w"] for s in x[1])):
    w = sum(s["w"] for s in ss)
    print(f"  {k:32s} {len(ss):5d} {sum(s['calls'] for s in ss):6d} {w/1e6:7.1f} {100*w/tot:5.1f} {statistics.median(s['start'] for s in ss)/1e3:10.0f} {statistics.median(s['ctx'] for s in ss)/1e3:8.0f} {statistics.median(s['mx'] for s in ss)/1e3:8.0f}")


def table(title, keyf, ts=turns):
    agg = collections.defaultdict(list)
    for t in ts:
        agg[keyf(t)].append(t)
    print(f"\n{title}")
    print(f"  {'key':60s} {'turns':>5s} {'calls':>6s} {'c/t':>4s} {'wM':>7s} {'%':>5s} {'ctx0 K':>6s} {'w/turn K':>8s}")
    for k, x in sorted(agg.items(), key=lambda x: -sum(t["w"] for t in x[1])):
        w = sum(t["w"] for t in x)
        print(f"  {str(k)[:60]:60s} {len(x):5d} {sum(t['calls'] for t in x):6d} {statistics.median(t['calls'] for t in x):4.0f} {w/1e6:7.1f} {100*w/tot:5.1f} {statistics.median(t['ctx0'] for t in x)/1e3:6.0f} {w/len(x)/1e3:8.0f}")


table("by turn kind", lambda t: t["kind"])
table("by class x turn kind", lambda t: (t["k"], t["kind"]))


# Bus wakes: what did the turn do?
def is_bus_tool(x):
    return bool(re.search(r"sac(\.mjs)?\b| inbox|agent-comm|set-fleet-ask", x)) or x.startswith("mcp__") and "inbox" in x


bus = [t for t in turns if t["kind"] == "bus wake (inbox watch exit)"]
triv = [t for t in bus if all(is_bus_tool(x) for x in t["tools"])]
edit = [t for t in bus if any(x in ("Edit", "Write") for x in t["tools"])]
print(f"\nbus wakes: {len(bus)} turns, {sum(t['w'] for t in bus)/1e6:.1f}M")
print(f"  only bus tools in the turn (read, answer, re-arm): {len(triv)} turns, {sum(t['w'] for t in triv)/1e6:.1f}M, median calls {statistics.median(t['calls'] for t in triv) if triv else 0}")
print(f"  turn edits a file: {len(edit)} turns, {sum(t['w'] for t in edit)/1e6:.1f}M")
d = collections.Counter()
for t in bus:
    d[min(t["calls"], 10)] += 1
print("  calls per bus-wake turn:", sorted(d.items()))
stop = [t for t in turns if t["kind"] == "stop-hook"]
c = collections.Counter(re.sub(r"\d+", "#", t["txt"][:80]) for t in stop)
print("\nstop-hook turns:", c.most_common(5))
q = [t for t in turns if t["kind"] == "queued"]
c = collections.Counter(re.sub(r"\d+", "#", t["txt"][:60]) for t in q)
print("queued turns:", c.most_common(8))
json.dump([{k: (str(v) if isinstance(v, dt.datetime) else v) for k, v in t.items()} for t in turns], open("turns2.json", "w"))
