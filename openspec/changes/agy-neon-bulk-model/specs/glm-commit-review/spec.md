## ADDED Requirements

### Requirement: The reviewer sends the whole diff or none of it
When the bulk model runs on agy, the reviewer SHALL put the commit's diff into the question. A diff too
large to send whole SHALL get the marker `diff-too-large`, SHALL NOT be read, and SHALL NOT be marked
`read`.

#### Scenario: A very large commit
- **WHEN** a commit's diff exceeds the size limit
- **THEN** no session starts for it, its marker says `diff-too-large`, and the cursor moves past it
