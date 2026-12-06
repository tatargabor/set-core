# relay-discord-bridge Specification

## Purpose
Speaks the question relay's outbound contract with one Discord channel: every relayed blocking point (a question, a permission prompt, a finished turn's "what next") is posted as one message with numbered reactions, and the operator answers by reaction or reply from anywhere. Only allowed Discord users count, answers follow fixed rules, each written answer is acknowledged on its post, and a post whose question no longer waits is closed. REST only, standard library only, opt-in per machine.

## Requirements

### Requirement: The bridge posts each relayed question to the channel
`set-relay-discord post` SHALL read the relay envelope from stdin and post one message per
question to the configured channel — in `log` mode a plain message as below, in `board` mode a
card as `relay-discord-card-board` defines. Each message names the asking project and short session id
(the envelope's `source`), what kind of blocking point it is (from `SET_RELAY_KIND`: question,
permission, or what next), the question text, and the options numbered 1 to 5. It SHALL add the
matching number reactions, ❌, and ✅ when the question is multi-select. It SHALL keep a post
record per question (call id, key, message id, options, multi, answer directory, posted time) in
the relay's state directory. It SHALL exit 0 only when every question of the envelope was posted.
Otherwise it SHALL exit non-zero, so the relay releases the question to the terminal. Each post record SHALL carry the mode it was posted in. A question
with more than five options SHALL list the rest as text, answerable by reply.

#### Scenario: A two-option question is posted
- **WHEN** the relay pipes an envelope with one question and two options
- **THEN** one message appears in the channel with the project, the kind, the question and options 1 and 2, the reactions 1️⃣ 2️⃣ ❌ are on it, a post record exists, and the command exits 0

#### Scenario: Discord is unreachable
- **WHEN** the post request fails or the channel refuses the bot
- **THEN** the command exits non-zero, writes no post record for the failed question, and logs the call id and the HTTP outcome, never the question text

#### Scenario: Not configured
- **WHEN** `post` runs with no token file, no channel id, or no allowed users
- **THEN** it posts nothing and exits non-zero with a line naming what is missing

### Requirement: The bridge also posts the relay's notifications
`set-relay-discord notify` SHALL read the relay's notification envelope
(`{"kind": "notification", "agent", "message"}`) from stdin and post one plain message naming the
agent, with no reactions and no post record. In `board` mode its channel and expiry follow
`relay-discord-card-board`. It SHALL exit 0 only when the post landed. Setup SHALL
wire it as `question_relay.notify_command` when that key is empty, or with `--replace`.

#### Scenario: An agent needs attention
- **WHEN** the relay's notify outbound pipes a notification envelope
- **THEN** one message naming the agent and the message is posted, and the command exits 0

### Requirement: Only allowed users answer
The bridge SHALL count reactions and replies only from the Discord user ids listed in
`relay_discord.allowed_users`. The bot's own reactions SHALL never count. With the list empty,
neither `post` nor `poll` SHALL act, because anyone who can see the channel could otherwise answer a
permission prompt.

#### Scenario: A stranger reacts
- **WHEN** a user who is not on the allowed list adds 1️⃣ to a post
- **THEN** no answer is written

### Requirement: The answer is decided from reactions and replies by fixed rules
On each run, `poll` SHALL decide every open post's answer from the allowed users' reactions and
from their replies to that post (a message whose reference is the post), in time order:

- ❌ present → no answer; the question keeps waiting (deferred).
- multi-select: the chosen options (numbered reactions, in option order) and the reply texts collect, and only ✅ closes them into one answer, joined with " · ". ✅ with nothing chosen is not an answer.
- single: the last reply wins. A reply that starts with a valid option number followed by a non-digit ("2, only from Monday") is that option plus the note. Without a reply, exactly one numbered reaction is that option. Two or more numbered reactions are not an answer.

#### Scenario: One reaction answers a single question
- **WHEN** an allowed user adds 2️⃣ to a single-select post with options "Yes" and "No"
- **THEN** the answer written is "No"

#### Scenario: A numbered reply with a note
- **WHEN** an allowed user replies "1, but only after the review" to that post
- **THEN** the answer written is "Yes — but only after the review"

#### Scenario: Free text
- **WHEN** an allowed user replies "Neither: wait for the design call"
- **THEN** the answer written is that text, verbatim

#### Scenario: Multi-select waits for ✅
- **WHEN** an allowed user adds 1️⃣ and 3️⃣ to a multi-select post but no ✅
- **THEN** nothing is written; after ✅ is added, the answer written is the two options joined

