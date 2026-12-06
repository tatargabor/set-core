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
