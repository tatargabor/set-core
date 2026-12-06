## Why

Two framework hooks, `set-hook-rule-refresh` and `set-hook-read-run`, each start their own Python
process on every PostToolUse event. Interpreter start dominates their cost (measured in
`design.md`), so a tool call pays it twice. The owner decided on 2026-12-06 to merge them.
Task 3.3 of `read-run-nudge` asked exactly this question.

## What Changes

- New program `set-hook-post-tool` and module `lib/set_orch/post_tool.py`: one process per
  PostToolUse event runs both handlers in sequence, each isolated, and prints one hook output.
- Each hook keeps its own kill switch and semantics; the program checks both before importing
  either module, and imports only the module whose hook is enabled.
- `.claude/settings.json`, `set-deploy-hooks` and `install.sh`: PostToolUse carries one command.
  The deploy migrates a tree that still has the framework's own two commands.
- `set-hook-rule-refresh` (SessionStart, UserPromptSubmit) and `set-hook-read-run` stay as
  standalone commands; a tree with the old two-command wiring keeps working.

## Capabilities

### New Capabilities
- `post-tool-hook-entry`: the one PostToolUse program, its isolation and switch rules, its deploy and migration.

### Modified Capabilities
- `rule-refresh`: the requirement "The hook reaches consumer projects" no longer wires the hook on PostToolUse itself; the PostToolUse leg is the combined command.

## Impact

`bin/set-hook-post-tool`, `lib/set_orch/post_tool.py`, `bin/set-deploy-hooks`, `install.sh`,
`.claude/settings.json`, `.claude/rules/capability-guide.md`, tests. No change to the two
handler modules' behaviour. All of it is in the abstract layer: nothing project-specific.
