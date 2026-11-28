## Context

A cross-project message reaches a desk in one of two ways: `set-fleet-ask` (source `ask`), which always resolves the desk and starts one when none is live, or a REQUEST/QUESTION posted straight into a relation room (source `room`), which the takeover round adopts and gives a desk. A `FACT` takes neither path: adoption reads only `REQUEST` and `QUESTION` (`engagement.KINDS`). So the bus can already carry a no-ask message without starting anything. The command agents are told to use cannot send one.

## Goals / Non-Goals

**Goals:**
- A sender that has nothing to ask can reach a project in one command without starting an agent.
- Every fleet-held agent reads, at session start, which route a message takes.

**Non-Goals:**
- Changing who a FACT wakes. That is the bus's rule. In a relation room a FACT wakes the single live session of the other project, or none if there are several.
- Guessing intent from the text. The sender knows whether it is asking. A classifier in the path would be a second opinion that costs a model call per message, and its fail direction (it guesses "report") loses a real request.
- Changing adoption. A REQUEST posted into a room still gets a desk. The fix is at the sender, where the choice is made.

## Decisions

- **A flag on the existing command, not a new command.** Agents already know `set-fleet-ask`. A second name would have to be taught everywhere the first one is. `--fact` sits next to `--question`, which already switches the type.
- **Addressed to the project by name, not to a desk seat.** Finding the desk's seat means calling resolution, and resolution is what starts a desk. The bus routes a project-addressed entry into the relation room and opens it if needed. A FACT left unread there is read by the project's next session.
- **No engagement.** An engagement is a request waiting for an answer, and it keeps a desk alive (`LIVE_STATES`). A fact is not waiting for anything.
- **`--fact` refuses `--question` and `--subject`.** Both describe a request. Accepting them silently would leave the caller unsure which route ran.

## Risks / Trade-offs

- [An agent sends a real request as `--fact`, and nobody acts on it.] → The context sentence names the test: does the other project have to do or answer something? A FACT also stays in the relation room for the project's next session to read.
- [Agents keep using the plain form out of habit.] → This is measurable on the same stores that found the problem: count desk mandates whose only engagement drew a "nothing to do" answer, before and after.
- [Senders outside the fleet (the owner's own agent, a hand-run session) post REQUESTs straight into rooms.] → Adoption still starts desks for those. The trace is in the bug register. The owner's agent is told separately.
