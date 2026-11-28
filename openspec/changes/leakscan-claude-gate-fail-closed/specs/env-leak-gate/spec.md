## ADDED Requirements

### Requirement: The agent-side gate fails closed for publication in every tree
`set-leakscan --install-claude-gate` SHALL write `.claude/hooks/set-leakscan-gate` into the repository and wire it in `.claude/settings.json` as a `PreToolUse` `Bash` hook carrying `"onFailure": "block"`. It SHALL replace every hook whose command is the bare `set-hook-leakscan`. When no leak-gate hook exists, it SHALL add one. It SHALL leave every other hook, and the order of the hooks, unchanged. The installer SHALL write the shim only when the file is absent or carries the installer's marker, and SHALL report a re-run as already in place.

When `set-hook-leakscan` is resolvable, the shim SHALL pass the hook input to it and return its exit status. When it is not resolvable, the shim SHALL exit 2 for a command containing a `git` `commit` or `push`, and exit 0 for any other command.

#### Scenario: A tree wired with the bare command
- **WHEN** `--install-claude-gate` runs where `settings.json` has a `PreToolUse` `Bash` hook `set-hook-leakscan` beside another hook
- **THEN** that hook SHALL run the shim with `"onFailure": "block"`, and the other hook SHALL stay in place

#### Scenario: A re-run changes nothing
- **WHEN** `--install-claude-gate` runs a second time
- **THEN** neither file SHALL change, and the installer SHALL report both as in place

#### Scenario: A hand-written file at the shim path
- **WHEN** `.claude/hooks/set-leakscan-gate` exists without the installer's marker
- **THEN** the installer SHALL leave it untouched, say so, and not rewire `settings.json`

#### Scenario: The scanner is missing and the command publishes
- **WHEN** the shim runs on a `git push` command and `set-hook-leakscan` cannot be resolved
- **THEN** it SHALL exit 2 and say the scanner is not installed

#### Scenario: The scanner is missing and the command does not publish
- **WHEN** the shim runs on `ls` and `set-hook-leakscan` cannot be resolved
- **THEN** it SHALL exit 0

#### Scenario: The scanner is present
- **WHEN** the shim runs and `set-hook-leakscan` resolves
- **THEN** the shim SHALL exit with the scanner's own status for the same input
