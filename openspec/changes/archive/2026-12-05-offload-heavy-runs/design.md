## Context

Agents start heavy runs — test suites with coverage, builds — whenever their work calls for it,
and every one lands on the machine the agents run on. Measured 2026-12-05 on that machine: a
dozen parallel `node --test --test-coverage` processes from one project, load 20 on 32 cores,
19.8 GB of swap in use, while a 10-core host on the same network sat at load 1.2. The
machine-wide crashes recorded in B-309 cluster in those hours.

Three facts measured while designing decide most of the shape:

- `node --test` starts one worker per available CPU minus one, and `--test-concurrency` is
  refused in `NODE_OPTIONS`. A per-tool flag cannot be injected through `npm test`.
- CPU affinity is inherited by every child, and node sizes its pool by it: under
  `taskset -c 0-3`, `availableParallelism()` is 4 for `node` and for `node` started by `npm`.
- The macOS host ships `openrsync` (protocol 29). `rsync -a --delete --exclude-from=<git's
  ignored list>` against it deletes what the tree no longer holds, skips
  ignored files, and leaves the host's own `node_modules` in place.

Research (2026-12): CI already gives "push, run elsewhere, in a container" for committed code;
`rr` (rsync + ssh, multi-host, locking) is the closest tool for uncommitted trees; remote Docker
over `DOCKER_HOST=ssh://` re-uploads the whole build context on every run.

## Goals / Non-Goals

**Goals:**
- Heavy runs stop piling onto one machine: bounded locally, and sent elsewhere when it is full.
- One decision point for local / queued / offloaded, used by agents and humans alike.
- Any host the owner registers — a macOS box natively, a Linux box or VPS through Docker.
- Nothing leaves the machine unless the project opted in.

**Non-Goals:**
- Replacing CI for committed code.
- A cluster scheduler (Nomad, Slurm): one controller, a handful of hosts.
- Forwarding secrets or environment to hosts; production or live-data steps anywhere.
- Windows hosts.

## Decisions

**D1 — Bound locally first, by CPU affinity.** A local slot is a `flock`ed file plus a CPU set;
the command runs under `taskset -c <set>`. This caps every CPU-sized pool (node's test runner,
and the many tools that use the same call) without knowing the tool. Alternative considered: a
per-tool flag rewrite — refused by `NODE_OPTIONS`, and it cannot reach a pool started inside
`npm`. A cgroup memory cap (`systemd-run --scope -p MemoryHigh`) is left out: under memory
pressure it throttles the run instead of moving it, which the offload already does better.

**D2 — The controller holds every host's slots.** Hosts are used by this machine only, so its
own `flock`ed slot files per host are the lock, plus a live load measurement over ssh. No remote
lock files, nothing to clean up after a crash (a dead process releases its `flock`).
Alternative considered: `rr`'s remote lock — needed for shared hosts, which these are not.

**D3 — Transport is rsync over ssh, with git's own ignore rules.** Incremental, carries
uncommitted work, works against the macOS host's `openrsync` (measured), needs no git remote.
`.git` travels too, its lock files excepted: measured 2026-12-05, without it 12 of a consumer's
2428 tests failed remotely that pass here, because they read HEAD, the ignore rules and history.
Alternatives: `git bundle`/push — commits only, so the agent's uncommitted edit would not be
tested; remote Docker context — uploads the whole tree each run; a sync daemon (Mutagen,
Syncthing) — a long-lived second copy of every tree on every host, which is more than a run needs.

**D4 — Executors per host: `native` or `docker`.** `native` runs `bash -lc` in the synced
directory (the host's own runtime; the macOS host has node v25.8.2). `docker` runs
`docker run --rm --init --name <run> --user <uid:gid> -v <dir>:/w -w /w/<rel> -e <host env>
<image> sh -c <cmd>` (alpine images have no bash; `--init` and the name are D8's), with the project's image from
`heavy_runs.image`; a docker host without an image for the project does not qualify. Docker
gives the same Linux everywhere; native avoids a VM where Docker is not installed. Both are
the same three steps: sync, prepare if the lockfile changed, run.

**D5 — Build, not adopt `rr`.** `rr` covers sync and run, but the decision (local room,
opt-in, platform, waiting), the agent gate and the ledger are the part this machine needs, and
`rr` brings its own config and lock model. The transport here is the same idea in ~100 lines;
if it grows, swapping the transport for `rr` stays possible behind the same runner.

**D6 — Opt-in per project, in machine-local config.** `heavy_runs.offload` per project,
`heavy_runs.platforms` (default this machine's), `heavy_runs.image`, `heavy_runs.prepare`.
Nothing is read from the repository: a repository could otherwise send itself elsewhere.

**D7 — The gate only acts under saturation.** Below saturation it allows everything, so the
common case costs one cheap measurement. Under saturation it refuses a direct heavy command
with the exact `set-run-heavy -- <command>` to run instead; any error inside the gate allows.

**D8 — A run has a time limit, and a stop is a process-group stop, remote included** (added
2026-12-05, after a live run). A consumer's browser tests hung on the macOS host; the run held the
host's slot with no end, and killing the runner left every remote worker running, because an ssh
without a terminal passes no signal on. sshd starts each command as a new session's leader, so the
remote tree shares one pgid; the runner records it beside the synced trees and stops it over a
second connection. The alternative, `ssh -tt` (a terminal, so the hangup reaches the remote),
was rejected: a pty rewrites the output (CRLF) and binds stdin. The default limit, 3600 s, is ten
times the longest suite measured here (365 s); a project with a longer one sets its own.

## Risks / Trade-offs

- [A remote run differs from a local one (platform, runtime version)] → platforms are declared
  per project; a docker executor pins the image; the ledger names where every run went.
- [rsync of a large tree on first use is slow] → incremental after the first; the ignore list
  keeps `node_modules` and build output off the wire.
- [A host's prepare goes stale silently] → keyed on the lockfile hash, re-run when it changes.
- [The gate's heavy-command patterns miss a tool] → patterns are configurable; a miss means the
  old behaviour, not a wrong result.
- [Tests that need local secrets fail remotely] → that project does not opt in, or declares it.

## Migration Plan

1. Ship the runner with local slots only; route set-core's own heavy runs through it.
2. Register the macOS host (`native`), opt one platform-neutral project in, measure with the ledger.
3. Wire the gate in set-core; then deploy it to consumer trees through `set-project init`.
4. Add Docker hosts (a Linux box, the VPS) as they are registered.

Rollback: remove the gate entry; `set-run-heavy` with no hosts configured is a local slot runner.

## Open Questions

- Which projects opt in first, and their images — the owner's call per project.
