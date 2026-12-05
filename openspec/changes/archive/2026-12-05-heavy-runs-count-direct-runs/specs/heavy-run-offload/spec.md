## MODIFIED Requirements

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
