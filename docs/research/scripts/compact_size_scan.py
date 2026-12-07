#!/usr/bin/env python3
"""The size of a session before and after a compaction, as the runtime recorded it.

Every compaction leaves a `compact_boundary` entry in the session transcript whose
`compactMetadata` carries `trigger` (manual or auto), `preTokens` and `postTokens`.
This reads every transcript under the runtime's projects directory and prints the
count, and the spread of `postTokens` per band of `preTokens`. Counts only: no
session id, no project name, no text.

    python3 docs/research/scripts/compact_size_scan.py [--since YYYY-MM-DD] [--dir PATH]

`postTokens` is the compacted conversation. The next request also carries the system
prompt, the tool list, the rule files and whatever the session reads again, which this
script does not measure.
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
                    for line in handle:
                        if '"compact_boundary"' not in line:
                            continue
                        try:
                            entry = json.loads(line)
                        except ValueError:
                            continue
                        meta = entry.get("compactMetadata") or {}
                        if entry.get("subtype") == "compact_boundary" \
                                and meta.get("preTokens") and meta.get("postTokens"):
                            yield (str(entry.get("timestamp") or "")[:10], meta.get("trigger"),
                                   int(meta["preTokens"]), int(meta["postTokens"]))
            except OSError:
                print(f"unreadable transcript skipped: {name[:8]}", file=sys.stderr)


def quantile(ordered, share):
    return ordered[min(len(ordered) - 1, int(len(ordered) * share))]


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--since", default="", help="only compactions on or after this day")
    parser.add_argument("--dir", default=os.path.expanduser("~/.claude/projects"))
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
    return 0


if __name__ == "__main__":
    sys.exit(main())
