## ADDED Requirements

### Requirement: A fleet agent parked on a permission prompt wakes the seat that started it
The system SHALL ship a `permission-park` probe. A live fleet agent is parked when its log has one
outstanding non-question tool call (`state` `working`), the runtime's own record says `waiting`,
and the call has been outstanding at least a bound (default 600 s,
`watchdog.permission_park.bound_s`). For each parked call the probe SHALL send exactly one notice
naming the agent, its project, the pending call and the minutes waited: an addressed bus FACT to
the agent's requester seat (`parent.seat`) when the bus reports that seat `live`, otherwise a
one-way notification through the owner's question relay. A later reading of the same call MUST NOT
send again; a new parked call of the same session MUST. A parked call for which neither notice was
delivered MUST be reported as a `warn` finding whose evidence carries no command text.

#### Scenario: The requester is live
- **WHEN** a fleet agent started by a live seat has waited 26 hours on a permission prompt for a Bash call
- **THEN** that seat receives one addressed FACT naming the agent, the pending command and the minutes, and no finding is recorded

#### Scenario: The requester is gone
- **WHEN** the agent's requester seat is reported `gone`, or the agent has no recorded requester
- **THEN** the notice goes through the owner's question relay instead

#### Scenario: The same call on the next tick
- **WHEN** the probe runs again while the same call is still parked
- **THEN** nothing is sent

#### Scenario: Nobody can be told
- **WHEN** the requester is not live and the question relay is off or refuses the notification
- **THEN** a `warn` finding `permission-park` is recorded for that session, without the command text

#### Scenario: A question or a running call
- **WHEN** the outstanding call is a question tool, the runtime status is not `waiting`, or the call is younger than the bound
- **THEN** the probe sends nothing and records nothing
