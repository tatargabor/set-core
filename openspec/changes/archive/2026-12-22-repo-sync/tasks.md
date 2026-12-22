## 1. Framework

- [x] 1.1 `lib/set_sync/core.py`: checkout discovery, classification, pull policy, clone, redeploy
- [x] 1.2 `lib/set_sync/cli.py`, `bin/set-sync`, `install.sh` entry
- [x] 1.3 Unit tests on real temporary git repositories: overlap skip, staged-index skip, conflict abort, ff, merge, dry run, allowlist filter, clone collision; each proven to fail without the guard it tests
- [x] 1.4 `sonnet` review of the diff (2026-12-22): 10 findings (4 critical, all fail-open: ignored files overwritten by a merge, redeploy of a skipped checkout, ignored git exit codes, `.git/hooks` and `core.hooksPath` unchecked), all fixed with a test each; every guard mutation-checked (disabling it fails its test)

## 2. Adoption

- [x] 2.1 Skill `.claude/skills/repo-sync/SKILL.md`
- [x] 2.2 Capability row and capability-guide line
- [x] 2.3 Allowlist set (machine-local); real run 2026-12-22: 14 checkouts pulled, 8 skipped for overlapping uncommitted work, 8 repositories cloned, 12 projects redeployed. Its two FAILs were set-core merging its own hooks into settings.json — the guard was narrowed to accept additive `set-hook-*` entries only (checked against both real diffs: True)
- [x] 2.4 Service step (owner, 2026-12-22): stale set-web restarted (12:40:23, HTTP 200), set-agent-owner flagged only
