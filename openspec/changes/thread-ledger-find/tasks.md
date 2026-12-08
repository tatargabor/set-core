## 1. Digest

- [x] 1.1 `lib/set_orch/threads/digest.py` from `docs/research/scripts/thread_session_digest.py`: person prompts by `promptSource`, dictation hand-over, last text of each agent turn, edited paths, commits at command position, end state, per-item caps [REQ: a-session-is-reduced-to-a-digest-before-any-model-reads-it]
- [x] 1.2 Tests with fixture transcripts: a dictated prompt, a heredoc containing `git commit`, a subagent record, a pasted long document [REQ: a-session-is-reduced-to-a-digest-before-any-model-reads-it]
- [x] 1.3 Session selection and cursor: two typed prompts, two hours quiet, grown-since-read, `threads.find.skip`, archived projects [REQ: only-settled-person-driven-sessions-are-read]

## 2. Finder

- [x] 2.1 The finder prompt as a framework-owned file, from `docs/research/scripts/thread_finder_prompt.txt`, extended for a batch: fenced digests with session ids, a session id on every candidate, an explicit "none" line per session [REQ: a-candidate-without-an-exact-quote-is-dropped]
- [x] 2.2 Reader choice per project: GLM-5.3 through the `glm_read` runner, Sonnet through the Anthropic-only headless runner for `glm_read.deny` matches; batches per project up to `threads.find.batch_tokens` [REQ: the-reader-is-chosen-by-the-projects-rules]
- [x] 2.3 The admissibility gate: title, fixed state set, session id, whitespace-normalised substring against that session's digest; dropped counts per run and model [REQ: a-candidate-without-an-exact-quote-is-dropped]
- [x] 2.4 Store candidates in the ledger with origin `found`, state `candidate`, model, quote, state word, trace text; identity by session and quote [REQ: the-finder-returns-candidates-and-never-a-verdict]
- [x] 2.5 Unread handling: failure, timeout, unparseable answer, credit error ending the GLM part; cursor moves only past read sessions [REQ: an-unread-session-stays-unread]
- [x] 2.6 Tests for 2.2 to 2.5 with a stubbed runner, including "a denied project never reaches the GLM runner" asserted on the runner's call log [REQ: the-reader-is-chosen-by-the-projects-rules]
- [x] 2.7 Digest handling: piped to the runner; any temporary file under local state, mode 600, removed in a `finally`; a test lists the directory after a failing call [REQ: nothing-read-is-kept-outside-the-ledger]

## 3. Trace check

- [x] 3.1 `lib/set_orch/threads/trace.py`: parse change name, task number, bug id and file path out of trace text against the project's own changes and register [REQ: a-trace-is-read-by-a-script]
- [x] 3.2 Read the observations: archived, tasks ticked, register state line (`threads.bug_register`, default `openspec/bugs/README.md`), commit subject with the name as a whole word after `first_seen`, file exists [REQ: a-trace-is-read-by-a-script]
- [x] 3.3 Closing rule: the five closing observations close `by-trace` with the observation; file and free-word matches are hints [REQ: only-a-specific-trace-closes-a-thread]
- [x] 3.4 Unreadable results and reopening [REQ: a-trace-that-cannot-be-read-leaves-the-thread-open]
- [x] 3.5 Hook the check into `set-threads scan` with the per-project summary [REQ: the-check-runs-on-every-scan]
- [x] 3.6 Tests: each closing observation, each hint, each unreadable reason, a common-word commit that must not close [REQ: only-a-specific-trace-closes-a-thread]
  - Two GLM-5.3 rounds, two Sonnet reviews (17 and 16 findings; two critical in each, every one a path that closed open work), the rest fixed by hand with twelve tests that all fail on the code before the fixes. The spec was narrowed twice on the way (D9b, D9c). 390 tests of the package pass. A real scan into a sandbox copy of the ledger with ten planted candidates gave the readings D9c lists; the real ledger was not written (0 found-records in it afterwards).

## 4. Command and screen

