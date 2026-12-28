# Proposal: local-auto-mode

## Why

The machine has two switches with one meaning each: `auto_answer.enabled` (answer routine
questions on the owner's behalf) and `question_relay.enabled` (send blocking questions to a chat
channel). In the code the second one also gates the first. Every hook returns before it reads
anything when the relay is off, so turning the chat channel off at the desk also turns off the
automatic answers, the wait detector and the permission verdict pass, while the header still says
that automatic answers are on.

Measured 2026-12-28 on the owner's machine: `auto_answer.enabled` true, `permission_verdict.enabled`
true, `question_relay.enabled` false. The last automatic decision was on 2026-12-25, the moment the
relay was switched off; seven questions have been left to terminals since. The owner reported the
case that started this: a session ended its turn in prose, offering routine decisions with
recommended defaults, and interrupted them.

`agy` sessions have a second gap. Most routes run on `agy`, and its session hook takes part in
none of this: a question asked with `ask_question` is never seen by the decider, and a turn that
ends waiting in prose is never detected.

## What Changes

- One derived mode, `relay`, `local` or `off`, replaces the separate reads of
  `question_relay.enabled` in the question, permission, wait-detect and ask-reason carriers. No new
  configuration key.
- In `local` mode a blocking question goes to the built-in decider and to nobody else. An answer it
  may give is written after a short veto window. Anything else goes back to the terminal at once.
- In `local` mode a permission prompt gets the verdict pass while its dialog stays live in the
  terminal and its buttons work on the dashboard.
- The wait detector runs in `local` mode, with an instruction that does not claim the owner is away.
- "What next?" continuations, notifications and the pull-in stay relay-only.
- `agy`: `ask_question` goes through the same relay code from a `PreToolUse` hook, and the `Stop`
  hook runs the wait detector.
- The fleet header says what is in effect: Auto Mode works alone, or together with the remote relay.
  An expired `auto_answer.away_until` is shown as expired.

## Capabilities

### New Capabilities
- `local-auto-mode`: the mode, what each carrier does in it, and what stays relay-only.
- `agy-question-relay`: questions and prose waits of an `agy` session reach the relay code.

### Modified Capabilities
- `agent-question-relay`: "off changes nothing" now means both switches off.
- `agent-wait-detection`: the detector also acts in local mode.

## Impact

- Layer 1: `lib/set_orch/fleet/question_relay.py`, `wait_detect.py`, `auto_answer.py`,
  `auto_answer_worker.py`; `bin/set-hook-question-relay`, `set-hook-permission-relay`,
  `set-hook-wait-detect`, `set-hook-notify-relay` (ask reason only), `set-hook-agy-session`;
  `install.sh` (the `agy` hooks file); `lib/set_orch/api/fleet.py`.
- Web: `fleetAutoAnswer.ts`, `FleetAutoAnswer.tsx`, `fleetRelay.ts`.
- Expected effect, stated so nobody is surprised: in the 30 days to 2026-12-28 the decider answered
  74 of 1318 questions. This change makes Auto Mode run; it does not raise that share.
