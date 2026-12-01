## 1. Mode and transport (`lib/set_orch/fleet/relay_discord.py`)

- [x] 1.1 `MODE_FORUM`; `mode()` takes `forum` as written; `rec_mode()` knows it; a `carded(rec)` helper for board-or-forum, used at every branch that board mode added. Tests. [REQ: board-mode-is-the-default-and-log-mode-keeps-the-old-behaviour]
- [x] 1.2 Client: `start_post(forum, name, embed, tags)` (`POST /channels/<id>/threads`, `auto_archive_duration` 10080, empty content), `close_post(thread, name, lock)` (`PATCH /channels/<id>`), `forum_tags(forum)` / `add_forum_tag(forum, name)` (`GET`/`PATCH available_tags`). A route-and-body test through an injected opener, as for the board calls. [REQ: each-question-is-one-forum-post]

## 2. Posting

- [x] 2.1 `post` in forum mode: name = the question on one line cut to 100 with "…", the card starter, reactions on the starter, record with `mode: forum`, `channel_id` = `message_id` = thread id, `forum_id`. Tests: a two-option post, a long title. [REQ: each-question-is-one-forum-post]
- [x] 2.2 Project tag: project from `source` before " · ", 20 chars; existing tag by name; else add one when fewer than 20 (403 → `tags_refused`, logged once, post without a tag). Tests: existing tag, new tag, refused. [REQ: the-asking-project-is-a-tag-when-the-bot-may-make-one]

## 3. Answers and ending

- [x] 3.1 Reply scan: for a forum record every message in its thread except the starter is a reply to it. Test: a plain "2, after lunch" message answers with the note. [REQ: every-message-in-the-post-is-a-reply]
- [x] 3.2 Sweep: a due forum record → rename with ✅ (answered) / 🔒 (closed), archive and lock in one PATCH; 403 → archive without the lock, `lock_refused`, logged once; 404 → done; held late answer stays open; replies never deleted. Tests: answered, lock refused, gone, held. [REQ: an-ended-post-is-archived-and-locked-after-the-linger]
- [x] 3.3 Board and log behaviour unchanged: the whole existing suite passes. [REQ: board-mode-is-the-default-and-log-mode-keeps-the-old-behaviour]

## 4. Notifications, status, setup

- [x] 4.1 `notify` in forum mode: notify channel when set, else a "🔔 <agent>" post recorded with an expiry; the sweep archives it. Test. [REQ: notifications-in-forum-mode]
- [x] 4.2 `status` in forum mode: open posts, posts waiting for archiving, lock/tag refusals, no text. Test. [REQ: status-says-what-the-forum-holds]
- [x] 4.3 Setup reads the channel type: forum → mode `forum`; text with mode `forum` → `board`; says which. Tests. [REQ: setup-chooses-forum-mode-from-the-channel-type]
- [x] 4.4 Help text and the capability-guide line name forum mode and its permissions. [REQ: setup-chooses-forum-mode-from-the-channel-type]

## 5. Wrap-up

- [x] 5.1 (2026-12-01: relay suites 611 passed, bridge suite 102; mutations — forum reply reference required → 3 fail, posts never archived → 3, setup ignores type → 1, no forum linger → 2, tags asked again after a refusal → 1) Relay suites green; mutations of the archive, the reply-scan and the setup type check each caught. [REQ: an-ended-post-is-archived-and-locked-after-the-linger]
- [x] 5.2 Live on the owner's machine: a forum channel with the bot added (Send Messages, Send Messages in Threads, Add Reactions, Read Message History, Embed Links, Manage Threads, Manage Channels for tags), setup switches to forum, a relayed question appears as a post, a 1️⃣ answers it, the post is archived after the linger. Needs the owner's forum channel. **Done 2026-12-01**: the bot created `#relay-forum` (type 15) in the owner's private category, the owner granted it the permissions, `setup` switched the mode to forum by itself. A relayed question (`relay-532bb59f-5da9b061`, handed over 22:58:39) became a post tagged `set-core` (the tag was created by the bot), an allowed reaction was recorded (`how: reaction`), and after the linger the post was archived **and locked** (23:14:28, `archive_result: locked`) — across a hard reboot of the machine in between. Found live and fixed: the post's name was the decider's banner ("🔴 YOU DECIDE — …") on every such post; `post_title` now keeps only its mark and drops `[no-auto]`. The answer typed as a plain message inside a post is unit-tested, not yet seen live. [REQ: each-question-is-one-forum-post]

