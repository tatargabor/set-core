## IN SCOPE
- What the judge is given and which model runs it
- Its three outcomes: keep with an ask, duplicate, not a thread
- Merging inside a project and linking across projects
- Rejected candidates: listing and restoring
- The nightly budget

## OUT OF SCOPE
- Deciding that work is finished (the trace check and the owner do that)
- Ranking threads by importance
- Reading transcripts or digests again

## ADDED Requirements

### Requirement: The judge reads thread records and never a transcript
`set-threads judge` SHALL give the judge, per project, the open candidates and the open
collected threads as records: id, title, quote, state word, trace result, origin kind,
`first_seen` and the number of sessions. It SHALL NOT give it a transcript, a digest or a file
of the project. Records of different projects SHALL NOT share a call.

#### Scenario: Two projects with candidates
- **WHEN** two projects each have open candidates
- **THEN** the judge is called separately for each and no call carries both projects' records

### Requirement: The judge runs on Anthropic Sonnet
The judge SHALL run on Sonnet through the Anthropic-only headless runner, with the GLM endpoint,
token and alias keys removed, whatever model the calling session runs on. It SHALL NOT run on
GLM under any fallback; when the runner is unavailable the run SHALL judge nothing and say so.

#### Scenario: Started from a session that runs on GLM
- **WHEN** `set-threads judge` is run inside a session whose provider is GLM
- **THEN** the judge call still goes to Anthropic Sonnet

#### Scenario: The Anthropic runner fails
- **WHEN** the runner returns an error
- **THEN** no record changes and the run reports the records left unjudged

### Requirement: The judge keeps, merges or rejects and never closes work as done
For each candidate the judge's answer SHALL be one of: `keep` with an ask of at most 20 words;
`duplicate-of` naming an open thread or candidate of the same project; `not-a-thread` with a
reason from `finished-in-digest`, `not-an-ask`, `too-vague`. A kept candidate SHALL become an
open thread carrying the ask. A collected thread SHALL only receive an ask or be named as the
target of a duplicate; the judge SHALL NOT reject or close it. No judge answer SHALL close a
thread `by-trace` or as dropped. An answer outside these forms, or naming an unknown id, SHALL
change nothing for that record.

#### Scenario: A candidate that is a real ask
- **WHEN** the judge answers `keep` with an ask for a candidate
- **THEN** the candidate becomes an open thread showing that ask beside its quote

#### Scenario: An ask that is too long
- **WHEN** the judge answers `keep` with an ask of 35 words
- **THEN** the candidate stays a candidate and is judged again on the next run

#### Scenario: The judge says a stale change is not a thread
- **WHEN** the judge answers `not-a-thread` for a collected thread with source `change`
- **THEN** the thread stays open and unchanged

### Requirement: A merge keeps both records and stays inside one project
On `duplicate-of`, the named thread SHALL take the union of both records' sessions and quotes
and the earlier `first_seen`; the folded record SHALL stay in the ledger marked as merged into
it. A `duplicate-of` naming a record of another project SHALL be ignored. A thread whose state
word is `handed-to-another-agent` SHALL be linked, by script, to an engagement between its
project and another that was opened during one of its sessions, when exactly one exists; the
link SHALL be shown and SHALL NOT merge threads.

#### Scenario: The same ask in three sessions
- **WHEN** three candidates of one project are judged as one `keep` and two `duplicate-of` it
- **THEN** one open thread lists three sessions and three quotes, with the earliest `first_seen`

#### Scenario: A duplicate named across projects
- **WHEN** the judge names a thread of another project as the duplicate target
- **THEN** the answer is ignored for that candidate

### Requirement: A rejected candidate stays listed and can be restored
A candidate judged `not-a-thread` SHALL be closed with kind `rejected` and the reason.
`set-threads list --rejected` SHALL print rejected and merged records with their reasons.
`set-threads restore <id>` SHALL turn a rejected or merged record back into a candidate that the
judge does not see again until its content changes. `set-threads status` SHALL report, for the
last run, how many records were kept, merged, rejected and left unjudged.

#### Scenario: Restoring a rejection
- **WHEN** the owner restores a rejected candidate
- **THEN** it is a candidate again and the next judge run does not reject it again unchanged

#### Scenario: A judge that rejects almost everything
- **WHEN** a run rejects 18 of 20 candidates
- **THEN** `set-threads status` shows 18 rejected of 20 for that run

### Requirement: Only changed records are judged, within a nightly budget
A record SHALL be sent to the judge only when it is new or its content has changed since it was
last judged. The run SHALL make calls one after another and stop after
`threads.judge.max_calls`. `set-threads judge --dry-run` SHALL print how many records per
project would be sent and call no model.

#### Scenario: Nothing changed
- **WHEN** no candidate or thread of a project changed since the last run
- **THEN** no call is made for that project

#### Scenario: Budget reached
- **WHEN** the run reaches `threads.judge.max_calls` with projects left
- **THEN** it stops and reports the records left unjudged
