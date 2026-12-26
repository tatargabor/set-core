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
be read, the count is unknown and counts as saturated: no local slot is taken on it (see the agent gate requirement for the bounded wait). `set-run-heavy --status` SHALL show the direct-run count beside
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
- **THEN** the machine counts as saturated: no local slot is taken, and the run goes to a host with room or waits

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

When the cause of saturation is an unreadable process table, the wait is bounded: the run waits at most `heavy_runs.max_wait_s` (default 600 s, 0 = not at all), counted together with any wait for a full host as one total, then takes a local slot if the runner's own slots have room (load and memory are still checked), and otherwise keeps waiting for a held slot, the wait's reason then naming the held slots. A host that has room is tried first, at every poll including the last. The ledger `why` SHALL say that the process table was unreadable and the total seconds waited. One warning per run, naming the cause (an exception type or an exit code, never output), is logged.

#### Scenario: saturated, host free
- **WHEN** this machine is saturated and the project opted in and the registered host has load per core 0.12
- **THEN** the run goes to that host and stderr names it

#### Scenario: saturated, nowhere to go
- **WHEN** this machine is saturated and the project has not opted in
- **THEN** the runner waits for a local slot and says why once

#### Scenario: an unreachable host
- **WHEN** the registered host does not answer ssh within 10 seconds
- **THEN** it does not qualify, and the decision falls to waiting

#### Scenario: an unreadable table with nowhere to go
- **WHEN** the process table is unreadable, the project has not opted in, and the run has waited `heavy_runs.max_wait_s` seconds in total
- **THEN** it takes a local slot and the ledger `why` says the process table was unreadable and ran locally after waiting that long in total

#### Scenario: the bound reached with every runner slot held
- **WHEN** the process table is unreadable, the wait has reached `heavy_runs.max_wait_s`, and every local slot is held by the runner
- **THEN** the run keeps waiting and says the slots are held

