## Why

Every three or four days the owner brings the local checkouts level with the shared GitHub
organisations by hand: fetch, pull, merge where the two sides diverged, redeploy set-core into the
projects in use, and notice repositories created upstream that were never cloned. Nothing in the
framework does it: `set-doctor` reports set-core's own upstream and each project's deploy lag, and
pulls nothing. Measured 2026-12-22 on the owner's machine: 94 active repositories across four
GitHub owners, 71 distinct remotes cloned locally, about 40 recent upstream repositories with no
local clone — most of them per-site pairs nobody needs locally, so a "missing" list without a
filter is noise.

The owner decided (2026-12-22): an allowlist decides what counts, and an allowlisted repository
that is missing is cloned automatically.

## What Changes

- `set-sync`: fetch every git checkout under the configured roots; fast-forward, or merge when the
  two sides diverged, only where that cannot touch somebody's uncommitted or staged work; never
  push, never stash, never rebase.
- Missing repositories: list the repositories of the owners named by the allowlist, and clone each
  allowlisted, non-archived one that has no local checkout.
- Redeploy set-core (`set-project init`) into the registered projects that had commits in the last
  days, and fail loudly if a hand-authored file changed in the process.
- A skill that runs it and reads the report back to the owner.

## Capabilities

### New Capabilities

- `repo-sync`: what a sync run may change in a local checkout, what it refuses, and what it reports.

### Modified Capabilities

(none)

## Impact

`lib/set_sync/`, `bin/set-sync`, `install.sh`, `.claude/skills/repo-sync/SKILL.md`,
`docs/reference/capabilities.md`, `.claude/rules/capability-guide.md`, `tests/unit/test_set_sync.py`.
The allowlist lives in machine-local config (`set-config`), never in the repository.
