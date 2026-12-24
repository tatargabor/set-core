## IN SCOPE
- The title and the work of an agent, given at its start or later
- Keeping them across a clear, a rename, a close and a resume

## OUT OF SCOPE
- Writing a title with a model
- Changing the goal an agent was given

## ADDED Requirements

### Requirement: An agent has a title and may belong to a work
The framework SHALL store a short title and a work name for an agent it started, given with the start or changed later by its label. An empty value SHALL remove the field. The stored values SHALL stay with the agent after a `/clear`, after a rename and after its session is closed and resumed.

#### Scenario: After a rename
- **WHEN** an agent with a title is renamed
- **THEN** its title and work are unchanged

#### Scenario: After a close and a resume
- **WHEN** a closed agent with a title is resumed
- **THEN** it has the same title and work

### Requirement: Every agent shows a title
The shown title SHALL be the stored one, else the runtime's own session title when it says something, else the first line of the goal, else the label. The answer SHALL say which of these it is.

#### Scenario: A generic runtime title
- **WHEN** an agent has no stored title and its runtime title is one the framework's own start prompt produces
- **THEN** the first line of its goal is shown

### Requirement: An agent that starts another names it
The start command SHALL refuse a start requested by an agent without a title, and the refusal SHALL say what to add. A start by a person SHALL NOT need one.

#### Scenario: No title
- **WHEN** an agent runs the start command with a goal and no title
- **THEN** nothing is started and the message names the missing option
