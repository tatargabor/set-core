## Context

`GET /api/fleet/agents` already carries, per agent, the state, the declared hand-over, the mandate
and (since B-401) `started_by`: which agent the recorded requester is today. `GET /api/fleet/closes`
carries what ended. This change arranges those facts; it measures only two new ones.

## Decisions

**D1. The arrangement is computed on the server.** One route, `GET /api/fleet/work`, answers groups,
order, states and lines. The column and the connections drawing render the same answer, so they
cannot disagree.

**D2. The group is the declared work, else the project of the topmost starter.** An agent's work is
its own card's, else the nearest starter's. With none declared, the group is the project of the root
of its start chain, so a worker in another project stays with the agent that started it.

**D3. A desk is always a root.** A desk's recorded requester is only whoever happened to wake it
first. Climbing past it would hang one project's desk under an unrelated agent of another.

**D4. Six states, each from a declaration or a measurement.** In this order: `need` (a question or a
permission prompt is open, or `NEED INPUT:`), `work` (a turn is running), `done` (`ALL DONE:`
with no background command of its own running),
`over` and `wait` (`WAITING ON:`), `quiet` (anything else). Prose that merely reads as finished is
`quiet`: a guessed "finished" would offer a running agent for closing.

**D5. A wait is checked only in forms the framework recognises, never by running the agent's text.**
Two forms: `git tag --contains <sha>`, where only the hex string is taken from the line and the
framework runs its own fixed command in the agent's project; and `agent:<label>`, over when that
agent has finished or is not running. A check that fails says `wait`, never `over`. Tag answers are
cached for a minute, because the route is polled; the framework does not fetch.

**D6. Cards live in their own file, keyed by an id, found by scope unit, then session id.** The
mandate is the wrong home: an agent opened by hand has none. The unit survives a clear and a rename;
the session ids carry the card over a close and a resume. A title is trimmed to 80 characters, a
work to 100.

**D7. `set-fleet-start` refuses a start by an agent without `--title`, the route does not.** The
command is what the agent-facing rule names and its refusal says exactly what to add. An existing
caller of the route keeps working, and its agent falls back to the runtime title.

**D8. Closing the finished ones goes through the existing stop route, one agent at a time.** The
page asks first and lists what it will close. The server re-reads each agent just before stopping
it and refuses one that is no longer finished: the list on screen may be minutes old.

## Risks / Trade-offs

- An agent that finishes without the marker reads as `quiet`. That is the safe direction; B-402
  lets a started agent end itself, which removes most of them.
- A generic runtime title says nothing ("Agent mandate session"). A list of known generic openings
  is skipped; a new one shows until it is added.
