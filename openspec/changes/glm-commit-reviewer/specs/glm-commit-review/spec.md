## IN SCOPE
- Reading new commits on a project's main branch on GLM, in order, from a persisted cursor
- A findings list with evidence, and read markers
- Opt-in per project, resume after credit exhaustion
- A hand-off file for the Anthropic-model triage

## OUT OF SCOPE
- Any verdict, approval or GO derived from a GLM result
- GLM writing or changing code
- Reviewing branches other than main, or data other than repository content
- Creating the board items themselves (the project's board owns that)

## ADDED Requirements

### Requirement: Only opted-in projects are read
The tool SHALL review a project only when it is listed in `glm_review.projects` and GLM is allowed for it by the existing GLM permission check.

#### Scenario: Project not listed
- **WHEN** the tool runs and a project is not in `glm_review.projects`
- **THEN** that project is not read and no `.set/glm-review/` is created in it

#### Scenario: GLM refused for the project
- **WHEN** the GLM permission check refuses the project
- **THEN** the project is skipped, reported as denied, and its cursor is unchanged

### Requirement: Commits are read in order from a cursor
The tool SHALL read the commits on main after the sha in `.set/glm-review/cursor`, oldest first, and advance the cursor only after a commit's result is fully written.

#### Scenario: New commits
- **WHEN** the cursor points at commit A and main has two newer commits B and C
- **THEN** B is read before C and the cursor ends at C

#### Scenario: First run
- **WHEN** no cursor exists
- **THEN** the cursor is set to the current main head and nothing is read, unless `--since <sha>` is given

#### Scenario: Cursor not an ancestor
- **WHEN** the stored sha is no longer reachable from main
- **THEN** the run stops with an error and changes nothing

### Requirement: A finding carries its evidence
Each finding appended to `.set/glm-review/findings.jsonl` SHALL hold the commit sha, file, line, a claim, and a quoted line; a finding whose quoted line does not appear in that commit's diff SHALL be dropped.

#### Scenario: Quote present
- **WHEN** GLM reports a claim quoting a line that is in the diff
- **THEN** one record is appended with sha, file, line, claim and quote

#### Scenario: Quote invented
- **WHEN** GLM reports a claim whose quoted line is not in the diff
- **THEN** no record is appended and the drop is counted in the run summary

### Requirement: No finding is not an approval
When GLM reports nothing for a commit the tool SHALL write only a `read` marker for it, and no output of the tool SHALL use the words pass, approved or GO for a commit.

#### Scenario: Clean read
- **WHEN** GLM reports no finding for a commit
- **THEN** a marker `{"sha": ..., "state": "read"}` is recorded and no approval field exists

### Requirement: Credit exhaustion never skips a commit
When GLM is out of credit the tool SHALL stop, leave the cursor at the last fully read commit, and exit with the no-credit code.

#### Scenario: Out of credit mid-run
- **WHEN** commit B is read and GLM runs out of credit on commit C
- **THEN** the cursor is at B, C is not marked read, and the next run starts at C

### Requirement: Triage hand-off is Anthropic-only
The tool SHALL produce a triage input from untriaged findings and SHALL run the triage only through `set-verdict`, never on GLM.

#### Scenario: Triage run
- **WHEN** `set-glm-review --triage` runs with untriaged findings
- **THEN** the findings are passed to `set-verdict` and each is marked triaged only after it answers

### Requirement: A read that cannot be trusted is marked as such
A commit's marker SHALL be `read` only when GLM's answer ended with the END line; otherwise the marker SHALL say `read-incomplete` or `read-unparsed`, and merge and empty commits SHALL carry their own markers.

#### Scenario: Prose instead of findings
- **WHEN** GLM answers with prose and no finding objects
- **THEN** the marker is `read-unparsed`, not `read`

#### Scenario: Corrupt cursor
- **WHEN** the cursor file exists but is empty
- **THEN** the run reports an error and reads nothing
