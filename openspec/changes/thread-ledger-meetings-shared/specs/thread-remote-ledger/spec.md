## IN SCOPE
- Reading another machine's thread ledger over ssh
- Opt-in on the reading machine and on the machine that holds the ledger
- Showing a host's threads with their source, and storing none of them
- A host that cannot be read

## OUT OF SCOPE
- Merging ledgers or copying threads between machines
- Acting on another machine's thread
- Any transport other than ssh

## ADDED Requirements

### Requirement: A host is read only when the owner lists it
The remote read SHALL contact only the hosts named in the local setting `threads.hosts`, which
is empty by default. An entry SHALL be the name of a `heavy_runs.hosts` entry, whose ssh alias
is reused, or its own name and ssh alias. Hosts SHALL NOT come from code or from a committed
file.

#### Scenario: No host configured
- **WHEN** `threads.hosts` is unset
- **THEN** no ssh connection is made and the panel offers no source choice

### Requirement: Sharing is switched on at the machine that holds the ledger
`set-threads list --json --shared` SHALL answer with threads only when the local setting
`threads.share` is `on`; otherwise it SHALL answer `not-shared` and no thread. When
`threads.share.projects` is set, only threads of the named projects SHALL be in the answer. The
answer SHALL carry open threads with an ask only, and SHALL NOT carry candidates, rejected
records, quotes of dropped threads or session ids.

#### Scenario: Sharing is off
- **WHEN** a host whose `threads.share` is unset is asked
- **THEN** it answers `not-shared` and the reading machine shows that host as not shared

#### Scenario: Sharing limited to two projects
- **WHEN** the host's `threads.share.projects` names two projects
- **THEN** the answer holds threads of those two projects only

### Requirement: A host's threads are shown and never stored
The reading machine SHALL keep a host's answer in memory for at most ten minutes and SHALL NOT
write it, or anything derived from it, to the local ledger, a log or a cache file. Log lines
about a remote read SHALL carry the host's name, the outcome and counts only.

#### Scenario: After a remote read
- **WHEN** the panel has shown a host's threads
- **THEN** no file under the local state directory contains a title or an ask from that host

### Requirement: The list and the panel name the source
`set-threads list --host <name>` and `--all-hosts` SHALL print a host's threads marked with the
host's name. With at least one host configured, the fleet threads panel SHALL offer a source
choice — this machine, a host, or all — and SHALL mark every thread with its source. A host that
is unreachable, not shared, without the command, or answering in an unknown shape SHALL be named
with that state and SHALL NOT be shown as having no threads. The fleet header count SHALL count
this machine only.

#### Scenario: An unreachable host
- **WHEN** the ssh connection to a configured host times out
- **THEN** the panel names the host as unreachable and shows no count for it

#### Scenario: All sources
- **WHEN** the owner chooses "all" with one reachable host
- **THEN** the panel lists both machines' threads, each marked with its source
- **AND** the header count is unchanged

### Requirement: A host's thread is read-only here
A thread that came from a host SHALL NOT offer Continue, Hand over, Drop or Later on this
machine, and no command here SHALL change the host's ledger.

#### Scenario: A row from another machine
- **WHEN** the panel shows a thread from a host
- **THEN** the row offers no action
