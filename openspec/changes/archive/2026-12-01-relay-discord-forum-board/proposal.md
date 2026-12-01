## Why

The card board (`relay-discord-card-board`) keeps only the open questions in a text channel, but
on a phone a text channel is still a chat log with a pinned header on top. The owner asked for
the board to be a Discord **forum**: a forum's post list is a native card view — one post per
question with its own title and tag, and a post that is archived leaves the list by itself while
staying searchable. That replaces the header, the deletion and the "reply to the card, not the
channel" notice with what Discord already does.

## What Changes

- A third mode, `relay_discord.mode` = `forum`. Setup picks it by itself when the configured
  channel is a forum channel (type 15), and picks `board` when a forum mode points at a text
  channel; it says which.
- Each question is one **forum post**: the title is the question (cut to 100 characters), the
  starter message is the same card embed as in board mode, and the asking project is a forum
  tag when the bot may create tags.
- Answering is unchanged — number reactions on the starter message, ❌, ✅ — except that **every
  message an allowed user writes inside the post** counts as a reply; no reply reference needed.
- State changes edit the starter card, as in board mode.
- An ended post shows its final state for the linger, is renamed with the outcome mark
  (✅ answered, 🔒 closed), and is **archived and locked** instead of deleted. A held late answer
  keeps its post open.
- No header in forum mode: the forum list is the board.
- Notifications go to `relay_discord.notify_channel_id` when set, otherwise to a short forum post
  archived after `relay_discord.notify_ttl_s`.
- `status` reports the forum's open posts, posts waiting for archiving, and refusals (lock, tags).

Out of scope: forum post pinning, tags other than the project, media channels, changing how
answers are decided, any other bridge.

## Capabilities

### New Capabilities
- `relay-discord-forum-board`: forum mode — posts, answers inside a post, archive and lock,
  project tags, notifications, status, and setup's channel-type choice.

### Modified Capabilities
- `relay-discord-card-board`: the mode requirement gains the `forum` value.

## Impact

- `lib/set_orch/fleet/relay_discord.py`: thread create/modify calls, forum tags, the mode
  branches (`board` and `forum` both "carded"), the sweep's archive branch, setup's type check.
- `tests/unit/test_relay_discord.py`: forum tests; board and log tests unchanged.
- Discord permissions on the forum: Send Messages (create posts), Send Messages in Threads,
  Add Reactions, Read Message History, Embed Links, Manage Threads (lock); Manage Channels on the
  forum only for creating project tags (degrades to no tag).
