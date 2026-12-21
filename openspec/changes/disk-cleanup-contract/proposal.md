## Why

The machine's disk cleanup hard-codes a few directory shapes, so what a repository produces in
its own places (run folders, test artifacts, caches outside the tree) is never listed or stays a
line nobody can act on. The owner asked (2026-12-14) for an abstract per-repository interface.
Measured the same day: the root disk at 98 %, and more than 100 GB of project caches outside the
rules.

## What Changes

- A declarative manifest per repository (`set/disk-cleanup.yaml`) plus a machine-local overlay.
- `set-disk` (scan, apply, validate, init): the one place that selects and deletes, with guards.
- `set-project disk …`, and a `set-doctor` line for a manifest that does not load.
- The machine's cleanup script (machine-local, not in this repository) lists the declared groups
  and leaves declared and pinned paths out of its own generic rules.

## Capabilities

### New Capabilities

- `disk-cleanup-contract`: what a repository may declare, and what the framework guarantees
  before it deletes.

### Modified Capabilities

(none)

## Impact

`lib/set_orch/disk_cleanup.py`, `bin/set-disk`, `bin/set-project`, `lib/set_doctor/checks.py`,
`install.sh`, `.gitignore`, `set/disk-cleanup.yaml`, `docs/reference/disk-cleanup.md`.
