## 1. Core

- [x] 1.1 Add `lib/set_orch/glm_review.py`: config loading and project opt-in check [REQ: only-opted-in-projects-are-read]
- [x] 1.2 Cursor handling: first run, ancestor check, ordered commit walk, cursor written last [REQ: commits-are-read-in-order-from-a-cursor]
- [x] 1.3 Per-commit GLM read via `glm_read.read`, prompt asking for claim, file, line, quote [REQ: a-finding-carries-its-evidence]
- [x] 1.4 Evidence check against the commit diff; drop and count findings without a real quote [REQ: a-finding-carries-its-evidence]
- [x] 1.5 `read` markers, schema without approval fields [REQ: no-finding-is-not-an-approval]
- [x] 1.6 No-credit handling: stop, keep cursor, exit code 4 [REQ: credit-exhaustion-never-skips-a-commit]

## 2. Triage and CLI

- [x] 2.1 `--triage`: untriaged findings to `set-verdict`, mark triaged on answer only [REQ: triage-hand-off-is-anthropic-only]
- [x] 2.2 `bin/set-glm-review` with `--since`, `--dry-run`, `--project`, `--triage`; capability-guide row; added to `install.sh` on archive (2026-12-08) — `--status` was listed here but never built, and no requirement needs it [REQ: only-opted-in-projects-are-read]

## 3. Tests

- [x] 3.1 Unit tests with a fake reader for every scenario; stash-check the evidence and no-skip tests [REQ: a-finding-carries-its-evidence]

## 4. Review fixes

- [x] 4.1 Marker states, END line, atomic cursor, per-file evidence, topo order, partial triage answers [REQ: a-read-that-cannot-be-trusted-is-marked-as-such]

## Acceptance Criteria (from spec scenarios)

- [x] AC-1: WHEN a project is not in glm_review.projects THEN it is not read and no directory is created [REQ: only-opted-in-projects-are-read, scenario: project-not-listed]
- [x] AC-2: WHEN the permission check refuses THEN the project is skipped and the cursor unchanged [REQ: only-opted-in-projects-are-read, scenario: glm-refused-for-the-project]
- [x] AC-3: WHEN two newer commits exist THEN they are read oldest first and the cursor ends at the newest [REQ: commits-are-read-in-order-from-a-cursor, scenario: new-commits]
- [x] AC-4: WHEN no cursor exists THEN it is set to head and nothing is read [REQ: commits-are-read-in-order-from-a-cursor, scenario: first-run]
- [x] AC-5: WHEN the cursor is not an ancestor THEN the run stops and changes nothing [REQ: commits-are-read-in-order-from-a-cursor, scenario: cursor-not-an-ancestor]
- [x] AC-6: WHEN the quote is in the diff THEN one record is appended [REQ: a-finding-carries-its-evidence, scenario: quote-present]
- [x] AC-7: WHEN the quote is not in the diff THEN nothing is appended and the drop is counted [REQ: a-finding-carries-its-evidence, scenario: quote-invented]
- [x] AC-8: WHEN GLM reports nothing THEN only a read marker is recorded [REQ: no-finding-is-not-an-approval, scenario: clean-read]
- [x] AC-9: WHEN credit runs out on commit C THEN the cursor stays at B and C is read next run [REQ: credit-exhaustion-never-skips-a-commit, scenario: out-of-credit-mid-run]
- [x] AC-10: WHEN --triage runs THEN findings go to set-verdict and are marked triaged only after an answer [REQ: triage-hand-off-is-anthropic-only, scenario: triage-run]
- [x] AC-11: WHEN GLM answers with prose THEN the marker is read-unparsed [REQ: a-read-that-cannot-be-trusted-is-marked-as-such, scenario: prose-instead-of-findings]
- [x] AC-12: WHEN the cursor file is empty THEN the run errors and reads nothing [REQ: a-read-that-cannot-be-trusted-is-marked-as-such, scenario: corrupt-cursor]
