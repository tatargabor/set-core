## 1. Mode and state (core, `lib/set_orch/fleet/relay_discord.py`)

- [x] 1.1 `mode(get)`: `relay_discord.mode` → `board` unless exactly `log`; `post` writes `mode` into each record; a record without `mode` is read as `log`. Tests: unset → board, `log` → log, unknown → board, old record → log. [REQ: board-mode-is-the-default-and-log-mode-keeps-the-old-behaviour]
- [x] 1.2 Board state `<relay state>/discord/board.json` (mode 600, atomic): per channel the header id, pinned flag, guild id, refusal flags (`replies_refused`, `pin_refused`), and expiring notifications `{channel, message_id, expires}`. Outside `discord/posts/`; a test asserts `load_records` never returns it. [REQ: the-board-has-one-header-that-lists-the-open-cards]
- [x] 1.3 Config readers with defaults: `board_linger_s` 120 (0 allowed), `notify_ttl_s` 3600, `notify_channel_id`, `guild_id`; a bad value falls back to the default with a warning. Tests. [REQ: an-ended-card-is-removed-after-a-linger]

## 2. Discord transport

- [x] 2.1 Client calls: `send` with `embeds` and empty content, `edit` (PATCH message embeds), `delete` (DELETE message; 404 → done), `pin` (PUT pins). The fake Discord in the tests learns the same three and keeps message state, so a test can assert what the channel holds. [REQ: each-question-is-one-card]

## 3. Cards

- [x] 3.1 `card_embed(rec_or_entry, state, detail)`: title (source + kind), description (question cut with "…" to the embed limit, options 1–5, the rest as text, how to answer, state line), footer `id#key`, colour per state. Tests: two options, long question keeps options and footer, multi-select wording, every state renders. [REQ: each-question-is-one-card]
- [x] 3.2 `post` in board mode: card message with empty content, reactions and exit code as in log mode, record with `mode: board` and the rendered hash; the board header is posted or updated for the channel. Tests incl. a mid-envelope failure. [REQ: each-question-is-one-card, the-bridge-posts-each-relayed-question-to-the-channel]
- [x] 3.3 Replace every `_reply` site in `_poll_one`, `_deliver_late` and the loose-message notice with `_ack(rec, state, detail)`: log mode → the existing reply text unchanged; board mode → PATCH the card only when the rendered hash differs, store the new hash. Tests: deferred, unclear, recorded (+🖥️), answered elsewhere, closed, late held, late delivered, loose notice — each asserts no reply in board mode; an unchanged card sends no request. Board twins of 'answered elsewhere' and 'two reactions' added after the verify. [REQ: a-card-shows-its-state-by-being-edited-never-by-a-reply, a-written-answer-reaches-the-relay-and-is-acknowledged, an-answer-shape-the-bridge-cannot-take-is-logged-and-acknowledged-never-silent]
- [x] 3.4 The existing log-mode test suite passes unchanged with `relay_discord.mode` = `log` set in its fixture; the default-mode fixture covers board. [REQ: board-mode-is-the-default-and-log-mode-keeps-the-old-behaviour]

## 4. Linger, delete, header

- [x] 4.1 Reply ids: the poll's reply scan stores the ids of allowed users' replies per record (`reply_ids`). Test. [REQ: an-ended-card-is-removed-after-a-linger]
- [x] 4.2 (mutations run 2026-12-01: linger ignored → 6 fail, edit dedup removed → 1, ack always replies → 5, pin every edit → 1 after a strengthened header test, reply ids not kept → 2) `_end` in board mode sets `delete_after = ended + linger`, except a late answer still held; a sweep in `poll` (over ended records too, not only open ones) deletes due cards and their reply ids, marks `deleted`, records a 403 on a reply as `replies_refused` (one warning per channel), never fails the poll. Tests: linger respected, 0 deletes at once, 404 counts as deleted, 403 on reply keeps the card deletion, held late answer stays. Mutation: drop the linger check → the linger test fails. [REQ: an-ended-card-is-removed-after-a-linger, a-post-whose-question-no-longer-waits-is-closed]
- [x] 4.3 Header: render from the open board records of a channel in posting order (count, project, kind, 80 chars, jump link `https://discord.com/channels/<guild>/<channel>/<message>`), "no open questions" when empty; PATCH only on change; 404 on PATCH → post a new one; pin once, 403 → `pin_refused`. Guild id from config, else one `GET /channels/<id>` kept in the board state. Tests per header scenario. [REQ: the-board-has-one-header-that-lists-the-open-cards]
- [x] 4.4 Setup stores `relay_discord.guild_id` from the channel check. Test. [REQ: setup-wires-one-machine-and-says-what-it-checked]

