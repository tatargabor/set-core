## IN SCOPE
- The decider's one-line reason kept with its proposal and shown on the relay board
- Every reference of a proposal kept with its check verdict, and shown — checked or not
- A source class per reference, derived from what it cites (the operator's words, a decision, a
  taught rule, a previous session's handoff, a memory, the bug register, a change or spec, a file)
- A click-to-open popup per citation: full quote in its surrounding lines, path, verdict, and a
  link into the fleet's file view for a file in the project tree

## OUT OF SCOPE
- What the decider decides, its tiers, the bar, the exclusions, the countdown (fleet-auto-answer)
- New sources for the decider to read (it already reads decisions, taught rules, the newest
  handoff, the memory, the bug register and the open changes)
- Citations on the chat bridge or the Discord channel — the board only
- The operator's words with a timestamp or a link into the transcript

## ADDED Requirements

### Requirement: A proposal keeps its reason and every reference with its verdict
When the decider answers a question, the pending record SHALL keep, beside the choice and the tier, the decider's one-line reason and every reference it gave — including the ones whose check failed — each with its kind, its quote, its path when it cites a file, whether it records a decision, whether it checked out, and why not when it did not. Nothing read from a cited file beyond the quote the decider itself gave SHALL be stored.

#### Scenario: A reference that failed its check is kept
- **WHEN** the decider cites two file excerpts and one does not occur in its file
- **THEN** the pending record holds both, the failed one with `checked: false` and the reason "excerpt not in the file"

#### Scenario: The reason travels with the proposal
- **WHEN** the decider's reply gives the reason "the standing decision delegates release prep"
- **THEN** the pending record holds that reason next to the choice

### Requirement: Each citation names its source class
The relay detail API SHALL return, for each reference, a source class derived from its kind and path, from this fixed set: the operator's words in this session; a taught rule (the project's taught-rules file); a recorded decision (a reference the decider marked as a decision, or a global or project instructions file); a previous session (a handoff file); a memory (the project's memory directory); the bug register; a change or spec (under `openspec/`); project rules (under `.claude/rules/`); or a project file (anything else). The class SHALL be computed from the path's shape alone, never from the file's content.

#### Scenario: A handoff is a previous session
- **WHEN** a reference cites `.set/handoff/1128-0bad--token-economy.md`
- **THEN** its source class is "previous session"

#### Scenario: A taught rule outranks the rules folder
- **WHEN** a reference cites `.claude/rules/auto-answer-taught.md`
- **THEN** its source class is "taught rule", not "project rules"

#### Scenario: The operator's own words
- **WHEN** a reference has kind `operator`
- **THEN** its source class is "your words in this session" and it carries no path

### Requirement: A file citation is located in its file at display time
For a file reference, the detail API SHALL read the cited file when the detail is requested and return the 1-based line where the quote begins and up to three lines before and after the quoted span. The surrounding lines SHALL NOT be stored or logged. When the file is missing, too large, or no longer holds the quote, the API SHALL return no line and say which of these holds.

#### Scenario: The quote is found
- **WHEN** the quote occurs in the file starting on line 42
- **THEN** the citation carries line 42 and the lines from 39 to three past the quote's last line

#### Scenario: The file changed since the decision
- **WHEN** the quote checked out at decision time but the file no longer contains it
- **THEN** the citation carries no line and the note "the file no longer holds this quote"

### Requirement: The board shows why, and what the proposal rests on
Under the decider's verdict sentence, the relay board SHALL show the decider's reason as a "Why" line when it gave one, and one numbered citation chip per reference labelled with its source class and, for a file, its file name. A reference whose check failed SHALL be shown, struck through and marked as not checked out — never hidden. A proposal with no reference SHALL say "no citation — inferred" beside its tier.

#### Scenario: A proposal resting on a decision and a handoff
- **WHEN** the proposal has a checked decision reference in `CLAUDE.md` and a checked excerpt of a handoff
- **THEN** the Decider cell shows the Why line and two chips, "[1] decision · CLAUDE.md" and "[2] previous session · <handoff file name>"

#### Scenario: A citation that did not check out
- **WHEN** one of the proposal's references failed its check
- **THEN** its chip is shown struck through with a "did not check out" mark, and the others are unchanged

### Requirement: One click opens the citation in a popup
Clicking a citation chip SHALL open a floating popup above the board — never pushing the layout — showing the source class, the path, the full quote highlighted within its surrounding lines (or the quote alone when it could not be located, with the reason), the check verdict, and for a file inside the project tree an "open in file view" control that opens the fleet's file view at the quoted line. The popup SHALL close with its close button and with Esc, and Esc SHALL close the popup before the board.

#### Scenario: Reading a decision in context
- **WHEN** the operator clicks the chip of a decision cited from the project's `CLAUDE.md`
- **THEN** the popup shows the quoted lines highlighted with three lines before and after, the path, and "checked out verbatim"

#### Scenario: Opening the source
- **WHEN** the operator clicks "open in file view" in the popup of an in-tree file citation
- **THEN** the fleet's file view opens that file at the quoted line

#### Scenario: Esc closes only the popup
- **WHEN** the popup is open over the board and the operator presses Esc
- **THEN** the popup closes and the board stays open
