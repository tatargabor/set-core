#!/usr/bin/env python3
"""Where the tokens went: a read-only measurement over this machine's Claude Code session records.

    scripts/session-spend.py [--hours 24]

Reads `~/.claude/projects/*/*.jsonl` (main sessions) and `*/*/subagents/*.jsonl` with their
`.meta.json`. Calls no model and writes nothing. Requests are de-duplicated by message id and request
id (a streamed message is recorded more than once). "Weighted" is a price-weighted token count:
input + 1.25 x cache write + 0.1 x cache read + 5 x output. It compares runs with each other; it is not
a bill. Project names are not printed: the output may be pasted into a public file.

The baseline this was written for is in docs/research/token-usage-2026-12-07.md.
"""
from __future__ import annotations

import argparse
import collections
import glob
import json
import os
import re
import time
from datetime import datetime

CONTEXT_KEYS = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")


def weighted(u: dict) -> float:
    return (u.get("input_tokens", 0) + 1.25 * u.get("cache_creation_input_tokens", 0)
            + 0.1 * u.get("cache_read_input_tokens", 0) + 5 * u.get("output_tokens", 0))


def kind_of(first_prompt: str, entrypoint) -> str:
    """How a main session began, from its first user message."""
    text = (first_prompt or "").strip()[:900]
    if "<command-name>" in text:
        return "slash command"
    if re.search(r"mandate", text, re.I):
        return "fleet-started (desk)" if re.search(r"desk", text, re.I) else "fleet-started (work agent)"
    if text.startswith("You are a READER"):
        return "reader (headless)"
    if entrypoint == "sdk-cli":
        return "headless"
    return "hand-started"


def scan(path: str, since: float) -> dict:
    seen, ctxs, first, entry, total, model = set(), [], None, None, 0.0, "?"
    parts = [0.0, 0.0, 0.0, 0.0]
    with open(path, errors="replace") as handle:
        for line in handle:
            if first is not None and '"usage"' not in line:
                continue
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            msg = rec.get("message") or {}
            if first is None and rec.get("type") == "user":
                content = msg.get("content")
                first = content if isinstance(content, str) else " ".join(
                    x.get("text", "") for x in content if isinstance(x, dict)) if isinstance(content, list) else ""
                entry = rec.get("entrypoint")
            usage = msg.get("usage")
            if not isinstance(usage, dict) or rec.get("type") != "assistant":
                continue
            key = (msg.get("id"), rec.get("requestId"))
            if key in seen:
                continue
            seen.add(key)
            try:
                at = datetime.fromisoformat(str(rec.get("timestamp")).replace("Z", "+00:00")).timestamp()
            except ValueError:
                continue
            if at < since:
                continue
            ctxs.append(sum(int(usage.get(k) or 0) for k in CONTEXT_KEYS))
            total += weighted(usage)
            for i, value in enumerate((usage.get("input_tokens", 0), 1.25 * usage.get("cache_creation_input_tokens", 0),
                                       0.1 * usage.get("cache_read_input_tokens", 0), 5 * usage.get("output_tokens", 0))):
                parts[i] += value
            model = re.sub(r"^claude-|-\d+-\d+.*$", "", msg.get("model") or "?")
    return {"ctxs": ctxs, "first": first or "", "entry": entry, "weighted": total, "model": model, "parts": parts}


def median(values):
    return sorted(values)[len(values) // 2] if values else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--hours", type=float, default=24.0)
    args = parser.parse_args()
    root = os.path.expanduser("~/.claude/projects")
    since = time.time() - args.hours * 3600
    m = lambda n: f"{n / 1e6:7.1f}M"  # noqa: E731

    mains = []
    for path in glob.glob(os.path.join(root, "*", "*.jsonl")):
        if os.path.getmtime(path) >= since:
            got = scan(path, since)
            if got["ctxs"]:
                mains.append(got)
    total = sum(s["weighted"] for s in mains) or 1.0
    parts = [sum(s["parts"][i] for s in mains) for i in range(4)]
    requests = sum(len(s["ctxs"]) for s in mains)
    big_requests = sum(1 for s in mains for c in s["ctxs"] if c > 200_000)
    print(f"MAIN SESSIONS, last {args.hours:g} h: {len(mains)} sessions, {requests} requests, {m(total).strip()} weighted")
    print("  split: fresh input %.0f%%, cache write %.0f%%, cache read %.0f%%, output %.0f%%"
          % tuple(100 * p / (sum(parts) or 1) for p in parts))
    print(f"  requests above 200k context: {big_requests} of {requests} ({100 * big_requests / (requests or 1):.0f}%)")
    groups = collections.defaultdict(list)
    for s in mains:
        groups[kind_of(s["first"], s["entry"])].append(s)
    print(f"  {'began as':28} {'sessions':>8} {'weighted':>9} {'share':>6} {'first request (median)':>23} {'peak (median)':>14}")
    for kind, rows in sorted(groups.items(), key=lambda kv: -sum(r["weighted"] for r in kv[1])):
        w = sum(r["weighted"] for r in rows)
        print(f"  {kind:28} {len(rows):8d} {m(w)} {100 * w / total:5.0f}% {median([r['ctxs'][0] for r in rows]) / 1e3:22.0f}k"
              f" {median([max(r['ctxs']) for r in rows]) / 1e3:13.0f}k")

    subs = []
    for path in glob.glob(os.path.join(root, "*", "*", "subagents", "*.jsonl")):
        if os.path.getmtime(path) < since:
            continue
        got = scan(path, since)
        if not got["ctxs"]:
            continue
        try:
            with open(path[:-6] + ".meta.json", encoding="utf-8") as handle:
                got["type"] = json.load(handle).get("agentType") or "(no type)"
        except (OSError, ValueError):
            got["type"] = "(no meta)"
        subs.append(got)
    stotal = sum(s["weighted"] for s in subs) or 1.0
    grew = [s for s in subs if s["ctxs"][0] <= 150_000 and max(s["ctxs"]) > 200_000]
    born = [s for s in subs if s["ctxs"][0] > 150_000]
    print(f"\nSUBAGENTS, last {args.hours:g} h: {len(subs)} runs, {m(stotal).strip()} weighted (on top of the main sessions)")
    print(f"  started above 150k: {len(born)} runs, {m(sum(s['weighted'] for s in born)).strip()}"
          f" | grew past 200k: {len(grew)} runs, {m(sum(s['weighted'] for s in grew)).strip()}"
          f" ({100 * sum(s['weighted'] for s in grew) / stotal:.0f}%)")
    sgroups = collections.defaultdict(list)
    for s in subs:
        sgroups[(s["type"], s["model"])].append(s)
    print(f"  {'agent type':26} {'model':8} {'runs':>4} {'weighted':>9} {'share':>6} {'requests':>8} {'first (median)':>15} {'peak (median)':>14}")
    for (kind, model), rows in sorted(sgroups.items(), key=lambda kv: -sum(r["weighted"] for r in kv[1]))[:12]:
        w = sum(r["weighted"] for r in rows)
        print(f"  {kind[:26]:26} {model[:8]:8} {len(rows):4d} {m(w)} {100 * w / stotal:5.0f}% {sum(len(r['ctxs']) for r in rows):8d}"
              f" {median([r['ctxs'][0] for r in rows]) / 1e3:14.0f}k {median([max(r['ctxs']) for r in rows]) / 1e3:13.0f}k")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
