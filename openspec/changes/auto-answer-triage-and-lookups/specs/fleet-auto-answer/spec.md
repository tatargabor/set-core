## ADDED Requirements

### Requirement: A question the session can settle by design is answered with the design
For a question of kind `ask`, the decider SHALL accept a fourth tier, `designed`: a free-text choice
outside the options that states a behaviour making the question unnecessary (supporting every case,
or a setting with a stated default), together with a one-line `not_a_question` reason. A `designed`
entry without that reason, or for a `permission` or `continuation` kind, SHALL be treated as no
decision. The tier SHALL be kept only when the answer carries at least one checked file reference or
a confidence at or above `auto_answer.likely_min`. Otherwise the question SHALL be forwarded with the
owner mark and the design attached as the recommendation. An allowed designed answer SHALL go
through the same exclusion check (applied to the design text), the same window and the same
human-wins rule as any other answer. The model SHALL be told to abstain, not design, on strategy,
taste, money, people and public statements. A forwarded allowed designed answer SHALL start with
`🧩 NOT A QUESTION — «<design>» will be answered at <HH:MM> unless you answer first`, followed by the
reason, and its envelope entry SHALL carry `auto_answer.status: "auto"` and `tier: "designed"`.

#### Scenario: A forwarded uncertainty designed away
- **WHEN** an agent asks which model of a device the client uses, and a file the lookup returned recommends supporting the standard sizes with a default
- **THEN** the decider proposes that behaviour as a `designed` answer citing the file, the channel post starts with `🧩 NOT A QUESTION`, and the answer is written after the window unless the operator answers first

#### Scenario: A design with nothing behind it
- **WHEN** the model returns a `designed` answer with no checked reference and a confidence below `likely_min`
- **THEN** nothing is written and the question is forwarded with `🔴 YOU DECIDE` and the design as the recommendation

#### Scenario: A design without its reason
- **WHEN** the model returns `tier: "designed"` without a `not_a_question` line
- **THEN** it is treated as no decision

#### Scenario: A design that is an outward step
- **WHEN** the designed answer says to send the client a form asking for the model
- **THEN** the exclusion check excludes it and nothing is written

#### Scenario: Not for a permission prompt
- **WHEN** the model returns `designed` for a relayed permission
- **THEN** it is treated as no decision

### Requirement: Operator-configured lookup commands join the candidate sources
The decider SHALL run each command listed in `auto_answer.lookup_commands`, read machine-wide and
from the asking project's scoped local config, in parallel with the knowledge-base search. Each runs
without a shell, in the asking session's working directory, with the question query as its last
argument and in `SET_AUTO_ANSWER_QUERY`, with standard input closed, bounded by
`auto_answer.lookup_timeout_s` (default 10 s). Output in the `set-kb search --json` shape SHALL
contribute up to the knowledge-base hit limit of ranked sections, labelled with the command's name.
A relative path SHALL be resolved against the asking working directory. A command that is missing,
exits non-zero, times out or prints another shape SHALL be skipped, and the decision notes SHALL say
which and why. A command's hits SHALL be checked like any file reference. Logs SHALL carry the
command's name and hit count, never hit text. No lookup command configured SHALL leave the decision
exactly as before.

#### Scenario: A sibling repository's note is found
- **WHEN** a project-scoped lookup command searches a family corpus and returns a hit with an absolute path in another repository
- **THEN** that section is among the candidates, and a reference quoting it checks out against that file

#### Scenario: A lookup command fails
- **WHEN** a configured command exits non-zero or overruns its bound
- **THEN** the decision is made from the other sources, and the notes name the command and the reason

#### Scenario: None configured
- **WHEN** `auto_answer.lookup_commands` is empty machine-wide and for the project
- **THEN** the prompt and the candidates are the same as without this requirement
