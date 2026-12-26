# disk-scan-guard Specification

## Purpose
TBD - created by archiving change disk-scan-guard. Update Purpose after archive.

## Requirements

### Requirement: A search of the whole disk is refused before it runs

`set-hook-disk-scan` SHALL deny a `find`, `fd`, `du` or recursive `grep`/`rg` whose start path is `/`, a home folder,
`/home`, `/usr`, `/var`, `/data` or a mount point, including inside `bash -c` or a heredoc a shell reads, the Claude Code
`Grep` and `Glob` tools pointed there (including relative `.` or omitted path when `cwd` is itself a refused root), and
`agy` native search tools (`find_by_name`, `find`, `grep_search`, `grep`, `glob`, `search_directory`) pointed there. A
named folder below `/home`, `/usr`, `/var` or `/data` SHALL be allowed. The refusal SHALL name the ways out. A grep
PATTERN or other text that reads like one of those paths SHALL NOT be refused.

#### Scenario: Refused and allowed
- **WHEN** a session runs `find / -name initdb`
- **THEN** it is denied, while `find /usr/lib/postgresql -name initdb` and `grep -rn /usr src/` run

#### Scenario: Root working directory, redirects, bare wildcard, and `$PWD`
- **WHEN** a session's `cwd` is `/home/u` (or after `cd /`) and it runs `grep -r x 2>/dev/null`, `du -sh *`, `find $PWD -name x`, or `echo | grep -r x`
- **THEN** each is denied, while `grep -rn x src 2>/dev/null` and piped `ps aux | rg node` run

### Requirement: The guard never grants permission

On a call it does not refuse the hook SHALL print nothing, in both protocols.

#### Scenario: An ordinary agy command
- **WHEN** `agy` asks about `git status`
- **THEN** the hook prints nothing and agy's own permission check decides

### Requirement: Deployed for both runtimes

`set-deploy-hooks` SHALL wire the hook on `PreToolUse` for `Bash` and `Grep|Glob`, and `install.sh` SHALL add it to
`agy`'s machine-wide hooks file for `run_command` and `agy` native search tools
(`run_command|find_by_name|find|grep_search|grep|glob|search_directory`) where `agy` is installed.

#### Scenario: A deploy
- **WHEN** a project is deployed
- **THEN** its settings hold the hook for both matchers

### Requirement: Headless decider forks carry no unguarded search tool

Headless auto-answer decider forks that run with `disableAllHooks: true` SHALL restrict `--tools` to `Read` (excluding
`Grep` and `Glob`) so they retain `permissions.deny` and project/user rules without an unguarded disk-walk tool.

#### Scenario: Auto-answer fork argv
- **WHEN** the auto-answer decider builds its fork or fallback command line
- **THEN** `--tools` is `Read`, `--setting-sources` is omitted, and `disableAllHooks` stays true
