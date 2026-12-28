# Proposal: auto-answer-corpus-narrowing

## Why

The decider can pick an option or stay silent. In the 30 days to 2026-12-28 it stayed silent on 901 of 1328
relayed questions, although the project's knowledge base returned candidates for 874 of them. A question whose
points are partly settled, or whose options contradict a recorded decision, therefore reaches the owner whole.

A verified answer is also thrown away when another question of the same call needs the owner (82 answers, 61 calls).

## What Changes

- **Push back once.** When checked sources settle or contradict part of a question the decider may not answer, it
  shows the asking agent those sources and tells it to ask only what remains. It chooses nothing for the owner. After
  one push-back the session's next question goes to the owner, until the owner has spoken there again.
- **Calls with several questions.** The verified answer of one question is shown to the agent the same way, so that
  the owner gets only the open one.
- **The prompt no longer contradicts the configuration.** An act in `auto_answer.allow_families` is no longer in the
  list of outward acts, and a local draft, a preview or a read-only check is not outward.
- **"Anything else?"** still lets the standing delegation answer alone, but only with a choice that ends the thread.
- **Not built:** a go-ahead on the delegation alone, which the owner allowed. Measured, it would answer nothing (design.md).
- **The re-ask instruction** tells an agent to look in the knowledge base and the earlier decisions first, and to
  split a bundled question.

## Capabilities

### New Capabilities
(none)

### Modified Capabilities
- `fleet-auto-answer`: two ADDED requirements; four that say where an undecided question goes name the push-back.
- `local-auto-mode`: the same for a question at the desk.
- `decider-source-precedence`: the one exception of the delegation-only rule is held to its purpose.
- `agent-wait-detection`: what the re-ask instruction says.

## Impact

- Layer 1: `lib/set_orch/fleet/auto_answer.py`, `auto_answer_worker.py`, `wait_detect.py`,
  `relay_backfill.py`. Web: the decision log's label for the new outcome.
- Every deterministic outward guard, the never lists and `[no-auto]` stay as they are.
