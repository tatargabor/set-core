## 1. Implementation

- [x] 1.1 `lib/set_orch/fleet/parked_wake.py`: the pure `decide()`, the room and mtime readers, and the `ParkedWake` pass with its state file (Layer 1) [REQ: a-parked-fleet-work-agent-that-missed-a-bus-entry-is-woken-once] [REQ: the-wake-reads-names-and-times-never-entry-text]
- [x] 1.2 `parked_wake_round`, `parked_wake_loop` and `POST /api/fleet/parked-wake-round` in `lib/set_orch/api/fleet_mandate.py`; the loop starts and stops in `lib/set_orch/server.py` [REQ: the-wake-can-be-switched-off-and-run-on-demand]
- [x] 1.3 `tests/unit/test_fleet_parked_wake.py`: 20 tests. They cover the overnight case, each exclusion, the grace, the once-per-write rule and the cooldown, own writes, left rooms, the typing-failure retry, the off-here terminal, the dropping of gone sessions, the config switch, and a secret body that must not reach the line, the log or the state [REQ: a-parked-fleet-work-agent-that-missed-a-bus-entry-is-woken-once] [REQ: the-wake-reads-names-and-times-never-entry-text] [REQ: the-wake-can-be-switched-off-and-run-on-demand]

## 2. Verification

- [x] 2.1 Dry pass against the live inventory, 2026-11-29 ~08:20, with the line recorded instead of typed. 14 rows, no work agent alive, nothing would be typed, so the current fleet gives no false wake [REQ: a-parked-fleet-work-agent-that-missed-a-bus-entry-is-woken-once]
- [ ] 2.2 Live: the first real wake shows in the web service's log (`fleet parked wake: woke …`), and the agent reads its inbox. Leave this open until it happens; do not tick it from a test [REQ: a-parked-fleet-work-agent-that-missed-a-bus-entry-is-woken-once]
- [ ] 2.3 Verify through `set-verdict openspec-verifier`, then archive once 2.2 is ticked
