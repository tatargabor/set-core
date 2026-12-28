# Design: fleet-super-coordinator

- **No coordinator agent.** A standing agent would hold a growing context, cost tokens while nothing
  happens and need its own restarts. One bounded call per message knows the same: the fleet's state is on
  the server. Each message stands alone; a follow-up goes to the agent that got the first one.
- **It always shows before it sends.** The plan asked for a confirmation only when a target is unclear.
  A rule for "unclear" is one more thing to be wrong, and a second Enter costs nothing.
- **A name in the text is not an address.** The first version sent a line that named one project straight
  there. On the first live try, an alias that is an ordinary word took a two-project line to a third
  project. Only `project: text` goes without the model now.
- **The model may cut, not write.** A part that does not stand in the owner's text is refused, and the
  owner chooses the project. The order an agent gets is always in the owner's words.
- **It knows names, titles, states and ages.** No line an agent wrote, no file, no log; no tools; and it
  runs outside every project, so no project's instructions load. It runs on `sonnet` at low effort.
- **Typed first, bus second.** The plan was the bus. Measured on the live fleet, 8 of 14 agents and 3 of 6
  leads have no address there, and an agent with a mandate treats a bus request as another agent's, which it
  may decline. A line in its terminal is the owner's word. The bus stays the way to an agent that works.
- **An agent that is started here** is a `coordinate` one with the text as its goal, started by the person.
  It is no desk, so the limit on desks that start by themselves does not apply. It is requested by `operator`, because the
  agent owner gives an opening line only to a start somebody requested. That name has no seat: the mandate
  says "the operator", and the agent has no starter in the lists.
- **A half-written line is counted where it passes.** Every key of a dashboard terminal goes through this
  server, so `drafts.py` knows whether something stands there unsent. It keeps a count and no text.
