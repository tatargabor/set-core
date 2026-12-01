## Why

The auto-answer decider receives a flat list of sources — taught rules, standing decisions, the
newest handoff, the project's rules and memory, knowledge-base hits — and nothing tells it what
overrides what, or that a newer statement supersedes an older one. Measured on 2026-12-01 over the
decision log (1341 decisions since 2026-11-23): of 184 answers written automatically, **57 (31 %)
rest only on the global standing delegation** — "move forward with the agent's recommended
option" — with no project evidence for the choice itself, and 4 more rest on no checked reference.
The knowledge-base search returned hits for 1312 decisions, yet project files are cited in only a
handful of written answers. The owner, the same night: *„kellene egy precedencia-rendszer … hogy
miben keressük a döntéseket, mert nyilván időrendiségben is fontos, hogy mi írja felül"*, and chose
**authority first, then time**, and that **a delegation-only answer is proposed, never written**.

## What Changes

- A fixed **precedence of six levels**, derived mechanically from what a reference cites:
  1 the operator's words in this session · 2 taught rules · 3 the operator's decisions recorded in
  files · 4 the thread's newest handoff · 5 project information (specs, bug register, rules, memory,
  other files, knowledge-base hits) · 6 the global standing delegation.
- Every checked reference is **dated** at check time — the operator turn's timestamp, `git blame`
  of the quoted lines, or the file's mtime — and keeps its level and date in the record.
- The decider's prompt states the precedence: cite the highest level that settles the question;
  within a level the newer statement wins; when a newer source on a LOWER level contradicts a higher
  one, abstain and name the conflict.
- **BREAKING (behaviour):** an answer whose checked references are all level 6 is excluded from
  automatic writing ("rests only on the standing delegation") and stays a proposal; the one
  exception is a question that only asks whether there is anything else to do.
- The relay board shows each citation's level and date, ordered by level, and the popup explains
  the level.

## Capabilities

### New Capabilities
- `decider-source-precedence`: the levels, the dating, the prompt rule, the delegation-only write
  exclusion, and their display.

### Modified Capabilities
<!-- fleet-auto-answer's tier derivation is unchanged; the new exclusion is specified here -->

## Impact

- Core: `lib/set_orch/fleet/auto_answer.py` (levels, dating, delegation marking, prompt, exclusion),
  `auto_answer_worker.py` (apply the exclusion), `api/fleet_relay_teach.py` (level/date fields).
- Web: `fleetRelayTeach.ts`, `fleetRelayBoard.ts`, `FleetRelayBoard.tsx`, `FleetCitation.tsx`.
- Fewer automatic writes: on the measured log, up to 57 of 184 writes become proposals.
