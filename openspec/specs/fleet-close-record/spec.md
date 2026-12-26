# fleet-close-record Specification

## Purpose
TBD - created by archiving change fleet-close-record. Update Purpose after archive.

## Requirements

### Requirement: Every close writes a closing record at the moment of the close

Every path that ends a mandate (`agent-done`, `desk-quiet`, `work-idle`, `stopped`, `replaced`,
`ended`) and the idle-close sweep SHALL build a closing record before the agent is stopped, or, for
`ended`, at the moment the mandate is ended. The record SHALL hold `focus`, `report`, `requests` and
`open_work`. Each field SHALL be either a measured value or an explicit `unmeasured` marker with a
reason. A field SHALL never be empty or omitted. Building the record SHALL never refuse or delay the
close past each source's timeout: a source that does not answer in time SHALL yield `unmeasured`.

#### Scenario: A desk closes when it is quiet
- **WHEN** a desk mandate is ended `desk-quiet` after it answered both requests it held, and its seat had declared a focus
- **THEN** the closing record holds that focus sentence, the two answer timestamps as the report, and `requests` with 2 held and 2 answered

#### Scenario: The bus registry cannot be read
- **WHEN** a mandate is ended and the registry read times out
- **THEN** the close goes ahead, and `focus` is `unmeasured` with the reason `registry-unreadable`

#### Scenario: The agent declared no focus
- **WHEN** the agent's seat never declared a focus
- **THEN** `focus` is `unmeasured` with the reason `no-focus-declared`, and no focus is derived from the label or the directory

### Requirement: Open work is copied only from a declared scope

`open_work` SHALL hold an OpenSpec change name and its count of unticked tasks only when the
mandate's declared scope names that change. Otherwise it SHALL be `unmeasured` with the reason
`not-declared`.

#### Scenario: The scope names a change
- **WHEN** a work mandate's scope names change `x`, and `x` has 3 of 10 tasks unticked at the close
- **THEN** `open_work` holds `x` and 3

#### Scenario: The scope names no change
- **WHEN** the scope holds only paths
- **THEN** `open_work` is `unmeasured` with the reason `not-declared`

### Requirement: An ended mandate names its measured cause

When a mandate is ended `ended` because its agent is gone, the closing record SHALL hold a `cause`.
The cause is `owner-restart` when the agent owner service started after the agent did, and within
the grace window before the end. It is `scope-exited`, carrying the unit's systemd `Result` as it
is, when the agent's scope unit is still loaded and no longer active: the unit alone cannot tell a
stop from outside from an exit of its own, so neither is named. It is `owner-reaped`, carrying the
exit code or signal and description the agent owner collected via `waitpid`, when the transient scope
has already unloaded and the owner recorded a reap for that unit after the agent started (and after
it was last seen alive). When none of these can be measured, the cause is `unmeasured`. The cause
SHALL never be left blank or guessed.

It is `memory-kill`, naming the killer and the time, when the system's journal says that the agent's
own unit was killed because memory ran out, after the agent started and after it was last seen alive.
A kill by the kernel takes one process, which need not be the agent, so an owner restart outranks it
and the screen words it as a process of the agent. The unit is the one the agent runs in, which keeps its first name through a rename. The fleet screen SHALL
show such a close with that reason and mark the closes control.

#### Scenario: The system killed the agent for memory
- **WHEN** the journal names the agent's unit in a systemd-oomd kill, and the end is noticed 5 minutes later
- **THEN** the cause is `memory-kill`, and the closes control says how many agents were killed because memory ran out

#### Scenario: A kill the agent survived
- **WHEN** the kernel killed one process of the agent's scope, and the agent was seen alive after that
- **THEN** that kill is not named as the cause

#### Scenario: The owner reaped a clean self-exit after the transient scope unloaded
- **WHEN** the agent exited cleanly (`status=0`), the agent owner reaped it and recorded the exit, and systemd unloaded its transient scope before the mandate ended
- **THEN** the closing record's `cause` is `owner-reaped` with `code: 0` and description `exited cleanly` rather than `cause-unmeasured`

