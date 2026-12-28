## IN SCOPE
- The kinds of work, their candidates with effort, and their limits
- The layers and the order they are read in
- Resolving a kind to one provider, model and effort on this machine
- The `set-route` command

## OUT OF SCOPE
- Provider declarations and credentials (`agent-provider-config`)
- Choosing by price or remaining quota
- Editing routes in the dashboard

## ADDED Requirements

### Requirement: Every kind of work has one route
The system SHALL ship a baseline that names each kind of work, says in one sentence what it is for, and gives an ordered list of candidates, each a provider, a model and an effort. The kinds SHALL include `coordinate`, `read`, `bulk`, `fix`, `hard`, `review`, `verdict` and `subagent`.

#### Scenario: A fresh machine has routes
- **WHEN** neither the machine nor the project has a routing file
- **THEN** every kind resolves from the shipped baseline

#### Scenario: Effort is part of the route
- **WHEN** a candidate names an effort
- **THEN** the resolved launch carries it, as an argument for a Claude model and as the catalogue's effort variant for an `agy` model

### Requirement: Layers override the baseline
The system SHALL read routes from, strongest first: the start itself, the machine's section for the project, the project's committed file, the machine file, the baseline. A layer SHALL replace a kind's candidate list whole and leave the kinds it does not name untouched.

#### Scenario: Another developer changes one kind
- **WHEN** a machine file names only `coordinate`
- **THEN** `coordinate` comes from the machine file and every other kind from the baseline

#### Scenario: A project is more specific than the machine
- **WHEN** the machine file and the project's file both name `fix`
- **THEN** the project's list is used, unless the machine file has a section for that project that names `fix`

### Requirement: A route falls to what the machine has
Resolution SHALL take the first candidate that is available on this machine and allowed by the limits, and SHALL report each skipped candidate with its reason. When none remains it SHALL fail and name the kind; it SHALL NOT choose a model the route does not list.

#### Scenario: A machine without agy
- **WHEN** the first candidate is on `agy` and `agy` is not installed
- **THEN** the next candidate is used and the answer says that `agy` is not installed

#### Scenario: Nothing is available
- **WHEN** no candidate of a kind is available
- **THEN** the command exits non-zero and names every candidate with its reason

### Requirement: A limit cannot be loosened silently
The system SHALL keep limits apart from preferences and SHALL ship `verdict` and `review` limited to Anthropic models. It SHALL ship a `customer-data` limit allowing Anthropic and Google (`anthropic/*`, `agy/*`, `gemini/*`) while excluding GLM/z.ai and unapproved providers, applied to any kind when the caller says the work holds customer data. Any layer MAY tighten a limit. Only the machine file MAY loosen one, and only with a written reason. A project file that loosens a limit, or a machine file that does so without a reason, SHALL be refused with the file and the kind named.

#### Scenario: A verdict asked for on Neon
- **WHEN** a layer puts `agy/gemini-4-neon@high` first for `verdict` and no limit is loosened
- **THEN** that candidate is skipped with the limit as its reason

#### Scenario: Customer data in bulk reading
- **WHEN** `read` is resolved for customer data and its first candidate is on `glm` (while `agy` and `anthropic` follow)
- **THEN** the `glm` candidate is skipped with the customer-data limit as its reason and `agy` is allowed

#### Scenario: A loosened limit is visible
- **WHEN** the machine file loosens a limit with a reason
- **THEN** `set-route show` prints the limit, the file and the reason

### Requirement: A broken routing file is reported, not skipped
When a routing file cannot be read, or names a kind, provider or effort set-core does not know, or a model the machine's declared provider does not list, the system SHALL fail and name the file and the entry. It SHALL NOT fall back to a weaker layer. A provider set-core knows and this machine has not set up is a skipped candidate, because a committed file is read on other developers' machines too.

#### Scenario: A mistyped model
- **WHEN** a routing file names a model the provider's catalogue does not have
- **THEN** resolution fails and names the file, the kind and the model

### Requirement: The answer says where it came from
`set-route` SHALL offer `show`, `resolve <kind>`, `explain <kind>`, `set <kind> <candidates>` and `check`. `show` and `resolve` SHALL offer JSON. Every answer SHALL name the layer that decided it. `set` SHALL write the machine file unless another layer is asked for, and keep the rest of the file. `check` SHALL list older settings that still decide a route.

#### Scenario: Asking why
- **WHEN** the developer runs `set-route explain coordinate`
- **THEN** it prints each layer that names the kind, the one that won, and the skipped candidates

#### Scenario: An older key still decides
- **WHEN** `bulk_model.provider` is set and no routing file names `read` or `bulk`
- **THEN** the key is followed, and `check` names it with the command that replaces it
