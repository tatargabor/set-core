# repo-sync Specification

## Purpose

TBD - created by archiving change repo-sync. Update Purpose after archive.

## Requirements

### Requirement: A sync never touches uncommitted work
`set-sync` SHALL NOT pull into a checkout whose uncommitted or untracked paths are also changed by
the incoming commits, SHALL NOT merge into a checkout with a non-empty index, and SHALL NOT stash,
rebase, reset or push. A skipped checkout SHALL be named with its reason.

#### Scenario: Dirty file overlaps upstream
- **WHEN** a checkout is behind and a locally modified file is changed by the incoming commits
- **THEN** the checkout is not pulled and the report names the file

#### Scenario: Staged index on a diverged checkout
- **WHEN** a checkout has diverged and its index has staged changes
- **THEN** no merge is made and the report says the index is staged

### Requirement: Diverged checkouts are merged or left untouched
A diverged checkout that passes the safety checks SHALL be merged with a merge commit; a merge
that conflicts SHALL be aborted so the checkout is exactly as before, and reported.

#### Scenario: Conflicting merge
- **WHEN** the merge of a diverged checkout conflicts
- **THEN** the merge is aborted, HEAD is unchanged, and the report names the conflict

### Requirement: Allowlisted repositories missing locally are cloned
`set-sync` SHALL clone every non-archived repository that matches `sync.allow`, matches no
`sync.ignore` pattern, and has no local checkout with that remote. With no allowlist it SHALL clone
nothing and say so. A repository whose target directory already exists SHALL be reported, not
cloned.

#### Scenario: Per-site repository not on the allowlist
- **WHEN** an upstream repository matches no allow pattern
- **THEN** it is neither cloned nor listed as missing

#### Scenario: Directory name taken
- **WHEN** the target directory exists and holds another remote
- **THEN** nothing is cloned and the collision is reported

### Requirement: Redeploy proves hand-authored files untouched
After syncing, `set-sync` SHALL run `set-project init` in every registered project with commits in
the last `sync.active_days` days, and SHALL report a failure if `.claude/settings.json`,
`CLAUDE.md` or a git hook script changed during it.

#### Scenario: Deploy changes a hand-authored file
- **WHEN** a project's `CLAUDE.md` hash differs after `set-project init`
- **THEN** the report marks that project failed and the exit code is 1

### Requirement: Dry run changes nothing
`set-sync --dry-run` SHALL fetch and report the plan, and SHALL NOT pull, merge, clone or deploy.

#### Scenario: Dry run on a behind checkout
- **WHEN** `--dry-run` meets a checkout that is behind
- **THEN** it reports "would fast-forward" and HEAD is unchanged

### Requirement: A stale dashboard is restarted, the agent owner only flagged
After a run, `set-sync` SHALL restart `set-web.service` when it started before set-core's HEAD
commit and verify it is active again, and SHALL only report a stale `set-agent-owner.service`
with the `set-fleet-owner-restart` path, never restart it (owner, 2026-12-22).

#### Scenario: Both services stale
- **WHEN** both user services started before set-core's HEAD commit
- **THEN** set-web is restarted and the agent owner is reported, not restarted

### Requirement: set-core's own hooks may be merged into settings
A redeploy that only ADDS `set-hook-*` entries to `.claude/settings.json` SHALL pass; a removed
or edited entry, another changed key, or an added non-set-core hook SHALL fail.

#### Scenario: Project hook removed
- **WHEN** `.claude/settings.json` loses a project's own hook during the redeploy
- **THEN** the project is reported failed
