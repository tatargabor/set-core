## Context

`saturated()` (agent gate) and `decide()` (runner) treat the machine as having room while load1 per
core is at or below `heavy_runs.max_load_per_core`, memory is available, and a local slot is free.
Slots are only held by runs that go through `set-run-heavy`. A heavy command an agent runs directly
holds nothing, and load1 needs most of a minute to show it, so a burst of direct runs is admitted
whole (B-318: load1 29 while `procs_running` was 6, and 52.9 on 32 cores at the peak).

## Goals / Non-Goals

**Goals:** see a direct heavy run the moment it is running; keep a single targeted test free to
start without a slot; one definition shared by runner, gate and `--status`.

**Non-Goals:** routing every direct heavy command through the runner (option (b), rejected by the
owner); closing the sub-second window where two hooks check at the same instant; heavy work that
starts outside any recognisable command line (a script's subprocesses under a neutral name).

## Decisions

- **D1 — count heavy process trees, not runnable processes.** `/proc/stat procs_running` was
  considered and rejected: it is a per-instant sample of CPU-runnable tasks, a test suite waiting on
  I/O reads as 0, and it does not exist on macOS hosts. A process whose command line matches the
  gate's heavy patterns is the thing the gate already reasons about.
- **D2 — `ps -axo pid=,ppid=,args=`**, the same on Linux and macOS; a non-zero exit, a timeout
  (2 s) or an unparseable line counts nothing (fail toward the old behaviour, logged at WARNING).
- **D3 — the same matcher as the gate**: a cheap raw-pattern prefilter, then `executed_text()` and
  the configured patterns, so `grep pytest` or `git commit -m "… npm test"` processes are not runs.
- **D4 — one per tree**: a matching process counts only if no ancestor matches. Excluded: any
  process with an ancestor whose command line names `set-run-heavy` (already holds a slot), and the
  checking process's own ancestors (a heavy script that calls the runner must not block itself).
- **D5 — direct runs take slots**: room requires `held + direct < local_slots`. Reusing the slot
  bound adds no new knob, and it is the bound the spec already gives for concurrent heavy runs.
  In `decide()` the check sits before `take_slot`, so a run the runner starts still gets a real slot.

## Risks / Trade-offs

- [A long-lived watch-mode runner (`vitest --watch`) counts as a direct run for as long as it lives]
  → that is correct: it is load on the machine. `--status` names the count so it is visible.
- [Two gate checks within the same instant both see the other's command not yet started] → the
  window is milliseconds instead of a minute; accepted.
- [`ps` cost on every check] → only commands that already matched a heavy pattern reach the check.

## Migration Plan

Code-only; the gate and runner are set-core binaries, so the change takes effect at the next call.
Rollback = revert the commit.

## Verify notes (Sonnet verifier, PASS, 2026-12-05)

- An unparseable `ps` line now costs only that line (it zeroed the whole count); held by a test.
- The asking pid is excluded even when it is missing from the table.
- Accepted, not changed: a heavy worker orphaned by a crashed run (reparented to init) counts as a direct run until it exits — it is load on the machine, and `--status` shows the count.