## 5. Notifications and status

- [x] 5.1 `notify` in board mode: `notify_channel_id` when set (kept); else the board channel with an expiry in the board state; `poll` deletes expired ones. Tests for both. [REQ: notifications-do-not-stay-on-the-board, the-bridge-also-posts-the-relay-s-notifications]
- [x] 5.2 `status`: mode; in board mode open cards, cards waiting for deletion, header present/pinned, refusals, expired notifications pending. Test asserts no question text in the output. [REQ: status-says-what-the-board-holds]
- [x] 5.3 The no-text log test extended to a board-mode post + poll + delete cycle. [REQ: status-says-what-the-board-holds]

## 6. Wrap-up

- [x] 6.1 Full relay test suites green (18 relay suites, 592 passed after the review fixes; the bridge suite 74, of which the 48 log-mode tests unchanged) (`tests/unit/test_relay_discord.py` and the question-relay suites); regression set-diff per the `regression-baseline` skill if anything outside fails. [REQ: board-mode-is-the-default-and-log-mode-keeps-the-old-behaviour]
- [x] 6.2 Independent review of the diff by a `sonnet` reviewer agent; every finding fixed with a test or answered. Done 2026-12-01: 0 CRITICAL, 8 WARNING, 14 NIT. Fixed with a test each (mutation-checked): W1 a reply in the linger is deleted with the card; W2 a reply delete failing on 429/5xx is retried, the card not marked deleted; W3 per-process temp names and an unreadable board.json is never overwritten; W4/W5 `board.lock` (flock, bounded 20 s) around housekeeping, header refresh and the notify append; W6 the current `PUT …/messages/pins/<id>` route with the old one as fallback, and the guide names Pin Messages; W7 the real REST routes and bodies held through an injected opener; W8 the linger-window reply test. NITs fixed: pin retries bounded (`PIN_TRIES`), answer markdown escaped in the card, `_ack` saves only on change, the header drop asserted at the card's END, a whole poll on a record without `mode`. NITs left, with the reason: the pin system message stays (deleting it needs its id from a channel scan; cosmetic); a loose channel message stays (not the bot's to delete); a card whose delete fails for 7 days is orphaned when its record is pruned (same retention as log mode); `notify_channel_id` equal to the board channel keeps notifications (that is what setting it means); a failed "recorded" edit leaves the card at its previous state until deleted (log mode loses a failed reply the same way). [REQ: a-card-shows-its-state-by-being-edited-never-by-a-reply] [REQ: a-card-shows-its-state-by-being-edited-never-by-a-reply]
- [x] 6.3 `--help` text and the capability-guide line mention board mode and `relay_discord.mode`. [REQ: status-says-what-the-board-holds]
- [x] 6.4 Live check with a real bot and channel — extends `relay-discord-bridge` 4.1: a question appears as a card under the header, 1️⃣ records it, the card shows "recorded" and is gone after the linger together with the reply, the header returns to "no open questions". NEEDS the owner's bot token and channel, and the owner's decision on switching `auto_answer.forward_command` from the machine's current bridge (it drops that bridge's content filtering). Stays open until done. **Done 2026-12-01 on the owner's machine** (owner chose the existing bot and the full switch): a bot that cannot manage roles can neither see nor fix a channel it created inside a private category (GET/PUT permissions/DELETE/POST with overwrites all 403) — the owner added the bot to the channel by hand, then `setup --replace` passed every check. A relayed question posted as a card at 22:38:57 under a pinned header; an allowed 1️⃣ was written at the next poll (`answer written (reaction)`), the card showed Recorded and was deleted at 22:42:27 (`card deleted from the board`), after the 120 s linger. Two later questions were answered `[via discord]`. [REQ: an-ended-card-is-removed-after-a-linger]

## Acceptance Criteria (from spec scenarios)

