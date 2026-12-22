## Context

The manual run on 2026-12-21 surfaced the hazards this design guards against, each one measured:

- set-core had 27 deletions **staged** by an earlier session; a merge commit would have carried
  them silently. → a staged index blocks a merge.
- aiplus-style repositories had a locally modified file that the incoming commits also changed;
  a pull would have failed half-way or clobbered it. → overlap is checked before pulling.
- a consumer was hundreds of commits ahead; pushing it could have triggered a CI that promotes to
  production. → the tool never pushes (standing constraint: never deploy a consumer to production).
- `set-project init` must not change hand-authored files. → hashes before and after.

## Decisions

- **Config is machine-local** (`set_orch.local_config`): `sync.allow` (glob patterns on
  `owner/name`), `sync.ignore`, `sync.roots` (default `~/projects`), `sync.clone_dir` (default the
  first root), `sync.active_days` (default 7). Organisation names and repository names are the
  owner's business and stay out of the public repository.
- **No allowlist, no clone.** An empty `sync.allow` means the missing-repository step is skipped
  and says so; it never falls back to "everything".
- **Pull policy per checkout**, in this order: mid-merge/rebase → skip; detached or no upstream →
  skip; behind only → `git merge --ff-only` if no dirty path is touched upstream; diverged →
  `git merge --no-edit` only with an empty index and no overlap, and `git merge --abort` on a
  conflict; ahead only → report the unpushed count. Untracked files that upstream would create
  count as overlap.
- **Clone collisions**: a missing repository whose directory name is already taken by another
  checkout is reported, not cloned.
- **Redeploy** runs `set-project init` in each registered project with commits within
  `active_days`, after hashing `.claude/settings.json`, `CLAUDE.md`, `.githooks/*` and `.husky/*`;
  a changed hash is a failure in the report. `--no-redeploy` skips the step.
- **`--dry-run`** fetches and plans; it pulls, clones and deploys nothing.
- Exit 1 when anything was skipped for a safety reason or failed, so a scheduled run is noticed.

## Non-goals

Pushing, resolving conflicts, stashing, running `install.sh` (interactive; reported instead).
