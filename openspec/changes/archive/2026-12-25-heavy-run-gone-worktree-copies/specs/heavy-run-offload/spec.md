## ADDED Requirements

### Requirement: A removed worktree's copy leaves the host
The runner SHALL record the source tree of each copy it syncs, other than a project's own checkout.
Before a run on a host, and before the free-space check, it SHALL remove the recorded copies there
whose source tree no longer exists on this machine, with their prepare marks. A copy with a changed
or untracked file whose content the main repository does not have SHALL be kept, and the runner
SHALL say so once. A copy that cannot be checked SHALL be left for a later run, and a copy a run
is using SHALL NOT be removed.

#### Scenario: The worktree was removed
- **WHEN** a recorded tree is gone and the repository has all content of the copy's changed files
- **THEN** the copy and its prepare mark are removed from the host before the next run there

#### Scenario: The copy is the only trace
- **WHEN** the copy of a gone tree holds content the repository does not have
- **THEN** the copy stays and the run names it
