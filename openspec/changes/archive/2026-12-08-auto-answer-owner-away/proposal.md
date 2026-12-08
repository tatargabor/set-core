## Why

The owner leaves agents running overnight. A question only the owner can decide — the decider
abstains, or its answer rests only on the standing delegation, or it touches an outward step —
is forwarded to the owner's channel, and the agent waits there until morning. One such question
stops a whole night's work on that agent, although most agents have other work toward the same
goal that does not depend on the answer. The owner's request, 2026-12-05: *„éjszaka futnia kell
az agenteknek … ha nem tudnak kérdésre valaszolni amit csak en tudok automatic replay sem tudja és
blokkkol akkor keresenke mas feladatot amivel tudnak haladni az adott cél és goal fele"*.

## What Changes

- A time-boxed away switch, `auto_answer.away_until` (ISO 8601). While it is ahead, a relayed
  call the decider may not answer is DEFERRED after `auto_answer.away_after_s` (default 300 s)
  instead of blocking: the agent is told the owner is away, that nobody chose for them, to park
  the question with its recommendation where the owner will see it, and to continue with other
  work toward the same goal that does not need the answer — or stop when none is left.
- A finished turn (continuation) that is deferred is woken with a re-check-your-goal instruction.
- The forwarded post says when the deferral will happen, so the owner can still answer first.
- Unchanged: no option is ever chosen for the owner; permission prompts and calls the project's
  never rule keeps are never deferred; an answerable call is answered as before; a finished turn
  with nothing worth doing is still closed quietly; the switch ends by itself at its time.

## Capabilities

### New Capabilities

(none)

### Modified Capabilities

- `fleet-auto-answer`: ADDED requirement on deferring an unanswerable call while the owner is away.

## Impact

- `lib/set_orch/fleet/auto_answer.py`: the two keys, `away_until`, `away_after_s`, the deferral texts.
- `lib/set_orch/fleet/auto_answer_worker.py`: the deferral in the watch loop, the post line, the
  `deferred` outcome.
- `tests/unit/test_auto_answer_worker.py`: ten cases.
