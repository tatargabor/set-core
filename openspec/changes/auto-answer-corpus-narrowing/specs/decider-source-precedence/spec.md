## MODIFIED Requirements

### Requirement: A delegation-only answer is proposed, never written
An answer whose checked references are all level 6 SHALL be excluded from automatic writing with the reason "rests only on the standing delegation", and SHALL still be shown as a proposal the operator can send with one click. There SHALL be two exceptions. The first is a question that asks whether there is anything else to do after finished work, when the chosen option ends the thread. The second (the owner's decision, 2026-12-28) is a plain go-ahead for in-project work: an `ask` question with one choice, which the model marks as a go-ahead, whose chosen option is itself one, and whose every other option, read whole, declines or waits. The whole question and the chosen option SHALL hold only words of a closed list: the acts implement, build, test, fix and commit, an act the machine allows, and plain words that report or connect them. Any other word SHALL keep the answer a proposal; so strategy, priorities, prices, looks, people, rights, security and irreversible or outward acts stay with the owner. Every other exclusion SHALL hold for both.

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

#### Scenario: The act stands beside the asking sentence
- **WHEN** the question is "I will use git commit -n. Shall I implement it?"
- **THEN** the outcome is excluded with "rests only on the standing delegation"

#### Scenario: "Anything else?" together with another request
- **WHEN** the question is "Shall I make it public, or is there anything else?" and the choice is "Yes, make it public"
- **THEN** the outcome is excluded with "rests only on the standing delegation"

#### Scenario: A negation in front of an outward act
- **WHEN** the question is "No tests fail, deploy it and continue?"
- **THEN** the outcome is excluded with "rests only on the standing delegation"

#### Scenario: The model does not mark it
- **WHEN** the same in-project question is answered without the go-ahead mark
- **THEN** the outcome is excluded with "rests only on the standing delegation"
