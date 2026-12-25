# disk-scan-guard Specification

## Purpose
TBD - created by archiving change disk-scan-guard. Update Purpose after archive.

## Requirements

### Requirement: A search of the whole disk is refused before it runs

`set-hook-disk-scan` SHALL deny a `find`, `fd`, `du` or recursive `grep`/`rg` whose start path is `/`, a home folder,
`/home`, `/usr`, `/var`, `/data` or a mount point, including inside `bash -c` or a heredoc a shell reads, and the
Claude Code `Grep` and `Glob` tools pointed there. A named folder below `/home`, `/usr`, `/var` or `/data` SHALL be
allowed. The refusal SHALL name the ways out. A grep PATTERN or other text that reads like one of those paths SHALL
NOT be refused.

#### Scenario: Refused and allowed
- **WHEN** a session runs `find / -name initdb`
- **THEN** it is denied, while `find /usr/lib/postgresql -name initdb` and `grep -rn /usr src/` run

### Requirement: The guard never grants permission

On a call it does not refuse the hook SHALL print nothing, in both protocols.

#### Scenario: An ordinary agy command
- **WHEN** `agy` asks about `git status`
- **THEN** the hook prints nothing and agy's own permission check decides

### Requirement: Deployed for both runtimes

`set-deploy-hooks` SHALL wire the hook on `PreToolUse` for `Bash` and `Grep|Glob`, and `install.sh` SHALL add it to
`agy`'s machine-wide hooks file for `run_command` where `agy` is installed.

#### Scenario: A deploy
- **WHEN** a project is deployed
- **THEN** its settings hold the hook for both matchers
