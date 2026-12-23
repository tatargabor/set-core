## Why

B-387. Under `heavy_runs.prefer remote`, a host just over `max_load_per_core` (often the last run's
load still decaying) sent the next heavy run to this machine at once. Measured 2026-12-22: local load
62. Reported again 2026-12-23 by a consumer project's session.

## What Changes

A reachable host that is over its load limit is waited for like a host with no free slot, bounded by
`heavy_runs.max_wait_s`. An unreachable host still causes no wait.

## Capabilities

### Modified Capabilities

- `heavy-run-offload`: what counts as a host worth waiting for.

## Impact

`lib/set_orch/heavy_runs.py`. A host that stays overloaded now costs up to `max_wait_s` before a run
starts here.
