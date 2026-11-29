## Why

Measured 2026-11-29 (register B-276). A fleet-started work agent parked at 00:54 on a background
`sac wait` and waited for a "box free" notice. The notice was written at 01:32 in one of its rooms
as a broadcast FACT, which by the bus's rule wakes nobody. The agent slept until 07:23, and the
session waiting on its result slept with it. Six hours were lost, while every link looked healthy:
the agent was "quiet", the notice was on the bus, and nothing reported an error. The owner's words:
*„ismét egy elpazarolt futás idő! erre kell megoldás"*.

The bus closed the case it can see (set-agent-comm `6ee45c4`: a declared wait, `sac focus
--waiting-for`). But a declaration can be forgotten, and the next miss will have another shape. The
fleet already wakes an idle asker once its request is answered (fleet-reply-wake), and takes over a
stalled desk (fleet-engagement-takeover). Nothing watches a WORK agent that parked on a wait.

## What Changes

- New module `lib/set_orch/fleet/parked_wake.py` (Layer 1). A pass runs every five minutes in the
  web service. For each live row that the fleet started and that holds a `work` mandate, it checks:
  the agent is at a free prompt and has been parked for 30 minutes or more; another seat wrote in one
  of its bus rooms after it parked; and that write is at least 10 minutes old, so the bus's own wake
  had its chance. When all three hold, the agent is typed ONE line naming the rooms. It is woken once
  per write, and never twice within 60 minutes.
- What is read is limited to the seat's room list (`members.json`) and channel FILE mtimes. No entry
  is opened, so no body can reach the line, a log or the state file.
- `POST /api/fleet/parked-wake-round` runs one pass on demand. The local config key
  `fleet_parked_wake` (`off`) switches the pass off.

## Capabilities

### New Capabilities
- `parked-worker-wake`: the fleet wakes a parked work agent that missed a bus entry.

## Impact

- `lib/set_orch/fleet/parked_wake.py` (new), `lib/set_orch/api/fleet_mandate.py` (round, loop,
  endpoint), `lib/set_orch/server.py` (loop start and stop), `tests/unit/test_fleet_parked_wake.py`.
- Cost: one typed line, so one turn of the woken agent, at most once an hour per agent, and only
  after its rooms changed. A desk and an interactive session are never touched.
