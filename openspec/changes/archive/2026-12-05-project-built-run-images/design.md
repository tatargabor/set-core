## Context

`set-run-heavy` offloads a run by syncing the working tree to a host with rsync and running the
command through the host's executor. The docker executor (shipped in `offload-heavy-runs`) runs a
named image with the synced tree bind-mounted at `/w`, as the caller's uid. The first Linux host
(a small machine that also hosts a VM; Docker 29.1.3, cgroup v2) got Docker on 2026-12-05 for this.

## Goals / Non-Goals

Goals: the project owns what its run environment contains; set-core owns only a domain-free base;
a rerun after a few edits costs about a sync plus a container start; the same definition works on
any Linux docker host, a VPS included.

Non-goals: a registry (images are built where they run); multi-arch builds; running systemd inside
the container (tests that need a live systemd stay unreliable there, by the owner's choice);
shipping the tree inside the image.

## Decisions

**D1 — Tree by rsync + bind mount, toolchain in the image.** The tree changes on every run; the
toolchain rarely. Baking the tree in would rebuild an image per run; measured incremental sync is
0.9–1.1 s. Dependencies a lockfile pins (`.venv`, `node_modules`) are installed by the project's
prepare into the synced directory — ignored by git, so rsync leaves them on the host — and run
only when the lockfile, the prepare command or the image tag changes.

**D2 — Content-hash tags, built on the host.** Base tag `set-heavy-base:<h>` from the base
Dockerfile's bytes; project tag `set-heavy-<project>:<h>` from the project Dockerfile's directory
contents plus the base tag. Before a run: `docker image inspect` the project tag; only when it is
missing, build the base (if missing; its Dockerfile goes over stdin, no context) and then the
project image from its directory in the synced tree. No registry, no push, nothing to invalidate by
hand: a changed definition is a new tag. Old tags are left for `docker image prune`.

**D3 — The base is read from set-core's install, not deployed.** `templates/run-image/
base.Dockerfile` is read by the runner at run time; a consumer gets it by installing set-core, not
by `set-project init`. Its contents are a userland and `uv` — anything specific to a language
version or framework belongs to the project's Dockerfile, which receives the base as
`ARG SET_BASE` / `FROM ${SET_BASE}`.

**D4 — Default path outside `.set/`.** `.set/` is git-ignored in set-core and in deployed trees, so
a Dockerfile there would be neither committed nor synced. `.set-run-image/Dockerfile` is a
separate top-level name; `heavy_runs.dockerfile` overrides it.

**D5 — `HOME=/tmp` in the container.** The run uses `--user <uid>:<gid>` so files it writes in the
bind mount belong to the caller; that uid has no passwd entry or home in the image, and git, uv and
npm all want a writable HOME. Tools the image installs for every user go to fixed paths (for uv:
`UV_PYTHON_INSTALL_DIR`), not under a home. The host's `/etc/passwd` and `/etc/group` are mounted read-only so that uid resolves to a name
(git, ssh and `getpass` ask; measured 2026-12-05: 45 tests of one suite failed on `getpwuid(): uid not
found` without them). `--init` makes a signal end the command rather than be ignored by a shell running
as PID 1, and `--name` lets a stop `docker kill` the run.

## Risks / Trade-offs

- A first build on a new host pulls the base's parent image and builds — minutes, once. It runs
  under the prepare's limit and stop path; a failed build is a transport failure (fall back to the
  local decision), never a pass.
- Tests that need a live systemd user session, journald or `/proc` of the host behave differently
  in a container; the owner accepted this for the VPS path. Compare failure SETS with a local
  baseline before opting a project in.
