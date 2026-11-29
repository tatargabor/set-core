## 1. The poller: decide first, deliver late

- [ ] 1.1 `_poll_one` computes the verdict before the waiting-state branch; an answer on a waiting post is unchanged [REQ: a-post-whose-question-no-longer-waits-is-closed]
- [ ] 1.2 A decided answer on a no-longer-waiting post is recorded as `late` (text, how, when) and NOT dropped; the lock message is only for a post with no decided answer [REQ: a-post-whose-question-no-longer-waits-is-closed]
- [ ] 1.3 Late delivery: the session is matched from the cid's 8-char session leg against live fleet agents, the answer is typed into that terminal with provenance and the "call already ended" note (the backfill carrier), the record names the terminal that took it [REQ: a-post-whose-question-no-longer-waits-is-closed]
- [ ] 1.4 While no live terminal matches, the record holds the answer, Discord is told it is kept, and later polls retry [REQ: a-post-whose-question-no-longer-waits-is-closed]

## 2. Non-thread messages

- [ ] 2.1 `poll()`'s reply collection counts an allowed user's text message with no `message_reference` (never stores it); a warning logs the shape only: author, channel, length [REQ: an-answer-shape-the-bridge-cannot-take-is-logged-and-acknowledged-never-silent]
- [ ] 2.2 The newest open post of that channel gets ONE notice that a channel message was not taken (per-message, `loose_said` marker) [REQ: an-answer-shape-the-bridge-cannot-take-is-logged-and-acknowledged-never-silent]

## 3. Provenance

- [ ] 3.1 `write_answer` writes `forras` / `hogyan` beside `valasz` [REQ: a-two-way-outbound-receives-an-envelope-and-the-answer-comes-back]
- [ ] 3.2 `answer_output` appends the provenance suffix to a delivered answer whose file carries `forras`; files without the fields are delivered verbatim [REQ: a-two-way-outbound-receives-an-envelope-and-the-answer-comes-back]

## 4. Evidence

- [ ] 4.1 Replay tests (fake Discord, fake fleet agents, fake typing): (a) a free-text reply after the release reaches the terminal line and Discord is told "handed to the session"; (b) a non-thread message is shape-logged and acknowledged once, no answer written; (c) delivery retries while no terminal matches; (d) provenance suffix present with `forras`, absent without [REQ: a-post-whose-question-no-longer-waits-is-closed, REQ: an-answer-shape-the-bridge-cannot-take-is-logged-and-acknowledged-never-silent, REQ: a-two-way-outbound-receives-an-envelope-and-the-answer-comes-back]
- [ ] 4.2 Mutation evidence: with the fix stashed, test (a) fails with the answer dropped and test (b) fails with no log line [REQ: a-post-whose-question-no-longer-waits-is-closed, REQ: an-answer-shape-the-bridge-cannot-take-is-logged-and-acknowledged-never-silent]
- [ ] 4.3 Register: B-269, B-242 (delivery half) and B-243 updated with the commit and what stays open (B-242's posting-order half) [REQ: a-post-whose-question-no-longer-waits-is-closed]

## Acceptance Criteria (from spec scenarios)

- [ ] AC-1: WHEN a post's question was released at the timeout and an allowed user then replies free text to the post THEN the next poll records the answer as late, delivers it to the session's terminal as a provenance-marked line, and replies under the post that the answer was handed to the session [REQ: a-post-whose-question-no-longer-waits-is-closed, scenario: a-free-text-reply-after-the-release-reaches-the-session]
- [ ] AC-2: WHEN a late answer is decided and no live fleet terminal matches the post's session THEN the record holds the answer, the Discord reply says it is kept until the session is reachable, and a later poll with the session back delivers it [REQ: a-post-whose-question-no-longer-waits-is-closed, scenario: the-session-is-gone-when-the-late-answer-arrives]
- [ ] AC-3: WHEN an allowed user types an answer in the channel without replying to the post THEN a warning naming the shape is logged, the post carries one notice that the message was not taken, and no answer is written from it [REQ: an-answer-shape-the-bridge-cannot-take-is-logged-and-acknowledged-never-silent, scenario: a-channel-message-instead-of-a-reply]
- [ ] AC-4: WHEN an answer file carries `{"valasz": "Yes", "forras": "discord", "hogyan": "reply"}` and another question's file carries only `{"valasz": "No"}` THEN the delivered answers carry the provenance suffix on "Yes" and none on "No" [REQ: a-two-way-outbound-receives-an-envelope-and-the-answer-comes-back, scenario: a-provenance-marked-answer-is-distinguishable]
- [ ] AC-5: WHEN the operator answers at the terminal and no Discord reply decided an answer THEN the next poll after the grace replies "closed" under the post and writes no answer (the old behaviour, held by a test) [REQ: a-post-whose-question-no-longer-waits-is-closed, scenario: answered-at-the-terminal]
