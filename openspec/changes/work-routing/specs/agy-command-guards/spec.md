## IN SCOPE
- The guards that run before and after a shell command in an `agy` session
- What happens when a guard cannot run

## OUT OF SCOPE
- `agy`'s native file and search tools (B-424)
- Defence against a model that hides a command on purpose
- The content of each guard's own rules

## ADDED Requirements

### Requirement: A command in agy passes the same guards as in Claude
Before an `agy` session runs a shell command, the system SHALL check it with the checkout guard, the heavy-run guard, the leak-scan guard the project wired for Claude and, where the AI+ devkit is installed, its irreversible-command guard. It SHALL run the existing guards and SHALL NOT keep a second copy of their rules. A refusal SHALL reach the model with the guard's own reason.

#### Scenario: A commit that would carry another session's work
- **WHEN** an `agy` session runs `git commit` without paths while another session's files are staged
- **THEN** the command is refused with the checkout guard's reason

#### Scenario: Skipping the git hooks
- **WHEN** an `agy` session runs a commit with `--no-verify` and the devkit is installed
- **THEN** the command is refused

#### Scenario: An ordinary command
- **WHEN** no guard objects
- **THEN** the hook prints nothing, so that `agy`'s own permission check still applies

### Requirement: A question becomes a refusal
Where a guard would ask the person in Claude, the `agy` hook SHALL refuse and say that the owner has to run or allow the command.

#### Scenario: A force push
- **WHEN** an `agy` session runs a force push that the guard asks about in Claude
- **THEN** it is refused and the reason names the owner's decision

### Requirement: The checkout guard knows the session's own work in agy
The hook SHALL pass the guard the `agy` conversation's id and SHALL run it after a command too, so that a session's own staged files are not taken for somebody else's.

#### Scenario: Its own staged file
- **WHEN** an `agy` session stages a file and then commits it by path
- **THEN** the commit is allowed

### Requirement: A guard that cannot run does not stop work silently
When a guard is missing, crashes or exceeds its time, the command SHALL run, and the failure SHALL be logged and reported to the session once for each kind of failure. A guard whose configuration cannot be read counts as one that cannot run.

#### Scenario: A guard crashes
- **WHEN** one guard exits with an unexpected error
- **THEN** the other guards still decide, and the session is told once which guard did not run
