## 1. Ledger

- [ ] 1.1 Create `lib/set_orch/threads/ledger.py`: the thread record, id from source + project key + source key, states `open` / `later` / `closed` [REQ: a-thread-is-one-record-with-a-stable-identity]
- [ ] 1.2 Load and save one file per project under the local state directory, mode 600, atomic write, scan lock [REQ: the-ledger-lives-outside-every-repository]
- [ ] 1.3 Merge a scan result into the ledger: update `last_seen`, close `by-trace` with the observed line, reopen after a `by-trace` close, keep `dropped` closed [REQ: a-thread-closes-on-evidence-and-is-never-removed]
- [ ] 1.4 Per project and source read state (`read` / `unreadable:<reason>` / `off`); an unreadable source closes nothing [REQ: a-source-that-cannot-be-read-says-so]

## 2. Sources

- [ ] 2.1 `sources/change.py`: open changes with open tasks, dated by the last commit on the default ref, uncommitted edits count as activity [REQ: a-scan-collects-unfinished-work-from-six-sources]
- [ ] 2.2 `sources/handoff.py`: handoff files older than `threads.handoff_days` whose header line is in no other session's `user` or `attachment` record [REQ: a-scan-collects-unfinished-work-from-six-sources]
- [ ] 2.3 `sources/close.py` and `sources/request.py`, reading through `fleet/close_record.py` and `fleet/engagement.py` [REQ: a-scan-collects-unfinished-work-from-six-sources]
- [ ] 2.4 `sources/session.py`: person-driven sessions by `promptSource`, end state, the 24-hour quiet rule, the shape check, a size-and-mtime cursor [REQ: a-scan-collects-unfinished-work-from-six-sources]
- [ ] 2.5 Tests that hold the three wrong patterns from the research: the id from an `ls` output, the hook-injected handoff, the SDK-driven cut-off session [REQ: a-scan-collects-unfinished-work-from-six-sources]
- [ ] 2.7 Handoff judged only with a known writer session; cached transcript facts outlive the transcript; the 30-day bound on every uncached transcript; a close is resumed when its session's transcript changed after the close — each with the wrong pattern as a test [REQ: a-scan-collects-unfinished-work-from-six-sources]
- [ ] 2.8 `sources/mandate.py`: a work mandate that ended not `agent-done` and was not continued (session unchanged, no handoff of it taken up), read through the mandate store; `threads.mandate_hours`; the title never copies the goal (B-347, second half) [REQ: a-scan-collects-unfinished-work-from-six-sources]
- [ ] 2.9 Merge closes a thread only with an evidence line; an unreadable ledger file is moved aside or left, never overwritten; `list` and `status` report unreadable ledger files [REQ: a-ledger-file-that-cannot-be-read-is-never-overwritten]
- [ ] 2.6 Tests for every `unreadable` reason, each asserting the existing threads stay open [REQ: a-source-that-cannot-be-read-says-so]

## 3. Command

- [ ] 3.1 `bin/set-threads` with `scan`: registry walk, `threads.skip`, `threads.sources`, one project read once, no model call, no write into a project [REQ: the-scan-reads-and-never-changes-a-project]
- [ ] 3.2 `list` (`--project`, `--source`, `--all`, `--json`, absolute file pointers) and `status` [REQ: the-command-lists-and-counts-threads]
- [ ] 3.3 `drop <id> --reason`, bulk `drop --source S --project P --reason`, `later <id> --until` [REQ: a-thread-closes-on-evidence-and-is-never-removed]
- [ ] 3.4 Log lines and the scan summary carry counts, sources, states and ids only; a test greps the log of a fixture scan for a fixture title [REQ: the-ledger-lives-outside-every-repository]
- [ ] 3.5 `setup`, `setup --remove`, `setup --status`: the hourly user timer [REQ: a-timer-runs-the-scan]

## 4. Fleet screen

