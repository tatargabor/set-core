## 1. The done step (core: `lib/set_orch/fleet/`)

- [x] 1.1 `close_record.open_work(mandate)`: the public name of the existing measurement; `build` uses it [REQ: the-done-step-refuses-while-measurable-work-is-open]
- [x] 1.2 Measure, on a live session, what a still-running command of the session looks like from a command-line step (the process that holds the runtime session record, its shell children, which of them is the step's own ancestor); write the commands and the output shape HERE before coding it [REQ: the-done-step-refuses-while-measurable-work-is-open]

  Measured 2026-12-06 from a Bash call of the session itself (redacted: `~` for the home, no ids):

  ```
  p=$$; while [ "$p" -gt 1 ]; do echo "pid $p: $(ps -o ppid=,comm= -p $p) record=$([ -f ~/.claude/sessions/$p.json ] && echo yes || echo no)"; p=$(ps -o ppid= -p $p | tr -d ' '); done
    <shell>   bash    record=no
    <session> claude  record=yes     <- the process that holds ~/.claude/sessions/<pid>.json
    <parent>  python3 record=no
    systemd   record=no
  sleep 120   (Bash tool, run_in_background)
  ps --ppid <session> -o pid,etimes,stat,args
    <pid> 13117 Ss   /bin/bash -c source ~/.claude/shell-snapshots/snapshot-bash-<n>-<x>.sh ... (an older background command: child = node ...)
    <pid>     2 Ss   /bin/bash -c source ~/.claude/shell-snapshots/snapshot-bash-<n>-<x>.sh ... (child = sleep 120)
    <pid>     0 Ss   /bin/bash -c source ~/.claude/shell-snapshots/snapshot-bash-<n>-<x>.sh ... (the lookup's own shell = ancestor of the step)
    <pid> 16506 Sl+  node ~/.local/share/<tool>/app/<hash>/bin/<x>.mjs serve        (MCP server)
    <pid> 16506 Sl+  uv --directory <repo>/mcp-server run python set_mcp_server.py   (MCP server)
  ```

  Measured on bash: GNU bash, version 5.1.16(1)-release (x86_64-pc-linux-gnu) (a bash that exec-optimises the last command of `bash -c 'a && b'` shows that command's own line instead of the wrapper and is NOT seen).

  Shape: a still-running tool call is a child of the session process whose argv is
  `bash -c source <home>/.claude/shell-snapshots/snapshot-bash-...`; MCP servers never match;
  the step's own shell is an ancestor and is excluded. Limits: another tool call running in
  parallel at the same moment also counts (correct: it is a running command of the session);
  a command that daemonised out of its shell is not a child and is not seen.
  Implemented as `mandate_cli.measure_running_commands` / `running_commands` (injected readers).
- [x] 1.3 `mandate_cli._done`: measure first; refuse with exit 3 and the named items; say what was not measured; nothing posted, ended or stopped on a refusal [REQ: the-done-step-refuses-while-measurable-work-is-open]
- [x] 1.4 `done --partial "<line>"`: post marked partial and waking, keep `{at, line}` on the mandate (`MandateStore`), no end, no stop [REQ: a-partial-result-is-reported-without-ending-the-mandate]
- [x] 1.5 `mandate_delivery`: the instruction text names the whole order, background work and `--partial` [REQ: the-agent-is-told-how-to-end]
- [x] 1.6 `close_record.flagged()`: `open-work` when the measured open work has unticked tasks [REQ: a-close-with-unticked-tasks-is-flagged]

## 2. The panel (web)

- [x] 2.1 `FleetCloses`: the words for the `open-work` flag [REQ: a-close-with-unticked-tasks-is-flagged]

  Looked at on the built panel, 2026-12-06 21:49 (Chrome, the header's closes chip "105/346"):
  32 rows read "closed with tasks still open" in the flag colour (one beside "cut mid-work",
  with its "open work … 1 task open" line under it); no row shows the raw word `open-work`.

## 3. Proof

- [x] 3.1 Tests in `tests/unit/test_fleet_work_agent_done.py` and `tests/unit/test_fleet_close_record.py`: every scenario; the refusal asserted by what was NOT called (post, end, stop) [REQ: the-done-step-refuses-while-measurable-work-is-open]
- [x] 3.2 Web test for the flag's words [REQ: a-close-with-unticked-tasks-is-flagged]
- [x] 3.3 A `sonnet` review of the diff, findings fixed; a mutation run: no refusal, refusal after the post, `--partial` ending the mandate, the flag dropped — each fails a test [REQ: the-done-step-refuses-while-measurable-work-is-open]

  Three `sonnet` reviews (2026-12-06). Round 1 required: a FAILED measurement went on to post,
  end and stop; a change name with `/` or `..` was joined into a path; no real-/proc test;
  only direct children counted. Round 2 required: the unsafe name had become `change-not-found`
  (a go-on) — now `unsafe-change-name`, and an unreadable file `change-unreadable`, both refuse;
  the refusal showed the wrapper's `pwd -P` link instead of the agent's command (the wrapper was
  read from a live tool shell: `... && eval '<command>' && pwd -P >| <file>`; 16 live shells,
  6 waiters, 0 unrecognised); a session whose tree cannot be counted went on — it refuses now.
  Round 3: nothing required. Mutation run, 17 mutations (no refusal for tasks / for a running
  command, refusal after the post, `--partial` ending the mandate, kept after a failed post, the
  flag dropped, a failed measurement going on, `..` joined, waiter counted, ancestors counted,
  unsafe name / unreadable file read as not found, uncountable session going on, no-session
  refusing, waiter matched anywhere, wrapper tail shown, a store error raised): each fails a test.
  Spec verification on `sonnet`: PASS, 0 critical, 20 of 20 ACs covered. Its suggestions were
  taken as four more tests (the header's flagged number with an `open-work` record; the whole
  done step with only the waiter running, and with a waiter started beside other work; a partial
  line never in a closing record or the panel's answer). 166 passed; the 17 mutations rerun: 17 of 17.
- [ ] 3.4 Live: a work agent with an unticked task calls the done step and is refused; `--partial` reaches the requester and the session stays; recorded here with the commands [REQ: a-partial-result-is-reported-without-ending-the-mandate]

  PARTLY measured 2026-12-06 21:47, after `systemctl --user restart set-web.service` (start
  21:46:15) on the committed code:
  - the flag, on real records: `curl -s localhost:7400/api/fleet/closes` → 345 records, 32 with
    `open_work.value.unticked > 0`, all 32 flagged `open-work` (31 of them `agent-done` — the
    same 31 the bug entry counted), none unflagged; `counts.flagged` 104 (73 before the flag).
  - STILL OPEN: a real work agent refused by the done step, and a real `--partial`. No agent has
    used either yet (the mandate store holds no `partials` on 840 mandates), and this session
    has no cheap way to start an agent-requested work agent. The after-measurement that closes
    this: a mandate with a `partials` entry and its `[partial]` line in the requester's room;
    and, over a few days, no NEW `agent-done` record with `unticked > 0`
    (3 `agent-done` closes in the hour before the restart: 0 with unticked tasks).
- [x] 3.5 B-348 closed with the commit (`c73ebe7c`); no row of the capability guide names the done step (`grep set-fleet-mandate .claude/rules/capability-guide.md` → nothing), so none changed [REQ: the-done-step-refuses-while-measurable-work-is-open]

## Acceptance Criteria (from spec scenarios)

- [x] AC-1: WHEN a record has the reason `agent-done` and its open work shows two unticked tasks THEN it is flagged `open-work` and counted in the header's flagged number [REQ: a-close-with-unticked-tasks-is-flagged, scenario: an-agent-done-close-with-tasks-left]
- [x] AC-2: WHEN a record's open work is unmeasured THEN it carries no `open-work` flag [REQ: a-close-with-unticked-tasks-is-flagged, scenario: open-work-that-was-not-measured]
- [x] AC-3: WHEN a record has the reason `agent-done`, a report, and open work with no unticked task THEN it is not flagged [REQ: a-close-with-unticked-tasks-is-flagged, scenario: a-clean-done-with-every-task-ticked]
- [x] AC-4: WHEN a work agent whose mandate declares a change with one unticked task runs the done step THEN the step exits 3, names the change and the task, the requester receives nothing, the mandate stays open and the label is not stopped [REQ: the-done-step-refuses-while-measurable-work-is-open, scenario: tasks-are-still-unticked]
- [x] AC-5: WHEN the declared change has no unticked task and no other command of the session is running THEN the step posts, ends the mandate `agent-done` and stops the label, as before [REQ: the-done-step-refuses-while-measurable-work-is-open, scenario: every-task-is-ticked]
- [x] AC-6: WHEN another command the session started is still running when the done step is called THEN the step exits 3 and says how many commands are running, and nothing is posted, ended or stopped [REQ: the-done-step-refuses-while-measurable-work-is-open, scenario: a-background-command-is-still-running]
- [x] AC-7: WHEN the mandate declares no change THEN the step says that open work was not measured because no change is declared, and goes on to post, end and stop [REQ: the-done-step-refuses-while-measurable-work-is-open, scenario: no-change-declared]
- [x] AC-8: WHEN the step cannot find the process of the calling session THEN it says that background work was not measured, and the task measurement decides alone [REQ: the-done-step-refuses-while-measurable-work-is-open, scenario: the-session-s-process-is-not-found]
- [x] AC-9: WHEN the open-work measurement raises or answers an unmeasured reason other than no change, no working directory or change not found THEN the step exits 3, says open work could not be measured, and nothing is posted, ended or stopped [REQ: the-done-step-refuses-while-measurable-work-is-open, scenario: the-measurement-itself-fails]
- [x] AC-10: WHEN the only other command under the session is the framework's inbox waiter THEN it is not counted and the step goes on [REQ: the-done-step-refuses-while-measurable-work-is-open, scenario: the-session-s-inbox-waiter-is-running]
- [x] AC-11: WHEN a command of the session starts other work and the inbox waiter together THEN it is counted as a running command [REQ: the-done-step-refuses-while-measurable-work-is-open, scenario: the-waiter-runs-beside-other-work-in-one-command]
- [x] AC-12: WHEN the mandate declares a change whose name holds a path separator or a `..` segment THEN the step exits 3 and says open work could not be measured, no file is read through that name, and nothing is posted, ended or stopped [REQ: the-done-step-refuses-while-measurable-work-is-open, scenario: a-change-name-that-is-not-a-folder-name]
- [x] AC-13: WHEN the declared change's tasks file exists and reading it fails THEN the step exits 3 and says open work could not be measured, and nothing is posted, ended or stopped [REQ: the-done-step-refuses-while-measurable-work-is-open, scenario: the-tasks-file-is-there-and-cannot-be-read]
- [x] AC-14: WHEN the session's process is found and its process tree is past the step's bounds or cannot be read THEN the step exits 3 and says background work could not be measured, and nothing is posted, ended or stopped [REQ: the-done-step-refuses-while-measurable-work-is-open, scenario: the-session-s-commands-cannot-be-counted]
- [x] AC-15: WHEN the step refuses for a running command THEN each listed command is the text the agent ran, cut to a bounded length, not the shell wrapper around it [REQ: the-done-step-refuses-while-measurable-work-is-open, scenario: the-refusal-shows-the-agent-s-own-command]
- [x] AC-16: WHEN a work agent runs `set-fleet-mandate done --partial "the first screen is released; three are left"` THEN the requester seat receives the line marked partial, the mandate stays open with the line kept on it, and the agent's session goes on [REQ: a-partial-result-is-reported-without-ending-the-mandate, scenario: a-milestone-is-reached]
- [x] AC-17: WHEN the partial line does not reach the requester THEN the step exits 1, prints why, and keeps nothing on the mandate [REQ: a-partial-result-is-reported-without-ending-the-mandate, scenario: the-post-fails]
- [x] AC-18: WHEN the partial line reached the requester and the mandate store cannot be written or the mandate has ended THEN the step says the line was not kept and why, does not say the mandate stays open, and exits 0 [REQ: a-partial-result-is-reported-without-ending-the-mandate, scenario: the-line-cannot-be-kept-after-the-post]
- [x] AC-19: WHEN the agent runs the partial form with an empty line THEN the step refuses and posts nothing [REQ: a-partial-result-is-reported-without-ending-the-mandate, scenario: an-empty-line]
- [x] AC-20: WHEN an agent-requested `work` agent starts or resumes THEN its delivered mandate contains the done-step instruction with the partial form named, and a person-started agent's does not [REQ: the-agent-is-told-how-to-end, scenario: a-started-work-agent-reads-its-mandate]
