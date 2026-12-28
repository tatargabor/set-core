## ADDED Requirements

### Requirement: One input for every project
The fleet header SHALL offer one input for text that is typed or dictated. On Enter or clicking the visible `check target` button the screen SHALL show which project each part of the text is for and what sending it does, and SHALL send nothing before the reader confirms. When voice dictation finishes, the text SHALL be appended into the input and automatically evaluated to show the suggested project and target without moving focus to the send button, and SHALL NOT be sent by itself. The reader SHALL be able to change the project of a part, and a part without a project SHALL NOT be sendable.

#### Scenario: Two projects in one sentence
- **WHEN** the owner says one thing for project A and another for project B in one text
- **THEN** two parts are shown, each with its project, and one confirmation sends both

#### Scenario: It cannot be told whose it is
- **WHEN** the text names no project
- **THEN** the part is shown without one, and it can be sent once the owner has chosen

### Requirement: The text stays the owner's
A part SHALL be a piece of the owner's text, unchanged. When the sorting model returns anything else, or fails, the whole text SHALL be shown as one part without a project. Words of the text that are in no part, joining words aside, SHALL be named before sending and SHALL stay in the input. The model SHALL get the names of the projects and the labels, titles, states and ages of the agents, and SHALL NOT get what agents said, their logs or their files.

#### Scenario: A reworded order
- **WHEN** the model returns a part that is not in the text
- **THEN** its answer is dropped and the owner chooses the project

#### Scenario: An alias that is an ordinary word
- **WHEN** a line for project A contains a word that is another name of project B
- **THEN** the line is not sent to B on the strength of that word

### Requirement: A part reaches the project's lead
A confirmed part SHALL go to the selected agent of its project (defaulting to the highest-ranked live agent of that project). Default target ranking SHALL place own-project live agents ahead of foreign-project children and finished (`done`) agents, preferring explicit coordinator suffix labels (`*-koordinator`, `*-coordinator`, `*-coord`, accent-folded, with optional trailing digits), then desk agents, then coordinating leads, then other coordinate-kind agents, then the work-view lead, then remaining agents. Within a project that has multiple live agents, the sorting model MAY specify an exact live agent label (`agent`) when the message targets a specialist; an unknown agent label SHALL fall back to the ranked default. On the `project:` prefix fast path, naming one live agent label of that project SHALL route directly to it, and naming more than one SHALL fall through to the model. When a project has more than one live agent, the confirmation panel SHALL show an agent picker listing each agent's label, state, and title, defaulting to the resolved target, resetting to the new project's default when the project changes, and grouping sends by `(project, target)`. Capture and send routes SHALL enforce same-origin checks (`require_same_origin`). A target agent that stands at a free prompt in a terminal of the framework SHALL get the part typed there, as the owner's own words (explicit operator sends are gated by open dialogs and `drafts.stands`, not by `last_human_input_seconds`). A tracked dashboard draft SHALL be cleared automatically when programmatic terminal submission (`owner_type` / `owner_interrupt`) submits a line or when the agent row's absolute `last_prompt_submitted_at` timestamp proves a prompt was submitted after the last dashboard keystroke (excluding queued prompt entries, Esc interrupts, and `AskUserQuestion`/tool results, and immune to cached listing row age); an unsent draft with no newer submitted prompt SHALL remain protected regardless of age. Else, if enrolled on the bus, it SHALL go over the bus. Else, if the target is a working framework-held agent with no open dialog and no half-written draft, the server SHALL hold the text in an in-memory per-session delivery queue (`outcome: "queued"`, up to 30 minutes TTL; dropped if the session ends/changes, if TTL expires, or if `set-web` restarts, while preserved across transient `population == "unknown"` owner polls) and type it into the terminal serialized per terminal label only once `at_free_prompt` becomes true on a fresh check for the same `(pid, session_id, terminal_label)` — never typing into a working terminal, an open question or permission dialog, or a half-written line. Direct sends SHALL enqueue behind any pending items for the same agent so FIFO order is preserved. A text that begins with a character the terminal reads as a command SHALL be refused there. A part SHALL NOT go to a session other than the one that was shown. Where the work column shows no running agent for the project, a coordinating agent SHALL be started in its folder with the part as its goal. The screen SHALL say for each part what became of it. A part an agent has (`sent`) or that the server holds in its delivery queue (`queued`) leaves the input so sending again cannot repeat it; one that was refused or whose outcome is uncertain (`unsure`) stays in the input with the reason.

#### Scenario: Named coordinator beats generic lead and foreign child
- **WHEN** a project lists a generic hand-started lead, a foreign-project child with a coordinator label, and its own live `*-koordinator` agent
- **THEN** default routing selects the project's own live `*-koordinator` agent, and foreign-project children and `done` agents rank after own-project live agents

#### Scenario: Specialist agent chosen by model or picker
- **WHEN** a project has multiple live agents and either the model selects a live specialist label, the `project:` prefix names that live label, or the owner picks another agent in the panel
- **THEN** confirmation shows that agent (with its state) and sends the part to that agent's pid and session, while changing the part's project resets the picker to the new project's default

#### Scenario: Stale draft cleared after a newer submitted prompt
- **WHEN** a half-written draft was tracked in a dashboard terminal and a prompt was later submitted in that session (advancing `last_prompt_submitted_at` past the draft's timestamp) or submitted programmatically via `owner_type` / `owner_interrupt`
- **THEN** `drafts.stands` clears the stale draft so `tell` types directly into the idle terminal instead of falling back to the bus

#### Scenario: Unsent draft kept when no newer prompt was submitted
- **WHEN** a half-written draft was typed after the last submitted prompt, even if the listing row is cached or an Esc interrupt or `AskUserQuestion` answer occurred afterward
- **THEN** `drafts.stands` keeps the draft protected and nothing is typed onto it

#### Scenario: The lead has a question open
- **WHEN** a part is for a lead that shows a list of answers in its terminal
- **THEN** nothing is typed there

#### Scenario: One of two fails
- **WHEN** two parts are sent and one is refused
- **THEN** the refused one stays with the reason, and sending again sends only that one

### Requirement: A question about the fleet is answered in place
A question that the state of the fleet answers SHALL be answered in the panel, from that state only, and SHALL be sent to no agent.

#### Scenario: What waits for me
- **WHEN** the owner asks what waits for them
- **THEN** the agents that need them are named, and no agent gets a message
