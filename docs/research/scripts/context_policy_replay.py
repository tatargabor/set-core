#!/usr/bin/env python3
"""Counterfactual replay of context policies on real session request sequences.

Reads the main-chain requests of every Claude Code transcript modified in the last N days
(subagent files and sidechain records skipped, duplicate records of one request collapsed),
keeps the sessions that reached a context of >= 150 000 tokens at least once, and replays
their request sequences (same growth per request, same gaps, same outputs) under policies:

  A       actual, priced with the cache model (the baseline)
  B(T)    compact at a WAIT POINT: a turn ends with context >= T and the next request comes
          >= 5 minutes later -> a warm compact runs right then
  C(T)    hard cap: compact at ANY turn end with context >= T, run right before the next request
  D       delegation, rough: 50 % / 80 % of the session's own Bash / Read / Grep / Glob result
          tokens replaced by a 300-token report each, the removed tokens charged once at the
          Sonnet input weight
  E       baseline A priced with every request at Sonnet / Fable weights (model multipliers
          are ASSUMPTIONS, see MULT)
  F       B(T) for the two best T together with D at 50 %

Cache model: a request after a gap shorter than the cache lifetime pays the previous context
at cache-read weight and its new tokens at cache-write weight; after a longer gap (or as the
first request / after a real compaction) it pays the whole context at cache-write weight.
The lifetime is LIFETIME_MIN (measured in idle_wake_scan.py: the cache-creation share of a wake
jumps between 60 and 120 minutes). The model is validated against the real usage fields.

Weights (token-usage-2026-12-06.md): input 1, output 5, cache read 0.1, cache write 1.25
(5-minute) / 2 (1-hour); the model uses the measured mix of the two as one write weight.
Compact cost: context at cache-read weight + 4 000 output tokens + the compacted context S
written once at write weight.

Sessions are STEERING (>= 3 agent launches -- Agent/Task tool or a set-fleet-ask / fleet
mandate command -- or >= 3 messages from other sessions) or OTHER.

Output is counts, token sums, weighted sums and shares only: no text from any transcript.

usage: context_policy_replay.py [days=7] [--root DIR] [--check]
  DIR defaults to ~/.claude/projects.  Run with the project's Python, e.g.
  .venv/bin/python docs/research/scripts/context_policy_replay.py 7
"""
import glob
import json
import os
import random
import re
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone

args = sys.argv[1:]
root = os.path.expanduser("~/.claude/projects")
days = 7.0
do_check = False
i = 0
while i < len(args):
    if args[i] == "--root":
        root = os.path.expanduser(args[i + 1]); i += 2
    elif args[i] == "--check":
        do_check = True; i += 1
    else:
        days = float(args[i]); i += 1

MIN_PEAK = 150_000
LIFETIME_MIN = 60.0
W_IN, W_OUT, W_CR = 1.0, 5.0, 0.1
W_CW5, W_CW1H = 1.25, 2.0
COMPACT_OUT = 4_000
REPORT_TOK = 300
TS = [80_000, 120_000, 160_000, 200_000, 250_000, 300_000, 400_000]
# Model multipliers in units of the Sonnet input price. ASSUMPTIONS: the note has weights per
# token type only, no per-model figures. opus = list-price ratio 5/3; fable = 4.2, the ratio of
# usage-page bar movement per weighted token measured on 2026-12-06 (Fable 9 % / 18 M vs
# Opus+Sonnet 39 % / 327 M).
MULT = {"sonnet": 1.0, "opus": 5.0 / 3.0, "fable": 4.2}
SUMRE = re.compile(r"<summary>(.*?)</summary>", re.S)
NEED = ('"type":"assistant"', '"type":"user"', "queued_command", "compact_boundary")


