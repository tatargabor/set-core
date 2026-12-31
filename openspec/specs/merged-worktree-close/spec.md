# merged-worktree-close Specification

## Purpose
TBD - created by archiving change merged-worktree-close. Update Purpose after archive.

## Requirements

### Requirement: A merged worktree is removed without anybody remembering it
The framework SHALL offer an hourly sweep over every registered project that removes each linked
worktree whose work is in the default branch, and a command that applies the same judgement to one
worktree. The branch MUST NOT be deleted.

#### Scenario: A lane merged an hour ago
- **WHEN** a clean worktree has a commit of its own, HEAD is contained in the default branch, and nothing was written in it for an hour
- **THEN** the sweep removes the worktree and the branch still exists

#### Scenario: Merged by rebase
- **WHEN** every commit ahead of the default branch on a named branch has an equivalent there
- **THEN** the worktree counts as merged

#### Scenario: Merged only on this machine
- **WHEN** the repository has a remote default branch and the work is only in the local one
- **THEN** the worktree is kept as unmerged

### Requirement: A worktree in use or kept on purpose stays
A worktree SHALL be kept when it is the main checkout, locked, pinned, named by a user systemd
unit, held by a process or container mount, named by an open mandate, dirty, in the middle of a git
operation, or recently active; and when any of these cannot be told.

#### Scenario: A new worktree
- **WHEN** a worktree has no commit of its own and was active within 24 hours
- **THEN** it is kept as recent

#### Scenario: A stopped service's tree
- **WHEN** a user systemd unit names a merged, clean worktree and no process runs in it
- **THEN** it is kept

#### Scenario: Containers cannot be read
- **WHEN** what running containers mount is unknown
- **THEN** nothing is removed

### Requirement: Nothing useful goes with the tree
Before removal, ignored files that no command rebuilds SHALL be moved to a kept folder with a
record of the old path, the branch and the commit. A folder marked by `CACHEDIR.TAG` counts as
rebuildable. When the move fails, the worktree SHALL stay and hold its files.

#### Scenario: Build output and a recording
- **WHEN** a merged worktree holds a cargo `target/` and an ignored recording
- **THEN** the recording is in the kept folder and the worktree is gone

#### Scenario: A checkout inside the tree
- **WHEN** an ignored folder of the worktree holds another git checkout
- **THEN** the worktree is kept

#### Scenario: Two runs at once
- **WHEN** a second removing run starts while one is at work
- **THEN** the second removes nothing

#### Scenario: A file written during the close
- **WHEN** an ignored file appears between the check and the removal
- **THEN** the worktree is kept with all its files

### Requirement: The dry run tells the truth
Without `--apply` the sweep MUST change nothing and SHALL report a worktree as removable only when
every check of the real run passes, the one on its ignored files included.

#### Scenario: Files that cannot be moved
- **WHEN** a worktree's ignored files are over the cross-device limit
- **THEN** the dry run lists it as kept, with that reason
