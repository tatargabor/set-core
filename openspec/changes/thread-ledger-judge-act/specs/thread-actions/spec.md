## IN SCOPE
- Continue: starting an agent on a thread through the fleet
- Hand over: a batched request to another project
- The states these put a thread in, and how it comes back
- Where the actions are offered
- The rule that nothing starts without a person

## OUT OF SCOPE
- Drop and Later (defined in `thread-ledger`)
- Starting agents automatically or on a schedule
- Acting on a thread from Discord

## ADDED Requirements

### Requirement: Continue starts an agent with the thread as its mandate
Continue on an open thread SHALL start an agent through the fleet's start path in the thread's
project, with a mandate whose goal is the thread's ask (its title when it has no ask) and whose
`done_when` is the thread's closing trace when it has one. The start prompt SHALL name the
origin: the handoff id as a `/handoff <id>` instruction for a handoff thread, the change name
for a change thread, and the session id with the quote for a found thread. The thread SHALL
become `in-progress` carrying the mandate id.

#### Scenario: Continuing a handoff nobody took up
- **WHEN** the owner chooses Continue on a thread whose source is `handoff`
- **THEN** an agent starts in that project with a mandate carrying the thread's ask
- **AND** its first prompt tells it to load that handoff by id

#### Scenario: Continuing a found thread with a trace
- **WHEN** the owner chooses Continue on a found thread whose trace names an open task
- **THEN** the mandate's `done_when` names that task

### Requirement: A continued thread returns when its agent ends without a trace
While a thread is `in-progress` it SHALL NOT be pushed to the now card or the Discord post. When
its mandate ends and the trace check has not closed the thread, the thread SHALL return to
`open` with a note naming the ended mandate and its end reason. The end of a mandate SHALL NOT
by itself close a thread.

#### Scenario: The agent reports done and the task is still open
- **WHEN** a thread's mandate ends with reason `agent-done` and the thread's named task is unticked
- **THEN** the thread is `open` again with the note that an agent ended on it

#### Scenario: The agent finishes and the change is archived
- **WHEN** a thread's mandate ends and the next scan finds the thread's change archived
- **THEN** the thread is closed `by-trace`

### Requirement: Hand over sends a batched request to another project
Hand over SHALL send the thread's ask to a project the owner names, as a batched request through
the fleet's ask path, and SHALL record the engagement id on the thread, which becomes
`handed-over`. The thread SHALL return to `open` when the engagement fails, when it is answered,
or after `threads.handover_days` (default 7) without an answer, with a note saying which. An
answer SHALL NOT close the thread.

#### Scenario: The other project answers
- **WHEN** a handed-over thread's engagement is answered
- **THEN** the thread is `open` again with the note "answered" and a pointer to the engagement

#### Scenario: Nobody answers
- **WHEN** seven days pass with the engagement still unanswered
- **THEN** the thread is `open` again with the note "no answer in 7 days"

### Requirement: The actions are offered on the fleet panel and the command line
Every open thread row on the fleet threads panel SHALL offer Continue, Hand over, Drop and
Later. `set-threads continue <id>` and `set-threads handover <id> <project>` SHALL do the same
from a shell. Candidates and rejected records SHALL NOT offer Continue or Hand over.

#### Scenario: A candidate row
- **WHEN** the owner opens the candidates group
- **THEN** its rows offer Drop only

### Requirement: Nothing starts without a person
No scan, find, judge or push run SHALL start an agent or send a request. Continue and Hand over
SHALL act only on an explicit choice made on the fleet panel, the now card or the command line,
once per choice. The action log SHALL carry the thread id, the action kind and the outcome, and
SHALL NOT carry the ask, the quote or the title.

#### Scenario: A night of runs
- **WHEN** the scan, the finder and the judge all run overnight
- **THEN** no agent was started and no request was sent by them

#### Scenario: The action log
- **WHEN** the owner continues a thread
- **THEN** the log line names the thread id, `continue` and the mandate id, and no text of the thread
