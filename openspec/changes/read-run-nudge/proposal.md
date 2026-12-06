## Why

Every API call re-reads a session's whole context. Measured 2026-12-06 (token-usage research
note): 91 % of tool-using calls carry exactly one tool call, and half of all main-session calls
sit in runs of three or more consecutive read-only calls at a median context of about 194k
tokens, which is 48 % of main-session cost. A start-up rule that says "delegate such runs" was
followed once in 24 hours; an instruction at session start does not move a session that is
200k deep, but a reminder at the moment it happens might. The owner approved building it
(2026-12-06).

## What Changes

- A hook `set-hook-read-run` on `PostToolUse` (all tools). Per session and per `agent_id` it
  keeps the length of the current run of single read-only steps, and when the run reaches 3 at
  a context of at least 150k tokens it adds one short notice as additional context: batch
  independent lookups, hand a longer investigation to a subagent, use `set-glm-read` for bulk
  reading. It never tells the agent to stop or to ask the user.
- "Came alone" is approximated: events of one session less than 1.5 s apart count as one step.
- The context size is looked up only when the run reaches the threshold: the statusline
  snapshot when fresh, else the tail of the transcript. Unknown means no notice.
- A ledger line per reminder, and one per closed 12-call follow-up window, so compliance can
  be measured later. No session id and no command text.
- Local-config `read_run` = `off` (or env `SETCORE_READ_RUN=off`) disables it; thresholds are
  `read_run.min_run`, `read_run.min_context_tokens`, `read_run.cooldown_calls`,
  `read_run.batch_seconds`.
- `set-deploy-hooks` deploys a guarded command and counts it in its "already canonical" check;
  `install.sh` links the command.

## Capabilities

### New Capabilities
- `read-run-nudge`: a deep session running single read-only lookups is reminded once, at that moment.

## Impact

- `lib/set_orch/read_run.py`, `bin/set-hook-read-run` (new); `.claude/settings.json`,
  `bin/set-deploy-hooks`, `install.sh`, `.claude/rules/capability-guide.md`.
- Tests: `tests/unit/test_read_run.py`, the deploy-hooks tests.