- [x] 4.1 `set-threads find`, `find --dry-run`, sequential calls, `threads.find.max_calls`; `setup --find` installs the nightly timer at `threads.find.hour` [REQ: the-night-run-is-bounded-and-makes-one-call-at-a-time]
- [x] 4.2 `set-threads list --candidates` and the unread counts in `set-threads status` [REQ: candidates-are-shown-apart-until-judged]
  - Before the commit (2026-12-07): three GLM-5.3 rounds from briefs, a Sonnet review after each (12, 13 and 16 findings; one critical, in the first), the remaining warnings fixed by hand, and the owner's requested strong-model read. One real call per reader with a synthetic digest: both start, each returned one admissible candidate, the work directory stayed empty and no session transcript was left behind. A real `find --dry-run` on the developing machine then found two defects no review and no test had: a traceback on the first registered project without a session directory (`read_facts` returned a bare list on one early exit), and every project planned on GLM because the machine's deny list was stored as JSON text and matched nothing (register entry B-350, fixed separately). After both fixes the same dry run plans 574 sessions in 83 calls, 411 sessions on GLM and 163 on Sonnet, no project the deny pattern matches on GLM, in 47 s, with the state directory's listing unchanged. 301 tests of this package pass.
- [x] 4.3 The candidates group on the fleet threads panel with quote, state word, trace result and Drop; web unit test; `pnpm build` in `web/` [REQ: candidates-are-shown-apart-until-judged]
  - Written by GLM-5.3 from a brief, reviewed on Sonnet (0 critical, 1 warning, 6 suggestions, 4 tests unable to fail), every finding fixed by hand. The new tests were run against the pre-fix sources: 5 Python and 3 web tests fail there, all pass after (407 Python, 31 web, `tsc -b` 0; restore checked with `cmp`).
  - What the review changed: a project that is in the summary for its candidates alone is no group of the open area; a ledger the finder created before any scan does not turn the header stale; a candidate with a damaged `first_seen` no longer turns the whole summary into a 500; the quote opens on a click or Enter (a hover title is unreachable by keyboard and touch); an unreadable trace is counted on the collapsed section's header; the CLI and the API spell `not-checked` the same way.
  - Looked at on the running dashboard after a local build and a restart, with ten real candidates from one real finder call: the chip stayed at its open count, the section was collapsed with its count, opened to ten rows with quote, state word, trace result and `drop` as the only button, 32 open groups and none of them empty.
- [x] 4.4 Log lines and the run summary carry counts, project keys, models and reason classes only; a test greps a fixture run's log for a fixture quote [REQ: nothing-read-is-kept-outside-the-ledger]

## 5. Measurement

- [x] 5.1 Build the labelled set: ten sessions from three projects, at least two dictation-heavy; an independent Sonnet pass lists the open work of each from the full digest; review the lists by hand [REQ: a-candidate-without-an-exact-quote-is-dropped]
  - Measured 2026-12-07. Ten settled, person-driven sessions: this repository (4) and two other projects the deny list does not name (3 each); four of them dictation-heavy (15, 4, 4 and 4 dictated prompts), digests of 9 000 to 46 700 characters, 235 699 in all.
  - The independent pass: Sonnet, ONE session per call, its own prompt ("list every piece of open work, mark each sure or doubtful, name who it waits on, copy the words it rests on"), through the finder's own reader. Ten calls, 11 to 38 s each. It listed **137 items, 56 of them `sure`**; the quote of 128 is a verbatim substring of the digest.
  - The hand review found the set incomplete, in the direction that matters for reading the numbers below: ten finder candidates that match no label were checked against their quote and the text that follows it, and none was invented or contradicted there (seven clearly open, three undecidable without re-reading the session). So a "missed" below is measured against a list that itself misses real items; recall against the true open work is lower than these figures, by an amount this measurement cannot give.
