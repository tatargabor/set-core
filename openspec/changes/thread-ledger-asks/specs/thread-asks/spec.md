## IN SCOPE
- Recording, by script, who said the words a candidate quotes
- The finder's answer for each separate instruction of the person, finished or open
- What a shortened digest keeps, and how a cut is shown
- Listing the person's open instructions
- Measuring recall on a labelled sample kept on the machine

## OUT OF SCOPE
- Deciding which candidate is real, merging the same instruction across sessions, starting work (`thread-ledger-judge-act`)
- What a thread is about: project and knowledge-index links (`thread-links`)
- Recordings that never entered a session (`thread-ledger-meetings`)
- Any new model call, any new page

## ADDED Requirements

### Requirement: Who said a quote is read from the digest by script
For every candidate it stores, the finder SHALL record `said_by` as one of `person`,
`person-dictated`, `agent` or `header`, by locating the stored quote in the digest of the
candidate's session and reading the label of the digest line the quote starts in. For a
person's line it SHALL also record `said_at`, the time that line carries. Neither field SHALL
be taken from the model's answer. A candidate stored before this requirement SHALL get both
fields the next time its session's digest is built; while its digest cannot be built, its
`said_by` SHALL read `unknown`, never `agent`.

#### Scenario: A quote from a typed prompt
- **WHEN** a candidate's quote stands inside a typed prompt of the person
- **THEN** the candidate is stored with `said_by` `person` and that prompt's time as `said_at`

#### Scenario: A quote from a dictation
- **WHEN** a candidate's quote stands inside a text handed over by a dictation stop
- **THEN** the candidate is stored with `said_by` `person-dictated`

#### Scenario: A quote from the agent's closing text
- **WHEN** a candidate's quote stands inside the closing text of an agent turn
- **THEN** the candidate is stored with `said_by` `agent` and no `said_at`

#### Scenario: The model names the wrong speaker
- **WHEN** the model's answer says the person asked for it and the quote stands in the agent's closing text
- **THEN** the candidate is stored with `said_by` `agent`

#### Scenario: A candidate from before, and its transcript is gone
- **WHEN** a candidate was stored without `said_by` and its session's transcript no longer exists
- **THEN** it reads `said_by` `unknown`

### Requirement: Every separate instruction of the person gets an answer
The finder's prompt SHALL ask, for each session, for one line per separate piece of work the
person asked for in the person's own lines: an open one as a candidate whose quote is copied
from a person's line, a finished one as a line carrying the instruction's quote and a second
quote, copied from the same digest, that shows it finished. One prompt or one dictation that
holds several instructions SHALL give one line for each. A finished instruction SHALL NOT be
stored as a thread. The call that reads a session SHALL carry this; no second call per session
SHALL be made for it. It SHALL be on unless `threads.find.asks` is `off`, and it SHALL be read
by the Sonnet reader unless `threads.find.asks_reader` is `project`, in which case the
project's rules choose the reader. A session that was read without it SHALL be read once more
with it, inside the run's call budget, newest first.

#### Scenario: A dictation with three instructions, one of them done
- **WHEN** a dictation asks for three things and the digest shows a commit for one of them
- **THEN** the answer has two candidates quoting the dictation and one finished line, and two threads are stored

#### Scenario: An instruction the agent never mentioned again
- **WHEN** the person asked for something in the middle of a session and no later line of the digest refers to it
- **THEN** it is returned as a candidate with the state `never-started` and a quote from the person's line

#### Scenario: A session read by the older prompt
- **WHEN** a session was read before the instruction pass was on and has not grown since
- **THEN** it is read once more with the instruction pass, and not a third time

#### Scenario: A project whose rules allow GLM
- **WHEN** the instruction pass is on and `threads.find.asks_reader` is not set
- **THEN** that project's sessions are read by the Sonnet reader

### Requirement: A finished claim needs a quote that shows it
A finished line SHALL be accepted only when its instruction quote stands in a person's line of
that session's digest and its second quote is, in the same digest, either the subject of a
commit or words of an agent's closing text that comes after the instruction. The words of the
person, the instruction itself, the header's labels, the edited-files line and a left-out
marker SHALL NOT be accepted as the second quote. A finished line whose second quote is not
accepted SHALL be stored as a candidate with the state `started-not-finished`, when its
instruction quote is admissible, and SHALL be counted in the run summary as an unproven finish.
A finished line whose instruction quote is not in a person's line SHALL be dropped and counted.

