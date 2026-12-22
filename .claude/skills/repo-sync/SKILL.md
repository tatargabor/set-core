---
name: repo-sync
description: The periodic "bring everything level" run — fetch and safely pull every local checkout, merge where the two sides diverged, clone allowlisted repositories created upstream but missing locally, and redeploy set-core into the active projects, all with `set-sync`. Use when the owner asks to update, refresh or sync the repositories, to catch up with the other developers, or to look for new repositories.
---

# Repo sync — `set-sync`

The owner does this every few days to stay level with the shared GitHub organisations.
`set-sync` does the mechanical part and refuses everything that could lose somebody's work;
**your job is the part it refuses** — read the report and say what is left, per checkout.

## Run it

1. `set-doctor --offline` first, only for its INSTALL section: if it names missing commands, the
   owner runs `./install.sh` (interactive — it asks for an editor), not you.
2. `set-sync --dry-run` — fetches and plans; changes nothing. Read the plan.
3. `set-sync` — the real run. `--all` also lists checkouts that were already up to date;
   `--json` is the `set-sync/1` report.
4. If set-core itself moved, run `set-doctor --offline` again: a pulled set-core can add
   commands that need `./install.sh`.

## What it does and never does

- Pulls: fast-forward when only behind; a merge commit when diverged; a conflicting merge is
  aborted and HEAD is exactly as before.
- **Never** pushes, stashes, rebases or resets. A checkout that is ahead stays ahead — pushing
  is the owner's (or that project's session's) decision, and on a consumer a push can trigger a
  CI that promotes to production.
- Skips (exit 1) a checkout whose uncommitted, untracked or **ignored** files the incoming
  commits would touch, a diverged checkout with a staged index, and one mid-merge/rebase.
- Clones every non-archived repository matching `sync.allow` and no `sync.ignore` pattern that
  has no local checkout; a taken directory name is reported, not cloned.
- Redeploys (`set-project init`) the registered projects with commits in the last
  `sync.active_days` days, except a checkout it just skipped; FAIL if `CLAUDE.md`,
  `.claude/settings.json` or any git hook (`.githooks`, `.husky`, `.git/hooks`, `core.hooksPath`)
  changed. An edit to `.claude/settings.json` that only ADDS `set-hook-*` entries is set-core's
  own merge and passes.
- Services: a `set-web` that started before set-core's HEAD commit is restarted and checked;
  a stale `set-agent-owner` is only reported — it holds every fleet terminal, so its restart is
  `set-fleet-owner-restart --dry-run`, then `set-fleet-owner-restart`, and the owner's call.

## Reading the report back

- `SKIP … overlaps upstream: <files>` — that project's own session commits its work, then pulls.
  Do not stash it from here; if its session is live, tell it over `sac` instead.
- `note … N local commit(s) not pushed` — report it; never push a consumer from here.
- `FAIL` in REDEPLOY — `git -C <project> diff` the named files before anything else.
- A newly cloned repository may need `set-project init` (only if it is a project the owner
  develops with set-core) — ask; do not register it on reflex.

## Config (machine-local, never committed)

`set-config set <key> '<json>'`: `sync.allow` and `sync.ignore` (globs on `owner/name`, e.g.
`["owner/set-*"]` and `["*-web"]`), `sync.roots` (default `~/projects`), `sync.clone_dir`
(default the first root), `sync.active_days` (default 7). Organisation and repository names stay
in this local config — they are the owner's business, not the public repository's.
