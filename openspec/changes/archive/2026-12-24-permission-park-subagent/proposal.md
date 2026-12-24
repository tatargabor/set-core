## Why

A background subagent can stop on a permission prompt while the lead session has no open call in its own log. The probe read such a lead as not parked (B-413).

## What Changes

- `permission-park` also reads a lead that is `waiting` for a permission with no open call, dated by the runtime stamp.

## Capabilities

### Modified Capabilities
- `fleet-watchdog`: what counts as parked.

## Impact

`lib/set_orch/fleet_watchdog/probes.py`.