### board-mode-is-the-default-and-log-mode-keeps-the-old-behaviour
- [x] AC-1: WHEN `relay_discord.mode` is unset and a question is posted THEN it is a card and its record says `board` [REQ: board-mode-is-the-default-and-log-mode-keeps-the-old-behaviour, scenario: nothing-configured]
- [x] AC-2: WHEN the mode is `log` and the bridge's log-mode tests run THEN they pass unchanged [REQ: board-mode-is-the-default-and-log-mode-keeps-the-old-behaviour, scenario: log-mode-is-unchanged]
- [x] AC-3: WHEN a log-mode post is open and the mode switches to board THEN that post keeps log handling and new questions are cards [REQ: board-mode-is-the-default-and-log-mode-keeps-the-old-behaviour, scenario: mode-switched-with-posts-open]

### each-question-is-one-card
- [x] AC-4: WHEN a two-option question is posted in board mode THEN one embed card with title, question, options 1–2 and footer `id#key` is posted, with 1️⃣ 2️⃣ ❌, a `board` record, exit 0 [REQ: each-question-is-one-card, scenario: a-two-option-question-becomes-a-card]
- [x] AC-5: WHEN a question longer than the embed limit is posted THEN it is cut with "…", options and footer intact, exit 0 [REQ: each-question-is-one-card, scenario: a-very-long-question]

### a-card-shows-its-state-by-being-edited-never-by-a-reply
- [x] AC-6: WHEN an allowed ❌ lands THEN the card is edited to "left for later" and no reply is posted [REQ: a-card-shows-its-state-by-being-edited-never-by-a-reply, scenario: deferred]
- [x] AC-7: WHEN an allowed 2️⃣ lands on a single-select card THEN the answer file holds option 2, the card says recorded, 🖥️ is added, no reply [REQ: a-card-shows-its-state-by-being-edited-never-by-a-reply, scenario: recorded]
- [x] AC-8: WHEN a poll finds a card's state unchanged THEN no edit request is sent [REQ: a-card-shows-its-state-by-being-edited-never-by-a-reply, scenario: nothing-changed]

### an-ended-card-is-removed-after-a-linger
- [x] AC-9: WHEN a card is recorded and the linger is 120 s THEN it stays until the first poll ≥ 120 s later, which deletes it and the reply [REQ: an-ended-card-is-removed-after-a-linger, scenario: answered-here]
- [x] AC-10: WHEN the question stops waiting with nothing decided THEN after the grace the card says closed and after the linger it is deleted [REQ: an-ended-card-is-removed-after-a-linger, scenario: answered-at-the-terminal]
- [x] AC-11: WHEN deleting a reply answers 403 THEN the card is still deleted, the reply stays, one warning, status says replies are left [REQ: an-ended-card-is-removed-after-a-linger, scenario: the-bot-may-not-delete-replies]
- [x] AC-12: WHEN a late answer is held for an unreachable session THEN the card stays; after delivery it says handed over and the linger starts [REQ: an-ended-card-is-removed-after-a-linger, scenario: a-late-answer-waits-for-its-session]

### the-board-has-one-header-that-lists-the-open-cards
- [x] AC-13: WHEN two cards are open THEN the header reads "2 open" with two lines and working jump links [REQ: the-board-has-one-header-that-lists-the-open-cards, scenario: two-questions-open]
- [x] AC-14: WHEN the last open card is deleted THEN the header says "no open questions" [REQ: the-board-has-one-header-that-lists-the-open-cards, scenario: the-last-card-is-deleted]
- [x] AC-15: WHEN the header is gone and the open set changes THEN a new header is posted and its id stored [REQ: the-board-has-one-header-that-lists-the-open-cards, scenario: someone-deleted-the-header]

### notifications-do-not-stay-on-the-board
- [x] AC-16: WHEN a notification is posted with no notify channel THEN it is in the board channel and deleted by the first poll after one hour [REQ: notifications-do-not-stay-on-the-board, scenario: no-notification-channel]
- [x] AC-17: WHEN a notify channel is set THEN the notification goes there and is never deleted [REQ: notifications-do-not-stay-on-the-board, scenario: a-notification-channel-is-set]

### status-says-what-the-board-holds
- [x] AC-18: WHEN status runs with one open card, a pinned header, no refusals THEN it names board mode, 1 open, 0 waiting for deletion, header pinned, no question text [REQ: status-says-what-the-board-holds, scenario: a-board-with-one-open-card]
