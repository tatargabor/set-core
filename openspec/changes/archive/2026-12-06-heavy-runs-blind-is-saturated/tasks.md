## 1. Implementation

- [x] 1.1 `direct_runs` returns None when the table is unreadable or judging fails
- [x] 1.2 `decide` takes no local slot on None; bounded wait by `max_wait_s`, then local with a plain `why`
- [x] 1.3 `saturated` (agent gate) reports saturated on None
- [x] 1.4 `run_heavy` counts blind waits in `waited` and warns once per run
- [x] 1.5 `--status` text says counted as saturated

## 2. Tests

- [x] 2.1 Changed the test that pinned 0 on a failed `ps` to expect None
- [x] 2.2 New tests: host offload, wait, bound, control, gate, status, warn-once
- [x] 2.3 Mutation check of the decide tests
