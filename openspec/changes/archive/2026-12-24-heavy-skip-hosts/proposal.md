## Why

A host can lack what one project's prepare needs (measured 2026-12-23: a host with Node 24, a project
that requires 25). Every run was offered to it, failed at prepare and moved on.

## What Changes

A project's `heavy_runs.skip_hosts` names hosts it never uses.

## Capabilities

### Modified Capabilities

- `heavy-run-offload`: host qualification.

## Impact

`lib/set_orch/heavy_runs.py`; machine-local configuration only.
