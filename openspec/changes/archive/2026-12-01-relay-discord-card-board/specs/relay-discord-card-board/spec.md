## IN SCOPE
- The board mode switch (`relay_discord.mode`), board as the default
- One card per relayed question: an embed message, answered by the existing reactions and replies
- State changes shown by editing the card, never by replying under it
- Ended cards: final state for a linger, then deleted with the allowed users' replies to them
- One header message per board channel with the open count and jump links, pinned when allowed
- Where notifications go in board mode, and their expiry
- What `status` reports about the board

## OUT OF SCOPE
- Buttons, select menus or any interactive component (needs a gateway or an interactions endpoint)
- Forum channels and threads
- Any other Discord bridge on the machine, and activating this one on a given machine
- How answers are decided (unchanged: `relay-discord-bridge`, fixed rules)

## ADDED Requirements

### Requirement: Board mode is the default and log mode keeps the old behaviour
The bridge SHALL read `relay_discord.mode` from machine-local config. An unset or unknown value
SHALL mean `board`. `log` SHALL keep every behaviour of `relay-discord-bridge` that names log
mode, unchanged: the message text, the replies under a post, and posts that stay in the channel.
The mode SHALL be read at each run, so switching it takes effect at the next `post` or `poll`;
a post record SHALL carry the mode it was posted in, and `poll` SHALL treat each record by that
recorded mode.

#### Scenario: Nothing configured
- **WHEN** `relay_discord.mode` is unset and a question is posted
- **THEN** it is posted as a card and its record says `board`

#### Scenario: Log mode is unchanged
- **WHEN** `relay_discord.mode` is `log` and the log-mode unit tests of the bridge run
- **THEN** they pass unchanged

#### Scenario: Mode switched with posts open
- **WHEN** a post was made in log mode and the mode is then switched to board
- **THEN** that post keeps its log-mode handling until it ends, and new questions are cards

### Requirement: Each question is one card
In board mode, `post` SHALL send one message per question whose embed has: as title the
asking project and short session id and the kind of blocking point; as description the question
and the numbered options (options past five as text, answerable by reply) and the one-line
"how to answer"; as footer `<call id>#<key>`; and a colour for the open state. The message
content SHALL be empty, so the channel list shows the card only. Reactions, the post record and
the exit code SHALL be as for a log-mode post. A question longer than the embed limit SHALL be
cut with an ellipsis, never fail the post.

#### Scenario: A two-option question becomes a card
- **WHEN** the relay pipes an envelope with one question and two options, in board mode
- **THEN** one message with an embed (title, question, options 1 and 2, footer `id#key`) is posted, it carries 1️⃣ 2️⃣ ❌, a post record with mode `board` exists, and the command exits 0

#### Scenario: A very long question
- **WHEN** a question longer than the embed description limit is posted
- **THEN** the card carries the question cut with "…", the options and the footer are intact, and the command exits 0

### Requirement: A card shows its state by being edited, never by a reply
In board mode, every acknowledgement that log mode posts as a reply SHALL instead edit the
card's embed: its colour and a state line. The states are: open, left for later (❌), not
taken as an answer (with the reason), recorded (with the recorded answer), answered elsewhere,
closed (no longer waits, nothing decided here), late answer kept until the session is
reachable, late answer handed to the session. A loose channel message from an allowed user
SHALL be noted on the newest open card of that channel as a state line, once per message. The
bot SHALL post no reply in a board channel. The card SHALL be edited only when its rendered
state differs from the last edit, so an unchanged card costs no request per poll.

#### Scenario: Deferred
- **WHEN** an allowed user adds ❌ to an open card
- **THEN** the next poll edits the card to "left for later" and posts no reply

#### Scenario: Recorded
- **WHEN** an allowed user adds 2️⃣ to an open single-select card
- **THEN** the answer file holds option 2, the card is edited to "recorded: <option 2>" with the recorded colour, 🖥️ is added, and no reply is posted

