## IN SCOPE
- Fleet starts, desks, bulk readers and `set-verdict` following a route
- What a coordinator is told about its own role
- The routes a session gets at its start, on Claude and on `agy`
- Kind, model and effort in the fleet's work view and Connections

## OUT OF SCOPE
- Moving a running or resumed session to another provider
- Subagents inside a session as nodes of the graph
- The AI+ apply-cycle, which lives in its own repository

## ADDED Requirements

### Requirement: A fleet start follows a route
`set-fleet-start` and the start API SHALL accept a kind of work and take provider, model and effort from its route. An explicit provider or model SHALL win over the route. A desk SHALL start as `coordinate`. A start that names neither a kind nor a provider SHALL be `coordinate`; `set-fleet-start` SHALL refuse such a start when another agent asks for it, and name the kinds. A resumed or restored session SHALL keep its own provider.

#### Scenario: A desk starts on the coordinator's route
- **WHEN** the fleet starts a desk and `coordinate` resolves to `agy/gemini-4-neon@high`
- **THEN** the desk runs on that model

#### Scenario: A route that does not resolve
- **WHEN** the kind of a start has no available candidate
- **THEN** no process is created and the refusal names the kind

#### Scenario: A Claude session is restored
- **WHEN** a recorded Claude session is reopened after the coordinator's route moved to `agy`
- **THEN** it reopens on Claude

### Requirement: A coordinator knows its role
The `coordinate` route SHALL carry the coordinator's duties: what it does itself and which kinds it hands out. An agent started as `coordinate` SHALL receive them with its mandate, together with the resolved routes of the kinds it may hand out.

#### Scenario: A duty added on one machine
- **WHEN** the machine file adds a duty to `coordinate`
- **THEN** the next coordinator started on that machine receives the shipped duties and the added one

### Requirement: Background readers and verdicts follow their routes
The bulk readers SHALL use the `read` and `bulk` routes and `set-verdict` the `verdict` route. A background reader SHALL stop and name the route when it names a model that reader cannot run, and SHALL name the route's next candidate when a call fails for quota. `set-verdict` SHALL refuse a route that is not on Anthropic.

#### Scenario: The verdict's model is changed
- **WHEN** the machine file sets `verdict` to `anthropic/opus@high`
- **THEN** `set-verdict` runs on `opus` at `high` effort

### Requirement: A session is told this machine's routes
The deployed rule SHALL name the kinds and direct the agent to `set-route`, and SHALL NOT carry machine-specific models. At its start a Claude or `agy` session SHALL receive the resolved routes of its project in at most 25 lines. When they cannot be resolved it SHALL be told so.

#### Scenario: Two developers, one project
- **WHEN** two developers with different machine files open the same project
- **THEN** each session gets its own machine's routes and the committed rule is the same file

### Requirement: The fleet shows what each agent runs as
The fleet SHALL record an agent's kind and resolved route at its start, and the work view and Connections SHALL show the kind, model and effort. An agent whose running model differs from its recorded route SHALL be marked with both. An agent started before this record existed SHALL show its model and no kind.

#### Scenario: Who started whom, and as what
- **WHEN** a coordinator on Neon starts a worker as `hard`
- **THEN** Connections shows the link, and each end shows its kind, model and effort

#### Scenario: The model was changed in the window
- **WHEN** an agent started on `sonnet` is switched to `opus`
- **THEN** its row shows both and is marked
