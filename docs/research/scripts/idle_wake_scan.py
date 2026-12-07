#!/usr/bin/env python3
"""Idle-wake scan: what does it cost when a large session is woken after an idle gap, and what
would a warm /compact have saved?

Measures, over the main-chain requests of every Claude Code transcript modified in the last
N days (subagent files and sidechain records are skipped, duplicate records of one request are
collapsed by requestId or message.id, as in usage_scan.py):

  * a WAKE = a request with context (input + cache read + cache creation) >= 200 000 tokens
    that follows a gap >= G minutes after the previous request of the same session, G in
    5, 20, 45, 60, 120;
  * for the first request after the gap: cache-creation and cache-read tokens, the cache-creation
    share of the context, by gap bucket (the real cache lifetime is visible there);
  * price-weighted cost of that request (weights of token-usage-2026-12-06.md: input 1, output 5,
    cache read 0.1, cache write 1.25 for the 5-minute lifetime and 2 for the 1-hour one) and the
    cost of the same request had the context been 40 000 tokens (the cold share of the measured
    request is kept: a compacted cache expires after the same gap);
  * the trigger of the wake, from the records between the previous request and this one:
    person (typed or queued prompt, slash command), bg-notif (task notification of a background
    shell, background agent or monitor), peer (cross-session / agent-bus message), hook (stop
    hook continuation), toolres (a foreground tool result: the tool simply ran long),
    unknown. Origin metadata of the record is used where the transcript carries it;
  * for non-person wakes: the requests after the wake until the next gap >= G or the end of the
    session, at real context size and at 40 000 + tokens added since the wake;
  * the compact itself: one request reading the whole pre-gap context at cache-read price plus
    4 000 output tokens (a variant also adds the cache write of the 40 000 token result);
  * whether the session had an open background task of its own at the start of the gap (a
    run_in_background launch, or a Monitor, with no completion notification yet).

Output is counts, token sums, weighted sums and shares only. No text from any transcript is
printed. With --rows <file> one JSON row per wake (session index, no text) is also written.

usage: idle_wake_scan.py [days=7] [--root DIR] [--rows FILE]
  DIR defaults to ~/.claude/projects
Run it with the project's Python, e.g.:  .venv/bin/python docs/research/scripts/idle_wake_scan.py 7
"""
import glob
import json
import os
import re
import statistics
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime

args = sys.argv[1:]
root = os.path.expanduser("~/.claude/projects")
rows_path = None
days = 7.0
i = 0
while i < len(args):
    if args[i] == "--root":
        root = os.path.expanduser(args[i + 1]); i += 2
    elif args[i] == "--rows":
        rows_path = args[i + 1]; i += 2
    else:
        days = float(args[i]); i += 1

CTX_MIN = 200_000
COMPACT_CTX = 40_000
COMPACT_OUT = 4_000
GAPS = [5, 20, 45, 60, 120]
BUCKETS = [(5, 20), (20, 45), (45, 60), (60, 120), (120, 10**9)]
W_IN, W_OUT, W_CR, W_CW5, W_CW1H = 1.0, 5.0, 0.1, 1.25, 2.0
CLASSES = ["person", "bg-notif", "peer", "hook", "toolres", "unknown"]
SUM = re.compile(r"<summary>(.*?)</summary>", re.S)
TUID = re.compile(r"<tool-use-id>(.*?)</tool-use-id>")


