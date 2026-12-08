## MODIFIED Requirements

### Requirement: A project leaves the machine only by its own opt-in and platform
A run SHALL be offloaded only when the project's machine-local configuration sets
`heavy_runs.offload` to true, and only to a host whose `platform` is in the project's
`heavy_runs.platforms` (default: this machine's platform only). The project is the repository's
registered name; else the registered name of the main checkout a worktree belongs to; else the
registered project the tree declares in its own `.git/config` (`set-core.heavy-project`); else the
registered project with the same origin; else its top-level directory name. Only the local git
config is read for the declaration, which no clone carries, and a name that is not registered is
ignored. Hosts and project rules SHALL live in machine-local configuration and SHALL NOT be read
from the repository's content.

#### Scenario: not opted in
- **WHEN** a project has no `heavy_runs.offload` setting
- **THEN** its runs never leave this machine

#### Scenario: platform mismatch
- **WHEN** a project opted in but declares only `linux`, and the only host is `darwin`
- **THEN** the run is not offloaded

#### Scenario: a release extract declares its source
- **WHEN** a fresh unregistered repository sets `set-core.heavy-project` to an opted-in project
- **THEN** it runs under that project's platforms and prepare

#### Scenario: a clone carries no declaration
- **WHEN** a tree with a declaration is cloned
- **THEN** the clone does not name that project through it

## ADDED Requirements

### Requirement: A built tree's copy leaves the host with its run
A tree that carries the declaration and is neither a registered checkout nor a worktree of one
SHALL have its synced copy and prepare mark removed from the host when its run ends, whether the
run passed, failed or was stopped. Runs of one tree share the copy and the last one out removes it.
A failed removal, or a runner killed before it, SHALL leave a record on this machine, and the next
run to that host SHALL remove the copy; the failure is named on stderr. No image SHALL be built from
a built tree's content. A registered project's copies SHALL be kept.

#### Scenario: the run fails
- **WHEN** a built tree's run on a host exits non-zero
- **THEN** its copy is removed from the host

#### Scenario: two runs of one tree
- **WHEN** one of two concurrent runs of a built tree ends
- **THEN** the copy stays until the other ends

### Requirement: A sync leaves what the host installed
A sync SHALL NOT delete an install directory (`node_modules`, `.venv`) the host's copy ignores and
the local tree does not hold. Every other path the tree does not hold is deleted as before.

#### Scenario: the tree has no dependencies locally
- **WHEN** the host's copy holds a prepared `node_modules` and the local tree has none
- **THEN** the next sync leaves it in place and still deletes a tracked file the tree dropped

### Requirement: The gate's default forms tell a suite or a build from a single check
The built-in patterns SHALL cover a package manager's `test`, `check`, `coverage`, `lint`,
`typecheck` and `build` scripts with flags before or after `run`, `tsc` as a command, and
`next build`. They SHALL allow `check:<name>` and `node --test` naming one to three test files and
no glob, directory or coverage option. A refusal of a build SHALL say that built files are not
copied back and how to build here.

#### Scenario: one test file
- **WHEN** the machine prefers a host and an agent runs `node --test src/a.test.ts`
- **THEN** the call runs unchanged

#### Scenario: a build
- **WHEN** an agent runs `npm run build` directly
- **THEN** it is refused, and the refusal says the built files are not copied back
