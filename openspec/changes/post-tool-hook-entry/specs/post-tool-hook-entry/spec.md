## ADDED Requirements

### Requirement: One program serves both PostToolUse hooks
`set-hook-post-tool` SHALL, for one PostToolUse event, read stdin once and run the rule-refresh
handling and then the read-run handling in one process, and SHALL print one hook output whose
`additionalContext` is the two texts joined by a blank line, rule-refresh first. When neither has
anything to say it SHALL print nothing. It SHALL call the two modules' own handlers rather than
reimplement them.

#### Scenario: both speak
- **WHEN** both handlers return a text
- **THEN** exactly one JSON line is printed, carrying both texts, rule-refresh first

#### Scenario: one speaks
- **WHEN** only one handler returns a text
- **THEN** the output carries only that text

### Requirement: The combined text stays under Claude Code's size cap
When the two texts joined would exceed 9 500 characters, the program SHALL print the rule-refresh
text alone, whole, and drop the read-run text for that call (read-run has already counted that
reminder, so it is not re-sent). The output SHALL never exceed 10 000 characters.

#### Scenario: a full-size rule text and a reminder
- **WHEN** the rule text is 9 500 characters and read-run also has a text
- **THEN** only the rule text is printed

### Requirement: The handlers are isolated and the program never fails a tool call
An exception (including `SystemExit` and `KeyboardInterrupt`) or an unusable result in one handler
SHALL be logged through the module logger and SHALL NOT stop or change the other handler. Unreadable
or non-object stdin SHALL print nothing. Every path SHALL exit 0 and write nothing to stderr, except
that with `SET_LOG_LEVEL=DEBUG` a one-line reason for each failure SHALL be written to stderr, by the
module and by the program.

#### Scenario: one handler raises
- **WHEN** the rule-refresh handler raises
- **THEN** the read-run text still arrives and the exit status is 0

#### Scenario: debug diagnostics
- **WHEN** a handler fails and `SET_LOG_LEVEL=DEBUG`
- **THEN** stderr carries one line naming the handler and the error, and without that variable stderr is empty

#### Scenario: garbage input
- **WHEN** stdin is not a JSON object
- **THEN** nothing is printed and the exit status is 0

### Requirement: Each hook keeps its own kill switch and is imported only when on
The program SHALL check both switches before importing either module, with the rules each module
applies: rule-refresh is off only for the value `off` (env `SETCORE_RULE_REFRESH`, then the project
file, then the machine file, an unreadable file counting as unset); read-run is off for
`off`/`0`/`false`/`no` and for a config file that exists but cannot be read (fail closed). A module
SHALL be imported only if its hook is on. With both off the program SHALL exit without importing
either module or the combined module, and without creating a state directory.

#### Scenario: one switch off
- **WHEN** `SETCORE_RULE_REFRESH=off`
- **THEN** the rule-refresh module is not imported and the read-run hook still runs

#### Scenario: both off
- **WHEN** both switches are off
- **THEN** neither module is imported and no state directory is created

#### Scenario: unreadable config
- **WHEN** the machine config file exists and is not valid JSON
- **THEN** read-run is off and rule-refresh still runs

### Requirement: The deploy wires the one command and migrates the old two
`set-deploy-hooks` SHALL wire one PostToolUse command, `set-hook-post-tool` in the guarded form, and
`install.sh` SHALL link the program. A tree that carries the framework's own rule-refresh and
read-run commands on PostToolUse (bare, guarded or project-bin form) SHALL be migrated: exactly those
two are removed from every PostToolUse entry (an entry left empty is dropped) and the one is added to
the first matcher-less entry; the deploy SHALL print one info line when it removed an old command from
an entry that has a matcher. The added command is the guarded bare form, or the project-bin form only
when the tree wired the old two that way AND has an executable `bin/set-hook-post-tool` of its own, so
a tree without the program never gets an unguarded command that exits 127. The `--auto-clear` merge
SHALL NOT remove the old two. Any other hook is left in place. A second deploy SHALL change nothing. The standalone programs
`set-hook-rule-refresh` and `set-hook-read-run` SHALL keep working unchanged.

#### Scenario: migration
- **WHEN** the deploy runs on a tree with the two old PostToolUse commands and a hand-authored one
- **THEN** the tree has the one command and the hand-authored command in its place, and a second deploy is byte-identical

#### Scenario: a project-bin tree without the program
- **WHEN** the old two are wired from the tree's own `bin/` and the tree has no `bin/set-hook-post-tool`
- **THEN** the guarded bare command is added, and it exits 0 with no output where the program is not on PATH
