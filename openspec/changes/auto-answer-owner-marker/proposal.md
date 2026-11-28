## Why

The owner answers relayed questions on the phone, through a Discord channel, and asked
(2026-11-28): *„a fleet küldhetné discordon a döntést igénylőket is külön jól láthatóan ha nem
vagyok itt a gép előtt tudjam mit kell tényleg nekem eldöntenem mert az auto resolver nem
fogja"* — the posts must show clearly which questions really need the owner, because the
auto-answer will not decide them.

Measured in `auto_answer_worker.work` (HEAD before this change):
- A question with **no decision** (341 of 786 decisions in the week to 2026-11-28, per the
  token-usage page) was forwarded with **no mark at all**. On the channel it looked exactly
  like any other question.
- A question with a recommendation that will not be written said so only at the **end** of
  the text (`🤖 Recommendation (not written automatically — …)`). A phone notification shows
  the start of a post.
- The poster (`auto_answer.forward_command`, the owner's own channel script) received no field
  it could route on.

## What Changes

- Every forwarded question gets a first line that says who decides it: `🤖 AUTO — «choice» will
  be answered at HH:MM unless you answer first`, or `🔴 YOU DECIDE — the auto-answer will not
  answer this (reason)`.
- Every envelope entry gets `auto_answer: {status: "auto"|"owner", write_at, reason}`, so a
  poster can send the owner's questions to a separate channel or with a mention.
- The existing trailing proposal or recommendation text is kept.
- With the switch off, globally or for one agent, nothing changes: the envelope is forwarded
  byte for byte.

## Capabilities

### New Capabilities
(none)

### Modified Capabilities
- `fleet-auto-answer`: an ADDED requirement for the mark and the field. Two scenarios that
  said "forwarded unchanged" for a failed decision now say "with the owner mark and no
  proposal".

## Impact

- `lib/set_orch/fleet/auto_answer_worker.py` (Layer 1): `headline()`, `STATUS_*`, the
  forward loop.
- `tests/unit/test_auto_answer_worker.py`: three tests asserted the old unchanged text and are
  updated; new tests hold the mark, the field and the unchanged switch-off path.
- Consumers of the envelope: the owner's channel script reads `question` as before, so it gains
  the first line with no change. Routing on the field is that project's choice, and it is
  asked over the bus.
