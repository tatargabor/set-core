## ADDED Requirements

### Requirement: An undecided question of a worker is read from its lead's conversation
When the decider finds no answer to any question of an agent's call, and the agent was started by one that is running in the same project, the decider SHALL read the same question once more from the starter's conversation, read-only and without interrupting it. An answer SHALL count only when it quotes, checked, a line the person typed in that conversation (a compaction's summary is the model's), and the reading itself calls the question decided by it; the rules and exclusions of the first reading SHALL hold as well. An answer found there SHALL name the lead it came from. A question marked for the person SHALL NOT be read there, and neither SHALL a starter that is switched off for automatic answers. When the starter cannot be read or does not settle it, the question SHALL go on as an undecided one.

#### Scenario: The person told the lead
- **WHEN** a worker asks "A or B?", and the person told the agent that started it to take A
- **THEN** the worker gets A, with the lead named as the source

#### Scenario: Nobody decided it yet
- **WHEN** neither conversation settles the question
- **THEN** it goes to the person

#### Scenario: The lead has an opinion
- **WHEN** the starter's conversation or files suggest an answer, and the person never said it there
- **THEN** it goes to the person

#### Scenario: The lead works in another project
- **WHEN** the starter runs in another repository
- **THEN** its conversation is not read

#### Scenario: A desk
- **WHEN** the asking agent is a desk
- **THEN** no other conversation is read
