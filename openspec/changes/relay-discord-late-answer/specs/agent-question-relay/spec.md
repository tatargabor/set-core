## MODIFIED Requirements

### Requirement: A two-way outbound receives an envelope and the answer comes back

For target `command`, the hook SHALL pass the outbound, on stdin, a JSON object
`{"questions": [...]}` with one entry per question in the tool call, each carrying `id` (the
same for every question of one call, unique per call), `key` (`Q1`, `Q2`, …), `question`,
`optionsList` (the option labels as an array, never a joined string), `multi`, `audience`
(from configuration), `source` (the project and agent label), and `valasz_tar` (the local
directory where this relay expects the answer). The hook SHALL then wait until a file
`<valasz_tar>/<id>__<key>.json` with a non-empty `valasz` field exists for every question,
and SHALL answer the tool call by returning `permissionDecision: "allow"` with the original
input plus `answers`, mapping each question's text to its answer text.

An answer file MAY carry `forras` (where the answer came from, e.g. `discord`) and `hogyan`
(how it was decided, e.g. `reply`). When a question's answer file carries a non-empty
`forras`, the delivered `answers` value for that question SHALL mark it — the answer text
with a short provenance suffix — so a session can tell an answer that arrived through the
relay channel from one typed at the terminal. Files without the fields are delivered exactly
as before.

#### Scenario: Answered on the channel

- **WHEN** the relay is on, the outbound accepts the envelope, and answer files arrive for
  every question
- **THEN** the hook returns the answers and the agent continues without a picker

#### Scenario: Several questions in one call

- **WHEN** a call carries two questions and only the first answer has arrived
- **THEN** the hook keeps waiting

#### Scenario: A provenance-marked answer is distinguishable

- **WHEN** an answer file carries `{"valasz": "Yes", "forras": "discord", "hogyan": "reply"}`
  and another question's file carries only `{"valasz": "No"}`
- **THEN** the delivered answers carry the provenance suffix on "Yes" and none on "No"