#### Scenario: Two reactions on a single question
- **WHEN** 1️⃣ and 2️⃣ are both on a single-select post and there is no reply
- **THEN** nothing is written

### Requirement: A written answer reaches the relay and is acknowledged
When `poll` decides an answer, it SHALL write `<answer dir>/<call id>__<key>.json` as
`{"valasz": "<text>"}` (private mode, written atomically), unless the file already exists. It SHALL
then add 🖥️ to the post and acknowledge what was recorded — in `log` mode by a reply under the
post, in `board` mode by editing the card — and mark the post record answered. A post already answered SHALL NOT be written again.

#### Scenario: The answer reaches the waiting agent
- **WHEN** the relay waits on a call and its post gets an allowed 1️⃣
- **THEN** within one poll the answer file holds option 1, the relay answers the tool call with it, and the post carries 🖥️ and an acknowledgement naming the recorded answer (a reply in log mode, the edited card in board mode)

#### Scenario: The fleet answered first
- **WHEN** the answer file already exists when the post would be decided (the operator answered in the fleet or the decider wrote it)
- **THEN** the bridge writes nothing, marks the post answered, and acknowledges that it was answered elsewhere

### Requirement: A post whose question no longer waits is closed
On each run, `poll` SHALL first decide every open post's answer from the allowed users'
reactions and replies by the fixed rules, whatever the waiting state. A post whose question
no longer waits (no waiting record carries its call id, past a two-minute grace) SHALL be
closed — but a decided answer found at that point SHALL NOT be dropped:

- The bridge SHALL record the answer in the post record as late, with its text, how it was
  decided, and when.
- It SHALL hand the answer to the session as a typed fleet-terminal line carrying the
  provenance (the same carrier the backfill uses for pulled-in questions), naming the
  question and the answer and saying the call it answers has already ended. The call's own
  tool result is never fabricated after the fact.
- While the session is not reachable, delivery SHALL be retried on later polls, and the
  record SHALL say the answer is still held. When a poll delivers it, the record SHALL name
  the terminal that took it.
- The Discord side SHALL be told the answer was handed to the session (late), never that it
  would reach nobody — that message is only for a post closed with no decided answer.

Every acknowledgement this requirement names is a reply under the post in `log` mode and an
edit of the card in `board` mode, where the ended card is then removed as
`relay-discord-card-board` defines.

When the waiting records cannot be read, it SHALL close nothing. Closed and answered records
older than seven days SHALL be removed.

#### Scenario: Answered at the terminal
- **WHEN** the operator answers the question at the agent's terminal and the relay removes its waiting record, and no Discord reply decided an answer
- **THEN** the next poll after the grace acknowledges "closed" (a reply in log mode, the edited card in board mode) and writes no answer

#### Scenario: A free-text reply after the release reaches the session
- **WHEN** a post's question was released at the timeout and an allowed user then replies free text to the post
- **THEN** the next poll records the answer as late, delivers it to the session's terminal as a provenance-marked line, and replies under the post that the answer was handed to the session

#### Scenario: The session is gone when the late answer arrives
- **WHEN** a late answer is decided and no live fleet terminal matches the post's session
- **THEN** the record holds the answer, the Discord reply says it is kept until the session is reachable, and a later poll with the session back delivers it

#### Scenario: The waiting folder is unreadable
- **WHEN** the waiting records cannot be read
- **THEN** no post is closed in that run

### Requirement: An answer shape the bridge cannot take is logged and acknowledged, never silent
A message from an allowed user in a watched channel that is not a reply to any open post
SHALL be logged by shape only (author id, channel id, length — never its text) with a
warning, and the newest open post in that channel SHALL carry, once, a notice (a reply in `log` mode, a
state line on the card in `board` mode)
that a channel message was not taken as an answer and the answer must reply to the post
itself. The notice SHALL NOT be repeated for the same message.

#### Scenario: A channel message instead of a reply
- **WHEN** an allowed user types an answer in the channel without replying to the post
- **THEN** a warning naming the shape is logged, the post carries one notice that the message was not taken, and no answer is written from it

