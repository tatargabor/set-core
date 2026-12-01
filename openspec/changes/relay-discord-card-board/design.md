## Context

`set-relay-discord` (capability `relay-discord-bridge`) is the question relay's Discord outbound:
`post` turns each relayed question into a channel message with numbered reactions, a minute timer
runs `poll`, which decides answers from allowed users' reactions and replies, writes the answer
file, and acknowledges every state change with a reply under the post. REST only, standard
library only. It has not yet run against a real bot on any machine (its task 4.1 is open), so a
change of its default behaviour costs no current user.

The owner asked for a Discord view that holds only the questions waiting now, as cards. The
reply-per-state-change design makes the channel a log: an answered question leaves its post plus
one to three bot replies behind, and the open ones sink among them.

## Goals / Non-Goals

**Goals:**
- The board channel holds the open cards, one header, and nothing that has ended — within a
  linger of a couple of minutes.
- Answering stays exactly as it is (reactions, replies, fixed rules), so the answer path's tests
  and its edge cases (late answers, deferral, multi-select) carry over.
- `log` mode stays available, unchanged, for anyone who wants the history in Discord.

**Non-Goals:**
- Buttons or select menus. They arrive as interactions, which need either a gateway websocket
  held open or a public HTTPS endpoint Discord can call. Both are a different process model from
  a one-minute REST poll; reactions already give one-tap answers.
- Forum channels. A forum post per question would hide closed threads by itself, but threads
  change the reply and message-reference model the answer rules are built on.
- Activating the bridge on a machine. Token, channel and the switch of
  `auto_answer.forward_command` are the owner's step (see Risks).

## Decisions

**1. Board is the default; the mode is recorded per post.** `relay_discord.mode` unset → board,
because that is what was asked for and the bridge has no production user yet. Each post record
carries `mode`, and `poll` handles a record by its own mode, so switching the key never leaves a
post half in one style. Alternative: a separate `board` subcommand family — rejected, it would
duplicate post/poll and their tests for one rendering difference.

**2. Edit the card instead of replying.** Every log-mode `_reply` site maps to a card state
(open, deferred, unclear, recorded, answered elsewhere, closed, late held, late delivered,
loose-message notice). One function renders the embed from the record; the rendered form's hash
is stored in the record, and the card is PATCHed only when the hash changes. That keeps an idle
board at zero write requests per poll. Alternative: delete-and-repost on change — rejected, it
loses the user's reactions, which are the answer.

**3. Linger, then delete — not delete at once, not keep.** A tap on 2️⃣ should visibly take
before the card disappears, so the final state stays for `board_linger_s` (120 s ≈ two polls).
Then `DELETE` the card (own message, no permission needed) and the allowed users' replies to it
(needs Manage Messages). Reply ids are collected into the record whenever `poll` sees them, since
the existing reply scan already walks the channel after the oldest open post. A late answer that
is still held keeps its card: that question is still the owner's business. Alternative: archive
by editing into a collapsed one-liner — rejected, the channel would still grow without bound.

**4. The header.** One message per board channel, rendered from the open records in posting
order, PATCHed on change, pinned once if allowed. Jump links need the guild id: setup stores it
from `GET /channels/<id>` (`relay_discord.guild_id`); when it is missing (a machine set up before
this change) `poll` fetches the channel once and keeps the id in the board state. The board state
is `<relay state>/discord/board.json` — outside `discord/posts/`, so `load_records` never reads it
as a post.

**5. Notifications.** A notification is an event, not a question; on a board it is noise once
read. With `notify_channel_id` set it goes there and stays; without it, it goes to the board
channel with an expiry in the board state, and `poll` deletes it after `notify_ttl_s`.

**6. Permissions degrade, never fail.** A 403 on deleting a reply or pinning is recorded in the
board state, logged once per channel, and shown by `status`. A 404 on any delete counts as done.
The poll's exit code changes only for 401/403 on the bot's own reads, as today.

**7. No text in logs or state beyond what log mode already keeps.** The header and cards carry
question text on Discord, as log mode's messages do. Logs carry ids, states and HTTP statuses.

## Risks / Trade-offs

- [Deleted replies remove the answer from Discord's history] → the answer file and the post
  record keep it for the record's seven-day retention; `log` mode exists for those who want the
  history in Discord.
- [A user answers in the linger window after "answered elsewhere"] → the record is no longer
  open, so the reply is not taken; the card already says the question ended. Same as log mode.
- [Rate limits on a burst of ended cards] → deletions are ordinary REST calls through the
  existing rate-limit retry; at most a handful per poll in practice.
- [Activating this bridge on the owner's machine replaces another bridge that filters content]
  → the machine's current forward command is a different bridge with its own content filtering
  and audience gate. Switching `auto_answer.forward_command` to this one drops those. That is
  the owner's decision at activation, named in the task list, never done by this change.

## Migration Plan

None for data. Existing post records without `mode` are read as `log` (they were posted as
plain messages). Rollback: set `relay_discord.mode` to `log`.

## Open Questions

None blocking. The real-bot end-to-end check stays with `relay-discord-bridge` task 4.1, which
this change extends with board-mode steps.