- [ ] 4.1 `lib/set_orch/api/fleet_threads.py`: `GET /api/fleet/threads`, `POST …/{id}/drop`, `POST …/{id}/later`; register the router [REQ: the-fleet-header-shows-the-open-count]
- [ ] 4.2 Header chip with the total, the mark for an unreadable source or an old scan [REQ: the-fleet-header-shows-the-open-count]
- [ ] 4.3 Panel: threads by project and source, age, title, pointer opening in the file view, Drop with a reason, Later [REQ: the-fleet-header-shows-the-open-count]
- [ ] 4.4 Web unit tests for the chip states and the panel; `pnpm build` in `web/` [REQ: the-fleet-header-shows-the-open-count]

## 5. Verification and docs

- [ ] 5.1 Run `set-threads scan` on this machine; compare the handoff and session counts with `docs/research/scripts/thread_handoff_pickup.py` and `thread_session_scan.py`, and record both in this file [REQ: a-scan-collects-unfinished-work-from-six-sources]
- [ ] 5.2 After the scan, `git status` in three registered projects shows nothing new [REQ: the-scan-reads-and-never-changes-a-project]
- [ ] 5.3 Look at the header chip and the panel in the running fleet (a screenshot, not a count) [REQ: the-fleet-header-shows-the-open-count]
- [ ] 5.4 Add the `set-threads` row to `.claude/rules/capability-guide.md` and the `threads.*` settings to the config reference [REQ: the-command-lists-and-counts-threads]

## Acceptance Criteria (from spec scenarios)

