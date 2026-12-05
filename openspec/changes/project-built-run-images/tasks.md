## 1. Base and project images (core: `lib/set_orch/heavy_runs.py`, `templates/run-image/`)

- [ ] 1.1 `templates/run-image/base.Dockerfile`: Debian slim + git, bash, curl, ca-certificates, uv; uv's Python installs to a fixed path [REQ: a-project-builds-its-own-run-image-on-a-base-set-core-provides]
- [ ] 1.2 `ProjectRules.dockerfile` (`heavy_runs.dockerfile`, default `.set-run-image/Dockerfile`); a docker host qualifies with a Dockerfile in the tree or an image [REQ: an-offloaded-run-is-the-same-tree-run-the-same-way-with-the-same-result]
- [ ] 1.3 Image tags from content hashes; `ensure_image` builds the base (stdin) and the project image (synced dir) only when `docker image inspect` misses; the build runs grouped under the prepare's limit; a failure is a TransportError [REQ: a-project-builds-its-own-run-image-on-a-base-set-core-provides]
- [ ] 1.4 The executor runs the resolved tag with `HOME=/tmp`; the prepare key includes the tag [REQ: an-offloaded-run-is-the-same-tree-run-the-same-way-with-the-same-result]

- [ ] 1.5 Host `before`/`after` hooks around a remote run, run on the controller with SET_HEAVY_HOST/SET_HEAVY_SSH (after runs once before started; output to stderr; 600 s limit) [REQ: a-host-can-make-room-before-a-run-and-give-it-back-after]
- [ ] 1.6 A host that fails or refuses is skipped and the run is decided again (the next host, else local) [REQ: an-offloaded-run-is-the-same-tree-run-the-same-way-with-the-same-result]
- [ ] 1.7 box2's hooks (machine-local, not in the repo): yield = book the box with the owning project's hold-booking and, only when that succeeds, stop the VM service; restore = only if this run booked it: start the VM, wait until the desktop session is active, unbook [REQ: a-host-can-make-room-before-a-run-and-give-it-back-after]

## 2. set-core's own run image

- [ ] 2.1 `.set-run-image/Dockerfile` for set-core: FROM the base, the Python version of the local venv via uv [REQ: a-project-builds-its-own-run-image-on-a-base-set-core-provides]
- [ ] 2.2 set-core's prepare for the container: venv + the pinned dev install (the local recipe: starlette 1.0.0, httpx 0.28.1, no pytest-qt) [REQ: an-offloaded-run-is-the-same-tree-run-the-same-way-with-the-same-result]

## 3. Tests and live checks

- [ ] 3.1 Unit tests: tag hashing (unchanged → same tag; a changed file → new project tag, same base tag), qualification with Dockerfile / image / neither, Dockerfile precedence, `HOME=/tmp` and the tag in the docker command, the prepare key carries the tag, a failed build falls back [REQ: a-project-builds-its-own-run-image-on-a-base-set-core-provides]
- [ ] 3.2 Live on the Linux docker host: first run builds base + project image; second run builds nothing; set-core's full unit suite there compared with a local baseline as failure SETS, the differences explained [REQ: a-project-builds-its-own-run-image-on-a-base-set-core-provides]
- [ ] 3.3 Switch the host entry to `executor docker`; opt set-core in only if 3.2's differences are explained [REQ: an-offloaded-run-is-the-same-tree-run-the-same-way-with-the-same-result]

## Acceptance Criteria (from spec scenarios)

- [ ] AC-1: WHEN a project with `.set-run-image/Dockerfile` runs on a docker host that has neither image THEN the host builds the base, then the project image, and the run uses the project image [REQ: a-project-builds-its-own-run-image-on-a-base-set-core-provides, scenario: first-run-on-a-host]
- [ ] AC-2: WHEN the same project runs again with the same Dockerfile directory and base definition THEN nothing is built [REQ: a-project-builds-its-own-run-image-on-a-base-set-core-provides, scenario: nothing-changed]
- [ ] AC-3: WHEN a file in the Dockerfile's directory changed THEN a new project tag is built, the base is not, and the prepare runs again [REQ: a-project-builds-its-own-run-image-on-a-base-set-core-provides, scenario: the-project-changed-its-dockerfile]
- [ ] AC-4: WHEN the project image fails to build THEN the run falls back to the local decision, named on stderr [REQ: a-project-builds-its-own-run-image-on-a-base-set-core-provides, scenario: a-build-fails]
- [ ] AC-5: WHEN a docker host and the project has neither a Dockerfile nor an image THEN that host does not qualify [REQ: an-offloaded-run-is-the-same-tree-run-the-same-way-with-the-same-result, scenario: a-docker-host-without-an-image]
- [ ] AC-6: WHEN the first qualifying host's before hook refuses and a second qualifies with room THEN the run goes to the second host [REQ: an-offloaded-run-is-the-same-tree-run-the-same-way-with-the-same-result, scenario: the-first-host-is-booked-a-second-one-is-free]
- [ ] AC-7: WHEN a host's before exits 0 THEN the run proceeds there and after runs when it ends [REQ: a-host-can-make-room-before-a-run-and-give-it-back-after, scenario: the-host-makes-room]
- [ ] AC-8: WHEN a host's before exits non-zero THEN nothing starts there, after still runs, and the run is decided again without that host [REQ: a-host-can-make-room-before-a-run-and-give-it-back-after, scenario: the-host-is-booked]
