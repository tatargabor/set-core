# advisor-consultation Specification

## Purpose
TBD - created by archiving change advisor-tool. Update Purpose after archive.

## Requirements

### Requirement: An agent can ask a stronger model one question
`set-advisor` SHALL send one question, with the named files and optionally a git diff, to the Anthropic model of the `hard` route, and SHALL print the advice on standard output. When that route is on another provider it SHALL use `opus` at `high`. The asking session's own provider settings SHALL NOT reach the call.

#### Scenario: A question with a file and a diff
- **WHEN** an agent runs `set-advisor "<question>" a.py --diff`
- **THEN** the advisor gets the question, the path and the uncommitted changes to tracked files, and the advice is printed

#### Scenario: Asked from a session on another provider
- **WHEN** the `hard` route names a provider other than Anthropic
- **THEN** the call runs on Anthropic

### Requirement: The advisor can only read, inside the repository, for a bounded time
The call SHALL have only reading tools, no MCP servers and no hooks. A path outside the repository or one that does not exist SHALL be refused before any call. The call SHALL end at its time limit.

#### Scenario: A path outside the repository
- **WHEN** a named path is outside the repository
- **THEN** the command exits 2 and no model is called

#### Scenario: No answer in time
- **WHEN** the limit passes
- **THEN** the command prints nothing on standard output, says why on standard error, and exits 1
