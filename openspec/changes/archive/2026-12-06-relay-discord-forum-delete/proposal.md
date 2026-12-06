## Why

In forum mode an ended question's post stays on Discord: the bridge renames, archives and locks
it, and Discord's forum list keeps showing archived posts. It also takes about four minutes
after the answer, because a post answered on the machine waits out a two-minute grace and then
a two-minute linger (B-341, measured 2026-12-06). The owner: „igazaból discordon el is kelene
tunjon a kartya ne maradjon ott a veégtelenségig”.

## What Changes

- **BREAKING** for forum mode: an ended post is deleted, not archived. `relay_discord.forum_ended`
  set to `archive` keeps the old behaviour.
- A post that ended anywhere but on Discord (answered on the machine, released, timed out) is
  removed at the poll that notices it, with no linger: there is nothing left to read on it. A
  post answered on Discord keeps its linger, so the acknowledgement can be seen.
- The relay records the call ids whose wait ended; the bridge closes such a post without the
  two-minute grace, which exists only for a post whose waiting record is not written yet.
- A forum notification post is deleted after its TTL.
- When Discord refuses the delete, the bridge falls back to archiving and `status` says so.

## Capabilities

### New Capabilities

### Modified Capabilities
- `relay-discord-forum-board`: an ended post and an expired notification are deleted; status names removal.
- `relay-discord-bridge`: a call the relay recorded as ended closes its post without the grace.

## Impact

- `lib/set_orch/fleet/relay_discord.py` (delete route, the end of a forum post, status, help text),
  `lib/set_orch/fleet/question_relay.py` (the record of ended calls), their unit tests.
- The bot needs Manage Threads on the forum to delete a post; it already needs it to lock one.
- A late reply to a deleted post has no post to land on; the late-answer path keeps working for
  posts still held open by a held late answer.
- The capability guide's Discord row.
