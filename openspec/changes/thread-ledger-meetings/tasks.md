## 0. Agreement before any code

- [ ] 0.1 Ask `set-copilot` over the bus for the read command's shape: per project, which recordings are meetings and which are dictations, whether each was reviewed, the findings of reviewed ones with their verbatim words; and whether they would rather deliver findings than be read. Record the answer in `design.md`. *(Asked 2026-12-06 as a batched question, engagement `e-d19cffde38d0`; read it with `set-fleet-ask --show e-d19cffde38d0`. The question names this change by its earlier name, `thread-ledger-meetings-shared`.)* [REQ: meeting-data-comes-through-the-recording-owners-command]

## 1. Meeting source

- [ ] 1.1 `lib/set_orch/threads/sources/meeting.py`: run the agreed command per project; `off` when it is not available, `unreadable` on failure, timeout or unknown shape [REQ: a-project-without-the-command-is-off-not-empty]
- [ ] 1.2 Unreviewed meetings older than `threads.meeting_days` as threads; dictations excluded; close `by-trace` when reviewed [REQ: a-meeting-recording-nobody-reviewed-is-a-thread]
- [ ] 1.3 Findings as candidates with origin `meeting`, under the quote rule; dropped count [REQ: a-reviews-findings-become-candidates-under-the-quote-rule]
- [ ] 1.4 Tests with a stubbed command: each state, a dictation, a finding with and without verbatim words; a test that the source starts no process other than the command [REQ: meeting-data-comes-through-the-recording-owners-command]

## 2. Verification and docs

- [ ] 2.1 Scan a project that has meeting recordings; compare the meeting threads with the recording owner's own status output [REQ: a-meeting-recording-nobody-reviewed-is-a-thread]
- [ ] 2.2 Update the `set-threads` rows in `.claude/rules/capability-guide.md` and the config reference [REQ: a-project-without-the-command-is-off-not-empty]

## Acceptance Criteria (from spec scenarios)

- [ ] AC-1: WHEN the scan reads a project's meeting source THEN the only process it starts for it is the declared read command [REQ: meeting-data-comes-through-the-recording-owners-command, scenario: a-project-with-recordings]
- [ ] AC-2: WHEN the command reports a 14-day-old meeting with its review pending THEN one `meeting` thread is produced [REQ: a-meeting-recording-nobody-reviewed-is-a-thread, scenario: a-meeting-from-two-weeks-ago-never-reviewed]
- [ ] AC-3: WHEN the command reports a dictation with its review pending THEN no thread is produced [REQ: a-meeting-recording-nobody-reviewed-is-a-thread, scenario: a-dictation-with-its-review-pending]
- [ ] AC-4: WHEN a later scan finds the review done THEN the thread closes `by-trace` with "reviewed" [REQ: a-meeting-recording-nobody-reviewed-is-a-thread, scenario: the-meeting-is-reviewed-later]
- [ ] AC-5: WHEN a finding carries a verbatim sentence THEN it is stored as a candidate with that quote [REQ: a-reviews-findings-become-candidates-under-the-quote-rule, scenario: a-finding-with-the-speakers-words]
- [ ] AC-6: WHEN a finding carries no verbatim words THEN it is not stored and the dropped count rises [REQ: a-reviews-findings-become-candidates-under-the-quote-rule, scenario: a-finding-that-is-only-a-summary]
- [ ] AC-7: WHEN a project has no recording tool THEN its meeting source is `off` in `status` [REQ: a-project-without-the-command-is-off-not-empty, scenario: the-command-is-not-installed]
- [ ] AC-8: WHEN the command's answer lacks the fields the source reads THEN the source is `unreadable: shape-not-recognised` and meeting threads stay open [REQ: a-project-without-the-command-is-off-not-empty, scenario: the-commands-answer-changed-shape]
