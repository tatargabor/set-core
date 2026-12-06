## 1. The done step (core: `lib/set_orch/fleet/`)

- [ ] 1.1 `close_record.open_work(mandate)`: the public name of the existing measurement; `build` uses it [REQ: the-done-step-refuses-while-measurable-work-is-open]
- [ ] 1.2 Measure, on a live session, what a still-running command of the session looks like from a command-line step (the process that holds the runtime session record, its shell children, which of them is the step's own ancestor); write the commands and the output shape HERE before coding it [REQ: the-done-step-refuses-while-measurable-work-is-open]
- [ ] 1.3 `mandate_cli._done`: measure first; refuse with exit 3 and the named items; say what was not measured; nothing posted, ended or stopped on a refusal [REQ: the-done-step-refuses-while-measurable-work-is-open]
- [ ] 1.4 `done --partial "<line>"`: post marked partial and waking, keep `{at, line}` on the mandate (`MandateStore`), no end, no stop [REQ: a-partial-result-is-reported-without-ending-the-mandate]
- [ ] 1.5 `mandate_delivery`: the instruction text names the whole order, background work and `--partial` [REQ: the-agent-is-told-how-to-end]
- [ ] 1.6 `close_record.flagged()`: `open-work` when the measured open work has unticked tasks [REQ: a-close-with-unticked-tasks-is-flagged]

## 2. The panel (web)

- [ ] 2.1 `FleetCloses`: the words for the `open-work` flag [REQ: a-close-with-unticked-tasks-is-flagged]

## 3. Proof

- [ ] 3.1 Tests in `tests/unit/test_fleet_work_agent_done.py` and `tests/unit/test_fleet_close_record.py`: every scenario; the refusal asserted by what was NOT called (post, end, stop) [REQ: the-done-step-refuses-while-measurable-work-is-open]
- [ ] 3.2 Web test for the flag's words [REQ: a-close-with-unticked-tasks-is-flagged]
- [ ] 3.3 A `sonnet` review of the diff, findings fixed; a mutation run: no refusal, refusal after the post, `--partial` ending the mandate, the flag dropped — each fails a test [REQ: the-done-step-refuses-while-measurable-work-is-open]
- [ ] 3.4 Live: a work agent with an unticked task calls the done step and is refused; `--partial` reaches the requester and the session stays; recorded here with the commands [REQ: a-partial-result-is-reported-without-ending-the-mandate]
- [ ] 3.5 B-348 closed with the commit; the capability guide if a row names the done step [REQ: the-done-step-refuses-while-measurable-work-is-open]

## Acceptance Criteria (from spec scenarios)

- [ ] AC-1: WHEN a record has the reason `agent-done` and its open work shows two unticked tasks THEN it is flagged `open-work` and counted in the header's flagged number [REQ: a-close-with-unticked-tasks-is-flagged, scenario: an-agent-done-close-with-tasks-left]
- [ ] AC-2: WHEN a record's open work is unmeasured THEN it carries no `open-work` flag [REQ: a-close-with-unticked-tasks-is-flagged, scenario: open-work-that-was-not-measured]
- [ ] AC-3: WHEN a record has the reason `agent-done`, a report, and open work with no unticked task THEN it is not flagged [REQ: a-close-with-unticked-tasks-is-flagged, scenario: a-clean-done-with-every-task-ticked]
- [ ] AC-4: WHEN a work agent whose mandate declares a change with one unticked task runs the done step THEN the step exits 3, names the change and the task, the requester receives nothing, the mandate stays open and the label is not stopped [REQ: the-done-step-refuses-while-measurable-work-is-open, scenario: tasks-are-still-unticked]
- [ ] AC-5: WHEN the declared change has no unticked task and no other command of the session is running THEN the step posts, ends the mandate `agent-done` and stops the label, as before [REQ: the-done-step-refuses-while-measurable-work-is-open, scenario: every-task-is-ticked]
- [ ] AC-6: WHEN another command the session started is still running when the done step is called THEN the step exits 3 and says how many commands are running, and nothing is posted, ended or stopped [REQ: the-done-step-refuses-while-measurable-work-is-open, scenario: a-background-command-is-still-running]
- [ ] AC-7: WHEN the mandate declares no change THEN the step says that open work was not measured because no change is declared, and goes on to post, end and stop [REQ: the-done-step-refuses-while-measurable-work-is-open, scenario: no-change-declared]
- [ ] AC-8: WHEN the step cannot find the process of the calling session THEN it says that background work was not measured, and the task measurement decides alone [REQ: the-done-step-refuses-while-measurable-work-is-open, scenario: the-session-s-process-is-not-found]
- [ ] AC-9: WHEN a work agent runs `set-fleet-mandate done --partial "the first screen is released; three are left"` THEN the requester seat receives the line marked partial, the mandate stays open with the line kept on it, and the agent's session goes on [REQ: a-partial-result-is-reported-without-ending-the-mandate, scenario: a-milestone-is-reached]
- [ ] AC-10: WHEN the partial line does not reach the requester THEN the step exits 1, prints why, and keeps nothing on the mandate [REQ: a-partial-result-is-reported-without-ending-the-mandate, scenario: the-post-fails]
- [ ] AC-11: WHEN the agent runs the partial form with an empty line THEN the step refuses and posts nothing [REQ: a-partial-result-is-reported-without-ending-the-mandate, scenario: an-empty-line]
- [ ] AC-12: WHEN an agent-requested `work` agent starts or resumes THEN its delivered mandate contains the done-step instruction with the partial form named, and a person-started agent's does not [REQ: the-agent-is-told-how-to-end, scenario: a-started-work-agent-reads-its-mandate]