#### Scenario: Nothing changed
- **WHEN** a poll runs over an open card whose state is the same as at the last edit
- **THEN** no edit request is sent for it

### Requirement: An ended card is removed after a linger
When a card's question ends in board mode — recorded here, answered elsewhere, closed, or a late
answer handed to the session — the bridge SHALL edit the card to its final state and set its
deletion time to the end time plus `relay_discord.board_linger_s` (default 120 seconds; 0
deletes at once). Each poll SHALL delete every card whose deletion time has passed, together
with the allowed users' replies to it that the poll has seen, and record the deletion. A card
that is already gone SHALL count as deleted. A refused reply deletion (no Manage Messages) SHALL
leave the reply, be logged once per board channel, and be recorded for `status`; it SHALL never
fail the poll or keep the card. A card whose late answer is still held SHALL stay on the board.
Records SHALL keep their existing seven-day retention after the card is deleted.

#### Scenario: Answered here
- **WHEN** a card is recorded at a poll and the linger is 120 s
- **THEN** the card shows "recorded" until the first poll at least 120 s later, which deletes the card and the allowed user's reply to it

#### Scenario: Answered at the terminal
- **WHEN** the question stops waiting with no decided answer
- **THEN** after the grace the card is edited to "closed", and after the linger it is deleted

#### Scenario: The bot may not delete replies
- **WHEN** deleting a user's reply answers 403
- **THEN** the card itself is still deleted, the reply stays, one warning is logged for the channel, and `status` says replies are left in place

#### Scenario: A late answer waits for its session
- **WHEN** an answer is decided after the question stopped waiting and the session is not reachable
- **THEN** the card shows "kept until the session is reachable" and is not deleted; once a poll hands it over, the card shows "handed to the session" and the linger starts

### Requirement: The board has one header that lists the open cards
In board mode, `poll` SHALL keep one header message per board channel: the number of open cards
and, per open card in posting order, its project, kind, the first 80 characters of its question,
and a jump link to the card. The header SHALL be posted when the first card of the channel is
posted, edited only when its rendered text changes, and say "no open questions" when none is
open. It SHALL be pinned once when the bot may pin; a refused pin SHALL be logged once and
recorded for `status`. A deleted header SHALL be posted again at the next change. The header id
SHALL live in the bridge's board state file in the relay's state directory, never in a
repository.

#### Scenario: Two questions open
- **WHEN** two cards are open in the board channel
- **THEN** the header reads "2 open" and holds two lines, each with a working jump link to its card

#### Scenario: The last card is deleted
- **WHEN** the last open card ends and is deleted
- **THEN** the header is edited to "no open questions"

#### Scenario: Someone deleted the header
- **WHEN** the header message no longer exists and the open set changes
- **THEN** a new header is posted and its id replaces the old one in the board state

### Requirement: Notifications do not stay on the board
In board mode, `notify` SHALL post to `relay_discord.notify_channel_id` when it is set, and those
messages SHALL stay. When it is not set, it SHALL post to the board channel and record the
message for deletion after `relay_discord.notify_ttl_s` (default 3600 seconds); `poll` SHALL
delete expired notifications. The exit code SHALL be as in log mode.

#### Scenario: No notification channel
- **WHEN** a notification is posted in board mode with no notify channel set
- **THEN** it appears in the board channel and the first poll after one hour deletes it

#### Scenario: A notification channel is set
- **WHEN** `relay_discord.notify_channel_id` is set
- **THEN** the notification is posted there and never deleted by the bridge

### Requirement: Status says what the board holds
`set-relay-discord status` SHALL report the mode; in board mode also the open cards, the cards
waiting for deletion, the header (present, pinned or not), whether reply deletion and pinning
were refused, and the expired notifications not yet deleted. It SHALL print no question or
answer text.

#### Scenario: A board with one open card
- **WHEN** status runs with one open card, a pinned header, and no refusals
- **THEN** the output names board mode, 1 open card, 0 waiting for deletion, the header pinned, and no question text
