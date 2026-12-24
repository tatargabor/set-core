# fleet-work-view Specification

## Purpose
TBD - created by archiving change fleet-work-view. Update Purpose after archive.

## Requirements

### Requirement: Agents are arranged by the work they belong to
The framework SHALL serve one answer that puts every live agent of the fleet listing into exactly one group. The group SHALL be the work declared on the agent's card, else the work of the nearest agent that started it, else the project of the topmost agent of its start chain. Within a group an agent SHALL be placed under the agent that started it when both are present. A desk SHALL be the top of its own chain.

#### Scenario: A worker in another project
- **WHEN** an agent of one project started a worker in another project and neither has a declared work
- **THEN** the worker is in the starter's group, under the starter

#### Scenario: A declared work is inherited
- **WHEN** an agent with a declared work started another agent that declares none
- **THEN** both are in the group of that work

#### Scenario: A desk woken from another project
- **WHEN** a project's desk was started by a request of another project's agent
- **THEN** the desk is at the top of its own project's group

#### Scenario: The starter has ended
- **WHEN** the agent that started a live agent is no longer running
- **THEN** the live agent is still shown, and its line names the starter and says it has ended

### Requirement: Every agent has one state and a line that explains it
Each agent SHALL carry one of the states `need`, `work`, `done`, `over`, `wait` and `quiet`. An open question, a permission prompt or a declared need for input SHALL be `need`; a running turn `work`; a declared finish `done`; a declared wait `wait`. An agent whose last message only reads as finished SHALL be `quiet`.

#### Scenario: A declared finish
- **WHEN** an agent's turn ended with a line starting `ALL DONE:`
- **THEN** its state is `done`

#### Scenario: Prose that sounds finished
- **WHEN** an agent's turn ended with a report and no marker
- **THEN** its state is `quiet`

#### Scenario: A question is open
- **WHEN** an agent has an unanswered question or permission prompt
- **THEN** its state is `need`, and it is also listed among what needs the person, above every group

### Requirement: The list is taken in at a glance
The work mode SHALL show each agent as its state and title, with what it waits for at the end when that is known, else the time since it last did something; and under the title the name the agent has on the tabs and in the project tree, unless the title is that name. The rest of what is known about an agent SHALL be under it when it is picked, and on its tooltip. A question that waits for the person and a process killed for memory SHALL be readable without picking. What an agent waits for SHALL be named only when its text names it in a form the framework knows.

An agent alone in its group SHALL be shown without a frame, with the group's name beside its own. The head of a group SHALL say how many of its agents are in each state.

#### Scenario: A scheduled round
- **WHEN** an agent waits for its next round at 15:28 and its text names the scheduler
- **THEN** its first line ends with `until 15:28`

#### Scenario: Another time in the text
- **WHEN** the text of a wait names only the time at which something started
- **THEN** no time is given as the end of the wait

#### Scenario: Looking for an agent by the name on its tab
- **WHEN** an agent is titled "The fleet work view" and its tab says `fleet-work-view`
- **THEN** both are in the list

### Requirement: The open agent is marked in the list
The work mode SHALL mark the agent that is open beside the list, SHALL bring it into view once when it is opened, and SHALL show it even when the fold it belongs to is closed.

#### Scenario: The open agent is quiet
- **WHEN** the agent open beside the list is quiet and the quiet ones are folded
- **THEN** it alone is shown under the fold's line, marked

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

### Requirement: A running agent says that a process of it was killed for memory

When the system killed a process inside a running agent's scope because memory ran out, within the last
day and since that agent started, the agent's row SHALL say so and how long ago.

#### Scenario: The runaway command was killed and the agent goes on
- **WHEN** the kernel killed one process of a running agent's scope 3 minutes ago
- **THEN** the agent's row says that the system killed a process of it 3 minutes ago because memory ran out

#### Scenario: The name was used before
- **WHEN** the kill happened in an earlier agent's scope of the same name
- **THEN** the row says nothing

### Requirement: A wait that can be checked says when it is over
When a declared wait names a check the framework recognises, the framework SHALL run its own form of that check and report the state `over` once it passes. It SHALL NOT run any text taken from the agent beyond a validated commit id or label, and a check that cannot be measured SHALL leave the state `wait`.

#### Scenario: The awaited release is out
- **WHEN** the wait names `git tag --contains` with a commit that a tag of the project now contains
- **THEN** the state is `over` and the line names the tag

#### Scenario: The check fails to run
- **WHEN** the named commit is unknown in the project
- **THEN** the state is `wait`

### Requirement: Recently closed agents can be shown and brought back
On request the answer SHALL include the agents closed within a given number of hours, each once under its latest close, in the group it belonged to, with why it closed and whether it can be resumed. An agent that is running again SHALL NOT be listed as closed. They SHALL be hidden until the reader asks for them, and their number SHALL be shown.

#### Scenario: A desk that closed many times
- **WHEN** the same label closed several times in the period
- **THEN** it is listed once, with the number of closes

#### Scenario: Bringing one back
- **WHEN** the reader brings back a closed agent
- **THEN** its session is resumed, and it is shown among the live agents

### Requirement: Finished agents can be closed together
The view SHALL offer to close the agents whose state is `done`, naming each one before anything is closed. The framework SHALL read each agent again before stopping it and SHALL keep one that is no longer finished, saying so.

#### Scenario: One started working again
- **WHEN** the reader confirms closing three finished agents and one of them has begun a new turn
- **THEN** two are closed and the third is kept and named

### Requirement: The project column has a work mode
The project column SHALL offer the mode `work` beside its existing modes. Selecting an agent there SHALL open it as selecting it in the tree does. Leaving the mode SHALL leave the arrangement as it was.

#### Scenario: Opening an agent
- **WHEN** the reader clicks an agent in the work mode
- **THEN** that agent's project is selected and the agent is opened

### Requirement: The connections show who started whom
The framework SHALL draw the same arrangement as trees in a floating panel, each agent to the right of the one that started it. An agent whose starter has ended SHALL hang under that starter's name, marked as not running. The panel SHALL NOT draw a relation to an agent that neither runs nor started a running one.

#### Scenario: The starter is gone
- **WHEN** two running agents were started by one that has ended
- **THEN** both are drawn to the right of its name, which is marked as not running

#### Scenario: An old request
- **WHEN** a request is open whose asker is no longer running
- **THEN** no line is drawn for it
