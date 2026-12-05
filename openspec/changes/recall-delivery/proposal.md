## Why

Agents on this machine hand steps back to the owner that the machine already automates: a
test-account sign-in, a password, a code from a test mailbox, a run on a paid model API (B-313).
Measured over 21 days of transcripts (1 212 interactive sessions), the knowledge existed, but
in the wrong place. It sat in the per-repository native memory of the few projects that built
or used the tool, and no other project reads that memory. Where a per-family "for X use our
product Y" rule was loaded at session start, the corrections stopped. Where it was not, nothing
carried the knowledge. Meanwhile the owner answered 578 relayed questions by hand after the
auto-answer decider abstained, and none of those answers became a rule unless he pressed
*teach*.

An upstream project with the same problem reached the same conclusion from its own data: a
stored "use X before Y" cannot be enforced by search, because the model has no reason to look
at the moment it matters. Its auto-written memory was written 461 times and read 66 times. What
works is a small, human-owned set of standing lines that every session loads, plus a cue at the
moment of the mistake. The bigger lever is a write path that turns a correction into a reviewed
line.

## What Changes

- **Machine capability map.** A new machine-local file, `capabilities.yaml`, sits next to the
  role file. Each entry is *need → our tool → how* plus match keywords. `set-project roles`
  renders it into every project's generated `.claude/rules/project-role.md` under one section,
  so every session in every registered project loads it at start, with no hook and no search.
- **Recall candidates.** A `UserPromptSubmit` hook recognises an owner turn that corrects the
  agent toward existing automation ("why do you need me for this", "the login tool does that").
  It tells the agent at once to check the map and the knowledge base. It also queues a
  candidate, stored machine-locally with the preceding agent turn. A collector adds relayed
  questions the decider abstained on and the owner answered by hand. Candidates are ranked by
  recurrence.
- **`set-recall`, a new CLI.** It lists the candidates, *accepts* one into the capability map
  or into the project's taught-answers rule (the existing teach write path), and dismisses one.
  It also runs the audit below. A doctor line counts the candidates waiting.
- **Handback guard.** A `Stop` hook. When the agent's final text hands the owner a step that a
  capability entry covers (a password, a sign-in, a code), it blocks the stop once with the
  matching entry. The agent then uses the tool or says why it cannot. It fires at most once per
  entry per session, and a machine switch turns it off.
- **`set-kb` indexes the project's native memory.** The memory directory becomes an implicit
  source in its own `memory` channel, on by default, so `set-kb search` finds what a past
  session saved.
- **`set-recall audit`.** It turns the B-313 transcript measurement into a command. It counts
  owner corrections, handbacks that match an entry, and knowledge-base and memory reads per
  session. It is the before/after instrument for this change.

## Capabilities

### New Capabilities
- `recall-candidates`: capture of owner corrections and hand-answered relayed questions into a
  machine-local candidate queue, recurrence ranking, and review into a capability entry or a
  taught rule.
- `handback-guard`: the `Stop`-hook cue that blocks a handback covered by a capability entry.
- `recall-audit`: the transcript measurement that tells whether recall improved.

### Modified Capabilities
- `project-role-rule`: the generated rule also carries the machine capability map. Added as
  new requirements; the base spec is still in the unarchived `fleet-era-consolidation` change.
- `kb-search-engine`: the project's native memory directory is an implicit source. Added as new
  requirements; the base spec is still in the unarchived `kb-search` change.

## Impact

- `lib/set_orch/project_roles.py`: loads and renders `capabilities.yaml`; validation in
  `--check`.
- New `lib/set_orch/recall/`: `capabilities.py` (load, match, append), `candidates.py` (queue,
  collect, rank, accept), `audit.py` (the transcript miner), `hooks.py` (the two hook bodies).
- New `bin/set-recall`, `bin/set-hook-recall-correction` and `bin/set-hook-handback`.
- `bin/set-deploy-hooks`: the two new hooks in the base set (additive merge, as today).
- `lib/set_kb/config.py`, `lib/set_kb/lifecycle.py`: the `memory` source and its channel.
- `lib/set_orch/fleet/relay_teach.py`: reused unchanged for the taught-rule accept path.
- `templates/capabilities.example.yaml`: an empty example. The real file is never committed.
- Doctor: one informational line for waiting candidates.
- Out of scope here: a web panel for candidates (the CLI and the doctor line come first), and
  any change to the auto-answer decider itself.
