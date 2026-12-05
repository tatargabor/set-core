## 1. Measurement and configuration (core: `lib/set_orch/heavy_runs.py`)

- [x] 1.1 Machine measurement: load per core (`/proc/loadavg` + affinity-aware CPU count), available memory percent (`/proc/meminfo`), each injectable for tests [REQ: a-heavy-run-runs-locally-only-while-this-machine-has-room]
- [x] 1.2 Configuration readers over `set_orch.local_config`: thresholds, `local_slots`, `cpus_per_slot`, `hosts` (JSON list: name, ssh, root, executor, platform, slots, max_load_per_core), per-project `offload`, `platforms`, `image`, `prepare`, `prepare_key`, `patterns`; malformed values log a warning and fall back to defaults [REQ: a-project-leaves-the-machine-only-by-its-own-opt-in-and-platform]
- [x] 1.3 Project identity: registered name from the project registry by path, else the repository's top-level directory name [REQ: a-project-leaves-the-machine-only-by-its-own-opt-in-and-platform]

## 2. Local slots

- [x] 2.1 Slot files under the machine-local state dir, held with a non-blocking `flock` for the whole run; a killed holder frees its slot [REQ: a-heavy-run-runs-locally-only-while-this-machine-has-room]
- [x] 2.2 CPU set per slot (disjoint where enough CPUs), the command run under `taskset -c`; standard streams inherited; exit code passed through [REQ: a-heavy-run-runs-locally-only-while-this-machine-has-room]

## 3. The decision and waiting

- [x] 3.1 Decide: local slot with room → local; else qualifying host (opt-in, platform, image for docker, free host slot, measured load) → offload; else wait, re-measuring every 30 s, one stderr line saying why; `--local`, `--no-wait` (exit 75) [REQ: a-saturated-machine-offloads-to-a-registered-host-with-room-or-waits]
- [x] 3.2 Remote load probe over ssh, bounded at 10 s; unreachable means not qualifying [REQ: a-saturated-machine-offloads-to-a-registered-host-with-room-or-waits]

## 4. Offload transport and executors

- [x] 4.1 Sync: `rsync -a --delete --exclude=/.git/**.lock --exclude-from=<git's ignored list, root-anchored>` to `<root>/<project>/` over ssh [REQ: an-offloaded-run-is-the-same-tree-run-the-same-way-with-the-same-result]
- [x] 4.2 Prepare when the lockfile hash differs from the host's recorded one (recorded on the host after a successful prepare) [REQ: an-offloaded-run-is-the-same-tree-run-the-same-way-with-the-same-result]
- [x] 4.3 Executors: `native` (`bash -lc` in the synced dir + relative cwd), `docker` (`docker run --rm --init --name <run> --user <uid:gid> -v dir:/w -w /w/<rel> -e <host env> <image> sh -c`); stream output, return the exit code; no environment forwarded [REQ: an-offloaded-run-is-the-same-tree-run-the-same-way-with-the-same-result]
- [x] 4.4 A failed sync, prepare or start falls back to the local decision and is named on stderr [REQ: an-offloaded-run-is-the-same-tree-run-the-same-way-with-the-same-result]

## 5. CLI, gate, ledger

- [x] 5.1 `bin/set-run-heavy` (`-- <command>`, `--local`, `--no-wait`, `--status` listing slots, hosts and their measured room) [REQ: a-saturated-machine-offloads-to-a-registered-host-with-room-or-waits]
- [x] 5.2 `bin/set-hook-heavy-run`: PreToolUse Bash gate; refuses a recognised heavy command not already through the runner only while saturated, naming the rewrite; any error allows [REQ: the-agent-gate-steers-a-direct-heavy-command-only-while-the-machine-is-saturated]
- [x] 5.3 Ledger: one JSON line per run (time, project, where, wait_s, run_s, exit), no command text or output [REQ: every-run-leaves-a-shape-only-ledger-entry]

## 6. Tests and rollout

