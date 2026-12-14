## 1. Framework

- [x] 1.1 `disk_cleanup.py`: manifest, validation, guards, scan, apply
- [x] 1.2 `bin/set-disk`, `install.sh`, `set-project disk`
- [x] 1.3 `set-doctor` manifest check
- [x] 1.4 Unit tests
- [x] 1.5 Two `sonnet` review passes of the deletion guards (10 + 5 fail-open findings), all fixed with tests

## 2. Adoption

- [x] 2.1 This repository's manifest
- [x] 2.2 Machine script lists and applies the declared groups (machine-local)
- [x] 2.3 Docs: reference page and capability rows
- [x] 2.4 Batched requests to the cache-producing projects
- [x] 2.5 A cache producer adopted a manifest: `set-disk scan` listed its group, no problem, no error (2026-12-14)
