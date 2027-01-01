## ADDED Requirements

### Requirement: A requester is told once when its worker stops with the mandate open
The fleet SHALL type one line into the requester's terminal when a worker it started holds an open `work` mandate, is at a free prompt (`quiet`, runtime `idle` or `shell`), and has not moved for 20 minutes, or for 60 minutes when it declared what it waits for or has a command running other than its inbox watch. For an `agy` worker, whose row does not say it, a running command SHALL be read from its process. The line SHALL name every such worker of that requester with its label, its silence in minutes, whether a command still runs, and its mandate id. The fleet SHALL NOT tell the requester again about the same stop, and SHALL tell it about a later one. The pass SHALL NOT stop, end or type into the worker.

#### Scenario: The worker that went silent
- **WHEN** a worker with an open mandate has been still for 164 minutes at a free prompt and its requester is idle
- **THEN** the next pass SHALL type one line into the requester's terminal that names the worker, and the pass after it SHALL type nothing

#### Scenario: A person had typed into the worker
- **WHEN** the mandate records that an operator took the worker over
- **THEN** the requester SHALL still be told

#### Scenario: A command still runs
- **WHEN** the worker has been still for 50 minutes and has a command running
- **THEN** nothing SHALL be typed yet, and after 60 minutes the line SHALL say that a command still runs

### Requirement: A requester that cannot be told now is told at a later pass
The line SHALL be typed only into a live requester that the fleet holds, at a free prompt, without human input for 10 minutes, and whose automatic answers are not switched off. Otherwise, and when the typing fails, nothing SHALL be recorded, so that a later pass tells it.

#### Scenario: A busy requester
- **WHEN** the requester is in the middle of a turn
- **THEN** nothing SHALL be typed in this pass, and the line SHALL be typed in the first pass that finds it free

### Requirement: A requester is told once when its worker never started
The fleet SHALL type one line into the requester's terminal when a worker it started holds an open `work` mandate and has stood at its runtime's folder-trust question for 60 seconds or more. The line SHALL name the worker and its mandate id, SHALL give the reason the automatic approval refused it when there is one, and SHALL say that only the owner answers the question. It SHALL be typed once per process of that worker, and it SHALL NOT keep a later stop of the same worker from being told. The line SHALL NOT hold a file name out of the worktree. The pass SHALL NOT answer the question.

#### Scenario: The automatic approval refused the folder
- **WHEN** a worker stands at the folder-trust question because its worktree holds a config file the main checkout does not, and its requester is idle
- **THEN** the next pass SHALL type one line that names the worker and that reason, and the pass after it SHALL type nothing

#### Scenario: The automatic approval may still come
- **WHEN** the worker's process started 20 seconds ago
- **THEN** nothing SHALL be typed yet

### Requirement: The notice carries names and times only
The typed line, the log and the state file SHALL hold labels, ids, times and the automatic approval's own reason, and SHALL NOT hold text from a session or a bus entry. Local config `fleet_silent_worker_notice` = `off` SHALL switch the pass off. `POST /api/fleet/silent-worker-round` SHALL run one pass and return label and outcome per worker.

#### Scenario: Switched off
- **WHEN** `fleet_silent_worker_notice` is `off`
- **THEN** the round SHALL return `enabled: false` and type nothing