- [x] 6.1 Unit tests for decision, slots, CPU sets, opt-in/platform/image rules, gate, ledger shape; a test that proves the stash-and-rerun property for the decision [REQ: a-saturated-machine-offloads-to-a-registered-host-with-room-or-waits]
- [x] 6.2 Live check against the registered macOS host: an uncommitted edit and an untracked file reach the host, the remote exit code comes back, the second run syncs incrementally — measured 2026-12-05 on a scratch repo under forced saturation: the untracked test ran, the edit was on the host, `uname -s; exit 4` printed Darwin and returned 4, both runs 0.6 s, ledger rows named the host with no command text; the docker executor's generated command ran against `node:22-alpine` locally (2 tests passed in `/w/sub`, uid 1000, exit 5 returned) [REQ: an-offloaded-run-is-the-same-tree-run-the-same-way-with-the-same-result]
- [x] 6.3 Wire the gate into set-core's own `.claude/settings.json`; document the keys in the capability guide [REQ: the-agent-gate-steers-a-direct-heavy-command-only-while-the-machine-is-saturated]

## 7. Run limit and whole-tree stop (core: `lib/set_orch/heavy_runs.py`, `bin/set-run-heavy`)

Added 2026-12-05 after a live run: a consumer's browser tests hung on the macOS host (pass locally on the same commit), the run held the host slot with no end, and killing the runner left every remote worker running.

- [x] 7.1 `heavy_runs.max_run_s` (default 3600, per project, 0 = none); a run past it is stopped, exit 124 [REQ: a-run-is-bounded-in-time-and-a-stop-reaches-its-whole-tree]
- [x] 7.2 Local runs in their own process group; timeout and interrupt stop the group TERM → KILL; SIGTERM/SIGHUP handled like Ctrl-C, exit 130 [REQ: a-run-is-bounded-in-time-and-a-stop-reaches-its-whole-tree]
- [x] 7.3 Remote runs record their pgid beside the synced trees; a stop over a second ssh in `bash` (dash and macOS `sh` spell a group kill differently — measured); docker runs get `--init` and a name; ssh exit 255 sends the stop [REQ: a-run-is-bounded-in-time-and-a-stop-reaches-its-whole-tree]
- [x] 7.4 Tests: local limit and SIGTERM kill a grandchild; a remote stop through a `setsid sh` stand-in for sshd kills the group and removes the record; mutation-checked (no `start_new_session` → 2 fail; no kill in the stop script → 1 fails). Live on the macOS host 2026-12-05: a hanging browser test file with limit 60 s → exit 124 at 71.7 s, 0 processes left, record removed; SIGTERM to the runner after 25 s → exit 130, 4 remote workers before, 0 after, slot free [REQ: a-run-is-bounded-in-time-and-a-stop-reaches-its-whole-tree]
- [x] 7.5 Review fixes (Sonnet review of the diff, 2026-12-05): the stop polls the GROUP and KILLs a TERM-ignoring worker (it waited on the leader only); prepare runs grouped with its own limit; the handler shields before its first print; a stop whose ssh fails says so (exit 255 was logged as success); `max_run_s` < 0 / nan / inf = no limit; the run itself in `bash -c`; a run whose group cannot be recorded does not start (125); docker with an absolute root mounts that root (it mounted `$HOME//srv/…`). Tests use a TERM-ignoring worker; mutations: no group KILL locally → 2 fail, no KILL in the remote stop → 2 fail (a first version of the worker made `$!` a subshell and hid the remote mutation — caught by counting orphans). Live again after the rework: limit 30 s → 124 at 31.5 s, 0 left; SIGTERM → 130, 5 remote processes → 0; a normal `exit 7` → 7, no record left [REQ: a-run-is-bounded-in-time-and-a-stop-reaches-its-whole-tree]

## Acceptance Criteria (from spec scenarios)

