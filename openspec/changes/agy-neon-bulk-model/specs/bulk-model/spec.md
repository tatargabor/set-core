## ADDED Requirements

### Requirement: Background readers call one configured bulk model
The bulk reader, the commit reviewer, the watchdog triage and the thread finder SHALL call the model
that `bulk_model.provider` and `bulk_model.model` name. The default SHALL be `agy` with
`gemini-4-neon-high`. `glm` SHALL keep the earlier GLM call. Any other provider value SHALL log a
warning and use the default.

#### Scenario: Nothing is configured
- **WHEN** a background reader runs and no `bulk_model` setting exists
- **THEN** it calls agy with `gemini-4-neon-high`

#### Scenario: GLM is configured
- **WHEN** `bulk_model.provider` is `glm`
- **THEN** the call goes through `set-glm` as before

### Requirement: A bulk call on agy is read-only by permission
Every bulk call on agy SHALL deny writing files, running commands, MCP and network access through
agy's permission settings. A call that needs no files SHALL also deny reading and run in an empty
folder. A reading call SHALL deny reading the folder that holds agy's login.

#### Scenario: The model tries to write
- **WHEN** the prompt or the model's own plan leads to a file or shell write
- **THEN** agy refuses the action and no file is created

### Requirement: A bulk call on agy sees one folder and leaves nothing behind
Every bulk call on agy SHALL run in a namespace that holds the system's programs, at most one project
folder mounted read-only, and a home folder in memory. The caller's environment SHALL NOT reach it,
nor be readable from the process that builds the namespace. A folder that contains the home folder
SHALL be refused.
No session hook, machine-wide instruction or earlier conversation SHALL be visible to it, and its own
conversation SHALL NOT remain on disk. Where the namespace, agy or the provider is not available, the
call SHALL return `missing` and SHALL NOT run unconfined.

#### Scenario: A path outside the project
- **WHEN** the question names a file of another project by absolute path, or a symlink leads there
- **THEN** the file does not exist for the reader

#### Scenario: After the call
- **WHEN** the call has ended
- **THEN** no conversation file of it is stored on the machine

#### Scenario: No bwrap on the machine
- **WHEN** a background reader runs where bwrap is not installed
- **THEN** no model is called and no session is counted as missed

### Requirement: A prompt that would be cut is not sent
A bulk call on agy whose prompt exceeds 180 000 bytes SHALL return a `too-large` result without
starting a session.

#### Scenario: A long prompt
- **WHEN** the prompt is longer than the limit
- **THEN** no session starts and the caller does not get an answer
