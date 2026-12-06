## Why

B-206, measured twice (2026-11-23, 2026-12-06): the commit gate refuses a rebuilt web bundle
because the minifier handed out an identifier equal to a machine name token. The env-marker
category matches case-insensitively on word boundaries, and a minifier's short names cover
every such pair, so whether a build can be committed depends on which names the minifier
happened to choose. The cost: a UI change cannot be committed with its built bundle, and the
tracked bundle lags its source.

The owner's decision (2026-12-06, question relay): generated bundles skip the env-marker
category only. Every other check stays on them.

## What Changes

- The machine-local allow file gains a line type, `generated:<glob>`: a declaration that the
  files under that path glob are build output.
- A declared file skips the env-marker CONTENT category in the staged and the range scan.
  Every other category, and the file-name check, still read it.
- Nothing is exempt by default. The declaration is made by the machine's owner in
  `~/.config/set-core/leakscan-allow.txt`; no file inside a repository can make it.
- A declaration that is wider than build output (no directory, no bundle suffix, a `..`, an
  absolute path) is ignored and said so.
- Every use of the exemption is announced on the scan's output, with the globs that matched.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `env-leak-gate`: one requirement added (declared build output and the env-marker category).

## Impact

- `bin/set-leakscan`, `tests/unit/test_leakscan.py`, `.claude/rules/release-safety.md`,
  `openspec/bugs/README.md` (B-206).
- No change for a machine whose allow file has no `generated:` line.
