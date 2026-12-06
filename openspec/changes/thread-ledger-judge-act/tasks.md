## 0. Precondition

- [ ] 0.1 Read the owner's verdict recorded in `thread-ledger-find` task 5.4 and the recall numbers of its tasks 5.1 and 5.2; record here whether this change goes ahead as designed [REQ: the-judge-keeps-merges-or-rejects-and-never-closes-work-as-done]

## 1. Judge

- [ ] 1.1 `lib/set_orch/threads/judge.py`: build the per-project record list (id, title, quote, state word, trace result, origin kind, `first_seen`, session count); one project per call [REQ: the-judge-reads-thread-records-and-never-a-transcript]
- [ ] 1.2 The judge prompt as a framework-owned file: the three answer forms, the 20-word ask, the fixed rejection reasons, one JSON line per record [REQ: the-judge-keeps-merges-or-rejects-and-never-closes-work-as-done]
- [ ] 1.3 Run through the Anthropic-only headless runner; runner failure changes nothing and is reported [REQ: the-judge-runs-on-anthropic-sonnet]
- [ ] 1.4 Apply answers: keep → open thread with ask; rejection → closed `rejected` with reason; collected threads only receive an ask; unknown ids and malformed answers change nothing [REQ: the-judge-keeps-merges-or-rejects-and-never-closes-work-as-done]
- [ ] 1.5 Merge: union of sessions and quotes, earliest `first_seen`, folded record kept and marked; cross-project targets ignored [REQ: a-merge-keeps-both-records-and-stays-inside-one-project]
- [ ] 1.6 The engagement link by script for `handed-to-another-agent` threads, only when exactly one engagement matches [REQ: a-merge-keeps-both-records-and-stays-inside-one-project]
- [ ] 1.7 `set-threads list --rejected`, `set-threads restore <id>`, kept / merged / rejected / unjudged counts in `status` [REQ: a-rejected-candidate-stays-listed-and-can-be-restored]
- [ ] 1.8 Content hash per record, sequential calls, `threads.judge.max_calls`, `judge --dry-run`, the nightly timer after the finder [REQ: only-changed-records-are-judged-within-a-nightly-budget]
- [ ] 1.9 Tests with a stubbed runner for 1.3 to 1.8, including the runner's environment carrying no GLM endpoint, token or alias key [REQ: the-judge-runs-on-anthropic-sonnet]

## 2. Actions

- [ ] 2.1 `lib/set_orch/threads/actions.py` Continue: mandate goal and `done_when` from the thread, start prompt per origin kind, start through the fleet's start path, thread → `in-progress` with the mandate id [REQ: continue-starts-an-agent-with-the-thread-as-its-mandate]
- [ ] 2.2 On scan: an `in-progress` thread whose mandate ended returns to `open` with a note, unless the trace check closed it [REQ: a-continued-thread-returns-when-its-agent-ends-without-a-trace]
- [ ] 2.3 Hand over through the fleet's batched ask path; engagement id on the thread; return on failure, answer or `threads.handover_days` [REQ: hand-over-sends-a-batched-request-to-another-project]
- [ ] 2.4 `set-threads continue <id>`, `set-threads handover <id> <project>`; `POST /api/fleet/threads/{id}/continue` and `/handover`; Continue and Hand over on open rows of the panel, not on candidates or rejected records [REQ: the-actions-are-offered-on-the-fleet-panel-and-the-command-line]
- [ ] 2.5 Action log with id, kind and outcome only; a test asserts no run of scan, find, judge or push reaches the start path or the ask path [REQ: nothing-starts-without-a-person]
- [ ] 2.6 Tests for 2.1 to 2.4 with a stubbed start path and a stubbed ask path [REQ: continue-starts-an-agent-with-the-thread-as-its-mandate]

## 3. Now card

- [ ] 3.1 Add the thread source to the now card's framework sources: after the others, oldest first, `threads.card_max` a day, excluded states, stopped while paused [REQ: judged-threads-are-a-framework-source-with-a-daily-cap]
- [ ] 3.2 Thread item actions on the card: Continue, Not needed (drop with the line), Later (card-held), Delegate (hand over to a named project); the card's state holds the thread id only [REQ: judged-threads-are-a-framework-source-with-a-daily-cap]
- [ ] 3.3 Card tests for the cap, the exclusions and each action; `pnpm build` in `web/` [REQ: judged-threads-are-a-framework-source-with-a-daily-cap]

## 4. Discord post

