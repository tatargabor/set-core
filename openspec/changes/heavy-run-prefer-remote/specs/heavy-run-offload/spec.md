## ADDED Requirements

### Requirement: A machine may send heavy runs to a host first
`heavy_runs.prefer`, machine-local, SHALL be `local` (the default) or `remote`. With `local` the
runner SHALL decide as it always has: this machine first while it has room, then a host. With
`remote`, for a project that opted in and a tree that may leave, the runner SHALL try the
registered hosts first in their order, with the same qualification, slots and load limits, and
SHALL run on this machine only when no host qualifies or has room, still bounded by
`heavy_runs.local_slots` and the saturation limits; otherwise it SHALL wait. A project that has not
opted in, a `--local` run, and a tree that cannot leave SHALL be decided exactly as with `local`.
The runner's notice SHALL say which rule sent the run out.

#### Scenario: a free host is preferred
- **WHEN** `heavy_runs.prefer` is `remote`, the project opted in, this machine has room and the first host has a free slot and load per core 0.1
- **THEN** the run goes to that host and the notice says this machine sends heavy runs to a host first

#### Scenario: the hosts are full
- **WHEN** `heavy_runs.prefer` is `remote` and every host's slots are held, and this machine has a free local slot and room
- **THEN** the run runs on this machine

#### Scenario: a project that may not leave
- **WHEN** `heavy_runs.prefer` is `remote` and the project has not opted in
- **THEN** the run is decided as with `local`: here when there is room, otherwise it waits

#### Scenario: the default is unchanged
- **WHEN** `heavy_runs.prefer` is unset and this machine has room
- **THEN** the run runs on this machine

## MODIFIED Requirements

### Requirement: The agent gate steers a direct heavy command only while the machine is saturated
`set-hook-heavy-run`, as a `PreToolUse` hook on Bash, SHALL refuse a command that starts a
recognised heavy run (test runners and coverage runs named in `heavy_runs.patterns`, with
built-in defaults) and is not already run through `set-run-heavy`, while this machine is
saturated, and always while `heavy_runs.prefer` is `remote`; the refusal SHALL tell the agent the
exact command to run instead. Under `remote` it steers every project's direct heavy command, an opted-out one
included: the runner then runs that one here within the local slots, so the preference also bounds
the machine's concurrent heavy runs. The refusal SHALL name the preference as its reason, never
claim an idle machine is saturated. Below saturation with `heavy_runs.prefer` `local`, or for any other
command, it SHALL allow. Any failure inside the gate SHALL allow.

#### Scenario: saturated, direct test run
- **WHEN** the machine is saturated and an agent runs `npm test`
- **THEN** the call is refused with `set-run-heavy -- npm test` as the way to run it

#### Scenario: room on the machine
- **WHEN** the machine has room, `heavy_runs.prefer` is `local`, and an agent runs `npm test`
- **THEN** the call runs unchanged

#### Scenario: the machine prefers a host
- **WHEN** `heavy_runs.prefer` is `remote` and an agent runs `npm test` on an idle machine
- **THEN** the call is refused with `set-run-heavy -- npm test` as the way to run it
