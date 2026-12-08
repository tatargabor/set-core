#!/usr/bin/env python3
"""The size of a session before and after a compaction, as the runtime recorded it.

Every compaction leaves a `compact_boundary` entry in the session transcript whose
`compactMetadata` carries `trigger` (manual or auto), `preTokens` and `postTokens`.
This reads every transcript under the runtime's projects directory and prints the
count, and the spread of `postTokens` per band of `preTokens`. Counts only: no
session id, no project name, no text.

    python3 docs/research/scripts/compact_size_scan.py [--since YYYY-MM-DD] [--dir PATH]

`postTokens` is the compacted conversation. The next request also carries the system
prompt, the tool list, the rule files and whatever the session reads again. With
`--first-request` the script also reads the usage of the first main-thread answer after
each boundary (input + cache write + cache read tokens): the size the session really
works at right after a compact. A boundary with no answer after it is counted apart.
"""
import argparse
import collections
import json
import os
import sys

BANDS = ((0, 100_000), (100_000, 150_000), (150_000, 200_000), (200_000, 300_000),
         (300_000, 10_000_000))


def boundaries(root):
    for folder, _dirs, files in os.walk(root):
        for name in files:
            if not name.endswith(".jsonl"):
                continue
            try:
                with open(os.path.join(folder, name), encoding="utf-8", errors="replace") as handle:
                    pending = None
                    for line in handle:
                        if pending is not None and '"usage"' in line and '"assistant"' in line:
                            first = first_request_size(line)
                            if first:
                                yield pending + (first,)
                                pending = None
                        if '"compact_boundary"' not in line:
                            continue
                        try:
                            entry = json.loads(line)
                        except ValueError:
                            continue
                        meta = entry.get("compactMetadata") or {}
                        if entry.get("subtype") == "compact_boundary" \
                                and meta.get("preTokens") and meta.get("postTokens"):
                            if pending is not None:
                                yield pending + (None,)
                            pending = (str(entry.get("timestamp") or "")[:10], meta.get("trigger"),
                                       int(meta["preTokens"]), int(meta["postTokens"]))
                    if pending is not None:
                        yield pending + (None,)
            except OSError:
                print(f"unreadable transcript skipped: {name[:8]}", file=sys.stderr)


def first_request_size(line):
    """Input side of one main-thread answer, or 0 when the line is not one."""
    try:
        entry = json.loads(line)
    except ValueError:
        return 0
    if entry.get("type") != "assistant" or entry.get("isSidechain"):
        return 0
    usage = (entry.get("message") or {}).get("usage") or {}
    return sum(int(usage.get(key) or 0) for key in
               ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))


def quantile(ordered, share):
    return ordered[min(len(ordered) - 1, int(len(ordered) * share))]


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--since", default="", help="only compactions on or after this day")
    parser.add_argument("--dir", default=os.path.expanduser("~/.claude/projects"))
    parser.add_argument("--first-request", action="store_true",
                        help="also print the size of the first request after each compaction")
    args = parser.parse_args()
    rows = [r for r in boundaries(args.dir) if r[0] >= args.since]
    if not rows:
        print("no compaction with both figures found: nothing is measured, this is not a zero")
        return 1
    print(f"compactions: {len(rows)} · by trigger {dict(collections.Counter(r[1] for r in rows))}"
          f" · by month {dict(sorted(collections.Counter(r[0][:7] for r in rows).items()))}")
    for low, high in BANDS:
        post = sorted(r[3] for r in rows if low <= r[2] < high)
        if post:
            print(f"before {low // 1000}-{high // 1000}k: n {len(post)} · after p10 {quantile(post, .1)}"
                  f" · median {quantile(post, .5)} · p90 {quantile(post, .9)} · max {post[-1]}")
    everything = sorted(r[3] for r in rows)
    under = sum(1 for value in everything if value <= 40_000)
    print(f"all: after median {quantile(everything, .5)} · p90 {quantile(everything, .9)}"
          f" · at or under 40000: {under} of {len(everything)}")
    if args.first_request:
        measured = [r for r in rows if r[4]]
        print(f"first request after a compaction: measured {len(measured)} of {len(rows)}"
              f" · no answer after the boundary: {len(rows) - len(measured)}")
        for low, high in BANDS:
            first = sorted(r[4] for r in measured if low <= r[2] < high)
            if first:
                print(f"before {low // 1000}-{high // 1000}k: n {len(first)} · first request p10"
                      f" {quantile(first, .1)} · median {quantile(first, .5)}"
                      f" · p90 {quantile(first, .9)} · max {first[-1]}")
        if measured:
            first = sorted(r[4] for r in measured)
            extra = sorted(r[4] - r[3] for r in measured)
            for limit in (40_000, 60_000, 80_000, 100_000):
                print(f"  first request at or under {limit}: "
                      f"{sum(1 for v in first if v <= limit)} of {len(first)}")
            print(f"all: first request median {quantile(first, .5)} · p90 {quantile(first, .9)}"
                  f" · first request minus postTokens: median {quantile(extra, .5)}"
                  f" · p10 {quantile(extra, .1)} · p90 {quantile(extra, .9)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
