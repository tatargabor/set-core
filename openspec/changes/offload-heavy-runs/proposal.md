## Why

Heavy runs — test suites with coverage, builds — start whenever an agent decides to, and they
all land on this one machine. Measured 2026-12-05: 12 parallel `node --test --test-coverage`
processes from one project, load 20 on 32 cores, 19.8 GB of swap in use, while a Mac mini with
10 cores and 16 GB sat at load 1.2. The machine-wide crashes of B-309 cluster in exactly those
heavy-load hours. The owner's request, 2026-12-05: *„ne csak ez a gép legyen terhelve"*,
*„kellene rá egy generikus megoldás hogy kiszervezzük ittenik boxokra vagy VPS-re a nagyon
terhelő futásokat amint felhalmozódnának"*.

## What Changes

- A machine-level runner, `set-run-heavy -- <command>`, for heavy commands. It measures this
  machine (load per core, available memory, how many heavy runs already hold a slot). With room,
  it runs the command here inside a bounded slot. When the machine is saturated, it offloads the
  run to a registered remote host with room, or, when none has room or the project may not leave
  the machine, it waits for a local slot.
- A local slot runs on its own CPU set (`heavy_runs.cpus_per_slot`, default 8). CPU affinity is
  inherited by every child, and runtimes that size their worker pools by the CPUs they may use
  (measured: `node --test` through `npm`) start fewer workers with no per-tool flag. Measured
  2026-12-05: `--test-concurrency` is refused in `NODE_OPTIONS`, and `node --test` defaults to
  one worker per available CPU minus one.
- Offloading syncs the working tree — tracked and untracked, not ignored, uncommitted changes
  included — to a per-project directory on the host with `rsync` over ssh (incremental; no push
  to any git remote), prepares dependencies there when the project's lockfile changed, runs the
  command through the host's executor — `native`, or `docker` (the project's image, the synced
  tree bind-mounted) — streams its output, and exits with its exit code. For the caller, an
  offloaded run looks like a local one.
- Hosts and per-project rules are machine-local configuration (`set-config`), never committed.
  A project is offloaded only when it opts in (`heavy_runs.offload`), and only to a host whose
  platform it declares. Without opt-in the run stays local: work bound to this platform, to
  secrets or to live data never leaves by default.
- A `PreToolUse` gate, `set-hook-heavy-run`, for agents: when the machine is saturated and an
  agent starts a recognised heavy command directly, it is refused with the one-line rewrite to
  run it through `set-run-heavy`. Below saturation it never interferes.
- A shape-only ledger of runs (project, where it ran, duration, exit code), for the watchdog and
  for measuring whether the offload pays.

## Capabilities

### New Capabilities

- `heavy-run-offload`: the heavy-run runner — local slots and saturation, the offload decision,
  shipping and running on a remote host, per-project opt-in and platforms, the agent gate, and
  the ledger.

### Modified Capabilities

(none)

## Impact

- New: `lib/set_orch/heavy_runs.py` (Layer 1, abstract: no project-type knowledge),
  `bin/set-run-heavy`, `bin/set-hook-heavy-run`, `tests/unit/test_heavy_runs.py`.
- set-core's own `.claude/settings.json` gets the gate; consumer trees get it through
  `set-project init` in a later deploy, after it has run here.
- Local configuration keys under `heavy_runs.*`; a remote host needs ssh access, `git` and the
  project's runtime (measured: the Mac mini dev user has node v25.8.2).
- Hosts are whatever the configuration names, each with its executor: a macOS host without
  Docker runs natively, a Linux host runs in Docker. Windows hosts are not supported.
- Committed-code checks stay with CI (container runners can be added on any host); this change is
  for the in-loop runs an agent makes on uncommitted work, which CI cannot see.
