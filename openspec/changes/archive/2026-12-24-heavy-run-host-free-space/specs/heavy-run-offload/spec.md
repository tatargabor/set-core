## ADDED Requirements

### Requirement: A host short of disk space takes no run
Before syncing a tree to a host, the runner SHALL read the free space of the host's copy root, home
directory and `/tmp`. When the smallest is under the host's `min_free_gb` (default 3; 0 turns the
check off), the runner SHALL NOT run there, SHALL say how much is free, and SHALL go on to the next
host as for any failed offload. Space that cannot be read SHALL NOT refuse the host.

#### Scenario: A full host
- **WHEN** a chosen host has less free than its bound on `/tmp` or where the copies go
- **THEN** nothing is synced or run there, the message names the host and the free space, and another host or this machine takes the run

#### Scenario: Space cannot be read
- **WHEN** the free-space question gets no readable answer
- **THEN** the run goes on as before
