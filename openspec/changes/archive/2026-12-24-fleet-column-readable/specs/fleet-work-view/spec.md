## ADDED Requirements

### Requirement: The open agent is marked in the list
The work mode SHALL mark the agent that is open beside the list, SHALL bring it into view once when it is opened, and SHALL show it even when the fold it belongs to is closed.

#### Scenario: The open agent is quiet
- **WHEN** the agent open beside the list is quiet and the quiet ones are folded
- **THEN** it alone is shown under the fold's line, marked

## MODIFIED Requirements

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
