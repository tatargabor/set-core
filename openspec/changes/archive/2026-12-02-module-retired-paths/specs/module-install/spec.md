## ADDED Requirements

### Requirement: A file a module stops shipping is retired through its declaration, and only an untouched copy is removed
A module's manifest MAY list template-relative paths under a top-level `retired:` key. These are
mapped to their target paths exactly as file entries are. After the module's files are deployed,
the deploy SHALL handle each retired target as follows:
- when it exists and its sha-256 equals the hash the install ledger recorded for it, it is removed
  and the ledger forgets the key without tombstoning it;
- when the ledger has a hash and the file differs, it is kept and reported as
  `Kept (retired, locally edited): <path>`;
- when the ledger has no hash for it, it is kept and reported as
  `Kept (retired, unknown provenance): <path>`;
- when any declaration deployed in the same run (a parent template, a selected module, or
  another spelling of the same target) ships it, it is kept and reported as
  `Kept (retired, but still shipped in this run): <path>`;
- when it is absent, any ledger entry for it is dropped and nothing is reported.

A dry run SHALL report `Would remove (retired): <path>` for a file it would remove, and SHALL change
neither the file nor the ledger. A declaration that both installs and retires the same path SHALL
be refused before anything is written, with the error code `retired-and-deployed`.

#### Scenario: An untouched retired copy is removed
- **WHEN** a module deployed `rules/old.md` earlier, the copy is unchanged, and the module's manifest now lists `rules/old.md` under `retired:`
- **THEN** the next deploy removes `.claude/rules/old.md`, reports it as retired, and the ledger no longer lists the key and has no tombstone for it

#### Scenario: An edited retired copy is kept
- **WHEN** the project edited its copy of a retired file after the deploy
- **THEN** the file stays byte-for-byte, and the deploy reports `Kept (retired, locally edited): .claude/rules/old.md`

#### Scenario: A copy the ledger never recorded is kept
- **WHEN** a retired path exists in the project but the ledger has no hash for it
- **THEN** the file stays, and the deploy reports `Kept (retired, unknown provenance): <path>`

#### Scenario: A dry run only reports
- **WHEN** the deploy runs with `--dry-run` and an untouched retired copy exists
- **THEN** it reports `Would remove (retired): <path>`, and the file and the ledger are unchanged

#### Scenario: Deploying and retiring the same path is refused
- **WHEN** a manifest lists `rules/x.md` both as a file entry and under `retired:`
- **THEN** the install is refused with `retired-and-deployed` before any file is written

#### Scenario: A path still shipped in the same run is not retired
- **WHEN** a parent template ships `rules/old.md` and the leaf template that inherits it lists `rules/old.md` under `retired:`
- **THEN** the file stays, and the deploy reports `Kept (retired, but still shipped in this run): .claude/rules/old.md`
