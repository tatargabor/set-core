## IN SCOPE
- Reducing a session to a digest by script
- Which sessions are read, when, and by which model
- The quote rule and the fixed state set for a candidate
- Sessions that could not be read
- The night run and its budget
- Showing candidates apart from collected threads

## OUT OF SCOPE
- Deciding whether a candidate is real, merging duplicates, the one-line ask (`thread-ledger-judge-act`)
- The fleet header count, the now card, Discord
- Recorded meetings outside a session (`thread-ledger-meetings`)
- Reading tool output, file contents or subagent transcripts

## ADDED Requirements

### Requirement: A session is reduced to a digest before any model reads it
The finder SHALL build, by script, a digest of a session that contains only: the person's
prompts whose `promptSource` is `typed` or `queued`; the text handed over by a dictation stop,
marked as dictated; the last text block of each agent turn; the paths of files written or
edited; the subjects of commits made; and whether the session ended after agent text or inside a
tool call. Subagent records, tool input and tool output SHALL NOT be included. A commit SHALL be
counted only when `git commit` stands at command position. No model SHALL be given a transcript.

#### Scenario: A dictated prompt
- **WHEN** a session's only request arrived as the result of a dictation stop
- **THEN** the digest carries that text as a dictated person prompt

#### Scenario: A script body that mentions a commit
- **WHEN** a session ran a command that writes a file whose text contains the words `git commit`
- **THEN** the digest lists no commit for it

### Requirement: Only settled person-driven sessions are read
The finder SHALL read a session only when it has two or more `typed` or `queued` prompts, has
been quiet for two hours, and its last record is younger than `threads.find.window_days`
(default 30). It SHALL keep a cursor per session and read a session again only when
it has grown. A session of a project matched by `threads.find.skip`, or of an archived project,
SHALL NOT be read.

#### Scenario: A headless run
- **WHEN** a transcript has prompts with `promptSource` `sdk` only
- **THEN** the finder builds no digest for it

#### Scenario: A session still running
- **WHEN** a session's transcript changed 20 minutes ago
- **THEN** the finder leaves it for a later run

#### Scenario: A session read before and unchanged
- **WHEN** a session was read last night and has not grown
- **THEN** tonight's run makes no call for it

### Requirement: The reader is chosen by the project's rules
For a project that `glm_read.deny` does not match, the finder SHALL read with GLM-5.3. For a
project it matches, the finder SHALL read with Sonnet through the Anthropic-only headless
runner. It SHALL NOT send a digest of a denied project to GLM under any fallback. A project
SHALL count as matched when ANY of these matches: one of the registry names of its path
(archived and skipped entries included), its directory name, and for a git worktree the main
checkout's directory name or one of the main checkout's registry names. A worktree whose main
checkout cannot be named SHALL be read by Sonnet. Only the GLM reader's result SHALL be tested
for the provider's out-of-credit codes, and only when the call failed or returned no answer
line; a number inside a legitimate answer SHALL NOT be read as that code. Sessions of
one project MAY share a call up to `threads.find.batch_tokens`; sessions of different projects
SHALL NOT share a call.

#### Scenario: A GLM-denied project
- **WHEN** a project's name matches `glm_read.deny`
- **THEN** its digests are read by Sonnet on Anthropic and no GLM call names them

#### Scenario: A denied project under a second registry name
- **WHEN** one path is registered under a plain name and under a name `glm_read.deny` matches
- **THEN** its digests are read by Sonnet and no GLM call names them

#### Scenario: A denied directory under a plain label
- **WHEN** a project's directory name matches `glm_read.deny` and its registry name does not
- **THEN** its digests are read by Sonnet

#### Scenario: A worktree of a denied project
- **WHEN** a registered path is a git worktree whose main checkout matches `glm_read.deny`
- **THEN** its digests are read by Sonnet

#### Scenario: A session id that contains the out-of-credit number
- **WHEN** a GLM call succeeds and its only answer line names a session id holding the digits of an out-of-credit code
- **THEN** the call counts as answered and GLM is used for the next call

#### Scenario: GLM is out of credit
- **WHEN** a GLM call fails with a credit error during a run
- **THEN** the run makes no further GLM call that night
- **AND** the sessions of GLM-denied projects are still read by Sonnet

### Requirement: A candidate without an exact quote is dropped
The finder SHALL store a candidate only when it carries a title, a state from the fixed set
(`never-started`, `started-not-finished`, `waiting-on-person`, `handed-to-another-agent`,
`deferred-on-purpose`), the id of the session it came from, and a quote that, with whitespace
normalised, is a substring of that session's digest and is at least four words long. Any other
candidate SHALL be dropped and counted. The count of dropped candidates SHALL be reported per run and per model.

#### Scenario: A paraphrased quote
- **WHEN** the model returns a candidate whose quote differs from the digest by one word
- **THEN** the candidate is not stored and the dropped count rises by one

