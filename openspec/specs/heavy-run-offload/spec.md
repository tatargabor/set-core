# heavy-run-offload Specification

## Purpose

Heavy commands (test suites, coverage, builds) run through one machine-level runner that keeps them in bounded local slots while this machine has room, offloads them to a registered host the project opted into when it does not, bounds every run in time, and stops a run's whole process tree on a limit or an interrupt.

## IN SCOPE
- Running a heavy command through one machine-level runner that decides where it runs
- Local slots, and when this machine counts as saturated
- Offloading a run to a registered remote host: shipping the tree, preparing dependencies, running, streaming, exit code
- Per-project opt-in and platform declaration; hosts in machine-local configuration
- A gate that steers an agent's direct heavy command to the runner while the machine is saturated
- A shape-only ledger of runs

## OUT OF SCOPE
- Scheduling across hosts beyond "first registered host with room"
- Forwarding secrets, environment or credentials to a host
- Running a project's production, deploy or live-data steps anywhere
- Windows hosts
- Making every heavy command go through the runner when the machine has room

## Requirements

### Requirement: A heavy run runs locally only while this machine has room
`set-run-heavy -- <command>` SHALL run the command in the current directory on this machine when
a local slot is free and the machine is not saturated. Saturated means any of: load average over
one minute per core above `heavy_runs.max_load_per_core` (default 0.75); available memory below
`heavy_runs.min_mem_available_pct` percent of total (default 15); every one of
`heavy_runs.local_slots` slots (default 2) taken, where a slot is taken either by a heavy run held
through the runner or by a direct heavy run. A direct heavy run is a process on this machine whose
command line the agent gate recognises as a heavy command, counted once per process tree, and not
counted when it runs under `set-run-heavy` or is an ancestor of the process making the check. The
count is read from the live process table at the moment of the check, so heavy commands started
within the same minute are seen even while the load average still lags; if the process table cannot
be read, no direct run is counted. `set-run-heavy --status` SHALL show the direct-run count beside
the held slots. A slot SHALL be held for the
whole run and released when the run ends, however it ends. Each local slot SHALL run its
command on its own set of `heavy_runs.cpus_per_slot` CPUs (default 8; disjoint between slots
where the machine has enough), so that every child inherits the affinity and runtimes that size
their worker pools by the CPUs they may use start fewer workers. The local run SHALL inherit the
caller's standard streams and the runner SHALL exit with the command's exit code.

#### Scenario: room on this machine
- **WHEN** a slot is free, the load per core is 0.3 and 40 % of memory is available
- **THEN** the command runs here and the runner exits with its exit code

#### Scenario: slots full
- **WHEN** both local slots are held by other heavy runs
- **THEN** the run does not start locally

#### Scenario: a slot bounds a CPU-sized worker pool
- **WHEN** a local slot runs `npm test`, whose test runner sizes its workers by the available CPUs
- **THEN** the runner sees at most `heavy_runs.cpus_per_slot` CPUs

#### Scenario: a crashed run frees its slot
- **WHEN** a heavy run holding a slot is killed
- **THEN** the slot is free for the next run without any clean-up step

#### Scenario: direct runs take the slots
- **WHEN** the load per core is 0.2, no slot is held through the runner, and two heavy commands started directly by agents in the last 20 seconds are still running, with `heavy_runs.local_slots` 2
- **THEN** the machine counts as saturated: the runner does not start a third run locally and the agent gate refuses a third direct heavy command

#### Scenario: one direct run leaves room for a targeted test
- **WHEN** one direct heavy run is going, no slot is held, and `heavy_runs.local_slots` is 2
- **THEN** a direct one-file test command is admitted without waiting for a slot

#### Scenario: a run through the runner is not counted twice
- **WHEN** a run started through `set-run-heavy` holds one local slot and its test processes are running
- **THEN** it counts as one taken slot, not two

#### Scenario: the process table cannot be read
- **WHEN** listing processes fails
- **THEN** no direct run is counted and the check falls back to load, memory and held slots

### Requirement: A saturated machine offloads to a registered host with room, or waits
When this machine is saturated, the runner SHALL offload the run to the first host in
`heavy_runs.hosts` that the project may use and that has room: one of the host's `slots`
(default 2) is free — the slots of a host are held on THIS machine, which is the only one that
sends runs to it — and its load per core, measured over ssh within 10 seconds, is below the
host's `max_load_per_core` (default 0.7). When no host qualifies,
the runner SHALL wait, re-measuring at least every 30 seconds, until a local slot with room or a
host with room appears, and SHALL say once on stderr why it waits. `--local` SHALL never offload;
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

