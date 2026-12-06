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
commands of the calling session that are still running. When the declared change has unticked
tasks, or another command of the session is still running, the step SHALL refuse with exit
code 3: it SHALL print how many tasks are unticked and of which change, with at most five of
them, or how many commands are still running, and that a partial result is reported with
`--partial`; it SHALL NOT post to the requester, end the mandate or stop the label. When the
open work cannot be measured (no change declared, the change not found, no working directory),
or the session's process cannot be found, the step SHALL say what was not measured and go on;
it SHALL NOT report unmeasured work as none.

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

### Requirement: A partial result is reported without ending the mandate
`set-fleet-mandate done --partial "<what is left>"` SHALL be accepted from the same agents as
the done step. It SHALL post the line to the requester marked as a partial result, always as a
waking entry, SHALL keep the line and its time on the mandate, and SHALL NOT end the mandate or
stop the label. If the post fails, nothing SHALL be kept, and the failure SHALL be printed. An
empty line SHALL be refused.

#### Scenario: A milestone is reached
- **WHEN** a work agent runs `set-fleet-mandate done --partial "the first screen is released; three are left"`
- **THEN** the requester seat receives the line marked partial, the mandate stays open with the line kept on it, and the agent's session goes on

#### Scenario: The post fails
- **WHEN** the partial line does not reach the requester
- **THEN** the step exits 1, prints why, and keeps nothing on the mandate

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
