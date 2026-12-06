## 1. Remote first

- [x] 1.1 `record()` lets `why` through; tests write a local run through `record()` into the real file (B-331)
- [x] 1.2 `--local` needs `--because` under prefer remote for an opted-in tree that can leave; ledger `why` is `local only (--local): <reason>`; `--because` without `--local` exits 2; tests
- [x] 1.3 `_host_decision` marks hosts skipped only for full slots; under prefer remote `decide()` waits on them instead of taking a local slot; fallback kept when no host could take the run; tests incl. the wait loop picking the host up
- [x] 1.4 Update the existing tests whose expectation changed (full host, local slot reason)
- [x] 1.5 Review round: a host counts as full only when reachable and within its load limit; `heavy_runs.max_wait_s` (default 600) bounds the wait; the `--local` refusal needs a qualifying host; `--because` rejects a reason starting with `--`; tests
