## Why

A project type sometimes renames or drops a file it deploys. A family's base rule renamed
`rules/<family>-platform.md` to `rules/<family>-base.md` in one release of its type, for example.
`set-project init` writes the new file and leaves the old one in place, because the per-file deploy
never deletes anything. Every project of that type then loads the same rule twice. Measured
2026-12-01 by the type's owner: 13 projects would carry both copies, and one had already removed its
copy by hand.

set-core already solves this for its OWN files: `templates/core/retired-paths.txt`, handled by
`_pv_retire_paths` in `lib/project/deploy_provenance.sh`, removes a retired copy only when the ledger
says set-core wrote it and it still carries those bytes. A project type's manifest has no way to say
the same about the files IT deployed. The only way out today is a hand deletion in every project.

The request came from the type's owner over the agent bus (engagement `e-55cd8080e6b7`).

## What Changes

- A template manifest may carry a top-level `retired:` list of template-relative paths: the same
  spelling as a `core:` entry's `path`, mapped to the target the same way.
- The deploy (`_deploy_single_template`, so both `set-project init` and the module install path)
  handles each retired path after the deployable files:
  - **untouched copy:** the file exists and its sha-256 equals the ledger's recorded hash. It is
    removed, and the ledger forgets the key. The key is not tombstoned: a tombstone means the
    project removed the file, and that is not what happened.
  - **edited copy:** the ledger has a hash and the file differs. The file is kept, with a warning:
    `Kept (retired, locally edited): <path>`.
  - **unknown provenance:** the ledger has no hash for it. The file is kept, with a warning:
    `Kept (retired, unknown provenance): <path>`.
  - **absent:** the file is not there. A ledger entry left for it is dropped quietly, and nothing is
    reported.
  - **dry run:** it reports `Would remove (retired): <path>` and changes nothing.
- A declaration that both deploys and retires the same path is refused before anything is written,
  as a new error code, `retired-and-deployed`.
- `FileOutcome.action` gains `retired`, the structured form of a removal.

## Capabilities

### Modified Capabilities
- `module-install`: one ADDED requirement, "A file a module stops shipping is retired through its
  declaration, and only an untouched copy is removed".

## Impact

- `lib/set_orch/module_declaration.py`: `ModuleDeclaration.retired`, parsing, and the new refusal.
- `lib/set_orch/profile_deploy.py`: the retirement pass and the outcome action.
- `tests/unit/`: new tests for the retirement pass and the refusal.
- Not changed: the core retired-paths list and its bash path. A type's manifest is handled in Python,
  where its deploy already lives.