def ts_of(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


def text_of(c):
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        return " ".join(b.get("text", "") for b in c if isinstance(b, dict) and b.get("type") == "text")
    return ""


def result_chars(c):
    if isinstance(c, str):
        return len(c)
    if isinstance(c, list):
        return sum(len(b.get("text", "")) for b in c if isinstance(b, dict) and b.get("type") == "text")
    return 0


def origin_kind(o):
    return o.get("kind") if isinstance(o, dict) else None


def pct(sorted_list, q):
    if not sorted_list:
        return 0
    k = min(len(sorted_list) - 1, max(0, int(round(q * (len(sorted_list) - 1)))))
    return sorted_list[k]


def mult_of(model):
    m = (model or "").lower()
    for k, v in MULT.items():
        if k in m:
            return v
    return 1.0


# ------------------------------------------------------------------ read
cutoff = time.time() - days * 86400
files = [f for f in glob.glob(root + "/**/*.jsonl", recursive=True)
         if os.path.getmtime(f) >= cutoff and "subagents" not in f.split(os.sep)]
BUCKETS = ["bash", "read", "grep", "subagent", "person", "peer", "other_tool", "other_text"]
sessions = []
t_read = time.time()
for fi, f in enumerate(files):
    reqs, byrid, toolname = [], {}, {}
    pend = Counter()  # chars by bucket and counts since the previous request
    flags = set()
    n_agent = n_peer = 0
    try:
        fh = open(f, "r", errors="replace")
    except OSError:
        continue
    with fh:
        for line in fh:
            if not any(n in line for n in NEED):
                continue
            try:
                rec = json.loads(line)
            except Exception:
                continue
            t = rec.get("type")
            if t == "assistant":
                if rec.get("isSidechain"):
                    continue
                msg = rec.get("message") or {}
                u = msg.get("usage")
                rid = rec.get("requestId") or msg.get("id")
                if not u or not rid or not rec.get("timestamp"):
                    continue
                try:
                    ts = ts_of(rec["timestamp"])
                except Exception:
                    continue
                reads = []
                for b in msg.get("content") or []:
                    if isinstance(b, dict) and b.get("type") == "tool_use":
                        nm = b.get("name", "?")
                        inp = b.get("input") or {}
                        toolname[b.get("id")] = nm
                        if nm == "Read" and inp.get("file_path"):
                            reads.append(str(inp["file_path"]))
                        if nm in ("Agent", "Task"):
                            n_agent += 1
                        elif nm == "Bash":
                            cmd = str(inp.get("command", ""))
                            if "set-fleet-ask" in cmd or "fleet-mandate" in cmd:
                                n_agent += 1
                prev = byrid.get(rid)
                if prev is not None:
                    prev["end"] = max(prev["end"], ts)
                    prev["out"] = max(prev["out"], u.get("output_tokens", 0) or 0)
                    prev["reads"].extend(reads)
                    continue
                cc = u.get("cache_creation") or {}
                cw = u.get("cache_creation_input_tokens", 0) or 0
                cw5 = cc.get("ephemeral_5m_input_tokens", 0) or 0
                cw1h = cc.get("ephemeral_1h_input_tokens", 0) or 0
                r = {"ts": ts, "end": ts, "in": u.get("input_tokens", 0) or 0,
                     "cr": u.get("cache_read_input_tokens", 0) or 0, "cw": cw, "cw5": cw5,
                     "cw1h": cw1h, "cwp": max(0, cw - cw5 - cw1h),
                     "out": u.get("output_tokens", 0) or 0, "model": msg.get("model"),
                     "reads": reads, "chars": dict(pend), "flags": set(flags)}
                byrid[rid] = r
                reqs.append(r)
                pend = Counter(); flags = set()
            elif t == "user" and not rec.get("isSidechain"):
                c = (rec.get("message") or {}).get("content")
                if isinstance(c, list) and any(isinstance(b, dict) and b.get("type") == "tool_result" for b in c):
                    for b in c:
                        if isinstance(b, dict) and b.get("type") == "tool_result":
                            nm = toolname.get(b.get("tool_use_id"), "?")
                            ch = result_chars(b.get("content"))
                            if nm == "Bash": k = "bash"
                            elif nm == "Read": k = "read"
                            elif nm in ("Grep", "Glob"): k = "grep"
                            elif nm in ("Agent", "Task"): k = "subagent"
                            else: k = "other_tool"
                            pend[k] += ch
                            pend["n_" + k] += 1
                    continue
                s = text_of(c)
                ok = origin_kind(rec.get("origin"))
                if s.lstrip().startswith("<command-name>") and "clear" in s[:60]:
                    flags.add("clear")
                if ok == "peer":
                    n_peer += 1; pend["peer"] += len(s)
                elif ok == "human" or (ok is None and not rec.get("isMeta") and "task-notification" not in s[:800]
                                       and not s.lower().startswith("stop hook feedback")
                                       and not s.startswith("<local-command")):
                    pend["person"] += len(s)
                else:
                    pend["other_text"] += len(s)
            elif t == "attachment":
                a = rec.get("attachment") or {}
                if a.get("type") == "queued_command":
                    pend["other_text"] += len(str(a.get("prompt", "")))
            elif t == "system" and rec.get("subtype") == "compact_boundary":
                flags.add("boundary")
    if not reqs:
        continue
    for r in reqs:
        r["ctx"] = r["in"] + r["cr"] + r["cw"]
    reqs = [r for r in reqs if r["ctx"] > 0]  # synthetic records carry an all-zero usage
    if not reqs:
        continue
    if max(r["ctx"] for r in reqs) < MIN_PEAK:
        continue
    kind = "STEERING" if (n_agent >= 3 or n_peer >= 3) else "OTHER"
    sessions.append({"id": fi, "kind": kind, "reqs": reqs, "n_agent": n_agent, "n_peer": n_peer})

# ------------------------------------------------------------------ derive per-request fields
total_cw = sum(r["cw"] for s in sessions for r in s["reqs"])
W_CW = (sum(r["cw5"] * W_CW5 + r["cw1h"] * W_CW1H + r["cwp"] * W_CW5 for s in sessions for r in s["reqs"]) / total_cw
        if total_cw else W_CW5)
events = []  # (session id, index, before, after, tag)
for s in sessions:
    rs = s["reqs"]
    for k, r in enumerate(rs):
        r["gap"] = None if k == 0 else (r["ts"] - rs[k - 1]["end"]) / 60.0
        r["g"] = 0 if k == 0 else r["ctx"] - rs[k - 1]["ctx"]
        r["event"] = False
        if k > 0 and r["ctx"] < 0.7 * rs[k - 1]["ctx"] and rs[k - 1]["ctx"] >= 80_000:
            r["event"] = True
            tag = "compact" if "boundary" in r["flags"] else ("clear" if "clear" in r["flags"] else "drop")
            events.append((s["id"], k, rs[k - 1]["ctx"], r["ctx"], tag))
        ch = r["chars"]
        r["own_chars"] = ch.get("bash", 0) + ch.get("read", 0) + ch.get("grep", 0)
        r["own_n"] = ch.get("n_bash", 0) + ch.get("n_read", 0) + ch.get("n_grep", 0)
        r["date"] = datetime.fromtimestamp(r["ts"], timezone.utc).strftime("%Y-%m-%d")

# chars -> tokens ratio, calibrated on normal growth steps
num = den = 0
for s in sessions:
    rs = s["reqs"]
    for k in range(1, len(rs)):
        r = rs[k]
        if r["event"] or r["g"] <= 0:
            continue
        chars = sum(v for kk, v in r["chars"].items() if not kk.startswith("n_"))
        if chars <= 0:
            continue
        num += max(0, r["g"] - rs[k - 1]["out"]); den += chars
RATIO = num / den if den else 0.3
for s in sessions:
    for r in s["reqs"]:
        r["own_tok"] = r["own_chars"] * RATIO

comp = [e for e in events if e[4] == "compact"]
use = comp if len(comp) >= 10 else events
S_REAL = sorted(e[3] for e in use)
S = int(pct(S_REAL, 0.5)) if len(use) >= 10 else 40_000
# REPLAY_S=<tokens> overrides the size after a compact. The replay's contexts are request
# sizes, so the fitting figure is the FIRST REQUEST after a compaction
# (compact_size_scan.py --first-request), not `postTokens`.
if os.environ.get("REPLAY_S", "").isdigit():
    S = int(os.environ["REPLAY_S"])


# ------------------------------------------------------------------ pricing and replay
def real_cost(r):
    return r["in"] * W_IN + r["out"] * W_OUT + r["cr"] * W_CR + r["cw5"] * W_CW5 + r["cw1h"] * W_CW1H + r["cwp"] * W_CW5


def replay(rs, policy=None, T=0, frac=0.0, S=S, trace=None):
    """Returns (cost, ctx list, compaction request indices, delegation cost)."""
    cost = 0.0
    deleg = 0.0
    ctxs, comps = [], []
    ctx = None
    warm_next = None  # forced warmth for the next request (C compacts right before it)
    n = len(rs)
    for k, r in enumerate(rs):
        if k == 0:
            ctx = r["ctx"]
            cost += ctx * W_CW
        else:
            g = r["g"]
            if frac and not r["event"] and r["own_tok"] > 0:
                keep = min(r["own_tok"], REPORT_TOK * r["own_n"])
                g -= frac * (r["own_tok"] - keep)
                deleg += frac * r["own_tok"] * 1.0
            prev = ctx
            if r["event"]:
                ctx = min(prev, r["ctx"])
                cost += ctx * W_CW
            else:
                ctx = max(prev + g, 5000)
                warm = (r["gap"] < LIFETIME_MIN) if warm_next is None else warm_next
                if warm:
                    rd = min(prev, ctx)
                    cost += rd * W_CR + (ctx - rd) * W_CW
                else:
                    cost += ctx * W_CW
        warm_next = None
        cost += r["in"] * W_IN + r["out"] * W_OUT
        ctxs.append(ctx)
        if policy and k < n - 1 and ctx >= T:
            ng = rs[k + 1]["gap"]
            if policy == "B" and ng >= 5:
                cost += ctx * W_CR + COMPACT_OUT * W_OUT + S * W_CW
                ctx = S; comps.append(k)
                if trace is not None: trace.append((k, ctxs[-1], round(ng, 1)))
            elif policy == "C":
                cost += (ctx * W_CR if ng < LIFETIME_MIN else ctx * W_CW) + COMPACT_OUT * W_OUT + S * W_CW
                ctx = S; comps.append(k); warm_next = True
                if trace is not None: trace.append((k, ctxs[-1], round(ng, 1)))
    return cost + deleg, ctxs, comps, deleg


def run_policy(group, policy, T, frac=0.0):
    tot = 0.0
    allc = []
    perday = defaultdict(int)
    days_all = set()
    for s in group:
        c, ctxs, comps, _ = replay(s["reqs"], policy, T, frac)
        tot += c
        allc.extend(ctxs)
        for r in s["reqs"]:
            days_all.add((s["id"], r["date"]))
        for k in comps:
            perday[(s["id"], s["reqs"][k]["date"])] += 1
    pdv = sorted(perday.get(d, 0) for d in days_all)
    allc.sort()
    return {"cost": tot, "n": sum(len(p) for p in [allc]), "ncomp": sum(perday.values()),
            "pd_mean": sum(pdv) / len(pdv) if pdv else 0, "pd_p90": pct(pdv, 0.9),
            "p50": pct(allc, 0.5), "p90": pct(allc, 0.9),
            "ge200": sum(1 for x in allc if x >= 200_000) / len(allc) if allc else 0}


def M(x):
    return f"{x / 1e6:.1f}M"


groups = {"STEERING": [s for s in sessions if s["kind"] == "STEERING"],
          "OTHER": [s for s in sessions if s["kind"] == "OTHER"]}

if do_check:
    # one session: real priced total, model baseline, B(200k) total, compaction trace
    best = None
    for s in groups["STEERING"]:
        tr = []
        replay(s["reqs"], "B", 200_000, trace=tr)
        if 2 <= len(tr) <= 6 and len(s["reqs"]) < 600 and (best is None or len(s["reqs"]) < len(best[0]["reqs"])):
            best = (s, tr)
    s, tr = best
    rs = s["reqs"]
    print(f"check: session with {len(rs)} requests")
    print(f"real priced total {M(sum(real_cost(r) for r in rs))}  model baseline {M(replay(rs)[0])}  B(200k) {M(replay(rs, 'B', 200_000)[0])}")
    print(f"B(200k) compactions reported: {len(tr)}  S={S}")
    for k, c, ng in tr:
        print(f"  after request {k}: replayed context {c}, real context {rs[k]['ctx']}, next gap {ng} min")
    print("real requests with ctx>=200000 and next gap>=5 min, before any replay:",
          [(k, rs[k]["ctx"], round(rs[k + 1]["gap"], 1)) for k in range(len(rs) - 1) if rs[k]["ctx"] >= 200_000 and rs[k + 1]["gap"] >= 5][:20])
    raise SystemExit

t0 = time.time()
nreq = sum(len(s["reqs"]) for s in sessions)
print(f"files={len(files)} sessions>=150k={len(sessions)} requests={nreq} days={days}")
print(f"STEERING sessions={len(groups['STEERING'])} requests={sum(len(s['reqs']) for s in groups['STEERING'])}; "
      f"OTHER sessions={len(groups['OTHER'])} requests={sum(len(s['reqs']) for s in groups['OTHER'])}")
print(f"cache lifetime assumed {LIFETIME_MIN:.0f} min; write weight (measured mix) {W_CW:.3f}; chars->tokens ratio {RATIO:.3f}")
ev_tags = Counter(e[4] for e in events)
print(f"real context drops (ctx<70% of previous, previous>=80k): {len(events)}  {dict(ev_tags)}; S source: "
      f"{'compact_boundary only' if len(comp) >= 10 else ('all drops' if len(events) >= 10 else 'fewer than 10, using 40000')}")
bf = sorted(e[2] for e in use); af = sorted(e[3] for e in use)
print(f"  before p10/p50/p90 {pct(bf,.1)}/{pct(bf,.5)}/{pct(bf,.9)}   after p10/p50/p90 {pct(af,.1)}/{pct(af,.5)}/{pct(af,.9)}   S={S}")

print("\nVALIDATION  cache model vs real usage fields (A)")
for kname, g in groups.items():
    real = sum(real_cost(r) for s in g for r in s["reqs"])
    mod = sum(replay(s["reqs"])[0] for s in g)
    print(f"{kname:<9} real {M(real)}  model {M(mod)}  error {100 * (mod - real) / real:+.1f}%" + ("   *** OVER 15% ***" if abs(mod - real) > 0.15 * real else ""))

base = {k: run_policy(g, None, 0) for k, g in groups.items()}
print("\nTABLE P  policies, per session kind (weighted cost, saving vs A, compactions per session-day, context of replayed requests)")
hdr = f"{'policy':<9}{'cost':>9}{'saved':>9}{'saved%':>8}{'compacts':>9}{'per-day mean':>13}{'p90':>5}{'ctx p50':>9}{'ctx p90':>9}{'>=200k':>8}"
resultsB = {}
for kname, g in groups.items():
    print(f"\n[{kname}]  sessions={len(g)}")
    print(hdr)
    b = base[kname]
    print(f"{'A':<9}{M(b['cost']):>9}{'':>9}{'':>8}{0:>9}{0:>13.2f}{0:>5}{b['p50']:>9}{b['p90']:>9}{100*b['ge200']:>7.0f}%")
    for pol in ("B", "C"):
        for T in TS:
            x = run_policy(g, pol, T)
            if pol == "B": resultsB[(kname, T)] = x["cost"]
            print(f"{pol + '(' + str(T // 1000) + 'k)':<9}{M(x['cost']):>9}{M(b['cost'] - x['cost']):>9}{100 * (b['cost'] - x['cost']) / b['cost']:>7.1f}%"
                  f"{x['ncomp']:>9}{x['pd_mean']:>13.2f}{x['pd_p90']:>5}{x['p50']:>9}{x['p90']:>9}{100 * x['ge200']:>7.0f}%")

# context distribution, growth per active hour, minutes between compactions (STEERING)
print("\nSTEERING  context size of every real request (tokens)")
st = groups["STEERING"]
allc = sorted(r["ctx"] for s in st for r in s["reqs"])
print(f"p10 {pct(allc,.1)}  p50 {pct(allc,.5)}  p90 {pct(allc,.9)}  max {allc[-1]}  requests {len(allc)}")
rates = []
for s in st:
    rs = s["reqs"]
    act = sum((rs[k]["ts"] - rs[k - 1]["ts"]) for k in range(1, len(rs)) if rs[k]["ts"] - rs[k - 1]["ts"] < 300) / 3600
    gr = sum(rs[k]["g"] for k in range(1, len(rs)) if rs[k]["g"] > 0 and not rs[k]["event"])
    if act >= 0.25:
        rates.append(gr / act)
rates.sort()
print(f"growth per active hour (sessions with >=0.25 active h: {len(rates)}): median {pct(rates,.5):.0f}  p90 {pct(rates,.9):.0f} tokens/h")
print("active minutes between two compactions under C(T) (steering sessions, pooled intervals) and under B(T)")
print(f"{'T':>6} {'C: compacts':>12} {'intervals':>10} {'median min':>11} {'p10 min':>8}   {'B: compacts':>12} {'intervals':>10} {'median min':>11}")
for T in TS:
    row = []
    for pol in ("C", "B"):
        ivs, nc = [], 0
        for s in st:
            rs = s["reqs"]
            _, _, comps, _ = replay(rs, pol, T)
            nc += len(comps)
            pre = [0.0]
            for k in range(1, len(rs)):
                d = rs[k]["ts"] - rs[k - 1]["ts"]
                pre.append(pre[-1] + (d / 60 if d < 300 else 0))
            for a, b2 in zip(comps, comps[1:]):
                ivs.append(pre[b2] - pre[a])
        ivs.sort()
        row.append((nc, len(ivs), pct(ivs, .5), pct(ivs, .1)))
    print(f"{T // 1000:>5}k {row[0][0]:>12} {row[0][1]:>10} {row[0][2]:>11.1f} {row[0][3]:>8.1f}   {row[1][0]:>12} {row[1][1]:>10} {row[1][2]:>11.1f}")

# D: growth sources
print("\nD  what the context growth consisted of (share of tokens added by non-compaction steps; chars->tokens ratio above)")
for kname, g in groups.items():
    tok = Counter()
    tot_g = 0
    for s in g:
        rs = s["reqs"]
        for k in range(1, len(rs)):
            r = rs[k]
            if r["event"] or r["g"] <= 0:
                continue
            tot_g += r["g"]
            tok["assistant output"] += rs[k - 1]["out"]
            for kk, v in r["chars"].items():
                if not kk.startswith("n_"):
                    tok[kk] += v * RATIO
    named = sum(tok.values())
    tok["unattributed"] = max(0, tot_g - named)
    names = [("bash", "own Bash results"), ("read", "own Read results"), ("grep", "own Grep/Glob results"),
             ("subagent", "subagent results"), ("person", "person prompts"), ("peer", "messages from other sessions"),
             ("assistant output", "assistant's own output"), ("other_tool", "other tool results"),
             ("other_text", "notifications/other text"), ("unattributed", "unattributed")]
    print(f"[{kname}] total growth {M(tot_g)}  " + "  ".join(f"{lab}: {100 * tok[k] / tot_g:.0f}%" for k, lab in names))

# D replay
print("\nD  delegation replay (ROUGH): own Bash/Read/Grep/Glob results replaced by a 300-token report; removed tokens charged once at Sonnet input weight")
for kname, g in groups.items():
    b = base[kname]["cost"]
    out = []
    for f in (0.5, 0.8):
        c = sum(replay(s["reqs"], None, 0, f)[0] for s in g)
        out.append(f"{int(f * 100)}%: cost {M(c)} saved {M(b - c)} ({100 * (b - c) / b:.1f}%)")
    print(f"[{kname}] A {M(b)}   " + "   ".join(out))

# E: model weights
print("\nE  baseline A at model weights (multipliers ASSUMED: sonnet 1, opus 1.667, fable 4.2; other models 1)")
for kname, g in groups.items():
    act = sum(replay(s["reqs"])[0] for s in g)
    mixed = 0.0
    models = Counter()
    for s in g:
        # price each request with its own multiplier: replay cost per request is not split out,
        # so reprice by the model of the request using the usage-field cost
        for r in s["reqs"]:
            mixed += real_cost(r) * mult_of(r["model"]); models[r["model"] and r["model"].split("-")[1] if r["model"] and "-" in r["model"] else "?"] += 1
    print(f"[{kname}] A at weights 1 (note): {M(act)}   as actually run (usage fields x multiplier): {M(mixed)}   all Sonnet: {M(act)}   all Fable: {M(act * MULT['fable'])}   request mix {dict(models.most_common(4))}")

# F: combined
print("\nF  B(T) for the best two T together with D at 50 %")
for kname, g in groups.items():
    bT = sorted(TS, key=lambda T: resultsB[("STEERING", T)])[:2]
    b = base[kname]["cost"]
    for T in bT:
        c = sum(replay(s["reqs"], "B", T, 0.5)[0] for s in g)
        print(f"[{kname}] B({T // 1000}k) + D50%: cost {M(c)} saved {M(b - c)} ({100 * (b - c) / b:.1f}%)")

# lost-context check: re-read rate after compaction vs control
print("\nRE-READ  share of Read calls in the 15 requests after a real drop that read a path already read earlier in the session")
byid = {s["id"]: s for s in sessions}


def window_rate(rs, k):
    seen = set()
    for r in rs[:k]:
        seen.update(r["reads"])
    reads = reread = 0
    for r in rs[k:k + 15]:
        for p in r["reads"]:
            reads += 1
            reread += p in seen
    return reads, reread


er = ev_reads = ev_re = 0
for sid, k, b4, af_, tag in events:
    rs = byid[sid]["reqs"]
    if len(rs) - k < 15:
        continue
    a, b = window_rate(rs, k)
    ev_reads += a; ev_re += b; er += 1
random.seed(1)
ctl_reads = ctl_re = nctl = 0
evset = {(e[0], e[1]) for e in events}
for s in sessions:
    rs = s["reqs"]
    for k in range(15, len(rs) - 15, 10):
        if any((s["id"], j) in evset for j in range(k - 15, k + 15)):
            continue
        a, b = window_rate(rs, k)
        ctl_reads += a; ctl_re += b; nctl += 1
print(f"after a drop: {er} windows, {ev_reads} Read calls, {ev_re} re-reads ({100 * ev_re / ev_reads:.0f}% of Read calls)" if ev_reads else f"after a drop: {er} windows, no Read calls")
print(f"control (no drop within +-15 requests): {nctl} windows, {ctl_reads} Read calls, {ctl_re} re-reads ({100 * ctl_re / ctl_reads:.0f}% of Read calls)" if ctl_reads else "control: none")
print(f"\nanalysis time {time.time() - t0:.1f}s, reading {t0 - t_read:.1f}s")
