## IN SCOPE
- Meeting recordings nobody reviewed, as threads
- Findings of a reviewed recording, as candidates
- Reading both through the recording owner's declared command
- What a project without that command looks like

## OUT OF SCOPE
- Stitching, grading or reviewing a recording
- Dictations handed into a session (the finder's digest carries them)
- Reading a recording, a transcript or a stitched file

## ADDED Requirements

### Requirement: Meeting data comes through the recording owner's command
The meeting source SHALL obtain, per project, the list of meeting recordings, whether each was
reviewed, and the findings of reviewed ones, only by running the read command the recording
owner declares. It SHALL NOT open a recording, a transcript, a stitched file or the recovery
ledger's own file, and SHALL NOT call a model.

#### Scenario: A project with recordings
- **WHEN** the scan reads the meeting source of a project
- **THEN** the only process it starts for that source is the declared read command

### Requirement: A meeting recording nobody reviewed is a thread
A recording that the command reports as a meeting, older than `threads.meeting_days` (default
7), with its review not done, SHALL produce one thread with source `meeting` whose pointer is
the recording's path. It SHALL close `by-trace` when a later scan finds the review done. A
recording the command reports as a dictation SHALL NOT produce a thread.

#### Scenario: A meeting from two weeks ago, never reviewed
- **WHEN** the command reports a meeting recording 14 days old with its review pending
- **THEN** the scan produces one `meeting` thread for it

#### Scenario: A dictation with its review pending
- **WHEN** the command reports a dictation file with its review pending
- **THEN** the scan produces no thread for it

#### Scenario: The meeting is reviewed later
- **WHEN** a later scan finds that recording's review done
- **THEN** the thread is closed `by-trace` with "reviewed"

### Requirement: A review's findings become candidates under the quote rule
Each finding of a reviewed meeting SHALL be stored as a candidate with origin `meeting` only
when it carries verbatim words from the recording as its quote. A finding without them SHALL be
dropped and counted. Such candidates SHALL go through the trace check and the judge like
candidates found in sessions, and SHALL NOT be counted on the fleet header or pushed before they
are judged.

#### Scenario: A finding with the speaker's words
- **WHEN** a review's finding carries a verbatim sentence from the recording
- **THEN** it is stored as a candidate with that sentence as its quote

#### Scenario: A finding that is only a summary
- **WHEN** a review's finding carries no verbatim words
- **THEN** it is not stored and the dropped count rises by one

### Requirement: A project without the command is off, not empty
For a project where the read command is not available the meeting source SHALL report `off`.
When the command fails, times out or answers in a shape the source does not recognise, the
source SHALL report `unreadable` with the reason, SHALL close no thread, and SHALL NOT be shown
as zero.

#### Scenario: The command is not installed
- **WHEN** a project has no recording tool set up
- **THEN** its meeting source is `off` in `set-threads status`

#### Scenario: The command's answer changed shape
- **WHEN** the command's answer lacks the fields the source reads
- **THEN** the source is `unreadable: shape-not-recognised` and existing meeting threads stay open
