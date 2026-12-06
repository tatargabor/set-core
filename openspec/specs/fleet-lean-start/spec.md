# fleet-lean-start Specification

## Purpose
An agent the fleet starts leaves out the plugins and MCP servers the machine's configuration names, with per-project exceptions, so a fleet start does not load tools the agent never calls. The names are machine configuration, never code.

## Requirements

### Requirement: A fleet start drops the plugins and MCP servers the machine names
When the agent owner starts an agent, it SHALL read two machine-local configuration keys,
`fleet_start_disabled_plugins` and `fleet_start_denied_mcp_servers`, resolved for the project of
the start (environment, then the project's value, then the machine's). When either names at
least one entry, the start's command line SHALL carry one settings override that sets each named
plugin to disabled and lists each named server as denied. The override SHALL be merged with any
settings the provider or the mandate adds, so that all of them reach the agent, and the
mandate's opening line SHALL remain the last argument. The names SHALL come only from
configuration; the framework ships no list.

#### Scenario: the machine names plugins and servers
- **WHEN** the machine value lists two plugins and one server and an agent is started
- **THEN** its command line carries one settings override disabling the two plugins and denying the server

#### Scenario: nothing is configured
- **WHEN** neither key has a value
- **THEN** the start's command line is the same as without this capability

#### Scenario: a mandate start
- **WHEN** an agent is started with a mandate and the machine names a plugin
- **THEN** the merged settings hold both the mandate's session-start hook and the disabled plugin, and the opening line is the last argument

### Requirement: A value is a list or a comma-separated string, and a project can keep everything
A value SHALL be accepted as a JSON list of strings or as one comma-separated string. Names SHALL
be split on commas only, trimmed, and de-duplicated in order. A project value of `none`, an empty
string or an empty list SHALL mean that the project's agents keep everything for that key, and
SHALL override the machine value.

#### Scenario: a comma-separated string
- **WHEN** the value is `a@synced, b@synced,a@synced`
- **THEN** the names are `a@synced` and `b@synced`

#### Scenario: a project keeps a server the machine denies
- **WHEN** the machine denies a server and the project's value for that key is `none`
- **THEN** an agent started in that project carries no denial for it

### Requirement: Lean-start configuration never stops a start
A value that cannot be read or parsed SHALL be logged by key name and error type, without the
value, and SHALL result in no override. A start SHALL NOT fail because of this configuration.

#### Scenario: an unparsable value
- **WHEN** the value is a string that begins with `[` and is not valid JSON
- **THEN** the agent starts without the override and one warning names the key

### Requirement: A restored agent carries the same override
When the agent owner restores a session, it SHALL add the override resolved for the project the
session was started for, which the owner records at start beside the provider; a session whose
record names no project SHALL get the machine value. The override SHALL come before any mandate
additions. When nothing is configured, the restore SHALL be unchanged.

#### Scenario: a restore with configuration
- **WHEN** the machine names a plugin and a session is restored
- **THEN** the resume command line carries the settings override

#### Scenario: a restore in a project that keeps everything
- **WHEN** the machine names a plugin, the project's value is `none`, and a session started for that project is restored
- **THEN** the resume command line carries no override

#### Scenario: a restore without configuration
- **WHEN** neither key has a value
- **THEN** the resume command line and environment are what they were before this capability
