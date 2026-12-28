## RENAMED Requirements

- FROM: `### Requirement: The detector acts only while the relay is on and ready`
- TO: `### Requirement: The detector acts only while the relay or Auto Mode is on`

## MODIFIED Requirements

### Requirement: The detector acts only while the relay or Auto Mode is on

The hook SHALL exit 0 with no output, without starting any process, when the mode of
`local-auto-mode` is `off`, when the final message is empty, or when it runs inside the classifier's own session. A turn that continues the detector's own re-ask SHALL be classified and
SHALL NOT be blocked again. In local mode it SHALL also leave an
agent alone that is on the automatic-answer off list, and its instruction SHALL NOT say that the
owner is away.

#### Scenario: Relay off

- **WHEN** a turn ends, the relay is off and Auto Mode is off too
- **THEN** the hook exits with no output and runs no classifier

#### Scenario: Already continued once

- **WHEN** a turn ends that continues the detector's own re-ask
- **THEN** the hook exits with no output

#### Scenario: A prose wait at the desk

- **WHEN** the relay is off, Auto Mode is on, and a turn ends asking the owner to choose
- **THEN** the hook blocks the stop once with an instruction to ask with the question tool
