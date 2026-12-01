## Why

`decider-source-precedence` made the decider rank its sources and stopped an answer that rests only
on the standing delegation from being written on its own. That governs the answers from now on. The
answers already written stay unexamined: nothing lists them, nothing says which of them rested on
thin evidence, and a bad one can only be corrected by noticing it by chance.

The measurement behind that change (the desk's decision log, 1341 decisions since 2026-11-23) found
that of 184 written answers, 57 rested only on the standing delegation and 4 more on no checked
reference. Those 61 were written before the precedence rule existed. On this machine the log holds
224 records, 18 of them written (measured 2026-12-01): the volume differs per machine, the question
does not.

Proposed by the set-core desk in its 2026-12-01 summary of the relay work, as the one open item; the
archived `decider-source-precedence` change lists it as out of scope, "a separate change".

## What Changes

- An **audit view** of the decider's written answers, **weakest basis first**: an answer with no
  checked reference, then one resting only on the standing delegation (level 6), then by the
  highest level among its checked references, as `decider-source-precedence` defines the levels.
- Each row shows the question, the written answer, the reason and the citations, with the
  citation popup `relay-decider-citations` already provides.
- The operator **marks a row good or bad**. The mark is recorded beside the decision, never by
  editing the decision record.
- A row marked bad offers **teach**: the `relay-teach` flow, pre-filled with the question, so the
  correct answer becomes a taught rule (level 2) and outranks the evidence that produced the bad one.

## Capabilities

### New Capabilities
- `relay-decider-audit`: the audit view, its ordering, the good/bad mark and where it is stored,
  and the hand-off from a bad mark to teaching.

### Modified Capabilities
- none expected; it reads the decision log and reuses `relay-teach` and the citation popup.

## Impact

- Reads `decisions.jsonl` (`decision_log_path()` in `lib/set_orch/fleet/auto_answer.py`).
- `lib/set_orch/api/fleet.py`: a listing route and a mark route.
- `web/src/components/FleetRelayBoard.tsx` or a sibling view; teaching through
  `lib/set_orch/fleet/relay_teach.py`.

## Open before design

- Where the good/bad mark lives: beside the decision log on the machine, or in the project's
  repository like taught rules. A mark is the operator's judgment of an answer; a taught rule is
  the shared, committed form of it, so the machine-local store is the likely answer.
- Whether a decision written before the precedence rule can be given a level after the fact, from
  its stored references, or is shown as "unranked".