### Requirement: A project leaves the machine only by its own opt-in and platform
A run SHALL be offloaded only when the project's machine-local configuration sets
`heavy_runs.offload` to true, and only to a host whose `platform` is in the project's
`heavy_runs.platforms` (default: this machine's platform only). The project is the repository's
registered name, or its top-level directory name when unregistered. Hosts and project rules
SHALL live in machine-local configuration and SHALL NOT be read from the repository.

#### Scenario: not opted in
- **WHEN** a project has no `heavy_runs.offload` setting
- **THEN** its runs never leave this machine

#### Scenario: platform mismatch
- **WHEN** a project opted in but declares only `linux`, and the only host is `darwin`
- **THEN** the run is not offloaded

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
the next registered host that qualifies and has room, else the local decision (a slot or waiting).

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

### Requirement: Every run leaves a shape-only ledger entry
Each run SHALL append one line to a machine-local ledger: time, project, where it ran (`local`
or the host name), how long it waited, how long it ran, and the exit code. The ledger SHALL NOT
contain the command text, its output or the environment.

#### Scenario: an offloaded run is recorded
- **WHEN** a run finishes on a host with exit code 0 after 40 seconds
- **THEN** the ledger has one entry naming the host, 40 s and exit 0, and no command text

### Requirement: A run is bounded in time, and a stop reaches its whole tree
A run SHALL be stopped when it passes `heavy_runs.max_run_s` seconds (default 3600; per project
through `set-config set heavy_runs.max_run_s <s> --project <name>`; 0 means no limit; a negative or non-finite value means no limit and is logged),
and the runner SHALL exit 124 and say so on stderr. When the
runner is interrupted — Ctrl-C, SIGTERM or SIGHUP — it SHALL stop the run and exit 130. A stop SHALL
reach the command's whole process tree, not only its shell: a local run is started in its own
process group and the group is sent TERM, then KILL if any member of the group — not only its
leader — is left after a grace period. A remote run SHALL record
its process group in a file beside the synced trees (`<root>/.set-heavy-runs/<run>`), removed when
the command ends; a command whose group cannot be recorded SHALL NOT start (exit 125). A stop SHALL
send TERM, then KILL if the group is not empty after the grace period, over a second ssh
connection; the run and the stop SHALL run in `bash` whatever the host's login shell. A stop that
cannot reach the host SHALL say so on stderr and name the record. The prepare command SHALL run the
same way, with its own limit; a prepare stopped at it is a transport failure. A docker run SHALL be started with `--init` and a name, and
a stop SHALL also `docker kill` it. When ssh itself fails (exit 255) the runner SHALL send the stop,
because the command may still run on the host.

#### Scenario: a hung remote run
- **WHEN** a run on a host passes its limit
- **THEN** the runner exits 124 and no process of that run is left on the host

#### Scenario: the runner is terminated
- **WHEN** the runner gets SIGTERM while its command runs on a host
- **THEN** it exits 130 and no process of that run is left on the host, and the host slot is free

#### Scenario: a local run's workers
- **WHEN** a local run that started worker processes passes its limit
- **THEN** the workers are stopped too, not only the shell that started them

#### Scenario: no limit
- **WHEN** `heavy_runs.max_run_s` is 0
- **THEN** the run is never stopped for its duration

### Requirement: A project builds its own run image on a base set-core provides
set-core SHALL provide a base run image definition containing a Linux userland with `git`,
`bash`, `curl`, CA certificates and `uv`, and nothing specific to one project's language version
or framework. A project MAY commit its own Dockerfile — at `heavy_runs.dockerfile` when set, else
`.set-run-image/Dockerfile` — which receives the base image through the build argument
`SET_BASE`. Before a run on a docker host, the runner SHALL resolve the project's image tag
`set-heavy-<project>:<hash>`, where the hash covers every file in the Dockerfile's directory and the
base tag `set-heavy-base:<hash of the base definition>`, and SHALL build on the host only what the
host does not already have: the base (its definition sent over the connection, no context), then
the project image from its directory in the synced tree. An unchanged definition SHALL cost no
build. A project's Dockerfile SHALL take precedence over `heavy_runs.image`. The build SHALL run
under the prepare's time limit and stop path, and a failed or stopped build SHALL be a transport
failure, never a pass.

#### Scenario: first run on a host
- **WHEN** a project with `.set-run-image/Dockerfile` runs on a docker host that has neither image
- **THEN** the host builds the base, then the project image, and the run uses the project image

#### Scenario: nothing changed
- **WHEN** the same project runs again with the same Dockerfile directory and base definition
- **THEN** nothing is built

#### Scenario: the project changed its Dockerfile
- **WHEN** a file in the Dockerfile's directory changed since the last run
- **THEN** the project image is built again under a new tag, the base is not rebuilt, and the prepare runs again

#### Scenario: a build fails
- **WHEN** the project image fails to build on the host
- **THEN** the run falls back to the local decision and the failure is named on stderr

### Requirement: A host can make room before a run and give it back after
A host entry MAY carry a `before` and an `after` command, run in `bash` on the machine that runs
`set-run-heavy` — where external state such as a booking lives — with `SET_HEAVY_HOST` and
`SET_HEAVY_SSH` set and their output on stderr; they reach the host themselves. `before` SHALL run before anything else of the run there; a non-zero exit
or a timeout (600 s) SHALL mean the host refuses this run. `after` SHALL run once `before` has
started, whatever happened next — a refusal, a failure, a stop or an interrupt included — so both
commands must be idempotent; a failing `after` SHALL be named on stderr and SHALL NOT change the
run's exit code. What the commands do (for example shutting down a VM the host runs, when an
external booking says it is free) belongs to the host, not to set-core.

#### Scenario: the host makes room
- **WHEN** a host's `before` exits 0
- **THEN** the run proceeds there and `after` runs when it ends

#### Scenario: the host is booked
- **WHEN** a host's `before` exits non-zero
- **THEN** nothing of the run starts there, `after` still runs, and the run is decided again without that host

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
