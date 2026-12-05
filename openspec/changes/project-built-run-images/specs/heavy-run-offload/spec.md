## MODIFIED Requirements

### Requirement: An offloaded run is the same tree, run the same way, with the same result
An offloaded run SHALL execute on the host the exact tree the caller has: every file git tracks
or would track (`git ls-files --cached --others --exclude-standard`) as it is in the working
tree, uncommitted changes included. It SHALL sync the tree with `rsync -a --delete` over ssh into
the host's per-project directory, `.git` included (lock files excepted: tests read HEAD and history), excluding exactly what git ignores
(`git ls-files --others --ignored --exclude-standard --directory`, anchored at the root): what
the tree no longer holds is deleted on the host, while ignored paths the host's prepare produced
(such as `node_modules`) are left there. It SHALL NOT push to any git remote. When the project sets
`heavy_runs.prepare` and the hash of the lockfiles present (`package-lock.json`,
`pnpm-lock.yaml`, `yarn.lock`, `uv.lock`, `poetry.lock`, `requirements*.txt`, or the files named by
`heavy_runs.prepare_key`) differs from the last prepare on that host, the runner SHALL run the
prepare command there first. It SHALL run the command in the same relative directory, through
the host's `executor`: `native` runs it in a login shell; `docker` runs it with
`docker run --rm` in the project's run image — the image built from the project's own Dockerfile
when it has one, else the project's `heavy_runs.image` — with the synced tree bind-mounted as the
working directory, as the caller's uid and with `HOME=/tmp`. It SHALL stream stdout and stderr and exit with the command's exit code. It SHALL NOT
forward the caller's environment; a host entry's `env` (facts of that host, e.g. where its browser
is) SHALL be set for every run there. The prepare SHALL be keyed by the lockfile hash, the
prepare command AND the run image's tag, recorded beside the synced tree (inside it `rsync --delete` would remove it). A failure to sync, build, prepare or start SHALL fall back to the
local decision (a slot or waiting) and be named on stderr, never reported as a pass.

#### Scenario: uncommitted work is tested
- **WHEN** the caller has an uncommitted edit and a new untracked test file
- **THEN** the host runs the command against both

#### Scenario: a docker host
- **WHEN** the host's executor is `docker` and the project has a run image
- **THEN** the command runs in a container of that image with the synced tree as its working directory

#### Scenario: a docker host without an image
- **WHEN** the host's executor is `docker` and the project has neither its own Dockerfile nor a `heavy_runs.image`
- **THEN** that host does not qualify for the project

#### Scenario: the remote exit code is the result
- **WHEN** the command fails on the host with exit code 1
- **THEN** the runner exits 1

#### Scenario: shipping fails
- **WHEN** the rsync over ssh fails
- **THEN** the run falls back to the local decision and the failure is named on stderr

## ADDED Requirements

### Requirement: A project builds its own run image on a base set-core provides
set-core SHALL provide a base run image definition containing a Linux userland with `git`,
`bash`, `curl`, CA certificates and `uv`, and nothing specific to one project's language version
or framework. A project MAY commit its own Dockerfile — at `heavy_runs.dockerfile` when set, else
`.set-run-image/Dockerfile` — which receives the base image through the build argument
`SET_BASE`. Before a run on a docker host, the runner SHALL resolve the project's image tag
`set-heavy-<project>:<hash>`, where the hash covers every file in the Dockerfile's directory and the
base tag `set-heavy-base:<hash of the base definition>`, and SHALL build on the host only what the
host does not already have: the base (its definition sent over the connection, no context), then
the project image from its directory in the synced tree. An unchanged definition SHALL cost no
build. A project's Dockerfile SHALL take precedence over `heavy_runs.image`. The build SHALL run
under the prepare's time limit and stop path, and a failed or stopped build SHALL be a transport
failure, never a pass.

#### Scenario: first run on a host
- **WHEN** a project with `.set-run-image/Dockerfile` runs on a docker host that has neither image
- **THEN** the host builds the base, then the project image, and the run uses the project image

#### Scenario: nothing changed
- **WHEN** the same project runs again with the same Dockerfile directory and base definition
- **THEN** nothing is built

#### Scenario: the project changed its Dockerfile
- **WHEN** a file in the Dockerfile's directory changed since the last run
- **THEN** the project image is built again under a new tag, the base is not rebuilt, and the prepare runs again

#### Scenario: a build fails
- **WHEN** the project image fails to build on the host
- **THEN** the run falls back to the local decision and the failure is named on stderr
