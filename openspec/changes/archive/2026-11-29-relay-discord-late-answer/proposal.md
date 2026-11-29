## Why

Three measured defects in the Discord bridge, one cluster — the owner's answer is
either lost or arrives unattributed:

- **B-269** (measured 2026-11-28, relay id `relay-1332600b-02ff99ef#Q1`): the owner
  typed a long answer to a relayed question; the relay released the question at
  3300 s, the poller later closed the post as "no longer waits", and the answer
  never reached the session — no log line ever recorded that a reply existed. The
  reply was either posted after the release or sat outside the post's reply thread;
  both shapes are dropped silently today.
- **B-242**: the question is posted from a PreToolUse hook before the hook chain's
  verdict is known, so a call another hook rejects leaves the post live; an answer
  given there is closed away with "an answer written here would reach nobody".
- **B-243**: an answer that does arrive (the waiting path) reaches the session
  carrying no provenance — the same shape a terminal answer produces — so the
  session's transcript cannot attribute the decision to the owner acting on Discord.

The fail direction of the first two is the most expensive one: the owner does the
work of answering and the system concludes "nothing typed".

## What Changes

- **A late answer is delivered, not dropped.** When a post no longer waits but the
  allowed users' replies and reactions decide an answer, the bridge records that
  answer in the post record as late and hands it to the session as a typed
  fleet-terminal line carrying its provenance (the same carrier `relay-backfill`
  uses for pulled-in questions). Delivery is retried on later polls while the
  session is not reachable; the record says which terminal took it. The Discord
  side is told the answer was handed to the session — the "would reach nobody"
  lock message is only for a post with no decided answer.
- **An ignored answer shape is never silent.** A channel message from an allowed
  user that is not a reply to any post is logged by shape (author, channel,
  length — never its text) and acknowledged once on the newest open post of that
  channel as not taken, with the instruction to reply to the post itself.
- **Provenance on delivered answers.** The answer file may carry `forras` and
  `hogyan` beside `valasz`; when it does, the answering tool result marks the
  answer as arrived from the relay channel, so a Discord answer is distinguishable
  in the session from a terminal answer. Answers without the fields behave exactly
  as before (an external bridge's files stay valid).
- **Out of scope:** not posting for a call the hook chain rejects. A blocking
  PreToolUse hook cannot learn the chain's verdict; with the delivery fix the harm
  (a wasted answer) is removed, and the posting-order question stays with the
  relay's own design.

## Capabilities

### New Capabilities
- (none)

### Modified Capabilities
- `relay-discord-bridge`: closing a no-longer-waiting post first looks for a decided
  answer and delivers it late; a non-thread message from an allowed user is logged
  and acknowledged as not taken.
- `agent-question-relay`: the answer file gains optional provenance fields, and the
  answering result marks an answer that arrived through the relay channel.
