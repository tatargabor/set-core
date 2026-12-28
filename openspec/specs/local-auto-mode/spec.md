# local-auto-mode Specification

## Purpose
TBD - created by archiving change local-auto-mode. Update Purpose after archive.

## Requirements

### Requirement: One mode decides what the carriers do
The framework SHALL derive one mode from the machine's configuration: `relay` when the question relay is enabled and ready, otherwise `local` when `auto_answer.enabled` is true, otherwise `off`. The question, permission, wait-detection and ask-reason carriers SHALL act on this mode and SHALL NOT read `question_relay.enabled` by themselves.

#### Scenario: Auto Mode with the relay off
- **WHEN** `auto_answer.enabled` is true and `question_relay.enabled` is false
- **THEN** the mode is `local`

#### Scenario: Both off
- **WHEN** neither switch is on
- **THEN** the mode is `off` and every carrier leaves its session alone

#### Scenario: An incomplete relay
- **WHEN** the relay is enabled, a required key is missing, and Auto Mode is on
- **THEN** the mode is `local`

### Requirement: A question in local mode is decided here or returned to the terminal
In local mode a blocking question SHALL be handed to the built-in decider and SHALL NOT be sent to any configured outbound. An answer the decider may give SHALL be written after a veto window of at most 10 seconds. A question it may not answer SHALL be released to the terminal as soon as that is known, unless it is partly settled and goes back to the agent once (`fleet-auto-answer`). The hook SHALL hold a question for at most 150 seconds. Every existing exclusion SHALL hold unchanged: outward steps, never patterns, the project's never file and marker, and agents that are switched off.

#### Scenario: A routine question
- **WHEN** a question in local mode has an allowed answer
- **THEN** the agent receives it with the auto-answer mark and nothing is posted outside

#### Scenario: A question the decider may not answer
- **WHEN** the decider makes no allowed answer
- **THEN** the hook releases the question and the terminal's picker appears

#### Scenario: An agent that is switched off
- **WHEN** the asking agent is on the off list
- **THEN** no decider starts and the picker appears at once

#### Scenario: The worker dies
- **WHEN** the decider's worker ends without an answer or a release
- **THEN** the question is back at the terminal within 150 seconds

### Requirement: A question handed to the relay is released when the relay goes off
A question that was handed over in relay mode SHALL be released when the relay is switched off, also when Auto Mode stays on.

#### Scenario: The relay is switched off while a question waits
- **WHEN** a question waits on the channel and the relay is switched off with Auto Mode on
- **THEN** the hook releases it to the terminal

#### Scenario: The relay is switched on while a local question waits
- **WHEN** a question is being decided in local mode and the relay is switched on
- **THEN** the hook lets it go and the pull-in hands it to the relay; a question of an `agy` session goes to its own picker
- **AND** the local decision posts nothing

#### Scenario: Auto Mode is switched off during a decision
- **WHEN** Auto Mode is switched off while the decider works and the relay is off
- **THEN** nothing is posted to the configured outbound

### Requirement: A permission prompt in local mode gets the verdict pass
In local mode a permission prompt SHALL be recorded as waiting without running any outbound, and the verdict pass SHALL judge it under its own switch and exclusions, with the reason the asking gate gave. The terminal's dialog SHALL stay live, and an answer from the dashboard SHALL be accepted. The pass SHALL NOT run for an agent on the automatic-answer off list.

#### Scenario: A benign prompt
- **WHEN** the verdict pass allows the prompt
- **THEN** the hook returns Allow and no outbound was run

#### Scenario: A prompt the pass leaves to the human
- **WHEN** the pass writes nothing
- **THEN** the prompt can be answered in the terminal or on the dashboard

### Requirement: Remote behaviour stays with the relay
Continuation questions, one-way notifications and the pull-in of open questions SHALL act only in relay mode.

#### Scenario: A finished turn at the desk
- **WHEN** a turn ends as finished in local mode
- **THEN** no continuation question is asked

### Requirement: The fleet shows the mode in effect
The automatic-answer status SHALL carry the mode in effect, and the header control SHALL say in words whether automatic answers work with the remote relay, at this machine only, or not at all. An `auto_answer.away_until` that has passed SHALL be shown as expired.

#### Scenario: Auto Mode alone
- **WHEN** the mode is `local`
- **THEN** the header control reads as on, and its title says that nothing is sent outside

#### Scenario: An expired away time
- **WHEN** `auto_answer.away_until` is in the past
- **THEN** the panel shows it as expired