#### Scenario: The owner was restarted
- **WHEN** the owner service started at T, and three mandates whose agents started before T are ended within the grace window after T
- **THEN** each of the three records has cause `owner-restart`

#### Scenario: The scope is still loaded
- **WHEN** no owner restart explains the end, and the agent's scope is loaded and inactive with `Result=signal`
- **THEN** the cause is `scope-exited` with result `signal`

#### Scenario: Nothing about the end can be read
- **WHEN** the owner's start time and the scope's unit state both cannot be read
- **THEN** the cause is `unmeasured`

### Requirement: An agent with no mandate still leaves a record

When an agent that carries no mandate leaves the fleet listing, and its scope is measured gone, the
fleet SHALL write a closing record keyed on its session id. The record holds the label, project,
session id, cause and focus, and it is kept outside the mandate store. The cause is measured as for an
ended mandate, with the time the fleet first saw the agent standing in for its start; a close the fleet
was asked for (a stop, the idle sweep) names that request as its cause. An agent absent from one
listing but measured alive, or unmeasurable, SHALL get no record.

#### Scenario: An operator-started agent dies with the owner
- **WHEN** an agent with no mandate, with a session id, is killed by an owner restart
- **THEN** a closing record with its session id, label, project and cause `owner-restart` exists, whatever state the roster file is in

#### Scenario: A gap in one listing
- **WHEN** the agent is missing from one listing but its scope is measured active
- **THEN** no closing record is written

### Requirement: The fleet screen lists closes until the owner dismisses them

The fleet screen SHALL list every closing record that has not been dismissed and is within the
30-day retention, newest first, with the flagged records shown before the unflagged ones. A
dismissal SHALL be stored server-side, so every screen sees it. Each row SHALL offer a resume action
when the session's transcript exists at read time. Resumability SHALL never be stored.

#### Scenario: The owner arrives in the morning
- **WHEN** 108 closes happened overnight and none is dismissed
- **THEN** the list shows all 108, the flagged ones first, each with its focus, report and request status

#### Scenario: A transcript is gone
- **WHEN** a closing record's session transcript no longer exists
- **THEN** the row is shown without a resume action, and says that the session cannot be resumed

#### Scenario: Dismissed on one screen
- **WHEN** the owner dismisses a record on one browser
- **THEN** another browser no longer lists it

### Requirement: A close that cut work or left a requester unanswered is flagged

A closing record SHALL be flagged when it holds a request that got no answer: one still `resolving`,
`open` or `held`, or one that `failed`. A request its asker `withdrew` does not flag it. It SHALL also be
flagged when its reason is `ended`, `stopped`, `work-idle` or `idle-close`, or when the agent had no
mandate. An `agent-done` record with a report, a `desk-quiet` record with every request answered, and
a `replaced` record SHALL NOT be flagged on their reason alone.

#### Scenario: A desk closed with a request still open
- **WHEN** a desk is ended `desk-quiet` while one of its held requests is not `answered`
- **THEN** its record is flagged as leaving a requester without a linked reply

#### Scenario: A request that failed
- **WHEN** a desk is ended `desk-quiet` and the one request it held is `failed`
- **THEN** its record is flagged as leaving a requester without a linked reply; had the asker withdrawn it instead, it would not be

#### Scenario: A clean done
- **WHEN** a work agent ends `agent-done` with a done line and its one request answered
- **THEN** its record is not flagged

### Requirement: Closing records are never logged

The closing record holds the operator's and the agents' words. It SHALL be stored only in owner-only
files under the per-user state directory, and log lines about it SHALL carry ids and classes only.

#### Scenario: A close is logged
- **WHEN** a mandate is ended with a closing record whose focus names a client
- **THEN** the log line holds the mandate id, the reason and the flag, and none of the record's text
