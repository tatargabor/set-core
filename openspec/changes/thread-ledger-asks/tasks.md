## 1. Measure first

- [x] 1.1 After the first run over every project, count the stored candidates by where their quote stands (person, dictation, agent, header), per reader, with the script from the design's context; record the figures here as the baseline [REQ: who-said-a-quote-is-read-from-the-digest-by-script]
  - Measured 2026-12-07 after the first run over every project (40 calls, 343 sessions read, 224 left by the budget), with the backfill of 2.3 and the old prompt: 1 179 candidates in 28 projects — **agent 1 108, person 49, dictation 16, header 6, unknown 0**. So 65 of 1 179 (5.5 %) quote the person; their state words: never-started 32, started-not-finished 21, waiting-on-person 6, deferred-on-purpose 4, handed-to-another-agent 2. Nine projects have no person-said candidate at all. Not split per reader: the record keeps the model of the last run that saw it, so the split is taken in 3.5, where both readers read the same sessions.
  - This is the baseline group 3 has to move: the same sessions, read with the new prompt, should return more person-said lines, and the labelled sample (group 8) says how many there are to find.
- [x] 1.2 Over the sessions `find --dry-run` plans, count the digests that reach `threads.find.digest_chars`, and in them the person's lines left out or cut by the per-line caps; record the figures and say whether the default size changes [REQ: a-shortened-digest-keeps-the-persons-words]
  - Measured 2026-12-07 before group 4, by script, no model call, counts only: 600 sessions planned; **11 digests reach the 48 000-character size; in those 11, 592 of the person's lines were left out** (of 4 569 person lines in all, 13 %); 18 typed prompts are longer than 2 500 characters and 12 dictations longer than 6 000, cut without a mark.
  - The default size does not change: 11 of 600 digests reach it. The order of leaving out was the defect, not the size — the few sessions it touches are the longest ones, and in them the reader never saw most of what the person asked.
  - The same script after group 4: 11 digests still reach the size; the person's lines missing from them fell from 592 to 5, in 2 sessions.

## 2. Who said it

- [x] 2.1 Read the label and time of the digest line a quote starts in [REQ: who-said-a-quote-is-read-from-the-digest-by-script]
  - Done 2026-12-07 as `finder.said_by(quote, digest_text)`, from the digest text itself and not from offsets returned by the builder: the stored records to backfill have only a rebuilt text, and one function then serves both. The builder is unchanged.
- [x] 2.2 `finder.py`: at store time locate the quote with the quote rule's own match, write `said_by` and `said_at`; never read them from the answer [REQ: who-said-a-quote-is-read-from-the-digest-by-script]
- [x] 2.3 Backfill: a stored candidate without `said_by` gets it when its session's digest is built in a run; `unknown` while the transcript is gone [REQ: who-said-a-quote-is-read-from-the-digest-by-script]
  - Done 2026-12-07 as a script pass at the start of every non-dry run, per project, under the scan lock; it makes no model call and does not need the session to be read again.
