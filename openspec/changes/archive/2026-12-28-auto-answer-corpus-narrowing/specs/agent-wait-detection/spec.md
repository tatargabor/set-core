## ADDED Requirements

### Requirement: The re-ask asks only what is still open
The instruction that turns a prose wait into a structured question SHALL tell the agent, in both modes, to look first in the project's knowledge base, its recorded decisions and signed documents, to leave out what they already settle, and to ask one decision per question instead of a bundle.

#### Scenario: The relay is on
- **WHEN** a turn ends waiting on the owner while the relay is on
- **THEN** the re-ask instruction names the knowledge base and asks for one decision per question

#### Scenario: At the desk
- **WHEN** the same happens in local mode
- **THEN** its instruction says the same
