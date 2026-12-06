# relay-discord-forum-board Specification

## Purpose
The question relay's Discord bridge in a forum channel: one post per relayed question, answered
by a reaction or a reply, and gone from the forum once its question has ended — deleted, or
renamed, archived and locked where the operator keeps that setting or the forum refuses a
delete. A post whose question still waits is never taken away. The bridge's transport, its
answers and its ended records are `relay-discord-bridge`; the card board of a text channel is
`relay-discord-card-board`.

## Requirements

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

### Requirement: Notifications in forum mode
In forum mode, `notify` SHALL post to `relay_discord.notify_channel_id` when it is set. Without
it, it SHALL create a forum post named "🔔 <agent>" holding the message, and `poll` SHALL delete
it after `relay_discord.notify_ttl_s`, or archive it when `relay_discord.forum_ended` is
`archive` or the delete is refused.

#### Scenario: No notification channel
- **WHEN** a notification arrives in forum mode with no notify channel
- **THEN** a "🔔" post is created, and the first poll after the TTL deletes it

### Requirement: Status says what the forum holds
In forum mode `status` SHALL report the open posts, the ended posts waiting for removal, and
whether deleting, locking or tag creation was refused, with no question or answer text.

#### Scenario: One open post
- **WHEN** status runs with one open forum post and no refusals
- **THEN** it names forum mode, 1 open post, 0 waiting for removal, and no question text

### Requirement: An ended post is deleted
When a forum post's question ends, the bridge SHALL remove the post from the forum by deleting
its thread. A post that was answered on Discord SHALL first show its final state for
`relay_discord.board_linger_s` and be deleted by the first poll after it. A post whose answer
the relay holds from elsewhere SHALL be deleted by the poll that finds that answer. A post
that ended any other way that the relay knows of (released, timed out, the carrier's own end)
SHALL be deleted by the first poll that finds the end at least 20 seconds old: without an
answer in hand, a call that is handed to another carrier looks ended for a moment. Neither
waits for the linger, and neither gets an acknowledgement written into it first. A post whose delete did not succeed
in that poll SHALL NOT keep looking open: it SHALL carry its outcome mark until it is gone. A post the bridge only assumes ended, because its call
has had no waiting record for longer than the grace, SHALL keep the linger. A thread that is
already gone SHALL count as done. A post whose late answer is still held SHALL stay open.

The bridge SHALL delete only a thread it created itself: it SHALL refuse, with a warning and
no delete, an id that is empty, that is the forum's own id or the id of any channel named in
its configuration, or that differs from the post's own message id; such a post SHALL be
archived instead and counted in `status`.

When the delete is refused with status 403, the bridge SHALL rename the post with its outcome
mark (✅ when answered, 🔒 when closed), archive and lock it as before, record the refusal and
its time for `status`, and log it once per forum; it SHALL try a delete in that forum again
after six hours, and a delete that succeeds SHALL clear the refusal. A delete that fails
because the service could not be reached, limits the rate or answers with a server error SHALL
be tried again on later polls without counting, for at most 24 hours after the post ended. Any
other failure SHALL count, and after five of them the bridge SHALL fall back to rename, archive
and lock, so that the post does not stay open in the forum's list; only when that fails as well
SHALL the post be given up, with a warning and a count in `status`. Deletes in one poll SHALL
be spaced like the bridge's other calls.

A reply typed into a post after it was deleted has no post to arrive in; with `archive` a
reply into an archived post still reopens it. That is the price of removing the post. With `relay_discord.forum_ended` set to `archive`
the bridge SHALL NOT delete: it SHALL rename, archive and lock every ended post after the
linger; any other value of the key SHALL mean delete.

Before a post is deleted, and before it is archived by any path (the configured archive, the
fallback after a refused or failing delete, a target the guard refuses), the bridge SHALL read
the waiting records again. A post whose call waits at that moment SHALL be neither deleted nor
archived nor locked: it is the only place the question can be answered from a phone. A post
that had ended without an answer SHALL then be open again, polled and answerable, and an
outcome an earlier failed delete wrote on its card SHALL be taken back. A post that was
answered SHALL be left as it is until its call's waiting record is gone, and SHALL NOT be
polled as open again: its answer was taken already.

#### Scenario: Answered on Discord
- **WHEN** a post is answered by a reaction and the linger passes
- **THEN** the next poll deletes the post's thread, and the record says deleted

#### Scenario: Answered on the machine
- **WHEN** the poll finds the answer to a post's question, written elsewhere
- **THEN** the same poll deletes the post's thread, with no linger

#### Scenario: Delete refused
- **WHEN** the delete answers 403
- **THEN** the post is renamed, archived and locked, status says deleting is refused, and one warning is logged

#### Scenario: The thread is already gone
- **WHEN** the delete answers 404
- **THEN** the record says deleted and nothing is retried

#### Scenario: A server error
- **WHEN** the delete answers 500 on five polls and 204 on the sixth
- **THEN** the post is deleted on the sixth poll and was never archived

#### Scenario: A delete that keeps failing
- **WHEN** the delete answers 400 on five polls
- **THEN** the post is renamed, archived and locked instead of staying open

#### Scenario: A refused forum is asked again
- **WHEN** a forum refused a delete with 403 more than six hours ago and another post of it ends
- **THEN** one delete is tried, and its success clears the refusal

#### Scenario: The forum's own id
- **WHEN** a post's record names the forum's id, or a configured channel's id, as the thread to delete
- **THEN** no delete is sent, a warning is logged, and the post is archived and counted in `status`

#### Scenario: A post the bridge only assumes ended
- **WHEN** a post's call has no waiting record, no ended record and no answer, and the grace has passed
- **THEN** the post is closed and keeps its linger before it is deleted

#### Scenario: A delete that failed for now
- **WHEN** a post ended on the machine and its delete answers 500 in the poll that tries it
- **THEN** the post carries its outcome mark and takes no answer, and the delete is tried again

#### Scenario: Archive kept by configuration
- **WHEN** `relay_discord.forum_ended` is `archive` and a post ends
- **THEN** after the linger the post is named with its mark, archived and locked, and no delete is sent

#### Scenario: The call waits again under the archive setting
- **WHEN** `relay_discord.forum_ended` is `archive`, a post ended without an answer, and its call's waiting record is written again before the linger ends
- **THEN** the post is neither archived nor locked, and it is open again

#### Scenario: An answered post whose hook has not finished
- **WHEN** a post was answered on Discord and its call's waiting record is still there when the linger ends
- **THEN** the post is neither deleted nor archived and is not polled as open, and it leaves as configured once the record is gone

#### Scenario: A reopened post after a failed delete
- **WHEN** a failed delete wrote the closed outcome on a post's card and the call then waits again
- **THEN** the post is open again and its card no longer says it is closed

#### Scenario: A held late answer
- **WHEN** a post's late answer is still held for a session that cannot be reached
- **THEN** the post is neither deleted nor archived
