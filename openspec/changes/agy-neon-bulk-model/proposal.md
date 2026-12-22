## Why

The owner decided on 2026-12-22 that Gemini Neon on Antigravity replaces GLM as the default cheap
model („GLM helyett legyen alap beállítás az agy/neon"). Four places called GLM by themselves: the
bulk reader, the commit reviewer, the watchdog triage and the thread finder. The model-routing rule
also sent bounded coding work to it.

## What Changes

- One shared call, `lib/set_orch/bulk_call.py`, with two settings: `bulk_model.provider` (`agy` by
  default, `glm` still supported) and `bulk_model.model` (`gemini-4-neon-high`).
- The four callers use it. Command, setting and state-folder names keep "glm" so nothing breaks.
- Read-only is enforced by agy's deny list. The reader therefore has no shell and no git, and the
  commit reviewer sends the diff inside the question.
- A prompt agy would cut (above 180 000 bytes) is refused.
- The model-routing rule and the capability docs name Neon. The Sonnet review of every change
  written by the cheap model stays, and so does "no verdict from it".

## Capabilities

### New Capabilities
- `bulk-model`: which model the background readers call, and what that call may do

### Modified Capabilities
- `glm-read`: provider, tool restriction, exit on exhausted quota, rule text
- `glm-commit-review`: a commit too large to send whole gets its own marker

## Impact

`lib/set_orch/{bulk_call,glm_read,glm_review}.py`, `fleet_watchdog/triage.py`, `threads/finder.py`,
the model-routing rule (deployed to projects at their next `set-project init`). The default model of
sessions and desks does not change: it is Anthropic Sonnet, not GLM.