#### Scenario: A proof from before the instruction
- **WHEN** a finished line's second quote stands in an agent's closing text that comes before the instruction
- **THEN** the instruction is stored as a candidate with the state `started-not-finished`

#### Scenario: A proof that says nothing was committed
- **WHEN** a finished line's second quote is the header line that says no commit was made
- **THEN** the instruction is stored as a candidate with the state `started-not-finished`

#### Scenario: A finish with a paraphrased proof
- **WHEN** a finished line's second quote differs from the digest by one word
- **THEN** the instruction is stored as a candidate with the state `started-not-finished` and the unproven count rises by one

#### Scenario: A finish for words the person did not say
- **WHEN** a finished line's instruction quote stands only in the agent's closing text
- **THEN** the line is dropped and counted, and nothing is stored for it

### Requirement: The run summary counts instructions
After a run, `set-threads find` SHALL print, in all and per reader: the instructions listed,
those accepted as finished, those stored as open, the unproven finishes and the dropped lines.
The counts SHALL be kept with the run's record. The log and the summary SHALL hold counts only,
never a quote or a title.

#### Scenario: A run over two sessions
- **WHEN** a run reads two sessions whose answers hold five instructions, three of them finished with proof
- **THEN** the summary reads five listed, three finished, two open

### Requirement: A shortened digest keeps the person's words
When a digest is longer than `threads.find.digest_chars`, the builder SHALL leave out agent
closing texts before it leaves out or cuts any line of the person. A person's line SHALL NOT be
cut below 200 characters of its own text; when the person's lines still do not fit, whole lines
of the person SHALL be left out from the middle of the session outward, and no agent text SHALL
be kept in that digest. An instruction whose quote runs across a cut marker SHALL be kept as an
open candidate with the words before the marker, when at least four words remain. When a
person's line is still cut, the digest SHALL carry, at the cut, a marker with the number of characters left out,
and the session's read record SHALL count the cut lines. The run summary SHALL print how many
sessions had a person's line cut. A candidate's quote SHALL NOT be accepted when it includes
the marker.

#### Scenario: A long session with a short instruction in the middle
- **WHEN** a session's lines exceed the digest size and one two-line prompt of the person stands in the middle of it
- **THEN** that prompt is in the digest whole, and agent closing texts were left out to make room

#### Scenario: A dictation longer than the digest
- **WHEN** one dictation alone is longer than the digest size
- **THEN** the digest carries its beginning, a marker with the number of characters left out, and the summary counts one session with a cut line

### Requirement: The person's open instructions can be listed apart
`set-threads list --asks` SHALL print only candidates and threads whose `said_by` is `person`
or `person-dictated`, newest `said_at` first, grouped by project, each with its age, title,
state word and quote. `set-threads list` and `set-threads list --candidates` SHALL print what
they printed before. The fleet threads data SHALL carry `said_by` and `said_at` for each
candidate, and the panel SHALL mark the person's instructions among the candidates.

#### Scenario: Asks only
- **WHEN** the ledger holds four candidates quoting the agent and two quoting the person
- **THEN** `set-threads list --asks` prints the two, the newer first

#### Scenario: The default list is unchanged
- **WHEN** the owner runs `set-threads list` after instructions were stored as candidates
- **THEN** no candidate is printed

### Requirement: Recall is measured on a labelled sample kept on the machine
`set-threads eval` SHALL compare, for each session of a labelled sample, the instructions the
finder returned with the instructions written by hand in the sample, and print per session and
in all: labelled, found, missed, and returned but not labelled. The sample SHALL be read from
the machine's state directory and SHALL NOT be written into any repository. `eval` SHALL call
a model only with `--read`; without it, it SHALL compare what the ledger already holds. A
sample entry SHALL say whether the instruction was typed or dictated, and the figures SHALL be
printed apart for the two. A missing or unreadable sample SHALL be reported as such, never as
a result of zero.

#### Scenario: One missed instruction
- **WHEN** a labelled session has four instructions and the ledger and the run's finished lines cover three of them
- **THEN** `eval` prints four labelled, three found, one missed, and names the missed one by its label id

#### Scenario: No sample
- **WHEN** the sample file does not exist
- **THEN** `eval` says the sample is missing, names where it is read from, and prints no figure
