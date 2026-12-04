## Why

When the fleet closes an agent, it keeps only that the agent ended and the class of reason.
A mandate's `ended` holds `{at, reason}`. The idle-close log holds a label and the idle hours.
An agent with no mandate leaves nothing at all once its session record is deleted with its pid.
So after a night of closes, the owner cannot tell from the fleet which work finished and
which was cut, or how far each agent got.

Measured on one machine on 2026-12-04, over the 14 hours from 19:00 to 09:10:

- 108 mandates ended: 80 `agent-done`, 20 `desk-quiet`, 5 `ended`, 2 `stopped`, 1 `replaced`.
- None of them records how far its agent got.
- The five `ended` closes carry no cause. Three of them, in the same second, came from a hung
  agent owner that was restarted with a plain stop and killed at the stop timeout (B-306).
  That stop took 20 agent scopes with it.
- 13 of those 20 agents had no mandate. Their only trace was the fleet roster, and an
  unparsable roster was replaced with an empty one three hours later (B-307).

The owner's own words: *„reggel bejöttem és eltűntek a dolgozó szálak nem tudom mi hol ért
véget meddig jutott. ez az auto close mechanizmust kicsit finomítani kellene”*.

## What Changes

- **A closing record on every close.** Every path that ends a mandate or closes an agent
  (`agent-done`, `desk-quiet`, `work-idle`, `stopped`, `replaced`, `ended`, the idle-close
  sweep) writes a closing record at the moment of the close. The record holds:
  - the agent's last declared focus;
  - the final report: the done line, or a reference to the bus entry that carried it;
  - whether every request the agent held got a reply linked to it;
  - the open work the agent declared, when its scope names it.

  Every field is either measured or marked `unmeasured` with a reason. The fleet never
  derives a field from a label, a directory or a transcript.
- **A cause on `ended`.** A mandate ended because its agent is gone records the measured
  cause: an owner restart, a scope ended by an outside stop, a scope that exited on its own.
  When the cause cannot be measured, the record says `unmeasured`. It never stays blank.
- **Agents with no mandate are covered too.** When an agent with no mandate disappears, the
  fleet writes a closing record keyed on its session id, with its label, project and session
  id. That keeps it resumable, and it does not depend on the roster surviving.
- **"Closed since you were last here" on the fleet screen.** The list shows each closing
  record, newest first, with a resume action when the session's transcript still exists.
  It stays until the owner dismisses it. A close is **flagged** when it left a request with
  no linked reply, or when it cut work mid-way (`ended`, `stopped`, `work-idle`, an
  idle-close, or a mandate-less agent that disappeared). An `agent-done` close with a linked
  reply is not flagged.

## Capabilities

### New Capabilities
- `fleet-close-record`: what the fleet records when it closes an agent, how the record is
  built, and how the fleet screen shows the closes since the owner last looked.

### Modified Capabilities
- `fleet-work-agent-done`: the done line is also written into the mandate's closing record,
  in addition to being posted to the requester.

## Impact

- `lib/set_orch/fleet/mandate.py`: `end()` and `end_missing()` accept and store a closing
  record. `END_REASONS` is unchanged.
- New `lib/set_orch/fleet/close_record.py`: builds the record (focus from the bus registry,
  linked replies from the engagement store, cause from the owner's and the scope's unit state)
  and stores the records of agents with no mandate.
- The callers: `mandate_cli.py` (done), `api/fleet_mandate.py` (desk-quiet), `api/fleet_work.py`
  (work-idle), `api/fleet.py` (stopped, `end_missing`), `takeover.py` (replaced) and
  `idle_close.py`.
- `api/fleet.py` gets a closes endpoint. The web fleet view gets the list, its dismiss state
  and the resume action, which reuses the roster's existing restore path.
- The records hold the operator's and the agents' own words, so the store follows the
  mandate store's rules: owner-only file mode, kept for 30 days, never logged. Log lines
  carry ids and classes only.