### Requirement: A project leaves the machine only by its own opt-in and platform
A run SHALL be offloaded only when the project's machine-local configuration sets
`heavy_runs.offload` to true, and only to a host whose `platform` is in the project's
`heavy_runs.platforms` (default: this machine's platform only). The project is the repository's
registered name; else the registered name of the main checkout a worktree belongs to; else the
registered project the tree declares in its own `.git/config` (`set-core.heavy-project`); else the
registered project with the same origin; else its top-level directory name. Only the local git
config is read for the declaration, which no clone carries, and a name that is not registered is
ignored. Hosts and project rules SHALL live in machine-local configuration and SHALL NOT be read
from the repository's content.

#### Scenario: not opted in
- **WHEN** a project has no `heavy_runs.offload` setting
- **THEN** its runs never leave this machine

#### Scenario: platform mismatch
- **WHEN** a project opted in but declares only `linux`, and the only host is `darwin`
- **THEN** the run is not offloaded

#### Scenario: a release extract declares its source
- **WHEN** a fresh unregistered repository sets `set-core.heavy-project` to an opted-in project
- **THEN** it runs under that project's platforms and prepare

#### Scenario: a clone carries no declaration
- **WHEN** a tree with a declaration is cloned
- **THEN** the clone does not name that project through it

### Requirement: An offloaded run is the same tree, run the same way, with the same result
An offloaded run SHALL execute on the host the exact tree the caller has: every file git tracks
or would track (`git ls-files --cached --others --exclude-standard`) as it is in the working
tree, uncommitted changes included. It SHALL sync the tree with `rsync -a --delete` over ssh into
the host's per-project directory, `.git` included (lock files excepted: tests read HEAD and history), excluding exactly what git ignores
(`git ls-files --others --ignored --exclude-standard --directory`, anchored at the root, and recursively for any non-ignored submodule or nested git repository, B-371; unreadable directories or broken nested `.git` entries fail closed): what
the tree no longer holds is deleted on the host, while ignored paths the host's prepare produced
(such as `node_modules`) are left there. It SHALL NOT push to any git remote. When the project sets
`heavy_runs.prepare` and either the hash of the lockfiles present (`package-lock.json`,
`pnpm-lock.yaml`, `yarn.lock`, `uv.lock`, `poetry.lock`, `requirements*.txt`, or the files named by
`heavy_runs.prepare_key`) differs from the last prepare on that host OR any non-empty install directory recorded in the prepare mark's companion manifest (`<mark>.dirs`, scanned up to depth 8 under `INSTALL_DIRS`) is missing or empty on the host (B-369), the runner SHALL run the
prepare command there first. It SHALL run the command in the same relative directory, through
the host's `executor`: `native` runs it in a login shell; `docker` runs it with
`docker run --rm` in the project's run image — the image built from the project's own Dockerfile
when it has one, else the project's `heavy_runs.image` — with the synced tree bind-mounted as the
working directory, as the caller's uid and with `HOME=/tmp`, the host's `/etc/passwd` and `/etc/group` mounted read-only (so that uid resolves to a name), under an init process and a name the runner can stop it by. It SHALL stream stdout and stderr and exit with the command's exit code. It SHALL NOT
forward the caller's environment; a host entry's `env` (facts of that host, e.g. where its browser
is) SHALL be set for every run there. The prepare SHALL be keyed by the lockfile hash, the
prepare command AND the run image's tag, recorded beside the synced tree (inside it `rsync --delete` would remove it). A failure to sync, build, or start — a host's `before` hook refusing or a dropped ssh connection (exit 255) included — SHALL be
named on stderr, never reported as a pass, and the run SHALL be decided again without that host:
the next registered host that qualifies and has room, else the local decision (a slot or waiting; a wait for a full host is bounded by `heavy_runs.max_wait_s`, then this machine when it has room).
A failed `prepare` command SHALL try any remaining qualifying host; if no other qualifying host can take the run, it SHALL exit immediately with the prepare's own exit code and message instead of falling back to a local run in an unprepared tree (B-422).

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

The direct heavy runs that count against the local slots are counted one per process tree. A
recognised tree whose root is at least `DIRECT_RUN_MIN_AGE_S` (300 s) old and whose root plus all
its live descendants together used less than `DIRECT_RUN_IDLE_CPU_FRACTION` (1 %) of the root's
age in CPU time SHALL NOT be counted: it holds no slot. Age is measured on the boot clock. A tree
younger than the minimum age SHALL be counted, whatever its CPU use. An unreadable root or
descendant, or any error while judging the tree, SHALL count the tree: the judgement fails toward
busy, never toward a free slot. `set-run-heavy --status` SHALL name each recognised direct tree on
one short line (pid, the command word, age) and say whether it was counted or skipped as idle; it
SHALL NOT print a command line, a path or an argument; the command word is printed only when it is a plain program name (otherwise `?`). The count and the lines come from one process-table snapshot, and when the table cannot be read `--status` SHALL say so instead of printing a bare 0, and that the unreadable table is counted as saturated.

An unreadable process table (listing fails, or judging it raises) SHALL count as saturated: the count is unknown, not zero, no local slot is taken on it, and the gate treats the machine as saturated. The gate's refusal SHALL state the longest wait that costs. The bound on the runner's wait is stated once, in the requirement "A saturated machine offloads to a registered host with room, or waits".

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

#### Scenario: an unreadable table is saturated
- **WHEN** listing processes fails, the load per core is 0.2 and no slot is held
- **THEN** the runner takes no local slot, the run goes to a host with room, and the agent gate refuses a direct heavy command, its refusal naming the longest wait (`heavy_runs.max_wait_s`)

#### Scenario: a run that cannot offload still starts after the bound
- **WHEN** the process table stays unreadable, the project cannot go to a host, and the run has waited `heavy_runs.max_wait_s` seconds
- **THEN** it takes a local slot, and the ledger `why` says the process table was unreadable and ran locally after waiting that long in total

### Requirement: Every run leaves a shape-only ledger entry
Each run SHALL append one line to a machine-local ledger: time, project, tree (the synced copy /
worktree name, B-421), `host_dir` (for remote runs and remote prepare failures, the host copy directory, B-372), where it ran (`local`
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

### Requirement: A run is bounded in time, and a stop reaches its whole tree
A run SHALL be stopped when it passes `heavy_runs.max_run_s` seconds (default 3600; per project
through `set-config set heavy_runs.max_run_s <s> --project <name>`; 0 means no limit; a negative or non-finite value means no limit and is logged),
and the runner SHALL exit 124 and say so on stderr. When the
runner is interrupted — Ctrl-C, SIGTERM or SIGHUP — it SHALL stop the run and exit 130. A stop SHALL
reach the command's whole process tree, not only its shell: a local run is started in its own
process group and the group is sent TERM, then KILL if any member of the group — not only its
leader — is left after a grace period. A remote run SHALL record
its process group in a file beside the synced trees (`<root>/.set-heavy-runs/<run>`), export
`SET_HEAVY_RUN_TAG=<run>` to its command, clean up any remaining processes in its group or
carrying `SET_HEAVY_RUN_TAG=<run>` (on hosts with `/proc`) when the command exits (B-420), and
remove the record; a command whose group cannot be recorded SHALL NOT start (exit 125). A stop
SHALL verify that a recorded process group still belongs to `<run>` before signalling it, send
TERM then KILL after the grace period to both the verified group and any `/proc` tag matches over
a second ssh connection; the run and the stop SHALL run in `bash` whatever the host's login shell.
A stop that cannot reach the host SHALL say so on stderr, name the record, and record a local
pending stop so the next run reaching that host retries it (B-412). The prepare command SHALL run the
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

#### Scenario: a finished remote run leaves a detached child behind (B-420)
- **WHEN** a remote run on a Linux host spawns a `setsid`-detached child and exits
- **THEN** the post-exit cleanup terminates the detached child via `SET_HEAVY_RUN_TAG`, preserves the command's exit code, and removes the run record

#### Scenario: a stop while the host is unreachable is retried on the next run (B-412)
- **WHEN** `stop_remote` fails because the host is unreachable
- **THEN** a pending stop is recorded locally and the next run reaching that host sweeps it, killing the verified group and tagged descendants without signalling any unrelated reused PGID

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

### Requirement: A built tree's copy leaves the host with its run
A tree that carries the declaration and is neither a registered checkout nor a worktree of one
SHALL have its synced copy and prepare mark removed from the host when its run ends, whether the
run passed, failed or was stopped. Runs of one tree share the copy and the last one out removes it.
A failed removal, or a runner killed before it, SHALL leave a record on this machine, and the next
run to that host SHALL remove the copy; the failure is named on stderr. No image SHALL be built from
a built tree's content. A registered project's copies SHALL be kept.

#### Scenario: the run fails
- **WHEN** a built tree's run on a host exits non-zero
- **THEN** its copy is removed from the host

#### Scenario: two runs of one tree
- **WHEN** one of two concurrent runs of a built tree ends
- **THEN** the copy stays until the other ends

### Requirement: A sync leaves what the host installed
A sync SHALL NOT delete an install directory (`node_modules`, `.venv`) the host's copy ignores and
the local tree does not hold. Every other path the tree does not hold is deleted as before.

#### Scenario: the tree has no dependencies locally
- **WHEN** the host's copy holds a prepared `node_modules` and the local tree has none
- **THEN** the next sync leaves it in place and still deletes a tracked file the tree dropped

### Requirement: The gate's default forms tell a suite or a build from a single check
The built-in patterns SHALL cover a package manager's `test`, `check`, `coverage`, `lint`,
`typecheck` and `build` scripts with flags before or after `run`, `tsc` as a command, and
`next build`. They SHALL allow `check:<name>` and `node --test` naming one to three test files and
no glob, directory or coverage option. A refusal of a build SHALL say that built files are not
copied back and how to build here.

#### Scenario: one test file
- **WHEN** the machine prefers a host and an agent runs `node --test src/a.test.ts`
- **THEN** the call runs unchanged

#### Scenario: a build
- **WHEN** an agent runs `npm run build` directly
- **THEN** it is refused, and the refusal says the built files are not copied back

### Requirement: A project can skip a registered host
The project's machine-local `heavy_runs.skip_hosts` SHALL list host names that project never uses. A
listed host SHALL NOT qualify for the project, and the skip reason SHALL say so.

#### Scenario: a skipped host
- **WHEN** the only registered host is in the project's `heavy_runs.skip_hosts`
- **THEN** the run is not offloaded there and the reason names `heavy_runs.skip_hosts`

### Requirement: A host short of disk space takes no run
Before syncing a tree to a host, the runner SHALL read the free space of the host's copy root, home
directory and `/tmp`. When the smallest is under the host's `min_free_gb` (default 3; 0 turns the
check off), the runner SHALL NOT run there, SHALL say how much is free, and SHALL go on to the next
host as for any failed offload. Space that cannot be read SHALL NOT refuse the host. Before it refuses, the runner SHALL remove idle copies of
trees that still exist on this machine, least recently used first, until the host has twice
`min_free_gb`; it SHALL NOT remove the run's own copy or a copy another run holds.

#### Scenario: A full host gives up an idle copy
- **WHEN** a host is under `min_free_gb` and holds an idle copy of a tree that is still on this machine
- **THEN** the copy is removed, and the host takes the run once enough space is free

#### Scenario: A full host
- **WHEN** a chosen host has less free than its bound on `/tmp` or where the copies go
- **THEN** nothing is synced or run there, the message names the host and the free space, and another host or this machine takes the run

#### Scenario: Space cannot be read
- **WHEN** the free-space question gets no readable answer
- **THEN** the run goes on as before

### Requirement: A removed worktree's copy leaves the host
The runner SHALL record the source tree of each copy it syncs, other than a project's own checkout.
Before a run on a host, and before the free-space check, it SHALL remove the recorded copies there
whose source tree no longer exists on this machine, with their prepare marks. A copy with a changed
or untracked file whose content the main repository does not have SHALL be kept, and the runner
SHALL say so once. A copy that cannot be checked SHALL be left for a later run, and a copy a run
is using SHALL NOT be removed.

#### Scenario: The worktree was removed
- **WHEN** a recorded tree is gone and the repository has all content of the copy's changed files
- **THEN** the copy and its prepare mark are removed from the host before the next run there

#### Scenario: The copy is the only trace
- **WHEN** the copy of a gone tree holds content the repository does not have
- **THEN** the copy stays and the run names it

### Requirement: A host hook can tell runs apart

The `before` and `after` commands of a host SHALL get `SET_HEAVY_RUNNER_PID`, the pid of the runner process of that
run, so that a host with more than one slot can count its holders.

#### Scenario: Two runs on one host
- **WHEN** two runners use a host at once
- **THEN** each hook call carries its own runner's pid