- [x] 2.4 Tests: typed, dictated, agent, header, a quote that starts in one line and ends in the next, an answer that names the wrong speaker, a missing transcript [REQ: who-said-a-quote-is-read-from-the-digest-by-script]
  - 7 tests in `tests/unit/test_threads_finder.py`. Three mutations were tried (the answer's own `said_by` key trusted, the backfill removed, the `--asks` filter removed): the three tests that guard them fail, the restore was checked with `cmp`; 423 tests pass in the seven thread test files.
  - After a `sonnet` review of the diff (0 critical, 2 warnings, 4 suggestions), fixed before the commit: `unknown` was final and the backfill used the size-capped digest, so a person's line in the left-out middle of a long session would have stayed out of `--asks` for good (fail direction: quiet) — the backfill now builds the digest without the cap and tries `unknown` again; one transcript the builder cannot reduce no longer ends the run; a line break in a file path or a commit subject no longer starts a digest line of its own; the speaker is located with the quote the gate admitted. Both new tests fail without their fix; 424 pass. Not changed: the backfill tries the lock once (cost only, the next run retries).

## 3. The person's instructions, one by one

- [x] 3.1 `finder_prompt_asks.txt` (a second prompt file; the old one stays for `threads.find.asks off`): start from the person's lines, one line per separate instruction, the finished line with its two quotes; keep the candidate keys as they are [REQ: every-separate-instruction-of-the-person-gets-an-answer]
- [x] 3.2 `parse_answer` and the gate: accept a finished line only with the instruction quote in a person's line and the proof quote in the digest; an unproven finish becomes a `started-not-finished` candidate; a finish for words the person did not say is dropped and counted [REQ: a-finished-claim-needs-a-quote-that-shows-it]
- [x] 3.3 The run summary and the run record: instructions listed, finished, open, unproven finishes, dropped, in all and per reader; counts only [REQ: the-run-summary-counts-instructions]
- [x] 3.4 Tests with a stubbed reader: a dictation with three instructions and one commit, an instruction never mentioned again, a paraphrased proof, a finish quoting agent text, the summary counts [REQ: every-separate-instruction-of-the-person-gets-an-answer]
- [x] 3.5 Read the same real sessions with the old and the new prompt on both readers (GLM at low effort, Sonnet); record candidates stored, dropped, lines that were no object and wall time for each; set the default of `threads.find.asks` from it [REQ: every-separate-instruction-of-the-person-gets-an-answer]
  - Measured 2026-12-07 on this repository's 27 newest settled sessions, two calls per arm, into a scratch state directory (removed after; the real ledger untouched):

    | reader · prompt | stored | of them person-said | agent-said | dropped | unread | wall time |
    |---|---|---|---|---|---|---|
    | Sonnet · old | 95 | 1 | 91 | 0 | 0 | 94 s |
    | Sonnet · new | 94 | 16 | 78 | 0 | 0 | 177 s |
    | GLM · old | 65 | 2 | 62 | 18 | 0 | 226 s |
    | GLM · new | 18 | 7 | 11 | 25 (15 `no-title`) | 1 | 185 s |

    Instructions, new prompt: Sonnet listed 87, finished 71, open 16, unproven 0, dropped 0; GLM listed 46, finished 39, open 7, unproven 2, dropped 2. The GLM · new row is the run with the final gate and prompt; an earlier run of the same arm stored 43 (10 person-said, 33 agent-said) with one session unanswered, so the GLM reader is also unstable from run to run.
  - Decided from it, by the rule the design wrote down before the figure (D2's risk): the instruction pass is **on** by default and read by **Sonnet**, also in a project whose rules allow GLM (`threads.find.asks_reader project` gives it back to the project's rules). On Sonnet the person-said candidates rose from 1 to 16 and nothing was dropped; on GLM the stored candidates fell from 65 to 18.
  - A session read by the older prompt is read once more with the new one, inside the call budget, newest first. The dry run after the change: 600 sessions in 83 calls, all on Sonnet, so the backlog takes three nights at 40 calls.
  - After a `sonnet` review (0 critical, 1 warning, 4 suggestions): the proof gate accepted any quote that stood somewhere in the digest — the line that says no commit was made, another piece of the person's own line, agent text from before the instruction — which would have counted open work as finished, quietly. A proof is now only a commit subject or agent text after the instruction. Counts are added to the run's totals only after the batch is stored. Seven tests were added for it; 439 pass. Four mutations of the gate and of the `off` switch were tried and the tests that guard them failed; restore checked with `cmp`.

## 4. A shortened digest

- [x] 4.1 `digest.py`: leave out agent closing texts first, from the middle outward; cut a person's line only when the person's lines alone exceed the budget; the `[cut: N characters]` marker at every cut, the per-line caps included [REQ: a-shortened-digest-keeps-the-persons-words]
- [x] 4.2 The gate refuses a quote that includes a marker; the read record and the summary count sessions with a cut person line [REQ: a-shortened-digest-keeps-the-persons-words]
- [x] 4.3 Tests: a short prompt in the middle of a long session, a dictation longer than the digest, a quote across a marker [REQ: a-shortened-digest-keeps-the-persons-words]
  - Done 2026-12-07, written by a `sonnet` subagent from this change's spec and reviewed by a second `sonnet` read before the commit (0 critical, 2 warnings, 6 suggestions), fixed: the last-resort path fell back to the old cut and dropped the person's lines while agent lines stayed (now no agent line is kept there, and a person's line is never cut below 200 characters of its own text — below that whole lines are left out from the middle outward); an instruction quoted across a cut marker was dropped (now the part before the marker is kept as an open candidate); the cut count is taken from what the builder did, not from the text; a quote stored before this change that ran across a cap point is still located. 512 tests pass in the eight thread test files; six mutations tried by the subagent, restores checked with `cmp`.
  - On the real sessions the counter this adds reads: 27 of 600 digests have a person's line cut or left out, 34 lines in all — almost all of them the per-line caps (a pasted document, a very long dictation), which now carry a visible `[cut: N characters]`.

## 5. What a thread is about

- [x] 5.1 `links.py`: `about_project` by whole-word match of registry names and of `threads.links.aliases`, without diacritics and case, the alias suffix rule from design D4; several names kept in order [REQ: the-project-a-thread-is-about-is-named-by-script]
- [x] 5.2 `set-threads status` reports an alias that names no registered project; such an alias matches nothing [REQ: the-project-a-thread-is-about-is-named-by-script]
- [x] 5.3 `links.py`: search the title and quote in the target project's own index through the knowledge search, index as it stands, a time limit per search and one bound per run; specification and change sections first; three links as project, kind, path, heading [REQ: a-thread-is-linked-to-places-in-the-projects-own-knowledge-index]
- [x] 5.4 The links state: `searched`, or `not-searched` with a reason word (`no-index`, `no-checkout`, `failed`, `timeout`, `budget`); searched again on a later run; counted per reason in the summary; never a reason to leave a session unread [REQ: a-project-that-could-not-be-searched-is-reported-never-shown-as-no-links]
- [x] 5.5 Tests with a fixture project and index: another project by alias, no project named, a common word that is part of a name, a capability match, no match, no index, a slow search [REQ: the-project-a-thread-is-about-is-named-by-script]
  - Done 2026-12-07, written by a `sonnet` subagent from this change's spec, then reviewed by a second `sonnet` read before the commit (0 critical, 5 warnings, 5 suggestions), all fixed: a quote not found again was searched in the session's own project and marked `searched` for good (now skipped and counted); a secondary registry name was stored as written (now the primary); a short alias matched ordinary words (under four characters it matches nothing, `status` says so); a setting of `inf` ended the find run before any session was read; the search tool's output and environment are handled defensively. 49 tests in `tests/unit/test_threads_links.py`, over a real index of a fixture project; 488 pass in the eight thread test files. Mutations tried by the subagent on six guarded lines, each test failed, restores checked with `cmp`.
  - How it runs: `_store` records the project by script; the link searches run in one pass at the end of a find run, outside the ledger lock, as a `set-kb search` child in the target project with a time limit, the index as it stands; `threads.links` (`on`), `threads.links.timeout_s` (10), `threads.links.max_searches` (200), `threads.links.aliases`.
  - Measured on a scratch copy of the real ledger, no model call, 30 s: of the 65 person-said candidates 64 were searched and 64 got at least one link (192 links: 116 `change`, 5 `capability`, 71 `document`), one project has no index, 12 are about a project other than the one the session ran in, and no agent-said record got a link field. **64 of 64 is not a quality figure**: a lexical search returns something for almost any query. Whether the link is the right place is what group 7's `eval --links` measures.

## 6. Views

- [ ] 6.1 `set-threads list --asks`: person-said candidates and threads, newest `said_at` first, by project, with `likely about`; `list` and `list --candidates` unchanged [REQ: the-persons-open-instructions-can-be-listed-apart]
  - In since 2026-12-07: the `--asks` filter and order over candidates, with the `said:` line, and `said_by` / `said_at` in the `--json` rows. `likely about` is in since group 5. Still open: judged threads in the same list (there are none before `thread-ledger-judge-act`).
- [x] 6.2 `set-threads list --about <project>[:<capability>]` over every project's ledger, grouped by first link, naming the project each was said in [REQ: what-was-asked-about-a-project-can-be-listed]
- [x] 6.3 `fleet_threads.py` and `view.py`: `said_by`, `said_at`, `about_project`, links and links state in the candidates data [REQ: the-persons-open-instructions-can-be-listed-apart]
- [x] 6.4 `web/`: the candidates block marks the person's instructions and shows what each is likely about; unit tests updated, `pnpm build`, and a look at the rendered panel [REQ: the-persons-open-instructions-can-be-listed-apart]
- [x] 6.5 Tests for 6.1 to 6.3, including that the default list prints no candidate [REQ: the-persons-open-instructions-can-be-listed-apart]
  - Done 2026-12-07 (6.3 to 6.5), written by a `sonnet` subagent from this change's spec and reviewed by a second `sonnet` read before the commit (0 critical, 2 warnings, 1 suggestion), both warnings fixed. The first failed in the quiet direction on the screen: the finder searches links only for what the person said, so every other candidate has no links state, and the panel printed `not searched: never-searched` under each of them, a skip that is none; the line now shows only under a person-said row. The second: links left by an earlier run beside a later `not-searched` state were served, which reads as found and not searched at once; the view and the panel now drop them.
  - How it runs: `view.py` `_candidate_asks` adds `said_by`, `said_at`, `about_project`, `links` (at most three), `links_state` and `links_reason` to each candidate row; `api/fleet_threads.py` serves the view unchanged. A record without a links state reads `not-searched` with the reason `never-searched`, never as searched with no links. The panel marks a person-said row `you` or `you · dictated`, lists those rows first inside each project in the order the server sent, and prints `likely about` with the other project and the first link.
  - Tests: 4 in `tests/unit/test_threads_api.py`, 1 in `tests/unit/test_threads_cli.py` (the default list with person-said candidates stored), 9 in `web/tests/unit/fleetThreads.test.tsx`. 556 pass in the nine thread test files, 40 in the panel's file, `tsc -b` clean. Seen to fail with the guarded line broken: by the subagent on eight lines, and by the committing session on the two review fixes (1 Python and 3 web failures), restores checked with `cmp`.
  - Looked at on the running dashboard after a rebuild and a restart, counts only: 1 169 candidate rows, 65 carry the mark (16 of them dictated), 65 carry a `not searched` line and no other row does, no `likely about` line yet. Every person-said record reads `never-searched` because the real ledger has had no link pass; the first one is the next night run.

## 7. The sample and `eval`

- [x] 7.1 The sample file's shape and its reader in the machine's state directory; a missing or malformed file is reported, never read as empty [REQ: recall-is-measured-on-a-labelled-sample-kept-on-the-machine]
- [x] 7.2 `set-threads eval`: labelled, found, missed, returned but not labelled, per session and in all, apart for typed and dictated; from the ledger and the kept finished-line hashes; `--read` reads the sample's sessions again [REQ: recall-is-measured-on-a-labelled-sample-kept-on-the-machine]
- [x] 7.3 `set-threads eval --links`: first-link and among-three counts, apart for dictated and typed, with the not-searched count [REQ: link-quality-is-measured-before-a-technology-is-added]
- [x] 7.4 Tests with a fixture sample: one missed instruction, no sample, dictated and typed apart, a not-searched instruction [REQ: recall-is-measured-on-a-labelled-sample-kept-on-the-machine]
  - Done 2026-12-07, written by a `sonnet` subagent from this change's spec and reviewed by a second `sonnet` read before the commit (0 critical, 7 warnings), all fixed. Most of them made the figure better than the truth: one returned quote satisfied several labels (now one to one, longest overlap first); the match was a raw substring test (now word sequences, punctuation folded, a label under three words is refused); the link share left the instructions the finder never returned out of its denominator (now a class of its own, `not-found`, inside it); `--read` printed an older read as a new one (now named as earlier, and a run that re-read nothing fails); a file of kept quotes that could not be read was replaced by an empty one (now moved aside). 33 tests in `tests/unit/test_threads_eval.py`; 545 pass in the nine thread test files; six of the fixes were broken one at a time by the subagent and the tests failed, restores checked with `cmp`.
  - The sample is read from `eval/sample.json` under the ledger's state directory (a subdirectory, so the ledger listing never sees it). On the real state, with no sample yet, `set-threads eval` says the sample is missing and names where it is read from.
  - A deviation from design D6, now written there: for the sample's sessions the finder keeps the quote of a finished instruction, not its hash — a hash cannot be matched to a label by its words. Each session's entry carries a marker of when it was kept, so a session read before it joined the sample is `not-kept` and in neither count.
- [x] 7.5 `set-threads --help`, the capability guide row and the `threads.find.asks` / `threads.links.*` keys [REQ: the-persons-open-instructions-can-be-listed-apart]

## 8. The real figures

- [ ] 8.1 With the owner, label a sample: at least five sessions, two of them mostly dictated, every instruction listed with typed/dictated, finished or not, and its place where he can name it [REQ: recall-is-measured-on-a-labelled-sample-kept-on-the-machine]
- [ ] 8.2 Run `eval` and `eval --links` after a night with the new prompt; record the figures here, counts only [REQ: recall-is-measured-on-a-labelled-sample-kept-on-the-machine]
- [ ] 8.3 Apply the decision rule of design D7 to the dictated group's among-three figure and record the outcome: a semantic-lane change is proposed, or none is needed [REQ: link-quality-is-measured-before-a-technology-is-added]

## Acceptance Criteria (from spec scenarios)

- [x] AC-1: WHEN a candidate's quote stands inside a typed prompt THEN it is stored with `said_by` `person` and that prompt's time [REQ: who-said-a-quote-is-read-from-the-digest-by-script, scenario: a-quote-from-a-typed-prompt]
  - Test: `tests/unit/test_threads_finder.py::test_a_stored_candidate_says_who_said_its_quote`
- [x] AC-2: WHEN a candidate's quote stands inside a dictation THEN it is stored with `said_by` `person-dictated` [REQ: who-said-a-quote-is-read-from-the-digest-by-script, scenario: a-quote-from-a-dictation]
  - Test: `tests/unit/test_threads_links.py::test_a_dictated_instruction_is_linked_too`; `tests/unit/test_threads_finder.py::test_said_by_reads_the_label_of_the_line_the_quote_starts_in`
- [x] AC-3: WHEN a candidate's quote stands inside an agent's closing text THEN it is stored with `said_by` `agent` and no `said_at` [REQ: who-said-a-quote-is-read-from-the-digest-by-script, scenario: a-quote-from-the-agents-closing-text]
  - Test: `tests/unit/test_threads_finder.py::test_a_stored_candidate_says_who_said_its_quote`
- [x] AC-4: WHEN the answer says the person asked and the quote stands in agent text THEN `said_by` is `agent` [REQ: who-said-a-quote-is-read-from-the-digest-by-script, scenario: the-model-names-the-wrong-speaker]
  - Test: `tests/unit/test_threads_finder.py::test_a_stored_candidate_says_who_said_its_quote`
- [x] AC-5: WHEN a candidate has no `said_by` and its transcript is gone THEN it reads `unknown` [REQ: who-said-a-quote-is-read-from-the-digest-by-script, scenario: a-candidate-from-before-and-its-transcript-is-gone]
  - Test: `tests/unit/test_threads_finder.py::test_a_record_from_before_gets_said_by_on_the_next_run`
- [x] AC-6: WHEN a dictation asks for three things and one has a commit THEN two candidates quote the dictation, one finished line is accepted, two threads are stored [REQ: every-separate-instruction-of-the-person-gets-an-answer, scenario: a-dictation-with-three-instructions-one-of-them-done]
  - Test: `tests/unit/test_threads_finder.py::test_three_instructions_in_a_dictation_one_of_them_finished`; `tests/unit/test_threads_finder.py::test_three_instructions_one_of_them_finished`
- [x] AC-7: WHEN an instruction is never referred to again THEN it is a `never-started` candidate quoting the person's line [REQ: every-separate-instruction-of-the-person-gets-an-answer, scenario: an-instruction-the-agent-never-mentioned-again]
  - Test: `tests/unit/test_threads_finder.py::test_an_instruction_never_referred_to_again_is_stored_never_started`
- [x] AC-8: WHEN a finished line's proof differs from the digest by one word THEN the instruction is stored as `started-not-finished` and the unproven count rises [REQ: a-finished-claim-needs-a-quote-that-shows-it, scenario: a-finish-with-a-paraphrased-proof]
  - Test: `tests/unit/test_threads_finder.py::test_a_finish_with_a_paraphrased_proof_is_stored_as_open`
- [x] AC-9: WHEN a finished line's instruction quote stands only in agent text THEN it is dropped and counted [REQ: a-finished-claim-needs-a-quote-that-shows-it, scenario: a-finish-for-words-the-person-did-not-say]
  - Test: `tests/unit/test_threads_finder.py::test_a_finish_for_words_the_person_did_not_say_is_dropped`
- [x] AC-10: WHEN two sessions hold five instructions, three finished with proof THEN the summary reads five listed, three finished, two open [REQ: the-run-summary-counts-instructions, scenario: a-run-over-two-sessions]
  - Test: `tests/unit/test_threads_finder.py::test_the_summary_counts_instructions_across_two_sessions`
- [x] AC-11: WHEN a short prompt stands in the middle of an over-long session THEN it is in the digest whole [REQ: a-shortened-digest-keeps-the-persons-words, scenario: a-long-session-with-a-short-instruction-in-the-middle]
  - Test: `tests/unit/test_threads_digest.py::test_a_short_prompt_in_the_middle_of_a_long_session_is_kept_whole`
- [x] AC-12: WHEN one dictation is longer than the digest THEN the digest has its beginning and a marker, and the summary counts one session with a cut line [REQ: a-shortened-digest-keeps-the-persons-words, scenario: a-dictation-longer-than-the-digest]
  - Test: `tests/unit/test_threads_digest.py::test_a_dictation_longer_than_the_whole_digest_carries_its_beginning_and_a_marker`; `tests/unit/test_threads_finder.py::test_the_cursor_and_the_summary_count_a_session_with_a_cut_person_line`
- [x] AC-13: WHEN four candidates quote the agent and two the person THEN `list --asks` prints the two, newer first [REQ: the-persons-open-instructions-can-be-listed-apart, scenario: asks-only]
  - Test: `tests/unit/test_threads_finder.py::test_list_asks_prints_two_of_six_newest_said_first`
- [x] AC-14: WHEN the owner runs `set-threads list` THEN no candidate is printed [REQ: the-persons-open-instructions-can-be-listed-apart, scenario: the-default-list-is-unchanged]
  - Test: `tests/unit/test_threads_finder.py::test_list_asks_prints_only_what_the_person_said`; `tests/unit/test_threads_finder.py::test_storing_candidates_leaves_the_header_count_and_default_list_unchanged`
- [x] AC-15: WHEN a labelled session has four instructions and three are covered THEN `eval` prints four labelled, three found, one missed by its label id [REQ: recall-is-measured-on-a-labelled-sample-kept-on-the-machine, scenario: one-missed-instruction]
  - Test: `tests/unit/test_threads_eval.py::test_one_missed_instruction_is_named_by_its_label_id`
- [x] AC-16: WHEN the sample file does not exist THEN `eval` says so, names where it is read from, and prints no figure [REQ: recall-is-measured-on-a-labelled-sample-kept-on-the-machine, scenario: no-sample]
  - Test: `tests/unit/test_threads_eval.py::test_no_sample_is_reported_with_its_place_and_no_figure`
- [x] AC-17: WHEN a dictation in project A names another project by its alias THEN the candidate is under A with `about_project` naming the other [REQ: the-project-a-thread-is-about-is-named-by-script, scenario: an-instruction-about-another-project]
  - Test: `tests/unit/test_threads_links.py::test_an_instruction_about_another_project`; `tests/unit/test_threads_links.py::test_a_dictated_instruction_is_linked_too`
- [x] AC-18: WHEN an instruction names no project THEN `about_project` is the session's own [REQ: the-project-a-thread-is-about-is-named-by-script, scenario: no-project-named]
  - Test: `tests/unit/test_threads_links.py::test_no_project_named`
- [x] AC-19: WHEN an instruction has a word that is only part of a project's name THEN that project is not recorded [REQ: the-project-a-thread-is-about-is-named-by-script, scenario: a-common-word-that-is-part-of-a-project-name]
  - Test: `tests/unit/test_threads_links.py::test_a_common_word_that_is_part_of_a_project_name`
- [x] AC-20: WHEN the words match a requirement of one capability THEN the first link is a `capability` with that path and heading [REQ: a-thread-is-linked-to-places-in-the-projects-own-knowledge-index, scenario: an-instruction-that-matches-a-capability]
  - Test: `tests/unit/test_threads_links.py::test_an_instruction_that_matches_a_capability`
- [x] AC-21: WHEN the search returns nothing THEN the link list is empty and the links state is `searched` [REQ: a-thread-is-linked-to-places-in-the-projects-own-knowledge-index, scenario: nothing-matches]
  - Test: `tests/unit/test_threads_links.py::test_nothing_matches`
- [x] AC-22: WHEN the project has never been indexed THEN the links state is `not-searched` with `no-index`, counted in the summary [REQ: a-project-that-could-not-be-searched-is-reported-never-shown-as-no-links, scenario: no-index]
  - Test: `tests/unit/test_threads_links.py::test_no_index`
- [x] AC-23: WHEN a link search passes its time limit THEN the candidate is stored without links with `timeout` and its session is marked read [REQ: a-project-that-could-not-be-searched-is-reported-never-shown-as-no-links, scenario: the-search-is-slow]
  - Test: `tests/unit/test_threads_links.py::test_the_search_is_slow`
- [x] AC-24: WHEN two instructions about B were said in A and C THEN `list --about B` prints both with where each was said [REQ: what-was-asked-about-a-project-can-be-listed, scenario: asked-elsewhere]
  - Test: `tests/unit/test_threads_links.py::test_asked_elsewhere`
- [x] AC-25: WHEN nothing is about the named project THEN the command says so and exits zero [REQ: what-was-asked-about-a-project-can-be-listed, scenario: a-project-nobody-asked-about]
  - Test: `tests/unit/test_threads_links.py::test_a_project_nobody_asked_about`
- [x] AC-26: WHEN the sample has ten dictated and ten typed instructions with a place THEN `eval --links` prints both counts for each group [REQ: link-quality-is-measured-before-a-technology-is-added, scenario: dictated-and-typed-apart]
  - Test: `tests/unit/test_threads_eval.py::test_links_text_prints_the_counts_of_each_group_apart`
- [x] AC-27: WHEN a labelled instruction's candidate is `not-searched` THEN it is counted as not searched and in neither hit count [REQ: link-quality-is-measured-before-a-technology-is-added, scenario: a-labelled-instruction-that-was-not-searched]
  - Test: `tests/unit/test_threads_eval.py::test_links_classes_are_exclusive_and_keep_the_denominator`
- [x] AC-28: WHEN a session was read before the instruction pass was on and has not grown THEN it is read once more with it, and not a third time [REQ: every-separate-instruction-of-the-person-gets-an-answer, scenario: a-session-read-by-the-older-prompt]
- [x] AC-29: WHEN the instruction pass is on and `threads.find.asks_reader` is not set THEN a project whose rules allow GLM is read by the Sonnet reader [REQ: every-separate-instruction-of-the-person-gets-an-answer, scenario: a-project-whose-rules-allow-glm]
- [x] AC-30: WHEN a finished line's proof stands in agent text from before the instruction THEN the instruction is stored as `started-not-finished` [REQ: a-finished-claim-needs-a-quote-that-shows-it, scenario: a-proof-from-before-the-instruction]
- [x] AC-31: WHEN a finished line's proof is the header line that says no commit was made THEN the instruction is stored as `started-not-finished` [REQ: a-finished-claim-needs-a-quote-that-shows-it, scenario: a-proof-that-says-nothing-was-committed]
- [x] AC-32: WHEN an instruction names a project or alias followed by a hyphen and a suffix of up to four letters THEN that project is recorded [REQ: the-project-a-thread-is-about-is-named-by-script, scenario: a-project-named-with-a-case-suffix]
- [x] AC-33: WHEN an alias has three characters THEN it matches nothing and `status` names it as too short [REQ: the-project-a-thread-is-about-is-named-by-script, scenario: a-short-alias]
- [x] AC-34: WHEN a stored candidate's quote is not in the digest built for the link search THEN no link field is written, it is counted, and the next run tries again [REQ: a-project-that-could-not-be-searched-is-reported-never-shown-as-no-links, scenario: the-quote-cannot-be-found-again]
