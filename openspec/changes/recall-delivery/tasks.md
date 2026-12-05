## 1. Capability map (core: `lib/set_orch/recall/capabilities.py`, `lib/set_orch/project_roles.py`)

- [x] 1.1 `capabilities.py`: path in the set-core config dir, load + validate (`need`, `use` required; `how`, `keywords`, `projects` optional), loud error naming index and key, `append_entry()` that appends text without rewriting the file [REQ: capability-map-comes-from-a-machine-local-file]
- [x] 1.2 `templates/capabilities.example.yaml` with one commented example and the never-commit note [REQ: capability-map-comes-from-a-machine-local-file]
- [x] 1.3 `project_roles.render()` gets the applicable entries and appends the capability section; `generate()` loads the map once; scoped entries only into their projects; archived projects included [REQ: every-generated-role-rule-carries-the-capability-map]
- [x] 1.4 Public tree: the `projects` scope is never printed, entry text verbatim, the public line stays [REQ: a-public-repository-s-rule-does-not-name-a-private-project-through-the-map]
- [x] 1.5 `set-project roles --check` validates the map: absent → informational, invalid → non-zero, more than 30 entries → a warning [REQ: capability-map-comes-from-a-machine-local-file]
- [x] 1.6 Unit tests: render with and without map, scoped entry, invalid entry, public tree [REQ: every-generated-role-rule-carries-the-capability-map]

## 2. Correction capture and candidates (core: `lib/set_orch/recall/candidates.py`, `hooks.py`)

