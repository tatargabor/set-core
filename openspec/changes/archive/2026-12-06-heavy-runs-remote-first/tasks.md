## 1. Remote first

- [x] 1.1 `record()` lets `why` through; tests write a local run through `record()` into the real file (B-331)
- [x] 1.2 `--local` needs `--because` under prefer remote for an opted-in tree that can leave; ledger `why` is `local only (--local): <reason>`; `--because` without `--local` exits 2; tests
- [x] 1.3 `_host_decision` marks hosts skipped only for full slots; under prefer remote `decide()` waits on them instead of taking a local slot; fallback kept when no host could take the run; tests incl. the wait loop picking the host up
- [x] 1.4 Update the existing tests whose expectation changed (full host, local slot reason)
- [x] 1.5 Review round: a host counts as full only when reachable and within its load limit; `heavy_runs.max_wait_s` (default 600) bounds the wait; the `--local` refusal needs a qualifying host; `--because` rejects a reason starting with `--`; tests
- [x] 1.6 Idle direct trees are not counted (B-333, commit `808d0059`): `_idle_tree` skips a recognised tree at least `DIRECT_RUN_MIN_AGE_S` old whose whole tree used under `DIRECT_RUN_IDLE_CPU_FRACTION` CPU; young, unreadable and error cases count; delta spec scenarios added; tests
- [x] 1.7 Verify round: `set-run-heavy --status` names each direct tree it counted or skipped (`direct_run_lines`, no command line, path or argument); the `max_wait_s` clock is no longer reset when a freed host slot fails its offload; tests, each seen failing without the fix
- [x] 1.8 Review round: the wait bound counts time spent waiting (summed), not an offload's runtime; `--status` takes one snapshot and says when the process table is unreadable; the printed command word is restricted to a plain name; tests
