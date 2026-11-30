## Why

Measured 2026-11-30 (watchdog wake-storm `442b438bbb1464c6`, checked by the bus's own desk against
the stats file, the channel files and the transcript): 3 of 10 bus wakes of one requester in 120
minutes were the `[done] <label> (mandate …)` line that `set-fleet-mandate done` posts into the
room of two, arriving 4-6 s AFTER the same worker seat had already sent its own report addressed
to the requester. In a room of two every entry wakes, so each duplicate cost a whole turn. The bus
will not dedupe by content: the two texts differ, and a wrong guess there is a missed message.

## What Changes

- The done step checks the bus store's HEADERS (never a body): did one of this agent's own seats
  (looked up in the registry by session id) write an entry whose `→` clause names the requester,
  at or after the mandate was declared? If so, the done line is sent with `--quiet` — delivered,
  waking nobody. Otherwise it is sent as before.
- Anything unmeasured (no registry, unreadable file, no declared time) keeps the line waking.
- The done step prints which way it went.

## Capabilities

### Modified Capabilities

- `fleet-work-agent-done`: the post to the requester is quiet when the agent already addressed it.

## Impact

- `lib/set_orch/fleet/bus_addressed.py` (new, Layer 1, read-only), `lib/set_orch/fleet/mandate_cli.py`.
- No bus change: `--quiet` on a FACT already exists in set-agent-comm.
