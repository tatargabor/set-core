## Why

The owner asked (dictation, 2026-11-28, relayed over the bus by a consumer project's desk)
for an **efficiency review** beside the cold readers: not only whether work moves toward the
goal, but whether it moves efficiently — and that the step be built into the framework for
every Set and AI+ project (*„ezt a keretrendszerben ugyanúgy be kell építeni minden AI
Plus-os meg Set-es projektnél"*). The trigger pattern is already visible in one measured day
on one consumer thread: changes in flight beyond the family WIP gate (12 against 5), serial
proof loops of 20–30 min per change, and GLM near-zero in lanes that could carry it
(weighted week: Opus 71 %, GLM 6 %).

## What Changes

- A **deployed skill** `.claude/skills/set/efficiency-review/` — the procedure: when it runs,
  what it may read (measured input only), what it must produce (the top cost pattern plus ONE
  framework/process proposal carrying the number behind it), and where the proposal goes
  (family/devkit → aiplus-platform over the bus; set-framework → set-core).
- A **trigger line** in `templates/core/rules/efficiency.md` (the rule every consumer tree
  already loads): after archiving a change — or every third archived change on a fix-heavy
  run — and at a wave close.
- A **no-`cd`-prefix rule** in the same rule file, from the same Studio report: a compound
  `cd <dir>; <cmd>` stopped the owner's phone with a permission card although permissions are
  bypassed, and every PreToolUse hook allowed the command — the stop is Claude Code's own
  Bash check, so the fix is a written habit, not a hook.
- No new CLI in this change: v1 gathers its input with tools that already ship (`git log`,
  `set-usage`, gate logs, the change's own record). A dedicated gatherer is a measured
  follow-up, not a speculative one.

## Capabilities

### New Capabilities
- `efficiency-review`: the periodic, measured review of HOW finished work was produced (per
  archived change / every third / wave close), producing one decision-grade efficiency
  proposal with the measurement behind it.

### Modified Capabilities
- (none — the trigger line extends the deployed efficiency rule prose, not a spec'd contract)
