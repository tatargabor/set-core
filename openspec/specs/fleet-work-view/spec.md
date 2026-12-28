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
Each agent SHALL carry one of the states `need`, `work`, `done`, `over`, `wait` and `quiet`. An open question, a permission prompt or a declared need for input SHALL be `need`; a running turn `work`; a declared finish `done`, unless a command of it still runs in the background; a declared wait `wait`. An agent whose last message only reads as finished SHALL be `quiet`.

#### Scenario: A declared finish
- **WHEN** an agent's turn ended with a line starting `ALL DONE:`
- **THEN** its state is `done`

#### Scenario: Prose that sounds finished
- **WHEN** an agent's turn ended with a report and no marker
- **THEN** its state is `quiet`

#### Scenario: A question is open
- **WHEN** an agent has an unanswered question or permission prompt
- **THEN** its state is `need`, and the count above the list leads to it

### Requirement: The list is taken in at a glance
The work mode SHALL show the lead of a project as its state and the project's name, and under it the name the lead has on the tabs, with its title where one was given to it. Every other agent SHALL be shown as its state and title, with the name it has on the tabs under it unless the title is that name. What an agent waits for SHALL be at the end of its first line when that is known, else the time since it last did something or since it has waited for the person. Its line, kind, model and effort SHALL be under it when it is picked, and with its goal on its tooltip; a model that differs from the recorded one SHALL be on the row. A question that waits for the person and a process killed for memory SHALL be readable without picking. What an agent waits for SHALL be named only when its text names it in a form the framework knows.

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
- **WHEN** the agent open beside the list is quiet and its project is folded
- **THEN** it alone is shown under the fold's line, marked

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
The framework SHALL draw the agents, arranged by the work they belong to, as trees in a floating panel, each agent to the right of the one that started it when both belong to the same work. An agent other than a desk whose starter has ended SHALL hang under that starter's name, marked as not running. The panel SHALL NOT draw a relation to an agent that neither runs nor started a running one.

#### Scenario: The starter is gone
- **WHEN** two running agents were started by one that has ended
- **THEN** both are drawn to the right of its name, which is marked as not running

#### Scenario: An old request
- **WHEN** a request is open whose asker is no longer running
- **THEN** no line is drawn for it

### Requirement: The answer arranges the agents by project with a lead
Beside the arrangement by work, the framework SHALL serve the same agents as one entry per project, ordered by name. An agent SHALL belong to the project of the topmost running agent of its start chain, where a desk is always the top, whatever work its card declares. Each entry SHALL name a lead: a session with no recorded starter (one started to coordinate before the others, then the oldest), else the project's desk, else its first agent. Neither the order nor the lead SHALL depend on what an agent is doing.

#### Scenario: A desk, a session of the person and its worker
- **WHEN** a project has a desk, a session nobody started, and a worker that session started
- **THEN** that session is the lead, and the worker and the desk are in the same entry

#### Scenario: States change
- **WHEN** every agent of the fleet changes its state between two reads
- **THEN** the order of the projects and their leads are the same

#### Scenario: A declared work
- **WHEN** a worker's card names a work
- **THEN** it is still in the entry of its starter's project

### Requirement: Each project has one entry that keeps its place
The work mode SHALL show one entry per project, in the order of the answer, with the lead on top and all other agents of the project under one line that says how many they are and how many are in each state. An agent that needs the person or had a process killed for memory SHALL be shown even when that line is closed. No agent SHALL be listed twice. That line SHALL also say how many of the folded ones have new text or run another model than recorded. A name that is searched for SHALL be shown even when it is folded, and so SHALL an agent that needs the person whatever is searched for. Whether a project is unfolded SHALL be remembered per browser. While the pointer is over the list, an agent already shown in a project SHALL stay shown there.

#### Scenario: A turn ends
- **WHEN** an agent goes from working to quiet
- **THEN** its project stays where it was

#### Scenario: A folded worker asks
- **WHEN** a worker under a closed fold comes to need the person
- **THEN** it is shown under its project with its question

#### Scenario: Jumping to what waits
- **WHEN** two agents need the person and the reader presses the count on top
- **THEN** the first is brought into view, and the next press brings the second

#### Scenario: A turn ends while the reader is about to click
- **WHEN** the pointer is over the list and an agent that needed the person starts working
- **THEN** its line stays in the list until the pointer leaves
