## 1. Find a cleared asker (B-325)

- [x] 1.1 `seat_owner_pid` reads `agents[<agent>].seats[<seat>].owner` from the bus registry; `_asker_row` falls back to it, refusing a row of another project
- [x] 1.2 Tests: a cleared asker is found by pid (fails against the previous `takeover.py`); a reused pid in another project is not the asker
- [x] 1.3 Live check: the incident's seat resolves to its fleet terminal

## 2. Re-wake after a clear (B-311)

- [x] 2.1 `mark_asker_wake(..., asker_session=)` records the row's session id with `moved`
- [x] 2.2 `moved_unrewoken`, `mark_asker_rewake` (`woken`, `too-old`) in the engagement store
- [x] 2.3 `rewake_decision` / `rewake_cleared_askers`: session changed, fleet-held, idle and quiet, parked 10 min, nobody at it, not off-here; 12 h cap; one line per terminal per round
- [x] 2.4 Wired into the takeover round next to the first wake
- [x] 2.5 Tests for each guard; the session-change guard mutated away fails its test

## 3. Read the answer

- [x] 3.1 The engagement view carries `room`, `ts`, `answer_ts`
- [x] 3.2 `--list` points an answered row at `--show <id>`
- [x] 3.3 `--show <id>` prints state, room, timestamps and the answer entry text; tests

- [x] 3.4 `GET /api/fleet/engagements/{id}` (asked by the family's keep-going patch); test

## 4. Close

- [x] 4.1 Restart set-web; check `set-fleet-ask --show` against a real answered engagement (22:25: the incident's engagement printed `answered … the wait is OVER` and its ANSWER heading; `--list` printed the `--show` pointer)
- [ ] 4.2 Ask the handoff tooling's owner for the prompt, wait-line and keep-going parts — not sent 2026-12-05: `set-fleet-ask set-claude-handoff` refused `not-on-bus` (that project is not enrolled); waits on the owner
