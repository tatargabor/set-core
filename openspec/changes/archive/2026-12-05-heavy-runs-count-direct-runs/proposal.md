## Why

The agent gate and the runner judge "room on this machine" by the one-minute load average. Heavy
commands that agents start directly within that minute all read the same low average, so they are
all admitted and pile up: measured 2026-12-05, load 52.9 on 32 cores while each of several direct
`node --test` runs had been admitted below saturation (B-318). The owner chose the fix direction the
same day: an instantaneous measure beside the average, so a burst is seen while a short targeted
test still starts without waiting for a slot.

## What Changes

- A heavy run that is running on this machine **without** the runner (a "direct run") now occupies
  a local slot for the room check: room requires `held slots + direct runs < heavy_runs.local_slots`.
- A direct run is counted from the live process table: a process whose command line is a recognised
  heavy command (the gate's own patterns), counted once per process tree, and not counted when it
  runs under `set-run-heavy` (that run already holds a slot) or is an ancestor of the process asking.
- The runner (`set-run-heavy`), the agent gate (`set-hook-heavy-run`) and `set-run-heavy --status`
  all use the same count; `--status` shows it.
- Reading the process table failing counts zero direct runs (the old behaviour), never a refusal.

## Capabilities

### New Capabilities

(none)

### Modified Capabilities

- `heavy-run-offload`: the definition of "saturated" in "A heavy run runs locally only while this
  machine has room" counts direct heavy runs against the local slots.

## Impact

- `lib/set_orch/heavy_runs.py` — direct-run count, used in `decide()` and `saturated()`.
- `bin/set-run-heavy` — `--status` line.
- `tests/unit/test_heavy_runs.py` — tests for the count and for both callers.
- No config key added; no consumer redeploy needed (the gate binary is set-core's own).