- [x] AC-1: WHEN a slot is free, load per core 0.3, 40 % memory available THEN the command runs here and the runner exits with its exit code [REQ: a-heavy-run-runs-locally-only-while-this-machine-has-room, scenario: room-on-this-machine]
- [x] AC-2: WHEN both local slots are held THEN the run does not start locally [REQ: a-heavy-run-runs-locally-only-while-this-machine-has-room, scenario: slots-full]
- [x] AC-3: WHEN a local slot runs a CPU-sized test runner THEN it sees at most cpus_per_slot CPUs [REQ: a-heavy-run-runs-locally-only-while-this-machine-has-room, scenario: a-slot-bounds-a-cpu-sized-worker-pool]
- [x] AC-4: WHEN a run holding a slot is killed THEN the slot is free with no clean-up [REQ: a-heavy-run-runs-locally-only-while-this-machine-has-room, scenario: a-crashed-run-frees-its-slot]
- [x] AC-5: WHEN saturated, opted in, host load per core 0.12 THEN the run goes to the host and stderr names it [REQ: a-saturated-machine-offloads-to-a-registered-host-with-room-or-waits, scenario: saturated-host-free]
- [x] AC-6: WHEN saturated and not opted in THEN it waits for a local slot and says why once [REQ: a-saturated-machine-offloads-to-a-registered-host-with-room-or-waits, scenario: saturated-nowhere-to-go]
- [x] AC-7: WHEN the host does not answer ssh in 10 s THEN it does not qualify [REQ: a-saturated-machine-offloads-to-a-registered-host-with-room-or-waits, scenario: an-unreachable-host]
- [x] AC-8: WHEN a project has no offload setting THEN its runs never leave [REQ: a-project-leaves-the-machine-only-by-its-own-opt-in-and-platform, scenario: not-opted-in]
- [x] AC-9: WHEN opted in for linux only and the host is darwin THEN not offloaded [REQ: a-project-leaves-the-machine-only-by-its-own-opt-in-and-platform, scenario: platform-mismatch]
- [x] AC-10: WHEN an uncommitted edit and an untracked test file exist THEN the host runs against both [REQ: an-offloaded-run-is-the-same-tree-run-the-same-way-with-the-same-result, scenario: uncommitted-work-is-tested]
- [x] AC-11: WHEN the host executor is docker and the image is set THEN the command runs in that image with the synced tree as cwd [REQ: an-offloaded-run-is-the-same-tree-run-the-same-way-with-the-same-result, scenario: a-docker-host]
- [x] AC-12: WHEN a docker host and no image THEN that host does not qualify [REQ: an-offloaded-run-is-the-same-tree-run-the-same-way-with-the-same-result, scenario: a-docker-host-without-an-image]
- [x] AC-13: WHEN the command exits 1 on the host THEN the runner exits 1 [REQ: an-offloaded-run-is-the-same-tree-run-the-same-way-with-the-same-result, scenario: the-remote-exit-code-is-the-result]
- [x] AC-14: WHEN the rsync fails THEN the run falls back to the local decision, named on stderr [REQ: an-offloaded-run-is-the-same-tree-run-the-same-way-with-the-same-result, scenario: shipping-fails]
- [x] AC-15: WHEN saturated and an agent runs `npm test` THEN refused with `set-run-heavy -- npm test` [REQ: the-agent-gate-steers-a-direct-heavy-command-only-while-the-machine-is-saturated, scenario: saturated-direct-test-run]
- [x] AC-16: WHEN the machine has room THEN `npm test` runs unchanged [REQ: the-agent-gate-steers-a-direct-heavy-command-only-while-the-machine-is-saturated, scenario: room-on-the-machine]
- [x] AC-17: WHEN a run finishes on a host, exit 0 after 40 s THEN one ledger entry names host, 40 s, exit 0, no command text [REQ: every-run-leaves-a-shape-only-ledger-entry, scenario: an-offloaded-run-is-recorded]
- [x] AC-18: WHEN a run on a host passes its limit THEN the runner exits 124 and no process of that run is left on the host [REQ: a-run-is-bounded-in-time-and-a-stop-reaches-its-whole-tree, scenario: a-hung-remote-run]
- [x] AC-19: WHEN the runner gets SIGTERM while its command runs on a host THEN it exits 130, nothing of the run is left there, and the host slot is free [REQ: a-run-is-bounded-in-time-and-a-stop-reaches-its-whole-tree, scenario: the-runner-is-terminated]
- [x] AC-20: WHEN a local run that started workers passes its limit THEN the workers are stopped too [REQ: a-run-is-bounded-in-time-and-a-stop-reaches-its-whole-tree, scenario: a-local-run-s-workers]
- [x] AC-21: WHEN `heavy_runs.max_run_s` is 0 THEN the run is never stopped for its duration [REQ: a-run-is-bounded-in-time-and-a-stop-reaches-its-whole-tree, scenario: no-limit]
