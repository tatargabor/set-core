## Context

`lib/set_orch/usage/history.py` holds `UsageHistory`: one thread scans the local transcripts
every minute into 5-minute buckets per model family, in memory, and `snapshot(range)` folds
them into the endpoint's answer. The module imports the standard library only.
`lib/set_orch/heavy_runs.py` already reaches hosts over ssh: `hosts()` reads `heavy_runs.hosts`
(name + ssh alias) and `SSH_OPTS` is batch mode with an 8-second connect timeout.

The request came with two constraints from the session that relayed it: a host name is machine
config, never code or a committed file; and another account's transcripts on a host are not
read. The owner confirmed the second one: he asks that account's holder himself.

A hand measurement on the first candidate host found three model requests in seven days for
the calling user, so the first real answer will be nearly empty. That is the expected result,
and the reason the "other accounts are not included" sentence is part of the screen.

## Goals / Non-Goals

**Goals:**
- The chart can show a host's usage, alone or summed with this machine's.
- One implementation of the counting, so a host and this machine cannot drift apart.
- A host that was not read is told apart from a host that spent nothing, on every path.
- Nothing about a host reaches the repository; nothing is written on a host.

**Non-Goals:**
- Reading another account's home on a host.
- An agent, a service or a state file on a host.
- Incremental scans of a host (see Decisions).
- Counting one request once across sources.

## Decisions

**The host runs the local collector's own file.** The scan is
`ssh <opts> -- <alias> python3 -` with `history.py` itself as standard input; the file gets a
`__main__` block that makes one pass and prints `export()` as JSON. Alternative: a separate
small scan script (the hand-run research script is one). Rejected because the research script
had already drifted once (it keyed on `requestId` only and read GLM as unused); two
implementations of "a request is counted once" are two chances for that. Cost: `history.py`
must stay standard-library-only and run on the host's Python (3.7 or newer); a test runs the
file as a script and compares its report with the in-process export.

**The ssh process reads the file directly.** `stdin` is the opened source file, not a pipe the
server writes: no pipe-buffer limit to think about, no writer thread. `stderr` goes to
`/dev/null`: a traceback can quote a directory, and what is never read cannot be logged.

**A full scan every round, the host's counts replaced as a whole.** The host keeps no state
and the server keeps no per-file offsets for it. Alternative: ask only for records since the
last scan and merge. Rejected: a request first counted before the cut whose later line lands
after it would be counted twice, and fixing that needs the request keys on one side or the
other. The cost of the simple form is one full pass over eight days of that user's transcripts
every five minutes on the host; on this machine a cold pass over a heavy user's transcripts
took about 15 seconds. The interval is 300 seconds for that reason; the chart's buckets are
five minutes or wider, so nothing finer would be seen.

**`usage_history.hosts` references `heavy_runs.hosts` by name.** A heavy-run host is not
always a host where Claude runs, and scanning every one of them costs an ssh each round, so
the usage list is its own opt-in. A string entry reuses the heavy-run entry's alias, so the
alias lives in one place; an object entry covers a host that is not a heavy-run host.

**`source` is a query parameter and the default is `local`.** The existing answer and the
existing chart keep working unchanged. `sources` is added to every answer, so the screen learns
which hosts exist and how each one is without a second endpoint. `local` and `all` are reserved
names; a host may not take them.

**For `all`, the top-level `state` is the local collector's.** The existing marks of the chart
keep their meaning; the hosts' conditions travel in `sources` and get their own mark. A host in
`scanning` adds nothing to the sum; a `ready` host with an error adds its last good counts and
is named as old.

**The report is checked as untrusted input.** It feeds the same `_figures` arithmetic an
unbounded figure once took down with a 500. The cell ceiling is 10^15, above the per-record
10^12 because a cell is a sum. One bad cell rejects the whole report: a partly counted report
is an under-count nobody can see.

**One reader loop handles the time limit, the stop and the size cap.** `select` on the ssh
process's stdout with a short timeout; each turn checks the stop event, the deadline and the
bytes read so far. On any of the three the process is terminated, then killed if it does not
leave.

**Shared folding.** `snapshot()` is split: a module-level function builds the answer from
`(buckets, models, state, scanned_at, last_error, counters, range, now)`. The local collector,
a host and the merged `all` call the same function, so the three answers cannot differ in shape.

**The screen: the choice lives in the detail.** The header's line has no room (it already wraps
at 1280 px). The line gets only a 16 px mark when the source is not this machine.

## Risks / Trade-offs

- [The host's Python is older than 3.7, or `python3` is not on the non-interactive path] →
  the scan exits non-zero and the host shows `scan-failed`; nothing is counted wrongly.
- [A busy host pays a full scan every five minutes] → measured on the first real host as part
  of the tasks; the interval is one constant.
- [`history.py` gains an import outside the standard library and the host scan breaks] → the
  script test runs the file with `python3 -I -S`-style isolation from the repository's packages.
- [The same account's sessions on two machines are summed, not deduplicated] → stated in the
  spec; transcripts are per machine, so the same request key on two machines is not expected.
- [An unreachable host costs up to 8 seconds of connect timeout per round] → hosts are scanned
  on their own thread, one after the other; the endpoint never waits for a scan.
- [A host name appears in the endpoint's answer and in the browser's storage] → both are on
  this machine; the name is the operator's own label, and the alias never leaves the server.

## Migration Plan

No migration: the key is unset everywhere, so behaviour is unchanged until a host is listed.
The running dashboard needs a restart of its service to load the new code. Rollback is
`set-config` with an empty list, or reverting the commit.

## Open Questions

- Whether another account's usage on a host is ever read is the owner's to settle with that
  account's holder. This change reads none of it and says so on the screen.
