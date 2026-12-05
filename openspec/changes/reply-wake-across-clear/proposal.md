## Why

Measured 2026-12-05 (bug register B-311, second instance, and B-325): a seat asked another
project's desk for something, the answer came 6 minutes later, the seat read it, worked on,
and wrote a handoff that still described the wait in prose. It was then cleared by the
warm-idle auto-clear, and the fresh session re-armed the wait. `sac inbox` lists only
unread entries, so an answer read before a `/clear` is invisible after it. The session
parked for about two hours, until the owner asked whether anything was running.

The fleet's own safety net missed it twice:

1. **B-325**: the reply-wake looked the asker up by seat name, then by the session-id
   suffix. A bus seat keeps the session id it enrolled with, and `/clear` gives the same
   process a new one, so both lookups missed and the wake recorded `gone` for a live
   session. That day 11 of 13 wake outcomes were `gone`.
2. Even when it is found, the wake records `moved` for an asker that moved after the reply,
   and `moved` is final. That was true of the session that saw the reply, not of the one
   that replaced it.

And a session that suspects its wait is over had no single command to check: `set-fleet-ask
--list` showed `answered`, but not where or when, and not what the answer said.

## What Changes

- The reply-wake finds the asker by the pid that holds its bus seat, when name and session
  suffix both miss (registry owner pid joined to the inventory row's pid, project checked).
- A `moved` outcome records the asker's session id. When that session is later replaced
  (a clear), and the new one sits parked at a free prompt for 10 minutes with nobody at the
  terminal, the fleet types one pointer line: the request was answered before this session
  was cleared, and where to read it. At most once per engagement, one line per terminal per
  round, never for a reply older than 12 hours.
- `set-fleet-ask --list` prints, for an answered row, the answer's timestamp and the
  `--show` command; `set-fleet-ask --show <id>` prints the state, the room, both
  timestamps, and the text of the answer entry from the asker's own relation room.
- The engagement payload carries `room`, `ts` and `answer_ts` (pointers only).

## Capabilities

### Modified Capabilities

- `engagement-takeover`: the asker wake survives a clear; an asker can read its answer.

## Impact

- `lib/set_orch/fleet/takeover.py`, `lib/set_orch/fleet/engagement.py`,
  `lib/set_orch/api/fleet_mandate.py`, `lib/set_orch/fleet/ask_cli.py`, `bin/set-fleet-ask`.
- Out of scope here, owned by the handoff tooling: the idle-wait continue prompt verifying
  a wait before re-arming it, a structured wait line in the handoff, and the keep-going
  hook refusing `WAITING ON:` for an answered engagement.
