## Why

The docker executor of `set-run-heavy` takes a ready-made image name (`heavy_runs.image`) from
machine-local config. That leaves the question of what is inside it to whoever set the config,
outside the project, and nothing rebuilds it when the project's needs change. The owner's design,
2026-12-05, choosing Docker on the first Linux host over a native setup: *„docker amit felépít az
adott projeckre specifikusan a set csak az alapot adja"*, *„VPS miatt jobb lesz a docker. docker
egyebkent is nativan fog futni ha linux-linux lesz"* — the project builds its own run image, set-core
supplies only the base, and the same definition later serves a VPS unchanged.

The owner also asked how this stays fast when a few files change and the tests rerun. Measured
2026-12-05 against that host with set-core's own tree: the first sync (411 MB with `.git`) took
34.8 s, an unchanged re-sync 1.1 s, a re-sync after two edited files and one new 400 KB file 0.9 s.
So the image must not carry the tree: it carries the toolchain, built once and rebuilt only when its
definition changes, while the tree keeps arriving by rsync and is bind-mounted.

## What Changes

- set-core ships a **base run image** definition: a small Linux userland with `git`, `bash`,
  `curl`, CA certificates and `uv` — nothing of any one project's stack.
- A project may commit its **own Dockerfile** (default `.set-run-image/Dockerfile`, or the path in
  `heavy_runs.dockerfile`) that starts `FROM` the base through a build argument. The runner builds
  the base and then the project image **on the host**, tagged by a hash of their definitions, and
  builds again only when a definition changes; an unchanged definition costs one `docker image
  inspect`.
- A docker host qualifies for a project that has either such a Dockerfile or a ready image
  (`heavy_runs.image`, kept for images built elsewhere). The Dockerfile wins when both exist.
- A run in a project image gets `HOME=/tmp` (it runs as the caller's uid, which has no home in the
  image), and the prepare marker includes the image tag, so a rebuilt image re-runs the prepare.
- set-core gets its own `.set-run-image/Dockerfile` as the first worked example.

## Capabilities

### Modified Capabilities

- `heavy-run-offload`: the docker executor runs a project-built image on a set-core base.

## Impact

- Code: `lib/set_orch/heavy_runs.py` (layer 1, domain-free: it builds whatever Dockerfile the
  project names), `templates/run-image/base.Dockerfile`, set-core's `.set-run-image/Dockerfile`.
- Config: `heavy_runs.dockerfile` (per project, optional). Existing `heavy_runs.image` keeps working.
- Hosts: a docker host needs network access to pull the base's parent image on first build.
