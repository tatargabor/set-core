## Why

Owner, 2026-12-07: „ez remote kellene berelt gepen fsson", „IRJUK BE NEHOGY VARJON … MENJEN REMOTE GEPRE".
`--local --because` let a run stay here whatever the reason said. Measured that day in the ledger:
most reasons were that the worktree exists only on this machine, although the runner syncs a
worktree to a host; a 10-second measurement waited 15 minutes for one of the two local slots while
the rented host had 7 of 8 free.

## What Changes

- Under `heavy_runs.prefer remote`, for an opted-in git tree with a qualifying host, `--local` is
  ignored: the run is decided like any other, and the runner and the ledger say so.
- Exception: a command that names a path only this machine has cannot work on a host, so
  `--local` is honoured for it, with `--because` as before.
- The gate's refusal says not to add `--local`.

## Capabilities

### Modified Capabilities
- `heavy-run-offload`: what `--local` does under `prefer remote`.

## Impact

`lib/set_orch/heavy_runs.py`, `bin/set-run-heavy` (help text), unit tests. A command whose OUTPUT
is needed on this machine, or that depends on a local service, a git-ignored file or the caller's
environment, is no longer kept here by `--local` alone: nothing of these reaches a host and nothing
is copied back. The ledgered way to stay is to name the tree by its full path, with `--because`.
