## 1. Implementation

- [x] 1.1 `lib/set_orch/fleet/silent_worker.py`: who is silent, who is told, the line, the pass with its state file [REQ: a-requester-is-told-once-when-its-worker-stops-with-the-mandate-open] [REQ: a-requester-that-cannot-be-told-now-is-told-at-a-later-pass]
- [x] 1.2 The round, its place in the five-minute loop, the switch and the endpoint in `lib/set_orch/api/fleet_mandate.py` [REQ: the-notice-carries-names-and-times-only]
- [x] 1.3 `bus_addressed.addressed_after` and `sessionless_seat`; the addressed wake and the single-holder rule in `parked_wake` [REQ: an-entry-addressed-to-an-idle-agy-worker-wakes-it-soon] [REQ: a-seat-without-a-session-is-used-only-when-one-agent-can-hold-it]
- [x] 1.4 Tests: `test_fleet_silent_worker.py`, and the `agy` part of `test_fleet_parked_wake.py`
- [x] 1.5 A worker at the folder-trust question: `never_started`, its text in the line, `trust_prompt.skip_reason`, tests [REQ: a-requester-is-told-once-when-its-worker-never-started]

## 2. Verification

- [x] 2.1 Dry pass over the live fleet on 2027-01-01 with the lines recorded instead of typed: the silent worker is reported, and the pass found the shared seat behind D4
- [ ] 2.2 Live: the web service's log shows `fleet silent worker: told …` for a real stop (seen 2027-01-01 23:57, two workers of one desk), and the requester acts on it. Leave open until the second half is seen
- [ ] 2.2b Live: an addressed entry wakes an idle `agy` worker. Not possible on the owner's machine while `fleet_parked_wake` is `off`
- [ ] 2.2c Live: the log shows `fleet silent worker: told …` for a worker at the folder-trust question. The one seen on 2027-01-02 was approved by the owner before the code ran
- [ ] 2.3 Verify through `set-verdict openspec-verifier`, then archive
