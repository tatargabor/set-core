## 0. Agreements before any code

- [ ] 0.1 Ask `set-copilot` over the bus for the read command's shape: per project, which recordings are meetings and which are dictations, whether each was reviewed, the findings of reviewed ones with their verbatim words; and whether they would rather deliver findings than be read. Record the answer in `design.md`. *(Asked 2026-12-06 as a batched question, engagement `e-d19cffde38d0`; read it with `set-fleet-ask --show e-d19cffde38d0`.)* [REQ: meeting-data-comes-through-the-recording-owners-command]
- [ ] 0.2 Get the owner's answer on how the second person's machine is reached (an ssh alias, the bus, or no shared view) and record it in `design.md`; if it is not ssh, revise `thread-remote-ledger` before building [REQ: a-host-is-read-only-when-the-owner-lists-it]

## 1. Meeting source

- [ ] 1.1 `lib/set_orch/threads/sources/meeting.py`: run the agreed command per project; `off` when it is not available, `unreadable` on failure, timeout or unknown shape [REQ: a-project-without-the-command-is-off-not-empty]
- [ ] 1.2 Unreviewed meetings older than `threads.meeting_days` as threads; dictations excluded; close `by-trace` when reviewed [REQ: a-meeting-recording-nobody-reviewed-is-a-thread]
- [ ] 1.3 Findings as candidates with origin `meeting`, under the quote rule; dropped count [REQ: a-reviews-findings-become-candidates-under-the-quote-rule]
- [ ] 1.4 Tests with a stubbed command: each state, a dictation, a finding with and without verbatim words; a test that the source starts no process other than the command [REQ: meeting-data-comes-through-the-recording-owners-command]

## 2. Remote ledger

- [ ] 2.1 `set-threads list --json --shared`: `threads.share`, `threads.share.projects`, the fields that are never in the answer [REQ: sharing-is-switched-on-at-the-machine-that-holds-the-ledger]
- [ ] 2.2 `lib/set_orch/threads/remote.py`: `threads.hosts` resolution (reusing `heavy_runs.hosts` aliases), the ssh call with a timeout, per-host state [REQ: a-host-is-read-only-when-the-owner-lists-it]
- [ ] 2.3 In-memory hold of at most ten minutes; no write of host data; a test lists the local state directory after a remote read and greps it for a fixture ask [REQ: a-hosts-threads-are-shown-and-never-stored]
- [ ] 2.4 `set-threads list --host <name>` and `--all-hosts`; `GET /api/fleet/threads?source=`; the panel's source choice, source marks and host states; header count local only [REQ: the-list-and-the-panel-name-the-source]
- [ ] 2.5 Rows from a host offer no action; the action endpoints refuse a host thread id [REQ: a-hosts-thread-is-read-only-here]
- [ ] 2.6 Web unit tests for the source choice and the host states; `pnpm build` in `web/` [REQ: the-list-and-the-panel-name-the-source]

## 3. Verification and docs

- [ ] 3.1 Scan a project that has meeting recordings; compare the meeting threads with the recording owner's own status output [REQ: a-meeting-recording-nobody-reviewed-is-a-thread]
- [ ] 3.2 Read one real host with sharing off, then on; look at the panel in both states [REQ: the-list-and-the-panel-name-the-source]
- [ ] 3.3 Update the `set-threads` rows in `.claude/rules/capability-guide.md` and the config reference [REQ: a-host-is-read-only-when-the-owner-lists-it]

## Acceptance Criteria (from spec scenarios)

- [ ] AC-1: WHEN the scan reads a project's meeting source THEN the only process it starts for it is the declared read command [REQ: meeting-data-comes-through-the-recording-owners-command, scenario: a-project-with-recordings]
- [ ] AC-2: WHEN the command reports a 14-day-old meeting with its review pending THEN one `meeting` thread is produced [REQ: a-meeting-recording-nobody-reviewed-is-a-thread, scenario: a-meeting-from-two-weeks-ago-never-reviewed]
- [ ] AC-3: WHEN the command reports a dictation with its review pending THEN no thread is produced [REQ: a-meeting-recording-nobody-reviewed-is-a-thread, scenario: a-dictation-with-its-review-pending]
- [ ] AC-4: WHEN a later scan finds the review done THEN the thread closes `by-trace` with "reviewed" [REQ: a-meeting-recording-nobody-reviewed-is-a-thread, scenario: the-meeting-is-reviewed-later]
- [ ] AC-5: WHEN a finding carries a verbatim sentence THEN it is stored as a candidate with that quote [REQ: a-reviews-findings-become-candidates-under-the-quote-rule, scenario: a-finding-with-the-speakers-words]
- [ ] AC-6: WHEN a finding carries no verbatim words THEN it is not stored and the dropped count rises [REQ: a-reviews-findings-become-candidates-under-the-quote-rule, scenario: a-finding-that-is-only-a-summary]
- [ ] AC-7: WHEN a project has no recording tool THEN its meeting source is `off` in `status` [REQ: a-project-without-the-command-is-off-not-empty, scenario: the-command-is-not-installed]
- [ ] AC-8: WHEN the command's answer lacks the fields the source reads THEN the source is `unreadable: shape-not-recognised` and meeting threads stay open [REQ: a-project-without-the-command-is-off-not-empty, scenario: the-commands-answer-changed-shape]
- [ ] AC-9: WHEN `threads.hosts` is unset THEN no ssh connection is made and the panel offers no source choice [REQ: a-host-is-read-only-when-the-owner-lists-it, scenario: no-host-configured]
- [ ] AC-10: WHEN a host with `threads.share` unset is asked THEN it answers `not-shared` and is shown as not shared [REQ: sharing-is-switched-on-at-the-machine-that-holds-the-ledger, scenario: sharing-is-off]
- [ ] AC-11: WHEN the host's `threads.share.projects` names two projects THEN the answer holds only their threads [REQ: sharing-is-switched-on-at-the-machine-that-holds-the-ledger, scenario: sharing-limited-to-two-projects]
- [ ] AC-12: WHEN the panel has shown a host's threads THEN no file under local state holds a title or ask from that host [REQ: a-hosts-threads-are-shown-and-never-stored, scenario: after-a-remote-read]
- [ ] AC-13: WHEN the ssh connection to a host times out THEN the panel names it unreachable and shows no count [REQ: the-list-and-the-panel-name-the-source, scenario: an-unreachable-host]
- [ ] AC-14: WHEN the owner chooses "all" with one reachable host THEN both machines' threads are listed with their source and the header count is unchanged [REQ: the-list-and-the-panel-name-the-source, scenario: all-sources]
- [ ] AC-15: WHEN the panel shows a thread from a host THEN the row offers no action [REQ: a-hosts-thread-is-read-only-here, scenario: a-row-from-another-machine]
