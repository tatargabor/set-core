# doctor-start-context Specification

## Purpose
The machine doctor measures what a session really loads at its start: the first-call context of recent sessions, read from their transcripts, so growth of the start context is seen as a number and not noticed weeks later as cost.

## Requirements

### Requirement: The doctor measures a project's start context from its transcripts
For each deployed project, `set-doctor` SHALL report a `start-context` check. The start context
of a session is the sum of input, cache-read and cache-creation tokens of the first assistant
record that carries usage in the session's transcript. Only top-level transcripts of the
project SHALL count, and only sessions whose first such record was made by the interactive
entry point. The check SHALL state the median over the sessions of the last three days and,
when it has at least three, the median over the eleven days before.

#### Scenario: enough recent sessions
- **WHEN** a project has five sessions in the last three days
- **THEN** the check states their median start context and the session count

#### Scenario: subagent and headless transcripts
- **WHEN** a project directory holds a subagent transcript in a subdirectory and a headless run's transcript
- **THEN** neither is counted

#### Scenario: too few sessions
- **WHEN** a project has two sessions in the last three days
- **THEN** the check is skipped and says how many it found

### Requirement: The check warns on a budget and on growth
The check SHALL warn when the recent median exceeds `doctor_start_context_budget_tokens`
(default 100 000; a missing, invalid or non-positive value falls back to the default), and when
the recent median exceeds the earlier median by more than 8 %. The warning SHALL name what to
look for and the lean-start keys. Otherwise the check SHALL pass.

#### Scenario: over the budget
- **WHEN** the recent median is 105 000 tokens and the budget is the default
- **THEN** the check warns

#### Scenario: grown since the earlier window
- **WHEN** the recent median is 93 000 and the earlier median is 80 000
- **THEN** the check warns and states both medians and the growth

### Requirement: The check reports numbers only and survives bad input
The check's text SHALL contain no transcript path, session id or transcript content. A missing
project directory, an unreadable file or a malformed line SHALL be skipped without an error.

#### Scenario: a malformed transcript line
- **WHEN** a transcript holds a line that is not valid JSON before its first assistant record
- **THEN** the line is skipped and the session is still measured
