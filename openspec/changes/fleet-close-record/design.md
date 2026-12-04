## Context

The mandate store (`fleet/mandate.py`) already records why an agent was started and how it
ended. The module refuses three things, and this change keeps all three: it never invents a
goal, never calls a mandate fulfilled, and never logs the text. The engagement store
(`fleet/engagement.py`) knows, per request, which desk mandate held it and whether it reached
`answered` with an `answer_ts`. The bus registry holds each seat's declared focus. The owner
service and the agent scopes are systemd units whose state can be read at close time.

What is missing is the act of copying those facts into the record **when the close happens**.
Afterwards they are gone: the session record is deleted with its pid, the focus is replaced by
the next seat, and the scope unit is garbage-collected.

## Goals / Non-Goals

**Goals**
- Each close leaves enough to answer "how far did it get, and did its requester hear back".
- An `ended` close names its cause, or says that the cause could not be measured.
- An agent with no mandate that disappears is still listed, and can still be resumed.
- The owner sees the closes since they last looked, with the ones that need attention flagged.

**Non-Goals**
- Judging whether a mandate was fulfilled. A done line is the agent's own claim, and is shown
  as one.
- Reading transcripts to work out progress. The fleet copies what the agent declared and what
  the stores hold, nothing else.
- Changing when the fleet closes agents (the thresholds of desk-quiet, work-idle and
  idle-close). This change records closes; it does not move them.
- Repairing the roster (B-307 is a direct fix). This change removes the dependence on it for
  agents with no mandate.

## Decisions

**1. The record is built by the closer, at the close, before the stop.**
Every close path calls one builder, `close_record.build(...)`, and passes the result to
`MandateStore.end(..., closing=...)`. A record assembled later would read a focus that has
moved on and a unit that no longer exists, and would look as precise as one taken at the time.
For `agent-done`, the builder runs in `set-fleet-mandate done` before the stop, which is the
existing order of that command.

**2. Every field is a measurement or an explicit `unmeasured`.**
Each field is `{"value": …}` or `{"unmeasured": "<reason>"}`:

| field | source | when it is absent |
|---|---|---|
| `focus` | the seat's declared focus in the bus registry, matched by the session id | `no-focus-declared`, `registry-unreadable` |
| `report` | the done line (`agent-done`), or the `answer_ts` of the held engagements | `no-report` |
| `requests` | the engagements whose `desk_mandate` is this mandate: count and how many `answered` | `none-held` when it held none |
| `open_work` | the declared scope's change, and its unticked task count, only when the scope names an OpenSpec change | `not-declared` |
| `cause` (`ended` only) | see decision 3 | `unmeasured` |

A blank field reads as "nothing was there", which is the false-absence class. An explicit
reason is the only honest absence.

**3. The cause of `ended` is measured from two units.**
When `end_missing` ends a mandate, the builder reads:
- the owner service's `ExecMainStartTimestamp` and `NRestarts`. An owner that started after
  the mandate's agent and within the grace window of the end is cause `owner-restart`;
- the agent scope's `Result` and `ActiveState`, if the unit is still loaded. A loaded,
  inactive scope gives `scope-exited` with its `Result` carried as it is. *Revised at
  implementation:* the plan had a separate `scope-stopped`, but the unit cannot tell a stop
  from outside from an exit of its own, so naming either one would be a guess.

When neither can be read, the cause is `unmeasured`. The 2026-12-04 incident would have read
`owner-restart`: the owner was started at 02:06:57 and the ends came at 02:07:01–06.

**3a. The agent's start, as the cause measurement sees it.** For a mandate, the start is its
`declared_at`, which is a few seconds before the process starts. For an agent with no mandate,
it is the time the gone-watch first saw it, which is later than the real start. Both shift
the comparison in the same direction: they can miss an owner restart, but never invent one.

**4. Agents with no mandate get a record keyed on the session id.**
The fleet listing already sees every agent with its session id. When an agent with no mandate
leaves the listing and its scope is measured gone (the same rule as `end_missing`: an absence
from one listing is a gap, not a zero), a record is written to a separate file,
`fleet-closes.json`. It holds the label, project, session id, cause and focus. It is not a
mandate, so it never appears as one.

**5. "Since you were last here" is the owner's dismissal, not a clock.**
The list shows every closing record that has not been dismissed. Dismissing one record, or
all of them, writes its id to the dismissed set. A browser timestamp would hide closes from a
second screen, and would lose them when the browser cache is cleared. Records leave the list
at the 30-day retention.

**6. Flagging rule.**
A record is flagged when either holds:
- `requests` shows a held request without `answered`;
- the reason is `ended`, `stopped`, `work-idle` or `idle-close`, or the agent had no mandate.

`desk-quiet` with every request answered, `agent-done` with a report, and `replaced` (its
request went to the new desk) are not flagged.

**7. Resume reuses the roster restore.**
The resume action calls the existing restore route with the session id. It is offered only
when the transcript exists at read time. That is the roster's own rule: resumability is
computed when the record is read, never stored.

**8. The gone-watch is in memory.** It remembers the fleet-started agents with no mandate
seen in the previous listing. A dashboard restart forgets them, so an agent that vanishes
while the dashboard is down is not recorded. That limit is stated, not silent. Persisting
the watch list would cost a write on every poll.

## Risks / Trade-offs

- **The builder runs on the close path.** A slow registry read must not hold a close. Each
  source gets a short timeout and degrades to `unmeasured`. The close is never refused for
  want of a record.
- **The records hold the owner's and the agents' words.** The same rules apply as for the
  mandate store: file mode 600, nothing written to logs, nothing committed.
- **Volume:** about 110 closes a night, measured. The list groups by project and shows the
  flagged records first, so the unflagged `agent-done` majority does not bury the closes that
  need attention.
