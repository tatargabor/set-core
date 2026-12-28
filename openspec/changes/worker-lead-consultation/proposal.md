# Proposal: worker-lead-consultation

## Why

Most questions the decider reads stay undecided: 896 of 1318 in the 30 days to 2026-12-28. For a worker
that is often because nobody told it: the person gave the decision to the agent that steers the project,
and that agent wrote a shorter order. The worker's own conversation does not hold the answer, and its
lead's does. Today the question then goes to the person, who answered it already.

## What Changes

- When the decider finds no answer in the asking agent's conversation, and a live agent started that
  one, it reads the same question once more from the starter's conversation.
- It counts only when it quotes what the person typed there. Same exclusions, same veto window; the
  answer names the lead it came from. Without an answer there, the question goes on to the person as before.

## Capabilities

### New Capabilities
(none)

### Modified Capabilities
- `fleet-auto-answer`: an ADDED requirement.

## Impact

- Layer 1: `lib/set_orch/fleet/auto_answer_worker.py`; `work_view.py` serves an agent's directory.
- Cost: one more bounded, read-only call per undecided worker question.
