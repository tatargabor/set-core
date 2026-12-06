## MODIFIED Requirements

### Requirement: The hook reaches consumer projects
`set-deploy-hooks` SHALL wire `set-hook-rule-refresh` on `SessionStart` and `UserPromptSubmit`, and
SHALL wire the hook's `PostToolUse` leg through the combined command `set-hook-post-tool` (see the
`post-tool-hook-entry` capability), SHALL treat a tree lacking it as not yet canonical, and SHALL be
idempotent. `install.sh` SHALL link the command. The deployed command SHALL be guarded so that it exits 0 with
no output where the program is not on `PATH`, and the guarded form SHALL count as present, so it
is not added a second time. A deploy on a tree that has other hooks SHALL change nothing except
adding this command, and SHALL NOT add a second copy to a tree that wires it from its own `bin/`.

#### Scenario: a tree canonical before this hook
- **WHEN** the deploy runs on a tree that holds every earlier base hook
- **THEN** the tree gets the hook once on SessionStart and UserPromptSubmit and the combined command once on PostToolUse, and a second deploy changes nothing
