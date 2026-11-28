## Why

B-270 (bug register): the agent-side leak gate fails OPEN. Claude Code runs a tool call anyway
when its hook fails or times out, unless the entry sets `"onFailure": "block"`. Measured
2026-11-28 on Claude Code 2.1.332: a `PreToolUse` `Bash` hook pointing at a missing binary let
`touch marker.txt` run. With `onFailure: "block"` the same command was refused.

set-core's own tree is fixed (`b1b8542d`), because there the hook command is the repository's
own `bin/set-hook-leakscan`, which is always present. Every other tree wires the bare command
`set-hook-leakscan` (measured: 8 registered trees, none with `onFailure`). The one-line fix
does not carry over to them. The gate's matcher is `Bash`, so with `onFailure: "block"` a
tree whose machine lacks the binary would refuse EVERY Bash call. That is the case for a
teammate's clone with no set-core installed.

## What Changes

- `set-leakscan --install-claude-gate` writes a small POSIX shim, `.claude/hooks/set-leakscan-gate`,
  into the repository. The shim is marker-guarded and idempotent, and it is committed with the tree.
  - When `set-hook-leakscan` is found (on `PATH` or in `~/.local/bin`), it runs the scanner with the
    hook's stdin and returns its exit code. A crash is a non-zero exit, and the hook entry blocks it.
  - When the scanner is absent, it exits 2 for a command that contains a `git … commit` or
    `git … push`. For anything else it exits 0, so a clone without set-core can still work.
- The same flag rewrites the tree's `.claude/settings.json`. Every bare `set-hook-leakscan` hook command
  becomes the shim, with `"onFailure": "block"`. When no leak gate is wired, it adds one under
  `PreToolUse` `Bash`. Other hooks are left alone, and so is their order.
- The checkout guard is unchanged: it fails open by design (archived `2026-10-20-shared-checkout-guard`, D4).

## Capabilities

### Modified Capabilities
- `env-leak-gate`: a new requirement, "The agent-side gate fails closed for publication in every tree".

## Impact

- `bin/set-leakscan` (installer), `tests/unit/test_leakscan.py`, `.claude/rules/release-safety.md` (gate table).
- Other trees adopt the gate by running the flag in their own tree. set-core asks their desks to do
  it (batched). It does not edit their trees.