- [x] 2.1 Correction patterns (HU with/without diacritics + EN) from the measured corrections, plus machine-local `recall-patterns.txt`; a pure `is_correction(text)` with tests over measured positives and ordinary prompts [REQ: an-owner-correction-toward-existing-automation-is-recognised-in-the-same-turn]
- [x] 2.2 `bin/set-hook-recall-correction` (UserPromptSubmit): on a match, `additionalContext` naming the capability section and `set-kb search`; never blocks; any error → exit 0 with a warning [REQ: an-owner-correction-toward-existing-automation-is-recognised-in-the-same-turn]
- [x] 2.3 Candidate queue in the machine-local data dir (`recall/candidates.jsonl`): append with id, kind, project, session, ts, pattern, truncated owner text and previous agent text from `transcript_path`; log lines carry id + project only [REQ: a-recognised-correction-is-queued-as-a-candidate-locally]
- [x] 2.4 `collect`: read the auto-answer decision log from a cursor; queue `relay-answer` for outcome no-decision/below-bar with a human answer, excluding permission and outward-step reasons; idempotent by decision id [REQ: hand-answered-relayed-questions-become-candidates]
- [x] 2.5 Grouping and ranking: per project, Jaccard over folded tokens ≥ 0.5, ordered by count then recency [REQ: candidates-are-ranked-by-recurrence]
- [x] 2.6 Accept `--capability` (append to the map, regenerate roles), accept `--taught` (via `relay_teach.append_rule` + `commit_rule` in the project's main checkout), `dismiss`; decisions recorded as queue lines, never deletions [REQ: the-owner-accepts-or-dismisses-a-candidate]
- [x] 2.7 Doctor line: waiting group count + `set-recall candidates`, silent at zero [REQ: waiting-candidates-are-visible-without-asking]
- [x] 2.8 Unit tests: hook output, queue line shape, collect idempotency and exclusions, ranking, accept/dismiss [REQ: hand-answered-relayed-questions-become-candidates]

## 3. Handback guard (core: `lib/set_orch/recall/hooks.py`, `bin/set-hook-handback`)

- [x] 3.1 Handback-shape matcher (HU + EN, NEED INPUT / password / code / sign in / by hand) and keyword match against map entries, folded [REQ: a-covered-handback-is-blocked-once-with-the-matching-entry]
- [x] 3.2 Stop hook: read the last assistant text from `transcript_path`, on both signals print a block decision quoting `need`/`use`/`how` [REQ: a-covered-handback-is-blocked-once-with-the-matching-entry]
- [x] 3.3 Bounds: `stop_hook_active` → allow; once per entry per session (runtime state file); `recall.handback_guard` false → allow without reading; error → allow + warning [REQ: the-guard-cannot-loop-and-is-bounded]
- [x] 3.4 Unit tests: covered handback blocks, uncovered allows, second stop allows, switch off [REQ: the-guard-cannot-loop-and-is-bounded]

## 4. `set-kb` memory source (core: `lib/set_kb/`)

- [x] 4.1 `memory` config key (bool, default true), validated; native memory path derived from the project root [REQ: the-native-memory-directory-is-an-implicit-source]
- [x] 4.2 Implicit `@memory` source in the index, channel `memory`; `sources` and `doctor` list it or say why absent; `get @memory/<file>` [REQ: the-native-memory-directory-is-an-implicit-source]
- [x] 4.3 Unit tests: found by search, switched off, absent directory [REQ: the-native-memory-directory-is-an-implicit-source]

## 5. Audit and CLI (core: `lib/set_orch/recall/audit.py`, `bin/set-recall`)

- [x] 5.1 Transcript miner with the measured exclusions, parallel, counts by default, `--show`, `--json`, `--days` [REQ: the-audit-measures-recall-over-real-transcripts]
- [x] 5.2 `--replay-guard`: would-fire count per entry over agent final texts [REQ: the-audit-replays-the-handback-guard]
- [x] 5.3 `bin/set-recall` with `candidates`, `collect`, `accept`, `dismiss`, `audit` [REQ: the-owner-accepts-or-dismisses-a-candidate]
- [x] 5.4 Unit tests on fixture transcripts: exclusions, counts, no text without `--show` [REQ: the-audit-measures-recall-over-real-transcripts]

## 6. Deploy and docs

- [x] 6.1 `set-deploy-hooks`: UserPromptSubmit `set-hook-recall-correction` (timeout 5) and Stop `set-hook-handback` (timeout 10) in the base set; header comment updated; existing deploy tests pass [REQ: an-owner-correction-toward-existing-automation-is-recognised-in-the-same-turn]
- [x] 6.2 Capability guide row for `set-recall`; reference doc `docs/reference/recall.md` (map format, candidates, guard, audit, switches) [REQ: capability-map-comes-from-a-machine-local-file]
- [x] 6.3 Measure: `set-recall audit --days 21 --replay-guard` against the first map; record the numbers in B-313 [REQ: the-audit-replays-the-handback-guard]

## 7. Verify findings (2026-12-05)

- [x] 7.1 W1: design D8 and the handback spec describe the measured matcher (tail, proximity, tool already named); dead `covering()` removed [REQ: a-covered-handback-is-blocked-once-with-the-matching-entry]
- [x] 7.2 W2: the audit replay maps transcript slugs to registry names, so scoped entries replay as live [REQ: the-audit-replays-the-handback-guard]
- [x] 7.3 W3: a refused taught commit raises and keeps the group waiting; the success path is tested [REQ: the-owner-accepts-or-dismisses-a-candidate]
- [x] 7.4 W4: wrapper fail-open tested by subprocess; a queue failure no longer withholds the context [REQ: an-owner-correction-toward-existing-automation-is-recognised-in-the-same-turn]
- [x] 7.5 W5: a correction is taught only with the owner's own `--question`/`--answer`; the text to be written is printed first [REQ: the-owner-accepts-or-dismisses-a-candidate]
- [x] 7.6 S1/S4: the doctor line is informational (`ok`); an unreadable registry is a clean refusal [REQ: waiting-candidates-are-visible-without-asking]

- [x] 7.7 Rollout found a fail-quiet deploy defect: the "already canonical" early return did not know the two new hooks, so 43 of 50 trees got nothing. Fixed, held by `tests/unit/test_deploy_hooks_recall.py` (fails 2/2 without the fix); redeployed and read back in all 50 trees [REQ: an-owner-correction-toward-existing-automation-is-recognised-in-the-same-turn]

## 8. First live collect (2026-12-05)

- [x] 8.1 `set-recall collect` on the live decision log queued 327 hand answers into 321 groups; the doctor reported 321 waiting. Measured: 0 groups recurred across sessions, and the six "×2" groups were each one session's question relayed twice. The count is now distinct sessions, and a one-session relay-answer group is left out of the default list and the doctor line (`--all` lists it, the list says how many it left out); corrections still show from the first one. Held by four tests in `tests/unit/test_recall_candidates.py`, three of which fail without the fix [REQ: candidates-are-ranked-by-recurrence]
- [ ] 8.2 The handback guard marks an entry as fired BEFORE its block is delivered. Measured 2026-12-05 18:41 in a consumer session: the guard fired on a "/login, you type the password" handback, the owner typed at the same moment, Claude Code recorded the Stop hooks as `hook_cancelled`, and the block never reached the agent, yet the runtime state says fired, so it stays silent for the rest of that session. Fail direction: silent. Fix idea: on the next Stop, check the transcript for the block text after the marked time and un-mark if absent [REQ: the-guard-cannot-loop-and-is-bounded]
- [ ] 8.3 The correction hook missed the owner's pointer to the tool. Same session: the owner answered the handback with a short pointer that named the capability's tool ("<tool> tudod, …" — the tool, then "you know"), and `is_correction` returned None, so no candidate was queued (0 `correction` candidates since the rollout). The agent did switch to the tool after it. Fix idea: a prompt that names a capability entry's tool right after an agent handback turn counts as a correction, derived from the map instead of a fixed phrase list [REQ: an-owner-correction-toward-existing-automation-is-recognised-in-the-same-turn]

## Acceptance Criteria (from spec scenarios)

### capability-map-comes-from-a-machine-local-file
- [x] AC-1: WHEN `capabilities.yaml` does not exist THEN the rules carry no capability section and `--check` reports it absent, not an error [REQ: capability-map-comes-from-a-machine-local-file, scenario: no-map-file]
- [x] AC-2: WHEN an entry lacks `need` or `use` THEN `--check` exits non-zero naming index and key [REQ: capability-map-comes-from-a-machine-local-file, scenario: invalid-entry]

### every-generated-role-rule-carries-the-capability-map
- [x] AC-3: WHEN the map has a sign-in entry and P never used the tool THEN P's rule contains the entry [REQ: every-generated-role-rule-carries-the-capability-map, scenario: map-reaches-a-project-that-never-used-the-tool]
- [x] AC-4: WHEN an entry has `projects: [A]` THEN A's rule has it and B's does not [REQ: every-generated-role-rule-carries-the-capability-map, scenario: scoped-entry]

### a-public-repository-s-rule-does-not-name-a-private-project-through-the-map
- [x] AC-5: WHEN rendering for a public repository THEN the entry is rendered and the public line stays [REQ: a-public-repository-s-rule-does-not-name-a-private-project-through-the-map, scenario: public-tree-private-owner-project]

### an-owner-correction-toward-existing-automation-is-recognised-in-the-same-turn
- [x] AC-6: WHEN the owner submits "miért kellek én egy teszt fiókhoz?" THEN additional context names the capability section and `set-kb search` [REQ: an-owner-correction-toward-existing-automation-is-recognised-in-the-same-turn, scenario: correction-recognised]
- [x] AC-7: WHEN a prompt has no correction pattern THEN the hook outputs nothing, exit 0 [REQ: an-owner-correction-toward-existing-automation-is-recognised-in-the-same-turn, scenario: ordinary-prompt]

### a-recognised-correction-is-queued-as-a-candidate-locally
- [x] AC-8: WHEN a correction is recognised in P THEN one `correction` line for P is queued and the log carries only id and project [REQ: a-recognised-correction-is-queued-as-a-candidate-locally, scenario: candidate-written]

### hand-answered-relayed-questions-become-candidates
- [x] AC-9: WHEN the decider abstained and the owner answered THEN one `relay-answer` candidate is queued and a second collect adds nothing [REQ: hand-answered-relayed-questions-become-candidates, scenario: abstained-then-answered]
- [x] AC-10: WHEN the decision was excluded as an outward send THEN no candidate [REQ: hand-answered-relayed-questions-become-candidates, scenario: outward-step-skipped]

### candidates-are-ranked-by-recurrence
- [x] AC-11: WHEN three similar corrections and one other are queued THEN the group of three is first with count 3 [REQ: candidates-are-ranked-by-recurrence, scenario: a-recurring-correction-leads]
- [x] AC-11a: WHEN one session relayed the same question twice THEN count 1, left out by default, listed with `--all` [REQ: candidates-are-ranked-by-recurrence, scenario: a-question-relayed-twice-in-one-session]
- [x] AC-11b: WHEN the same question was answered in two sessions THEN listed with count 2 [REQ: candidates-are-ranked-by-recurrence, scenario: a-question-answered-in-two-sessions]

### the-owner-accepts-or-dismisses-a-candidate
- [x] AC-12: WHEN accepted with `--capability` THEN the map gains the entry, roles regenerate, group accepted [REQ: the-owner-accepts-or-dismisses-a-candidate, scenario: accept-into-the-map]
- [x] AC-13: WHEN dismissed THEN it leaves the list and its record stays marked dismissed [REQ: the-owner-accepts-or-dismisses-a-candidate, scenario: dismiss]

### waiting-candidates-are-visible-without-asking
- [x] AC-14: WHEN two groups wait THEN the doctor prints one line with "2" and `set-recall candidates` [REQ: waiting-candidates-are-visible-without-asking, scenario: candidates-waiting]

### a-covered-handback-is-blocked-once-with-the-matching-entry
- [x] AC-15: WHEN the final text asks for a test-account password and the map covers it THEN a block decision names the tool [REQ: a-covered-handback-is-blocked-once-with-the-matching-entry, scenario: password-handback-covered-by-the-map]
- [x] AC-16a: WHEN the final text already names the entry's tool THEN nothing [REQ: a-covered-handback-is-blocked-once-with-the-matching-entry, scenario: the-tool-is-already-named]
- [x] AC-16: WHEN the final text asks for a design choice THEN nothing [REQ: a-covered-handback-is-blocked-once-with-the-matching-entry, scenario: handback-not-covered]

### the-guard-cannot-loop-and-is-bounded
- [x] AC-17: WHEN the agent stops again after the block THEN the stop is allowed [REQ: the-guard-cannot-loop-and-is-bounded, scenario: second-stop-after-a-block]
- [x] AC-18: WHEN `recall.handback_guard` is false THEN every stop is allowed without reading [REQ: the-guard-cannot-loop-and-is-bounded, scenario: switched-off]

### the-audit-measures-recall-over-real-transcripts
- [x] AC-19: WHEN `set-recall audit --days 21` runs THEN counts only, no transcript text [REQ: the-audit-measures-recall-over-real-transcripts, scenario: counts-only-by-default]
- [x] AC-20: WHEN a continuation summary contains "already have" THEN it is not a correction [REQ: the-audit-measures-recall-over-real-transcripts, scenario: compaction-summary-excluded]

### the-audit-replays-the-handback-guard
- [x] AC-21: WHEN the map has a sign-in entry and the window has password handbacks THEN the replay reports ≥ 1 would-fire for it [REQ: the-audit-replays-the-handback-guard, scenario: replay-on-the-measured-window]

### the-native-memory-directory-is-an-implicit-source
- [x] AC-22: WHEN memory holds a sign-in note THEN search lists it under `@memory` [REQ: the-native-memory-directory-is-an-implicit-source, scenario: memory-found-by-search]
- [x] AC-23: WHEN `"memory": false` THEN no `@memory` source and `sources` says off by config [REQ: the-native-memory-directory-is-an-implicit-source, scenario: switched-off]
- [x] AC-24: WHEN no memory directory THEN repository-only search and `sources` says absent [REQ: the-native-memory-directory-is-an-implicit-source, scenario: no-memory-directory]
