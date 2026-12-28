## MODIFIED Requirements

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
