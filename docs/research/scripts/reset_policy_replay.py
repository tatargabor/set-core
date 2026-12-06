#!/usr/bin/env python3
"""Counterfactual replay of context-reset policies on the last N hours of main interactive sessions.

The replay only changes how much context each call re-reads. It cannot see what a reset would make
the agent do differently (lost precision, redone work) — that is priced as a fixed reset cost.
"""
import collections
import datetime as dt
import json
import re
import statistics
import sys

hours = float(sys.argv[1])
rows = [json.loads(l) for l in open(sys.argv[2])]
RESET_COST = float(sys.argv[3]) if len(sys.argv) > 3 else 550_000  # weighted tokens per reset
R = 22_000  # re-orientation growth that stays in the context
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

BUS = re.compile(r"agent-comm inbox|inbox watch|sac(\.mjs)? wait", re.I)
STARTS = {"typed", "notif-monitor", "notif-bgcmd", "notif-other", "notif-agent", "queued", "stop-hook", "command", "compact", None}


def klass(v):
    ft = (v[0]["first_typed"] or v[0]["trig_txt"] or "").lstrip()
    if ft.startswith("You were started by another agent"):
        return "worker"
    if ft.startswith("You were started as this project's desk"):
        return "desk"
    if ft.startswith("<local-command") or ft.startswith("<command-"):
        return "owner-thread"
    return "owner-thread"


sessions = []
for f, v in by_file.items():
    v.sort(key=lambda r: r["t"])
    if v[-1]["t"] < lo:
        continue
    for i, r in enumerate(v):
        r["gap"] = (r["t"] - v[i - 1]["t"]).total_seconds() if i else 0
        r["turn_start"] = i == 0 or r["trig"] in STARTS
        r["bus"] = r["trig"] == "notif-bgcmd" and bool(BUS.search(r["trig_txt"]))
        r["monitor"] = r["trig"] == "notif-monitor"
    sessions.append((klass(v), v))

starts = [v[0]["ctx"] for _, v in sessions if v[0]["ctx"] < 160_000]
B_DEFAULT = statistics.median(starts)
firsts = [(v[0]["cw"], v[0]["cr"]) for _, v in sessions]
print(f"sessions={len(sessions)}  start ctx median={B_DEFAULT/1e3:.0f}k  first-call cache write median={statistics.median(c for c, _ in firsts)/1e3:.0f}k read median={statistics.median(c for _, c in firsts)/1e3:.0f}k")
print(f"reset cost assumed: {RESET_COST/1e3:.0f}k weighted, re-orientation growth {R/1e3:.0f}k")


def replay(v, decide):
    """decide(r, sim_prev) -> True to reset before call r (only asked at turn starts)."""
    B = v[0]["ctx"] if v[0]["ctx"] < 160_000 else B_DEFAULT
    offset = 0.0
    cost = 0.0
    resets = 0
    prev_actual = None
    sim_prev = None
    for r in v:
        if prev_actual is not None:
            delta = r["ctx"] - prev_actual
            if delta < -30_000:  # an actual compaction/clear inside the file
                sim = min(sim_prev, r["ctx"])
            else:
                sim = sim_prev + delta
                if r["turn_start"] and decide(r, sim_prev) and sim_prev > B + R + 20_000:
                    sim = B + R + max(delta, 0)
                    if r["t"] >= lo:
                        resets += 1
                        cost += RESET_COST
            offset = max(r["ctx"] - sim, 0)
        else:
            sim = r["ctx"]
        if r["t"] >= lo:
            cost += r["w"] - 0.1 * min(offset, r["cr"])
        prev_actual = r["ctx"]
        sim_prev = r["ctx"] - offset
    return cost, resets


def run(name, decide, only=None):
    tot_a = tot_s = 0.0
    n = 0
    per = collections.defaultdict(lambda: [0.0, 0.0, 0])
    for k, v in sessions:
        a = sum(r["w"] for r in v if r["t"] >= lo)
        if only and k not in only:
            s, c = a, 0
        else:
            s, c = replay(v, decide)
        tot_a += a
        tot_s += s
        n += c
        per[k][0] += a
        per[k][1] += s
        per[k][2] += c
    line = f"  {name:44s} {100*(tot_a-tot_s)/tot_a:6.1f}%  {(tot_a-tot_s)/1e6:6.1f}M  resets +{n:4d}"
    for k in ("owner-thread", "worker", "desk"):
        a, s, c = per[k]
        line += f" | {k[:6]} {100*(a-s)/a:5.1f}% +{c:3d}"
    print(line)
    return tot_a, tot_s, n


tot = sum(r["w"] for _, v in sessions for r in v if r["t"] >= lo)
print(f"actual main-session cost in window: {tot/1e6:.1f}M\n")
print(f"  {'policy':44s} {'saved':>7s} {'':>8s} {'':>12s} | per class: saved, extra resets")
print(" size threshold (reset at the next turn start once the context passed T):")
for T in (200_000, 250_000, 300_000, 350_000):
    run(f"S{T//1000}", lambda r, sp, T=T: sp >= T)
print(" idle-aware (reset before a turn that follows >= G min of idle, context >= F):")
for G in (5, 15, 30):
    for F in (150_000, 200_000, 250_000):
        run(f"I(gap>={G}m, ctx>={F//1000}k)", lambda r, sp, G=G, F=F: r["gap"] >= G * 60 and sp >= F)
print(" wake-kind (reset before a bus-wake turn, context >= F):")
for F in (150_000, 200_000, 250_000):
    run(f"W(bus wake, ctx>={F//1000}k)", lambda r, sp, F=F: r["bus"] and sp >= F)
print(" combined:")
run("S300 + I(15m,200k)", lambda r, sp: sp >= 300_000 or (r["gap"] >= 900 and sp >= 200_000))
run("S350 + I(15m,200k)", lambda r, sp: sp >= 350_000 or (r["gap"] >= 900 and sp >= 200_000))
run("S300 + I(5m,200k)", lambda r, sp: sp >= 300_000 or (r["gap"] >= 300 and sp >= 200_000))
run("S250 + I(5m,150k)", lambda r, sp: sp >= 250_000 or (r["gap"] >= 300 and sp >= 150_000))
print(" class-specific (workers keep 400k):")
run("owner-thread+desk S250, worker untouched", lambda r, sp: sp >= 250_000, only={"owner-thread", "desk"})
run("owner-thread+desk S300, worker untouched", lambda r, sp: sp >= 300_000, only={"owner-thread", "desk"})
run("owner-thread S300+I(15m,200k), worker untouched", lambda r, sp: sp >= 300_000 or (r["gap"] >= 900 and sp >= 200_000), only={"owner-thread", "desk"})

# Meeting-transcript monitor turns in a dedicated small session.
mon = [r for _, v in sessions for r in v if r["t"] >= lo and r["monitor"]]
save = sum(0.1 * max(r["cr"] - B_DEFAULT, 0) for r in mon)
print(f"\nmonitor-event calls: {len(mon)}, cost {sum(r['w'] for r in mon)/1e6:.1f}M; in a session held at {B_DEFAULT/1e3:.0f}k: saves {save/1e6:.1f}M ({100*save/tot:.1f}%)")
