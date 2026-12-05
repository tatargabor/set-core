## MODIFIED Requirements

### Requirement: The asker is woken once when its request is answered
When an engagement turns `answered`, the fleet SHALL wake the asking agent once by typing one
line into its fleet terminal. The line names the bus room, the request's timestamp and the
reply's timestamp, and asks the agent to read the reply and continue. It carries no request or
reply text. The fleet SHALL wake only when all of these hold:

- the asker is a live agent in a fleet-held terminal;
- its turn has ended (runtime status `idle` or `shell`, no open call);
- it has not moved since the reply was written;
- nobody typed into it in the last two minutes;
- automatic answers are not turned off for that terminal.

The asker SHALL be found by its seat name, else by its session-id suffix, else by the pid that
holds its bus seat in the bus registry, when the inventory row with that pid belongs to the
same project. A seat keeps the session id it enrolled with across a `/clear`, so the third
lookup is the one that finds a cleared asker.

Nothing is typed before the line (no Esc), so a free prompt is not disturbed. A reply older
than 20 minutes SHALL NOT wake anybody. The engagement SHALL record the outcome (`woken`,
`moved`, `busy`, `operator-present`, `off-here`, `not-fleet-held`, `gone`, `too-old`) and when;
with `moved` it SHALL also record the asker's session id. A `busy` asker SHALL be looked at
again in the next round, and every other outcome SHALL be final, so one reply wakes at most
once. Unrelated room traffic SHALL never wake an agent.

#### Scenario: The reply arrives while the asker sits idle
- **WHEN** an agent's request is answered and the agent's turn has ended with nothing since
- **THEN** its terminal receives one line naming the room and the request, the engagement records `woken`, and the next round types nothing more

#### Scenario: The asker already moved on
- **WHEN** the agent moved after the reply was written (its stop hook reported the mail, or it was given new work)
- **THEN** nothing is typed and the engagement records `moved` with the agent's session id

#### Scenario: The asker is still working
- **WHEN** the reply arrives while the agent's turn is running
- **THEN** nothing is typed in that round, and a later round wakes it only if it has not moved since the reply

#### Scenario: The operator is at that terminal
- **WHEN** someone typed into the asker's terminal in the last two minutes, or automatic answers are off there
- **THEN** nothing is typed and the engagement records why

#### Scenario: The asker is not in a fleet terminal
- **WHEN** the asking session runs outside the fleet
- **THEN** nothing is typed and the engagement records `not-fleet-held`

#### Scenario: The asker was cleared since it enrolled on the bus
- **WHEN** the asker's inventory row has a different session id and seat value than its bus seat, and the bus registry names the row's pid as the seat's owner
- **THEN** the row is the asker's, and the wake proceeds as for any found asker

## ADDED Requirements

### Requirement: A reply seen before a clear is pointed out to the session after it
For an engagement whose wake recorded `moved` with a session id, the fleet SHALL type one line
into the asker's terminal when all of these hold:

- the asker's row now has a different session id (it was cleared since);
- it is a fleet-held terminal, its turn has ended, and it has not moved for 10 minutes;
- nobody typed into it in the last two minutes, and automatic answers are not off there.

The line names the engagement id, the room, the request's and the reply's timestamps, says the
reply came before this session was cleared, and names `sac history <room>` to read it. It
carries no request or reply text. A reply older than 12 hours SHALL record `too-old` and type
nothing. The engagement SHALL record the re-wake outcome and when; it SHALL happen at most
once per engagement, and at most one line SHALL be typed into one terminal per round.

#### Scenario: Cleared and parked on a wait that is over
- **WHEN** the asker read the reply, was cleared, and its new session has sat at a free prompt for 10 minutes
- **THEN** one line names the engagement and the room, and the next round types nothing more for it

#### Scenario: The same session moved on
- **WHEN** the asker's session id is the one recorded with `moved`
- **THEN** nothing is typed; the reply is still in that session's context

### Requirement: An asker can read the answer to its engagement in one call
`set-fleet-ask --list` SHALL print, for an answered engagement, the answer's timestamp and the
`set-fleet-ask --show <id>` command. `set-fleet-ask --show <id>` SHALL print the engagement's
state, kind, project and desk, the room and request timestamp, and, when answered, the answer's
timestamp, that the wait is over, and the text of the entry headed with the answer's timestamp
in that room, read from the bus store. An engagement that is not the calling seat's SHALL fail
with a pointer to `--list`. An unanswered one SHALL say the wait is still open.

#### Scenario: A cleared session checks its wait
- **WHEN** a session runs `set-fleet-ask --show <id>` for an engagement answered before its clear
- **THEN** it sees the answer's timestamp, that the wait is over, and the answer's text, and no other entry of the room

### Requirement: One engagement can be read by its id
`GET /api/fleet/engagements/{id}` SHALL return that engagement's payload after the same bus
refresh as the listing, with `measured` false when its room could not be read, and 404 when the
id is unknown. It exists so a hook that checks one `WAITING ON: e-…` line does not read every
row.

#### Scenario: A hook checks one wait
- **WHEN** a hook asks for an engagement whose linked answer is on the bus
- **THEN** the payload says `answered` with the answer's timestamp, and carries no entry text
