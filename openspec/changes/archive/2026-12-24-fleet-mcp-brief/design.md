## Context

The dashboard already collects the waiting queue, the boards and the live sessions. The MCP
server is a separate stdio process that must answer without the dashboard running.

## Decisions

- **Read the sources directly, not the dashboard API.** The API's fleet route records the roster
  and settles cards as it answers, so it is not read-only.
- **The relay read gets `prune=False`.** `list_waiting` removes records of dead hooks; these
  tools must write nothing.
- **Board waits are added to the queue here.** The queue has no board source. A wait has no
  time of its own, so the age is the item's last update.
- **Every section of one project has its own cap**, so a long list cannot push the others out.
- **A project's published owner queue is left out**: reading it runs the project's own command,
  whose cost and side effects are unknown.

## Risks

- An open board nobody updates still counts as open, so the overview can list a quiet project.
