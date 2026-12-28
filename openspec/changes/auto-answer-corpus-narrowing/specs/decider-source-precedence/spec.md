## MODIFIED Requirements

### Requirement: A delegation-only answer is proposed, never written
An answer whose checked references are all level 6 SHALL be excluded from automatic writing with the reason "rests only on the standing delegation", and SHALL still be shown as a proposal the operator can send with one click. The exception SHALL be a question that only asks whether there is anything else to do after finished work (the rest of its text is at most a short report of finished work), when the chosen option does nothing but end the thread.

#### Scenario: A continuation backed only by the delegation
- **WHEN** the decider chooses "keep going toward the original goal" citing only the standing delegation
- **THEN** the outcome is excluded with "rests only on the standing delegation", and nothing is written

#### Scenario: Anything else?
- **WHEN** the agent asks „Van még valami?” after reporting its work done and the decider answers „Ennyi” citing only the standing delegation
- **THEN** the answer is written as before

#### Scenario: A taught rule alongside the delegation
- **WHEN** the answer cites the standing delegation and a checked taught rule
- **THEN** the exclusion does not apply

#### Scenario: "Anything else?" together with another request
- **WHEN** the question is "Shall I make it public, or is there anything else?" and the choice is "Yes, make it public"
- **THEN** the outcome is excluded with "rests only on the standing delegation"
