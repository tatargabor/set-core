## ADDED Requirements

### Requirement: A parked fleet work agent that missed a bus entry is woken once
The fleet SHALL type one line into a live agent when all of these hold. The fleet started the agent and holds its terminal. It holds a `work` mandate and has a bus seat. It is at a free prompt (`quiet`, runtime `idle` or `shell`). It has not moved for at least 30 minutes. No human input has reached it for 10 minutes. Another writer has a file in one of the seat's rooms whose modification time is after the agent parked and at least 10 minutes old. The fleet SHALL NOT wake the same session again for the same or an older write, and SHALL NOT wake it twice within 60 minutes. A terminal where automatic answers are switched off SHALL be left alone. A typing failure SHALL record nothing, so the next pass retries.

#### Scenario: The overnight miss
- **WHEN** a work agent parked six hours ago, and a broadcast entry from another seat was written in one of its rooms 5.4 hours ago
- **THEN** the next pass SHALL type one line into the agent's terminal naming that room, and record the write so that the following pass does not wake it again

#### Scenario: A desk, an interactive session, a busy agent
- **WHEN** the row holds a `desk` mandate, holds no mandate, was not started by the fleet, or is running a tool
- **THEN** nothing SHALL be typed

#### Scenario: The bus's own wake goes first
- **WHEN** the foreign write is less than 10 minutes old
- **THEN** nothing SHALL be typed in this pass

#### Scenario: Its own writes are not missed mail
- **WHEN** the only write after the park is by the agent's own seat
- **THEN** nothing SHALL be typed

### Requirement: The wake reads names and times, never entry text
The pass SHALL read only the seat's room membership and the names and modification times of channel files. The typed line, the log lines and the state file SHALL carry room names, session ids and times, and SHALL NOT carry any text from an entry.

#### Scenario: A secret in an entry body
- **WHEN** a channel file in one of the rooms contains a body line
- **THEN** that text SHALL NOT appear in the typed line, the log or the state file

### Requirement: The wake can be switched off and run on demand
The local config key `fleet_parked_wake` set to `off` SHALL switch the pass off. `POST /api/fleet/parked-wake-round` SHALL run one pass and return each considered row's outcome, as label, short session id and outcome only.

#### Scenario: Switched off
- **WHEN** `fleet_parked_wake` is `off`
- **THEN** the round SHALL return `enabled: false` and type nothing
