## MODIFIED Requirements

### Requirement: A machine may send heavy runs to a host first
`heavy_runs.prefer`, machine-local, SHALL be `local` (the default) or `remote`. With `local` the
runner SHALL decide as it always has: this machine first while it has room, then a host. With
`remote`, for a project that opted in and a tree that may leave, the runner SHALL try the
registered hosts first in their order, with the same qualification, slots and load limits. When
a host is busy (reachable, with all its slots held or its load per core over its limit) the runner
SHALL wait for it, re-evaluating the hosts on every poll, for at most `heavy_runs.max_wait_s`, and
SHALL NOT take a local slot meanwhile. When no host could take the run (none registered,
unreachable, platform mismatch, refused) or the wait has ended, it SHALL run on this machine, still
bounded by `heavy_runs.local_slots` and the saturation limits; otherwise it SHALL wait. A project
that has not
opted in and a tree that cannot leave SHALL be decided exactly as with `local`; a `--local` run
that is honoured SHALL skip the hosts (when it is honoured is its own requirement).
The runner's notice SHALL say which rule sent the run out.

#### Scenario: a free host is preferred
- **WHEN** `heavy_runs.prefer` is `remote`, the project opted in, this machine has room and the first host has a free slot and load per core 0.1
- **THEN** the run goes to that host and the notice says this machine sends heavy runs to a host first

#### Scenario: the hosts are full
- **WHEN** `heavy_runs.prefer` is `remote`, the project opted in, the only host has all its slots held and is reachable and within its load limit, and this machine has a free local slot and room
- **THEN** the run waits for at most `heavy_runs.max_wait_s`, the stderr reason names the host and its held slots, no local slot is taken meanwhile, and the run goes to the host once a slot frees

#### Scenario: no host could ever take the run
- **WHEN** `heavy_runs.prefer` is `remote`, the project opted in, every host is unreachable, and this machine has room
- **THEN** the run runs on this machine

#### Scenario: a project that may not leave
- **WHEN** `heavy_runs.prefer` is `remote` and the project has not opted in
- **THEN** the run is decided as with `local`: here when there is room, otherwise it waits

#### Scenario: the default is unchanged
- **WHEN** `heavy_runs.prefer` is unset and this machine has room
- **THEN** the run runs on this machine

### Requirement: A wait for a full host is bounded
Under `heavy_runs.prefer` `remote`, a host counts as full when it is reachable and either all its
slots are held or its load per core is over its `max_load_per_core`; an unreachable host SHALL NOT
cause a wait. A run waiting for a full host SHALL wait at most `heavy_runs.max_wait_s`
(machine-local, default 600 seconds, 0 = not at all), counted from the first such wait, across a
failed offload to another host too; the bound is on the time spent waiting, so an offload's own runtime does not count. After that it SHALL take a local slot when this machine has
room, the ledger `why` saying it waited N seconds for a busy host, and otherwise keep waiting.
`--no-wait` SHALL still exit with code 75 against a full host.

#### Scenario: a full host that is unreachable
- **WHEN** the machine prefers remote, the project opted in, and the only host has its slots held and does not answer
- **THEN** the run takes a local slot when there is room and does not wait

#### Scenario: a full host over its load limit
- **WHEN** the only host is reachable with a load per core above its limit, with or without a free slot
- **THEN** the run waits for it for at most `max_wait_s` and takes no local slot meanwhile

#### Scenario: the wait ends
- **WHEN** a run has waited 700 seconds for a full host, `max_wait_s` is 600 and this machine has room
- **THEN** it takes a local slot and the ledger `why` says it waited 700 s for a busy host

#### Scenario: a failed offload then a full host
- **WHEN** the first host fails with a transport error and the second host is full
- **THEN** the run waits at most `max_wait_s`, then runs on this machine when it has room

#### Scenario: a long failed offload does not use up the wait
- **WHEN** a run waited 5 seconds for full hosts, a slot freed, the offload ran 3000 seconds and failed, and the other host is still full
- **THEN** the run keeps waiting for that host for the rest of `max_wait_s`, and the ledger `why` names the time actually waited

#### Scenario: --no-wait
- **WHEN** `--no-wait` is given and the only host is full and reachable
- **THEN** the runner exits with code 75
