## IN SCOPE
- Sending a project a message that asks for nothing, from the same command agents use to ask
- What that route must never do: resolve a desk, start an agent, record an engagement
- The sentence in the mandate context that tells an agent which route a message takes

## OUT OF SCOPE
- The bus's own waking rules (who is interrupted by a FACT) — owned by the bus
- Classifying a message's content automatically; the sender chooses the route
- Changing how REQUEST and QUESTION resolve a desk

## ADDED Requirements

### Requirement: A fact reaches a project without starting anything
`set-fleet-ask <project> "<text>" --fact` SHALL send the text over the bus as a `FACT`, from the sending session's own seat, addressed to the project by name. It SHALL NOT call desk resolution, SHALL NOT open or update an engagement, and SHALL NOT cause any agent to be started. It SHALL print where the entry landed (room and timestamp).

#### Scenario: A report to a project with no live session
- **WHEN** an agent runs the command with `--fact` for a project that has no live session
- **THEN** a FACT entry from the agent's seat addressed to the project exists on the bus, the dashboard received no request at all, and the mandate and engagement stores are unchanged

#### Scenario: The bus refuses the fact
- **WHEN** the bus send fails
- **THEN** the command exits non-zero with the bus's reason and nothing is recorded anywhere

### Requirement: A fact can close the entry it answers
`--re <ts>` SHALL pass the timestamp to the bus as the entry's link, so a closing report reads as a reply to the request it closes. Without `--re` the fact is unlinked.

#### Scenario: A linked closing report
- **WHEN** the command runs with `--fact --re 2026-11-28T19:04:29.000+01:00`
- **THEN** the bus send carries that timestamp as its link

### Requirement: The fact route excludes the asking flags
`--fact` SHALL be refused together with `--question` or `--subject`, with a usage error and nothing sent, because both describe a request.

#### Scenario: Fact and question together
- **WHEN** the command runs with both `--fact` and `--question`
- **THEN** it exits with the usage code and the bus was not called

### Requirement: The mandate context names the split
The session-start context of every fleet-held agent SHALL say that a message which asks the other project to do or answer something uses `set-fleet-ask <project> "<request>"`, and that a report, a thank-you or a notice that asks for nothing uses `set-fleet-ask <project> "<text>" --fact`, which starts nothing. A desk's context SHALL additionally say that a request which only reports or thanks gets a one-line linked answer and no further message.

#### Scenario: A work agent's context
- **WHEN** the context is rendered for a mandate of kind `work`
- **THEN** it contains both the request form and the `--fact` form with the sentence saying the latter starts nothing

#### Scenario: A desk's context
- **WHEN** the context is rendered for a mandate of kind `desk`
- **THEN** it also contains the one-line-answer rule for a request that only reports or thanks
