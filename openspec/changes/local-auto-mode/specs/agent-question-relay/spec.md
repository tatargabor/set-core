## MODIFIED Requirements

### Requirement: An incomplete configuration is reported, never completed by guess

The relay SHALL read its outbound from local configuration only: `question_relay.target`
(`command` or `webhook`), and for `command` the command line in `question_relay.command` and
the audience in `question_relay.audience`; for `webhook` the URL in
`question_relay.webhook_url`. The framework SHALL NOT supply a default audience, command or
URL. A configuration missing a required key SHALL be reported by name, and the hook SHALL
release the question, unless Auto Mode is on: then the question is decided in local mode
(`local-auto-mode`), and the missing key is still reported by the switch and the dashboard.

#### Scenario: Audience missing

- **WHEN** the relay is on with target `command` and no `question_relay.audience`, and Auto Mode is off
- **THEN** the hook releases the question, logs the missing key, and the fleet's readiness
  names `question_relay.audience` as missing

### Requirement: Every failure releases the question to the terminal

The hook SHALL release the question (exit 0, no output, so the picker appears) when: the
outbound command is missing or exits non-zero; the wait reaches
`question_relay.timeout_s` (default 3300 s, below the hook's own timeout; 150 s in local mode); the switch is
turned off while waiting; or the waiting record's release marker is set. A released question
SHALL never be answered by the relay afterwards, and an answer arriving later SHALL be
ignored. Diagnostics SHALL name the reason and the counts, never the question text.

#### Scenario: Outbound fails

- **WHEN** the outbound command exits non-zero
- **THEN** the hook releases at once and the picker appears

#### Scenario: Switch turned off while waiting

- **WHEN** a question is waiting on the channel and the switch is turned off
- **THEN** the hook releases within its poll interval

#### Scenario: Released from the fleet

- **WHEN** the reader chooses "answer here instead" on a waiting question
- **THEN** the hook releases within its poll interval and the picker appears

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
