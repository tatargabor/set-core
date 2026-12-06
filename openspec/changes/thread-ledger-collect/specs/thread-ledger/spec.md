## IN SCOPE
- Collecting unfinished work from structured sources by script: open changes, handoffs, closing records, ended mandates nobody continued, requests between projects, cut-off sessions
- The thread record, its identity, its states, and closing on evidence
- Where the ledger is kept, and what is never written
- The `set-threads` command: scan, list, status, drop, later, setup
- A count and a panel on the fleet screen

## OUT OF SCOPE
- Reading what a person said in a session with a model (`thread-ledger-find`)
- Merging duplicates, starting an agent on a thread, handing a thread to another project, the now card and Discord (`thread-ledger-judge-act`)
- A project's bug register as a source
- Recorded meetings and other machines (`thread-ledger-meetings-shared`)

## ADDED Requirements

### Requirement: A scan collects unfinished work from six sources
`set-threads scan` SHALL read every registered project that is not archived in the registry and
is not matched by `threads.skip`; a path registered under two names SHALL be read once. For each
project it SHALL produce a thread for:

- **change** — an OpenSpec change outside `openspec/changes/archive/` whose `tasks.md` has at
  least one open task and whose directory has had no commit on the project's default ref for
  `threads.stale_days` (default 14) days. Uncommitted changes in the directory SHALL count as
  activity now.
- **handoff** — a file in `.set/handoff/` older than `threads.handoff_days` (default 3) whose
  header line (`HANDOFF:` … `ID: <id>`) appears in no `user` or `attachment` record of any
  session of that project other than the sessions that wrote the file. A session that saw
  the header before it first wrote the file loaded the handoff and is not one of its writers.
  A handoff for which
  no writing session is known SHALL NOT be judged: it produces no thread and closes none.
  What a session wrote and saw SHALL stay known after the session store deletes its
  transcript.
- **close** — a fleet closing record that carries measured open work, that the owner has not
  dismissed, and whose session's transcript has not changed since the close (a resume).
- **mandate** — a work mandate that ended with a reason other than `agent-done`, between
  `threads.mandate_hours` (default 1) hours and 30 days ago, and was not continued. Continued
  means: a transcript of one of its sessions changed after the end, or a handoff one of its
  sessions wrote entered another session, or the fleet continued the mandate on a restored
  agent. The title SHALL name the agent's label, the end reason, the age and, when the closing
  record measured it, the open task count; it SHALL NOT copy the mandate's goal.
- **request** — an engagement that failed within `threads.request_days` (default 30), or that
  has been held for more than 7 days.
- **session** — a session of the project with two or more prompts whose `promptSource` is
  `typed` or `queued`, quiet for at least 24 hours and at most 30 days, whose last record is an
  unanswered tool call or an unanswered person prompt.

Sources listed in `threads.sources` SHALL be the only ones read when that setting is present.

#### Scenario: A change with open tasks and no recent commit
- **WHEN** a project has a change with 15 ticked tasks and 1 open task, and the last commit touching its directory is 20 days old
- **THEN** the scan produces one thread with source `change` naming the change and "15 of 16"

#### Scenario: A change with uncommitted work is not stale
- **WHEN** the last commit on a change is 20 days old and its `tasks.md` has uncommitted edits
- **THEN** the scan produces no thread for that change

#### Scenario: A handoff that only a directory listing mentioned
- **WHEN** a handoff file is 5 days old and another session's transcript contains its file name from an `ls` output but not its header line
- **THEN** the scan produces a thread with source `handoff`

#### Scenario: A handoff injected by a hook counts as taken up
- **WHEN** a handoff's header line appears in an `attachment` record of a later session that never called `Read` on the file
- **THEN** the scan produces no thread for that handoff

#### Scenario: The successor updates the handoff it loaded
- **WHEN** a later session loads a handoff and then edits the same file
- **THEN** the handoff counts as taken up and the scan produces no thread for it

#### Scenario: A handoff older than the session store
- **WHEN** a handoff file is 90 days old and no transcript of the session that wrote it was ever read
- **THEN** the scan produces no thread for it and closes none