- [ ] 4.1 `lib/set_orch/threads/push.py`: selection (oldest and newest, skip list, excluded states), the total, same-ids-as-last-post skip [REQ: one-post-a-day-lists-a-capped-selection]
- [ ] 4.2 Message text: project, age, ask; a test asserts no quote, pointer, path or session id for a fixture thread [REQ: the-post-carries-the-ask-and-nothing-verbatim]
- [ ] 4.3 Post through the relay's bot; `set-threads setup --channel <id>` and `--remove`; the daily timer at `threads.push.hour` [REQ: one-post-a-day-lists-a-capped-selection]
- [ ] 4.4 The noise meter: last 20 owner actions on pushed threads, pause over half Drop, header and `status` mark, `push --resume` [REQ: the-push-pauses-when-most-of-what-it-shows-is-dropped]
- [ ] 4.5 `set-threads push --preview` and the push lines in `set-threads status` [REQ: preview-status-and-removal]

## 5. Verification and docs

- [ ] 5.1 Run the judge on this machine's real candidates for one project; read every merge and every rejection by hand and record how many were right in this file [REQ: a-merge-keeps-both-records-and-stays-inside-one-project]
- [ ] 5.2 Continue one real thread from the panel and watch the agent start with the right mandate and first prompt [REQ: continue-starts-an-agent-with-the-thread-as-its-mandate]
- [ ] 5.3 Look at a thread item on the now card and at one real Discord post (after `push --preview`, with the owner's go for the first real post) [REQ: one-post-a-day-lists-a-capped-selection]
- [ ] 5.4 Update the `set-threads` rows in `.claude/rules/capability-guide.md` and the config reference [REQ: the-actions-are-offered-on-the-fleet-panel-and-the-command-line]

## Acceptance Criteria (from spec scenarios)

- [ ] AC-1: WHEN two projects each have open candidates THEN the judge is called separately for each [REQ: the-judge-reads-thread-records-and-never-a-transcript, scenario: two-projects-with-candidates]
- [ ] AC-2: WHEN `set-threads judge` runs inside a GLM session THEN the call still goes to Anthropic Sonnet [REQ: the-judge-runs-on-anthropic-sonnet, scenario: started-from-a-session-that-runs-on-glm]
- [ ] AC-3: WHEN the runner returns an error THEN no record changes and the unjudged records are reported [REQ: the-judge-runs-on-anthropic-sonnet, scenario: the-anthropic-runner-fails]
- [ ] AC-4: WHEN the judge answers `keep` with an ask THEN the candidate becomes an open thread showing the ask beside its quote [REQ: the-judge-keeps-merges-or-rejects-and-never-closes-work-as-done, scenario: a-candidate-that-is-a-real-ask]
- [ ] AC-5: WHEN the ask has 35 words THEN the candidate stays a candidate and is judged again [REQ: the-judge-keeps-merges-or-rejects-and-never-closes-work-as-done, scenario: an-ask-that-is-too-long]
- [ ] AC-6: WHEN the judge answers `not-a-thread` for a collected `change` thread THEN it stays open and unchanged [REQ: the-judge-keeps-merges-or-rejects-and-never-closes-work-as-done, scenario: the-judge-says-a-stale-change-is-not-a-thread]
- [ ] AC-7: WHEN three candidates are judged as one `keep` and two duplicates of it THEN one open thread lists three sessions and quotes with the earliest `first_seen` [REQ: a-merge-keeps-both-records-and-stays-inside-one-project, scenario: the-same-ask-in-three-sessions]
- [ ] AC-8: WHEN the judge names another project's thread as the duplicate target THEN the answer is ignored [REQ: a-merge-keeps-both-records-and-stays-inside-one-project, scenario: a-duplicate-named-across-projects]
- [ ] AC-9: WHEN the owner restores a rejected candidate THEN it is a candidate again and is not rejected again unchanged [REQ: a-rejected-candidate-stays-listed-and-can-be-restored, scenario: restoring-a-rejection]
- [ ] AC-10: WHEN a run rejects 18 of 20 candidates THEN `status` shows 18 rejected of 20 [REQ: a-rejected-candidate-stays-listed-and-can-be-restored, scenario: a-judge-that-rejects-almost-everything]
- [ ] AC-11: WHEN nothing of a project changed since the last run THEN no call is made for it [REQ: only-changed-records-are-judged-within-a-nightly-budget, scenario: nothing-changed]
- [ ] AC-12: WHEN the run reaches `threads.judge.max_calls` THEN it stops and reports the records left [REQ: only-changed-records-are-judged-within-a-nightly-budget, scenario: budget-reached]
- [ ] AC-13: WHEN the owner continues a `handoff` thread THEN an agent starts with a mandate carrying the ask and a first prompt that loads the handoff by id [REQ: continue-starts-an-agent-with-the-thread-as-its-mandate, scenario: continuing-a-handoff-nobody-took-up]
- [ ] AC-14: WHEN the owner continues a found thread whose trace names an open task THEN the mandate's `done_when` names that task [REQ: continue-starts-an-agent-with-the-thread-as-its-mandate, scenario: continuing-a-found-thread-with-a-trace]
- [ ] AC-15: WHEN a thread's mandate ends `agent-done` and its named task is unticked THEN the thread is `open` again with a note [REQ: a-continued-thread-returns-when-its-agent-ends-without-a-trace, scenario: the-agent-reports-done-and-the-task-is-still-open]
- [ ] AC-16: WHEN a thread's mandate ends and its change is archived THEN the thread closes `by-trace` [REQ: a-continued-thread-returns-when-its-agent-ends-without-a-trace, scenario: the-agent-finishes-and-the-change-is-archived]
- [ ] AC-17: WHEN a handed-over thread's engagement is answered THEN the thread is `open` again with the note "answered" [REQ: hand-over-sends-a-batched-request-to-another-project, scenario: the-other-project-answers]
- [ ] AC-18: WHEN seven days pass unanswered THEN the thread is `open` again with "no answer in 7 days" [REQ: hand-over-sends-a-batched-request-to-another-project, scenario: nobody-answers]
- [ ] AC-19: WHEN the owner opens the candidates group THEN its rows offer Drop only [REQ: the-actions-are-offered-on-the-fleet-panel-and-the-command-line, scenario: a-candidate-row]
- [ ] AC-20: WHEN the scan, the finder and the judge run overnight THEN no agent was started and no request was sent [REQ: nothing-starts-without-a-person, scenario: a-night-of-runs]
- [ ] AC-21: WHEN the owner continues a thread THEN the log line has the id, `continue`, the mandate id and no text of the thread [REQ: nothing-starts-without-a-person, scenario: the-action-log]
- [ ] AC-22: WHEN forty open threads have an ask THEN the post lists six and says "40 open" [REQ: one-post-a-day-lists-a-capped-selection, scenario: forty-open-threads]
- [ ] AC-23: WHEN today's selection equals yesterday's post THEN nothing is posted [REQ: one-post-a-day-lists-a-capped-selection, scenario: nothing-new-since-yesterday]
- [ ] AC-24: WHEN no channel was set THEN nothing is posted and `status` says the push is not set up [REQ: one-post-a-day-lists-a-capped-selection, scenario: no-channel]
- [ ] AC-25: WHEN a selected thread has a forty-word quote THEN the post line shows project, age and ask only [REQ: the-post-carries-the-ask-and-nothing-verbatim, scenario: a-thread-with-a-long-quote]
- [ ] AC-26: WHEN a skipped project holds the oldest thread THEN the post neither names it nor selects its thread [REQ: the-post-carries-the-ask-and-nothing-verbatim, scenario: a-skipped-project]
- [ ] AC-27: WHEN eleven of the last twenty actions on pushed threads were Drop THEN no post is made and the header marks the count as paused [REQ: the-push-pauses-when-most-of-what-it-shows-is-dropped, scenario: eleven-drops-in-the-last-twenty-actions]
- [ ] AC-28: WHEN the owner runs `push --resume` THEN the next daily post is made and the count starts again [REQ: the-push-pauses-when-most-of-what-it-shows-is-dropped, scenario: resume]
- [ ] AC-29: WHEN the owner runs `push --preview` THEN the text is printed and nothing reaches Discord [REQ: preview-status-and-removal, scenario: preview]
- [ ] AC-30: WHEN five threads carry an ask and `threads.card_max` is 3 THEN three enter the card today, oldest first, after the other framework sources [REQ: judged-threads-are-a-framework-source-with-a-daily-cap, scenario: five-threads-waiting-and-a-cap-of-three]
- [ ] AC-31: WHEN the owner chooses Continue on a thread item THEN an agent starts and the item leaves the card [REQ: judged-threads-are-a-framework-source-with-a-daily-cap, scenario: continue-from-the-card]
- [ ] AC-32: WHEN the owner chooses Not needed with a line THEN the thread is closed as dropped with that reason [REQ: judged-threads-are-a-framework-source-with-a-daily-cap, scenario: not-needed]
- [ ] AC-33: WHEN the ledger holds only candidates THEN no thread item enters the card [REQ: judged-threads-are-a-framework-source-with-a-daily-cap, scenario: a-candidate]
- [ ] AC-34: WHEN the push is paused as noisy THEN no new thread item enters the card [REQ: judged-threads-are-a-framework-source-with-a-daily-cap, scenario: the-push-is-paused]