- [x] 5.2 Run the finder on the same ten; record found, missed, dropped-by-quote and wrong per model in this file [REQ: a-candidate-without-an-exact-quote-is-dropped]
  - Measured 2026-12-07 through the production path (batching, prompt file, reader, parser, admission gate) with storing switched off. A candidate counts as finding a label when their quotes sit within 250 characters of each other in the digest, or when a hand read of the two says they are the same item (the hand read added 8 matches for Sonnet, 3 for GLM).

    | | Sonnet, ten sessions | Sonnet, this repository's four | GLM-5.3, this repository's four |
    |---|---|---|---|
    | labels (of them `sure`) | 137 (56) | 50 (13) | 50 (13) |
    | found | 100 = 73 % | 36 = 72 % | 34 = 68 % |
    | found among `sure` | 50 = 89 % | 11 of 13 | 10 of 13 |
    | missed | 37 (6 `sure`) | 14 (2 `sure`) | 16 (3 `sure`) |
    | candidates kept | 102 | 40 | 30 |
    | kept and matching no label | 10 | 6 | 5 |
    | wrong (invented, or shown finished) among those | 0 seen, 3 undecided | 0 | 0 |
    | dropped by the quote rule | 1 | 1 | 1 |
    | lines that were no JSON object | 1 | 1 | 0 |
    | calls, wall time | 5 calls, 132 s | 2 calls, 53 s | 2 calls, 258 s and 898 s |

  - **GLM read this repository's four sessions only.** The other six digests belong to projects whose sessions carry client names; the deny list does not name those projects, so the night run as configured WOULD send them to GLM. Whether it may is the owner's decision and was not taken by running a measurement.
  - **The quote rule cost one real item.** Both models' dropped candidate was the same `sure` label (a decided change that was never built). Sonnet also returned it once with a verbatim quote, so it was found; GLM's only mention was the paraphrased one, so GLM lost it. Two drops in 134 returned candidates, one per model: the rule is cheap, and what it cost was a real item both times.
  - **Where recall is weak.** Per session, Sonnet found between 3 of 5 and 12 of 14 — except two: 6 of 14 on a session batched with a 45 000-character digest (three `sure` labels missed, 4 candidates kept), and 5 of 12 on a session where GLM found 9. A long neighbour in the batch is the visible suspect; it was not isolated by a rerun.
  - **GLM's second call took 898 s against a 900 s timeout** (two digests, 36 000 characters together). A night of such calls is ten hours, and two seconds more would have left both sessions unread. Task 5.3 has to record the per-call wall time; the timeout or the batch size is likely to need changing after it.
