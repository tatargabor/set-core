## IN SCOPE
- Six precedence levels derived from a reference's kind and path, and from the configured standing decisions
- A date per checked reference, taken from the transcript, git, or the file's mtime
- The precedence and recency rule in the decider's prompt
- Excluding delegation-only answers from automatic writing
- Level and date on the relay board's citations

## OUT OF SCOPE
- Detecting a contradiction between two sources mechanically — the decider reports it; nothing parses meaning
- An audit view of past decisions (a separate change)
- New sources for the decider to read

## ADDED Requirements

### Requirement: Every reference has a precedence level
Each reference SHALL carry a level from 1 to 6, derived from its kind and path alone: 1 for the operator's words in this session; 2 for the project's taught rules; 3 for a recorded decision (a reference marked as a decision, or an instructions file) that is not the standing delegation; 4 for a handoff; 5 for any other project information (a change or spec, the bug register, the rules folder, the memory, any other file); 6 for an excerpt that lies inside a configured standing-decision section.

#### Scenario: The standing delegation is level 6
- **WHEN** a decision reference quotes text that occurs inside the configured standing-decision section of the global instructions file
- **THEN** its level is 6 and its source class is "delegation"

#### Scenario: The same file outside the standing section
- **WHEN** a reference quotes a different section of the same global instructions file
- **THEN** its level is 3

### Requirement: Every checked reference is dated at check time
When a reference checks out, the decider SHALL record when its statement was made: for the operator's words, the timestamp of the newest operator turn the quote matches; for a file excerpt inside a git work tree, the newest committer time of the quoted lines (`git blame`), or the file's mtime when a quoted line is not committed; for any other file, its mtime. The record SHALL say which of these dated it. A failure to date SHALL leave the date empty, never guess it.

#### Scenario: A committed rule
- **WHEN** the quoted lines of a taught rule were committed on 2026-11-27
- **THEN** the reference is dated 2026-11-27 and marked as dated by git

#### Scenario: An uncommitted edit
- **WHEN** a quoted line is not yet committed
- **THEN** the reference is dated by the file's mtime

### Requirement: The decider is told the precedence and the recency rule
The decider's prompt SHALL state the six levels in order and require it to cite the highest level that settles the question, to prefer the newer statement within one level, and to abstain — naming the conflict in its reason — when a newer source on a lower level contradicts a higher one.

#### Scenario: The prompt carries the rule
- **WHEN** the decider builds its prompt for any question
- **THEN** the prompt lists the six levels in order with the newer-wins and abstain-on-conflict rules

### Requirement: A delegation-only answer is proposed, never written
An answer whose checked references are all level 6 SHALL be excluded from automatic writing with the reason "rests only on the standing delegation", and SHALL still be shown as a proposal the operator can send with one click. The exception SHALL be a question that only asks whether there is anything else to do after finished work.

#### Scenario: A continuation backed only by the delegation
- **WHEN** the decider chooses "keep going toward the original goal" citing only the standing delegation
- **THEN** the outcome is excluded with "rests only on the standing delegation", and nothing is written

#### Scenario: Anything else?
- **WHEN** the agent asks „Van még valami?” after reporting its work done and the decider answers „Ennyi” citing only the standing delegation
- **THEN** the answer is written as before

#### Scenario: A taught rule alongside the delegation
- **WHEN** the answer cites the standing delegation and a checked taught rule
- **THEN** the exclusion does not apply

### Requirement: The board shows level and date
The relay board SHALL order a proposal's citations by level, then newest first, and label each chip with its date (month-day) when it has one; the popup SHALL state the level ("level N of 6") with its name and how the date was obtained.

#### Scenario: A taught rule and the delegation
- **WHEN** a proposal cites the standing delegation and a taught rule dated 2026-11-27
- **THEN** the taught rule's chip comes first, labelled "[1] taught rule · 11-27 · auto-answer-taught.md", and its popup says "level 2 of 6 · taught rule · 2026-11-27, dated by git"
