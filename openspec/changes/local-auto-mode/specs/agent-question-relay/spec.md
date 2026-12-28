## MODIFIED Requirements

### Requirement: The relay is off by default, and off changes nothing

The relay SHALL be enabled only by the machine's local configuration key
`question_relay.enabled`. When it is not `true` and automatic answers are off as well, the hook
SHALL exit 0 with no output and without starting any other process, so the question is shown at the
terminal as it would be without the hook. When it is not `true` and automatic answers are on, the
hook SHALL act as `local-auto-mode` says, and nothing SHALL be sent to a configured outbound.

#### Scenario: Switch off

- **WHEN** an agent calls `AskUserQuestion` and neither `question_relay.enabled` nor `auto_answer.enabled` is true
- **THEN** the hook exits 0 with no output and the picker appears at the terminal

#### Scenario: Relay off, automatic answers on

- **WHEN** an agent calls `AskUserQuestion` with the relay off and automatic answers on
- **THEN** the configured outbound is not run
