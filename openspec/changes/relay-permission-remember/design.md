## Context

`bin/set-hook-permission-relay` runs on `PermissionRequest`. `question_relay.permission()` hands
the prompt to the relay, writes a waiting record, waits for `answers/<id>__Q1.json`
(`{"valasz": "Allow" | "Deny" | text, "by"?}`) and prints the decision through
`permission_output()`: only the literal `Allow` allows, and the decision carries nothing else.
The panel's Allow / Deny buttons post to `POST /api/fleet/question-relay/{id}/answer`, which
lets exactly those two words through for a permission prompt.

Read from the Claude Code documentation on 2026-12-06 (hooks, permissions and settings pages):
the payload carries an optional `permission_suggestions` array of permission updates
(`{"type": "addRules", "rules": [{"toolName", "ruleContent"}], "behavior": "allow",
"destination": "localSettings"}`); an Allow decision may carry `updatedPermissions` of the same
shape, and "a hook can echo one of the `permission_suggestions` it received"; `localSettings`
is `.claude/settings.local.json` at the git root, resolved through worktrees to the main
checkout; running sessions reload `permissions` from settings files without a restart.

Not documented, so not assumed: whether a hand-written glob rule matches a multi-line or
heredoc command (newlines are command separators, and every subcommand must be allowed), and
how fast the reload is. That is why the input's default is Claude Code's own suggestion and why
the last requirement is a measurement.

## Goals / Non-Goals

**Goals:**
- One click on the panel that allows the call and makes the same kind of call stop asking.
- The rule is stored by Claude Code, where the terminal's own "don't ask again" stores it.
- A rule can only come from a person at the dashboard.

**Non-Goals:**
- The decider or the verdict pass answering more permission prompts than today.
- Rules from the chat bridge: anyone allowed in the channel could otherwise widen an agent's
  permissions with a reply.
- Managing stored rules.

## Decisions

**Claude Code stores the rule; set-core writes no settings file.** The hook returns
`updatedPermissions`. Alternative: merge the rule into `.claude/settings.local.json` ourselves,
as `wire_project` does for hooks. Rejected as the first choice: the runtime already resolves the
right file (worktree → main checkout, the ownership and home-directory exceptions), applies the
rule to the running session at once, and writes the format it reads. Writing the file ourselves
is the fallback if the measurement shows a hook-sent rule is not stored.

**The destination is fixed to `localSettings`.** It is what the terminal's dialog uses for a
Bash rule, it is not committed, and it covers "that agent, next time": every later session of
the project on this machine. `session` would ask again after a clear; `projectSettings` would
put the operator's click into a tracked file; `userSettings` would widen every project.

**The rule travels in the answer file.** `answers/<id>__Q1.json` gains an optional `remember`:
`{"rules": [{"toolName", "ruleContent"}]}`. The hook reads it from the answer it acts on. An
answer that names a writer (`by`) never yields a rule, so the automatic paths cannot send one
even if they wrote the field. The chat bridge writes `valasz` only.

**The suggestion is kept in a sidecar of the waiting record.** The waiting record is free of
command text on purpose; the rule is command text. A file beside it, removed by the same
`clear_own`, keeps that property and the cleanup in one place.

**Two checks, route and hook.** The route refuses a bad rule with 422 before anything is
written, so the operator sees why. The hook checks again because the answer store is a
directory other writers share; when its check fails the Allow stands and the rule is dropped —
the direction in which the agent merely asks again.

**An edited rule must name the prompt's tool and may not be all of Bash.** A kept rule is
accepted character for character because it is what the terminal would have stored. Anything
typed is held to the tool that asked, and `Bash`, `Bash()` and `Bash(*)` are refused: one click
on a relay row must not turn into "every shell command".

**The input is plain text, one rule per line, `Tool(specifier)`.** It is the notation of
`permissions.allow`, so what the operator reads is what lands in the settings file. A specifier
with a line break cannot be edited in that form and is sent as it came.

## Risks / Trade-offs

- [A hook-sent rule is not stored, or not honoured at once] → the measurement task decides;
  fallback is our own merge into the local settings file, as a follow-up with its own check.
- [The operator edits a rule into something broader than intended (`Bash(rm *)`)] → the input
  shows exactly what is stored; the tool must match; whole-Bash is refused. A broad but
  well-formed rule is the operator's decision, as it is in the terminal.
- [A typed rule does not match the next call (heredocs, compound commands)] → the agent asks
  again; nothing is allowed that the rule does not cover. The default is Claude Code's own
  suggestion to keep this rare.
- [The suggestion is absent for the prompt] → the input is empty and the control disabled until
  the operator types a rule.
- [The local settings file is tracked by git in some project] → Claude Code holds allow rules
  from a tracked local file until the folder is trusted; the rule is then inert, not harmful.

## Open Questions

- Whether the decider's proposed Allow should itself be written for some permission prompts is
  a separate policy question for the owner; this change does not touch it.
