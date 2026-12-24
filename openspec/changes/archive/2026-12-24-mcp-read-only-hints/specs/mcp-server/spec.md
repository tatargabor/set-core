## ADDED Requirements

### Requirement: Reading tools are marked
Every tool that only reads SHALL carry the MCP annotation `readOnlyHint: true` in `tools/list`, and a tool that sends or changes something SHALL NOT.

#### Scenario: A client lists the tools
- **WHEN** a client calls `tools/list`
- **THEN** every tool except `send_message` carries `readOnlyHint: true`
