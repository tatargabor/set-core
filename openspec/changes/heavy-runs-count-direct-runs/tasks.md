## 1. Direct-run count

- [x] 1.1 `lib/set_orch/heavy_runs.py`: `direct_runs()` — read `ps -axo pid=,ppid=,args=` (2 s timeout), match with the gate's matcher, one per tree, skip runner descendants and the caller's ancestors; any failure → 0 with a WARNING [REQ: a-heavy-run-runs-locally-only-while-this-machine-has-room]
- [x] 1.2 `decide()`: no local start when held slots + direct runs reach `local_slots`; the reason names both counts [REQ: a-heavy-run-runs-locally-only-while-this-machine-has-room]
- [x] 1.3 `saturated()` (agent gate): the same check [REQ: a-heavy-run-runs-locally-only-while-this-machine-has-room]
- [x] 1.4 `bin/set-run-heavy --status`: show the direct-run count beside the held slots [REQ: a-heavy-run-runs-locally-only-while-this-machine-has-room]

## 2. Tests and evidence

- [x] 2.1 Unit tests in `tests/unit/test_heavy_runs.py` on a fake process table: tree counted once, runner descendants and own ancestors skipped, inert commands not counted, `ps` failure → 0, decide/gate refuse at held+direct ≥ slots and admit below; each fails with the count mutated away [REQ: a-heavy-run-runs-locally-only-while-this-machine-has-room]
- [x] 2.2 Live check: two direct heavy commands (sleeping stand-ins matching a pattern) running, `prefer local` via env, the gate refuses a third and `--status` shows 2 [REQ: a-heavy-run-runs-locally-only-while-this-machine-has-room]
- [x] 2.3 Close B-318 in `openspec/bugs/README.md` with the evidence (done) [REQ: a-heavy-run-runs-locally-only-while-this-machine-has-room]

## Acceptance Criteria (from spec scenarios)

- [x] AC-1: WHEN a slot is free, the load per core is 0.3 and 40 % of memory is available THEN the command runs here and the runner exits with its exit code [REQ: a-heavy-run-runs-locally-only-while-this-machine-has-room, scenario: room-on-this-machine]
- [x] AC-2: WHEN both local slots are held by other heavy runs THEN the run does not start locally [REQ: a-heavy-run-runs-locally-only-while-this-machine-has-room, scenario: slots-full]
- [x] AC-3: WHEN a local slot runs `npm test`, whose test runner sizes its workers by the available CPUs THEN the runner sees at most `heavy_runs.cpus_per_slot` CPUs [REQ: a-heavy-run-runs-locally-only-while-this-machine-has-room, scenario: a-slot-bounds-a-cpu-sized-worker-pool]
- [x] AC-4: WHEN a heavy run holding a slot is killed THEN the slot is free for the next run without any clean-up step [REQ: a-heavy-run-runs-locally-only-while-this-machine-has-room, scenario: a-crashed-run-frees-its-slot]
- [x] AC-5: WHEN the load per core is 0.2, no slot is held, and two direct heavy commands are running with `local_slots` 2 THEN the machine counts as saturated: the runner does not start a third locally and the gate refuses a third direct one [REQ: a-heavy-run-runs-locally-only-while-this-machine-has-room, scenario: direct-runs-take-the-slots]
- [x] AC-6: WHEN one direct heavy run is going, no slot is held, and `local_slots` is 2 THEN a direct one-file test command is admitted [REQ: a-heavy-run-runs-locally-only-while-this-machine-has-room, scenario: one-direct-run-leaves-room-for-a-targeted-test]
- [x] AC-7: WHEN a run through `set-run-heavy` holds one slot and its test processes run THEN it counts as one taken slot, not two [REQ: a-heavy-run-runs-locally-only-while-this-machine-has-room, scenario: a-run-through-the-runner-is-not-counted-twice]
- [x] AC-8: WHEN listing processes fails THEN no direct run is counted and the check falls back to load, memory and held slots [REQ: a-heavy-run-runs-locally-only-while-this-machine-has-room, scenario: the-process-table-cannot-be-read]

## Evidence (2026-12-05)

- `tests/unit/test_heavy_runs.py`: 79 passed (run through `set-run-heavy`, on the first registered host).
- Mutation (count dropped from `decide()` and `saturated()`, ancestry rule reverted to "any ancestor is mine"): 3 of the new tests fail; restored with `cmp` against a kept copy.
- Live, this machine, `prefer local` via `SETCORE_HEAVY_RUNS_PREFER`: two `node --test` runs started directly 2 s earlier at load/core 0.11 → `--status` "0/2 held, 2 direct heavy run(s) — no room"; the gate refused `npm test` (exit 2); after they ended, room and exit 0.
- Two measurements during the work, both now held by tests: an "any ancestor is the asker's" rule counted nothing (every process shares init and the user manager); `ps` prints a newline inside an argument as a space, so a `bash -c` with a heredoc body read as a run — shells are no longer candidates and /proc argv is preferred.
- The live table also showed a real direct run nobody gated: a consumer's pre-commit hook running `node --test` under `git commit`. It is now counted.
- AC-1..4 are the unchanged scenarios of the modified requirement; their existing tests pass in the same run.
- After the verify fixes: `tests/unit/test_heavy_runs.py` 80 passed; the live check repeated 4×: 2 stand-ins + 1 real direct run elsewhere on the machine → 3 counted, gate exit 2; after the stand-ins ended → 1 counted, exit 0.
