## 1. Implementation

- [x] 1.1 `bus_addressed.seats_of_sessions` and `addressed_since`: header-only, whole-token addressee match, `(re: …)` and broadcasts excluded, unreadable input answers "not addressed"
- [x] 1.2 `set-fleet-mandate done` sends the done line with `--quiet` when the agent's own seat addressed the requester since `declared_at`, and says so

## 2. Verification

- [x] 2.1 Unit tests in `tests/unit/test_fleet_work_agent_done.py`, both directions (quiet after a report; waking for a broadcast, another addressee, a back-reference, a longer seat, an earlier entry, another session's report, an unreadable registry; `--quiet` reaches argv only when asked)
- [x] 2.2 Mutation: with the decision forced to `quiet=False`, the two positive tests fail; restored, all pass
- [x] 2.3 Replayed read-only against the live store on the two measured pairs: the worker's own report is found 4-6 s before its done line
