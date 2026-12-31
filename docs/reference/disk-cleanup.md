# The disk-cleanup contract (`set-disk`)

A repository **declares** what may be cleaned. set-core selects and deletes. No repository has its
own delete hook, so every one of them gets the same guards.

## Where a manifest lives

| file | may name | commands |
|---|---|---|
| `<repo>/set/disk-cleanup.yaml` (committed) | paths in the repository, `~/.cache/<dir>/…` (not the shared tool caches) | no |
| `~/.config/set-core/disk/<project>.yaml` (machine-local) | any path with two fixed directories | `list:` |

A machine-local group replaces the committed group with the same `id`. If git ignores `set/`, add
`!/set/disk-cleanup.yaml` to `.gitignore`.

## Format

```yaml
version: 1
groups:
  - id: e2e-runs
    title: end-to-end run folders
    tier: ask
    paths: ["test-results/*", "~/.cache/myproj-e2e/*"]
    older_than_days: 7
    keep_newest: 3
    exclude: ["baseline-*"]
    cited: true
keep: ["test-results/golden-*"]
```

| key | meaning |
|---|---|
| `id`, `title` | required |
| `tier` | `auto`: a command recreates it (needs `rebuild`), removed without asking. `ask`: the owner decides. `look`: sized and listed, never deleted |
| `paths` | globs, relative to the repository or absolute; no `..`, no `**` |
| `list` | machine-local only: an argument list run in the repository, printing one absolute path per line (`scan` caps each command at 15 s, or at `--list-timeout S`, and marks slow groups not measured; `apply` allows 120 s) |
| `older_than_days` | required for `auto` and `ask`; the entry and every file inside must be older |
| `keep_newest` | keep this many newest matches per parent directory |
| `exclude` | name patterns left out |
| `cited` | keep a candidate whose **full name** appears in any registered repository or its handoff notes |
| `keep` (top level) | patterns never deleted by any project's group, nor by the machine's generic rules |

## What keeps a path, whatever the manifest says

A pin (`keep:` or `~/.cache/disk-cleanup/keep.txt`), a process or container mount holding it, a
symlink, a mount point, a git checkout inside, tracked files, the repository or home directory
inside, another registered project's tree. A check that cannot finish keeps the path. `apply`
refuses when docker does not answer.

## Commands

```bash
set-disk init [dir]        # write an empty manifest
set-disk validate [dir]    # exit 1 on a refused group
set-disk scan              # what would be selected now (read-only); --json is schema set-disk/1
set-project disk …         # the same commands
```

`set-disk apply [--dry-run]` reads `{"project", "group", "paths"}` on stdin and recomputes the
selection before it deletes. The machine's `disk-clean` calls `scan` and `apply` and shows each
declared group as one plan line.

## Choosing a tier and a rule

- Start with `ask`. Use `auto` only for what a named command writes again.
- Folders that documents cite by a time stamp or a prefix are not covered by `cited`: use a
  `list:` command that knows the citation form, or leave the group `look`.
- A cache outside the repository and `~/.cache` (for example on a second disk) goes into the
  machine-local file.

## Merged worktrees (`set-worktree`)

A manifest never deletes a git checkout. Linked worktrees have their own rule, because "done" can
be measured for them: the work is in the default branch.

```bash
set-worktree sweep                 # every linked worktree of the registered projects, with the reason it stays
set-worktree close <path>          # one tree now, e.g. from a project's merge step; --dry-run only judges
set-worktree install-timer         # `sweep --apply` every hour
systemctl --user disable --now set-worktree-sweep.timer    # turn it off
```

- **Merged** means that no commit on HEAD is missing from the remote's default branch, directly or
  as an equivalent commit after a rebase. Merged only in the local `main` does not count.
- **Quiet** for 1 hour when something was committed in the tree, for 24 hours when nothing was: a
  new worktree looks the same as a merged one.
- **Kept on purpose:** `git worktree lock <path>`, a line in `~/.cache/disk-cleanup/keep.txt`, or a
  user systemd unit that names the path.
- **Ignored files** that no command rebuilds are moved to
  `~/.local/share/set-core/worktree-kept/<project>/`, with `kept.json` naming the old path, the
  branch and the commit. Across two disks this is limited to 300 MB; above it the tree stays.
- The branch is never deleted, and git is never forced.
