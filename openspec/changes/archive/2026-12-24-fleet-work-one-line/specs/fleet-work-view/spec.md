## ADDED Requirements

### Requirement: The list is taken in at a glance
The work mode SHALL show each agent on one line: its state, its title, and at the end what it waits for when that is known, else the time since it last did something. The rest of what is known about an agent SHALL be under its line when it is picked, and on its tooltip. A question that waits for the person and a process killed for memory SHALL be readable without picking. What an agent waits for SHALL be named only when its text names it in a form the framework knows.

An agent alone in its group SHALL be shown without a frame, with the group's name on its line. The head of a group SHALL say how many of its agents are in each state.

#### Scenario: A scheduled round
- **WHEN** an agent waits for its next round at 15:28 and its text names the scheduler
- **THEN** its line ends with `until 15:28`

#### Scenario: Another time in the text
- **WHEN** the text of a wait names only the time at which something started
- **THEN** no time is given as the end of the wait

### Requirement: The most pressing comes first and nothing moves under the pointer
Groups SHALL be ordered by their most pressing agent: one that needs the person, one whose wait is over, one that works, one that waits, one that finished. Quiet agents SHALL be taken out of their groups into one fold at the end, except one that somebody in another state works under. The fold's line SHALL say how many are in it, how many have new text and how many had a process killed. A name that is searched for SHALL be shown even when it is in the fold. While the pointer is over the list, agents and groups already shown SHALL keep their places; an agent that comes to need the person SHALL still leave the fold.

#### Scenario: A turn ends while the reader is about to click
- **WHEN** the pointer is over the list and an agent goes from working to quiet
- **THEN** its line stays where it is until the pointer leaves

### Requirement: Text the reader has not seen is marked
An agent whose finished turn ended with text SHALL be marked `new` until its terminal or its log has been on the visible page while somebody used that page within the last two minutes. The mark SHALL be in the work mode and on the tabs of the agent strip. It is kept per browser, and text from before the first visit SHALL NOT be marked.

#### Scenario: A report nobody was there to read
- **WHEN** an agent reports while its terminal is on a screen nobody has touched for ten minutes
- **THEN** the agent is marked until somebody returns to that screen

#### Scenario: The person wrote last
- **WHEN** the last text in the session is the person's
- **THEN** the agent is not marked
