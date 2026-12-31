## Context

`disk_cleanup.py` never deletes a git checkout, by design, and names worktrees as somebody else's
rule. That rule lived in a machine-local script that runs by hand. The guards it needs (`Live`,
pins, repository contracts) are already in the framework.

## Decisions

- **A timer, not a hook on the merge.** Lanes are merged by many hands (a coordinating session, a
  push, a pull request on the host), and no single event covers them. The sweep reads the state.
  `close` is the same judgement for a project that wants it at once.
- **Merged means: nothing on HEAD is missing from the default branch.** Either no commit is ahead,
  or, on a named branch, every commit ahead has an equivalent there (`git cherry`), which covers a
  rebased merge. The branch itself is never deleted, so its commits stay reachable. A detached HEAD
  with commits of its own has no name to keep them, so it stays.
- **The remote's default branch is the reference** when there is one. Merged only locally is not
  merged: the only copy would be this disk.
- **A new worktree looks exactly like a merged one** (clean, nothing ahead). The worktree's own
  HEAD reflog tells them apart: with a commit made in it, the wait after the last activity is 1
  hour; without one it is 24 hours.
- **Kept on purpose has three marks:** `git worktree lock`, a line in the shared pin file, or a
  user systemd unit that names the tree. The last was found by measurement: a service runs from a
  clean, detached, merged worktree, and it must survive while the service is stopped.
- **An open mandate keeps its tree**, because its agent can be restored after a reboot only while
  its directory exists.
- **Ignored files are moved, never deleted**, unless a command rebuilds them. A `CACHEDIR.TAG`
  marks a rebuildable folder whatever its name; this is how cargo marks `target/`.
- **No `--force`.** git's own refusal is the last guard.
- **Every check that cannot finish keeps the tree**, as in `disk_cleanup.py`.

- **Moved on the same disk, copied to another.** git deletes the originals with the tree, so a copy
  is never deleted once `git worktree remove` has started.
- **One run at a time** (a lock), and the ignored files are listed again right before removal: two
  runs, or a late writer, could otherwise lose a file that git deletes without a word.
- **Commits only the tree's own HEAD log reaches** get a name under `refs/set-kept/` first.

## Risks / Trade-offs

- A tree reached through a symlink is always kept, because the path git lists is not the real one.
- A move across file systems costs space on the target → above 300 MB the tree stays and says so.
- A document that cites a path inside the tree no longer resolves → `kept.json` beside the moved
  files names the old path.
- The local copy of the remote branch may be old → a merged tree is then found one fetch later,
  never removed too early.

## Migration Plan

Dry sweep, read the list, then `install-timer`. Rollback: `systemctl --user disable --now
set-worktree-sweep.timer`.