#### Scenario: A quote from another session of the same batch
- **WHEN** a candidate names session A and its quote is found only in session B's digest
- **THEN** the candidate is dropped

#### Scenario: A quote of two words
- **WHEN** a candidate's quote is two words that do occur in the digest
- **THEN** the candidate is dropped

#### Scenario: An unknown state word
- **WHEN** a candidate's state is `important`
- **THEN** the candidate is dropped

### Requirement: The finder returns candidates and never a verdict
A stored candidate SHALL have origin `found`, state `candidate`, the model that found it, the
quote, the model's state word, the trace text and the time the session it came from ended. The same session and quote on a later run
SHALL be the same record. A candidate SHALL NOT be counted on the fleet header and SHALL NOT be
sent to any channel. The finder SHALL NOT close, drop or reorder any thread.

#### Scenario: The same finding on two nights
- **WHEN** a grown session is read again and the model returns a quote already stored for it
- **THEN** the ledger holds one candidate for it

#### Scenario: Candidates and the header
- **WHEN** a run stores 12 candidates for a project
- **THEN** the fleet header count is unchanged

### Requirement: An unread session stays unread
When a call fails, times out, or returns no parseable candidate line and no explicit "none"
line, every session of that call SHALL stay unread and the cursor SHALL NOT move past them. In a
call that did answer, a session that no candidate line and no "none" line names SHALL stay
unread. The
run summary and `set-threads status` SHALL report the number of unread sessions per project and
the reason class. A session read with an explicit "none" SHALL be marked read with zero
candidates. When a reader cannot be started at all, no session SHALL be counted as missed for
it, that reader SHALL NOT be tried again in the run, and the run SHALL end with a failure exit
code. The cursor SHALL be saved after every call.

#### Scenario: A timeout
- **WHEN** the model call for three sessions times out
- **THEN** all three are read again on the next run

#### Scenario: One session of a batch is not answered
- **WHEN** the answer for a batch of three sessions names two of them and never the third
- **THEN** the two are marked read and the third is read again on the next run

#### Scenario: The reader's program is not found
- **WHEN** the first GLM call cannot be started because the program is not on the path
- **THEN** no session gets a miss, no further GLM call is tried, and the run exits with a failure code

#### Scenario: Nothing open
- **WHEN** the model answers that a session leaves nothing open
- **THEN** the session is marked read with zero candidates and is not read again unless it grows

### Requirement: The night run is bounded and makes one call at a time
`set-threads find` SHALL make model calls one after another, never in parallel, and SHALL stop
after `threads.find.max_calls` calls. `set-threads setup --find` SHALL install a user timer that
runs it once a night at `threads.find.hour`; without it no model SHALL be called. `find
--dry-run` SHALL print, per project, how many sessions would be read and by which model, and
SHALL call none. Within a project the sessions SHALL be read newest first, by the time of the
session's last entry, so a bounded run reads the freshest work and a backlog is read backwards
in time; the calls SHALL go round the projects, one batch of each in turn.

#### Scenario: The budget is reached
- **WHEN** a run reaches `threads.find.max_calls` with sessions left
- **THEN** it stops, reports the sessions left unread, and the next run continues with them

#### Scenario: A backlog larger than the budget
- **WHEN** a project has three unread sessions that ended one, four and nine days ago and the run may make two calls of one session each
- **THEN** the sessions of one and four days ago are read, in that order, and the one of nine days ago is left for the next run without a miss

#### Scenario: Dry run
- **WHEN** the owner runs `set-threads find --dry-run`
- **THEN** the planned reads per project and model are printed and no model is called

### Requirement: Nothing read is kept outside the ledger
A digest SHALL NOT be written to a repository, a log or a cache. The prompt and the digests
SHALL reach the reader on standard input and SHALL NOT be in its argument list, and the reader
SHALL run with session persistence off. A temporary file that holds a
digest SHALL be under the user's local state directory, readable by the user only, and removed
when its call ends. Log lines and the run summary SHALL carry counts, project keys, model names
and reason classes, and SHALL NOT carry a prompt, a quote or a title.

#### Scenario: After a run
- **WHEN** a run has finished
- **THEN** no digest file remains on disk
- **AND** the run's log contains no quote and no title

### Requirement: Candidates are shown apart until judged
`set-threads list --candidates` SHALL print the candidates grouped by project with age, title,
state word, quote and the trace result. The fleet threads panel SHALL show them in a separate
group named as found by reading and not yet judged, with the same fields and with Drop.
Candidates SHALL NOT appear in the default `set-threads list`.

#### Scenario: Default list
- **WHEN** the owner runs `set-threads list`
- **THEN** no candidate is printed

#### Scenario: Reading the candidates
- **WHEN** the owner opens the candidates group on the fleet panel
- **THEN** each row shows the quote that the candidate rests on
