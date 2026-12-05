## IN SCOPE
- A machine-local capability map rendered into every generated project role rule
- Validation of the map in `set-project roles --check`

## OUT OF SCOPE
- Who writes entries (see `recall-candidates` for the accept path; hand edits are also fine)
- Any hook; the map reaches the agent as a loaded rule

## ADDED Requirements

### Requirement: Capability map comes from a machine-local file
The system SHALL read the capability map from `capabilities.yaml` in the set-core config directory (the directory that holds the role file and the registry). It SHALL never read the map from a repository, and set-core SHALL ship only an empty example. Each entry SHALL carry `need` (what the work needs) and `use` (the tool to reach for). An entry MAY also carry `how` (the invocation or the owner-only steps), `keywords` (match terms for the handback guard) and `projects` (registry names the entry is limited to). A missing file SHALL mean an empty map, and an unreadable or invalid file SHALL be reported, never silently treated as empty.

#### Scenario: no map file
- **WHEN** `capabilities.yaml` does not exist
- **THEN** the generated rules contain no capability section and `set-project roles --check` reports the map as absent, not as an error

#### Scenario: invalid entry
- **WHEN** an entry lacks `need` or `use`
- **THEN** `set-project roles --check` exits non-zero naming the entry's index and the missing key

### Requirement: Every generated role rule carries the capability map
`set-project roles` SHALL render every applicable entry into each project's generated `.claude/rules/project-role.md` under one section. The section SHALL tell the agent to use the listed tool before handing the step to the owner. An entry with `projects` SHALL be rendered only into those projects. The section SHALL be rendered for an archived project too, because an archived project can still be read.

#### Scenario: map reaches a project that never used the tool
- **WHEN** the map has the entry "signing in to a test account → the login tool" and project P has never mentioned that tool
- **THEN** P's regenerated role rule contains that entry under the capability section

#### Scenario: scoped entry
- **WHEN** an entry has `projects: [A]`
- **THEN** A's rule contains it and B's rule does not

### Requirement: A public repository's rule does not name a private project through the map
When rendering into a public repository, the system SHALL apply the role rule's existing visibility discipline to the entry's `projects` scope. A private project's name SHALL NOT be printed. The entry's `need`, `use` and `how` text is the operator's own and SHALL be rendered as written.

#### Scenario: public tree, private owner project
- **WHEN** an entry's `use` text names a tool and the generated file is for a public repository
- **THEN** the entry is rendered, and the file still carries the existing "name only public projects in anything committed here" line
