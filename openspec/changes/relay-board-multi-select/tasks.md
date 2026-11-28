## 1. The flag's carrier chain (Layer 1)

- [x] 1.1 `auto_answer_worker.py`: the pending record's questions carry `multi` from the parsed `Question` [REQ: a-multi-select-question-is-collected-not-sent-by-the-first-pick]
- [x] 1.2 `api/fleet_relay_teach.py`: the detail's decider questions carry `multi` (absent reads as false) [REQ: a-multi-select-question-is-collected-not-sent-by-the-first-pick]

## 2. The board (web)

- [x] 2.1 `fleetRelayTeach.ts`: `DetailQuestion.multi?: boolean` [REQ: a-multi-select-question-is-collected-not-sent-by-the-first-pick]
- [x] 2.2 `fleetRelayBoard.ts` pure half: `oneClick` false for a multi question; a `composeMulti` that joins picks in option order with ", " and appends the note; a `readyToSend` form for multi (at least one pick, or a note) [REQ: a-multi-select-question-is-collected-not-sent-by-the-first-pick]
- [x] 2.3 `FleetRelayBoard.tsx`: a multi question's options toggle a visible selection and never answer on click; a Send control (the send-all shape) posts the joined answer, disabled while nothing is sendable [REQ: a-multi-select-question-is-collected-not-sent-by-the-first-pick]
- [x] 2.4 Non-multi one-click and several-question send-all unchanged [REQ: a-multi-select-question-is-collected-not-sent-by-the-first-pick]
- [x] 2.5 `pnpm build` in `web/` passes [REQ: a-multi-select-question-is-collected-not-sent-by-the-first-pick]

## 3. Tests and the look

- [x] 3.1 Web unit: `oneClick` false on multi (true on single-choice), `composeMulti` join and note, `readyToSend` multi form [REQ: a-multi-select-question-is-collected-not-sent-by-the-first-pick]
- [x] 3.2 Web unit: the board component drives a one-question multi call — two clicks select, nothing sent, Send posts one joined answer; a single-choice question still answers on click [REQ: a-multi-select-question-is-collected-not-sent-by-the-first-pick]
- [x] 3.3 Python unit: the pending record and the detail endpoint carry `multi` [REQ: a-multi-select-question-is-collected-not-sent-by-the-first-pick]
- [x] 3.4 Visual check, in the browser, on the running dashboard: a live multi call on the board, picks visible, Send posts the joined answer — looked at, not only rendered (ui-quality) [REQ: a-multi-select-question-is-collected-not-sent-by-the-first-pick]

## Acceptance Criteria (from spec scenarios)

- [ ] AC-1: WHEN a waiting call holds one multi question and the owner clicks two options THEN nothing is sent by the clicks; the selection shows both AND the send control posts one answer holding both labels, comma-joined [REQ: a-multi-select-question-is-collected-not-sent-by-the-first-pick, scenario: one-multi-question-two-picks]
- [ ] AC-2: WHEN a multi question has nothing selected and no note written THEN the send control is unavailable and no answer is posted [REQ: a-multi-select-question-is-collected-not-sent-by-the-first-pick, scenario: send-with-nothing-picked]
- [ ] AC-3: WHEN a waiting call holds one question not marked multi and the owner clicks an option THEN the call is answered by that click, exactly as before this requirement [REQ: a-multi-select-question-is-collected-not-sent-by-the-first-pick, scenario: a-single-choice-question-is-unchanged]
- [ ] AC-4: WHEN the decider's record holds no multi flag for a question THEN the board treats it as single-choice (one click answers) [REQ: a-multi-select-question-is-collected-not-sent-by-the-first-pick, scenario: the-flag-is-missing]
