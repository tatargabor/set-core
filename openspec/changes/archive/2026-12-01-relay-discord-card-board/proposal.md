## Why

The owner wants the Discord side of the question relay to read as a board: the questions that
wait right now, one card each, and nothing else. The built-in bridge (`relay-discord-bridge`)
posts one message per question and acknowledges every state change with a reply under it
("recorded", "answered elsewhere", "closed", "left for later"). Answered questions stay in the
channel, so after a day the channel is a log in which the open questions have to be searched
for. Measured on the bridge in use on this machine today: its question list still carries
entries waiting for ~68 days next to the current ones, which is exactly the reading problem.

## What Changes

- A **board mode** for `set-relay-discord`, the default: `relay_discord.mode` = `board` | `log`.
  `log` keeps today's behaviour byte for byte.
- In board mode each question is a **card**: one message with an embed (project and kind as the
  title, the question, the numbered options, the call id and key in the footer). Answering is
  unchanged — numbered reactions and replies, by the same fixed rules.
- Every state change **edits the card** instead of replying under it: deferred, unclear,
  recorded, answered elsewhere, closed, late answer held or delivered.
- A card whose question ended (answered anywhere, closed, late answer delivered) is shown in its
  final state for a short linger (`relay_discord.board_linger_s`, default 120 s) and then
  **deleted**. Allowed users' replies to it are deleted with it when the bot may manage
  messages; when it may not, that is logged once and shown in `status`.
- One **header message** per board channel, edited in place when the open set changes: the open
  count and one line per open card with a jump link. Pinned when the bot may pin.
- **Notifications** in board mode go to `relay_discord.notify_channel_id` when set. Without it
  they go to the board channel and are deleted after `relay_discord.notify_ttl_s`
  (default 3600 s).
- `status` reports the mode, the open cards, the cards waiting for deletion, the header, and
  whether deleting replies and pinning are allowed.

Out of scope: Discord buttons or other interactive components (they need a gateway connection
or a public HTTPS interactions endpoint; the bridge stays REST polling); forum channels;
changing any other bridge on the machine; activating this bridge on the owner's machine
(token, channel and the switch of `auto_answer.forward_command` are the owner's step).

## Capabilities

### New Capabilities
- `relay-discord-card-board`: the board mode — cards, in-place state edits, linger-then-delete,
  the header message, notification placement, and what `status` reports about them.

### Modified Capabilities
- `relay-discord-bridge`: the posting, acknowledgement, closing, loose-message and notification
  requirements now say which behaviour is `log` mode and hand board mode to the new capability;
  setup records the guild id the header's jump links need.

## Impact

- `lib/set_orch/fleet/relay_discord.py` — the Discord client gains edit, delete and pin calls
  and embed sends; `post`, `notify` and `poll` branch on the mode; a board state file beside
  the post records.
- `bin/set-relay-discord` — `status` lines; no new subcommand.
- `tests/unit/test_relay_discord.py` — the fake Discord learns edit, delete and pin; board-mode
  cases beside the existing log-mode ones, which must keep passing unchanged.
- Discord permissions: deleting the bot's own messages needs none; deleting users' replies and
  pinning need Manage Messages (or Pin Messages). Both degrade to "left in place", never to a
  failed poll.
