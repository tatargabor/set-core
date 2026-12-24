## Why

A host whose disk was full (319 MB free) kept being chosen, and every run sent there failed with
ENOSPC, which reads as a test failure (B-419, measured 2026-12-24).

## What Changes

- Before a run is synced to a host, the runner reads the free space of the copy root, the home
  directory and `/tmp`; under `min_free_gb` (per host, default 3, 0 = off) the host is skipped and
  the reason printed.

## Capabilities

### Modified Capabilities
- `heavy-run-offload`: a host short of disk space takes no run.

## Impact

`lib/set_orch/heavy_runs.py`; one more ssh call per offloaded run.
