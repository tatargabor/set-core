## IN SCOPE
- What the done step measures before it ends anything, and the partial report.

## OUT OF SCOPE
- Starting a successor for an order that was left open.
- How the fleet stops a session (timing, grace), and a stop that waits for an idle turn.
- Work the step cannot see: in-process subagents, and the open work of a mandate that declares no change.

## ADDED Requirements

### Requirement: The done step refuses while measurable work is open
Before it posts, ends or stops anything, `set-fleet-mandate done "<line>"` SHALL measure the
open work of its mandate with the same measurement the closing record uses, and the other
commands still running under the calling session's process (its descendants, not the step's own
ancestors, and not the framework's own inbox waiter, which is meant to live as long as the
session; the waiter is left out only when it is the whole command, never when it runs beside
other work in one command). When the declared change has unticked tasks, or another command of the session is
still running, the step SHALL refuse with exit code 3: it SHALL print how many tasks are
unticked and of which change, with at most five of them, or how many commands are still
running and each one's pid and the start of the command the agent itself ran, and that a partial result is reported
with `--partial`; it SHALL NOT post to the requester, end the mandate or stop the label. When
the open work cannot be measured because nothing is declared to measure (no change declared,
the change not found, no working directory), or the session's process cannot be found, the step
SHALL say what was not measured and go on. When a measurement FAILS, the step SHALL refuse with
exit code 3 and say what could not be measured; it SHALL NOT report unmeasured work as none. A
failed measurement is: any other reason or an error of the open-work measurement, a declared
change name that is not a plain folder name, a tasks file that is there and cannot be read,
and a session process that was found while its commands could not be counted (a process tree
past the step's bounds, a failed read). A change name that is empty or holds a path separator
or a `..` segment SHALL never be read as a path. A partial line is kept on the
mandate in the machine-local store only; it SHALL NOT be shown on a panel or written into a
closing record.

#### Scenario: Tasks are still unticked
- **WHEN** a work agent whose mandate declares a change with one unticked task runs the done step
- **THEN** the step exits 3, names the change and the task, the requester receives nothing, the mandate stays open and the label is not stopped

#### Scenario: Every task is ticked
- **WHEN** the declared change has no unticked task and no other command of the session is running
- **THEN** the step posts, ends the mandate `agent-done` and stops the label, as before

#### Scenario: A background command is still running
- **WHEN** another command the session started is still running when the done step is called
- **THEN** the step exits 3 and says how many commands are running, and nothing is posted, ended or stopped

#### Scenario: No change declared
- **WHEN** the mandate declares no change
- **THEN** the step says that open work was not measured because no change is declared, and goes on to post, end and stop

#### Scenario: The session's process is not found
- **WHEN** the step cannot find the process of the calling session
- **THEN** it says that background work was not measured, and the task measurement decides alone

#### Scenario: The measurement itself fails
- **WHEN** the open-work measurement raises or answers an unmeasured reason other than no change, no working directory or change not found
- **THEN** the step exits 3, says open work could not be measured, and nothing is posted, ended or stopped

#### Scenario: The session's inbox waiter is running
- **WHEN** the only other command under the session is the framework's inbox waiter
- **THEN** it is not counted and the step goes on

#### Scenario: The waiter runs beside other work in one command
- **WHEN** a command of the session starts other work and the inbox waiter together
- **THEN** it is counted as a running command

#### Scenario: A change name that is not a folder name
- **WHEN** the mandate declares a change whose name holds a path separator or a `..` segment
- **THEN** the step exits 3 and says open work could not be measured, no file is read through that name, and nothing is posted, ended or stopped

#### Scenario: The tasks file is there and cannot be read
- **WHEN** the declared change's tasks file exists and reading it fails
- **THEN** the step exits 3 and says open work could not be measured, and nothing is posted, ended or stopped

#### Scenario: The session's commands cannot be counted
- **WHEN** the session's process is found and its process tree is past the step's bounds or cannot be read
- **THEN** the step exits 3 and says background work could not be measured, and nothing is posted, ended or stopped

#### Scenario: The refusal shows the agent's own command
- **WHEN** the step refuses for a running command
- **THEN** each listed command is the text the agent ran, cut to a bounded length, not the shell wrapper around it

### Requirement: A partial result is reported without ending the mandate
`set-fleet-mandate done --partial "<what is left>"` SHALL be accepted from the same agents as
the done step. It SHALL post the line to the requester marked as a partial result, always as a
waking entry, SHALL keep the line and its time on the mandate, and SHALL NOT end the mandate or
stop the label. If the post fails, nothing SHALL be kept, and the failure SHALL be printed. If
the post went out and the line cannot be kept, the step SHALL say so and SHALL NOT fail. An
empty line SHALL be refused.

#### Scenario: A milestone is reached
- **WHEN** a work agent runs `set-fleet-mandate done --partial "the first screen is released; three are left"`
- **THEN** the requester seat receives the line marked partial, the mandate stays open with the line kept on it, and the agent's session goes on

#### Scenario: The post fails
- **WHEN** the partial line does not reach the requester
- **THEN** the step exits 1, prints why, and keeps nothing on the mandate

#### Scenario: The line cannot be kept after the post
- **WHEN** the partial line reached the requester and the mandate store cannot be written or the mandate has ended
- **THEN** the step says the line was not kept and why, does not say the mandate stays open, and exits 0

#### Scenario: An empty line
- **WHEN** the agent runs the partial form with an empty line
- **THEN** the step refuses and posts nothing

## MODIFIED Requirements

### Requirement: The agent is told how to end

The mandate delivered at session start SHALL, for an open `work` mandate with a requester, include one
instruction: when the WHOLE order is done and no background work of the session is running, answer the
requester, then run the done step; for a partial result, report it with the partial form, which keeps
the session open.

#### Scenario: A started work agent reads its mandate
- **WHEN** an agent-requested `work` agent starts or resumes
- **THEN** its delivered mandate contains the done-step instruction with the partial form named, and a person-started agent's does not
