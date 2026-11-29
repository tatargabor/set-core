# Design — relay-discord-late-answer

## Context

The bridge's poller (`lib/set_orch/fleet/relay_discord.py`, `_poll_one`) checks the waiting
state BEFORE deciding an answer: a post whose call id is in no waiting record, past
`GRACE_S`, is closed with "an answer written here would reach nobody" — its replies are
never read. B-269 measured the cost: the owner's free-text reply, posted after the relay's
3300 s release, was dropped with no log line on either side. Replies that are not formal
replies to the post (no `message_reference`) are dropped even earlier: `poll()`'s reply
collection does `if not ref: continue`. And an answer that does arrive in the waiting path
is written as `{"valasz": text}` — indistinguishable in the session from a terminal answer
(B-243).

## Goals / Non-Goals

**Goals:** no decided answer is ever dropped silently; every ignored answer shape is logged
by shape and acknowledged on Discord; a delivered answer is attributable in the session.

**Non-Goals:** not posting for a call the hook chain rejects (a blocking PreToolUse hook
cannot learn the chain's verdict — B-242's longer-term half, out of scope); no gateway
connection, no new commands.

## Decisions

1. **Decide first, then look at the waiting state.** `_poll_one` computes the verdict from
   the already-gathered reactions and replies before the "no longer waits" branch. An
   `answer` verdict on a still-waiting post takes the existing path unchanged. On a
   no-longer-waiting post it becomes a **late answer**.
2. **Late answers ride the backfill's carrier, not the tool result.** The relay's own rule
   stands — a released question is never answered afterwards — so the late answer is handed
   over as a typed fleet-terminal line, exactly what `relay_backfill.answer_line` +
   `owner_interrupt(label, line)` already do for pulled-in questions. The line names the
   question header, the answer, and that the call it answered has already ended, with the
   provenance in the line itself.
3. **The session is found from the call id, and delivery retries.** The cid is
   `relay-<session 8>-<hash 8>`, so the first leg identifies the session; a live fleet agent
   whose session id starts with those 8 chars gives the terminal label. No match → the
   record stays open with `late` holding the answer and Discord is told it is kept; the
   next poll retries (the poll runs every minute). `late` in the record, never a separate
   store — one record per post, one place to look.
4. **Non-thread messages: shape-logged, acknowledged once.** In `poll()`'s reply collection,
   an allowed user's message with text but no `message_reference`, posted after the newest
   open post in that channel, is counted (never stored, never logged by content). Each open
   record of that channel gets one `loose_said` flag; the notice replies to the newest open
   post. A message with no open post to attach to is logged by shape only.
5. **Provenance is optional fields, not a new contract.** `write_answer` gains `forras` /
   `hogyan` beside `valasz`. The hook side (`question_relay.answer_output`) appends a short
   suffix (e.g. ` [via discord]`) to the delivered answer when `forras` is present — the
   tool result is the only carrier known to reach the session's transcript. Files without
   the fields are delivered verbatim, so an external bridge's answer files keep working.
6. **Logs stay shape-only.** The late-delivery and loose-message log lines carry ids,
   lengths and outcomes — never the answer text (the capability's existing logs rule).

## Risks / Trade-offs

- A late answer typed into a terminal the owner is typing in queues behind their input;
  accepted — that is already how backfill delivers, and the alternative (dropping) is the
  measured defect.
- The 8-char session prefix could in principle match two live sessions; the delivery picks
  the first and the record names the terminal, so a mis-delivery is visible and traceable.
- The provenance suffix changes the answer text the model sees; kept short and bracketed so
  it reads as an annotation, not part of the answer.

## Migration Plan

None. The new answer-file fields are read only when present; post records gain keys
(`late`, `loose_said`) that old code never reads.

## Open Questions

None blocking. The B-269 live check (a question answered in free text past 55 min arrives
in the session) is task 4.2 and needs a live question — the unit replay tests hold the
mechanism until then.
