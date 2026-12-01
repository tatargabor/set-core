## Context

Board mode (`relay-discord-card-board`, live since 2026-12-01) keeps a text channel down to the
open cards plus a pinned header. The owner asked for a forum instead: on a phone a forum's post
list is the card view. The facts below were read from Discord's developer docs on 2026-12-01
(channel, threads, permissions and message pages), not from memory:

- A forum post is `POST /channels/<forum>/threads` with a thread name (1–100 chars), a `message`
  (content and/or up to 10 embeds), `applied_tags` (max 5 per post) and `auto_archive_duration`
  (60, 1440, 4320 or 10080). "A message is created that has the same ID as the thread."
- Creating a post needs only SEND_MESSAGES on the forum; messages inside need
  SEND_MESSAGES_IN_THREADS. Renaming and archiving need MANAGE_THREADS **or being the creator**;
  locking always needs MANAGE_THREADS.
- In an archived thread nobody can edit messages or add reactions. A message unarchives a thread
  unless it is locked; a locked thread is reopened only by MANAGE_THREADS.
- Forum tags: up to 20 per forum, names 0–20 chars, created through `available_tags` with
  MANAGE_CHANNELS.
- Forum threads behave like text-channel threads for reading messages; the docs do not say a user
  message in a post carries a reference to the starter.

## Goals / Non-Goals

**Goals:** the forum list shows exactly the questions that wait; answering stays the same; the
board and log modes are untouched.

**Non-Goals:** pinned posts, status tags, media channels, buttons.

## Decisions

**1. One code path for "carded" modes.** `board` and `forum` share the card render, `_ack`,
`_show`, `_end`'s linger and the non-answer state display. They differ only where Discord differs:
how a post is created, where replies come from, and what the sweep does at the end (delete vs
archive). Alternative: a separate forum module — rejected, it would fork the answer path that the
card board just had reviewed and live-tested.

**2. The thread id is the record's channel and message.** The starter message has the thread's
id, so reactions (`/channels/<thread>/messages/<thread>/reactions`) and card edits address the
same pair as a board card. The record also keeps `forum_id` for notifications and tags.

**3. Every allowed message in the post is a reply.** The docs do not promise a reference to the
starter, and a person typing in a post means it as an answer. The poll's reply scan treats a
forum record's thread as the reference for its messages; the starter (author: the bot) never
counts.

**4. Archive and lock, renamed with the outcome.** One `PATCH /channels/<thread>` with
`name`, `archived: true`, `locked: true`. The lock keeps a late message from silently reopening the
post (a reopened post would re-enter the list with nothing waiting). 403 → retry once without
`locked` (the creator may archive), and record the refusal. The rename puts ✅/🔒 first so the
archived list reads at a glance. The card edit happens before the archive, because an archived
thread cannot be edited.

**5. `auto_archive_duration` 10080.** A question may wait longer than a day; an auto-archived
post would leave the list while its question still waits.

**6. Project tags are best effort.** The tag is looked up by name; creating one needs
MANAGE_CHANNELS. A refusal is recorded once and the post goes out without a tag.

**7. Setup decides the mode from the channel type.** A board mode pointed at a forum would fail
every post (messages cannot be sent directly in a forum), so the channel type is the truth.

## Risks / Trade-offs

- [The 403 on lock leaves posts reopenable] → status names it; the guide lists Manage Threads.
- [A held late answer keeps a post open for long] → as in board mode; the question is still the
  owner's business.
- [Tag churn: 20 tags max] → when the forum is full, no new tag is made; logged once.

## Migration Plan

Run setup with the forum channel's id; it switches the mode. Open board cards keep their board
handling until they end (the record carries its mode). Rollback: setup with the text channel.