- [x] 5.6 The default batch is too large for the GLM reader's speed: make a GLM call end inside the timeout before any night is installed [REQ: the-night-run-is-bounded-and-makes-one-call-at-a-time]
  - Measured 2026-12-07, the first real call on the real ledger (`set-threads find --max-calls 1 --project <this repository>`): one call, four sessions in the batch (the default 24 000 estimated tokens), `timeout: 4`, nothing read, 15 m 15 s. In the 5.2 measurement two GLM calls of TWO digests each took 258 s and 898 s; Sonnet took 15 to 44 s for the same kind of batch.
  - Fail direction: quiet. A night of 40 such calls runs ten hours, reads nothing, and after three nights the misses move every session to Sonnet — the reader the routing was meant to spare.
  - Fixed when: the cause of the wall time is measured (reasoning output, input size, or the provider's rate) and the GLM batch size and timeout are set from it, so that a real `find --max-calls 3` on GLM-allowed sessions reads its sessions; the per-call wall time is printed in the run summary so the next drift is visible.
  - Done 2026-12-07 (design D15). Cause measured: the wall time is the model's reasoning (9 342 output tokens for a 1 900-character answer, 125 s); `--effort low` answers the same prompt in 9 s. The prompt's key list did not name `session`, which below the default effort cost every candidate; fixed. `threads.find.glm_effort` defaults to `low`. The new tests were run against the sources before the fix: 7 fail there (2 cannot: the word `default` and the Sonnet guard hold on both), 416 pass after; restore checked with `cmp`.
  - The real run this task names: `set-threads find --max-calls 3 --project <this repository>` on the real ledger — 3 calls, 29 sessions read, none unread, 102 candidates stored, 21 dropped (20 by the quote rule, 1 line that was no object), `glm wall time: 3 call(s) · 524 s in all · longest 304 s of 900 s allowed`.
- [x] 5.3 Run one real night on GLM-allowed projects; record calls, tokens, wall time, unread and dropped counts in this file [REQ: the-night-run-is-bounded-and-makes-one-call-at-a-time]
  - Started 2026-12-07 on the owner's word: he widened the deny list first (projects whose sessions carry client names are read by Sonnet; GLM keeps the framework's own repositories and one tool repository), then asked for the timer. `set-threads setup --find` is installed; the first night is 2026-12-08 02:00. The dry run after the deny list: 552 sessions in 81 calls, of them 66 sessions in 9 calls on GLM and 486 in 72 on Sonnet; at 40 calls a night the backlog takes three nights. The unit's PATH resolves both reader binaries (checked with `command -v` under that PATH).
  - A run by hand the evening before the first night, 2026-12-07, in the new order (5.7), default budget: `calls 40 · read 343 · unread 1 (not-answered: 1) · left by budget 224 · stored 1095 (1093 new · 2 seen again) · dropped 43`; dropped by glm `quote-not-in-digest: 40`, by sonnet `quote-not-in-digest: 2 · quote-too-short: 1`; `glm wall time: 7 call(s) · 414 s in all · longest 112 s`, `sonnet wall time: 33 call(s) · 1146 s in all · longest 62 s`; 26 minutes in all. The GLM reader lost 40 candidates to the quote rule in 7 calls, the Sonnet reader 3 in 33.
  - Still to record here after the night: calls, wall time per reader (the summary's `wall time` lines and `last_run.wall_s`), unread and dropped counts. Token counts are not in the reader's output; the usage history holds them per model and day.
  - **The first unattended night, 2026-12-08** (`journalctl --user -u set-threads-find.service --since "2026-12-08 01:55"`): started 02:00:15, finished 02:43:15, exit clean, 43 minutes. `calls 40 · read 341 · unread 1 (not-answered: 1) · left by budget 259 · stored 940 (729 new · 211 seen again) · dropped 67`. Wall time: `glm 7 call(s) · 604 s in all · longest 197 s of 900 s allowed`, `sonnet 33 call(s) · 1916 s in all · longest 99 s of 900 s allowed`; no call reached the timeout. Dropped by glm, 44 in 7 calls: `ask-not-in-person-line: 8 · ask-too-short: 8 · no-title: 6 · quote-not-in-digest: 15 · quote-too-short: 2 · unknown-session: 5`; by sonnet, 23 in 33 calls: `ask-not-in-person-line: 2 · ask-too-short: 17 · quote-not-in-digest: 1 · quote-too-short: 3`. `digests with a person's line cut: 8 of 341`. The run also made the first link pass on the real ledger (figures in `thread-ledger-asks` 8.2). After it `find --dry-run` plans 260 sessions in 43 calls, so the backlog needs two more nights at the default budget. Tokens are not recorded here: the summary does not print them (see the line above).
- [x] 5.7 Read a project's sessions newest first, so a bounded run gives the freshest results first [REQ: the-night-run-is-bounded-and-makes-one-call-at-a-time]
  - Asked by the owner on 2026-12-07 („érdemes lenne valószínűleg időben visszafele futtatni … minél hamarabb legyen eredménye"). Measured the same evening with `find --dry-run`: 568 sessions in 79 calls against 40 calls a night, so in the old order (oldest first, by the first entry) the newest sessions of a large project were read on the last night of the backlog.
  - Done 2026-12-07: `_select_project` sorts by the digest's last entry, descending; the round across projects is unchanged. `test_a_project_is_read_newest_first` fails on the old sort (`['sess-old', 'sess-mid']`) and passes on the new one; restore checked with `cmp`; 186 tests pass in the three thread test files that drive the finder.
  - The night timer: installed 2026-12-07 08:47, disabled at 09:23 the same morning by the session that switched the automatic desk starts off; enabled again in the evening after the owner asked where the night's result was. It had never run.
- [ ] 5.4 The owner reads the candidates for a week on the panel; record his verdict on whether they are worth pushing before `thread-ledger-judge-act` is applied [REQ: candidates-are-shown-apart-until-judged]
- [x] 5.5 Add `set-threads find` to `.claude/rules/capability-guide.md` and the new settings to the config reference [REQ: the-night-run-is-bounded-and-makes-one-call-at-a-time]
  - The guide row is added. There is no separate config reference file in this repository; the `threads.find.*` keys and their defaults are in `set-threads --help`.

## Acceptance Criteria (from spec scenarios)

- [ ] AC-1: WHEN a session's only request arrived through a dictation stop THEN the digest carries it as a dictated person prompt [REQ: a-session-is-reduced-to-a-digest-before-any-model-reads-it, scenario: a-dictated-prompt]
- [ ] AC-2: WHEN a command writes a file whose text contains `git commit` THEN the digest lists no commit [REQ: a-session-is-reduced-to-a-digest-before-any-model-reads-it, scenario: a-script-body-that-mentions-a-commit]
- [ ] AC-3: WHEN a transcript has `sdk` prompts only THEN no digest is built [REQ: only-settled-person-driven-sessions-are-read, scenario: a-headless-run]
- [ ] AC-4: WHEN a transcript changed 20 minutes ago THEN the finder leaves it for a later run [REQ: only-settled-person-driven-sessions-are-read, scenario: a-session-still-running]
- [ ] AC-5: WHEN a session was read and has not grown THEN no call is made for it [REQ: only-settled-person-driven-sessions-are-read, scenario: a-session-read-before-and-unchanged]
- [ ] AC-6: WHEN a project matches `glm_read.deny` THEN its digests are read by Sonnet and no GLM call names them [REQ: the-reader-is-chosen-by-the-projects-rules, scenario: a-glm-denied-project]
- [ ] AC-7: WHEN a GLM call fails with a credit error THEN no further GLM call is made and denied projects are still read by Sonnet [REQ: the-reader-is-chosen-by-the-projects-rules, scenario: glm-is-out-of-credit]
- [ ] AC-8: WHEN a quote differs from the digest by one word THEN the candidate is not stored and the dropped count rises [REQ: a-candidate-without-an-exact-quote-is-dropped, scenario: a-paraphrased-quote]
- [ ] AC-9: WHEN a candidate names session A and its quote is only in session B's digest THEN it is dropped [REQ: a-candidate-without-an-exact-quote-is-dropped, scenario: a-quote-from-another-session-of-the-same-batch]
- [ ] AC-10: WHEN a candidate's state is `important` THEN it is dropped [REQ: a-candidate-without-an-exact-quote-is-dropped, scenario: an-unknown-state-word]
- [ ] AC-11: WHEN a grown session returns a quote already stored THEN the ledger holds one candidate [REQ: the-finder-returns-candidates-and-never-a-verdict, scenario: the-same-finding-on-two-nights]
- [ ] AC-12: WHEN a run stores 12 candidates THEN the fleet header count is unchanged [REQ: the-finder-returns-candidates-and-never-a-verdict, scenario: candidates-and-the-header]
- [ ] AC-13: WHEN the call for three sessions times out THEN all three are read again next run [REQ: an-unread-session-stays-unread, scenario: a-timeout]
- [ ] AC-14: WHEN the model answers that nothing is open THEN the session is marked read with zero candidates [REQ: an-unread-session-stays-unread, scenario: nothing-open]
- [ ] AC-15: WHEN a run reaches `threads.find.max_calls` THEN it stops, reports what is left, and the next run continues [REQ: the-night-run-is-bounded-and-makes-one-call-at-a-time, scenario: the-budget-is-reached]
- [ ] AC-16: WHEN the owner runs `find --dry-run` THEN planned reads are printed and no model is called [REQ: the-night-run-is-bounded-and-makes-one-call-at-a-time, scenario: dry-run]
- [ ] AC-17: WHEN a run has finished THEN no digest file remains and the log has no quote or title [REQ: nothing-read-is-kept-outside-the-ledger, scenario: after-a-run]
- [ ] AC-18: WHEN the owner runs `set-threads list` THEN no candidate is printed [REQ: candidates-are-shown-apart-until-judged, scenario: default-list]
- [ ] AC-19: WHEN the owner opens the candidates group THEN each row shows its quote [REQ: candidates-are-shown-apart-until-judged, scenario: reading-the-candidates]
- [ ] AC-20: WHEN a trace names task 5.2 and it is ticked THEN the result is `closed` with "task 5.2 ticked" [REQ: a-trace-is-read-by-a-script, scenario: a-named-task-that-is-now-ticked]
- [ ] AC-21: WHEN a trace names a bug id whose state says open THEN the result is `still-open` [REQ: a-trace-is-read-by-a-script, scenario: a-register-entry-still-open]
- [ ] AC-22: WHEN trace text names no change, task, bug id or file THEN the result is `no-trace` [REQ: a-trace-is-read-by-a-script, scenario: no-checkable-trace]
- [ ] AC-23: WHEN a trace names a file that exists THEN the result is `hint` and the candidate stays open [REQ: only-a-specific-trace-closes-a-thread, scenario: a-file-that-exists]
- [ ] AC-24: WHEN a later commit subject has the candidate's bug id THEN the candidate closes `by-trace` naming the commit [REQ: only-a-specific-trace-closes-a-thread, scenario: a-commit-naming-the-bug-id]
- [ ] AC-25: WHEN the trace is "relay fix" and a later commit subject contains "relay" THEN the candidate stays open [REQ: only-a-specific-trace-closes-a-thread, scenario: a-commit-matching-a-common-word]
- [ ] AC-26: WHEN a register has no state line under the entry THEN the result is `unreadable: shape-not-recognised` and the candidate stays open [REQ: a-trace-that-cannot-be-read-leaves-the-thread-open, scenario: a-register-in-another-format]
- [ ] AC-27: WHEN a task that closed a thread is open again THEN the thread reopens [REQ: a-trace-that-cannot-be-read-leaves-the-thread-open, scenario: a-task-unticked-again]
- [ ] AC-28: WHEN a candidate's named change is archived the next morning THEN the next hourly scan closes it `by-trace` [REQ: the-check-runs-on-every-scan, scenario: a-candidate-finished-the-next-day]
