## Why

On 2026-12-25 two headless coders walked the whole disk for one Postgres program while the machine stood at load 36.
The guard existed only as a user-level hook on one machine and in a consumer plugin; set-core had none. The owner
asked for a gate and a rule. Separately, the one-slot heavy-run host sat idle while runs queued.

## What Changes

- `set-hook-disk-scan`: the one source of the pattern list, for Claude Code and `agy`, now also refusing `/usr`,
  `/var`, `/data`; deployed by `set-deploy-hooks`, and into `agy`'s hooks file by `install.sh`.
- A deployed rule, `disk-search`.
- A host hook gets `SET_HEAVY_RUNNER_PID`, so a host with several slots can count its holders.

## Capabilities

### New Capabilities

- `disk-scan-guard`

### Modified Capabilities

- `heavy-run-offload`

## Impact

`bin/set-hook-disk-scan`, `bin/set-deploy-hooks`, `install.sh`, `templates/core/rules/disk-search.md`,
`lib/set_orch/heavy_runs.py`. Not covered: `agy`'s native search tools and Claude forks started with all hooks off.
