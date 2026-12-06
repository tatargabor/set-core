## Why

When the process table cannot be read, the count of direct heavy runs was 0, so a blind machine
read as an idle one and admitted local heavy runs (bug register B-339). The owner decided on
2026-12-06: an unreadable table counts as SATURATED, because heavy runs should go out to a host by
default.

## What Changes

- `direct_runs()` returns `None` (unknown) instead of 0 when the process table cannot be read or
  judging it fails. `decide` and `saturated` treat `None` as "no local room".
- A run that cannot go to a host and meets an unreadable table waits at most `heavy_runs.max_wait_s`
  (counted like the full-host wait), then takes a local slot; the ledger `why` says so. One WARNING
  per run.
- `set-run-heavy --status` says an unreadable table is counted as saturated.

## Capabilities

### Modified Capabilities
- `heavy-run-offload`: the direct-run count, the local-room check and the agent gate.

## Impact

`lib/set_orch/heavy_runs.py`, `bin/set-run-heavy`, `tests/unit/test_heavy_runs.py`.
