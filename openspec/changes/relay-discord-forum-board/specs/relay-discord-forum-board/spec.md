## IN SCOPE
- Forum mode chosen by config or by setup from the channel type
- One forum post per question: title, card starter message, project tag
- Answers from reactions on the starter message and any allowed user's message in the post
- Ended posts renamed with the outcome, archived and locked after the linger
- Notifications in forum mode, and what `status` reports

## OUT OF SCOPE
- Pinning forum posts, tags other than the project, media channels
- How an answer is decided (unchanged: `relay-discord-bridge`)
- Header messages (board mode only)

## ADDED Requirements

### Requirement: Setup chooses forum mode from the channel type
`set-relay-discord setup` SHALL read the configured channel's type. A forum channel (type 15)
SHALL set `relay_discord.mode` to `forum`; a text channel while the mode is `forum` SHALL set it
to `board`. Setup SHALL say which mode it set and why. A `log` mode on a text channel SHALL be
kept.

#### Scenario: A forum channel
- **WHEN** setup runs with a forum channel's id
- **THEN** `relay_discord.mode` is `forum` and the output names forum mode

#### Scenario: Forum mode on a text channel
- **WHEN** setup runs with a text channel's id while `relay_discord.mode` is `forum`
- **THEN** the mode becomes `board` and the output says why

### Requirement: Each question is one forum post
In forum mode, `post` SHALL create one forum post per question with
`POST /channels/<forum>/threads`: the name is the question on one line, cut to 100 characters
with "…"; the starter message is the card embed with empty content; `auto_archive_duration` is
10080 minutes; and, when available, the asking project's tag is applied. The post record SHALL
carry the thread id as both `channel_id` and `message_id` (the starter message has the thread's
id) and the forum id. Reactions, the record and the exit code SHALL be as for a board card.

#### Scenario: A question becomes a post
- **WHEN** a two-option question is posted in forum mode
- **THEN** one forum post exists whose name is the question, whose starter is the card with 1️⃣ 2️⃣ ❌, and whose record says `forum` with the thread id as channel and message

#### Scenario: A long question title
- **WHEN** the question is longer than 100 characters
- **THEN** the post name is 100 characters ending in "…" and the card holds the whole question

### Requirement: The asking project is a tag when the bot may make one
The bridge SHALL take the project from the envelope's `source` (the text before " · "), cut to
20 characters. It SHALL apply the forum's existing tag of that name, or add one to the forum's
tags when fewer than 20 exist and the bot may manage the channel. A refused tag creation SHALL
be logged once, recorded for `status`, and the post SHALL be created without a tag. A post SHALL
never fail because of a tag.

#### Scenario: A new project
- **WHEN** a question from a project with no tag is posted and the bot may manage the forum
- **THEN** the forum gains that tag and the post carries it

#### Scenario: Tags refused
- **WHEN** adding the tag answers 403
- **THEN** the post is created without a tag, one warning is logged, and status says tags are refused

### Requirement: Every message in the post is a reply
In forum mode, `poll` SHALL read the messages of each open post's thread and treat every
message from an allowed user, other than the starter, as a reply to the card, in time order,
whether or not it references another message. The answer rules SHALL be the board's.

#### Scenario: A plain message answers
- **WHEN** an allowed user writes "2, after lunch" in the post without using reply
- **THEN** the answer written is option 2 with the note, and the card says recorded

### Requirement: An ended post is archived and locked after the linger
When a forum post's question ends, the bridge SHALL edit the card to its final state and, after
`relay_discord.board_linger_s`, rename the post with the outcome mark (✅ when answered, 🔒 when
closed) and archive and lock it in one request. When locking is refused, it SHALL archive
without locking, record the refusal for `status`, and log it once. A post that is already
archived or gone SHALL count as done. A post whose late answer is still held SHALL stay open.
Replies SHALL NOT be deleted in forum mode.

#### Scenario: Answered on Discord
- **WHEN** a post is answered by a reaction and the linger passes
- **THEN** the post is named "✅ …", archived and locked, and the record says archived

#### Scenario: Lock refused
- **WHEN** the archive-and-lock request answers 403
- **THEN** the post is archived without the lock, status says locking is refused, and one warning is logged

### Requirement: Notifications in forum mode
In forum mode, `notify` SHALL post to `relay_discord.notify_channel_id` when it is set. Without
it, it SHALL create a forum post named "🔔 <agent>" holding the message, and `poll` SHALL archive
it after `relay_discord.notify_ttl_s`.

#### Scenario: No notification channel
- **WHEN** a notification arrives in forum mode with no notify channel
- **THEN** a "🔔" post is created, and the first poll after the TTL archives it

### Requirement: Status says what the forum holds
In forum mode `status` SHALL report the open posts, the posts waiting for archiving, and whether
locking or tag creation was refused, with no question or answer text.

#### Scenario: One open post
- **WHEN** status runs with one open forum post and no refusals
- **THEN** it names forum mode, 1 open post, 0 waiting for archiving, and no question text
