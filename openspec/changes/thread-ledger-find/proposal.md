## Why

`thread-ledger-collect` lists what the structured sources already say. What a person asked for
inside a session and nobody wrote down is not in any of them. The research
(`docs/research/unfinished-threads-2026-12-06.md`) measured that a person-driven session reduces
to 0.67 % of its size when only the person's words and the agent's closing text are kept, and
that GLM-5.3 on three such digests named 25 open items, 19 of them with a quote that is word for
word in the digest. Of 10 checked by hand a week later, 5 had been finished since — every one
visible to a script (a register state line, a ticked task, a commit).

The owner asked for exactly this split: analyse the sessions afterwards, cheaply, with scripts
and a cheap model, and *„jó lenne a GLM-et úgy rendesen terhelni"*. He decided on 2026-12-06
that trees where GLM may not read are read by Sonnet at night.

This is the second of four changes. It finds candidates and checks their traces. It judges
nothing and pushes nothing.

## What Changes

- A **digest** step reduces a settled, person-driven session to the person's prompts (typed,
  queued and dictated), the closing text of each agent turn, the files edited, the commits made
  and how the session ended.
- A **finder** run, `set-threads find`, reads the digests of sessions changed since the last
  run, per project, one call at a time: GLM-5.3 where the project allows GLM, Sonnet on
  Anthropic where `glm_read.deny` covers the tree, nothing where `threads.find.skip` does.
- Every candidate needs a **quote that is an exact substring of the digest**, a state from a
  fixed set and a title. A candidate without them is dropped and counted.
- A session the model could not read (no credit, error, timeout) **stays unread**; the cursor
  does not move past it.
- A **trace check** by script on every scan: a ticked task, an archived change, a register
  entry marked fixed, a commit naming the change or the bug id closes the candidate `by-trace`.
  A trace that cannot be read closes nothing.
- Candidates are kept **apart** from the collected threads: listed with `--candidates` and in
  their own group on the fleet panel, not in the header count, not pushed anywhere.
- A nightly user timer with a per-night budget.

## Capabilities

### New Capabilities
- `thread-finder`: the session digest, which sessions are read and by which model, the quote
  rule, unread sessions, the night run, and how candidates are shown.
- `thread-trace-check`: reading a candidate's trace by script, which traces close a thread, and
  what an unreadable trace does.

### Modified Capabilities

None. `thread-ledger` is introduced by `thread-ledger-collect`; this change adds capabilities
beside it and uses its record and ledger unchanged, with one new origin (`found`) and one new
state (`candidate`) carried in fields that record already has.

## Impact

- New: `lib/set_orch/threads/digest.py`, `finder.py`, `trace.py`, the finder prompt as a
  framework-owned text file, `set-threads find` and `set-threads list --candidates`, a group on
  the fleet threads panel, unit tests.
- Uses: `glm_read`'s runner and deny rule, the Anthropic-only headless runner `set-verdict`
  uses, the ledger from `thread-ledger-collect`.
- Model use: GLM-5.3 and Sonnet at night, bounded by `threads.find.max_calls`.
- New local settings: `threads.find.skip`, `threads.find.hour`, `threads.find.max_calls`,
  `threads.find.batch_tokens`, `threads.bug_register`.
- Depends on `thread-ledger-collect` being implemented first.
