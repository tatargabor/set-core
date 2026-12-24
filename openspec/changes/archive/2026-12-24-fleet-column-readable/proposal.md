# Proposal: fleet-column-readable

## Why

The owner, 2026-12-24, about the project column: „most nagyon kcisit lett és pl ezt a fleet-work-view meg sem találtam
rajta. live és groups nezet pedig még mindig túl nagy … optimalizald". The work mode showed only an agent's title, which
no other part of the screen uses, in small type. The tree took two lines per project and up to three per agent.

## What Changes

- The work mode: larger titles, the agent's own name under each, and the open agent marked and never folded away.
- The live and groups modes: one line per project and one per agent; the rest is under the open one.

## Impact

- `web/src/components/FleetWork.tsx`, `web/src/components/FleetProjectColumn.tsx`, `web/src/components/AgentStageStrip.tsx`
- Narrows two requests of 2026-08 (the numbered circles, the branch line): from every row to the open one.
