## Why

Nothing removes a lane's worktree after its branch is merged (B-377). Every project relies on a
session remembering a rule, and the machine's cleanup script only runs when the owner asks for it.
Measured 2026-12-31: 68 linked worktrees on the machine, both disks at 96-97 %. Two merged trees
the owner had approved were refused twice the same day, because a Rust `target/` (525 MB) and a
search index counted as files nobody can rebuild. The dry run had said "would remove".

The owner asked for it on 2026-12-08 („javitsuk meg a folyamatot hogy a merge utan torlódjenek a
wt-k") and again on 2026-12-31 („keressük meg mért nem törli a merge utan akinek kell. javitsuk a
keretben").

## What Changes

- `set-worktree close <path>`: judges one worktree and removes it when its work is in the default
  branch. A project can call it from its merge step.
- `set-worktree sweep [--apply]`: the same judgement over every registered project; read-only
  without `--apply`.
- `set-worktree install-timer`: runs the sweep every hour, so no session has to remember it.
- Ignored files that no command rebuilds are moved to a kept folder before the tree goes.

## Capabilities

### New Capabilities

- `merged-worktree-close`: when a linked worktree is removed, and what is guaranteed before it is.

### Modified Capabilities

(none)

## Impact

`lib/set_orch/worktree_close.py`, `bin/set-worktree`, `install.sh`, `docs/reference/`, the
capability index. The dormant engine's own worktree removal is not touched.
