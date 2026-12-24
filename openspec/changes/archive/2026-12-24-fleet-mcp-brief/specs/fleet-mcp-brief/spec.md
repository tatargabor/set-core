## IN SCOPE
- Three read-only MCP tools that answer about the whole fleet, short enough to be spoken from.

## OUT OF SCOPE
- Any write, any model call, any change to the existing tools, a dashboard view.

## ADDED Requirements

### Requirement: Fleet overview
The `fleet_overview` tool SHALL list every registered project that has a live agent session or an open wave board, each with what it works on in one line, its done, open and blocked counts, and its live sessions.

#### Scenario: A project with nothing open and nobody in it
- **WHEN** a registered project has no live session and no open board item
- **THEN** it is not listed

#### Scenario: More projects than fit
- **WHEN** the listing would exceed the answer limit
- **THEN** the most urgent projects are kept and the answer says how many were left out

### Requirement: One project by a loose name
The `fleet_project` tool SHALL match the given name against registered project names ignoring case and accents, accepting a part of the name and preferring an exact name, then a trailing part of it, and SHALL answer with the current wave, the items in progress with their note, the blocked items with their reason, the latest commit subjects and what waits for the owner.

#### Scenario: A part of the name with an accent
- **WHEN** the name is given as a part of a registered name, written with accents
- **THEN** that project is answered

#### Scenario: Several projects match
- **WHEN** more than one project matches at the same preference
- **THEN** the answer lists the candidates and reports on none of them

### Requirement: Everything that waits for the owner
The `fleet_waiting` tool SHALL list what waits for the owner over all projects, oldest first.

#### Scenario: Nothing waits
- **WHEN** no source holds an open item
- **THEN** the answer says that nothing waits

#### Scenario: A source cannot be read
- **WHEN** one source of waiting items fails
- **THEN** the answer names the unread source, so an empty list is not heard as "nothing waits"

### Requirement: Spoken-length, read-only and quick
Each of the three tools SHALL answer in at most 2,000 characters, SHALL write nothing and move no read cursor, SHALL call no model, and SHALL answer from local files and local read-only commands in about one second.

#### Scenario: Calling a tool changes nothing
- **WHEN** any of the three tools is called
- **THEN** no file is written and no bus entry is marked read

### Requirement: A failed read is named
Each of the three tools SHALL name a source it could not read — a board, the project registry, the live sessions or a source of the waiting queue — instead of answering as if it held nothing.

#### Scenario: A board that cannot be read
- **WHEN** a board file is not valid
- **THEN** every answer that would have used it names it
