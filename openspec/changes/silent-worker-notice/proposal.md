## Why

Measured 2027-01-01. A fleet-started worker went silent at 20:53 with its mandate open. Its requester
learned of it at 23:34, because the owner asked why the agents had stopped. A worker that ends with
`set-fleet-mandate done` tells its requester. One that just stops tells nobody, and the work sweep later
closes it without a word. The cause of that one stop was a defect of its own (register B-467); the next
worker will stop for another reason, and the requester still has to hear of it.

The same evening a REQUEST addressed to the idle worker was reported by the bus as a wake, and no turn
followed. The bus rings a Claude window through its inbox socket. An `agy` window has none.

## What Changes

- New module `lib/set_orch/fleet/silent_worker.py` (Layer 1). A pass beside the parked-worker wake, every
  five minutes: a live worker with an open `work` mandate that is at a free prompt and has been still for
  20 minutes (60 when it declared a wait or a command still runs) is named in ONE line typed into
  its requester's terminal. Once per stop. The pass never stops, ends or continues a worker.
- `parked_wake`: an idle `agy` worker is woken two minutes after an entry ADDRESSED to it, instead of after
  the 30-minute park that applies to an unaddressed write. Only entry headers are read for it.
- `parked_wake` also finds the seat of an `agy` worker that sits on the bus without a session id, when
  exactly one agent can hold that seat.
- The same pass names a worker that never started because it stands at the folder-trust question, once per
  process, with the reason the automatic approval refused it (register B-475, 2027-01-02).
- `POST /api/fleet/silent-worker-round` runs one pass; local config `fleet_silent_worker_notice` = `off`
  switches it off.

## Capabilities

### New Capabilities
- `silent-worker-notice`: a requester is told when a worker it started stopped with the mandate open, or never started.

### Modified Capabilities
- `parked-worker-wake`: an addressed entry wakes an `agy` worker soon.

## Impact

- `lib/set_orch/fleet/{silent_worker,parked_wake,bus_addressed}.py`, `lib/set_orch/api/fleet_mandate.py`.
- Cost: one turn of the requester per stop, with all its silent workers in one line.
- Not covered: a requester that has ended, or is not held by the fleet, is not told (register B-435).
