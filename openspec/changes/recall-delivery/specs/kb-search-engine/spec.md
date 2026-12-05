## IN SCOPE
- The project's native memory directory as an implicit, channelled source of the project's index

## OUT OF SCOPE
- Other projects' memory (a linked project's own index decides for itself)
- Writing to the memory directory

## ADDED Requirements

### Requirement: The native memory directory is an implicit source
When the Claude Code native memory directory of the project root exists and the config key `memory` is not false, the index SHALL include it as an extra source with the id `@memory` in the channel `memory`. The directory is the per-project directory under the user's Claude Code projects folder, named by the project root with path separators replaced. The default for `memory` SHALL be true. `set-kb sources` and `set-kb doctor` SHALL list the source with its resolved path, or say why it is absent. `set-kb get @memory/<file>` SHALL return a file from it.

#### Scenario: memory found by search
- **WHEN** the memory directory holds a file saying test-account sign-ins go through the login tool
- **THEN** `set-kb search "test account sign in"` lists that file under source `@memory`

#### Scenario: switched off
- **WHEN** the project's `kb.json` sets `"memory": false`
- **THEN** the index has no `@memory` source and `set-kb sources` says it is off by config

#### Scenario: no memory directory
- **WHEN** the directory does not exist
- **THEN** search works over the repository alone and `set-kb sources` says the memory directory is absent
