# rule-refresh Specification

## Purpose
A changed always-loaded instruction file reaches the sessions that are already running: a hook keeps a baseline of what each session loaded at its start and delivers a later change once, as context, without a restart and without ever failing a tool call.

## Requirements

### Requirement: A baseline of the always-loaded instruction files is recorded at session start
On `SessionStart` the hook SHALL record, in a file under the user's state directory and outside
the project tree, the path, size, modification time, content hash and text of every
always-loaded instruction file: the project's `CLAUDE.md`, `CLAUDE.local.md`,
`.claude/CLAUDE.md`, every `.claude/rules/**/*.md` whose frontmatter has no `paths:` key, and the
user-level `~/.claude/CLAUDE.md`. It SHALL print nothing. A rule with a `paths:` key SHALL NOT
be tracked. The baseline SHALL be written atomically and keyed by the session id, and by the
agent id when the hook input carries one. The state directory SHALL be created with mode 0700
and every baseline file with mode 0600. A rule file that is a symlink resolving outside the
project and outside the home's `.claude` directory SHALL NOT be tracked and its text SHALL NOT be
copied. A baseline recorded for another project directory than the current one SHALL be
replaced silently, never reported as removed and added files.

#### Scenario: session start
- **WHEN** a session starts in a project with one always-loaded rule and one `paths:`-scoped rule
- **THEN** the baseline holds `CLAUDE.md` and the always-loaded rule, not the scoped rule, and the hook prints nothing

#### Scenario: two sessions
- **WHEN** two sessions of one project run at once
- **THEN** each has its own baseline, and delivering a change to one does not consume it for the other

### Requirement: A change is delivered once as additional context
On `PostToolUse` and `UserPromptSubmit` the hook SHALL compare the tracked files with the
session's baseline. When nothing changed it SHALL exit 0 with no output. When a file changed,
was added or was removed it SHALL print one JSON object whose `hookSpecificOutput` names the
event in `hookEventName` and carries the notice in `additionalContext`, then update the
baseline so the same change is not delivered again. The notice SHALL state that it is automatic
and that the text below replaces what the session loaded at start, and SHALL give for each file
its project-relative path and either a unified diff against the stored text, when the diff is
shorter than the new text, or the full new text. A removed file, or one that gained a `paths:`
key, SHALL be announced as removed. The notice SHALL be printed with ASCII-only JSON escaping.
When a tool call of an editing tool (`Edit`, `Write`, `MultiEdit`) names a tracked file as its
`file_path`, that file's change SHALL be absorbed into the baseline without a notice, and other
changed files SHALL still be delivered.

#### Scenario: a rule is edited
- **WHEN** an always-loaded rule changes after the baseline and a tool call finishes
- **THEN** the hook prints the change as `additionalContext`, and the next tool call prints nothing

#### Scenario: the agent edits a rule itself
- **WHEN** an `Edit` call changes a tracked rule and nothing else changed
- **THEN** the hook prints nothing, and a later change to that rule is delivered

#### Scenario: a rule is added or removed
- **WHEN** a new always-loaded rule file appears, or an existing one is deleted
- **THEN** the new file's full text is delivered, or the removal is announced

### Requirement: Delivery is bounded
A tracked file larger than 200 KB SHALL be reported as changed and too large to show, naming
the path to re-read. The whole delivered text SHALL stay under 9 500 characters, below the
10 000 characters Claude Code accepts per context string, and the changed files that do not fit
SHALL be listed with an instruction to re-read them. Files listed this way count as delivered.

#### Scenario: many large changes
- **WHEN** several large rules change together
- **THEN** the delivered text is within the cap and lists the remaining paths to re-read

### Requirement: The no-change path is cheap and the hook never fails a call
The hook SHALL compare modification time and size of the known files first and hash only on a
mismatch, and SHALL list the rules directory at most once every 20 seconds per session, except
on `UserPromptSubmit`. The time of the last listing SHALL be kept outside the baseline index, and
the no-change path SHALL NOT rewrite the index, so a call that saw no change cannot overwrite a
delivery made meanwhile. The no-change path SHALL need only the standard library. The lock held
while a change is delivered SHALL be non-blocking: when it is busy the hook SHALL print nothing
and the next call delivers. A session with no baseline SHALL get one silently and deliver nothing. A
corrupt baseline, an unreadable file or any other error SHALL produce no output and exit code
0, logged to stderr only when `SET_LOG_LEVEL` is `DEBUG`.

#### Scenario: session older than the hook
- **WHEN** a tool call finishes in a session that has no baseline
- **THEN** a baseline is written, nothing is delivered, and a later change is delivered

#### Scenario: a delivery made meanwhile
- **WHEN** one call finds no change while another edits and delivers, and then the first finishes
- **THEN** the next call does not deliver the same change again

#### Scenario: lock busy
- **WHEN** another process holds the baseline's lock
- **THEN** the hook returns at once with no output, and the next call delivers

#### Scenario: corrupt baseline
- **WHEN** the baseline file is not valid JSON
- **THEN** the hook exits 0 with no output

### Requirement: Subagents have their own baseline
When the hook input carries an `agent_id`, the hook SHALL keep a separate baseline for that
agent, created silently on its first call, so that a subagent's calls cannot consume a notice
the parent session still needs. A subagent's baseline SHALL store hashes only, so a changed file
is announced to it as one to re-read, and SHALL be pruned after 24 hours.

#### Scenario: subagent and parent
- **WHEN** a subagent's tool call finishes after a rule changed and before the parent's next call
- **THEN** the subagent gets no notice and the parent still receives it

### Requirement: The hook can be switched off
The local-config key `rule_refresh` with the value `off`, set for the machine, for the project
(by directory name) or through `SETCORE_RULE_REFRESH`, SHALL make the hook print nothing. The project value is looked up by the project directory's
name, so a git worktree with a different directory name does not see a value set for its main
project; the machine value and `SETCORE_RULE_REFRESH` apply to it.

#### Scenario: kill switch
- **WHEN** `SETCORE_RULE_REFRESH=off` and a tracked file changed
- **THEN** the hook prints nothing

### Requirement: The hook reaches consumer projects
`set-deploy-hooks` SHALL wire `set-hook-rule-refresh` on `SessionStart`, `PostToolUse` and
`UserPromptSubmit`, SHALL treat a tree lacking it as not yet canonical, and SHALL be idempotent.
`install.sh` SHALL link the command. The deployed command SHALL be guarded so that it exits 0 with
no output where the program is not on `PATH`, and the guarded form SHALL count as present, so it
is not added a second time. A deploy on a tree that has other hooks SHALL change nothing except
adding this command, and SHALL NOT add a second copy to a tree that wires it from its own `bin/`.

#### Scenario: a tree canonical before this hook
- **WHEN** the deploy runs on a tree that holds every earlier base hook
- **THEN** the tree gets the hook once on each of the three events and a second deploy changes nothing
