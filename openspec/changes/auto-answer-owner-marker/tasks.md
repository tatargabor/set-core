## 1. Implementation

- [x] 1.1 `headline()` and the `auto_answer` field in the worker's forward loop (Layer 1, `lib/set_orch/fleet/auto_answer_worker.py`) [REQ: every-forwarded-question-says-first-who-decides-it]
- [x] 1.2 Update the tests that asserted the unchanged text, and add tests for the owner mark, the auto mark and the field. Make sure the new tests fail on HEAD [REQ: every-forwarded-question-says-first-who-decides-it]
- [x] 1.3 The switch-off and agent-off paths stay byte for byte (existing tests pass unchanged) [REQ: every-forwarded-question-says-first-who-decides-it]

## 2. Rollout

- [x] 2.1 Ask the owner's channel project over the bus to route `auto_answer.status == "owner"` to a separate channel or with a mention (its choice) [REQ: every-forwarded-question-says-first-who-decides-it] — sent 2026-11-28 as engagement `e-447bfcc70e2f` to the channel project's desk; its routing change is its own. **Answered 22:13** (its commit `044a2d2`): status `owner` (and a missing or unknown status) posts with an @mention of the owner, which pushes to the phone (`allowed_mentions` limited to the owner's id) and has a 🔴 title. Status `auto` posts silently (Discord flag 4096) with a 🤖 title. Self-tests 30/30 and 146/146 on that side
- [ ] 2.2 Live: the next relayed question that the decider cannot answer arrives on the channel with `🔴 YOU DECIDE` as its first line [REQ: every-forwarded-question-says-first-who-decides-it]
