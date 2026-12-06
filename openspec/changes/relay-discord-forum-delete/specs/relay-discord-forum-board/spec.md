## REMOVED Requirements

### Requirement: An ended post is archived and locked after the linger
**Reason**: An archived post stays in Discord's forum list, so an ended question kept asking for attention (B-341); the owner asked for the post to disappear.
**Migration**: Ended posts are deleted (see "An ended post is deleted"). `relay_discord.forum_ended archive` in machine config keeps the archive-and-lock behaviour.

## ADDED Requirements

### Requirement: An ended post is deleted
When a forum post's question ends, the bridge SHALL remove the post from the forum by deleting
its thread. A post that was answered on Discord SHALL first show its final state for
`relay_discord.board_linger_s` and be deleted by the first poll after it. A post that ended any
other way (answered elsewhere, released, timed out, closed) SHALL be deleted in the poll that
notices the end, with no linger. A thread that is already gone SHALL count as done. A post
whose late answer is still held SHALL stay open. When the delete is refused with status 403,
the bridge SHALL rename the post with its outcome mark (✅ when answered, 🔒 when closed),
archive and lock it as before, record the refusal for `status`, and log it once per forum. A
delete that fails for another reason SHALL be tried again on later polls, five times at most,
and SHALL then be given up with a warning. With `relay_discord.forum_ended` set to `archive`
the bridge SHALL NOT delete: it SHALL rename, archive and lock every ended post after the
linger; any other value of the key SHALL mean delete.

#### Scenario: Answered on Discord
- **WHEN** a post is answered by a reaction and the linger passes
- **THEN** the next poll deletes the post's thread, and the record says deleted

#### Scenario: Answered on the machine
- **WHEN** the poll finds that a post's question was answered elsewhere
- **THEN** the same poll deletes the post's thread, with no linger

#### Scenario: Delete refused
- **WHEN** the delete answers 403
- **THEN** the post is renamed, archived and locked, status says deleting is refused, and one warning is logged

#### Scenario: The thread is already gone
- **WHEN** the delete answers 404
- **THEN** the record says deleted and nothing is retried

#### Scenario: Archive kept by configuration
- **WHEN** `relay_discord.forum_ended` is `archive` and a post ends
- **THEN** after the linger the post is named with its mark, archived and locked, and no delete is sent

#### Scenario: A held late answer
- **WHEN** a post's late answer is still held for a session that cannot be reached
- **THEN** the post is neither deleted nor archived

## MODIFIED Requirements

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
