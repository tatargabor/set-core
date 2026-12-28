## ADDED Requirements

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

## MODIFIED Requirements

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

### Requirement: The connections show who started whom
The framework SHALL draw the agents, arranged by the work they belong to, as trees in a floating panel, each agent to the right of the one that started it when both belong to the same work. An agent other than a desk whose starter has ended SHALL hang under that starter's name, marked as not running. The panel SHALL NOT draw a relation to an agent that neither runs nor started a running one.

#### Scenario: The starter is gone
- **WHEN** two running agents were started by one that has ended
- **THEN** both are drawn to the right of its name, which is marked as not running

#### Scenario: An old request
- **WHEN** a request is open whose asker is no longer running
- **THEN** no line is drawn for it

## REMOVED Requirements

### Requirement: The most pressing comes first and nothing moves under the pointer
**Reason**: ordering by urgency is what made the list jump; the owner asked for a calm one.
**Migration**: replaced by "Each project has one entry that keeps its place". The count on top finds what is pressing.
