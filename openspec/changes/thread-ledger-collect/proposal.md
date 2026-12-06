## Why

Work that was asked for and never finished is already written down on this machine, in places
nothing reads together: open OpenSpec changes, handoff files, fleet closing records, requests
between projects, and sessions that were cut off. Measured 2026-12-06
(`docs/research/unfinished-threads-2026-12-06.md`): 383 open changes carry open tasks and 283
of them had not been touched for 14 days; 24 of 157 handoffs written in 31 days never entered
another session; 103 requests between projects failed. The owner asked for a fleet function
that finds such threads: *„megtaláljuk, mik azok a szálak, amik nem lettek befejezve, vagy el
vannak hagyva"*.

This change is the first of four (`thread-ledger-collect`, `-find`, `-judge-act`,
`-meetings-shared`). It needs no model: a script collects what the structured sources already
say and the fleet shows the count.

## What Changes

- A new CLI, `set-threads`, with `scan`, `list`, `status`, `drop`, `later` and `setup`.
- `scan` reads six sources for every registered project that is not archived:
  open OpenSpec changes with open tasks and no commit for a set number of days; handoff files
  no other session took up; fleet closing records that carry open work; work mandates that
  ended without the agent reporting done and that nobody continued; requests between
  projects that failed or are held too long; person-driven sessions that ended inside a tool
  call or on an unanswered prompt.
- Each finding is a **thread**: one record with a stable id, a source, a pointer to where it
  came from, and a state. A thread leaves the open list only with evidence (the change was
  archived, the handoff was taken up) or by the owner's `drop` with a reason. It is never
  deleted.
- The ledger is one file per project under the user's local state directory, outside every
  repository.
- Every source reports per project whether it was read. A source that cannot be read is named;
  it is never shown as zero.
- `GET /api/fleet/threads` and a count in the fleet header, with a panel that lists the
  threads by project and source. Each pointer opens with one click.
- A user timer runs the scan every hour.

## Capabilities

### New Capabilities
- `thread-ledger`: the thread record, the script-only sources, closing on evidence, the ledger's
  place on disk, the `set-threads` command, and the fleet header count.

### Modified Capabilities

None.

## Impact

- New: `bin/set-threads`, `lib/set_orch/threads/` (ledger, sources, cli),
  `lib/set_orch/api/fleet_threads.py`, a header chip and panel in `web/src/components/`,
  unit tests on both sides.
- Reads, never writes: the project registry, each project's git repository and `.set/handoff/`,
  the Claude Code session store, `fleet-closes.json`, `fleet-engagements.json`.
- Writes: `~/.local/state/set-core/threads/` only.
- New local settings under `threads.*` in `set-config`. A user systemd timer.
- `.claude/rules/capability-guide.md` gets one row.
- No model call, no hook, no change to a consumer project.
