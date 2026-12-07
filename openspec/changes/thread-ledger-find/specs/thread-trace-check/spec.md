## IN SCOPE
- Reading a candidate's or a thread's trace by script
- Which observations close a thread, and which are only hints
- What an unreadable trace does
- When the check runs

## OUT OF SCOPE
- A model deciding that work is done
- Closing by the owner (`drop`, in `thread-ledger`)
- Traces in systems outside the project's repository (an issue tracker, a deployment)

## ADDED Requirements

### Requirement: A trace is read by a script
For every open candidate that carries trace text (a record the finder stored; a thread a source
collects is closed and reopened by its source alone), the check SHALL look for: an
OpenSpec change name of the project; a task number of such a change; a bug id matching the
project's register; a file path inside the project. It SHALL then read, without a model: whether
the change is archived; whether its tasks, or the named task, are ticked; the register entry's
state line; whether a commit after the thread's `first_seen` has the change name or the bug id
as a whole word in its subject; whether the file exists. The result SHALL be stored on the
thread as one of `closed`, `still-open`, `hint`, `no-trace` or `unreadable`, with the
observation.

#### Scenario: A named task that is now ticked
- **WHEN** a candidate's trace names task 5.2 of a change and that task is ticked
- **THEN** the trace result is `closed` with "task 5.2 ticked"

#### Scenario: A register entry still open
- **WHEN** a candidate's trace names a bug id whose state line says open
- **THEN** the trace result is `still-open`

#### Scenario: No checkable trace
- **WHEN** a candidate's trace text names no change, task, bug id or file
- **THEN** the trace result is `no-trace`

### Requirement: Only a specific trace closes a thread
A thread SHALL be closed `by-trace` only on: the named change archived; every task of the named
change ticked; the named task ticked; the named register entry's state fixed or closed; a commit
after `first_seen` whose subject contains, as a whole word, a bug id the readable register has
no entry for. An existing file, a commit that names a change, or a commit that matches any
other word of the trace, SHALL be stored as `hint` and SHALL NOT close the thread. "Every task
ticked" SHALL count every checkbox line of the task list, numbered or not. A number in the
trace SHALL be read as a task number only when the word `task` or `tasks` stands before it. A
change name without a hyphen SHALL be recognised only inside backticks, so an ordinary word of
the trace is not read as a change. A thread without a usable `first_seen` SHALL get no commit
reading.

The REFERENCE TIME of a record SHALL be the end of the session it came from when the record
carries it, and `first_seen` otherwise; wherever this capability says "after `first_seen`" it
means after the reference time. A named change that is archived SHALL close the thread only
when the archive's date is a later day than the reference time; an archive of the same day or
an earlier one SHALL be a hint. A register state SHALL count as fixed or closed only when its
first word is exactly that and the text near it does not take it back (partially, reverted,
reopened, pending, not yet). A task number that the task list holds twice SHALL count as ticked
only when every such line is ticked. A task list in the trace that goes on with a number the
check cannot read (a range, an unknown separator) SHALL make the result `unreadable`. A token
SHALL be read as a bug id only when it equals an entry of the register in any letter case, or
has the letter prefix of one; such a token that the register mentions anywhere outside an entry
heading SHALL be `unreadable`, not absent. The closing record SHALL say which observation closed it.

When a trace names more than one thing, or one thing gives more than one reading, the thread
SHALL close only when at least one closing observation was read and NO named thing reads
`still-open` or `unreadable`. A named task that is unticked, a register entry whose state is
open, and a named change that is not archived and has an unticked task while the trace names no
task of it, each read `still-open`. A commit naming a change or a bug id therefore SHALL NOT
close a thread whose change or register entry still reads open.

#### Scenario: A file that exists
- **WHEN** a candidate's trace names a file and the file exists
- **THEN** the trace result is `hint` and the candidate stays open

#### Scenario: A commit naming the bug id
- **WHEN** a commit made after the candidate was first seen has the candidate's bug id in its subject
- **THEN** the candidate is closed `by-trace` naming that commit

#### Scenario: A commit names a bug the register still calls open
- **WHEN** a later commit subject has the candidate's bug id and the register entry's state line says open
- **THEN** the trace result is `still-open` and the candidate stays open

#### Scenario: One named thing closed, another still open
- **WHEN** a trace names a ticked task and a register entry whose state says open
- **THEN** the candidate stays open

#### Scenario: A commit naming an active change
- **WHEN** a later commit subject has the name of a change that is not archived
- **THEN** the trace result is `hint` at most and the candidate stays open

#### Scenario: An unticked checkbox without a number
- **WHEN** a named change's task list has every numbered task ticked and one unnumbered checkbox unticked
- **THEN** the trace result is `still-open`

#### Scenario: A number that is not a task
- **WHEN** a trace names a change and says "adds 5.2 s latency", and task 5.2 of that change is ticked while another task is open
- **THEN** the trace result is `still-open`

#### Scenario: Work finished between the session and the night it was read
- **WHEN** a candidate's session ended three days ago, its named change was archived the day after, and the finder stored the candidate tonight
- **THEN** the next scan closes it `by-trace`

#### Scenario: A change archived the same day the work was last seen open
- **WHEN** a candidate's named change carries an archive date equal to the day of its reference time
- **THEN** the trace result is `hint` and the candidate stays open

#### Scenario: A task list with a sentence-final dot
- **WHEN** a trace says "tasks 5.2 and 5.3." and task 5.2 is ticked while 5.3 is open
- **THEN** the trace result is `still-open`

#### Scenario: A word that only looks like a bug id
- **WHEN** a trace mentions `utf-8` and a later commit subject contains `utf-8`
- **THEN** the candidate is not closed

#### Scenario: A commit matching a common word
- **WHEN** a candidate's trace is "relay fix" and a later commit subject contains "relay"
- **THEN** the candidate stays open

### Requirement: A trace that cannot be read leaves the thread open
When the trace names a bug id and the register file is missing or does not match the declared
shape, when a git call the reading needs fails or times out, or when the change directory cannot
be read, the result SHALL be `unreadable` with a reason, and the thread SHALL stay open. A
project without a register SHALL NOT make a trace that names no bug id unreadable. A trace that was `closed` on an earlier check and reads
`still-open` now SHALL reopen the thread.

#### Scenario: A register in another format
- **WHEN** a project's register has no state line under the entry's heading
- **THEN** the trace result is `unreadable: shape-not-recognised` and the candidate stays open

#### Scenario: A task unticked again
- **WHEN** a task that closed a thread is open again on a later check
- **THEN** the thread reopens

### Requirement: The check runs on every scan
`set-threads scan` SHALL run the trace check for every open candidate and every open thread with
trace text, for each project it scans, and SHALL report per project how many were closed, still
open, hints, without a trace and unreadable.

#### Scenario: A candidate finished the next day
- **WHEN** a candidate was stored at night and its named change is archived the next morning
- **THEN** the next hourly scan closes it `by-trace`
