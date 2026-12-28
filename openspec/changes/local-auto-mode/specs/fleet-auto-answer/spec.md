## MODIFIED Requirements

### Requirement: The decider is the relay's outbound and forwards to the operator's
The framework SHALL provide an outbound command, `set-auto-answer`, that accepts the relay's envelope on standard input exactly as the configured outbound does, and SHALL pass the envelope on to the command configured as `auto_answer.forward_command`. When the switch `auto_answer.enabled` is off, the envelope SHALL be forwarded unchanged and no answer SHALL be written by the decider. In local mode (`local-auto-mode`) nothing SHALL be forwarded: a question the decider may not answer goes back to its terminal. The decider SHALL return to the relay without waiting for its decision, so the relay's hook is not held by the model call.

#### Scenario: Switch off
- **WHEN** `auto_answer.enabled` is false and a relayed question arrives
- **THEN** the forward command receives the envelope byte-for-byte and no answer file is written by the decider

#### Scenario: The relay is not held
- **WHEN** the relay runs the decider
- **THEN** the decider exits within a few seconds, before the decision is made

### Requirement: The lookup reads where decisions live, and only reads
Before the decision, the decider SHALL run the project knowledge-base search (`set-kb search --json`) in the asking session's working directory with the question and its options, and SHALL hand the ranked sections (path, heading, excerpt) to the decision as candidate sources. When the knowledge base cannot search in that project, the decider SHALL continue without it and SHALL log that it did. The decision SHALL be made by a fork of the asking session (the session's conversation resumed into a new session id, the original left unchanged), on the same model and provider as the original session — `auto_answer.model` SHALL apply only to the fallback and to an `agy` session — with read-only file tools only, hooks disabled, the relay's guard set, and a time bound. The fork SHALL be asked for the operator's answer and for references, each either an operator message quoted from the conversation or a file path with an excerpt; it SHALL also be pointed at the instruction files of the project and of the user, the project's rules directory, the session's newest handoff, the open OpenSpec changes, the bug register, the project's memory directory, and any paths listed in `auto_answer.extra_paths`. An `agy` session cannot be forked: its decision SHALL be one headless call on `auto_answer.model` that gets what the operator typed in the session and its recent turns. When any other session cannot be forked, the decider SHALL fall back to one headless call in the session's working directory with the same sources and SHALL log the fallback. A decision that fails or times out SHALL produce no decision.

#### Scenario: The knowledge base finds the answer
- **WHEN** the answer to the question is written in a section of the project's documentation that is not one of the fixed locations
- **THEN** that section is among the candidates the model receives, and a `found` choice names it as its source

#### Scenario: The knowledge base cannot search
- **WHEN** `set-kb` reports that search does not work in the asking project
- **THEN** the decision is made from the fixed locations alone and the log records that the knowledge base was not used

#### Scenario: The fork answers with the operator's own words
- **WHEN** the operator stated the decision earlier in the same session, and it is written nowhere else
- **THEN** the fork's choice is that option, and its reference quotes the operator's message

#### Scenario: The fork keeps the session's model
- **WHEN** the asking session is a Claude Code session that runs on a given model through a given provider
- **THEN** the fork runs on that same model through that same provider, whatever `auto_answer.model` says

#### Scenario: The original session is untouched
- **WHEN** the decider forks a session to decide
- **THEN** the original session's transcript gains no entry from the fork

#### Scenario: The model call times out
- **WHEN** the headless call does not answer within its bound
- **THEN** the question is forwarded unchanged and no answer is written

### Requirement: An automatic answer is proposed before it is written, and a human answer wins
When the decider has an allowed choice — tier `decided` or `found`, or tier `likely` with a confidence at or above `auto_answer.likely_min` — it SHALL forward the question with the proposed answer, its tier, its source and the time it will be written, and SHALL write the answer only after `auto_answer.window_s` seconds, and only if no answer for that question exists by then and the proposal was not cancelled. In local mode the proposal is shown on the dashboard only and the wait SHALL be at most 10 seconds. The decider SHALL never overwrite an answer that is already present.

#### Scenario: Nobody answers within the window
- **WHEN** an allowed choice is proposed and no human answer arrives within the window
- **THEN** the decider writes the answer to the relay's answer store and the agent continues with it

#### Scenario: The operator answers first
- **WHEN** the operator answers during the window
- **THEN** the decider writes nothing, and the agent receives the operator's answer

#### Scenario: A likely choice below the bar
- **WHEN** the tier is `likely` and the confidence is below `auto_answer.likely_min`
- **THEN** the question is forwarded with the recommendation and nothing is written

### Requirement: An unanswerable call is deferred while the owner is away
While `auto_answer.away_until` names a moment still ahead, a relayed call of kind `ask` or
`continuation` that the decider may not answer SHALL be answered, `auto_answer.away_after_s`
(default 300 s, at most one minute below the relay timeout) after it was forwarded, with a
deferral text that chooses no option: it says the owner is away until that moment, that nobody
chose for them, to record the question with a recommendation where the owner will see it, and to
continue with other work toward the same goal that does not need the answer, or stop when none
is left. For a continuation the text asks the session to re-check its goal and continue with the
next step that needs no decision. The forwarded post SHALL carry a line naming the deferral time
and the entry SHALL carry `defer_at`. The outcome SHALL be logged as `deferred`, and the answer
file SHALL name the auto-answer as its writer. A human answer before the deferral SHALL win.
Permission prompts, calls the project's never rule keeps, and a finished turn judged to have
nothing worth doing SHALL NOT be deferred, and in local mode no call SHALL be: it goes back to its terminal. An unparseable or past `away_until` SHALL mean not away.

#### Scenario: an owner-only question at night
- **WHEN** the owner is away and the decider abstains on a question
- **THEN** after the wait the agent receives the deferral text, no option is chosen, and the log says `deferred`

#### Scenario: the owner answers first
- **WHEN** the owner answers before the deferral time
- **THEN** their answer is the one written and no deferral follows

#### Scenario: not away
- **WHEN** `auto_answer.away_until` is unset, past or unparseable
- **THEN** the call is forwarded and waits exactly as before

#### Scenario: a permission prompt
- **WHEN** the owner is away and a permission prompt is relayed
- **THEN** nothing is written to it

#### Scenario: a finished turn whose goal still has work
- **WHEN** the owner is away and a continuation's answer rests only on the standing delegation
- **THEN** after the wait the session is woken with the re-check-your-goal instruction
