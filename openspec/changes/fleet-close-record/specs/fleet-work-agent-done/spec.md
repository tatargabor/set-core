## MODIFIED Requirements

### Requirement: A work agent can end itself with a done step

`set-fleet-mandate done "<line>"` SHALL be accepted only from an agent whose mandate is open, of kind
`work`, and whose requester is recorded. In that order, it SHALL post the line to the requester seat on
the bus, mark the mandate ended with the reason `agent-done` and with a closing record whose `report` is
the done line, and stop the agent's own label through the fleet's stop route. If the post fails, nothing
SHALL be ended or stopped, and the failure SHALL be printed.

When one of the agent's own seats has already written an entry addressed to the requester at or after the
mandate was declared, the line SHALL be posted as a quiet closer (delivered, waking nobody). The decision
SHALL read entry headers only, never a message body, and anything it cannot measure SHALL keep the line
waking.

#### Scenario: The work is over
- **WHEN** an agent-requested `work` agent runs `set-fleet-mandate done "answered the three questions"`
- **THEN** the requester seat receives the line, the mandate is ended with reason `agent-done` and a closing record whose report is that line, the agent's label is stopped, and the roster still lists the session as resumable

#### Scenario: The agent already reported to the requester
- **WHEN** the agent's own seat sent an entry addressed to the requester after the mandate was declared, then runs the done step
- **THEN** the done line is delivered with the quiet flag and does not wake the requester

#### Scenario: Nothing was addressed to the requester yet
- **WHEN** the agent's seats only broadcast, addressed someone else, named the requester only in a `re:` reference, or addressed it before the mandate began, or the bus store cannot be read
- **THEN** the done line is sent waking, as before

#### Scenario: No mandate, or not a work mandate
- **WHEN** the done step is run by an agent with no mandate, a `desk` mandate, or a mandate without a requester
- **THEN** it is refused with the reason, and nothing is posted, ended or stopped

#### Scenario: The bus cannot be reached
- **WHEN** the post to the requester fails
- **THEN** the mandate stays open, the agent keeps running, and the failure is printed
