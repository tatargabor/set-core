## ADDED Requirements

### Requirement: An entry addressed to an idle agy worker wakes it soon
The bus cannot ring an `agy` window. For a worker that runs on `agy`, holds a `work` mandate and is at a free prompt, the fleet SHALL type one line once an entry by another writer that names the worker's seat is at least 2 minutes old and the worker has been still for at least 2 minutes, and SHALL NOT do so twice within 5 minutes or twice for one entry. The project's bare name SHALL count as the name of a worker with a session seat only when no other live agent sits in its folder or on a seat of that project. An entry sent to wake nobody (`--quiet`) SHALL NOT count, and neither SHALL one the seat has already read. An unread one SHALL count from the start of the mandate, so that an entry that arrived during the worker's last turn is not lost. Only entry headers, that mark and the seat's read positions SHALL be read for this. An unaddressed write keeps the 30-minute bounds.

#### Scenario: A request to an idle worker
- **WHEN** a REQUEST that names an idle `agy` worker's seat was written 5 minutes ago
- **THEN** the next pass SHALL type one line that names the room and carries no text of the entry

#### Scenario: A closer
- **WHEN** the entry that names the worker was sent `--quiet`
- **THEN** nothing SHALL be typed for it

#### Scenario: A Claude worker
- **WHEN** the same entry names a worker on Claude Code
- **THEN** the short bounds SHALL NOT apply, because the bus rings that window itself

### Requirement: A seat without a session is used only when one agent can hold it
When an `agy` worker has no session seat, the fleet SHALL use the folder's seat that carries no session id, and only when no other `agy` agent without a seat runs in that folder.

#### Scenario: A worker and its replacement in one folder
- **WHEN** a stopped worker and the worker that replaced it run in one folder and both lack a session seat
- **THEN** neither SHALL be woken for an entry addressed to that seat
