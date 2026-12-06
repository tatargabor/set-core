## ADDED Requirements

### Requirement: --local under prefer remote needs a stated reason
Where `heavy_runs.prefer` is `remote`, the project opted in and the tree can leave, `--local`
SHALL be refused with exit code 2 unless `--because "<reason>"` (or `--because=<reason>`) is
given. The refusal SHALL run nothing and SHALL say on stderr to drop `--local` or state why the
run must stay here. With a reason the run SHALL proceed as a local run and the ledger `why` SHALL
be `local only (--local): <reason>`, the reason with newlines removed and cut to 120 characters.
Where the machine does not prefer remote, the project has not opted in, or the tree cannot leave,
`--local` SHALL behave as before and need no reason. `--because` without `--local`, or with a reason that starts with `--`, SHALL exit 2. The refusal SHALL apply only when the project opted in and at least one registered host qualifies for it; with no such host, `--local` SHALL behave as before.

#### Scenario: --local without a reason is refused
- **WHEN** the machine prefers remote, the project opted in and is a git tree, and the run is `--local` with no `--because`
- **THEN** it exits 2 without running and stderr says to drop `--local` or give `--because`

#### Scenario: --local with a reason runs and is ledgered
- **WHEN** the same run is given `--because "needs a local service"`
- **THEN** it runs here and the ledger `why` is `local only (--local): needs a local service`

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

### Requirement: A wait for a full host is bounded
Under `heavy_runs.prefer` `remote`, a host counts as full only when all its slots are held AND it
is reachable and within its `max_load_per_core`; a host that is held and unreachable or overloaded
SHALL NOT cause a wait. A run waiting for a full host SHALL wait at most `heavy_runs.max_wait_s`
(machine-local, default 600 seconds, 0 = not at all), counted from the first such wait, across a
failed offload to another host too; the bound is on the time spent waiting, so an offload's own runtime does not count. After that it SHALL take a local slot when this machine has
room, the ledger `why` saying it waited N seconds for a full host, and otherwise keep waiting.
`--no-wait` SHALL still exit with code 75 against a full host.

#### Scenario: a full host that is unreachable
- **WHEN** the machine prefers remote, the project opted in, and the only host has its slots held and does not answer
- **THEN** the run takes a local slot when there is room and does not wait

#### Scenario: a full host over its load limit
- **WHEN** the only host has its slots held and a load per core above its limit
- **THEN** the run takes a local slot when there is room

#### Scenario: the wait ends
- **WHEN** a run has waited 700 seconds for a full host, `max_wait_s` is 600 and this machine has room
- **THEN** it takes a local slot and the ledger `why` says it waited 700 s for a full host

#### Scenario: a failed offload then a full host
- **WHEN** the first host fails with a transport error and the second host is full
- **THEN** the run waits at most `max_wait_s`, then runs on this machine when it has room

#### Scenario: a long failed offload does not use up the wait
- **WHEN** a run waited 5 seconds for full hosts, a slot freed, the offload ran 3000 seconds and failed, and the other host is still full
- **THEN** the run keeps waiting for that host for the rest of `max_wait_s`, and the ledger `why` names the time actually waited

#### Scenario: --no-wait
- **WHEN** `--no-wait` is given and the only host is full and reachable
- **THEN** the runner exits with code 75

## MODIFIED Requirements

### Requirement: A saturated machine offloads to a registered host with room, or waits
When this machine is saturated, the runner SHALL offload the run to the first host in
`heavy_runs.hosts` that the project may use and that has room: one of the host's `slots`
(default 2) is free — the slots of a host are held on THIS machine, which is the only one that
sends runs to it — and its load per core, measured over ssh within 10 seconds, is below the
host's `max_load_per_core` (default 0.7). When no host qualifies,
the runner SHALL wait, re-measuring at least every 30 seconds, until a local slot with room or a
host with room appears, and SHALL say once on stderr why it waits (under `heavy_runs.prefer` `remote`, a wait for a merely full host ends after `heavy_runs.max_wait_s` by taking a local slot, see the requirement on bounded waits). `--local` SHALL never offload;
`--no-wait` SHALL exit with code 75 instead of waiting. The runner SHALL print one stderr line
naming where the run went.

#### Scenario: saturated, host free
- **WHEN** this machine is saturated and the project opted in and the registered host has load per core 0.12
- **THEN** the run goes to that host and stderr names it

#### Scenario: saturated, nowhere to go
- **WHEN** this machine is saturated and the project has not opted in
- **THEN** the runner waits for a local slot and says why once

#### Scenario: an unreachable host
- **WHEN** the registered host does not answer ssh within 10 seconds
- **THEN** it does not qualify, and the decision falls to waiting

