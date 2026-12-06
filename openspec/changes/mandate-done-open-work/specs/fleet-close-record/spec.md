## ADDED Requirements

### Requirement: A close with unticked tasks is flagged
A closing record whose open work was measured and shows at least one unticked task SHALL be
flagged as `open-work`, whatever its reason, in addition to any other flag it carries. A record
whose open work is unmeasured SHALL NOT be flagged for it. The closes panel SHALL name the flag
in words.

#### Scenario: An agent-done close with tasks left
- **WHEN** a record has the reason `agent-done` and its open work shows two unticked tasks
- **THEN** it is flagged `open-work` and counted in the header's flagged number

#### Scenario: Open work that was not measured
- **WHEN** a record's open work is unmeasured
- **THEN** it carries no `open-work` flag

#### Scenario: A clean done with every task ticked
- **WHEN** a record has the reason `agent-done`, a report, and open work with no unticked task
- **THEN** it is not flagged