- [x] 5.3 Independent review (a `sonnet` code-reviewer, 2026-12-01): 1 CRITICAL, 5 WARNING, 6 NIT; board and log behaviour found unchanged. Fixed with a mutation-checked test each: #1 a refused or stale project tag never fails the post (forgotten, posted untagged); #2 an archived post is reopened once for its final card edit and for the rename, archiving gives up after `ARCHIVE_TRIES`; #3 the 7-day prune keeps a card/post that never left the board (up to 4× retention); #4 the board lock is held only around read-change-save (`_update_board`), never across HTTP; #6 status no longer says the log sentence of a forum; #8 once the lock is refused archiving stops asking for it; #9 tag names match case-insensitively and a full forum is said once; #10 a notify channel equal to the main channel is the board, and a 🔔 title is one line; #11 a gone post is counted apart. Accepted and written into the help text: #5 an unlocked archived post reopens on a new message (needs Manage Threads), #7 Discord auto-archives a post after 7 days without activity. Mixed board+forum poll, real routes of the notification post and the archive retries now tested. 110 bridge tests, relay suites 619. After the verify (PASS, 3 warnings): tests for the 20-character tag cut, a full forum (20 tags) and a post deleted by hand at archive time — 114 bridge tests. [REQ: an-ended-post-is-archived-and-locked-after-the-linger]

## Acceptance Criteria (from spec scenarios)

- [x] AC-1: WHEN setup runs with a forum channel THEN the mode is forum and named [REQ: setup-chooses-forum-mode-from-the-channel-type, scenario: a-forum-channel]
- [x] AC-2: WHEN setup runs with a text channel while the mode is forum THEN the mode becomes board, with the reason [REQ: setup-chooses-forum-mode-from-the-channel-type, scenario: forum-mode-on-a-text-channel]
- [x] AC-3: WHEN a two-option question is posted in forum mode THEN one post named by the question, starter card with 1️⃣ 2️⃣ ❌, record `forum` with the thread id [REQ: each-question-is-one-forum-post, scenario: a-question-becomes-a-post]
- [x] AC-4: WHEN the question is over 100 characters THEN the name is 100 ending "…" and the card holds it whole [REQ: each-question-is-one-forum-post, scenario: a-long-question-title]
- [x] AC-5: WHEN a project has no tag and the bot may manage the forum THEN the tag is added and applied [REQ: the-asking-project-is-a-tag-when-the-bot-may-make-one, scenario: a-new-project]
- [x] AC-6: WHEN adding the tag answers 403 THEN the post has no tag, one warning, status says refused [REQ: the-asking-project-is-a-tag-when-the-bot-may-make-one, scenario: tags-refused]
- [x] AC-7: WHEN an allowed user writes "2, after lunch" in the post THEN option 2 with the note is written and the card says recorded [REQ: every-message-in-the-post-is-a-reply, scenario: a-plain-message-answers]
- [x] AC-8: WHEN a post is answered and the linger passes THEN it is named "✅ …", archived, locked, record archived [REQ: an-ended-post-is-archived-and-locked-after-the-linger, scenario: answered-on-discord]
- [x] AC-9: WHEN archive-and-lock answers 403 THEN archived without lock, status says locking refused, one warning [REQ: an-ended-post-is-archived-and-locked-after-the-linger, scenario: lock-refused]
- [x] AC-10: WHEN a notification arrives with no notify channel THEN a 🔔 post is made and archived after the TTL [REQ: notifications-in-forum-mode, scenario: no-notification-channel]
- [x] AC-11: WHEN status runs with one open post THEN forum mode, 1 open, 0 waiting, no text [REQ: status-says-what-the-forum-holds, scenario: one-open-post]
- [x] AC-12: WHEN the mode is forum and a question is posted THEN it is a forum post with a `forum` record [REQ: board-mode-is-the-default-and-log-mode-keeps-the-old-behaviour, scenario: forum-is-taken-as-written]
