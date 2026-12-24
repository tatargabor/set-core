## IN SCOPE
- One payload describing projects, live agents with their mandates, and the relations between them
- Counting agents with no mandate and engagements that are waiting or failed
- Reporting a source that could not be read

## OUT OF SCOPE
- Acting on agents from the map (start, stop, instruct stay where they are)
- History: the map shows what is live or open now
- Showing the text of any request, reply or session
- Agents on other machines

## ADDED Requirements

### Requirement: The map payload carries projects, agents and three kinds of relation
The framework SHALL serve one payload containing project groups, each live agent with its label, state and mandate, and relations of three kinds: `engagement` (asker to desk, with state and age), `started` (requester to started agent, marked as a claim), and `flow` (a declared relation between two projects). A project with no live agent and no open engagement SHALL be listed without being expanded.

#### Scenario: An agent with a mandate
- **WHEN** the map is requested while an agent with a mandate is live
- **THEN** the payload contains that agent in its project group with the mandate's kind and goal

#### Scenario: An open engagement
- **WHEN** an engagement is open between an asker and a desk
- **THEN** the payload contains an `engagement` relation between those two agents with the state `open` and its age

#### Scenario: An idle project
- **WHEN** a registered project has no live agent and no open engagement
- **THEN** it appears as a collapsed group

### Requirement: A missing mandate and an unanswered engagement are counted where the reader stands
The counts of live agents with no mandate and of engagements that are waiting or failed SHALL be shown on the control that opens the connections, so a closed panel does not hide them. What the open panel draws is defined by the capability `fleet-work-view`.

#### Scenario: The panel is closed
- **WHEN** one agent has no mandate and one engagement is waiting while the panel is not open
- **THEN** the control that opens it shows both counts

#### Scenario: The counts could not be read
- **WHEN** the read of the counts fails
- **THEN** the control says they are unread and shows no number

### Requirement: A source that could not be read is reported and not drawn as empty
When the bus, the mandate store or the role file cannot be read, the payload SHALL say which, and the control SHALL show that its counts rest on something unmeasured.

#### Scenario: The bus is unreachable
- **WHEN** the map is requested while the bus store cannot be read
- **THEN** the payload marks engagement states as unmeasured and the control says so

#### Scenario: No role file
- **WHEN** no role file exists on the machine
- **THEN** the map shows no declared flows and states that none are declared
