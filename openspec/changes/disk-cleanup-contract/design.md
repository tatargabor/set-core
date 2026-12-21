## Context

A cleanup rule that lives in one machine script needs an edit for every new cache producer, and
the script's author cannot know which folder is evidence and which is waste. The repository knows;
the framework knows how to delete safely.

## Decisions

- **Declare, never delete.** A repository has no apply hook. A hook that deletes would bypass every
  guard and each repository would re-learn the same lessons.
- **`apply` recomputes the selection** and deletes only requested paths that are still in it. One
  code path for scan and re-check, so they cannot drift.
- **Trust split.** A committed manifest is code anybody with a commit can change, and the repository
  may be public: it names only paths inside the tree or under `~/.cache/<dir>/` and runs no
  command. Other roots and `list:` commands are machine-local.
- **`list:` output is candidates only**; the same guards apply. This covers a selection a glob
  cannot express (a citation form, a lane's state).
- **A git checkout is never deleted** by a manifest, even a clean one. Worktrees have their own
  rule in the machine script, which saves ignored files first. Alternative (check dirty and
  unpushed, then delete) rejected: ignored files would be lost unsaved.
- **The declaration wins over generic rules**: the machine script drops a generic candidate that a
  manifest declares or pins.

## Risks / Trade-offs

- The citation search matches the full folder name only. A document that cites a run by time stamp
  alone is missed → such a repository uses a `list:` command or `keep:`.
- An `auto` group is deleted without asking → it needs `rebuild`, an age, and passes every guard.
- A run written by no process and cited nowhere can still be wanted → `ask` is the default advice.

## Migration Plan

Adopt in this repository first; then each cache-producing project declares its own manifest, asked
by a batched request. Rollback: remove the manifest; nothing else changes.
