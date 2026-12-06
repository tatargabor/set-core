## Decision

Owner, 2026-12-06 (B-339): an unreadable process table counts as saturated. Evidence: the old
`direct_runs` returned 0 for a `None` snapshot and in its `except`, so a failing `ps` read as an
idle machine.

## Contract

`direct_runs()` -> `Optional[int]`; `None` means unreadable. A single unreadable tree member still
counts that tree (unchanged). Callers, all of them found by grep over `bin/`, `lib/`, `modules/`:

- `decide` (local-slot check): `None` -> no local slot; host first, else wait.
- `saturated` (the agent gate, via `gate`): `None` -> saturated, reason names the unreadable table.
- `set-run-heavy --status` through `direct_run_report`: already `None`; text now says "counted as saturated".

## The bound

The plain local wait has no bound of its own: it ends only when a slot frees. A blind table would
make it unbounded, so `Decision.blind` marks the wait and `run_heavy` adds its time to the same
`waited` total the full-host wait uses. At `waited_s >= heavy_runs.max_wait_s` (default 600, 0 = not
at all) `decide` tries a host once more, then takes a local slot if the runner's own slots have room
(load and memory are still checked). The ledger `why` reads "process table unreadable; ran locally
after waiting N s in total" (the total of blind and full-host waits). With the runner's own slots all held past the bound the wait continues and its reason names them. `run_heavy` logs one WARNING per run, carrying the cause recorded by the per-poll sites (`_ps_table`, `direct_runs`), which log at debug only. The gate refusal names the wait: "up to N s when no host can take it".

## Fail direction

After this change a failing `ps` sends runs to hosts or makes them wait up to the bound — never an
unbounded stall, never a silent local run.
