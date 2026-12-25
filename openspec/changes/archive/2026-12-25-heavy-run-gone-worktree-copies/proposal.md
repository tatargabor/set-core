## Why

The runner never removed its copies from a host: each worktree left 0.3-1.1 GB behind after it was
deleted here, and a host filled up again hours after a hand clean-up (B-419, measured 2026-12-25).

## What Changes

- The runner records which tree each synced copy came from, and before a run on a host removes the
  copies (and prepare marks) of trees that are gone from this machine.
- A copy holding changed or untracked content the repository does not have is kept and named once.

## Capabilities

### Modified Capabilities
- `heavy-run-offload`: copies of removed worktrees leave the host.

## Impact

`lib/set_orch/heavy_runs.py`. Copies made before this change have no record and are not touched.
