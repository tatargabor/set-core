## 1. The relay records an ended call (core: `lib/set_orch/fleet/question_relay.py`)

- [ ] 1.1 Where a waiting record is removed because the wait ended, record the call id and the time (id and time only), prune records older than a day, never fail the hook over it [REQ: a-call-the-relay-recorded-as-ended-closes-its-post-without-the-grace]
- [ ] 1.2 Tests: the record is written on every end path of the question hook and the permission hook, holds no text, and is pruned [REQ: a-call-the-relay-recorded-as-ended-closes-its-post-without-the-grace]

## 2. The bridge (core: `lib/set_orch/fleet/relay_discord.py`)

- [ ] 2.1 `ended_ids()` beside `released_ids()`; `_poll_one` treats a gone call that is recorded as ended as stale inside the grace; unreadable records mean none [REQ: a-call-the-relay-recorded-as-ended-closes-its-post-without-the-grace]
- [ ] 2.2 `Discord.delete_thread(thread_id)`: `DELETE /channels/{id}`, 404 means gone [REQ: an-ended-post-is-deleted]
- [ ] 2.3 The end of a forum post: delete by default, at once for a post that did not end on Discord, after the linger for one answered there; 403 falls back to rename + archive + lock and records the refusal; other failures retried five times; `relay_discord.forum_ended archive` keeps the old path; a held late answer keeps the post [REQ: an-ended-post-is-deleted]
- [ ] 2.4 Forum notification posts are deleted after the TTL, with the same fallback [REQ: notifications-in-forum-mode]
- [ ] 2.5 `status` and the help text: "waiting for removal", the delete refusal [REQ: status-says-what-the-forum-holds]
- [ ] 2.6 Tests in `tests/unit/test_relay_discord.py`: every scenario of the three forum requirements and of the grace requirement; the archive tests move under `forum_ended archive` [REQ: an-ended-post-is-deleted]

## 3. Proof

- [ ] 3.1 A `sonnet` review of the GLM-written diff before it is committed; findings fixed first [REQ: an-ended-post-is-deleted]
- [ ] 3.2 On the real forum: a permission prompt answered on the panel is gone from the forum list within one poll; the bridge's log shows the delete; `set-relay-discord status` shows no refusal [REQ: an-ended-post-is-deleted]
- [ ] 3.3 The capability guide's Discord row says a forum post is deleted when its question ends; B-341 closed with the evidence [REQ: status-says-what-the-forum-holds]

## Acceptance Criteria (from spec scenarios)

- [ ] AC-1: WHEN a post is answered by a reaction and the linger passes THEN the next poll deletes the post's thread, and the record says deleted [REQ: an-ended-post-is-deleted, scenario: answered-on-discord]
- [ ] AC-2: WHEN the poll finds that a post's question was answered elsewhere THEN the same poll deletes the post's thread, with no linger [REQ: an-ended-post-is-deleted, scenario: answered-on-the-machine]
- [ ] AC-3: WHEN the delete answers 403 THEN the post is renamed, archived and locked, status says deleting is refused, and one warning is logged [REQ: an-ended-post-is-deleted, scenario: delete-refused]
- [ ] AC-4: WHEN the delete answers 404 THEN the record says deleted and nothing is retried [REQ: an-ended-post-is-deleted, scenario: the-thread-is-already-gone]
- [ ] AC-5: WHEN `relay_discord.forum_ended` is `archive` and a post ends THEN after the linger the post is named with its mark, archived and locked, and no delete is sent [REQ: an-ended-post-is-deleted, scenario: archive-kept-by-configuration]
- [ ] AC-6: WHEN a post's late answer is still held for a session that cannot be reached THEN the post is neither deleted nor archived [REQ: an-ended-post-is-deleted, scenario: a-held-late-answer]
- [ ] AC-7: WHEN a notification arrives in forum mode with no notify channel THEN a "🔔" post is created, and the first poll after the TTL deletes it [REQ: notifications-in-forum-mode, scenario: no-notification-channel]
- [ ] AC-8: WHEN status runs with one open forum post and no refusals THEN it names forum mode, 1 open post, 0 waiting for removal, and no question text [REQ: status-says-what-the-forum-holds, scenario: one-open-post]
- [ ] AC-9: WHEN a post is 20 seconds old, its call has no waiting record, and the relay recorded the call as ended THEN the poll closes the post [REQ: a-call-the-relay-recorded-as-ended-closes-its-post-without-the-grace, scenario: answered-on-the-machine-inside-the-grace]
- [ ] AC-10: WHEN a post is 20 seconds old, and its call has neither a waiting record nor an ended record THEN the poll leaves the post open [REQ: a-call-the-relay-recorded-as-ended-closes-its-post-without-the-grace, scenario: a-post-whose-record-is-not-written-yet]
- [ ] AC-11: WHEN the ended records are unreadable and a young post's call has no waiting record THEN the poll leaves the post open [REQ: a-call-the-relay-recorded-as-ended-closes-its-post-without-the-grace, scenario: the-ended-records-cannot-be-read]
