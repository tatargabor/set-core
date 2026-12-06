## Why

Claude Code loads `CLAUDE.md`, the always-loaded rules and the user-level `CLAUDE.md` when a
session starts. A session that started before an edit keeps the old text, so a rule changed
while agents run reaches none of them until each is restarted. The owner asked for a rule
change to reach running agents without a restart, delivered into the session's own context and
not over the agent bus (2026-12-06).

## What Changes

- A hook `set-hook-rule-refresh`, wired for `SessionStart`, `PostToolUse` and `UserPromptSubmit`.
  At session start it records a baseline of every always-loaded instruction file; afterwards it
  compares and, when a file changed, was added or was removed, delivers the change as additional
  context once and updates the baseline.
- The baseline is a per-session (and per-subagent) file under the user's state directory, never
  in the project tree.
- Local-config key `rule_refresh` set to `off` disables the hook for a machine or a project.
- `set-deploy-hooks` deploys the hook to consumer projects and counts it in its "already
  canonical" check; `install.sh` links the command.

## Capabilities

### New Capabilities
- `rule-refresh`: a changed always-loaded instruction file reaches a running session once, as context.

## Impact

- `lib/set_orch/rule_refresh.py`, `bin/set-hook-rule-refresh` (new); `.claude/settings.json`,
  `bin/set-deploy-hooks`, `install.sh`, `.claude/rules/capability-guide.md`.
- Tests: `tests/unit/test_rule_refresh.py`, the deploy-hooks tests.
