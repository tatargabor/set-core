## ADDED Requirements

### Requirement: A repository declares, the framework deletes
The framework SHALL read cleanup groups from `<repo>/set/disk-cleanup.yaml` and from the
machine-local overlay of that project, and SHALL be the only party that deletes. A group with an
invalid field SHALL be dropped and reported.

#### Scenario: Invalid group
- **WHEN** a group lacks `older_than_days` and its tier is `ask`
- **THEN** it selects nothing and `set-disk validate` exits non-zero naming it

### Requirement: A committed manifest is limited
A committed manifest MUST NOT run a command, and MUST NOT name a path outside its repository or a
`~/.cache/<dir>/`. Every pattern SHALL have two fixed directories outside the repository.

#### Scenario: Command in a committed manifest
- **WHEN** a committed group declares `list:`
- **THEN** the group is refused

### Requirement: A failed check keeps the path
A candidate SHALL be kept when it is pinned, held by a process or container mount, written within
the group's age (any file inside), cited (when `cited`), among the `keep_newest`, a symlink, a
mount, a git checkout or holding one, holding tracked files, containing the repository or the home
directory, or belonging to another registered project; and when any of these cannot be told.

#### Scenario: Citation search fails
- **WHEN** a repository cannot be searched
- **THEN** every candidate of a `cited` group is kept

### Requirement: Apply re-checks at delete time
`set-disk apply` SHALL recompute the group's selection and delete only the requested paths that are
in it. A `look` group MUST NOT be deletable.

#### Scenario: Written after the scan
- **WHEN** a selected folder is written between scan and apply
- **THEN** it is skipped

### Requirement: Visible health
`set-doctor` SHALL warn for a registered project whose manifest does not load, and SHALL say
nothing for a project without one.

#### Scenario: Broken manifest
- **WHEN** a manifest is not valid YAML
- **THEN** the project gets a `disk` warning naming `set-disk validate`
