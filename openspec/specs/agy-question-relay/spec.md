# agy-question-relay Specification

## Purpose
TBD - created by archiving change local-auto-mode. Update Purpose after archive.

## Requirements

### Requirement: An agy question goes through the same relay code
The `agy` session hook SHALL pass an `ask_question` call to the question relay in the shape the relay uses. An answer SHALL be returned as a refused call whose reason holds each question's answer and its source and says not to ask again. When the relay releases the question, or anything fails, the hook SHALL allow the call, so the picker appears.

#### Scenario: An answered question
- **WHEN** the relay answers an `ask_question` call
- **THEN** the hook returns `deny` with the answers in the reason

#### Scenario: A released question
- **WHEN** the relay releases the call
- **THEN** the hook returns `allow`

### Requirement: The decision for an agy session runs read-only on the verdict model
The decision about an `agy` session's question SHALL NOT run on that session's own model. It SHALL run as one clean call on `auto_answer.model` with reading as its only tool, and with the session's recent conversation in its prompt.

#### Scenario: An agy session asks
- **WHEN** the decider decides a question of an `agy` session
- **THEN** no `agy` process is started, and the call may only read

### Requirement: An agy turn that waits in prose is asked to use the question tool
The `agy` `Stop` hook SHALL run the wait detector on the turn's last message for an interactive session, and on a wait SHALL return `continue` with the detector's instruction, which names the `ask_question` tool. A turn that the bus already continues SHALL NOT be continued a second time by the detector. A turn with background work of its own SHALL NOT be treated as a wait on the owner.

#### Scenario: A prose wait
- **WHEN** an interactive `agy` turn ends asking the owner to choose and the mode is not `off`
- **THEN** the hook returns `continue` with an instruction naming `ask_question`

#### Scenario: A one-shot run
- **WHEN** the process was started with `-p`
- **THEN** no detector runs
