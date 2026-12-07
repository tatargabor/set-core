## RENAMED Requirements

- FROM: `### Requirement: --local under prefer remote needs a stated reason`
- TO: `### Requirement: --local under prefer remote is ignored where a host can take the run`

## MODIFIED Requirements

### Requirement: A machine may send heavy runs to a host first
`heavy_runs.prefer`, machine-local, SHALL be `local` (the default) or `remote`. With `local` the
runner SHALL decide as it always has: this machine first while it has room, then a host. With
`remote`, for a project that opted in and a tree that may leave, the runner SHALL try the
registered hosts first in their order, with the same qualification, slots and load limits. When
a host is full (all slots held, reachable, within its load limit) the runner SHALL wait for it,
re-evaluating the hosts on every poll, for at most `heavy_runs.max_wait_s`, and SHALL NOT take a
local slot meanwhile. When no host could take the run (none registered, unreachable, overloaded,
platform mismatch, refused) or the wait has ended, it SHALL run on this machine, still bounded by
`heavy_runs.local_slots` and the saturation limits; otherwise it SHALL wait. A project that has not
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

### Requirement: --local under prefer remote is ignored where a host can take the run
Where `heavy_runs.prefer` is `remote`, the tree can leave, the project opted in and at least one
registered host qualifies for it, `--local` SHALL be ignored: the run SHALL be decided exactly as
one without the flag, with no `--because` needed. The runner SHALL say on stderr that `--local` was
ignored, and the ledger `why` SHALL begin `--local ignored`, followed by the `--because` reason when
one was given. The one exception is a command whose text names a path only this machine has
(its home directory as `~`, `$HOME` or in full, the tree's own absolute path, or an existing file
under `/tmp`): it cannot work on a host, so `--local` is honoured for
it. An honoured `--local` there SHALL be refused with exit code 2 unless `--because "<reason>"` (or
`--because=<reason>`) is given; the refusal SHALL run nothing. With a reason the ledger `why` SHALL
be `local only (--local): <reason>`, the reason with newlines removed and cut to 120 characters.
Where the machine does not prefer remote, the project has not opted in, the tree cannot leave or no
host qualifies, `--local` SHALL be honoured and need no reason. `--because` without `--local`, or
with a reason that starts with `--`, SHALL exit 2. The gate's refusal SHALL say not to add `--local`.

#### Scenario: --local is ignored where a host can take the run
- **WHEN** the machine prefers remote, the project opted in with a qualifying host, and the run is `--local`
- **THEN** it is decided as a run without the flag, stderr says `--local` was ignored, and the ledger `why` begins `--local ignored`

#### Scenario: --local without a reason is refused
- **WHEN** the same conditions hold, the command names a path only this machine has, and no `--because` is given
- **THEN** it exits 2 without running

#### Scenario: --local with a reason runs and is ledgered
- **WHEN** that run is given `--because "needs a local file"`
- **THEN** it runs here and the ledger `why` is `local only (--local): needs a local file`

#### Scenario: no reason needed elsewhere
- **WHEN** the machine prefers local, or the project has not opted in, or the tree is not a git tree
- **THEN** `--local` runs without `--because`

#### Scenario: --because alone
- **WHEN** `--because "x"` is given without `--local`
- **THEN** it exits 2

#### Scenario: no host could take the run
- **WHEN** the machine prefers remote, the project opted in, and no registered host qualifies (none registered, or none on a matching platform)
- **THEN** `--local` runs without `--because`

#### Scenario: a reason that is another option
- **WHEN** the arguments are `--because --local`
- **THEN** it exits 2, because `--local` is not a reason

### Requirement: Every run leaves a shape-only ledger entry
Each run SHALL append one line to a machine-local ledger: time, project, where it ran (`local`
or the host name), how long it waited, how long it ran, the exit code, and for a run that stayed
on this machine `why`: the short reason it did not leave. `why` MAY carry the caller's stated
`--because` reason, cut to 120 characters with newlines removed, and nothing else free-form. The
ledger SHALL NOT contain the command text, its output or the environment.
An entry for a run whose `--local` was ignored SHALL carry a `why` beginning `--local ignored`,
wherever it ran, a host included.

#### Scenario: an offloaded run is recorded
- **WHEN** a run finishes on a host with exit code 0 after 40 seconds
- **THEN** the ledger has one entry naming the host, 40 s and exit 0, and no command text

#### Scenario: a local run says why it stayed
- **WHEN** a run finishes in a local slot because no host qualified
- **THEN** the ledger line in the file carries a `why` naming the reason, and still no command text