### Requirement: An offloaded run is the same tree, run the same way, with the same result
An offloaded run SHALL execute on the host the exact tree the caller has: every file git tracks
or would track (`git ls-files --cached --others --exclude-standard`) as it is in the working
tree, uncommitted changes included. It SHALL sync the tree with `rsync -a --delete` over ssh into
the host's per-project directory, `.git` included (lock files excepted: tests read HEAD and history), excluding exactly what git ignores
(`git ls-files --others --ignored --exclude-standard --directory`, anchored at the root): what
the tree no longer holds is deleted on the host, while ignored paths the host's prepare produced
(such as `node_modules`) are left there. It SHALL NOT push to any git remote. When the project sets
`heavy_runs.prepare` and the hash of the lockfiles present (`package-lock.json`,
`pnpm-lock.yaml`, `yarn.lock`, `uv.lock`, `poetry.lock`, `requirements*.txt`, or the files named by
`heavy_runs.prepare_key`) differs from the last prepare on that host, the runner SHALL run the
prepare command there first. It SHALL run the command in the same relative directory, through
the host's `executor`: `native` runs it in a login shell; `docker` runs it with
`docker run --rm` in the project's run image — the image built from the project's own Dockerfile
when it has one, else the project's `heavy_runs.image` — with the synced tree bind-mounted as the
working directory, as the caller's uid and with `HOME=/tmp`, the host's `/etc/passwd` and `/etc/group` mounted read-only (so that uid resolves to a name), under an init process and a name the runner can stop it by. It SHALL stream stdout and stderr and exit with the command's exit code. It SHALL NOT
forward the caller's environment; a host entry's `env` (facts of that host, e.g. where its browser
is) SHALL be set for every run there. The prepare SHALL be keyed by the lockfile hash, the
prepare command AND the run image's tag, recorded beside the synced tree (inside it `rsync --delete` would remove it). A failure to sync, build, prepare or start — a host's `before` hook refusing included — SHALL be
named on stderr, never reported as a pass, and the run SHALL be decided again without that host:
the next registered host that qualifies and has room, else the local decision (a slot or waiting; a wait for a full host is bounded by `heavy_runs.max_wait_s`, then this machine when it has room).

#### Scenario: uncommitted work is tested
- **WHEN** the caller has an uncommitted edit and a new untracked test file
- **THEN** the host runs the command against both

#### Scenario: a docker host
- **WHEN** the host's executor is `docker` and the project has a run image
- **THEN** the command runs in a container of that image with the synced tree as its working directory

#### Scenario: a docker host without an image
- **WHEN** the host's executor is `docker` and the project has neither its own Dockerfile nor a `heavy_runs.image`
- **THEN** that host does not qualify for the project

#### Scenario: the remote exit code is the result
- **WHEN** the command fails on the host with exit code 1
- **THEN** the runner exits 1

#### Scenario: shipping fails
- **WHEN** the rsync over ssh fails
- **THEN** the run is decided again without that host and the failure is named on stderr

#### Scenario: the first host is booked, a second one is free
- **WHEN** the first qualifying host's `before` hook refuses and a second registered host qualifies with room
- **THEN** the run goes to the second host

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
SHALL skip the hosts, and under `prefer remote` needs `--because` as its own requirement says.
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

### Requirement: Every run leaves a shape-only ledger entry
Each run SHALL append one line to a machine-local ledger: time, project, where it ran (`local`
or the host name), how long it waited, how long it ran, the exit code, and for a run that stayed
on this machine `why`: the short reason it did not leave. `why` MAY carry the caller's stated
`--because` reason, cut to 120 characters with newlines removed, and nothing else free-form. The
ledger SHALL NOT contain the command text, its output or the environment.

#### Scenario: an offloaded run is recorded
- **WHEN** a run finishes on a host with exit code 0 after 40 seconds
- **THEN** the ledger has one entry naming the host, 40 s and exit 0, and no command text

#### Scenario: a local run says why it stayed
- **WHEN** a run finishes in a local slot because no host qualified
- **THEN** the ledger line in the file carries a `why` naming the reason, and still no command text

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

The direct heavy runs that count against the local slots are counted one per process tree. A
recognised tree whose root is at least `DIRECT_RUN_MIN_AGE_S` (300 s) old and whose root plus all
its live descendants together used less than `DIRECT_RUN_IDLE_CPU_FRACTION` (1 %) of the root's
age in CPU time SHALL NOT be counted: it holds no slot. Age is measured on the boot clock. A tree
younger than the minimum age SHALL be counted, whatever its CPU use. An unreadable root or
descendant, or any error while judging the tree, SHALL count the tree: the judgement fails toward
busy, never toward a free slot. `set-run-heavy --status` SHALL name each recognised direct tree on
one short line (pid, the command word, age) and say whether it was counted or skipped as idle; it
SHALL NOT print a command line, a path or an argument; the command word is printed only when it is a plain program name (otherwise `?`). The count and the lines come from one process-table snapshot, and when the table cannot be read `--status` SHALL say so instead of printing a bare 0.

#### Scenario: saturated, direct test run
- **WHEN** the machine is saturated and an agent runs `npm test`
- **THEN** the call is refused with `set-run-heavy -- npm test` as the way to run it

#### Scenario: room on the machine
- **WHEN** the machine has room, `heavy_runs.prefer` is `local`, and an agent runs `npm test`
- **THEN** the call runs unchanged

#### Scenario: the machine prefers a host
- **WHEN** `heavy_runs.prefer` is `remote` and an agent runs `npm test` on an idle machine
- **THEN** the call is refused with `set-run-heavy -- npm test` as the way to run it

#### Scenario: a young tree counts
- **WHEN** a recognised test-runner tree is 299 seconds old and has used no CPU
- **THEN** it is counted as a direct heavy run

#### Scenario: an idle old tree does not count
- **WHEN** a recognised tree is 10 minutes old and its root and all descendants together used 0.15 % of that age in CPU
- **THEN** it is not counted and holds no local slot

#### Scenario: a thin launcher over a busy child counts
- **WHEN** a recognised tree's root used almost no CPU but one of its descendants is busy
- **THEN** the tree is counted

#### Scenario: an unreadable member counts (fail closed)
- **WHEN** the CPU time or age of the root or of one descendant cannot be read, or judging the tree raises
- **THEN** the tree is counted

#### Scenario: --status names what it counted
- **WHEN** `set-run-heavy --status` runs while one recognised tree is counted and an idle old one is skipped
- **THEN** it prints one line per tree with its pid, command word and age, the first marked counted and the second marked skipped as idle, and no command line, path or argument text
