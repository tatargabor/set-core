## ADDED Requirements

### Requirement: The agent-side gate fails closed for publication in every tree
`set-leakscan --install-claude-gate` SHALL write `.claude/hooks/set-leakscan-gate` into the repository and wire it in `.claude/settings.json` as a `PreToolUse` `Bash` hook carrying `"onFailure": "block"`. It SHALL replace every hook whose command is a bare leak hook: one word ending in `hook-leakscan`, which is either `set-hook-leakscan` or a tree's own gate. The shim SHALL run that same hook, named as the shim's argument, so a tree's own gate is kept and never has a second gate put in front of it. `--gate-hook <name>` SHALL choose the hook explicitly. A command that carries a path SHALL NOT be rewired. When no leak-gate hook exists, the installer SHALL add one. It SHALL leave every other hook, and the order of the hooks, unchanged. The installer SHALL write the shim only when the file is absent or carries the installer's marker, and SHALL report a re-run as already in place.

When the named hook (default `set-hook-leakscan`) is resolvable, the shim SHALL pass the hook input to it and return its exit status. When it is not resolvable, the shim SHALL NOT run a different gate in its place, and SHALL exit 2 for a command containing a `git` `commit` or `push`, and exit 0 for any other command.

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

#### Scenario: A tree that wires its own gate
- **WHEN** `--install-claude-gate` runs where the leak hook is a bare `<own>-hook-leakscan`
- **THEN** that one entry SHALL run the shim with `<own>-hook-leakscan` as its argument and `"onFailure": "block"`, and no second leak gate SHALL be added

#### Scenario: The tree's own gate is missing and set-hook-leakscan is present
- **WHEN** the shim, named for `<own>-hook-leakscan`, runs on a `git commit` on a machine that has only `set-hook-leakscan`
- **THEN** it SHALL exit 2 naming the missing hook, and SHALL NOT run `set-hook-leakscan`
