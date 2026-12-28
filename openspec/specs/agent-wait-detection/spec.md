# agent-wait-detection Specification

## Purpose
While the question relay is on, an agent that ends its turn waiting on the user in prose is
stopped once and asked to re-ask with `AskUserQuestion` — context for a reader away from the
terminal, and options that fit — so the relay carries it to the chat channel. A small model
decides whether the turn is waiting; every failure lets the turn end as before.

## Requirements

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

### Requirement: A turn that ends waiting on the user is turned into a structured question

While the relay is on and ready, the hook SHALL classify the final message with a small
model (`question_relay.classifier_model`, default `haiku`), run headless with all hooks
disabled and no session persisted. The classifier SHALL answer one of three words: WAITING
(the agent's next step is blocked on the user), SELF (the next step waits only on work the
agent started itself or asked another agent for, which wakes it), or DONE. A message that
waits on its own work and also asks the user something it needs SHALL be WAITING. Only when
the classifier answers WAITING SHALL the hook return `decision: "block"`, with a reason
instructing the agent to ask again with `AskUserQuestion`, putting into the question the
context needed to answer without the terminal and offering short options that fit. A SELF
verdict SHALL be recorded as SELF, so that neither the re-ask nor the continuation acts on it.

#### Scenario: A manual-step wait

- **WHEN** the relay is on and the final message lists steps and ends "Then tell me 'done'"
- **THEN** the hook blocks the stop with the re-ask instruction

#### Scenario: A finished turn

- **WHEN** the classifier answers that the agent is not waiting
- **THEN** the hook exits with no output and the turn ends

#### Scenario: A turn waiting on its own background work

- **WHEN** the final message says the agent continues once its own subagent, build or bus reply arrives, and asks the user nothing
- **THEN** the classifier answers SELF, the hook exits with no output, and the recorded verdict is SELF

### Requirement: Every classifier failure lets the turn end

If the classifier cannot be started, exceeds its timeout, exits non-zero, or answers
anything other than the three expected words, the hook SHALL exit 0 with no output.
Diagnostics SHALL name the outcome and the latency, never the message text.

#### Scenario: Classifier times out

- **WHEN** the classifier does not answer within its timeout
- **THEN** the turn ends as it would without the hook

### Requirement: The detector reaches every project

`set-deploy-hooks` SHALL add the hook to the `Stop` matcher-"" entry with a timeout of 60 s,
idempotently.

#### Scenario: Deploy twice

- **WHEN** hooks are deployed to a project twice
- **THEN** its settings hold exactly one detector hook

### Requirement: The re-ask asks only what is still open
The instruction that turns a prose wait into a structured question SHALL tell the agent, in both modes, to look first in the project's knowledge base, its recorded decisions and signed documents, to leave out what they already settle, and to ask one decision per question instead of a bundle.

#### Scenario: The relay is on
- **WHEN** a turn ends waiting on the owner while the relay is on
- **THEN** the re-ask instruction names the knowledge base and asks for one decision per question

#### Scenario: At the desk
- **WHEN** the same happens in local mode
- **THEN** its instruction says the same
