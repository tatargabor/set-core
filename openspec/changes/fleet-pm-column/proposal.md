# Proposal: fleet-pm-column

## Why

The owner called the work column chaotic (2026-12-28). Measured in the code and on the running
screen with 15 agents in 7 projects: groups are sorted by their most urgent agent, so every turn end
can move a project; a quiet agent leaves its project for a fold at the end; what needs the person is
listed twice; an agent alone is drawn without a frame and a second one adds it; and every row carries
kind, model and effort. The reader finds nothing where it was a minute ago.

## What Changes

- One entry per project, in the order of their names. The order never follows a state.
- Each entry shows its **lead**: the session the person talks to about the project. Everybody else in
  the project is under one line, `▸ 3 more`, with a count per state.
- An agent that needs the person, or had a process killed for memory, is never inside a closed fold,
  and its question is on the row. It stands in one place only; the count on top jumps to it.
- Kind, model and effort move to the details and the tooltip, except where the running model differs
  from the recorded one.
- A declared work no longer takes an agent out of its project in the column. The connections view
  keeps the arrangement by work.

## Capabilities

### New Capabilities
(none)

### Modified Capabilities
- `fleet-work-view`: how the column arranges and folds; the per-project arrangement in the answer.

## Impact

- Layer 1: `lib/set_orch/fleet/work_view.py` (`projects` beside `groups`). Web: `fleetWorkView.ts`,
  `FleetWork.tsx`.
- Not in this change: removing the PM strip (`FleetPm`), which needs the owner's word once this
  column is in use, and sending a worker's question to its lead first (`worker-pm-escalation`).
