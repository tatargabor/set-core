## MODIFIED Requirements

### Requirement: The operator can answer a waiting call in their own words
The relay board SHALL offer, on every waiting call that is not a permission prompt and was not handed back to the terminal, one free-text answer field per question beside its options, in the row itself. The row SHALL show each question's text and options when the decider's record holds them, and say that the text is only on the channel or in the terminal otherwise.

#### Scenario: Answering differently from the proposal
- **WHEN** the decider proposed «Yes, draft it» and the operator types "No — and do not send it after every conversation" into that row's field and presses Enter
- **THEN** the agent receives exactly that text as the answer, and the decision log records it as the operator's answer next to the proposal

#### Scenario: A call with two questions
- **WHEN** a call has two questions and the operator gives both an answer and sends
- **THEN** both answers reach the agent in their order, and the call is no longer waiting

#### Scenario: A field left empty
- **WHEN** one question of a several-question call has no answer
- **THEN** send is not available, and nothing is written

### Requirement: An own answer can also be taught
Every question of a call the decider has a record of, that is not a permission prompt, SHALL offer "teach it too" with the optional condition field — on a several-question call too, question by question. Sending the call's answers SHALL deliver every answer and, for each question ticked, append its question, answer and condition to the project's taught-rules file, committing them together; the row SHALL report the answers sent and whether the rules were committed.

#### Scenario: Answer and teach
- **WHEN** the operator ticks "teach it too", adds a condition, types an own answer on the row and presses Enter
- **THEN** the agent receives the answer, and the project's taught-rules file gains the entry with that answer and condition

#### Scenario: Teaching one question of three
- **WHEN** a call has three questions and the operator ticks "teach it too" on the first only, answers all three and sends
- **THEN** all three answers reach the agent, and the taught-rules file gains one entry, for the first question

## ADDED Requirements

### Requirement: The relay panel shows every waiting question in full and answers it in place
Opening the fleet's question-relay panel SHALL show a large floating board, above the layout and moving nothing under it, with its own close control. The board SHALL show one row per waiting question with the agent, the call's kind and age, the question text in full, its options, and the decider's verdict with its reason and proposed answer, with no further click. Each option of a question SHALL be a toggle control that selects or unselects that choice without sending immediately, allowing one or several options to be combined with an optional free-text note and submitted only on explicit Send (or Enter in the note field on a single-question call). On a call with several questions the board SHALL enable Send once every question has a choice or note. Each question SHALL also offer a free-text field: written beside chosen option(s) it travels WITH them (sent as "<options> — <text>"), written alone it is the operator's own answer; toggling an option SHALL NOT clear it. The decider's proposed answer SHALL be marked on its option, or offered as an extra choice when it is not one of the options. A permission prompt SHALL show no option, free-text or teach control; its Allow / Deny buttons are `fleet-relay-permission-buttons`. A call the decider has no record of SHALL say that its text is only on the channel or in the terminal.

#### Scenario: Reading, selecting, and sending without leaving the board
- **WHEN** a single-question call waits, the operator opens the relay panel, clicks one or more options, and clicks Send (or presses Enter in the note field)
- **THEN** the board shows the question in full, its options, and the decider's reason; clicking options only toggles selection, and clicking Send answers the agent with the chosen option(s)

#### Scenario: A several-question call
- **WHEN** a call with three questions waits
- **THEN** Send stays disabled until each question has at least one selected option or note, and then clicking Send delivers all three answers

#### Scenario: A note beside the option
- **WHEN** the operator picks «Nem tudom, kérdezd meg» and writes "a GLS ügyfélszolgálatot" beside it
- **THEN** the agent receives "Nem tudom, kérdezd meg — a GLS ügyfélszolgálatot"

#### Scenario: A permission prompt
- **WHEN** the waiting call is a permission prompt
- **THEN** its row shows no option or free-text control

### Requirement: Every board row says where its call stands
Each waiting call's row SHALL carry one status, shown with an icon, a word and a colour on the row itself, so the operator sees without reading the question whether it waits on them. The status SHALL be exactly one of, in this precedence:
- **answered** — the operator's own answer was sent from this board (until the call leaves the list);
- **permission** — a permission prompt: never answered automatically, Allow or Deny at the channel or the terminal;
- **to terminal** — handed back to the terminal;
- **auto in N s** — the decider will write its proposal in N seconds unless the operator answers first;
- **auto written** — the decider wrote its answer and the agent continues;
- **decider reading** — the automatic answering is on for this agent and the call is younger than the decider's time bound, with no verdict yet;
- **your answer** — everything else, naming why: an outward step, no source settles it, not sure enough, another question of the call needs you, the automatic answering is off (for the machine or for this agent), or the decider gave no verdict within its time bound.

The board's heading SHALL count the calls per status, so a call waiting on the operator is counted where the reader stands even when its row is scrolled out of view.

#### Scenario: A call the decider is still reading
- **WHEN** a question arrived 20 s ago, the automatic answering is on, and the decider has written no verdict
- **THEN** its row shows "decider reading", and the heading counts it under that status, not under "your answer"

#### Scenario: A call the decider gave up on
- **WHEN** the automatic answering is on and a call older than the decider's time bound has no verdict
- **THEN** its row shows "your answer — the decider gave no verdict", never "decider reading"

#### Scenario: An excluded proposal
- **WHEN** the decider proposed an answer that was not written because it is an outward step
- **THEN** the row shows "your answer — outward step", in the colour that means the operator must act

#### Scenario: Automatic answering off for this agent
- **WHEN** the agent is on the machine's off list
- **THEN** its row shows "your answer — auto off for this agent", and never "decider reading"

### Requirement: Handing a call back to the terminal jumps Fleet to that session
Clicking `to terminal ↩` on a waiting row SHALL release the call via `POST /api/fleet/question-relay/release/{session_id}` and, when that session is live in Fleet, SHALL switch Fleet straight to that session's project and enlarged tile (or enlarge it in place when Latest mode is on and already holds that agent, clearing PM mode, maximised/fullscreen board or file overlays, maximised docked bands, and any conflicting single-agent focus, opening its live terminal when attachable or its log otherwise, and focusing its keyboard) and close the relay board. If the release request fails or the session is not in Fleet, the relay board SHALL remain open. When the session is live in Fleet, the row SHALL also allow jumping straight to it without releasing (via the agent's label, or `open terminal ↗` while `releasing…`).

#### Scenario: Release and jump to a live Fleet session
- **WHEN** the operator clicks `to terminal ↩` on a waiting call whose session is live in Fleet
- **THEN** the relay releases the call back to the terminal, Fleet switches to that exact session with its terminal/log visible and overlays cleared, and the relay board closes

#### Scenario: Release fails or session is not in Fleet
- **WHEN** the operator clicks `to terminal ↩` and either the release endpoint fails or the session is not in Fleet
- **THEN** the relay board stays open so the error or `releasing…` status remains visible

#### Scenario: Direct jump without releasing
- **WHEN** the operator clicks the agent's name (or `open terminal ↗` while releasing) on a row whose session is live in Fleet
- **THEN** Fleet switches to that session and closes the relay board without posting to the release endpoint
