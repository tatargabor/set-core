## IN SCOPE
- Snapshotting the sessions the agent owner holds, keyed by each session's current id
- Refusing a restart while a held session is busy, unless forced
- Restarting the owner from outside its own process group, so a held session can ask for it
- Restoring exactly the snapshot, once per project, through the existing restore route
- Waking every restored session with one continue line once it is at an idle prompt
- A per-session report, readable after the caller itself was restarted

## OUT OF SCOPE
- Restoring sessions the owner did not hold at snapshot time
- Telling held sessions to wrap up before the restart (the busy refusal covers it)
- Any change to the restore route, the owner service or the typing path
- Waking sessions that run in a terminal the framework does not hold

## ADDED Requirements

### Requirement: The snapshot names each held session by its current conversation

The tool SHALL list the agents the owner holds and record, for each, its label, pid, working directory, project and the session id the native session record of that pid names NOW. When no native record exists for the pid, it SHALL fall back to the session the agent was started to resume. A held agent for which neither id is known, or whose directory maps to no registered project, SHALL be listed in the snapshot as not restorable, with the reason.

#### Scenario: A session that was cleared after its start is snapshotted as the new conversation

- **WHEN** a held agent was started to resume session A and its native record now names session B
- **THEN** the snapshot records B for that agent, not A

#### Scenario: An agent with no known session is reported, not dropped

- **WHEN** a held agent has neither a native record nor a resumed session
- **THEN** the snapshot lists it as not restorable with that reason, and the restart plan says it will not come back

### Requirement: A busy held session blocks the restart unless forced

The tool SHALL refuse to restart when any held session other than the caller has a native record status that is neither `idle` nor `shell`. It SHALL name each busy session and exit non-zero without touching the owner. The caller's own session (`CLAUDE_PID`) SHALL NOT count as busy: it is running the command and has asked for the restart that ends it. With `--force` it SHALL proceed and say which busy sessions it interrupts. `--dry-run` SHALL print the snapshot and the plan and SHALL NOT restart, restore or type anything.

#### Scenario: A busy session refuses the restart

- **WHEN** one held session is `busy` and the tool runs without `--force`
- **THEN** it exits non-zero naming that session, and the owner is not restarted

#### Scenario: The caller does not block its own restart

- **WHEN** the only session not at a prompt is the caller's own
- **THEN** the restart proceeds without `--force`

#### Scenario: A dry run changes nothing

- **WHEN** the tool runs with `--dry-run`
- **THEN** it prints the snapshot and plan, and no restart, restore or keystroke happens

### Requirement: The restart runs outside the owner, and the snapshot is restored once

After the snapshot, the tool SHALL write the snapshot to a durable file and hand the remaining steps to a transient user unit that is not a child of the owner, so that the restart cannot end the steps that follow it. That unit SHALL restart the owner, wait for its health check, and then call the restore route ONCE per project with exactly the snapshot's keys for that project.

#### Scenario: The caller is itself a held session

- **WHEN** the tool is run from inside a session the owner holds
- **THEN** the restart, the restore and the wake-up still complete after that session ends, and their result is in the report

#### Scenario: Only the snapshot's keys are restored

- **WHEN** a project's recorded list holds more entries than the snapshot names for it
- **THEN** the restore request carries only the snapshot's keys, and nothing else from that list is started

### Requirement: Each restored session is woken once, at an idle prompt

For every entry the restore reports as `started`, the tool SHALL wait, up to a bounded time, until the native record of the started pid reports `idle` or `shell`. It SHALL then type exactly one continue line into that agent's terminal through the owner, followed by Enter. The line SHALL say that the restart is done, to continue any open work from the session's own record, and otherwise to stay idle without replying. A session that does not reach an idle prompt in time SHALL NOT be typed into.

#### Scenario: A restored session at an idle prompt is woken

- **WHEN** a restored session's record reports `idle`
- **THEN** one continue line and Enter are written to its terminal, and its outcome is `woken`

#### Scenario: A session that never goes idle is left alone

- **WHEN** a restored session's record does not report `idle` or `shell` within the bound
- **THEN** nothing is typed into it, and its outcome is `not-idle-in-time`

### Requirement: The report states every snapshotted session's outcome

The tool SHALL write one outcome per snapshotted session to a durable report: `woken`, `not-idle-in-time`, or `not-started` with the restore's reason (or the snapshot's reason for an unrestorable agent). `--status` SHALL print the latest report. A run in which any outcome is not `woken` SHALL be reported as partial.

#### Scenario: A partial restart reads as partial

- **WHEN** one session is `woken` and another is `not-started`
- **THEN** the report lists both outcomes and marks the run partial