#### Scenario: The writer's transcript is deleted later
- **WHEN** a handoff thread is open and the session store deletes the transcript of the session that wrote it
- **THEN** the thread stays open on the next scan

#### Scenario: A closed session that was resumed
- **WHEN** a closing record carries open work and its session's transcript changed an hour after the close
- **THEN** the scan produces no thread for that record

#### Scenario: An agent that ended by itself two hours ago
- **WHEN** a work mandate ended with reason `ended` two hours ago with one task unticked, its session has not changed since, and nobody took up the handoff it wrote
- **THEN** the scan produces one `mandate` thread naming the label, the reason and the one open task

#### Scenario: The work went on through a handoff
- **WHEN** such a mandate's session wrote a handoff whose header later entered another session
- **THEN** the scan produces no thread for the mandate

#### Scenario: An agent that reported done
- **WHEN** a work mandate ended with reason `agent-done`
- **THEN** the scan produces no `mandate` thread for it

#### Scenario: A headless run cut off inside a tool call
- **WHEN** a transcript ends inside a tool call and its prompts all have `promptSource` `sdk`
- **THEN** the scan produces no thread for it

#### Scenario: A person's session cut off two days ago
- **WHEN** a session with three typed prompts ended inside a tool call 2 days ago and has not grown since
- **THEN** the scan produces one thread with source `session`

### Requirement: A source that cannot be read says so
For every project and source the scan SHALL record one of `read`, `unreadable` with a reason from
a fixed set (`missing`, `not-a-repository`, `git-failed`, `shape-not-recognised`, `timeout`), or
`off`. A source that is `unreadable` SHALL NOT be reported as zero threads, SHALL NOT close any
thread, and SHALL NOT stop the scan. A transcript set in which no record carries a
`promptSource` field SHALL make the session source `unreadable` with `shape-not-recognised`.

#### Scenario: A project whose git call times out
- **WHEN** the git call that dates a project's changes times out
- **THEN** the change source for that project is `unreadable: timeout`
- **AND** the project's existing change threads stay open

#### Scenario: A transcript format without promptSource
- **WHEN** none of a project's transcripts carries a `promptSource` field
- **THEN** the session source reports `unreadable: shape-not-recognised` and no session count

### Requirement: A thread is one record with a stable identity
A thread SHALL carry: an id derived from its source, project and the source's own key; the
project; a title; the source; a pointer to the origin (a file path relative to the project, a
change name, a record id or a session id); a state; `first_seen` and `last_seen`. The states
SHALL be `open`, `later` (with a date), and `closed` (with a kind and its evidence or reason).
The same finding on a later scan SHALL update `last_seen` on the same thread and SHALL NOT
create a second one.

#### Scenario: The same stale change on two scans
- **WHEN** two scans a day apart both find the same stale change
- **THEN** the ledger holds one thread for it, with the first scan's `first_seen`

### Requirement: A thread closes on evidence and is never removed
When a scan reads a thread's source and the condition that produced the thread no longer holds,
the thread SHALL become `closed` with kind `by-trace` and a line saying what was observed (for
example: the change was archived, every task is ticked, a commit touched the change, the
handoff's header entered another session, the closing record was dismissed or resumed, the
session was continued, the request was answered, the session grew, the record is no longer in
the store). A thread that a read source neither found nor gave such a line for SHALL stay as it
is: a thread is never closed without an observation. `set-threads drop <id> --reason <text>` SHALL close a thread with kind
`dropped` and SHALL refuse an empty reason. `set-threads later <id> --until <date>` SHALL hide
the thread from the open list until that date. `--until` SHALL accept a `YYYY-MM-DD` date only, and `later` SHALL
refuse a closed thread. Dropping a thread that is already dropped SHALL keep the first reason.
No command SHALL delete a thread. A thread whose condition holds again after a `by-trace` close
SHALL reopen; a `dropped` thread SHALL stay closed.

#### Scenario: The change was archived
- **WHEN** a scan finds that a change with an open thread now sits under `openspec/changes/archive/`
- **THEN** the thread is closed `by-trace` with "change archived"

#### Scenario: Drop without a reason
- **WHEN** the owner runs `set-threads drop <id>` with no reason
- **THEN** the command refuses and the thread stays open