- [ ] AC-1: WHEN a change has 15 ticked tasks, 1 open task and a last commit 20 days old THEN one `change` thread names it with "15 of 16" [REQ: a-scan-collects-unfinished-work-from-six-sources, scenario: a-change-with-open-tasks-and-no-recent-commit]
- [ ] AC-2: WHEN a change's last commit is 20 days old and `tasks.md` has uncommitted edits THEN no thread is produced [REQ: a-scan-collects-unfinished-work-from-six-sources, scenario: a-change-with-uncommitted-work-is-not-stale]
- [ ] AC-3: WHEN a 5-day-old handoff's file name is in another session only through an `ls` output THEN a `handoff` thread is produced [REQ: a-scan-collects-unfinished-work-from-six-sources, scenario: a-handoff-that-only-a-directory-listing-mentioned]
- [ ] AC-4: WHEN a handoff's header line is in an `attachment` record of a later session THEN no thread is produced [REQ: a-scan-collects-unfinished-work-from-six-sources, scenario: a-handoff-injected-by-a-hook-counts-as-taken-up]
- [ ] AC-5: WHEN a transcript ends inside a tool call and all its prompts are `sdk` THEN no thread is produced [REQ: a-scan-collects-unfinished-work-from-six-sources, scenario: a-headless-run-cut-off-inside-a-tool-call]
- [ ] AC-6: WHEN a session with three typed prompts ended inside a tool call 2 days ago THEN one `session` thread is produced [REQ: a-scan-collects-unfinished-work-from-six-sources, scenario: a-persons-session-cut-off-two-days-ago]
- [ ] AC-7: WHEN the git call dating a project's changes times out THEN the source is `unreadable: timeout` and existing change threads stay open [REQ: a-source-that-cannot-be-read-says-so, scenario: a-project-whose-git-call-times-out]
- [ ] AC-8: WHEN no transcript of a project carries `promptSource` THEN the session source is `unreadable: shape-not-recognised` [REQ: a-source-that-cannot-be-read-says-so, scenario: a-transcript-format-without-promptsource]
- [ ] AC-9: WHEN two scans a day apart find the same stale change THEN the ledger holds one thread with the first `first_seen` [REQ: a-thread-is-one-record-with-a-stable-identity, scenario: the-same-stale-change-on-two-scans]
- [ ] AC-10: WHEN a change with an open thread is archived THEN the thread closes `by-trace` with "change archived" [REQ: a-thread-closes-on-evidence-and-is-never-removed, scenario: the-change-was-archived]
- [ ] AC-11: WHEN `set-threads drop <id>` has no reason THEN it refuses and the thread stays open [REQ: a-thread-closes-on-evidence-and-is-never-removed, scenario: drop-without-a-reason]
- [ ] AC-12: WHEN a scan finds a `dropped` thread's condition still holding THEN the thread stays closed [REQ: a-thread-closes-on-evidence-and-is-never-removed, scenario: a-dropped-thread-is-found-again]
- [ ] AC-13: WHEN a scan produces threads for a project THEN `git status` there shows nothing and the log line has no title [REQ: the-ledger-lives-outside-every-repository, scenario: a-scan-of-a-project]
- [ ] AC-14: WHEN a scan starts while another holds the lock THEN it exits "scan already running" and writes nothing [REQ: the-scan-reads-and-never-changes-a-project, scenario: two-scans-at-once]
- [ ] AC-15: WHEN the owner runs `set-threads list --project P` THEN only P's open threads print, by source, oldest first [REQ: the-command-lists-and-counts-threads, scenario: listing-one-project]
- [ ] AC-16: WHEN the last scan could not read P's handoff source THEN `set-threads status` names it with its reason [REQ: the-command-lists-and-counts-threads, scenario: a-source-was-unreadable]
- [ ] AC-17: WHEN one project's change source is unreadable THEN the header count is marked and the panel names the project and source [REQ: the-fleet-header-shows-the-open-count, scenario: unreadable-source-on-the-header]
- [ ] AC-18: WHEN the owner drops a row with a reason THEN the thread leaves the list and the count falls by one [REQ: the-fleet-header-shows-the-open-count, scenario: dropping-from-the-panel]
- [ ] AC-19: WHEN no scan has run for five hours THEN the header count is marked old and the panel says when the last scan ran [REQ: the-fleet-header-shows-the-open-count, scenario: the-scan-has-not-run]
- [ ] AC-20: WHEN the owner runs `set-threads setup` then `setup --remove` THEN the timer exists after the first and is gone after the second [REQ: a-timer-runs-the-scan, scenario: setup-and-removal]
- [ ] AC-21: WHEN a handoff is 90 days old and no transcript of its writer session was read THEN no thread is produced and none is closed [REQ: a-scan-collects-unfinished-work-from-six-sources, scenario: a-handoff-older-than-the-session-store]
- [ ] AC-22: WHEN the session store deletes the writer's transcript of an open handoff thread THEN the thread stays open [REQ: a-scan-collects-unfinished-work-from-six-sources, scenario: the-writers-transcript-is-deleted-later]
- [ ] AC-23: WHEN a closing record carries open work and its session's transcript changed an hour after the close THEN no thread is produced [REQ: a-scan-collects-unfinished-work-from-six-sources, scenario: a-closed-session-that-was-resumed]
- [ ] AC-24: WHEN a work mandate ended `ended` two hours ago with one task unticked, its session unchanged and its handoff taken up by nobody THEN one `mandate` thread names the label, the reason and the open task [REQ: a-scan-collects-unfinished-work-from-six-sources, scenario: an-agent-that-ended-by-itself-two-hours-ago]
- [ ] AC-25: WHEN such a mandate's handoff header later entered another session THEN no thread is produced for the mandate [REQ: a-scan-collects-unfinished-work-from-six-sources, scenario: the-work-went-on-through-a-handoff]
- [ ] AC-26: WHEN a work mandate ended `agent-done` THEN no `mandate` thread is produced [REQ: a-scan-collects-unfinished-work-from-six-sources, scenario: an-agent-that-reported-done]
- [ ] AC-27: WHEN a ledger file ends in the middle of a record THEN the scan moves it aside, skips the project and no dropped thread reopens [REQ: a-ledger-file-that-cannot-be-read-is-never-overwritten, scenario: a-truncated-ledger-file]
- [ ] AC-28: WHEN one ledger file cannot be parsed THEN `set-threads list` says one ledger file is unreadable and exits non-zero [REQ: a-ledger-file-that-cannot-be-read-is-never-overwritten, scenario: listing-with-an-unreadable-ledger]
