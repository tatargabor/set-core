## Why

A project's new commits are reviewed only when somebody remembers to ask. Reading every diff is bulk
reading, which the model-routing rule already assigns to GLM, while Sonnet or Opus keep the judgement.
Two flagship consumer projects asked for a continuous reviewer: every new commit on main is read on GLM,
findings accumulate in a per-project list, and a stronger model triages that list.

## What Changes

- New tool `set-glm-review`: for each opted-in project, walk commits on main after a stored cursor, read each
  diff through the existing `glm_read` engine, append findings to `.set/glm-review/findings.jsonl`.
- A finding is kept only when it quotes a line that is actually in the diff. Otherwise it is dropped.
- A commit GLM read without a finding gets a `read` marker, never a pass or approval.
- A triage step turns the findings list into board items on an Anthropic model through `set-verdict`.
- Opt-in per project through `set-config glm_review.projects`; runs from the night timer or a poll.
- Credit exhaustion stops the run and the cursor stays at the last fully read commit.

## Capabilities

### New Capabilities
- `glm-commit-review`: cursor-driven GLM reading of new commits, the findings list, the no-verdict rule, triage hand-off.

### Modified Capabilities

## Impact

- New `lib/set_orch/glm_review.py`, `bin/set-glm-review`, tests, a `set-config` key, docs row in the capability guide.
- Reuses `glm_read.read` and `set-verdict`; no change to either.
- Writes only inside the reviewed project's `.set/glm-review/`, which the project must gitignore.