#### Scenario: A dropped thread is found again
- **WHEN** a scan finds the condition of a `dropped` thread still holding
- **THEN** the thread stays closed and only its `last_seen` changes

### Requirement: The ledger lives outside every repository
The ledger SHALL be one file per project under the user's local state directory
(`threads/<project-key>.json`), readable by the user only, written atomically under a lock. The
scan SHALL NOT write into a project's tree. Log lines and scan summaries SHALL carry counts,
source names, states and thread ids, and SHALL NOT carry a title, a pointer or any text read
from a project.

#### Scenario: A scan of a project
- **WHEN** a scan produces threads for a project
- **THEN** `git status` in that project shows no new or changed file
- **AND** the scan's log line names counts per source and no title

### Requirement: A ledger file that cannot be read is never overwritten
When a project's ledger file exists and cannot be parsed or has the wrong shape, the scan SHALL
move it aside under a name that says so, skip that project for this scan and count it. When the
file cannot be read for another reason, the scan SHALL skip the project and leave the file in
place. `drop` and `later` SHALL refuse to write over such a file. `list` and `status` SHALL say
how many ledger files they could not read and exit non-zero.

#### Scenario: A truncated ledger file
- **WHEN** a project's ledger file ends in the middle of a record
- **THEN** the scan moves it aside, skips the project, and no dropped thread of it reopens

#### Scenario: Listing with an unreadable ledger
- **WHEN** one ledger file cannot be parsed
- **THEN** `set-threads list` prints that one ledger file is unreadable and exits non-zero

### Requirement: The scan reads and never changes a project
The scan SHALL only read: it SHALL NOT fetch, commit, run a project's hooks or a command a
project's git configuration names, or call a model. A
second scan started while one is running SHALL exit without reading.

#### Scenario: Two scans at once
- **WHEN** the timer starts a scan while another scan holds the lock
- **THEN** the second exits with a "scan already running" status and writes nothing

### Requirement: The command lists and counts threads
`set-threads list` SHALL print the open threads grouped by project and source, oldest first,
with id, age, title and pointer; `--project`, `--source`, `--all` (closed and later included)
and `--json` SHALL narrow or change the form. Threads of a project that is archived, matched by
`threads.skip` or no longer registered SHALL NOT be printed, and their records SHALL stay. A file pointer SHALL be printed as an absolute
path. `set-threads status` SHALL print, per project, the count per source and every source that
was not `read`, and the time of the last scan.

#### Scenario: Listing one project
- **WHEN** the owner runs `set-threads list --project P`
- **THEN** only P's open threads are printed, grouped by source, oldest first

#### Scenario: A source was unreadable
- **WHEN** the last scan could not read the handoff source of project P
- **THEN** `set-threads status` names P's handoff source as unreadable with its reason

### Requirement: The fleet header shows the open count
`GET /api/fleet/threads` SHALL return, per project, the open count per source, the sources that
were not `read`, the last scan time, and the open threads. The fleet header SHALL show the total
open count and SHALL mark it when any source is unreadable or the last scan is older than three
hours. Opening it SHALL show the threads by project and source with age, title and pointer; a
file pointer SHALL open in the fleet's file view with one click; each row SHALL offer Drop
(asking for a reason) and Later.

#### Scenario: Unreadable source on the header
- **WHEN** one project's change source is unreadable
- **THEN** the header count carries a mark and the panel names that project and source

#### Scenario: Dropping from the panel
- **WHEN** the owner chooses Drop on a row and writes a reason
- **THEN** the thread leaves the open list and the count falls by one

#### Scenario: The scan has not run
- **WHEN** no scan has run for five hours
- **THEN** the header count is marked as old and the panel says when the last scan ran

### Requirement: A timer runs the scan
`set-threads setup` SHALL install a user timer that runs `set-threads scan` every hour;
`setup --remove` SHALL remove it; `setup --status` SHALL say whether it is installed and when it
last ran. With no timer installed nothing SHALL scan by itself.

#### Scenario: Setup and removal
- **WHEN** the owner runs `set-threads setup` and later `set-threads setup --remove`
- **THEN** the timer exists after the first and is gone after the second
