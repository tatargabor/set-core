## ADDED Requirements

### Requirement: One input for every project
The fleet header SHALL offer one input for text that is typed or dictated. On Enter the screen SHALL show which project each part of the text is for and what sending it does, and SHALL send nothing before the reader confirms. Dictated text SHALL be put into the input and SHALL NOT be sorted or sent by itself. The reader SHALL be able to change the project of a part, and a part without a project SHALL NOT be sendable.

#### Scenario: Two projects in one sentence
- **WHEN** the owner says one thing for project A and another for project B in one text
- **THEN** two parts are shown, each with its project, and one confirmation sends both

#### Scenario: It cannot be told whose it is
- **WHEN** the text names no project
- **THEN** the part is shown without one, and it can be sent once the owner has chosen

### Requirement: The text stays the owner's
A part SHALL be a piece of the owner's text, unchanged. When the sorting model returns anything else, or fails, the whole text SHALL be shown as one part without a project. Words of the text that are in no part, joining words aside, SHALL be named before sending and SHALL stay in the input. The model SHALL get the names of the projects and the titles, states and ages of the agents, and SHALL NOT get what agents said, their logs or their files.

#### Scenario: A reworded order
- **WHEN** the model returns a part that is not in the text
- **THEN** its answer is dropped and the owner chooses the project

#### Scenario: An alias that is an ordinary word
- **WHEN** a line for project A contains a word that is another name of project B
- **THEN** the line is not sent to B on the strength of that word

### Requirement: A part reaches the project's lead
A confirmed part SHALL go to the lead of its project. A lead that stands at a free prompt in a terminal of the framework SHALL get it typed there, as the owner's own words; else it SHALL go over the bus. Nothing SHALL be typed where the agent works, a question or a permission is open, a line typed in the dashboard is known to stand half-written, or somebody typed within the last two minutes. A text that begins with a character the terminal reads as a command SHALL be refused there. A part SHALL NOT go to a session other than the one that was shown. Where the work column shows no running agent for the project, a coordinating agent SHALL be started in its folder with the part as its goal. The screen SHALL say for each part what became of it. Only a part an agent has SHALL count as sent; one that was refused, or that no agent has yet, SHALL stay in the input with the reason, and sending again SHALL NOT repeat the parts that were sent.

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
