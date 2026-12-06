## Why

B-348, reported by the owner on 2026-12-06 with a screenshot: a fleet work agent ran
`set-fleet-mandate done` at a milestone of its order. The step posted `[done]` to the
requester, ended the mandate and stopped the session at once. Part of the order was still
open, the session's background work died with it, and nothing continued: the owner reopened
the session by hand more than two hours later.

Measured the same evening on the close records (kept since 2026-12-04): 195 closes with the
reason `agent-done`; open work was measured for 32 of them, and 31 of those 32 had unticked
tasks at the close. The other 163 are `unmeasured` (no change declared on the mandate). The
header's flagged count never includes an `agent-done` close, whatever was open.

The owner's decision (question relay, 2026-12-06): the done step refuses while work is open
and names it; a partial result has its own form, which reports and does not stop the session;
a close with open work is flagged.

## What Changes

- `set-fleet-mandate done "<line>"` measures before it does anything: the unticked tasks of the
  change the mandate declares, and other commands of the calling session that are still
  running. With either, it refuses, names them, ends nothing and stops nothing.
- `set-fleet-mandate done --partial "<what is left>"` tells the requester a partial result. It
  does not end the mandate and does not stop the session.
- A closing record whose open work shows unticked tasks is flagged (`open-work`), whatever its
  reason, and the closes panel names the flag.
- The instruction a work agent gets at start says: the done step is for the WHOLE order;
  otherwise `--partial`; wait for background work first.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `fleet-work-agent-done`: two requirements added (the refusal, the partial report), one
  modified (what the agent is told).
- `fleet-close-record`: one requirement added (the open-work flag).

## Impact

- `lib/set_orch/fleet/mandate_cli.py`, `lib/set_orch/fleet/close_record.py`,
  `lib/set_orch/fleet/mandate.py` (a partial report is kept on the mandate),
  `lib/set_orch/fleet/mandate_delivery.py`, `web/src/components/FleetCloses.tsx`,
  `web/src/lib/fleetCloses.ts`, their tests, `openspec/bugs/README.md`.
- What this does NOT reach, stated so nobody reads the change as more than it is: a mandate
  with no declared change has no task list to measure (most ask-started mandates), and
  in-process subagents are invisible to a command-line step. For those the instruction text and
  the flag on later closes are the only guards.
