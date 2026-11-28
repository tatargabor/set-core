## ADDED Requirements

### Requirement: Every forwarded question says first who decides it
When the decider forwards a question to `auto_answer.forward_command`, the FIRST line of each question's text SHALL say who decides it, and each envelope entry SHALL carry the same as a field `auto_answer: {status, write_at, reason}`. A question the decider will answer after the window SHALL start with `🤖 AUTO — «<choice>» will be answered at <HH:MM> unless you answer first` and carry `status: "auto"` with the write time. Every other question SHALL start with `🔴 YOU DECIDE — the auto-answer will not answer this (<reason>)` and carry `status: "owner"`, `write_at: null` and the reason. That covers no decision, a decision below the bar, an excluded outward step, the project's never rule and a held call. The reason SHALL be at most 140 characters. The existing proposal or recommendation text SHALL still follow the question. When the switch is off, or off for that agent, the envelope SHALL still be forwarded unchanged.

#### Scenario: A question the decider cannot answer
- **WHEN** the decision fails, times out or returns no usable choice
- **THEN** the forwarded question starts with `🔴 YOU DECIDE` and the reason, and its entry carries `auto_answer.status: "owner"`

#### Scenario: A question the decider will answer
- **WHEN** an allowed choice is proposed
- **THEN** the forwarded question starts with `🤖 AUTO`, the choice and the write time, and its entry carries `auto_answer.status: "auto"` and `write_at`

#### Scenario: An excluded outward step
- **WHEN** the chosen answer is itself an outward step and is excluded
- **THEN** the forwarded question starts with `🔴 YOU DECIDE` and names the exclusion, and the recommendation still follows the question

#### Scenario: The switch is off
- **WHEN** `auto_answer.enabled` is false, or automatic answers are off for the asking agent
- **THEN** the forward command receives the envelope unchanged, with no mark and no field

## MODIFIED Requirements

### Requirement: The decision names its tier and its source
For each question the decider SHALL produce one choice and a tier: `decided` when an earlier operator decision covers it, `found` when the answer is written in the project's information, `likely` when it is inferred. The tier SHALL be derived from CHECKED references, not taken from the model: a conversation reference counts only if its quote matches an operator turn of the session before the question — word for word, ignoring case, accents and punctuation, with at most one typo in a word of five or more letters and two in a word of nine or more, a shorter word exact, and no word added or dropped. An operator turn is a prompt the operator typed (also one queued while the agent worked, of human origin only), the operator's answers in a question dialog's result (never its question text), or the relay's continuation instruction; a peer session's or a subagent's message is not, and neither is anything the automatic answer itself wrote into the session; and a file reference only if its excerpt occurs verbatim in that file. `decided` SHALL require at least one checked operator quote or recorded decision; `found` at least one checked file excerpt; a choice whose references all fail the check SHALL be treated as `likely`. A `likely` choice SHALL carry a confidence between 0 and 1. A choice for a question with a closed option list SHALL be one of those options; a continuation's choice MAY be free text. A decision without a choice, or a closed-list choice outside the list, SHALL be treated as no decision.

#### Scenario: A decision already on record
- **WHEN** the project's rules state the operator's decision that answers the question
- **THEN** the choice is that option, the tier is `decided`, and the source names the file and quotes the decision

#### Scenario: A reference that does not check out
- **WHEN** the fork claims tier `decided` and quotes an operator message that does not occur in the transcript
- **THEN** the tier used is `likely`, and the answer is written only if its confidence is at or above `likely_min`

#### Scenario: An answer outside the options
- **WHEN** the model returns a choice that is not one of the question's options
- **THEN** no automatic answer is made and the question is forwarded with the owner mark and no proposal

#### Scenario: A quote the operator typed while the agent worked
- **WHEN** the operator typed the decision while the agent was working, so the runtime recorded it as a queued prompt
- **THEN** the fork's quote of it checks out and the tier is `decided`

#### Scenario: The automatic answer's own words are not evidence
- **WHEN** the fork quotes, as the operator's, a continuation the automatic answer wrote into the session earlier
- **THEN** the quote does not check out

#### Scenario: A quote with the operator's typos corrected
- **WHEN** the operator wrote „akkor a képernyősekezt vedd fel legyne meg!” and the fork quotes „akkor a képernyőseket vedd fel legyen meg!”
- **THEN** the quote checks out; a quote that adds or drops a `ne` or `nem` does not

### Requirement: The lookup reads where decisions live, and only reads
Before the decision, the decider SHALL run the project knowledge-base search (`set-kb search --json`) in the asking session's working directory with the question and its options, and SHALL hand the ranked sections (path, heading, excerpt) to the decision as candidate sources. When the knowledge base cannot search in that project, the decider SHALL continue without it and SHALL log that it did. The decision SHALL be made by a fork of the asking session (the session's conversation resumed into a new session id, the original left unchanged), on the same model and provider as the original session — `auto_answer.model` SHALL apply only to the fallback — with read-only file tools only, hooks disabled, the relay's guard set, and a time bound. The fork SHALL be asked for the operator's answer and for references, each either an operator message quoted from the conversation or a file path with an excerpt; it SHALL also be pointed at the instruction files of the project and of the user, the project's rules directory, the session's newest handoff, the open OpenSpec changes, the bug register, the project's memory directory, and any paths listed in `auto_answer.extra_paths`. When the session cannot be forked, the decider SHALL fall back to one headless call in the session's working directory with the same sources and SHALL log the fallback. A decision that fails or times out SHALL produce no decision.

#### Scenario: The knowledge base finds the answer
- **WHEN** the answer to the question is written in a section of the project's documentation that is not one of the fixed locations
- **THEN** that section is among the candidates the model receives, and a `found` choice names it as its source

#### Scenario: The knowledge base cannot search
- **WHEN** `set-kb` reports that search does not work in the asking project
- **THEN** the decision is made from the fixed locations alone and the log records that the knowledge base was not used

#### Scenario: The fork answers with the operator's own words
- **WHEN** the operator stated the decision earlier in the same session, and it is written nowhere else
- **THEN** the fork's choice is that option, and its reference quotes the operator's message

#### Scenario: The fork keeps the session's model
- **WHEN** the asking session runs on a given model through a given provider
- **THEN** the fork runs on that same model through that same provider, whatever `auto_answer.model` says

#### Scenario: The original session is untouched
- **WHEN** the decider forks a session to decide
- **THEN** the original session's transcript gains no entry from the fork

#### Scenario: The model call times out
- **WHEN** the headless call does not answer within its bound
- **THEN** the question is forwarded with the owner mark and no proposal, and no answer is written
