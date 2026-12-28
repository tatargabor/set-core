## MODIFIED Requirements

### Requirement: A delegation-only answer is proposed, never written
An answer whose checked references are all level 6 SHALL be excluded from automatic writing with the reason "rests only on the standing delegation", and SHALL still be shown as a proposal the operator can send with one click. There SHALL be two exceptions. The first is a question that only asks whether there is anything else to do after finished work. The second (the owner's decision, 2026-12-28) is a plain go-ahead for in-project work: an `ask` question with one choice, which the model marks as a go-ahead, which asks for nothing but implementing, building, testing, fixing, committing or an act the machine allows (its asking sentences and the chosen option hold only words of a closed list), whose chosen option is itself a go-ahead and whose every other option, read whole, declines or waits, where neither the question nor the choice names an outward or irreversible act, a way round a check, or a reserved topic (strategy, priorities, prices and costs, looks and wording, contracts and law, clients and people, rights and security). A negation SHALL NOT excuse such a word. Every other exclusion SHALL hold for both.

#### Scenario: A continuation backed only by the delegation
- **WHEN** the decider chooses "keep going toward the original goal" citing only the standing delegation
- **THEN** the outcome is excluded with "rests only on the standing delegation", and nothing is written

#### Scenario: Anything else?
- **WHEN** the agent asks „Van még valami?” after reporting its work done and the decider answers „Ennyi” citing only the standing delegation
- **THEN** the answer is written as before

#### Scenario: A taught rule alongside the delegation
- **WHEN** the answer cites the standing delegation and a checked taught rule
- **THEN** the exclusion does not apply

#### Scenario: Go on with the verified plan
- **WHEN** the agent asks "The plan is verified. Shall I implement it and run the tests?", the decider chooses "Yes, go ahead", marks it as a go-ahead and cites only the standing delegation
- **THEN** the answer is proposed and written like any allowed one

#### Scenario: A go-ahead on a reserved topic
- **WHEN** the question is "Shall I go on with the new price list?" and the model marks it as a go-ahead
- **THEN** the outcome is excluded with "rests only on the standing delegation"

#### Scenario: Two ways to go on
- **WHEN** the options are "Implement it with A" and "Implement it with B"
- **THEN** the outcome is excluded with "rests only on the standing delegation"

#### Scenario: A step that cannot be taken back
- **WHEN** the question is "Shall I remove the old backups and go on?" or "Commit with --no-verify?"
- **THEN** the outcome is excluded with "rests only on the standing delegation"

#### Scenario: An act that is not on the list
- **WHEN** the question is "Shall I make the repository public?" or "Shall I commit with git commit -n?"
- **THEN** the outcome is excluded with "rests only on the standing delegation"

#### Scenario: A negation in front of an outward act
- **WHEN** the question is "No tests fail, deploy it and continue?"
- **THEN** the outcome is excluded with "rests only on the standing delegation"

#### Scenario: The model does not mark it
- **WHEN** the same in-project question is answered without the go-ahead mark
- **THEN** the outcome is excluded with "rests only on the standing delegation"
