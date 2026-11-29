## MODIFIED Requirements

### Requirement: A post whose question no longer waits is closed
On each run, `poll` SHALL first decide every open post's answer from the allowed users'
reactions and replies by the fixed rules, whatever the waiting state. A post whose question
no longer waits (no waiting record carries its call id, past a two-minute grace) SHALL be
closed — but a decided answer found at that point SHALL NOT be dropped:

- The bridge SHALL record the answer in the post record as late, with its text, how it was
  decided, and when.
- It SHALL hand the answer to the session as a typed fleet-terminal line carrying the
  provenance (the same carrier the backfill uses for pulled-in questions), naming the
  question and the answer and saying the call it answered has already ended. The call's own
  tool result is never fabricated after the fact.
- While the session is not reachable, delivery SHALL be retried on later polls, and the
  record SHALL say the answer is still held. When a poll delivers it, the record SHALL name
  the terminal that took it.
- The Discord side SHALL be told the answer was handed to the session (late), never that it
  would reach nobody — that message is only for a post closed with no decided answer.

When the waiting records cannot be read, it SHALL close nothing. Closed and answered records
older than seven days SHALL be removed.

#### Scenario: Answered at the terminal
- **WHEN** the operator answers the question at the agent's terminal and the relay removes its waiting record, and no Discord reply decided an answer
- **THEN** the next poll after the grace replies "closed" under the post and writes no answer

#### Scenario: A free-text reply after the release reaches the session
- **WHEN** a post's question was released at the timeout and an allowed user then replies free text to the post
- **THEN** the next poll records the answer as late, delivers it to the session's terminal as a provenance-marked line, and replies under the post that the answer was handed to the session

#### Scenario: The session is gone when the late answer arrives
- **WHEN** a late answer is decided and no live fleet terminal matches the post's session
- **THEN** the record holds the answer, the Discord reply says it is kept until the session is reachable, and a later poll with the session back delivers it

#### Scenario: The waiting folder is unreadable
- **WHEN** the waiting records cannot be read
- **THEN** no post is closed in that run

## ADDED Requirements

### Requirement: An answer shape the bridge cannot take is logged and acknowledged, never silent
A message from an allowed user in a watched channel that is not a reply to any open post
SHALL be logged by shape only (author id, channel id, length — never its text) with a
warning, and the newest open post in that channel SHALL be replied to once with a notice
that a channel message was not taken as an answer and the answer must reply to the post
itself. The notice SHALL NOT be repeated for the same message.

#### Scenario: A channel message instead of a reply
- **WHEN** an allowed user types an answer in the channel without replying to the post
- **THEN** a warning naming the shape is logged, the post carries one notice that the message was not taken, and no answer is written from it
