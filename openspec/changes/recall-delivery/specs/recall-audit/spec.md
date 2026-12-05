## IN SCOPE
- `set-recall audit`: counts over the machine's Claude Code transcripts for a window of days
- A replay of the handback guard over the same transcripts, as a dry run

## OUT OF SCOPE
- Sending any of it anywhere; it is a local measurement
- Judging with a model whether a retrieval helped

## ADDED Requirements

### Requirement: The audit measures recall over real transcripts
`set-recall audit --days N` SHALL scan the transcripts modified in the window. It SHALL report, for interactive sessions, the session count, the owner turns matching the correction patterns, the agent turns that hand a step to the owner, the sessions that searched the knowledge base (MCP tool or CLI), and the sessions that read a native memory file. Before matching, it SHALL exclude compaction summaries, artifact text, injected harness notices and agent briefs. By default it SHALL print counts only; `--show` SHALL print truncated excerpts to the terminal, and `--json` SHALL emit the counts.

#### Scenario: counts only by default
- **WHEN** the owner runs `set-recall audit --days 21`
- **THEN** the output holds counts and percentages and no transcript text

#### Scenario: compaction summary excluded
- **WHEN** a session's continuation summary contains "already have"
- **THEN** it is not counted as an owner correction

### Requirement: The audit replays the handback guard
`set-recall audit --replay-guard` SHALL run the handback guard's matcher over every agent final text in the window. It SHALL report how many would have fired, per capability entry, and with `--show` the excerpts, so the guard's precision can be checked before and after a map edit.

#### Scenario: replay on the measured window
- **WHEN** the map has a test-account sign-in entry and the window contains the measured handbacks of a password to the owner
- **THEN** the replay reports at least one would-fire for that entry