def ts_of(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


def cost(inp, out, cr, cw5, cw1h, cwplain=0):
    return inp * W_IN + out * W_OUT + cr * W_CR + cw5 * W_CW5 + cw1h * W_CW1H + cwplain * W_CW5


def origin_class(rec_origin):
    k = (rec_origin or {}).get("kind") if isinstance(rec_origin, dict) else None
    return {"task-notification": "bg-notif", "peer": "peer", "human": "person"}.get(k)


def text_of(c):
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        return " ".join(b.get("text", "") for b in c if isinstance(b, dict) and b.get("type") == "text")
    return ""


def trigger_class(rec):
    """Class of a non-assistant record as the start of a turn, or None if it is not one."""
    t = rec.get("type")
    if t == "user":
        c = (rec.get("message") or {}).get("content")
        if isinstance(c, list) and any(isinstance(b, dict) and b.get("type") == "tool_result" for b in c):
            return "toolres"
        s = text_of(c).lstrip()
        oc = origin_class(rec.get("origin"))
        if oc:
            return oc
        if "task-notification" in s[:800]:
            return "bg-notif"
        if s.lower().startswith("stop hook feedback"):
            return "hook"
        if s.startswith("<local-command") or rec.get("isMeta"):
            return None
        return "person"
    if t == "attachment":
        a = rec.get("attachment") or {}
        at = a.get("type")
        if at == "queued_command":
            oc = origin_class(a.get("origin"))
            if oc:
                return oc
            p = str(a.get("prompt", ""))
            if "task-notification" in p[:800]:
                return "bg-notif"
            if "<cross-session-mes" in p[:200] or p.startswith("set-agent-comm"):
                return "peer"
            return "person"
        if at == "hook_blocking_error":
            return "hook"
    return None


cutoff = time.time() - days * 86400
files = [f for f in glob.glob(root + "/**/*.jsonl", recursive=True)
         if os.path.getmtime(f) >= cutoff and "subagents" not in f.split(os.sep)]
NEED = ('"type":"assistant"', '"type":"user"', "queued_command", "hook_blocking_error")

sessions = []  # each: list of request dicts in time order
for fi, f in enumerate(files):
    reqs = []
    byrid = {}
    since = []  # trigger classes since the previous assistant record
    open_bg, open_mon = {}, {}
    snap = (0, 0)  # open tasks after the previous request's last record
    cur_snap_for_next = (0, 0)
    last_rid = None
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
                # background launches in this record
                for b in msg.get("content") or []:
                    if isinstance(b, dict) and b.get("type") == "tool_use":
                        inp = b.get("input") or {}
                        if b.get("name") == "Monitor":
                            open_mon[b["id"]] = 1
                        elif inp.get("run_in_background"):
                            open_bg[b["id"]] = 1
                prev = byrid.get(rid)
                if prev is not None:
                    prev["end"] = max(prev["end"], ts)
                    prev["out"] = max(prev["out"], u.get("output_tokens", 0) or 0)
                    snap = (len(open_bg), len(open_mon))
                    continue
                cc = u.get("cache_creation") or {}
                cw = u.get("cache_creation_input_tokens", 0) or 0
                cw5 = cc.get("ephemeral_5m_input_tokens", 0) or 0
                cw1h = cc.get("ephemeral_1h_input_tokens", 0) or 0
                trig = None
                for c in reversed(since):
                    if c != "toolres":
                        trig = c; break
                if trig is None and since:
                    trig = "toolres"
                r = {"ts": ts, "end": ts, "in": u.get("input_tokens", 0) or 0,
                     "cr": u.get("cache_read_input_tokens", 0) or 0, "cw": cw,
                     "cw5": cw5, "cw1h": cw1h, "cwp": max(0, cw - cw5 - cw1h),
                     "out": u.get("output_tokens", 0) or 0, "trig": trig or "unknown",
                     "open_bg": snap[0], "open_mon": snap[1]}
                byrid[rid] = r
                reqs.append(r)
                since = []
                snap = (len(open_bg), len(open_mon))
            else:
                if t == "user" and not rec.get("isSidechain"):
                    c = (rec.get("message") or {}).get("content")
                    s = text_of(c)
                    if "<task-notification>" in s[:800] and "monitor event" not in s[:1500].lower():
                        m = TUID.search(s)
                        if m:
                            open_bg.pop(m.group(1), None); open_mon.pop(m.group(1), None)
                elif t == "attachment":
                    p = str((rec.get("attachment") or {}).get("prompt", ""))
                    if "<task-notification>" in p[:800] and "monitor event" not in p[:1500].lower():
                        m = TUID.search(p)
                        if m:
                            open_bg.pop(m.group(1), None); open_mon.pop(m.group(1), None)
                tc = trigger_class(rec)
                if tc:
                    since.append(tc)
    # the snapshot used for "open at gap start" is the one taken at the END of the previous
    # request; recompute here: request k carries the state after request k-1.
    sessions.append((fi, reqs))

# open_* stored in r were the state after the previous request's last record (snap), good.

wakes = []  # (session, idx, gap_min, wake dict, following list per G computed later)
sess_reqs = {fi: reqs for fi, reqs in sessions}
for fi, reqs in sessions:
    for k in range(1, len(reqs)):
        r, p = reqs[k], reqs[k - 1]
        gap = (r["ts"] - p["end"]) / 60.0
        ctx = r["in"] + r["cr"] + r["cw"]
        if gap >= GAPS[0] and ctx >= CTX_MIN:
            wakes.append((fi, k, gap, ctx))


def bucket_of(g):
    for lo, hi in BUCKETS:
        if lo <= g < hi:
            return f"{lo}-{hi}" if hi < 10**9 else f"{lo}+"


def req_cost(r):
    return cost(r["in"], r["out"], r["cr"], r["cw5"], r["cw1h"], r["cwp"])


def hyp_wake_cost(r):
    ctx = r["in"] + r["cr"] + r["cw"]
    sh = r["cw"] / ctx if ctx else 0
    # same cold share on a 40k context; write mix kept as measured
    cwt = COMPACT_CTX * sh
    mix = (r["cw5"] * W_CW5 + r["cw1h"] * W_CW1H + r["cwp"] * W_CW5) / r["cw"] if r["cw"] else W_CW5
    return r["in"] * W_IN + r["out"] * W_OUT + cwt * mix + (COMPACT_CTX - cwt) * W_CR


def following(reqs, k, G):
    """Requests after wake k until next gap >= G minutes or end."""
    out = []
    for j in range(k + 1, len(reqs)):
        if (reqs[j]["ts"] - reqs[j - 1]["end"]) / 60.0 >= G:
            break
        out.append(reqs[j])
    return out


def hyp_follow_cost(wake, fol):
    wctx = wake["in"] + wake["cr"] + wake["cw"]
    tot = 0.0
    for r in fol:
        ctx = r["in"] + r["cr"] + r["cw"]
        hctx = max(0, COMPACT_CTX + ctx - wctx)
        crh = min(r["cr"], max(0, hctx - r["cw"] - r["in"]))
        tot += cost(r["in"], r["out"], crh, r["cw5"], r["cw1h"], r["cwp"])
    return tot


def M(x):
    return f"{x / 1e6:.2f}M"


def pct(a, b):
    return f"{100 * a / b:.0f}%" if b else "-"


t0 = time.time()
print(f"files={len(files)} sessions={len(sessions)} requests={sum(len(r) for _, r in sessions)} days={days}")
print(f"wakes (gap>=5 min, ctx>={CTX_MIN}) = {len(wakes)}")

# --- by gap bucket: cache-creation share, triggers
print("\nTABLE 1  wakes by gap bucket: cold share and trigger class")
hdr = "bucket      wakes  ctx_sum  cw_sum   cr_sum   cw_share  wakes_cw>50%  " + "  ".join(f"{c:>8}" for c in CLASSES)
print(hdr)
byb = defaultdict(list)
for fi, k, gap, ctx in wakes:
    byb[bucket_of(gap)].append((fi, k, gap, ctx))
for lo, hi in BUCKETS:
    b = f"{lo}-{hi}" if hi < 10**9 else f"{lo}+"
    ws = byb.get(b, [])
    ctxs = sum(c for *_, c in ws)
    cws = sum(sessions_r["cw"] for sessions_r in (sess_reqs[fi][k] for fi, k, g, c in ws))
    crs = sum(sess_reqs[fi][k]["cr"] for fi, k, g, c in ws)
    cold = sum(1 for fi, k, g, c in ws if sess_reqs[fi][k]["cw"] > 0.5 * c)
    cl = Counter(sess_reqs[fi][k]["trig"] for fi, k, g, c in ws)
    print(f"{b:<10} {len(ws):>6} {M(ctxs):>8} {M(cws):>7} {M(crs):>8} {pct(cws, ctxs):>9} {pct(cold, len(ws)):>12}  "
          + "  ".join(f"{cl.get(c, 0):>8}" for c in CLASSES))

print("\nTABLE 2  trigger class x gap bucket: wakes and cold share (cw / ctx)")
for c in CLASSES:
    cells = []
    for lo, hi in BUCKETS:
        b = f"{lo}-{hi}" if hi < 10**9 else f"{lo}+"
        ws = [(fi, k, g, cx) for fi, k, g, cx in byb.get(b, []) if sess_reqs[fi][k]["trig"] == c]
        cws = sum(sess_reqs[fi][k]["cw"] for fi, k, g, cx in ws)
        cts = sum(cx for *_, cx in ws)
        cells.append(f"{b}: {len(ws)} ({pct(cws, cts)})")
    print(f"{c:<9} " + " | ".join(cells))

print("\nTABLE 3  per minimum gap G: first request after the gap")
print("G     wakes sessions  cw_sum   cr_sum  cw_share  cost_real  cost_at_40k  upper_bound_saving")
for G in GAPS:
    ws = [(fi, k, g, c) for fi, k, g, c in wakes if g >= G]
    ss = {fi for fi, *_ in ws}
    cws = sum(sess_reqs[fi][k]["cw"] for fi, k, g, c in ws)
    crs = sum(sess_reqs[fi][k]["cr"] for fi, k, g, c in ws)
    cts = sum(c for *_, c in ws)
    real = sum(req_cost(sess_reqs[fi][k]) for fi, k, g, c in ws)
    hyp = sum(hyp_wake_cost(sess_reqs[fi][k]) for fi, k, g, c in ws)
    print(f"{G:<5} {len(ws):>5} {len(ss):>8} {M(cws):>7} {M(crs):>8} {pct(cws, cts):>9} {M(real):>10} {M(hyp):>12} {M(real - hyp):>12}")

print("\nTABLE 4  per G: wakes by trigger class (all) and open own background task at gap start")
print("G     " + "  ".join(f"{c:>8}" for c in CLASSES) + "   | open_bg  open_monitor_only  none   (non-person, non-toolres wakes)  sessions_with_wake  sessions_nonperson")
for G in GAPS:
    ws = [(fi, k, g, c) for fi, k, g, c in wakes if g >= G]
    cl = Counter(sess_reqs[fi][k]["trig"] for fi, k, g, c in ws)
    npw = [(fi, k) for fi, k, g, c in ws if sess_reqs[fi][k]["trig"] not in ("person", "toolres")]
    ob = sum(1 for fi, k in npw if sess_reqs[fi][k]["open_bg"] > 0)
    om = sum(1 for fi, k in npw if sess_reqs[fi][k]["open_bg"] == 0 and sess_reqs[fi][k]["open_mon"] > 0)
    nn = len(npw) - ob - om
    sa = len({fi for fi, *_ in ws}); sn = len({fi for fi, k in npw})
    print(f"{G:<5} " + "  ".join(f"{cl.get(c, 0):>8}" for c in CLASSES) + f"   | {ob:>7} {om:>17} {nn:>6}   {'':>35} {sa:>6} {sn:>6}")

print("\nTABLE 5  non-person wakes (bg-notif, peer, hook, unknown; toolres excluded): turns after the wake and compact net")
print("G   wakes  fol_req_total  fol_median  fol_cost_real  fol_cost_hyp  wake_saving  fol_saving  compact_cost  NET   NET_with_40k_write")
sel = {"bg-notif", "peer", "hook", "unknown"}
rowsout = []
for G in GAPS:
    ws = [(fi, k, g, c) for fi, k, g, c in wakes if g >= G and sess_reqs[fi][k]["trig"] in sel]
    nf, folcounts, fr, fh_, wsav, ccost, cwrite = 0, [], 0.0, 0.0, 0.0, 0.0, 0.0
    for fi, k, g, c in ws:
        reqs = sess_reqs[fi]
        fol = following(reqs, k, G)
        folcounts.append(len(fol))
        fr += sum(req_cost(x) for x in fol)
        fh_ += hyp_follow_cost(reqs[k], fol)
        wsav += req_cost(reqs[k]) - hyp_wake_cost(reqs[k])
        pctx = reqs[k - 1]["in"] + reqs[k - 1]["cr"] + reqs[k - 1]["cw"]
        ccost += pctx * W_CR + COMPACT_OUT * W_OUT
        cwrite += COMPACT_CTX * W_CW5
    sav = wsav + (fr - fh_)
    med = statistics.median(folcounts) if folcounts else 0
    print(f"{G:<4} {len(ws):>5} {sum(folcounts):>13} {med:>10} {M(fr):>14} {M(fh_):>13} {M(wsav):>11} {M(fr - fh_):>10} {M(ccost):>12} {M(sav - ccost):>8} {M(sav - ccost - cwrite):>12}")

print("\nTABLE 6  same, by trigger class for G=20 and G=45 (net of one compact per wake)")
for G in (20, 45):
    for c in ["person", "bg-notif", "peer", "hook", "unknown", "toolres"]:
        ws = [(fi, k, g, cx) for fi, k, g, cx in wakes if g >= G and sess_reqs[fi][k]["trig"] == c]
        sav = ccost = 0.0
        for fi, k, g, cx in ws:
            reqs = sess_reqs[fi][k]; rr = sess_reqs[fi]
            fol = following(rr, k, G)
            sav += req_cost(rr[k]) - hyp_wake_cost(rr[k]) + sum(req_cost(x) for x in fol) - hyp_follow_cost(rr[k], fol)
            pp = rr[k - 1]
            ccost += (pp["in"] + pp["cr"] + pp["cw"]) * W_CR + COMPACT_OUT * W_OUT
        print(f"G={G:<4}{c:<9} wakes={len(ws):>4}  saved={M(sav):>8}  compact_cost={M(ccost):>8}  net={M(sav - ccost):>8}")

if rows_path:
    with open(rows_path, "w") as o:
        for fi, k, g, c in wakes:
            r = sess_reqs[fi][k]
            o.write(json.dumps({"session": fi, "idx": k, "gap_min": round(g, 2), "ctx": c, "cw": r["cw"], "cr": r["cr"],
                                "trig": r["trig"], "open_bg": r["open_bg"], "open_mon": r["open_mon"], "ts": r["ts"]}) + "\n")
print(f"\nanalysis time {time.time() - t0:.1f}s")
