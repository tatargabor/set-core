## ADDED Requirements

### Requirement: A prompt with no open call in the lead log is parked too
The `permission-park` probe SHALL also treat as parked a live fleet agent whose state is `waiting` and whose runtime record says it waits for a permission, from the time of the record stamp, with the same bound and notices.

#### Scenario: A background subagent asks
- **WHEN** a lead has had no open call and its record has said `permission prompt` for longer than the bound
- **THEN** one notice is sent as for any parked call