### Requirement: Setup wires one machine and says what it checked
`set-relay-discord setup --channel <id> --allow <user id>… [--token-stdin]` SHALL store the token
in `~/.config/set-core/relay-discord.token` with mode 600, and the channel and allowed users in
machine-local config. It SHALL verify the token (`GET /users/@me`) and the channel (read access, recording the
channel's guild id for the board header's jump links),
and point the relay at `set-relay-discord post`. When `question_relay.command` is the auto-answer
outbound, it points `auto_answer.forward_command` instead, so the decider keeps running in front.
When a different command is already configured, it SHALL replace it only with `--replace`, and
name the old value. It SHALL install and start a user timer that runs `poll` every minute.
`status` SHALL report the configuration, the token check, the timer, and the open and answered
post counts. `test` SHALL post one probe message and report the outcome. No subcommand SHALL print
the token.

#### Scenario: First setup
- **WHEN** setup runs with a valid token, a channel the bot can read, and one allowed user
- **THEN** the token file is mode 600, the config holds the channel and the user, the relay's command points to the bridge, the timer is active, and the output names each check that passed

#### Scenario: An existing bridge is configured
- **WHEN** setup runs on a machine whose forward command is another bridge, without `--replace`
- **THEN** nothing is rewired and the output names the existing command and the flag to replace it

### Requirement: Logs carry ids and outcomes, never text
The bridge's logs and its post records' log lines SHALL carry the call id, the key, the HTTP
status and the outcome. They SHALL never carry the question text, the option labels, or an
answer's text.

#### Scenario: A posted and answered question
- **WHEN** a question is posted and answered
- **THEN** the log lines name the call id, the key and the outcomes, and grep for the question text in the log finds nothing

### Requirement: A call the relay recorded as ended closes its post without the grace
When the relay removes a call's waiting record because the wait ended (answered, answered at the
terminal, released, timed out, or the carrier ending for any other reason), it SHALL record the
call id as ended, with the time, in its state directory, and SHALL keep such a record for at
least one hour; the bridge SHALL ignore a record older than one day, and the relay SHALL remove
such records when it writes one, at most once an hour. A wait that goes on through another carrier is not an
end: when a hook's time runs out and the call is parked to be pulled in again, or when a
waiting record is about to be written again for the same call id, no ended record SHALL be
written. The record SHALL hold the id and the time only. The relay
SHALL NOT write such a record when it removes a waiting record it judges orphaned, and a hook
SHALL end only its own call: a waiting record another carrier wrote since is neither removed
nor recorded as ended. An ended record SHALL be dropped when a waiting record is written again
for the same call id. The bridge SHALL treat a post whose call id is recorded as ended, and has
no waiting record, as no longer waiting at once, without the two-minute grace, only when the
end is not earlier than the post's creation; the grace SHALL keep applying to a post whose
call has neither a waiting record nor such an ended record. Before it deletes a post, the
bridge SHALL read the waiting records again, not from the snapshot its poll began with, and
SHALL NOT delete a post whose call waits: such a post is open again. A post SHALL NOT be
deleted until its end is at least 20 seconds old, so that a call handed to another carrier
has its waiting record back first. When the ended records cannot be read,
the bridge SHALL behave as if there were none.

#### Scenario: Answered on the machine inside the grace
- **WHEN** a post is 20 seconds old, its call has no waiting record, and the relay recorded the call as ended
- **THEN** the poll closes the post

#### Scenario: A post whose record is not written yet
- **WHEN** a post is 20 seconds old, and its call has neither a waiting record nor an ended record
- **THEN** the poll leaves the post open

#### Scenario: A post created after the call ended
- **WHEN** a call ended, the same call id is handed over again and gets a new post, and its waiting record is missing for a moment
- **THEN** the poll leaves the new post open: the ended record is older than the post

#### Scenario: An orphaned waiting record
- **WHEN** the relay removes a waiting record whose hook it judges dead
- **THEN** no ended record is written for that call

#### Scenario: Another carrier took the session over
- **WHEN** a hook's wait ends after another carrier replaced its waiting record with a new call
- **THEN** the new call's waiting record stays, and only the first call is recorded as ended

#### Scenario: The call waits again when the poll reaches its post
- **WHEN** a poll began while a call had no waiting record and an ended record, and the call's waiting record is written again before the poll deletes the post
- **THEN** the post is not deleted and is open again

#### Scenario: A hook that ran out of time
- **WHEN** a hook's time runs out and its call is parked to be pulled in again
- **THEN** no ended record is written for the call

#### Scenario: An end that is seconds old
- **WHEN** a call's ended record is 5 seconds old when a poll notices it
- **THEN** that poll does not delete the post; a later poll does

#### Scenario: The ended records cannot be read
- **WHEN** the ended records are unreadable and a young post's call has no waiting record
- **THEN** the poll leaves the post open
