## 1. Core

- [ ] 1.1 Add `lib/set_orch/glm_review.py`: config loading and project opt-in check [REQ: only-opted-in-projects-are-read]
- [ ] 1.2 Cursor handling: first run, ancestor check, ordered commit walk, cursor written last [REQ: commits-are-read-in-order-from-a-cursor]
- [ ] 1.3 Per-commit GLM read via `glm_read.read`, prompt asking for claim, file, line, quote [REQ: a-finding-carries-its-evidence]
- [ ] 1.4 Evidence check against the commit diff; drop and count findings without a real quote [REQ: a-finding-carries-its-evidence]
- [ ] 1.5 `read` markers, schema without approval fields [REQ: no-finding-is-not-an-approval]
- [ ] 1.6 No-credit handling: stop, keep cursor, exit code 4 [REQ: credit-exhaustion-never-skips-a-commit]

## 2. Triage and CLI

- [ ] 2.1 `--triage`: untriaged findings to `set-verdict`, mark triaged on answer only [REQ: triage-hand-off-is-anthropic-only]
- [ ] 2.2 `bin/set-glm-review` with `--since`, `--dry-run`, `--status`; capability-guide row [REQ: only-opted-in-projects-are-read]

## 3. Tests

- [ ] 3.1 Unit tests with a fake reader for every scenario; stash-check the evidence and no-skip tests [REQ: a-finding-carries-its-evidence]

## Acceptance Criteria (from spec scenarios)

- [ ] AC-1: WHEN a project is not in glm_review.projects THEN it is not read and no directory is created [REQ: only-opted-in-projects-are-read, scenario: project-not-listed]
- [ ] AC-2: WHEN the permission check refuses THEN the project is skipped and the cursor unchanged [REQ: only-opted-in-projects-are-read, scenario: glm-refused-for-the-project]
- [ ] AC-3: WHEN two newer commits exist THEN they are read oldest first and the cursor ends at the newest [REQ: commits-are-read-in-order-from-a-cursor, scenario: new-commits]
- [ ] AC-4: WHEN no cursor exists THEN it is set to head and nothing is read [REQ: commits-are-read-in-order-from-a-cursor, scenario: first-run]
- [ ] AC-5: WHEN the cursor is not an ancestor THEN the run stops and changes nothing [REQ: commits-are-read-in-order-from-a-cursor, scenario: cursor-not-an-ancestor]
- [ ] AC-6: WHEN the quote is in the diff THEN one record is appended [REQ: a-finding-carries-its-evidence, scenario: quote-present]
- [ ] AC-7: WHEN the quote is not in the diff THEN nothing is appended and the drop is counted [REQ: a-finding-carries-its-evidence, scenario: quote-invented]
- [ ] AC-8: WHEN GLM reports nothing THEN only a read marker is recorded [REQ: no-finding-is-not-an-approval, scenario: clean-read]
- [ ] AC-9: WHEN credit runs out on commit C THEN the cursor stays at B and C is read next run [REQ: credit-exhaustion-never-skips-a-commit, scenario: out-of-credit-mid-run]
- [ ] AC-10: WHEN --triage runs THEN findings go to set-verdict and are marked triaged only after an answer [REQ: triage-hand-off-is-anthropic-only, scenario: triage-run]
