## Why

The fleet header's usage chart counts the Claude Code transcripts of this machine only, and
Claude also runs on other machines the operator reaches over ssh (a heavy-run host, a test
machine). The owner asked, 2026-12-06, for the same chart to be able to show such a host:
„o most épített token % fogyasztó chartot ott is ki kellene tudni tenni”. Today the question
"what does that host spend, and on which model" needs a hand-run scan script.

## What Changes

- A machine-config list, `usage_history.hosts`, names the hosts whose usage is read. It is
  empty by default, so nothing is contacted until the operator opts a host in. An entry is the
  name of a `heavy_runs.hosts` entry (its ssh alias is reused) or its own `{name, ssh}` pair.
  Hosts never come from code or from a committed file.
- A second collector reads each listed host every five minutes: it sends the local collector's
  own source file over ssh to the host's `python3`, which scans the calling user's transcripts
  there and prints counts per 5-minute bucket and model family. The same code counts on both
  sides, so a request is keyed and weighted the same way. Nothing is written on the host.
- `GET /api/usage/history` takes `source`: `local` (the default, today's answer), a host's
  name, or `all` (this machine plus every host that has counts). Every answer lists the
  sources with each one's state, so a host that cannot be reached is named as such and is
  never drawn as a quiet one.
- The chart's detail gets a source choice (this machine / a host / all) when at least one
  host is configured, remembers it, marks a host that is unreachable, not read yet or shown
  with old counts, and says that other accounts on a host are not included.
- Only the transcripts of the user the ssh alias signs in as are read. Another account's home
  on the host is not read; the owner said he will ask that account's holder himself.

## Capabilities

### New Capabilities
- `usage-history-remote`: reading token usage from configured remote hosts over ssh, the
  per-host state, and the endpoint's `source` choice.

### Modified Capabilities
- `usage-history`: the "counts only" requirement now also allows the configured source names
  and each source's state in the response.
- `fleet-usage-chart`: a source choice in the detail, the marks for a host that is not a
  current measurement, and the note about other accounts.

## Impact

- `lib/set_orch/usage/history.py`: an export of the raw buckets, a report entry point when the
  file is run as a script, and the range folding shared by local, host and merged answers.
- `lib/set_orch/usage/remote.py` (new): the remote collector, the ssh scan and the report check.
- `lib/set_orch/api/usage.py`, `lib/set_orch/server.py`: the `source` parameter, start and stop.
- `web/src/lib/fleetUsageHistory.ts`, `web/src/components/FleetUsageChart.tsx`,
  `web/src/components/FleetUsageStrip.tsx`: the source choice and its marks.
- Machine config: the new key `usage_history.hosts`; `heavy_runs.hosts` is read, not changed.
- A listed host needs `python3` (3.7 or newer) on the ssh user's path. No install on the host.
- Every five minutes one ssh connection per listed host, and one full scan of that user's
  transcripts of the last eight days on the host.
