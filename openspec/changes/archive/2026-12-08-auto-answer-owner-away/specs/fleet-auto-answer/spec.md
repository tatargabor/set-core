## ADDED Requirements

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
nothing worth doing SHALL NOT be deferred. An unparseable or past `away_until` SHALL mean not away.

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
