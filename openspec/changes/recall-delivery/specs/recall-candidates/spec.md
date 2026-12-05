## IN SCOPE
- Recognising an owner turn that corrects the agent toward existing automation
- An immediate pointer to the capability map and the knowledge base in that turn
- A machine-local candidate queue fed by those turns and by hand-answered relayed questions
- Recurrence ranking, and accept / dismiss from the `set-recall` CLI
- A doctor line counting waiting candidates

## OUT OF SCOPE
- A web panel for candidates
- Writing any entry without the owner's accept
- Changing the auto-answer decider

## ADDED Requirements

### Requirement: An owner correction toward existing automation is recognised in the same turn
A `UserPromptSubmit` hook SHALL match the owner's prompt against correction patterns in Hungarian and English (for example "why do you need me for", "the login tool does that", "do not joke, you can run it", "already have a tool for"). It SHALL also match machine-local extra patterns. On a match it SHALL add context telling the agent that the owner says the step is already automated, and to consult the capability section of the project role rule and `set-kb search` before asking again. A prompt that does not match SHALL add nothing, and the hook SHALL never block the prompt. The machine switch `recall.correction_hook` set to false SHALL turn the hook off. A failure to queue the candidate SHALL NOT withhold the context.

#### Scenario: correction recognised
- **WHEN** the owner submits "miért kellek én egy teszt fiókhoz?"
- **THEN** the hook returns additional context naming the capability section and `set-kb search`, and the prompt proceeds

#### Scenario: ordinary prompt
- **WHEN** the owner submits a prompt with no correction pattern
- **THEN** the hook outputs nothing and exits 0

### Requirement: A recognised correction is queued as a candidate, locally
On a match the hook SHALL append a candidate to the machine-local queue outside every repository. The candidate SHALL hold the project, session id, timestamp, the matched pattern, the owner's text and the last agent text before it, both truncated. Nothing derived from the candidate SHALL be written to a repository, a committed file or a log line beyond its id and project.

#### Scenario: candidate written
- **WHEN** a correction is recognised in project P
- **THEN** one candidate line with kind `correction` and project P is appended to the queue file, and the hook's log line carries only the id and the project

### Requirement: Hand-answered relayed questions become candidates
`set-recall collect` SHALL read the auto-answer decision log from its last cursor. It SHALL queue as a `relay-answer` candidate every decision with a human answer whose outcome is no-decision or below-bar, except one excluded for a permission prompt or an outward step. Collection SHALL be idempotent by decision id.

#### Scenario: abstained then answered
- **WHEN** the decider abstained on a question and the owner answered "use the test account in the store"
- **THEN** a `relay-answer` candidate with the question and the answer is queued once, and a second collect adds nothing

#### Scenario: outward step skipped
- **WHEN** the decision was excluded as an outward send step
- **THEN** no candidate is queued for it

### Requirement: Candidates are ranked by recurrence
`set-recall candidates` SHALL group candidates by project and normalised text similarity, and list the groups ordered by occurrence count, then by recency. A group's occurrence count SHALL be the number of distinct sessions among its entries, an entry without a session counting on its own, so a question relayed twice in one session is one occurrence. A `relay-answer` group seen in fewer than two sessions SHALL NOT be listed by default; the listing SHALL say how many such groups it left out, and `--all` SHALL list them. A `correction` group SHALL be listed from its first occurrence. Each group SHALL be shown with its count, its first and last time, and one short excerpt.

#### Scenario: a recurring correction leads
- **WHEN** three corrections about the same tool and one unrelated correction are queued
- **THEN** the group of three is listed first with count 3

#### Scenario: a question relayed twice in one session
- **WHEN** the same relayed question was hand-answered twice in one session and never elsewhere
- **THEN** its group has count 1, the default listing leaves it out and says one group was left out, and `--all` lists it

#### Scenario: a question answered in two sessions
- **WHEN** the same relayed question was hand-answered in two different sessions
- **THEN** its group is listed with count 2

### Requirement: The owner accepts or dismisses a candidate
`set-recall accept <id> --capability` SHALL append an entry, given as `--need`, `--use`, optional `--how` and `--keywords`, to the machine-local capability map and regenerate the role rules. `set-recall accept <id> --taught` SHALL write the candidate's question and answer through the existing taught-answers write path of the candidate's project. `set-recall dismiss <id>` SHALL mark the group dismissed. A decided group SHALL leave the waiting list and keep its record.

#### Scenario: accept into the map
- **WHEN** the owner runs `set-recall accept c-12 --capability --need "a test-account sign-in" --use "the login tool"`
- **THEN** the map gains that entry, every project's role rule is regenerated, and the group is marked accepted

#### Scenario: dismiss
- **WHEN** the owner dismisses a group
- **THEN** it no longer appears in `set-recall candidates` and its record stays in the queue marked dismissed

### Requirement: Waiting candidates are visible without asking
The doctor SHALL print one informational line with the number of waiting candidate groups the default listing shows, and the command that lists them. It SHALL print nothing when none are waiting.

#### Scenario: candidates waiting
- **WHEN** two groups are waiting
- **THEN** the doctor prints one line with "2" and `set-recall candidates`
