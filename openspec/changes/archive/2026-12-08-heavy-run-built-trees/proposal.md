## Why

Three measured gaps, reported 2026-12-08 by consumer projects: a tree a script builds out of a
project (a release extract, a generated site) has its own origin and so ran on this machine; the
agent gate missed heavy forms and refused light ones; and a sync deleted what the host's own
prepare had installed when the local tree had no copy of it.

## What Changes

- A built tree declares its source project in its own `.git/config`; its copy leaves the host when
  its run ends.
- The gate's default forms are widened for builds and type checks and narrowed for one sub-check
  and for a few named test files.
- A sync keeps the host's ignored paths.

## Capabilities

### Modified Capabilities
- `heavy-run-offload`: project naming, the copy's lifetime, what a sync deletes, the gate's forms.

## Impact

`lib/set_orch/heavy_runs.py`. The owner allowed customer content of a consumer's tenant-site
clones to be on the host for the duration of a run (2026-12-08).
